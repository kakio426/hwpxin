#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""두 한글 문서를 견주어 신구대조표(현 행 | 개 정 안 | 비 고)를 한글 문서로 만든다.

사용법:
  python3 compare.py 현행.hwpx 개정.hwpx -o 신구대조표.hwpx
  python3 compare.py 현행.hwpx 개정.hwpx -o 신구대조표.hwpx --title "학교 규정 신구대조표"
  python3 compare.py 현행.hwpx 개정.hwpx -o 신구대조표.hwpx --all       # 바뀌지 않은 곳도 줄이지 않고 모두 싣는다
  python3 compare.py 현행.hwpx 개정.hwpx -o 신구대조표.hwpx --no-note   # 비고 칸을 비워 둔다

만드는 법
  - 문단(표의 칸 안 문단 포함)을 글자로 짝짓고, 바뀐 문단마다 표의 한 행을 만든다.
    왼쪽에 현행 글, 오른쪽에 개정 글을 넣고 달라진 글자에 밑줄을 긋는다.
  - 새로 생긴 것은 왼쪽에 <신 설>, 없어진 것은 오른쪽에 <삭 제> 로 적는다.
  - 바뀌지 않은 곳은 (생 략) | (현행과 같음) 한 행으로 줄인다.
  - 결과 문서는 개정 문서의 글꼴·쪽 설정을 물려받는다. 두 원본은 고치지 않는다.
글자만 견준다. 글자 모양, 표의 짜임, 그림이 바뀐 것은 보지 않는다.
"""
import argparse
import difflib
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H

HEADER = 'Contents/header.xml'
NEW_MARK, DEL_MARK = '<신 설>', '<삭 제>'
SKIP_OLD, SKIP_NEW = '(생 략)', '(현행과 같음)'
PAIR_MIN = 0.45        # 이보다 닮지 않은 문단은 '바뀜'이 아니라 삭제와 신설로 본다
GROUP_MIN = 0.3        # 표와 행은 이만큼만 닮아도 같은 것으로 보고 그 안을 견준다
WHOLE_MIN = 0.35       # 이보다 닮지 않으면 글자 단위로 견주지 않고 통째로 밑줄을 긋는다
GROUP_MAX = 30         # 한 행에 모으는 문단 수의 한도
LINE_H = 1500          # 10pt 글자 한 줄의 높이 어림 (HWPUNIT)


# ---------------------------------------------------------------- 문단 모으기

class Unit:
    """견줄 문단 하나. 표 안의 문단이면 가장 안쪽 표·행·칸(table, row, cell)과 가장 바깥 표·행·칸(top)을 안다."""

    def __init__(self, para, text, inner=None, top=None, hint=''):
        self.para, self.text, self.hint = para, text, hint
        self.table, self.row, self.cell = inner or (None, None, None)
        self.top = top


class Group:
    """표 하나(또는 표의 행 하나)에 든 문단 묶음. 묶음끼리 먼저 짝지은 뒤 그 안을 견준다."""

    def __init__(self, node, members):
        self.node, self.units = node, members
        self.text = ' | '.join(u.text for u in members)


def clean(text):
    """빈칸·줄바꿈을 한 칸으로 줄이고, 화면에 찍히지 않는 글자를 뺀다."""
    text = ''.join(c if c >= ' ' or c in '\n\t' else '' for c in text)
    return ' '.join(text.split())


def units(doc):
    """문서의 글자 있는 문단을 순서대로. 표의 칸 안 문단에는 그 표·행·칸과 자리 설명을 붙인다."""
    where = {}
    for t, r, c in doc.cells():
        for p in H.flatten(c.paras):
            where[id(p)] = (t, r, c)
    hints = {}

    def hint_of(t, r, c):
        """비고에 적을 자리 설명: 그 행의 첫 칸(이름표), 그것이 숫자면 그 열의 맨 위 칸(머리글)."""
        if id(c) not in hints:
            h = ''
            for x in (r.cells[0], next((x for x in t.rows[0].cells if x.col == c.col), None)):
                if x is None or x is c:
                    continue
                label = clean(x.text())
                if label and len(label) <= 20 and not re.search(r'\d', label):
                    h = label
                    break
            hints[id(c)] = h
        return hints[id(c)]

    out = []

    def add(p, top):
        text = clean(p.text())
        if text:
            w = where.get(id(p))
            out.append(Unit(p, text, w, top, hint_of(*w) if w else ''))

    def walk(p, top):
        add(p, top)
        for part in p.parts:
            if isinstance(part, str) or getattr(part, 'deleted', False):
                continue
            if isinstance(part, H.Table):
                for q in H.flatten(part.caption.paras) if part.caption is not None else []:      # 표에 달린 제목
                    walk(q, top)
                for r in H.flatten(part.rows):
                    for c in H.flatten(r.cells):
                        for q in H.flatten(c.paras):
                            walk(q, top or (part, r, c))
            else:
                for q in H.flatten(part.paras):
                    walk(q, top)

    for sec in doc.sections:
        if sec.deleted:
            continue
        for p in H.flatten(sec.paras):
            walk(p, None)
    return out


def grouped(us, level):
    """이어진 문단을 가장 바깥 표(level 0) 또는 그 표의 행(level 1)끼리 묶는다. 표 밖 문단은 그대로 둔다."""
    out = []
    for u in us:
        node = u.top[level] if u.top else None
        if node is None:
            out.append(u)
        elif out and isinstance(out[-1], Group) and out[-1].node is node:
            out[-1].units.append(u)
        else:
            out.append(Group(node, [u]))
    for g in out:
        if isinstance(g, Group):
            g.text = ' | '.join(u.text for u in g.units)
    return out


# ---------------------------------------------------------------- 짝짓기

def ratio(a, b, floor=PAIR_MIN):
    m = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if m.real_quick_ratio() < floor:
        return 0.0
    q = m.quick_ratio()
    if q < floor or len(a) * len(b) > 4000000:      # 아주 긴 글(큰 표)은 글자 구성만 견준다
        return q if q >= floor else 0.0
    return m.ratio()


def similar(o, w):
    """두 항목이 닮은 정도. 문단과 표는 짝짓지 않고, 표·행은 조금만 닮아도 같은 것으로 본다."""
    if isinstance(o, Group) != isinstance(w, Group):
        return 0.0
    if not isinstance(o, Group):
        return ratio(o.text, w.text, PAIR_MIN)
    r = ratio(o.text, w.text, GROUP_MIN)
    if o.units[0].text == w.units[0].text:           # 첫 칸(머리 행, 이름표)이 같으면 같은 표·같은 행이다
        r = max(r, 0.5)
    return r


def pair_block(olds, news):
    """바뀐 구간 안에서 닮은 것끼리 순서를 지키며 짝짓는다. [(현행 또는 None, 개정 또는 None)]."""
    m, n = len(olds), len(news)
    if not m or not n:
        return [(o, None) for o in olds] + [(None, w) for w in news]
    if m * n > 6000:
        # 너무 큰 구간은 앞에서부터 차례로 견준다 (닮지 않으면 삭제·신설)
        out = []
        for k in range(max(m, n)):
            o = olds[k] if k < m else None
            w = news[k] if k < n else None
            if o and w and not similar(o, w):
                out += [(o, None), (None, w)]
            else:
                out.append((o, w))
        return out
    sim = [[similar(o, w) for w in news] for o in olds]
    best = [[0.0] * (n + 1) for _ in range(m + 1)]
    for i in range(m - 1, -1, -1):
        for j in range(n - 1, -1, -1):
            v = max(best[i + 1][j], best[i][j + 1])
            if sim[i][j] > 0:
                v = max(v, best[i + 1][j + 1] + sim[i][j])
            best[i][j] = v
    out, i, j = [], 0, 0
    while i < m and j < n:
        if sim[i][j] > 0 and abs(best[i][j] - (best[i + 1][j + 1] + sim[i][j])) < 1e-9:
            out.append((olds[i], news[j]))
            i, j = i + 1, j + 1
        elif best[i + 1][j] >= best[i][j + 1]:
            out.append((olds[i], None))
            i += 1
        else:
            out.append((None, news[j]))
            j += 1
    out += [(o, None) for o in olds[i:]] + [(None, w) for w in news[j:]]
    return out


def _all(item):
    return item.units if isinstance(item, Group) else [item]


def match(A, B, inside):
    """항목(문단 또는 묶음) 목록 둘을 짝지어 [(종류, 현행 문단, 개정 문단)] 로. 짝지은 묶음의 안쪽은 inside 가 견준다."""
    out = []
    sm = difflib.SequenceMatcher(None, [x.text for x in A], [x.text for x in B], autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            pairs = list(zip(A[i1:i2], B[j1:j2]))
        else:
            pairs = pair_block(A[i1:i2], B[j1:j2])
        for o, w in pairs:
            if o is None or w is None:
                out += [('del' if o is not None else 'new', u if o is not None else None, u if w is not None else None)
                        for u in _all(o if o is not None else w)]
            elif isinstance(o, Group) and isinstance(w, Group):
                same = len(o.units) == len(w.units) and all(x.text == y.text for x, y in zip(o.units, w.units))
                out += [('same', x, y) for x, y in zip(o.units, w.units)] if same else inside(o, w)
            elif isinstance(o, Group) or isinstance(w, Group):       # 같은 글자의 문단과 표 (드묾): 낱낱이 견준다
                out += flat(_all(o), _all(w))
            else:
                out.append(('same' if o.text == w.text else 'chg', o, w))
    return out


def flat(A, B):
    """문단 목록 둘을 글자로만 짝짓는다."""
    return match(A, B, None)


def in_row(o, w):
    """짝지은 두 행: 같은 열의 칸끼리 견준다. 칸에 문단이 하나씩이면 닮지 않아도 '바뀜'으로 본다."""
    cols = {}
    for side, g in ((0, o), (1, w)):
        for u in g.units:
            cols.setdefault(u.top[2].col, ([], []))[side].append(u)
    out = []
    for col in sorted(cols):
        a, b = cols[col]
        if len(a) == 1 and len(b) == 1:
            out.append(('same' if a[0].text == b[0].text else 'chg', a[0], b[0]))
        else:
            out += flat(a, b)
    return out


def in_table(o, w):
    """짝지은 두 표: 행끼리 먼저 짝짓고 그 안을 견준다."""
    return match(grouped(o.units, 1), grouped(w.units, 1), in_row)


def align(A, B):
    """두 문서의 문단을 짝지어 [(종류, 현행, 개정)] 로. 종류는 same·chg·new·del. 표는 표끼리, 행은 행끼리 맞춘다."""
    return match(grouped(A, 0), grouped(B, 0), in_table)


# ---------------------------------------------------------------- 글자 단위로 견주기

NUM = re.compile(r'\d[\d,.]*\d|\d')


def _spread(text, mask):
    """밑줄이 숫자 일부에만 걸리면 그 숫자 전체로 넓히고, 밑줄 사이의 한두 글자짜리 틈은 메운다."""
    for m in NUM.finditer(text):
        if any(mask[m.start():m.end()]):
            for k in range(m.start(), m.end()):
                mask[k] = True
    k, n = 0, len(mask)
    while k < n:
        if not mask[k]:
            e = k
            while e < n and not mask[e]:
                e += 1
            if 0 < k and e < n and e - k <= 2:
                for j in range(k, e):
                    mask[j] = True
            k = e
        else:
            k += 1
    return mask


def segments(text, mask):
    """[(글자, 밑줄 여부)] 로 묶는다."""
    out = []
    for ch, m in zip(text, mask):
        if out and out[-1][1] == m:
            out[-1][0] += ch
        else:
            out.append([ch, m])
    return [(t, m) for t, m in out]


def char_diff(old, new):
    """두 글에서 달라진 글자에 표시한 (현행 조각들, 개정 조각들)."""
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    if sm.ratio() < WHOLE_MIN:
        return [(old, True)], [(new, True)]
    mo, mn = [False] * len(old), [False] * len(new)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            continue
        for k in range(i1, i2):
            mo[k] = True
        for k in range(j1, j2):
            mn[k] = True
    return segments(old, _spread(old, mo)), segments(new, _spread(new, mn))


# ---------------------------------------------------------------- 행으로 묶기

class Line:
    """표 한 행에 들어갈 글 한 줄: 종류와 양쪽 칸의 조각들."""

    def __init__(self, kind, left, right, key, hint=''):
        self.kind, self.left, self.right, self.key, self.hint = kind, left, right, key, hint


def lines_of(pairs):
    """짝지은 문단을 줄로 바꾼다. 표의 같은 행에서 통째로 생기거나 없어진 칸들은 ' | ' 로 이어 한 줄로 만든다."""
    out = []
    for kind, o, w in pairs:
        u = w or o
        key = (id(u.table) if u.table is not None else None, id(u.row) if u.row is not None else id(u.para))
        if kind == 'chg':
            left, right = char_diff(o.text, w.text)
        elif kind == 'new':
            left, right = None, [(w.text, True)]
        elif kind == 'del':
            left, right = [(o.text, True)], None
        else:
            left, right = [(o.text, False)], [(w.text, False)]
        prev = out[-1] if out else None
        if prev is not None and kind in ('new', 'del', 'same') and prev.kind == kind and prev.key == key and u.row is not None:
            side = prev.right if kind == 'new' else prev.left
            if sum(len(t) for t, _ in side) < 400:
                mark = kind != 'same'
                if kind != 'del':
                    prev.right = prev.right + [(' | ', False), (w.text, mark)]
                if kind != 'new':
                    prev.left = prev.left + [(' | ', False), (o.text, mark)]
                continue
        out.append(Line(kind, left, right, key, u.hint))
    return out


def rows_of(lines, show_all):
    """줄을 표의 행으로 묶는다. [(왼쪽 문단들, 오른쪽 문단들, 비고)] 와 종류별 개수."""
    rows, group = [], []
    skipped = False

    def flush():
        if not group:
            return
        kind = group[0].kind
        if kind == 'new':
            left, right = [[(NEW_MARK, False)]], [g.right for g in group]
        elif kind == 'del':
            left, right = [g.left for g in group], [[(DEL_MARK, False)]]
        else:
            left = [g.left if g.left is not None else [(NEW_MARK, False)] for g in group]
            right = [g.right if g.right is not None else [(DEL_MARK, False)] for g in group]
        hints = []
        for g in group:
            if g.hint and g.hint not in hints and g.kind == 'chg':
                hints.append(g.hint)
        note = ('표: ' + ', '.join(hints[:3]) + (' 등' if len(hints) > 3 else '')) if hints else ''
        rows.append((left, right, note))
        del group[:]

    for ln in lines:
        if ln.kind == 'same' and not show_all:
            flush()
            skipped = True
            continue
        if skipped:
            rows.append(([[(SKIP_OLD, False)]], [[(SKIP_NEW, False)]], ''))
            skipped = False
        if group:
            g0 = group[-1]
            same_table = g0.key[0] == ln.key[0]
            if ln.kind in ('new', 'del', 'same'):
                join = g0.kind == ln.kind and same_table and len(group) < GROUP_MAX
            else:
                # 바뀐 줄은 표의 같은 행 안에서만 한 행으로 모은다
                join = g0.kind == 'chg' and g0.key == ln.key and ln.key[0] is not None and len(group) < GROUP_MAX
            if not join:
                flush()
        group.append(ln)
    flush()
    if skipped and rows:
        rows.append(([[(SKIP_OLD, False)]], [[(SKIP_NEW, False)]], ''))
    return rows


# ---------------------------------------------------------------- 모양 정의 (header.xml)

def _item(header, tag, i):
    m = re.search(r'<hh:%s\b[^>]*?\sid="%s"[^>]*>.*?</hh:%s>' % (tag, re.escape(str(i)), tag), header, re.S)
    return m.group(0) if m else None


def char_shape(src, height, bold=False, underline=False):
    """바탕 글자 모양에서 크기·굵게·밑줄만 정한 글자 모양 XML."""
    x = re.sub(r'<hh:(?:bold|italic|supscript|subscript|emboss|engrave)\s*/>', '', src)
    head = re.match(r'<hh:charPr\b[^>]*>', x).group(0)
    new = re.sub(r'\bheight="\d+"', 'height="%d"' % height, head)
    new = re.sub(r'\btextColor="[^"]*"', 'textColor="#000000"', new)
    new = re.sub(r'\bshadeColor="[^"]*"', 'shadeColor="none"', new)
    x = new + x[len(head):]
    for tag, val in (('ratio', '100'), ('spacing', '0'), ('relSz', '100'), ('offset', '0')):
        x = re.sub(r'<hh:%s\b[^>]*/>' % tag, lambda m: re.sub(r'="-?\d+"', '="%s"' % val, m.group(0)), x, count=1)
    line = '<hh:underline type="%s" shape="SOLID" color="#000000"/>' % ('BOTTOM' if underline else 'NONE')
    if '<hh:underline' in x:
        x = re.sub(r'<hh:underline\b[^>]*/>', line, x, count=1)
    else:
        at = re.search(r'<hh:strikeout\b|<hh:outline\b|<hh:shadow\b|</hh:charPr>', x)
        x = x[:at.start()] + line + x[at.start():]
    x = re.sub(r'<hh:strikeout\b[^>]*/>', '<hh:strikeout shape="NONE" color="#000000"/>', x, count=1)
    if bold:
        x = x.replace('<hh:underline', '<hh:bold/><hh:underline', 1)
    return x


def para_shape(src, horizontal):
    """바탕 문단 모양에서 여백·들여쓰기를 없애고 정렬과 줄 간격만 정한 문단 모양 XML."""
    x = re.sub(r'(<hh:align\b[^>]*\bhorizontal=")[A-Z_]+(")', lambda m: m.group(1) + horizontal + m.group(2), src)
    x = re.sub(r'(<hc:(?:intent|left|right|prev|next)\b[^>]*\bvalue=")-?\d+(")', r'\g<1>0\2', x)
    x = re.sub(r'<hh:heading\b[^>]*/>', '<hh:heading type="NONE" idRef="0" level="0"/>', x)
    x = re.sub(r'(<hh:lineSpacing\b[^>]*\btype=")[A-Z_]+(")', r'\1PERCENT\2', x)
    x = re.sub(r'(<hh:lineSpacing\b[^>]*\bvalue=")\d+(")', r'\g<1>140\2', x)
    x = re.sub(r'(<hh:lineSpacing\b[^>]*\bunit=")CHAR(")', r'\g<1>HWPUNIT\2', x)
    for name in ('keepWithNext', 'keepLines', 'pageBreakBefore', 'widowOrphan'):
        x = re.sub(r'(<hh:breakSetting\b[^>]*\b%s=")\d(")' % name, r'\g<1>0\2', x)
    return x


def styles(doc):
    """대조표에 쓸 글자 모양·문단 모양·테두리를 문서에 더하고 그 번호를 돌려준다."""
    import docmerge
    import tablelib
    if HEADER not in doc.files:
        raise H.EditError('개정 문서에 모양 정보(header.xml)가 없어 대조표를 만들 수 없습니다.')
    pp, cp = tablelib._base_style(doc)
    header = doc.files[HEADER].decode('utf-8')
    csrc, psrc = _item(header, 'charPr', cp), _item(header, 'paraPr', pp)
    if csrc is None or psrc is None:
        raise H.EditError('개정 문서의 바탕 글자 모양을 찾지 못해 대조표를 만들 수 없습니다.')
    mg = docmerge.Merger(doc, doc)
    st = {
        'body': mg.add('charPr', char_shape(csrc, 1000)),
        'under': mg.add('charPr', char_shape(csrc, 1000, underline=True)),
        'head': mg.add('charPr', char_shape(csrc, 1000, bold=True)),
        'title': mg.add('charPr', char_shape(csrc, 1600, bold=True)),
        'left': mg.add('paraPr', para_shape(psrc, 'JUSTIFY')),
        'center': mg.add('paraPr', para_shape(psrc, 'CENTER')),
    }
    st['bf'], st['bf_head'] = tablelib._basic_borderfills(doc)
    return st


# ---------------------------------------------------------------- 본문 만들기

P_OPEN = '<hp:p id="%s" paraPrIDRef="%s" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
TBL = ('<hp:tbl id="%(id)d" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
       'dropcapstyle="None" pageBreak="CELL" repeatHeader="1" rowCnt="%(R)d" colCnt="3" cellSpacing="0" '
       'borderFillIDRef="%(bf)s" noAdjust="0"><hp:sz width="%(W)d" widthRelTo="ABSOLUTE" height="%(H)d" heightRelTo="ABSOLUTE" protect="0"/>'
       '<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
       'horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
       '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:inMargin left="510" right="510" top="141" bottom="141"/>')
TC = ('<hp:tc name="" header="%(head)d" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="%(bf)s">'
      '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="%(va)s" linkListIDRef="0" linkListNextIDRef="0" '
      'textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">%(paras)s</hp:subList>'
      '<hp:cellAddr colAddr="%(c)d" rowAddr="%(r)d"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="%(w)d" height="%(h)d"/>'
      '<hp:cellMargin left="510" right="510" top="141" bottom="141"/></hp:tc>')
COL1 = '<hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>'


def para_xml(segs, st, pp=None, plain='body'):
    runs = ''.join('<hp:run charPrIDRef="%s"><hp:t>%s</hp:t></hp:run>' % (st['under'] if mark else st[plain], H.esc(t))
                   for t, mark in segs if t)
    return (P_OPEN % ('2147483648', pp or st['left'])) + (runs or '<hp:run charPrIDRef="%s"><hp:t/></hp:run>' % st[plain]) + '</hp:p>'


def n_lines(paras, width):
    """칸 너비에 글이 몇 줄로 들어갈지 어림한다 (한글 1000, 영문·숫자 500 으로 셈)."""
    total = 0
    for segs in paras:
        w = sum(500 if ord(c) < 0x2E80 else 1000 for t, _ in segs for c in t)
        total += max(1, -(-w // max(width - 1020, 1000)))
    return total


def page_setup(doc):
    """개정 문서의 구역 설정(용지·여백)과 본문 너비. 바탕쪽과 다단은 쓰지 않는다."""
    sec = doc.sections[0]
    first = sec.paras[0].own() if sec.paras else ''
    m = re.search(r'<hp:secPr\b.*?</hp:secPr>', first, re.S) or re.search(r'<hp:secPr\b.*?</hp:secPr>', sec.raw, re.S)
    if not m:
        raise H.EditError('개정 문서에서 용지 설정을 찾지 못해 대조표를 만들 수 없습니다.')
    setup = re.sub(r'<hp:masterPage\b[^>]*/>', '', m.group(0))
    setup = re.sub(r'\bmasterPageCnt="\d+"', 'masterPageCnt="0"', setup, count=1)
    width = 42000
    page = re.search(r'<hp:pagePr\b[^>]*>', setup)
    margin = re.search(r'<hp:margin\b[^>]*>', setup)
    if page and margin:
        side = int(H.attr(margin.group(0), 'left', '0')) + int(H.attr(margin.group(0), 'right', '0')) + int(H.attr(margin.group(0), 'gutter', '0'))
        size = H.attr(page.group(0), 'height' if H.attr(page.group(0), 'landscape') == 'NARROWLY' else 'width', '59528')
        width = max(int(size) - side, 20000)
    return setup, width


def build(doc, rows, title):
    """개정 문서의 본문을 제목과 대조표로 바꾼다."""
    st = styles(doc)
    setup, width = page_setup(doc)
    width -= 200
    note_w = max(int(width * 0.13), 4500)
    side_w = (width - note_w) // 2
    cw = [side_w, width - note_w - side_w, note_w]
    out_rows, total_h = [], 0

    def tr(i, cells, head=False):
        h = max(n_lines(c, cw[j]) for j, c in enumerate(cells)) * LINE_H + 282
        xml = ''
        for j, paras in enumerate(cells):
            pp = st['center'] if head else st['left']
            body = ''.join(para_xml(segs, st, pp, 'head' if head else 'body') for segs in paras)
            xml += TC % {'head': 1 if head else 0, 'bf': st['bf_head'] if head else st['bf'], 'va': 'CENTER' if head else 'TOP',
                         'paras': body, 'c': j, 'r': i, 'w': cw[j], 'h': h}
        return '<hp:tr>%s</hp:tr>' % xml, h

    x, h = tr(0, [[[('현  행', False)]], [[('개 정 안', False)]], [[('비 고', False)]]], head=True)
    out_rows.append(x)
    total_h += h
    for i, (left, right, note) in enumerate(rows, 1):
        x, h = tr(i, [left, right, [[(note, False)]]])
        out_rows.append(x)
        total_h += h
    table = TBL % {'id': random.randint(1000000000, 2100000000), 'R': len(out_rows), 'bf': st['bf'], 'W': sum(cw), 'H': total_h}
    table += ''.join(out_rows) + '</hp:tbl>'
    body = ((P_OPEN % ('0', st['center'])) + '<hp:run charPrIDRef="%s">%s%s</hp:run><hp:run charPrIDRef="%s"><hp:t>%s</hp:t></hp:run></hp:p>'
            % (st['body'], setup, COL1, st['title'], H.esc(title)))
    body += (P_OPEN % ('0', st['left'])) + '<hp:run charPrIDRef="%s"><hp:t/></hp:run></hp:p>' % st['body']
    body += (P_OPEN % ('0', st['left'])) + '<hp:run charPrIDRef="%s">%s<hp:t/></hp:run></hp:p>' % (st['body'], table)
    sec = doc.sections[0]
    if not sec.paras:
        raise H.EditError('개정 문서의 본문에 문단이 없어 대조표를 만들 수 없습니다.')
    for other in doc.sections[1:]:
        doc.files.pop(other.name, None)
    doc.sections = [H.Section(0, sec.name, sec.head + body + sec.tail)]


# ---------------------------------------------------------------- 바깥에서 부르는 것

def open_doc(path, say=None):
    if path.lower().endswith('.hwp'):
        import hwp2hwpx
        import hwp5
        try:
            path = hwp2hwpx.ensure_hwpx(path, say or (lambda *_: None))
        except hwp5.HwpError as e:
            raise H.EditError(str(e))
    return H.Document(path)


def compare(old, new, out, title=None, show_all=False, note=True, say=None):
    """현행(old)과 개정(new) 문서를 견주어 신구대조표를 out 에 쓴다. {'changed', 'added', 'removed', 'rows', 'out'} 를 돌려준다.
    달라진 곳이 없으면 파일을 만들지 않고 out 이 None 이다."""
    for src in (old, new):
        if os.path.exists(src) and os.path.exists(out) and os.path.samefile(src, out):
            raise H.EditError('결과 파일이 원본과 같은 파일입니다. 원본은 덮어쓰지 않으니 다른 이름을 주세요.')
    a, b = open_doc(old, say), open_doc(new, say)
    pairs = align(units(a), units(b))
    count = {'changed': sum(k == 'chg' for k, _, _ in pairs), 'added': sum(k == 'new' for k, _, _ in pairs),
             'removed': sum(k == 'del' for k, _, _ in pairs)}
    if not any(count.values()):
        return dict(count, rows=0, out=None)
    rows = rows_of(lines_of(pairs), show_all)
    if not note:
        rows = [(l, r, '') for l, r, _ in rows]
    if not title:
        title = os.path.splitext(os.path.basename(new))[0] + ' 신구대조표'
    build(b, rows, title)
    b.save(out)
    return dict(count, rows=len(rows), out=os.path.abspath(out))


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('old', metavar='현행.hwpx')
    ap.add_argument('new', metavar='개정.hwpx')
    ap.add_argument('-o', '--out', required=True, metavar='신구대조표.hwpx')
    ap.add_argument('--title', help='대조표 위에 적을 제목 (없으면 개정 문서의 파일 이름으로 짓는다)')
    ap.add_argument('--all', action='store_true', help='바뀌지 않은 곳도 (생 략) 으로 줄이지 않고 모두 싣는다')
    ap.add_argument('--no-note', action='store_true', help='비고 칸에 표의 자리 설명을 적지 않는다')
    a = ap.parse_args()
    try:
        r = compare(a.old, a.new, a.out, a.title, a.all, not a.no_note, say=print)
    except H.EditError as e:
        raise SystemExit(str(e))
    except OSError as e:
        raise SystemExit('파일을 읽거나 쓰지 못했습니다: %s' % e)
    if r['out'] is None:
        print('두 문서의 글자가 같아 신구대조표를 만들지 않았습니다 (글자 모양과 표의 짜임은 보지 않음).')
        return
    print('신구대조표를 만들었습니다: %s' % r['out'])
    print('바뀜 %d곳, 신설 %d곳, 삭제 %d곳 (표의 행 %d개)' % (r['changed'], r['added'], r['removed'], r['rows']))
    print('글자만 견주었습니다. 글자 모양·표의 짜임·그림이 바뀐 것은 싣지 않았으니 한글에서 열어 확인하고, 비고 칸은 필요에 맞게 고쳐 쓰세요.')


if __name__ == '__main__':
    main()

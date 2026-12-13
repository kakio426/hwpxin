#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""서식 복사: 잘 만든 한글 문서(견본)의 모양을 다른 문서(대상)의 글과 표에 입힌다.

  python3 restyle.py 견본.hwpx 대상.hwpx --show                       # 견본의 모양표와 대상 문단의 역할을 보여 주기만
  python3 restyle.py 견본.hwpx 대상.hwpx -o 결과.hwpx                 # 만든다
  python3 restyle.py 견본.hwpx 대상.hwpx -o 결과.hwpx --roles 역할.json   # 자동으로 정한 역할을 고쳐서 만든다

결과는 견본의 껍데기(용지와 여백, 쪽 번호, 글자·문단 모양 목록과 스타일)에 대상의 글과 표를 부은 것이다.
대상의 글자는 하나도 바꾸지 않는다 (줄 앞의 띄어쓰기만 견본처럼 맞춘다). 견본과 대상 파일은 건드리지 않는다.

문단마다 역할을 정하고, 견본에서 같은 역할의 문단이 가장 많이 쓴 모양을 입힌다.
  역할: title(문서 제목), h1~h8(Ⅰ. 1. 가. 1) 가) (1) (가) ①), b1~b4(□ ○ - ·), sym(그 밖의 기호), note(※), body(본문)
  표: 머리 행, 첫 열, 합계 행, 나머지 칸의 테두리·바탕과 글자. 칸 하나짜리 표(글상자처럼 쓴 표)는 따로.
대상에 있는 굵게·기울임·밑줄·글자 색과, 가운데·오른쪽 정렬은 남긴다. 대상의 자동 번호도 남긴다.

역할.json 은 대상의 주소에 역할을 적는다 (주소는 --show 나 read_hwpx.py 가 보여 주는 것):
  {"p0": "title", "p12": "h1", "p30.t0": "nohead", "p31.t0": "keep"}
  표에는 head(첫 행이 머리, 기본), nohead(머리 행 없음), box(글상자처럼), keep(손대지 않음).
"""
import argparse
import collections
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import hwpxlib as H
import docmerge as M

HEADER = 'Contents/header.xml'

MARKS = [('h1', r'[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]\s*\.'), ('h2', r'\d{1,2}\.(?!\d)'), ('h3', r'[가나다라마바사아자차카타파하]\.(?![가-힣])'),
         ('h4', r'\d{1,2}\)'), ('h5', r'[가나다라마바사아자차카타파하]\)'), ('h6', r'\(\d{1,2}\)'),
         ('h7', r'\([가나다라마바사아자차카타파하]\)'), ('h8', r'[①-⑳]'), ('b1', r'[□■]'), ('b2', r'[○●◦◯❍]'),
         ('b3', r'[-–]'), ('b4', r'[·ㆍ•∙]'), ('sym', r'[‣▶▷◆◇◈▪▫◎☞✔√\ue000-\uf8ff]'), ('note', r'※')]
MARK_RE = [(k, re.compile(r'\s*' + rx)) for k, rx in MARKS]
HEADS = ['h%d' % i for i in range(1, 9)]
HEAD_ROLES = set(HEADS[:2]) | {'title'}      # 다음 문단과 같은 쪽에 붙일 제목. '가.' 아래 단계는 목록처럼 이어 쓰일 때가 많아,
#                                              붙이면 줄 묶음 전체가 다음 쪽으로 밀린다
BULLETS = ['b1', 'b2', 'b3', 'b4']
ROLE_NAMES = {'keep': '대상 모양 그대로', 'title': '문서 제목', 'h1': 'Ⅰ.', 'h2': '1.', 'h3': '가.', 'h4': '1)', 'h5': '가)', 'h6': '(1)', 'h7': '(가)',
              'h8': '①', 'b1': '□', 'b2': '○', 'b3': '-', 'b4': '·', 'sym': '그 밖의 기호', 'note': '※', 'body': '본문'}
CELL_NAMES = {'head': '머리 행', 'first': '첫 열', 'total': '합계 행', 'cell': '나머지 칸'}
TOTAL_RE = re.compile(r'^\s*(합\s*계|총\s*계|소\s*계|계|합|총합)\s*$')
LEAD_RE = re.compile(r'^[ 　]+')


class RestyleError(Exception):
    """서식 복사를 할 수 없을 때. 이유를 한 문장으로 담는다."""


def role_of(text):
    t = text.strip()
    if not t:
        return 'body'
    for k, rx in MARK_RE:
        if rx.match(text):
            return k
    return 'body'


def lead_of(text):
    m = LEAD_RE.match(text)
    return len(m.group(0)) if m else 0


# ───────────────────────── 모양 정의 읽기 ─────────────────────────

class Defs:
    """header.xml 의 정의를 읽는다 (번호 → 값)."""

    def __init__(self, doc):
        self.doc = doc
        self._cache = {}

    @property
    def hd(self):
        return self.doc.files[HEADER].decode('utf-8')

    def get(self, tag, i):
        # 정의는 뒤에 더해지기만 하고 있던 번호의 내용은 바뀌지 않으므로 한 번 읽은 것을 둔다
        key = (tag, str(i))
        if key not in self._cache:
            x = M.item(self.hd, tag, i) or ''
            if not x:
                return ''
            self._cache[key] = x
        return self._cache[key]

    def char(self, i):
        x = self.get('charPr', i)
        under = re.search(r'<hh:underline type="(\w+)"', x)
        return {'size': int(H.attr(x, 'height', '1000')) / 100.0, 'bold': '<hh:bold/>' in x, 'italic': '<hh:italic/>' in x,
                'under': under.group(1) if under else 'NONE', 'color': (H.attr(x, 'textColor', '#000000') or '#000000').upper(),
                'font': self.face(x)}

    def face(self, charxml):
        ref = re.search(r'<hh:fontRef hangul="(\d+)"', charxml)
        if not ref:
            return ''
        if ('face', ref.group(1)) in self._cache:
            return self._cache[('face', ref.group(1))]
        m = re.search(r'<hh:fontface lang="HANGUL".*?</hh:fontface>', self.hd, re.S)
        f = re.search(r'<hh:font id="%s" face="([^"]*)"' % ref.group(1), m.group(0)) if m else None
        self._cache[('face', ref.group(1))] = f.group(1) if f else ''
        return self._cache[('face', ref.group(1))]

    def para(self, i):
        x = self.get('paraPr', i)
        g = lambda rx: (lambda m: int(m.group(1)) if m else 0)(re.search(rx, x))
        al = re.search(r'<hh:align horizontal="(\w+)"', x)
        hd = re.search(r'<hh:heading\b[^>]*/>', x)
        ls = re.search(r'<hh:lineSpacing type="(\w+)" value="(\d+)"', x)
        return {'align': al.group(1) if al else 'JUSTIFY', 'heading': hd.group(0) if hd else '',
                'auto': bool(hd and H.attr(hd.group(0), 'type') not in (None, 'NONE')),
                'left': g(r'<hc:left value="(-?\d+)"'), 'indent': g(r'<hc:intent value="(-?\d+)"'),
                'line': '%s%s' % (ls.group(2), '%' if ls.group(1) == 'PERCENT' else '') if ls else ''}


OWN_NUMBER = re.compile(r'(붙임\s*\d+\.?|\d{1,2}[.)]|\(\d{1,2}\)|[가-하][.)]|\([가-하]\)|[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]{1,4}\.|[A-Z]\.|[①-⑳])\s*\S')


def outline_levels(doc):
    """대상 문서에서 개요 번호가 실제로 글자를 찍는 단계(0부터). 구역에 개요 모양이 없거나, 있어도 그 단계의
    번호 모양이 비어 있으면 한글은 번호를 찍지 않는다."""
    hd = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
    out = set()
    for x in doc.sections:
        m = re.search(r'outlineShapeIDRef="(\d+)"', x.xml()[:20000])
        if not m:
            continue
        num = M.item(hd, 'numbering', m.group(1)) or ''
        for h in re.finditer(r'<hh:paraHead\b[^>]*>([^<]*)<', num):
            lv = H.attr(h.group(0), 'level')
            if lv and h.group(1).strip() and H.attr(h.group(0), 'numFormat') != 'NONE':
                out.add(int(lv) - 1)
    return out


def run_chars(para):
    """문단에 직접 속한 글자 칸들의 글자모양 번호 (표·글상자 안은 빼고)."""
    return [cp for cp, t in para.slots() if t]


def dom_char(para):
    sl = para.slots()
    if not sl:
        cps = re.findall(r'<hp:run charPrIDRef="(\d+)"', para.own())
        return cps[0] if cps else None
    return sl[para.dominant()][0]


def text_width(doc):
    """첫 구역의 글이 놓이는 너비 (HWPUNIT)."""
    return section_width(doc.sections[0].xml() if doc.sections else '')


def orientation(xml):
    """구역의 용지 방향: 'WIDELY'(세로) 또는 'NARROWLY'(가로). 설정이 없으면 None."""
    page = re.search(r'<hp:pagePr\b[^>]*>', xml)
    return H.attr(page.group(0), 'landscape', 'WIDELY') if page else None


def turn_setup(setup, want):
    """용지 설정(secPr)의 방향만 want 로 바꾼다. 여백은 그대로."""
    return re.sub(r'(<hp:pagePr\b[^>]*\blandscape=")\w+', lambda m: m.group(1) + want, setup, count=1)


def section_width(xml):
    page = re.search(r'<hp:pagePr\b[^>]*>', xml)
    mar = re.search(r'<hp:margin\b[^>]*>', xml[page.end():]) if page else None
    if not page or not mar:
        return None
    w, h = int(H.attr(page.group(0), 'width', '59528')), int(H.attr(page.group(0), 'height', '84188'))
    width = h if H.attr(page.group(0), 'landscape') == 'NARROWLY' else w
    m = mar.group(0)
    return width - int(H.attr(m, 'left', '0')) - int(H.attr(m, 'right', '0')) - int(H.attr(m, 'gutter', '0'))


def section_height(xml):
    """구역의 글이 놓이는 높이 (머리말·꼬리말 자리를 뺀 것, HWPUNIT)."""
    page = re.search(r'<hp:pagePr\b[^>]*>', xml)
    mar = re.search(r'<hp:margin\b[^>]*>', xml[page.end():]) if page else None
    if not page or not mar:
        return None
    w, h = int(H.attr(page.group(0), 'width', '59528')), int(H.attr(page.group(0), 'height', '84188'))
    height = w if H.attr(page.group(0), 'landscape') == 'NARROWLY' else h
    m = mar.group(0)
    return height - sum(int(H.attr(m, k, '0')) for k in ('top', 'bottom', 'header', 'footer'))


def is_box(table):
    return len(table.rows) == 1 and len(table.rows[0].cells) == 1


def cell_role(table, row_i, cell, nohead=False):
    first = H.flatten(table.rows[row_i].cells)[0] if table.rows[row_i].cells else None
    if row_i == 0 and not nohead and len(table.rows) > 1:
        return 'head'
    if first is not None and TOTAL_RE.match(first.text() or ''):
        return 'total'
    if cell.col == 0 and table.ncols > 2:
        return 'first'
    return 'cell'



NUM_TOKEN = re.compile(r'^\s*(?:(?P<roman>[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ])|(?P<digit>\d{1,2})|(?P<hangul>[가나다라마바사아자차카타파하])|(?P<circle>[①-⑳]))\s*(?P<tail>[.)]?)\s*$')
LEAD_MARK = re.compile(r'^\s*(?:(?P<roman>[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ])\s*\.|(?P<digit>\d{1,2})(?P<tail>[.)])(?!\d)|(?P<hangul>[가나다라마바사아자차카타파하])(?P<tail2>[.)])(?![가-힣])|(?P<circle>[①-⑳]))\s*')
ROMAN, HANGUL = 'ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ', '가나다라마바사아자차카타파하'
DECOR = re.compile(r'<hp:(tbl|rect|container|pic|ellipse|polygon|curve|arc|line)\b')


def token_value(kind, ch):
    if kind == 'roman':
        return ROMAN.index(ch) + 1
    if kind == 'digit':
        return int(ch)
    if kind == 'hangul':
        return HANGUL.index(ch) + 1
    return ord(ch) - 0x245F


def token_level(kind, tail):
    if kind == 'roman':
        return 'h1'
    if kind == 'circle':
        return 'h8'
    if kind == 'digit':
        return 'h4' if tail == ')' else 'h2'
    return 'h5' if tail == ')' else 'h3'


def format_token(sample, value):
    """견본 번호 칸의 글자(sample, 예: 'Ⅰ ', '01', '가')와 같은 꼴로 value 번째 번호를 쓴다."""
    m = NUM_TOKEN.match(sample)
    if not m:
        return str(value)
    kind = next(k for k in ('roman', 'digit', 'hangul', 'circle') if m.group(k))
    core = m.group(kind)
    if kind == 'roman':
        new = ROMAN[value - 1] if 1 <= value <= len(ROMAN) else str(value)
    elif kind == 'digit':
        new = ('%0' + str(len(core)) + 'd') % value if core.startswith('0') else str(value)
    elif kind == 'hangul':
        new = HANGUL[value - 1] if 1 <= value <= len(HANGUL) else str(value)
    else:
        new = chr(0x245F + value) if 1 <= value <= 20 else str(value)
    return sample[:m.start(kind)] + new + sample[m.end(kind):]


def slot_texts(xml):
    """XML 안의 모든 글자 칸 [(칸 번호, 글자)]. 빈 칸은 뺀다."""
    out = []
    for i, m in enumerate(H.SLOT_RE.finditer(xml)):
        t = H.unesc(re.sub(r'<[^>]+>', '', m.group(1) or ''))
        if t.strip():
            out.append((i, t))
    return out


def heading_component(p):
    """도형·표·그림으로 꾸민 제목 문단이면 {'level', 'value', 'title', 'num_slot', 'title_slot', 'extra', 'token'}."""
    x = p.xml()
    if not DECOR.search(x) or len(x) > 60000:
        return None
    ts = slot_texts(x)
    if not 1 <= len(ts) <= 4 or sum(len(t.strip()) for _, t in ts) > 80:
        return None
    num = None
    for i, t in ts:
        m = NUM_TOKEN.match(t)
        if m:
            kind = next(k for k in ('roman', 'digit', 'hangul', 'circle') if m.group(k))
            num = (i, t, kind, m.group(kind), m.group('tail'))
            break
    others = [(i, t) for i, t in ts if not num or i != num[0]]
    words = [(bool(re.search('[가-힣]', t)), len(t.strip()), -k, i, t) for k, (i, t) in enumerate(others) if len(H.WORD.findall(t)) >= 2]
    if not words:
        return None
    title_slot, title = max(words)[3], max(words)[4]
    combined = False
    if num is None:
        m = LEAD_MARK.match(title)
        if not m:
            return None
        kind = next(k for k in ('roman', 'digit', 'hangul', 'circle') if m.group(k))
        num = (title_slot, m.group(0), kind, m.group(kind), m.group('tail') or m.group('tail2') or '')
        title, combined = title[m.end():], True
    return {'level': token_level(num[2], num[4]), 'value': token_value(num[2], num[3]), 'title': title.strip(),
            'num_slot': num[0], 'title_slot': title_slot, 'token': num[1], 'combined': combined,
            'extra': [(i, t) for i, t in others if i != title_slot]}


def text_heading(p, role):
    """글로 쓴 제목 문단 '1. 목적' 에서 (번호, 제목)."""
    if role not in HEADS:
        return None
    m = LEAD_MARK.match(p.text())
    if not m:
        return None
    kind = next(k for k in ('roman', 'digit', 'hangul', 'circle') if m.group(k))
    title = p.text()[m.end():].strip()
    # 문장(…한다. …함, 쉼표·쌍점이 든 긴 글)은 제목이 아니라 번호 붙은 내용이다: 꾸민 제목으로 찍지 않는다
    if len(title) > (40 if role in ('h1', 'h2') else 22) or re.search(r'(다|함|음|임|됨)\.?$', title):
        return None
    return {'level': role, 'value': token_value(kind, m.group(kind)), 'title': title}


def has_child(paras, i, roles):
    """i 번 문단(번호 제목) 다음에 더 깊은 단계의 글이 오는가."""
    me = roles.get(paras[i].addr)
    for q in paras[i + 1:]:
        if not q.text().strip() and not q.tables:
            continue
        nxt = roles.get(q.addr, 'body')
        if nxt in HEADS and me in HEADS:
            return HEADS.index(nxt) > HEADS.index(me)
        return True
    return False


def fill_slots(xml, fills):
    """fills = {칸 번호: 새 글자}."""
    out, last = [], 0
    for i, m in enumerate(H.SLOT_RE.finditer(xml)):
        if i in fills:
            out.append(xml[last:m.start()])
            out.append('<hp:t>%s</hp:t>' % H.esc(fills[i]) if fills[i] else '<hp:t/>')
            last = m.end()
    out.append(xml[last:])
    return ''.join(out)


def stamps_of(doc):
    """견본에서 단계마다 가장 많이 쓴 제목 꾸밈. {단계: {'para': Para, 'info': …, 'count': n, 'addr'}}."""
    groups = collections.defaultdict(list)
    for s in doc.sections:
        for p in s.paras:
            info = heading_component(p)
            if info:
                x = p.xml()
                sig = (info['level'], tuple(sorted(collections.Counter(DECOR.findall(x)).items())), len(slot_texts(x)))
                groups[sig].append((p, info))
    best = {}
    page = page_height(doc)
    for sig, items in groups.items():
        lv = sig[0]
        score = (len(items), -sig[2])
        if lv not in best or score > best[lv]['score']:
            p, info = min(items, key=lambda x: len(x[1]['extra']))
            hs = [int(h) for h in re.findall(r'<hp:sz\b[^>]*\bheight="(\d+)"', p.xml())]
            best[lv] = {'para': p, 'info': info, 'count': len(items), 'addr': p.addr, 'score': score,
                        'page': bool(page and hs and max(hs) > page * 0.4)}
    return best


def page_height(doc):
    xml = doc.sections[0].raw if doc.sections else ''
    page = re.search(r'<hp:pagePr\b[^>]*>', xml)
    if not page:
        return None
    w, h = int(H.attr(page.group(0), 'width', '59528')), int(H.attr(page.group(0), 'height', '84188'))
    return w if H.attr(page.group(0), 'landscape') == 'NARROWLY' else h


# ───────────────────────── 견본의 모양표 ─────────────────────────

class Profile:
    """견본에서 역할마다 가장 많이 쓴 모양."""

    def __init__(self, doc):
        self.doc, self.defs = doc, Defs(doc)
        votes = collections.defaultdict(collections.Counter)
        leads = collections.defaultdict(collections.Counter)
        cells = collections.defaultdict(collections.Counter)
        tbls, boxes = collections.Counter(), collections.Counter()
        titles = []
        self.width = text_width(doc)
        self.height = section_height(doc.sections[0].xml()) if doc.sections else None
        self.counts = collections.Counter()
        self.total = sum(len(s.paras) for s in doc.sections)

        def prose(p, weight_box=False):
            t = p.text()
            if not t.strip():
                return
            para, style, char = H.attr(p.open, 'paraPrIDRef'), H.attr(p.open, 'styleIDRef', '0'), dom_char(p)
            if char is None or self.defs.para(para)['auto']:
                return                        # 자동 번호·글머리표 문단은 모양표에 넣지 않는다 (번호 글자가 없어 역할을 알 수 없다)
            r = role_of(t)
            self.counts[r] += 1
            votes[r][(para, style, char)] += len(t.strip())
            leads[(r, para, style, char)][lead_of(t)] += 1
            if 3 <= len(t.strip()) <= 60:
                titles.append((self.defs.char(char)['size'], len(titles), (para, style, char), lead_of(t)))

        self.stamps = stamps_of(doc)
        for s in doc.sections:
            for p in s.paras:
                if heading_component(p):
                    continue
                prose(p)
                for t in p.tables:
                    self._table(t, prose, cells, tbls, boxes)
        self.roles = {}
        for r, c in votes.items():
            key = c.most_common(1)[0][0]
            self.roles[r] = {'para': key[0], 'style': key[1], 'char': key[2], 'lead': leads[(r,) + key].most_common(1)[0][0],
                             'weight': sum(c.values())}
        body = self.roles.get('body')
        if titles:
            big = max(titles)
            if not body or big[0] >= self.defs.char(body['char'])['size'] * 1.3:
                self.roles['title'] = {'para': big[2][0], 'style': big[2][1], 'char': big[2][2], 'lead': big[3], 'weight': 1}
        if 'body' not in self.roles:
            any_role = next(iter(self.roles.values()), None)
            if any_role is None:
                raise RestyleError('견본에서 글이 든 문단을 찾지 못했습니다. 글과 표가 든 견본을 주세요.')
            self.roles['body'] = dict(any_role)
        self.cells = {}
        main = cells['cell'].most_common(1)[0][0] if cells.get('cell') else None
        for r, c in cells.items():
            if r in ('first', 'total', 'head') and main is not None:
                # 첫 열·합계 행의 모양은 본문 칸 모양을 쓴 표에서만 고른다. 다른 표에서 따로 고르면
                # 한 표 안에 글꼴과 크기가 섞인다 (첫 열만 명조 10pt, 나머지는 고딕 12pt 처럼).
                c = collections.Counter()
                for mt in getattr(self, '_pertable', []):
                    if main in mt.get('cell', {}):
                        c.update(mt.get(r, {}))
                if not c:
                    continue
            key = c.most_common(1)[0][0]
            self.cells[r] = {'border': key[0], 'para': key[1], 'style': key[2], 'char': key[3]}
        self.table = self._pick_table(tbls)
        self.box = self._pick_table(boxes)

    def _pick_table(self, counter):
        if not counter:
            return None
        bf, margin, cmargin = counter.most_common(1)[0][0]
        return {'border': bf, 'inMargin': margin, 'cellMargin': cmargin}

    def _table(self, t, prose, cells, tbls, boxes):
        inm = re.search(r'<hp:inMargin\b[^>]*/>', t.prefix)
        if is_box(t):
            c = t.rows[0].cells[0]
            cm = re.search(r'<hp:cellMargin\b[^>]*/>', c.suffix)
            boxes[(H.attr(t.prefix, 'borderFillIDRef'), inm.group(0) if inm else '', cm.group(0) if cm else '')] += 1
            cells[('box')][(H.attr(c.prefix, 'borderFillIDRef'), '', '', '')] += 1
            for p in c.paras:
                prose(p)
                for t2 in p.tables:
                    self._table(t2, prose, cells, tbls, boxes)
            return
        if len(t.rows) < 2 or t.ncols < 2:
            return                            # 한 줄짜리 표는 대개 꾸밈이라 표 모양표에 넣지 않는다
        cm = None
        mine = collections.defaultdict(collections.Counter)
        if not hasattr(self, '_pertable'):
            self._pertable = []
        self._pertable.append(mine)
        for ri, row in enumerate(t.rows):
            for c in row.cells:
                cm = cm or re.search(r'<hp:cellMargin\b[^>]*/>', c.suffix)
                role = cell_role(t, ri, c)
                ps = [p for p in c.paras if p.text().strip()]
                p = ps[0] if ps else (c.paras[0] if c.paras else None)
                char = dom_char(p) if p is not None else None
                if p is not None and char is not None:
                    # 칸 수가 아니라 글의 양으로 센다: 칸이 많고 글이 짧은 시간표 같은 표가 모양을 정하지 않게
                    key = (H.attr(c.prefix, 'borderFillIDRef'), H.attr(p.open, 'paraPrIDRef'), H.attr(p.open, 'styleIDRef', '0'), char)
                    cells[role][key] += len(c.text().strip()) + 1
                    mine[role][key] += len(c.text().strip()) + 1
                for q in c.paras:
                    for t2 in q.tables:
                        self._table(t2, prose, cells, tbls, boxes)
        if len(t.rows) >= 2 and t.ncols >= 2:
            tbls[(H.attr(t.prefix, 'borderFillIDRef'), inm.group(0) if inm else '', cm.group(0) if cm else '')] += len(t.xml()) // 1000 + 1

    def cell(self, role):
        for r in {'head': ['head', 'cell'], 'total': ['total', 'head', 'cell'], 'first': ['first', 'cell'],
                  'cell': ['cell', 'first', 'head']}.get(role, [role]):
            if r in self.cells and self.cells[r].get('para'):
                return self.cells[r]
        return None

    def describe(self, key):
        r = self.roles[key]
        c, p = self.defs.char(r['char']), self.defs.para(r['para'])
        bits = ['%s %gpt' % (c['font'] or '?', c['size'])]
        if c['bold']:
            bits.append('굵게')
        bits.append({'CENTER': '가운데', 'RIGHT': '오른쪽', 'LEFT': '왼쪽', 'JUSTIFY': '양쪽', 'DISTRIBUTE': '배분'}.get(p['align'], p['align']))
        if p['left'] or p['indent']:
            bits.append('왼쪽 %gmm 들여쓰기 %gmm' % (round(p['left'] / 283.465, 1), round(p['indent'] / 283.465, 1)))
        if r['lead']:
            bits.append('앞 칸 %d' % r['lead'])
        if p['line']:
            bits.append('줄 간격 %s' % p['line'])
        return ', '.join(bits)

    def report(self):
        out = ['견본의 모양표 (역할마다 가장 많이 쓴 모양)']
        order = ['title'] + HEADS + BULLETS + ['sym', 'note', 'body']
        for k in order:
            if k in self.roles:
                out.append('  %-8s %s' % (ROLE_NAMES[k], self.describe(k)))
        for k in ('head', 'first', 'total', 'cell'):
            if k in self.cells:
                c = self.cells[k]
                ch = self.defs.char(c['char'])
                fill = self._fill(c['border'])
                out.append('  표 %-6s %s %gpt%s%s' % (CELL_NAMES[k], ch['font'] or '?', ch['size'], ', 굵게' if ch['bold'] else '',
                                                     ', 바탕 %s' % fill if fill else ''))
        if self.box:
            out.append('  칸 하나짜리 표(글상자처럼 쓴 표)의 모양도 있음')
        return '\n'.join(out)

    def _fill(self, bf):
        x = self.defs.get('borderFill', bf)
        m = re.search(r'<hc:winBrush faceColor="([^"]*)"', x)
        return m.group(1).upper() if m and m.group(1).lower() != 'none' else ''


# ───────────────────────── 대상의 역할 ─────────────────────────

def auto_role(defs, para_id):
    """자동 번호·글머리표 문단의 역할 (번호 글자가 본문에 없다)."""
    x = defs.get('paraPr', para_id)
    h = re.search(r'<hh:heading type="(\w+)" idRef="\d+" level="(\d+)"', x)
    if not h or h.group(1) == 'NONE':
        return None
    lv = int(h.group(2))
    return BULLETS[min(lv, 3)] if h.group(1) == 'BULLET' else HEADS[min(lv + 1, 7)]


def is_deco(table):
    """글이 몇 자 안 되는 짧은 표 (제목 상자, 꾸밈 띠). 표 모양을 입히지 않고 그대로 둔다."""
    if is_box(table) or len(table.rows) > 3:
        return False
    ts = slot_texts(table.xml())
    return len(ts) <= 3 and sum(len(t.strip()) for _, t in ts) <= 80


def promote_boxes(target, roles, heads):
    """번호 제목 없이 □ 로 큰 묶음을 나눈 문서(개조식 보고서): 아래에 ○·- 가 딸린 짧은 □ 줄을 큰 제목으로 본다.
    견본의 꾸민 제목에 찍을 수 있도록 차례대로 번호를 매겨 heads 에 넣는다."""
    tops = [p for s in target.sections for p in s.paras]
    if any(roles.get(p.addr) in HEADS for p in tops):
        return
    boxes = [i for i, p in enumerate(tops) if roles.get(p.addr) == 'b1']
    if len(boxes) < 2:
        return
    n = 0
    for i in boxes:
        p = tops[i]
        title = re.sub(r'^\s*[□■]\s*', '', p.text()).strip()
        nxt = next((q for q in tops[i + 1:] if q.text().strip() or q.tables), None)
        if not title or len(title) > 30 or nxt is None or roles.get(nxt.addr) == 'b1':
            continue
        n += 1
        roles[p.addr] = 'h1'
        heads[p.addr] = {'level': 'h1', 'value': n, 'title': title, 'promoted': True}


def plan_roles(target, overrides=None):
    """대상의 최상위 문단(과 칸 하나짜리 표 안 문단)마다 역할.
    돌려주는 것: ({주소: 역할}, {표 주소: head|nohead|box|keep}, {주소: 꾸민 제목 정보}, 견본 꾸밈 고친 것)."""
    defs = Defs(target)
    roles, tables, heads = {}, {}, {}
    sizes = []

    def table_kind(tb):
        return 'box' if is_box(tb) else ('keep' if is_deco(tb) else 'head')

    def visit(p, top):
        t = p.text()
        roles[p.addr] = auto_role(defs, H.attr(p.open, 'paraPrIDRef')) or role_of(t)
        if t.strip() and top:
            ch = dom_char(p)
            if ch is not None:
                sizes.append((defs.char(ch)['size'], -len(sizes), p.addr, len(t.strip())))
        for tb in p.tables:
            tables[tb.addr] = table_kind(tb)
            if is_box(tb):
                for q in tb.rows[0].cells[0].paras:
                    visit(q, top)
            else:
                for row in tb.rows:
                    for c in row.cells:
                        for q in c.paras:
                            for t2 in q.tables:
                                tables[t2.addr] = table_kind(t2)

    for s in target.sections:
        for p in s.paras:
            info = heading_component(p)
            if info:
                heads[p.addr] = info
                roles[p.addr] = info['level']
                for tb in p.tables:
                    tables[tb.addr] = 'keep'
                continue
            visit(p, True)
    # 문서 제목: 앞쪽 15문단 가운데 본문보다 확실히 큰 글자의 짧은 문단 하나
    body = collections.Counter()
    for size, _, addr, n in sizes:
        body[size] += n
    if sizes and body:
        base = body.most_common(1)[0][0]
        early = [x for x in sizes[:15] if x[3] <= 60 and x[0] >= base * 1.3]
        if early:
            roles[max(early)[2]] = 'title'
    promote_boxes(target, roles, heads)
    stamp_fix = {}
    for k, v in (overrides or {}).items():
        if k == 'stamp':
            if not isinstance(v, dict) or any(lv not in HEADS for lv in v):
                raise RestyleError('"stamp" 에는 {"h1": "견본 주소" 또는 null} 처럼 단계마다 견본의 꾸민 제목 주소를 적습니다.')
            stamp_fix = v
        elif k in tables or re.search(r'\.t\d+$', k):
            if v not in ('head', 'nohead', 'box', 'keep'):
                raise RestyleError('%s: 표의 역할은 head, nohead, box, keep 가운데 하나입니다 (%s).' % (k, v))
            tables[k] = v
        else:
            if v not in ROLE_NAMES:
                raise RestyleError('%s: 모르는 역할입니다 (%s). 쓸 수 있는 것: %s' % (k, v, ', '.join(ROLE_NAMES)))
            roles[k] = v
    return roles, tables, heads, stamp_fix


def pick_stamps(profile, fix, roles=None):
    """견본의 꾸민 제목 (자동으로 찾은 것에 역할.json 의 "stamp" 를 더한다).
    한 쪽을 다 차지하는 꾸밈(장 표지)은 대상의 큰 단계마다 글이 넉넉할 때(평균 25문단 이상)만 쓴다."""
    st = dict(profile.stamps)
    if roles is not None:
        vals = list(roles.values())
        for lv, one in list(st.items()):
            if one.get('page') and lv not in fix:
                n = vals.count(lv) if lv in vals else 0
                if not n or len(vals) / float(n) < 25:
                    del st[lv]
    for lv, addr in fix.items():
        if addr is None:
            st.pop(lv, None)
            continue
        try:
            p = profile.doc.find(addr)
        except H.EditError:
            p = None
        info = heading_component(p) if isinstance(p, H.Para) else None
        if info is None:
            raise RestyleError('%s: 견본의 이 주소에서 번호와 제목이 든 꾸밈을 찾지 못했습니다.' % addr)
        st[lv] = {'para': p, 'info': info, 'count': 1, 'addr': addr}
    return st


def level_offset(profile, roles, stamps, total):
    """대상의 가장 큰 제목 단계를 견본의 몇 번째 단계에 맞출지.
    제목 하나에 딸린 문단 수가 가장 비슷한 단계로 맞춘다 (짧은 계획서의 Ⅰ.을 두꺼운 책의 장 표지로 만들지 않게)."""
    import math
    have = set(profile.roles) | set(stamps or ())
    src = [lv for lv in HEADS if lv in have]
    tgt = [lv for lv in HEADS if lv in set(roles.values())]
    if len(src) < 2 or not tgt or not total:
        return 0
    n = list(roles.values()).count(tgt[0])
    size = total / float(max(n, 1))

    def src_size(lv):
        c = profile.counts.get(lv, 0) + (stamps[lv]['count'] if stamps and lv in stamps else 0)
        return profile.total / float(max(c, 1))
    return min(range(min(3, len(src))), key=lambda o: (abs(math.log(src_size(src[o]) / size)), o))


def stamp_roles(rmap, roles, stamps):
    """꾸민 제목을 찍을 대상 단계. 견본의 꾸밈 하나에는 대상의 단계 하나만 (가장 큰 것) 맞춘다.
    여러 단계가 한 꾸밈으로 모이면 그 아래 단계는 글 모양만 입힌다."""
    out, taken = set(), set()
    for r in HEADS:
        if r in set(roles.values()) and rmap.get(r) in (stamps or {}) and rmap[r] not in taken:
            out.add(r)
            taken.add(rmap[r])
    return out


def keep_depth(profile, out, chain):
    """깊은 단계일수록 더 들여 쓰이게: 견본에서 고른 모양이 윗단계보다 덜 들여 쓰였으면,
    윗단계보다 더 들여 쓰인 견본의 다른 글 모양 가운데 가장 가까운 것으로 바꾼다."""
    left = lambda r: profile.defs.para(profile.roles[r]['para'])['left'] if r in profile.roles else None
    size = lambda r: profile.defs.char(profile.roles[r]['char'])['size'] if r in profile.roles else 0
    prev = None
    for r in chain:
        cur = out.get(r)
        if cur not in profile.roles:
            continue
        if prev is not None and left(cur) <= prev:
            ok = lambda x: x in profile.roles and left(x) > prev and abs(size(x) - size(cur)) <= 1.5
            # 기호 모양을 먼저 찾고, 없으면 작은 번호 단계(1) 아래)의 글 모양을 빌린다
            pool = [x for x in BULLETS + ['sym'] if ok(x)] or [x for x in HEADS[3:] if ok(x)]
            if pool:
                out[r] = cur = min(pool, key=lambda x: left(x))
        prev = left(cur)


def role_map(profile, roles, stamps=None, total=None, fixed=False):
    """대상의 역할 → 견본의 역할. 같은 기호가 견본에 없으면 단계 순서로 맞춘다."""
    have = set(profile.roles) | set(stamps or ())
    out = {}
    used = set(roles.values())
    off = 0 if fixed else level_offset(profile, roles, stamps, total)   # 사람이 꾸민 제목을 정했으면 단계를 옮기지 않는다
    for group in (HEADS, BULLETS):
        src = [r for r in group if r in have]
        tgt = [r for r in group if r in used]
        for i, r in enumerate(tgt):
            if group is HEADS and off and src:
                out[r] = src[min(i + off, len(src) - 1)]
            elif r in have:
                out[r] = r
            elif src:
                out[r] = src[min(i, len(src) - 1)]
                # 견본이 ○ 대신 기호 글꼴의 글머리표(그 밖의 기호)를 주로 썼으면 그 모양이 더 가깝다
                if group is BULLETS and 'sym' in profile.roles and \
                        profile.roles['sym']['weight'] > profile.roles.get(out[r], {}).get('weight', 0):
                    out[r] = 'sym'
            elif group is BULLETS and 'sym' in profile.roles:
                out[r] = 'sym'
            else:
                out[r] = 'body'
    keep_depth(profile, out, [r for r in BULLETS if r in used])
    for r in ('sym', 'note'):
        out[r] = r if r in have else ('b1' if r == 'sym' and 'b1' in have else 'body')
    # 견본에 문서 제목 모양이 없으면(표지 그림 속 제목 등) 대상 제목의 모양을 그대로 둔다: 작은 제목 모양을 씌우면 제목이 묻힌다
    out['title'] = 'title' if 'title' in have else 'keep'
    out['body'] = 'body'
    return out


# ───────────────────────── 입히기 ─────────────────────────

class FastMerger(M.Merger):
    """같은 정의를 찾을 때 header 전체를 매번 훑지 않도록 목록을 기억해 둔다."""

    def __init__(self, dst, src):
        M.Merger.__init__(self, dst, src)
        self._known = {}

    def add(self, tag, xml):
        known = self._known.get(tag)
        if known is None:
            known = self._known[tag] = {}
            for k, x in M.items(self.hd, tag):
                known.setdefault(M.strip_id(x), k)
        key = M.strip_id(xml)
        if key not in known:
            # 받는 header 에 같은 것이 없다는 것을 이미 알므로, 원래 add 의 중복 찾기는 바로 끝나게 하고 덧붙이기만 한다
            known[key] = M.Merger.add(self, tag, xml)
        return known[key]


class Painter:
    def __init__(self, src_path, tgt_path):
        self.out = H.Document(src_path)
        self.target = H.Document(tgt_path)
        # 대상 구역에 개요 번호 모양이 없으면 한글은 개요 문단에 번호를 찍지 않는다. 견본의 구역 설정을 쓰면
        # 견본의 개요 번호가 찍히므로, 이때 대상의 개요 문단은 번호 없는 문단으로 옮긴다.
        self.tgt_outline = outline_levels(self.target)
        self.profile = Profile(H.Document(src_path))
        self.defs = Defs(self.out)
        self.mg = FastMerger(self.out, self.target)
        self.notes = []
        self.blanked = []
        self.count = collections.Counter()
        self.sizes = collections.Counter()      # (대상 본문 글자 크기, 입힌 크기) → 글자 수

    def text_spec(self, role):
        """글 문단에 쓸 견본 모양. 맞춘 단계가 꾸민 제목으로만 있으면 같은 무리의 가까운 글 모양으로."""
        want = self.rmap.get(role, 'body')
        roles = self.profile.roles
        if want in roles:
            return roles[want]
        for group in (HEADS, BULLETS):
            if want in group:
                i = group.index(want)
                near = [r for r in group[i:] + group[:i][::-1] if r in roles]
                if near:
                    return roles[near[0]]
        return roles['body']

    # 모양의 변형 (굵게, 정렬 등을 대상에서 가져온 것)
    def char_variant(self, base, want):
        x = self.defs.get('charPr', base)
        if not x:
            return base
        have = self.defs.char(base)
        if have['bold'] != want['bold']:
            x = x.replace('<hh:bold/>', '') if have['bold'] else re.sub(r'(<hh:offset\b[^>]*/>)', r'\1<hh:bold/>', x, count=1)
        if have['italic'] != want['italic']:
            x = x.replace('<hh:italic/>', '') if have['italic'] else re.sub(r'(<hh:offset\b[^>]*/>)', r'\1<hh:italic/>', x, count=1)
        if have['under'] != want['under'] and '<hh:underline' in x:
            x = re.sub(r'(<hh:underline type=")\w+', r'\g<1>%s' % want['under'], x, count=1)
        if have['color'] != want['color']:
            x = re.sub(r'\btextColor="[^"]*"', 'textColor="%s"' % want['color'], x, count=1)
        if x == self.defs.get('charPr', base):
            return base
        return self.mg.add('charPr', x)

    def para_variant(self, base, align=None, heading=None, margin_of=None, keep_next=False):
        x = self.defs.get('paraPr', base)
        if not x:
            return base
        y = x
        if keep_next:                                 # 제목이 쪽 끝에 홀로 남지 않게 다음 문단과 붙인다
            y = re.sub(r'(<hh:breakSetting\b[^>]*\bkeepWithNext=")0"', r'\g<1>1"', y)
        if margin_of:                                 # 들여쓰기·여백은 다른 문단 모양(margin_of) 것으로
            mine = re.findall(r'<hh:margin\b.*?</hh:margin>', self.defs.get('paraPr', margin_of) or '', re.S)
            theirs = re.findall(r'<hh:margin\b.*?</hh:margin>', y, re.S)
            if mine and len(mine) == len(theirs):
                it = iter(mine)
                y = re.sub(r'<hh:margin\b.*?</hh:margin>', lambda m: next(it), y, flags=re.S)
        if align:
            y = re.sub(r'(<hh:align horizontal=")\w+', r'\g<1>%s' % align, y, count=1)
        if heading:
            y = re.sub(r'<hh:heading\b[^>]*/>', heading, y, count=1)
        return base if y == x else self.mg.add('paraPr', y)

    def paint_runs(self, q, base_char):
        """문단에 직접 속한 글자 칸의 글자모양을 바꾼다. 대상에서 문단의 주된 모양과 달랐던 칸은 그 차이를 남긴다."""
        dom = dom_char(q)
        dom_attr = self.defs.char(dom) if dom else None
        # 기호 글꼴로 찍은 글머리표(사용자 정의 영역 글자)는 대상의 글자모양을 그대로 둔다. 글꼴이 바뀌면 다른 글자로 보인다.
        cache = {cp: cp for cp, t in q.slots() if re.search(r'[\ue000-\uf8ff]', t) and not H.WORD.search(t)}

        def repl(m):
            cp = m.group(1)
            if cp not in cache:
                if dom_attr is None or cp == dom:
                    cache[cp] = base_char
                else:
                    a = self.defs.char(cp)
                    keep = {k: a[k] if a[k] != dom_attr[k] else self.defs.char(base_char)[k] for k in ('bold', 'italic', 'under', 'color')}
                    cache[cp] = self.char_variant(base_char, keep)
            return '<hp:run charPrIDRef="%s"' % cache[cp]
        q.parts = [re.sub(r'<hp:run charPrIDRef="(\d+)"', repl, p) if isinstance(p, str) else p for p in q.parts]
        q.close = q.close

    def set_lead(self, q, n):
        """첫 글자 앞의 띄어쓰기를 견본처럼 n 칸으로. 띄어쓰기만 든 앞쪽 글자 칸은 비운다."""
        for i, part in enumerate(q.parts):
            if not isinstance(part, str):
                return
            out, last, done = [], 0, False
            for m in H.SLOT_RE.finditer(part):
                inner = m.group(1) or ''
                if not inner:
                    continue
                if re.fullmatch(r'[ \u3000]+', inner):
                    out.append(part[last:m.start()] + '<hp:t/>')
                    last = m.end()
                    continue
                new = ' ' * n + LEAD_RE.sub('', inner)
                out.append(part[last:m.start()] + '<hp:t>%s</hp:t>' % new)
                last, done = m.end(), True
                break
            q.parts[i] = ''.join(out) + part[last:]
            if done:
                return

    def paint_para(self, q, role, cell=None):
        """문단 하나에 역할의 모양을 입힌다. cell 이면 표 칸의 모양표를 쓴다."""
        if cell is not None:
            spec, lead = cell, None
        else:
            if self.rmap.get(role) == 'keep':
                return
            spec = self.text_spec(role)
            lead = spec['lead'] if role not in ('body', 'title') else None   # 본문은 대상의 띄어쓰기를 그대로 둔다
        if not q.text().strip() and (q.tables or '<hp:pic' in q.own() or '<hp:container' in q.own()):
            # 글 없이 표·그림만 든 문단은 대상의 문단 모양을 둔다. 견본 본문의 줄 간격(예: 160%)을 입히면
            # 한글이 글자처럼 놓인 표 높이의 160% 를 한 줄로 잡아, 쪽에 안 들어간 표가 다음 쪽으로 밀린다.
            return
        mine = self.defs.para(H.attr(q.open, 'paraPrIDRef'))
        base = self.defs.para(spec['para'])
        align = mine['align'] if (role != 'title' and mine['align'] in ('CENTER', 'RIGHT', 'DISTRIBUTE')
                                  and mine['align'] != base['align']) else None
        if cell is not None and mine['align'] != base['align']:
            align = mine['align']                     # 표 칸은 대상의 정렬을 그대로 둔다 (숫자 오른쪽 맞춤 등)
        if q.text().strip() and (align or base['align']) in ('JUSTIFY', 'DISTRIBUTE') and self.wide_inline(q):
            # 글 뒤에 글자처럼 놓인 넓은 표·그림이 오면 한글은 그 앞에서 줄을 넘기고, 양쪽 맞춤이면
            # 넘긴 줄의 글자 사이를 크게 벌린다 ("(장소     및     시간)"). 이런 문단만 왼쪽 맞춤으로 둔다.
            align = 'LEFT'
        # 자동 번호: 대상에서 번호가 보이던 문단만 번호를 둔다. 서식을 입히면서 번호가 새로 생기거나
        # 두 번 찍히면 글이 바뀐 것과 같다.
        NONE = '<hh:heading type="NONE" idRef="0" level="0"/>'
        lv = re.search(r'level="(\d+)"', mine['heading'] or '')
        shown = mine['auto'] and ('type="OUTLINE"' not in mine['heading'] or (lv and int(lv.group(1)) in self.tgt_outline))
        if not shown or not q.text().strip() or OWN_NUMBER.match(q.text().strip()):
            # 번호가 안 보이던 문단, 빈 줄, 글에 "5. " "Ⅲ. " 같은 번호를 이미 적은 문단 ("E. 5. 개발 환경" 처럼 겹치지 않게)
            heading = NONE if (mine['auto'] or base['auto']) else None
        else:
            heading = mine['heading']
        # 견본의 모양이 크게 내어 쓴 것(예: "일 시 : " 뒤에 줄을 맞춘 -37mm)이면 그 글에만 맞는 들여쓰기다.
        # 긴 글에 입히면 둘째 줄부터 크게 밀리므로, 이때는 대상 문단의 들여쓰기를 둔다.
        keep_margin = base['indent'] < -3400 and abs(mine['indent'] - base['indent']) > 850
        para = self.para_variant(spec['para'], align, heading, H.attr(q.open, 'paraPrIDRef') if keep_margin else None,
                                 keep_next=cell is None and role in HEAD_ROLES and bool(q.text().strip()))
        q.open = H.set_attr(q.open, 'hp:p', 'paraPrIDRef', para)
        q.open = H.set_attr(q.open, 'hp:p', 'styleIDRef', spec['style'])
        if role == 'body' and cell is None and dom_char(q):
            self.sizes[(self.defs.char(dom_char(q))['size'], self.defs.char(spec['char'])['size'])] += len(q.text().strip())
        self.paint_runs(q, spec['char'])
        if lead is not None and q.text().strip():
            self.set_lead(q, lead)
        self.count[role if cell is None else 'cell'] += 1

    def wide_inline(self, q):
        """문단 안에 글 너비의 40% 가 넘는, 글자처럼 놓인 표·그림이 있는가."""
        sw = getattr(self, 'cur_width', None) or self.profile.width
        if not sw:
            return False
        for m in re.finditer(r'<hp:(?:tbl|pic|container)\b.*?<hp:sz\b[^>]*\bwidth="(\d+)".*?<hp:pos\b[^>]*treatAsChar="1"', q.own() + ''.join(t.prefix for t in q.tables), re.S):
            if int(m.group(1)) > 0.4 * sw:
                return True
        return False

    def scale_table(self, t, tgt_width):
        """대상에서 글 너비에 대해 차지하던 비율대로, 견본의 글 너비에 맞춘다."""
        self.fit_height(t)
        sw = getattr(self, 'cur_width', None) or self.profile.width     # 가로로 돌린 구역이면 그 구역의 글 너비
        sz = re.search(r'<hp:sz\b[^>]*\bwidth="(\d+)"', t.prefix)
        if not sw or not tgt_width or not sz:
            return
        w = int(sz.group(1))
        want = min(w / float(tgt_width), 1.0) * sw
        if abs(want - w) < 200:
            return
        self.apply_scale(t, want / w)
        self.count['scaled'] += 1

    def fit_height(self, t):
        """한 줄짜리 표(표지·글상자 같은 것)가 견본 쪽의 글 높이보다 높으면 쪽에 들어가게 높이를 줄인다.
        줄이 여럿인 표는 한글이 쪽마다 나눠 싣으므로 두지만, 한 줄은 나눌 수 없어 통째로 다음 쪽으로 밀린다."""
        room = getattr(self, 'cur_height', None) or self.profile.height
        sz = re.search(r'<hp:sz\b[^>]*\bheight="(\d+)"', t.prefix)
        if not room or not sz or len(t.rows) != 1:
            return
        h = int(sz.group(1))
        limit = room - 1700                      # 문단 위아래 간격과 줄 하나 몫(약 6mm)을 남긴다
        if h <= limit:
            return
        f = limit / float(h)
        sc = lambda m: '%s%d' % (m.group(1), round(int(m.group(2)) * f))
        t.prefix = re.sub(r'(<hp:sz\b[^>]*\bheight=")(\d+)', sc, t.prefix, count=1)
        for c in t.rows[0].cells:
            c.suffix = re.sub(r'(<hp:cellSz\b[^>]*\bheight=")(\d+)', sc, c.suffix)
            c.prefix = re.sub(r'(<hp:cellSz\b[^>]*\bheight=")(\d+)', sc, c.prefix)
        self.count['shortened'] += 1

    def apply_scale(self, t, f):
        """표와 그 안의 표의 너비를 f 배로."""
        def sc(m):
            return '%s%d' % (m.group(1), round(int(m.group(2)) * f))
        t.prefix = re.sub(r'(<hp:sz\b[^>]*\bwidth=")(\d+)', sc, t.prefix, count=1)
        for row in t.rows:
            for c in row.cells:
                c.suffix = re.sub(r'(<hp:cellSz\b[^>]*\bwidth=")(\d+)', sc, c.suffix)
                c.prefix = re.sub(r'(<hp:cellSz\b[^>]*\bwidth=")(\d+)', sc, c.prefix)
                for q in c.paras:
                    for t2 in q.tables:
                        self.apply_scale(t2, f)

    def paint_table(self, t, how, tgt_width, roles):
        if how == 'keep':
            self.count['kept_table'] += 1
            self.scale_table(t, tgt_width)          # 모양은 그대로 두어도 너비는 견본의 여백 안에 맞춘다
            return
        box = how == 'box' or (how == 'head' and is_box(t))
        look = self.profile.box if box else self.profile.table
        if box and look is None:
            look = None
        if look:
            t.prefix = H.set_attr(t.prefix, 'hp:tbl', 'borderFillIDRef', look['border'])
            if look['inMargin']:
                t.prefix = re.sub(r'<hp:inMargin\b[^>]*/>', look['inMargin'], t.prefix, count=1)
        self.scale_table(t, tgt_width)
        if box:
            c = t.rows[0].cells[0]
            bc = self.profile.cells.get('box')
            if bc and look:
                c.prefix = H.set_attr(c.prefix, 'hp:tc', 'borderFillIDRef', bc['border'])
            for q in c.paras:
                self.paint_para(q, roles.get(q.addr, role_of(q.text())))
                for t2 in q.tables:
                    self.paint_table(t2, self.tables.get(t2.addr, 'head'), None, roles)
            self.count['box'] += 1
            return
        for ri, row in enumerate(t.rows):
            for c in row.cells:
                role = cell_role(t, ri, c, nohead=(how == 'nohead'))
                spec = self.profile.cell(role)
                if spec is None:
                    continue
                c.prefix = H.set_attr(c.prefix, 'hp:tc', 'borderFillIDRef', spec['border'])
                if look and look.get('cellMargin') and '<hp:cellMargin' in c.suffix:
                    c.suffix = re.sub(r'<hp:cellMargin\b[^>]*/>', look['cellMargin'], c.suffix, count=1)
                for q in c.paras:
                    self.paint_para(q, role, cell=spec)
                    for t2 in q.tables:
                        self.paint_table(t2, self.tables.get(t2.addr, 'head'), None, roles)
        self.count['table'] += 1

    def convert(self, xml):
        """대상 문단을 견본의 번호로. 머리말·꼬리말은 그 자리에 남기고, 견본에 쪽 번호가 있으면 대상의 쪽 번호는 뺀다."""
        xml = H.SETUP_RE.sub('', xml)
        xml = H.LINESEG_RE.sub('', xml)
        if self.src_pagenum:
            xml = re.sub(r'<hp:ctrl><hp:pageNum\b[^>]*/></hp:ctrl>', '', xml)
        if re.search(r'<hp:ctrl><hp:(header|footer)\b', xml):
            self.count['header'] += len(re.findall(r'<hp:ctrl><hp:(?:header|footer)\b', xml))
        rules = (('paraPrIDRef', self.mg.parapr), ('styleIDRef', self.mg.style), ('charPrIDRef', self.mg.charpr),
                 ('borderFillIDRef', self.mg.border), ('binaryItemIDRef', self.mg.binary))
        for name, fn in rules:
            xml = re.sub(r'\b%s="([^"]+)"' % name, lambda m, name=name, fn=fn: '%s="%s"' % (name, fn(m.group(1))), xml)
        return H.fresh_ids(xml)

    # 머리말·꼬리말
    def carry_header(self, first_paras):
        """대상의 머리말·꼬리말을 견본의 번호로 옮기고, 견본의 쪽 번호를 쓴다."""
        src_first = self.out.sections[0].paras[0].own() if self.out.sections[0].paras else ''
        page = [m.group(0) for m in H.CARRY_RE.finditer(src_first) if 'pageNum' in m.group(0)[:30]]
        hf = []
        for p in first_paras:
            for m in H.CARRY_RE.finditer(p.own()):
                if 'pageNum' in m.group(0)[:30]:
                    if not page:
                        page.append(m.group(0))
                    continue
                xml = m.group(0)
                rules = (('paraPrIDRef', self.mg.parapr), ('styleIDRef', self.mg.style), ('charPrIDRef', self.mg.charpr),
                         ('borderFillIDRef', self.mg.border), ('binaryItemIDRef', self.mg.binary))
                for name, fn in rules:
                    xml = re.sub(r'\b%s="([^"]+)"' % name, lambda mm, name=name, fn=fn: '%s="%s"' % (name, fn(mm.group(1))), xml)
                hf.append(H.fresh_ids(xml))
        if hf:
            self.count['header'] += len(hf)
        return ''.join(hf) + ''.join(page)

    def stamp(self, st, value, title):
        """견본의 꾸민 제목을 복제해 번호와 제목을 넣는다. 그 밖의 글자(영문 학교 이름 등)는 지운다."""
        info = st['info']
        x = st['para'].xml()
        x = H.SETUP_RE.sub('', x)
        x = H.CARRY_RE.sub('', x)
        x = H.LINESEG_RE.sub('', x)
        if info['combined']:
            fills = {info['title_slot']: format_token(info['token'], value) + title}
        else:
            src_title = dict(slot_texts(x)).get(info['title_slot'], '')
            fills = {info['num_slot']: format_token(info['token'], value), info['title_slot']: LEAD_RE.match(src_title).group(0) + title
                     if LEAD_RE.match(src_title) else title}
        for i, t in info['extra']:
            fills[i] = ''
            if t.strip() not in self.blanked:
                self.blanked.append(t.strip())
        q = H.Para(H.fresh_ids(fill_slots(x, fills)))
        cur = H.attr(q.open, 'paraPrIDRef')
        # 번호 없는 제목(차례, 참고문헌 등)에 견본의 자동 번호가 붙지 않게
        nohead = '<hh:heading type="NONE" idRef="0" level="0"/>' if not value and self.defs.para(cur)['auto'] else None
        q.open = H.set_attr(q.open, 'hp:p', 'paraPrIDRef', self.para_variant(cur, heading=nohead, keep_next=True))
        self.count['stamp'] += 1
        self.used_stamps = getattr(self, 'used_stamps', set()) | {st['addr']}
        return q

    def build(self, out_path, overrides=None):
        tgt = self.target
        roles, self.tables, heads, fix = plan_roles(tgt, overrides)
        self.stamps = pick_stamps(self.profile, fix, roles)
        self.rmap = role_map(self.profile, roles, self.stamps, sum(len(s.paras) for s in tgt.sections), bool(fix))
        self.stamp_roles = stamp_roles(self.rmap, roles, self.stamps)
        tgt_width = text_width(tgt)
        sec0 = self.out.sections[0]
        setup_src = sec0.paras[0].own() if sec0.paras else ''
        setup = ''.join(m.group(0) for m in H.SETUP_RE.finditer(setup_src))
        self.src_pagenum = [m.group(0) for m in H.CARRY_RE.finditer(setup_src) if 'pageNum' in m.group(0)[:30]]
        if not setup:
            raise RestyleError('견본의 첫 문단에서 용지 설정을 찾지 못했습니다. 한글에서 다시 저장한 견본을 주세요.')
        new = []
        first_paras = []
        src_or = orientation(setup) or 'WIDELY'
        runs = []                     # [(용지 방향, 그 방향의 첫 문단 번호)]: 방향이 바뀌는 곳에서 구역을 새로 연다
        for si, s in enumerate(tgt.sections):
            sx = s.xml()
            t_or = orientation(sx) or src_or
            want = t_or if t_or != src_or else src_or
            # 용지 설정이 없는 구역(앞 구역의 설정을 이어 쓰는 것)은 대상에서 처음 나오는 용지 설정의 너비로 본다
            tgt_width = section_width(sx) or text_width(tgt) or next(
                (w for w in (section_width(x.xml()) for x in tgt.sections) if w), None)
            self.cur_width = section_width(turn_setup(setup, want)) if want != src_or else None
            self.cur_height = section_height(turn_setup(setup, want)) if want != src_or else None
            if not runs or runs[-1][0] != want:
                runs.append((want, len(new)))
                if want != src_or:
                    self.notes.append('대상의 구역 %d 은 가로 용지라 가로로 두었습니다 (여백은 견본 것).' % si)
            elif si:
                self.notes.append('대상의 구역 %d 은 견본의 용지 설정을 따라 새 쪽에서 시작합니다.' % si)
            for pi, p in enumerate(s.paras):
                if pi < 3:
                    first_paras.append(p)
                role = roles.get(p.addr, 'body')
                st = self.stamps.get(self.rmap.get(role, '')) if role in self.stamp_roles else None
                if st and p.addr not in heads and not has_child(s.paras, pi, roles):
                    st = None       # 아래에 딸린 글 없이 같은 단계가 이어지는 번호 줄은 목록이지 제목이 아니다
                hinfo = heads.get(p.addr) or (text_heading(p, role) if st else None)
                if st and hinfo and hinfo['title']:
                    q = self.stamp(st, hinfo['value'], hinfo['title'])
                    # 제목 문단에 붙어 있던 머리말·꼬리말·쪽 번호 같은 것은 버리지 않고 찍은 제목에 옮긴다
                    carried = ''.join(m.group(0) for m in H.CARRY_RE.finditer(p.xml()))
                    if carried:
                        carried = self.convert('<hp:p><hp:run charPrIDRef="0">%s</hp:run></hp:p>' % carried)
                        carried = re.search(r'<hp:run\b[^>]*>(.*)</hp:run>', carried, re.S).group(1)
                        q = H.Para(re.sub(r'(<hp:run\b[^>]*>)', lambda m: m.group(1) + carried, q.xml(), count=1))
                    if si and pi == 0 and runs[-1][1] != len(new):
                        q.open = H.set_attr(q.open, 'hp:p', 'pageBreak', 1)
                    H.label(q, p.addr)
                    new.append(q)
                    continue
                q = H.Para(self.convert(p.xml()))
                H.label(q, p.addr)
                if si and pi == 0 and runs[-1][1] != len(new):
                    q.open = H.set_attr(q.open, 'hp:p', 'pageBreak', 1)
                if p.addr in heads and not heads[p.addr].get('promoted'):
                    self.count['kept_head'] += 1          # 견본에 이 단계의 꾸밈이 없으면 대상의 꾸밈을 그대로 둔다
                    cur = H.attr(q.open, 'paraPrIDRef')
                    hd_ = self.defs.para(cur)['heading']
                    lv_ = re.search(r'level="(\d+)"', hd_)
                    if 'type="OUTLINE"' in hd_ and not (lv_ and int(lv_.group(1)) in self.tgt_outline):
                        q.open = H.set_attr(q.open, 'hp:p', 'paraPrIDRef',
                                            self.para_variant(cur, heading='<hh:heading type="NONE" idRef="0" level="0"/>'))
                    for t in q.tables:
                        self.scale_table(t, tgt_width)
                    new.append(q)
                    continue
                self.paint_para(q, role)
                for t in q.tables:
                    self.paint_table(t, self.tables.get(t.addr, 'head'), tgt_width, roles)
                new.append(q)
        self.cur_width = self.cur_height = None
        if not new:
            raise RestyleError('대상에 문단이 없습니다.')
        extra = ''.join(self.src_pagenum)
        bounds = [b for _, b in runs] + [len(new)]
        chunks = [(runs[k][0], new[bounds[k]:bounds[k + 1]]) for k in range(len(runs)) if bounds[k + 1] > bounds[k]]
        out_secs = []
        for k, (want, paras) in enumerate(chunks):
            self.put_setup(paras[0], turn_setup(setup, want) + (extra if k == 0 else ''))
            sec = sec0 if k == 0 else H.Section(k, 'Contents/restyle_section%d.xml' % k, sec0.raw)
            sec.paras = paras
            for i, p in enumerate(paras):
                p.lead = ''
                H.label(p, ('p%d' % i) if k == 0 else ('s%d.p%d' % (k, i)))
            out_secs.append(sec)
        for s in self.out.sections[1:]:
            s.deleted = True
        self.out.sections = out_secs + [s for s in self.out.sections[1:]]
        self.pics = fit_pictures(self.out)            # 그림은 구역마다 견본의 글 너비에 맞춰 줄인다
        self.overflow = self.check_width(new)
        self.out.save(out_path)
        return roles

    def put_setup(self, q, put):
        for i, part in enumerate(q.parts):
            if isinstance(part, str):
                m = re.search(r'<hp:run charPrIDRef="\d+">', part)
                if m:
                    q.parts[i] = part[:m.end()] + put + part[m.end():]
                    break
                m = re.search(r'<hp:run charPrIDRef="(\d+)"/>', part)
                if m:
                    q.parts[i] = part[:m.start()] + '<hp:run charPrIDRef="%s">%s</hp:run>' % (m.group(1), put) + part[m.end():]
                    break
        else:
            raise RestyleError('대상의 첫 문단에 글자 칸이 없어 용지 설정을 넣지 못했습니다.')
        q.parts = H.parse_parts(''.join(p if isinstance(p, str) else p.xml() for p in q.parts))

    def check_width(self, paras):
        """글 너비보다 넓은 최상위 개체(표·그림·도형)의 주소와 넘친 정도(mm)."""
        sw = self.profile.width
        out = []
        if not sw:
            return out
        for p in paras:
            own = ''.join(x if isinstance(x, str) else '' for x in p.parts)
            ws = [int(w) for w in re.findall(r'<hp:(?:rect|container|ellipse|polygon|curve|arc|line)\b[^>]*>\s*(?:<[^>]*>\s*)*?<hp:sz\b[^>]*\bwidth="(\d+)"', own)]
            ws += [int(H.attr(re.search(r'<hp:sz\b[^>]*>', t.prefix).group(0), 'width', '0')) for t in p.tables if '<hp:sz' in t.prefix]
            over = max(ws) - sw if ws else 0
            if over > 150:                       # 0.5mm 넘게
                out.append((p.addr, round(over / 283.465, 1)))
        return out

    def summary(self, roles):
        c = self.count
        used = collections.Counter(self.rmap.get(r, 'body') for r in roles.values())
        out = ['서식을 입혔습니다: 문단 %d개, 표 %d개, 칸 하나짜리 표 %d개' % (
            sum(v for k, v in c.items() if k in ROLE_NAMES), c['table'], c['box'])]
        bits = ['%s %d' % (ROLE_NAMES[k], n) for k, n in sorted(used.items(), key=lambda x: -x[1])]
        out.append('- 쓴 모양: ' + ', '.join(bits))
        if c['stamp']:
            out.append('- 제목 %d개를 견본의 꾸민 제목(%s)으로 바꿨습니다.' % (c['stamp'], ', '.join(
                '%s 단계=견본 %s' % (ROLE_NAMES[lv], st['addr']) for lv, st in sorted(self.stamps.items())
                if st['addr'] in getattr(self, 'used_stamps', ()))))
        if self.blanked:
            out.append('- 견본의 꾸민 제목에 있던 다른 글자를 지웠습니다: %s (넣을 글이 있으면 한글에서 채워 주세요)'
                       % ', '.join('"%s"' % t[:30] for t in self.blanked))
        if c['kept_head']:
            out.append('- 견본에 같은 단계의 꾸밈이 없어 대상의 꾸민 제목을 그대로 둔 것: %d개' % c['kept_head'])
        moved = {k: v for k, v in self.rmap.items() if k != v and k in set(roles.values())}
        if moved:
            out.append('- 단계를 맞춘 것 (대상 → 견본): ' + ', '.join(
                '%s → %s' % (ROLE_NAMES[k], ROLE_NAMES[v]) for k, v in moved.items()) +
                '. 제목 하나에 딸린 글의 양이 비슷한 단계로 맞췄습니다. 다르게 하려면 역할.json 으로 고칩니다.')
        if c['scaled']:
            out.append('- 표 %d개의 너비를 견본의 글 너비에 맞춰 줄이거나 늘였습니다.' % c['scaled'])
        if c['shortened']:
            out.append('- 견본 쪽보다 높아 다음 쪽으로 밀릴 한 줄짜리 표(표지 같은 것) %d개의 높이를 쪽에 맞게 줄였습니다.' % c['shortened'])
        if self.sizes:
            (old, new), _ = self.sizes.most_common(1)[0]
            if old and new and new >= old * 1.15:
                out.append('- 본문 글자가 대상보다 큽니다 (%gpt → %gpt). 견본 서식대로라 쪽 수가 늘 수 있고, 글자처럼 놓인 큰 표 앞에는 빈 곳이 생길 수 있습니다.' % (old, new))
            elif old and new and new <= old * 0.87:
                out.append('- 본문 글자가 대상보다 작습니다 (%gpt → %gpt). 쪽 수가 줄 수 있습니다.' % (old, new))
        if c['kept_table']:
            out.append('- 손대지 않은 표: %d개' % c['kept_table'])
        if c['header']:
            out.append('- 대상의 머리말·꼬리말 %d개를 옮겼습니다 (글자 모양은 대상 것).' % c['header'])
        if self.profile.table is None:
            out.append('- 견본에 여러 칸짜리 표가 없어 대상 표의 테두리는 그대로 두었습니다.')
        if getattr(self, 'overflow', None):
            out.append('- 확인: 견본의 글 너비보다 넓은 도형이 있습니다 (도형은 크기를 바꾸지 않음): ' + ', '.join(
                '%s %smm' % (a, mm) for a, mm in self.overflow))
        if getattr(self, 'pics', None):
            out.append('- 견본의 글 너비(표 칸 안은 칸 너비)보다 넓은 그림 %d개를 비율대로 줄였습니다.' % len(self.pics))
        out += ['- ' + n for n in self.notes]
        out.append('- 그림 크기와 줄 넘김, 쪽 나뉨은 한글에서 열어 확인해 주세요.')
        return '\n'.join(out)


def show(src, tgt, overrides=None):
    prof = Profile(H.Document(src))
    target = H.Document(tgt)
    roles, tables, heads, fix = plan_roles(target, overrides)
    stamps = pick_stamps(prof, fix, roles)
    rmap = role_map(prof, roles, stamps, sum(len(s.paras) for s in target.sections), bool(fix))
    sroles = stamp_roles(rmap, roles, stamps)
    lines = [prof.report()]
    if stamps:
        lines.append('견본의 꾸민 제목 (도형·표로 꾸민 제목. 번호와 제목 칸에 대상의 제목을 넣는다)')
        for lv, st in sorted(stamps.items()):
            info = st['info']
            extra = ', 지울 글: ' + ', '.join('"%s"' % t.strip()[:20] for _, t in info['extra']) if info['extra'] else ''
            lines.append('  %-6s 견본 %s (%d곳에서 씀): 번호 "%s", 제목 "%s"%s' % (
                ROLE_NAMES[lv], st['addr'], st['count'], info['token'].strip(), info['title'][:24], extra))
    lines += ['', '대상 문단의 역할 (주소 역할 → 입힐 견본 모양: 글 앞부분)']
    texts = {}
    for s in target.sections:
        for p in s.paras:
            for q in H.walk_paras(p):
                texts[q.addr] = q.text()
    for addr, r in roles.items():
        t = heads[addr]['title'] if addr in heads else texts.get(addr, '').strip()
        if not t:
            continue
        to = rmap.get(r, 'body')
        how = '꾸민 제목' if r in sroles and (addr in heads or text_heading_text(texts.get(addr, ''), r)) else ROLE_NAMES[to]
        lines.append('  %-14s %-6s → %-8s %s' % (addr, ROLE_NAMES[r], how, t[:40]))
    if tables:
        lines.append('')
        lines.append('대상의 표: ' + ', '.join('%s %s' % (a, {'head': '머리 행 있음', 'nohead': '머리 행 없음', 'box': '칸 하나',
                                                             'keep': '그대로'}[v]) for a, v in tables.items()))
    return '\n'.join(lines)


def text_heading_text(text, role):
    class _P:
        def text(self):
            return text
    return text_heading(_P(), role) is not None


# ───────────────────────── 그림 크기 ─────────────────────────

PIC_RE = re.compile(r'<hp:pic\b.*?</hp:pic>', re.S)


def pic_width(pic):
    m = re.search(r'<hp:sz\b[^>]*\bwidth="(\d+)"', pic)
    om = re.search(r'<hp:outMargin\b[^>]*/>', pic)
    margin = int(H.attr(om.group(0), 'left', '0')) + int(H.attr(om.group(0), 'right', '0')) if om else 0
    return (int(m.group(1)) + margin) if m else 0


def scale_pic(pic, f):
    """그림 하나를 가로세로 같은 비율 f 로 줄이거나 늘인다 (잘라 낸 범위와 원래 크기는 그대로)."""
    def mul(tag, name, x):
        m = re.search(r'<%s\b[^>]*\b%s="(-?[\d.]+)"' % (tag, name), x)
        if not m:
            return x
        v = float(m.group(1)) * f
        return H.set_attr(x, tag, name, ('%.6f' % v) if '.' in m.group(1) or tag == 'hc:scaMatrix' else int(round(v)))
    for tag in ('hp:sz', 'hp:curSz'):
        for name in ('width', 'height'):
            pic = mul(tag, name, pic)
    pic = mul('hc:scaMatrix', 'e1', pic)
    pic = mul('hc:scaMatrix', 'e5', pic)
    pic = mul('hp:rotationInfo', 'centerX', pic)
    pic = mul('hp:rotationInfo', 'centerY', pic)
    return pic


def pic_offset(pic):
    """글 기준으로 떠 있는 그림의 가로 자리(HWPUNIT, 음수 가능). 글자처럼 놓였거나 쪽 기준이면 None."""
    m = re.search(r'<hp:pos\b[^>]*>', pic)
    if not m or H.attr(m.group(0), 'treatAsChar') == '1':
        return None
    if H.attr(m.group(0), 'horzRelTo') not in ('COLUMN', 'PARA') or H.attr(m.group(0), 'horzAlign', 'LEFT') != 'LEFT':
        return None
    v = int(H.attr(m.group(0), 'horzOffset', '0'))
    return v - 2 ** 32 if v >= 2 ** 31 else v


def set_offset(pic, v):
    return H.set_attr(pic, 'hp:pos', 'horzOffset', v % (2 ** 32))


def cell_room(cell):
    """표 칸 안에서 그림이 쓸 수 있는 가로 길이."""
    w = cell.width
    m = re.search(r'<hp:cellMargin\b[^>]*/>', cell.suffix + cell.prefix)
    if m:
        w -= int(H.attr(m.group(0), 'left', '0')) + int(H.attr(m.group(0), 'right', '0'))
    return w


def fit_pictures(doc, apply=True, width=None):
    """글 너비(표 칸 안은 칸 너비)보다 넓은 그림을 비율대로 줄인다. [(주소, 넘친 mm)]."""
    out = []

    def visit(p, room):
        for pi, part in enumerate(p.parts):
            if not isinstance(part, str) or '<hp:pic' not in part:
                continue
            def fix(m):
                pic = m.group(0)
                w = pic_width(pic)
                if not room or not w:
                    return pic
                off = pic_offset(pic) or 0
                over = max(w - room, off + w - room, -off)
                if over <= 567:                       # 2mm 넘게 나간 것만
                    return pic
                out.append((p.addr, round(over / 283.465, 1)))
                if not apply:
                    return pic
                if w > room + 567:
                    pic = scale_pic(pic, room / float(w))
                    w = pic_width(pic)
                if pic_offset(pic) is not None:       # 떠 있는 그림은 자리도 여백 안으로
                    pic = set_offset(pic, min(max(off, 0), max(room - w, 0)))
                return pic
            new = PIC_RE.sub(fix, part)
            if new != part:
                p.parts[pi] = new
                p.touched = True
        for t in p.tables:
            for row in t.rows:
                for c in row.cells:
                    for q in c.paras:
                        visit(q, cell_room(c))
    for sec in doc.sections:
        if sec.deleted:
            continue
        sw = width or section_width(sec.xml()) or text_width(doc)
        for p in sec.paras:
            visit(p, sw)
    return out


# ───────────────────────── 서식 바로잡기 ─────────────────────────

def style_key(defs, p):
    """문단의 모양 열쇠: (글꼴, 크기, 줄 간격, 왼쪽 여백, 들여쓰기)."""
    ch = dom_char(p)
    c = defs.char(ch) if ch is not None else {'font': '', 'size': 0}
    q = defs.para(H.attr(p.open, 'paraPrIDRef'))
    return (c['font'], c['size'], q['line'], round(q['left'] / 283.465), round(q['indent'] / 283.465))


def differs(k, top):
    """눈에 띄게 다른가: 글꼴·크기가 다르거나, 줄 간격이 5%p 넘게, 여백·들여쓰기가 2mm 넘게 다르다."""
    if k[0] != top[0] or k[1] != top[1]:
        return True
    num = lambda v: int(re.match(r'\d+', v).group(0)) if v and re.match(r'\d+', v) and v.endswith('%') else None
    a, b = num(k[2]), num(top[2])
    if (a is None or b is None) and k[2] != top[2] or (a is not None and b is not None and abs(a - b) > 5):
        return True
    return abs(k[3] - top[3]) > 2 or abs(k[4] - top[4]) > 2


def key_text(k):
    return '%s %gpt, 줄 간격 %s, 왼쪽 %dmm, 들여쓰기 %dmm' % (k[0] or '글꼴?', k[1], k[2] or '?', k[3], k[4])


def fix_document(path, out=None, rare=0.25, least=6):
    """문서 스스로를 견본 삼아, 역할마다 혼자 다른 모양의 문단과 글 너비 밖으로 나간 표를 찾는다.
    out 이 있으면 고친 파일을 만든다. (고칠 것 목록, 표 목록)을 돌려준다."""
    try:
        pt = Painter(path, path)
    except RestyleError:                              # 글 문단이 거의 없는 문서(서식 표만 있는 것): 표 너비만 본다
        pt = Painter.__new__(Painter)
        pt.out, pt.profile = H.Document(path), None
    doc = pt.out
    walk = []                                         # (문단, 역할)
    if pt.profile is not None:
        roles, pt.tables, heads, _ = plan_roles(doc)
        pt.stamps = {}
        pt.rmap = role_map(pt.profile, roles, {}, None, True)
        defs = pt.defs
    for sec in (doc.sections if pt.profile is not None else ()):
        for p in sec.paras:
            if p.addr in heads and not heads[p.addr].get("promoted"):
                continue
            for q in [p] + [x for tb in p.tables if is_box(tb) for x in tb.rows[0].cells[0].paras]:
                r = roles.get(q.addr)
                if r and r not in ('title', 'keep') and q.text().strip() and dom_char(q) is not None:
                    walk.append((q, r))
    votes = collections.defaultdict(collections.Counter)
    for q, r in walk:
        votes[r][style_key(defs, q)] += 1
    fixes = []
    for q, r in walk:
        n = sum(votes[r].values())
        top, top_n = votes[r].most_common(1)[0]
        k = style_key(defs, q)
        if n < least or top_n < n * 0.6 or votes[r][k] > n * rare or k == top:
            continue
        if not differs(k, top):
            continue
        if k[1] > top[1] and len(q.text().strip()) <= 40:
            continue                                  # 짧고 큰 글자는 일부러 키운 소제목·강조로 본다
        fixes.append((q.addr, r, k, top, q.text().strip()[:30]))
        if out:
            pt.paint_para(q, r)
    # 표 칸 안: 표마다, 머리 행·첫 열·합계 행·나머지 칸끼리 견준다
    if pt.profile is not None:
        def tables_of(p):
            for t in p.tables:
                yield t
                for row in t.rows:
                    for c in row.cells:
                        for q in c.paras:
                            for t2 in tables_of(q):
                                yield t2
        for sec in doc.sections:
            for p in sec.paras:
                if p.addr in heads and not heads[p.addr].get("promoted"):
                    continue
                for t in tables_of(p):
                    if is_box(t):
                        continue
                    groups = collections.defaultdict(list)
                    for ri, row in enumerate(t.rows):
                        for c in row.cells:
                            for q in c.paras:
                                if q.text().strip() and dom_char(q) is not None and not q.tables:
                                    groups[cell_role(t, ri, c)].append(q)
                    for cr, qs in groups.items():
                        keys = collections.Counter(style_key(defs, q) for q in qs)
                        n = len(qs)
                        top, top_n = keys.most_common(1)[0]
                        if n < 4 or top_n < n * 0.6:
                            continue
                        model = next(q for q in qs if style_key(defs, q) == top)
                        fonts = collections.Counter(style_key(defs, q)[0] for q in qs)
                        for q in qs:
                            k = style_key(defs, q)
                            # 표 칸은 좁은 칸에 맞추려고 크기·줄 간격·여백을 일부러 바꾸는 일이 많다.
                            # 그래서 글꼴이 혼자 다른 칸(다른 문서에서 붙여 넣은 글)만 고친다.
                            if k[0] == top[0] or fonts[k[0]] > n * 0.1 or n < 6:
                                continue
                            fixes.append((q.addr, 'cell:' + cr, k, top, q.text().strip()[:30]))
                            if out:
                                mine = defs.para(H.attr(q.open, 'paraPrIDRef'))
                                q.open = H.set_attr(q.open, 'hp:p', 'paraPrIDRef',
                                                    pt.para_variant(H.attr(model.open, 'paraPrIDRef'), align=mine['align']))
                                pt.paint_runs(q, dom_char(model))
                                q.parts = [H.LINESEG_RE.sub('', x) if isinstance(x, str) else x for x in q.parts]
                                q.touched = True
    pics = fit_pictures(doc, apply=bool(out))
    wide = []
    sw = text_width(doc)
    for sec in doc.sections:
        for p in sec.paras:
            for t in p.tables:
                m = re.search(r'<hp:sz\b[^>]*\bwidth="(\d+)"', t.prefix)
                if m and sw and int(m.group(1)) > sw + 567:      # 2mm 넘게 (그보다 작은 차이는 한글에서 거의 보이지 않음)
                    wide.append((t.addr, round((int(m.group(1)) - sw) / 283.465, 1)))
                    if out:
                        pt.apply_scale(t, sw / int(m.group(1)))
    if out:
        doc.save(out)
    return fixes, wide, pics


def fix_report(fixes, wide, made=None, pics=()):
    lines = []
    if not fixes and not wide and not pics:
        lines.append('혼자 다른 모양의 문단도, 여백 밖으로 나간 표·그림도 찾지 못했습니다.')
    if fixes:
        lines.append('같은 역할의 다른 문단들과 모양이 다른 곳 %d개%s:' % (len(fixes), ' (고침)' if made else ''))
        for addr, r, k, top, t in fixes:
            name = CELL_NAMES.get(r[5:], r) if r.startswith('cell:') else ROLE_NAMES.get(r, r)
            lines.append('  %-14s %-6s "%s"' % (addr, name, t))
            lines.append('      %s → %s' % (key_text(k), key_text(top)))
    if wide:
        lines.append('글 너비보다 넓은 표 %d개%s: %s' % (len(wide), ' (줄임)' if made else '', ', '.join('%s %smm' % w for w in wide)))
    if pics:
        lines.append('글 너비(표 칸 안은 칸 너비)보다 넓은 그림 %d개%s: %s' % (len(pics), ' (비율대로 줄임)' if made else '',
                                                                 ', '.join('%s %smm' % w for w in pics)))
    if made:
        lines.append('굵게·기울임·글자 색·가운데 정렬은 그대로 두었습니다. 만듦: %s' % made)
    return '\n'.join(lines)


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('source', help='모양을 가져올 견본 (.hwpx)')
    ap.add_argument('target', nargs='?', help='글과 표를 가져올 대상 (.hwpx). --fix 에서는 쓰지 않는다')
    ap.add_argument('--fix', action='store_true', help='견본 하나만 주고, 그 문서 안에서 혼자 다른 모양을 찾아 고친다')
    ap.add_argument('-o', '--out', help='만들 파일 (.hwpx)')
    ap.add_argument('--roles', help='역할을 고친 JSON ({"주소": "역할"})')
    ap.add_argument('--show', action='store_true', help='만들지 않고 모양표와 역할만 보여 준다')
    a = ap.parse_args()
    try:
        if a.fix:
            if a.out and os.path.abspath(a.out) == os.path.abspath(a.source):
                raise RestyleError('결과 파일 이름이 원본과 같습니다. 다른 이름을 주세요.')
            fixes, wide, pics = fix_document(a.source, a.out)
            print(fix_report(fixes, wide, a.out, pics))
            return
        if not a.target:
            raise RestyleError('대상 파일을 주세요 (서식 바로잡기는 --fix).')
        overrides = None
        if a.roles:
            with open(a.roles, encoding='utf-8') as f:
                overrides = json.load(f)
        if a.show or not a.out:
            print(show(a.source, a.target, overrides))
            if not a.out:
                return
        for p in (a.source, a.target):
            if os.path.abspath(p) == os.path.abspath(a.out):
                raise RestyleError('결과 파일 이름이 견본·대상과 같습니다. 다른 이름을 주세요 (원본은 바꾸지 않습니다).')
        pt = Painter(a.source, a.target)
        roles = pt.build(a.out, overrides)
        print(pt.summary(roles))
        print('만듦: %s' % a.out)
    except (RestyleError, H.EditError, M.H.EditError, OSError, ValueError) as e:
        print('서식 복사를 하지 못했습니다: %s' % e, file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()

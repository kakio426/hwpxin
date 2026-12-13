"""한글이 저장해 둔 줄 배치 기록(linesegarray)으로 쪽 배치를 추정한다.

화면을 렌더하지 않는다. 한글에서 한 번 저장한 파일에만 쓸 수 있다
(이 스킬이 글자를 바꾼 문단은 배치 기록이 지워져 있으므로, 한글에서 열고 저장한 뒤에 본다).

알 수 있는 것: 최상위 문단 단위로 쪽이 바뀌는 자리, 쪽 끝에 홀로 남은 문단, 한 쪽보다 큰 표.
알 수 없는 것: 표 안에서 쪽이 나뉘는 정확한 행. 그래서 쪽수는 '적어도 몇 쪽'으로 읽는다.
"""
import math
import re

import hwpxlib as H

SEG = re.compile(r'<hp:lineseg ([^>]*)/>')


def _num(a, k, default=0):
    m = re.search(r'\b%s="(-?\d+)"' % k, a)
    return int(m.group(1)) if m else default


def _lines(p):
    return [(_num(a, 'vertpos'), _num(a, 'vertsize')) for a in SEG.findall(p.own())]


def _float_table_height(p):
    """글자처럼 취급하지 않는 표는 줄 높이에 잡히지 않으므로 표 크기를 따로 본다."""
    h = 0
    for t in p.tables:
        if 'treatAsChar="0"' in t.prefix:
            m = re.search(r'<hp:sz\b[^>]*\bheight="(\d+)"', t.prefix)
            h = max(h, int(m.group(1)) if m else 0)
    return h


def body_height(sec_xml, observed):
    pg = re.search(r'<hp:pagePr\b[^>]*?\bwidth="(\d+)" height="(\d+)"', sec_xml)
    mg = re.search(r'<hp:margin\b([^>]*)/>', sec_xml)
    if not pg or not mg:
        return max(observed, 1)
    margins = sum(_num(mg.group(1), k) for k in ('header', 'footer', 'top', 'bottom'))
    cands = sorted(int(x) - margins for x in pg.groups())
    for c in cands:               # 기록된 위치를 담을 수 있는 가장 작은 쪽 높이
        if c >= observed * 0.98:
            return c
    return cands[-1]


def analyze(doc):
    """구역마다 {'pages', 'breaks': [쪽이 시작되는 문단 주소], 'notes': [...], 'unknown': 배치 기록 없는 문단 수}"""
    out = []
    for s in doc.sections:
        paras = H.flatten(s.paras)
        rows = [(p, _lines(p)) for p in paras]
        observed = max([v + sz for _, ls in rows for v, sz in ls if sz < 200000] or [0])
        body = body_height(s.xml(), min(observed, 120000))
        pages, prev, skip = 1, None, False
        breaks, notes, unknown = [], [], 0
        last_para = None
        for p, ls in rows:
            if not ls:
                unknown += 1
                continue
            fl = _float_table_height(p)
            for i, (v, sz) in enumerate(ls):
                if prev is not None and v < prev and not skip:
                    pages += 1
                    breaks.append(p.addr)
                    if (i == 0 and last_para is not None and _is_heading_like(last_para)
                            and H.attr(p.open, 'pageBreak') != '1'):       # 일부러 쪽을 나눈 곳은 제외
                        notes.append('%s: 쪽 끝에 홀로 남았습니다 "%s" (다음 내용은 다음 쪽 %s 에서 시작)'
                                     % (last_para.addr, _short(last_para), p.addr))
                skip = False
                size = max(sz, fl if i == 0 else 0)
                extra = max(0, int(math.ceil((v + size) / float(body))) - 1)
                if extra:
                    pages += extra
                    skip = True
                    notes.append('%s: 한 쪽에 다 들어가지 않는 표나 개체가 있습니다 (약 %d쪽에 걸침). 나뉘는 행은 한글에서 확인하세요.'
                                 % (p.addr, extra + 1))
                prev = v
            last_para = p
        out.append({'section': s.index, 'pages': pages, 'breaks': breaks, 'notes': notes,
                    'unknown': unknown, 'total': len(paras)})
    return out


def _short(p):
    t = _text(p).strip().replace('\n', ' ')
    return t if len(t) <= 30 else t[:30] + '…'


def _text(p):
    t = p.text()
    if not t.strip():
        t = ' '.join(c.text() for tb in p.tables for r in tb.rows for c in r.cells)
    return t


def _is_heading_like(p):
    """제목처럼 보이는 문단: 글자가 있고 짧으며, 한 줄이고, 본문 표가 아니다."""
    t = _text(p).strip()
    if not t or len(t) > 40 or len(_lines(p)) > 1:
        return False
    if p.tables and any(len(tb.rows) > 1 for tb in p.tables):
        return False
    return not t.endswith(('.', '다', ')'))


# ---------------------------------------------------------------------------
# 화면 없이 분량 어림하기 (배치 기록이 없는 문단도)
#
# 손대지 않은 문단은 한글이 저장한 줄 배치 기록을 쓰고, 고친 문단은 글자 크기·장평·자간과
# 들어갈 너비로 줄 수를 어림한다. 표는 칸마다 같은 셈을 해 행 높이를 잡고, 쪽에 다 들어가지
# 않으면 표 설정(나누지 않음/행 단위로 나눔)에 따라 다음 쪽으로 넘긴다. 근사치다.
# ---------------------------------------------------------------------------

class _Styles:
    def __init__(self, doc):
        hd = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
        self.char, self.para = {}, {}
        for m in re.finditer(r'<hh:charPr\b([^>]*)>(.*?)</hh:charPr>', hd, re.S):
            a, body = m.group(1), m.group(2)
            cid = re.search(r'\bid="(\d+)"', a)
            if not cid:
                continue
            h = _num(a, 'height', 1000)
            r = re.search(r'<hh:ratio\b[^>]*\bhangul="(\d+)"', body)
            s = re.search(r'<hh:spacing\b[^>]*\bhangul="(-?\d+)"', body)
            self.char[cid.group(1)] = (h, int(r.group(1)) if r else 100, int(s.group(1)) if s else 0)
        for m in re.finditer(r'<hh:paraPr\b([^>]*)>(.*?)</hh:paraPr>', hd, re.S):
            pid = re.search(r'\bid="(\d+)"', m.group(1))
            if not pid:
                continue
            x = m.group(2)
            g = lambda k: (lambda mm: int(mm.group(1)) if mm else 0)(re.search(r'<hc:%s value="(-?\d+)"' % k, x))
            ls = re.search(r'<hh:lineSpacing type="(\w+)" value="(-?\d+)"', x)
            kwn = re.search(r'<hh:breakSetting\b[^>]*\bkeepWithNext="(\d)"', x)
            self.para[pid.group(1)] = {'kwn': bool(kwn and kwn.group(1) == '1'), 'left': g('left'), 'right': g('right'), 'indent': g('intent'),
                                       'prev': g('prev'), 'next': g('next'),
                                       'ltype': ls.group(1) if ls else 'PERCENT', 'lval': int(ls.group(2)) if ls else 160}


def _char_w(c, h, ratio, spacing):
    o = ord(c)
    if c == ' ':
        k = 0.5
    elif o < 0x80:
        k = 0.55 if c.isalnum() else 0.4
    elif 0x2000 <= o <= 0x206F:
        k = 0.5
    else:
        k = 1.0
    return h * (k * ratio / 100.0 + spacing / 100.0)


_RUN = re.compile(r'<hp:run\b[^>]*\bcharPrIDRef="(\d+)"[^>]*>(.*?)</hp:run>|<hp:run\b[^>]*\bcharPrIDRef="(\d+)"[^>]*/>', re.S)


def _para_height(p, width, st, use_saved=True):
    """문단 하나의 높이 (HWPUNIT). 표가 든 문단은 표 높이도 더한다."""
    pp = st.para.get(H.attr(p.open, 'paraPrIDRef') or '', {'left': 0, 'right': 0, 'indent': 0, 'prev': 0, 'next': 0, 'ltype': 'PERCENT', 'lval': 160})
    own = p.own()
    saved = SEG.findall(own) if use_saved and not p.touched else []
    tables = sum(_table_height(t, st) for t in p.tables)
    if saved:
        first = _num(saved[0], 'vertpos')
        last = saved[-1]
        h = _num(last, 'vertpos') + _num(last, 'vertsize') + max(0, _num(last, 'spacing')) - first
        return max(h, tables) + pp['prev'] + pp['next']
    avail = max(width - pp['left'] - pp['right'], 2000)
    hmax, total, line_w, lines = 0, 0.0, 0.0, 1
    first_avail = avail - max(pp['indent'], 0)
    cur_avail = first_avail
    for m in _RUN.finditer(own):
        cid = m.group(1) or m.group(3)
        h, ratio, spacing = st.char.get(cid, (1000, 100, 0))
        text = ''.join(re.findall(r'<hp:t>([^<]*)</hp:t>', m.group(2) or ''))
        if text.strip() or hmax == 0:
            hmax = max(hmax, h)
        for c in H.unesc(text):
            w = _char_w(c, h, ratio, spacing)
            if line_w + w > cur_avail:
                lines += 1
                line_w = 0.0
                cur_avail = avail - max(-pp['indent'], 0)        # 내어쓰기면 둘째 줄부터 좁다
            line_w += w
    hmax = hmax or 1000
    if pp['ltype'] == 'PERCENT':
        lh = hmax * pp['lval'] / 100.0
    elif pp['ltype'] in ('FIXED', 'AT_LEAST'):
        lh = max(pp['lval'], hmax) if pp['ltype'] == 'AT_LEAST' else pp['lval']
    else:
        lh = hmax + pp['lval']
    text_h = lh * lines if (p.text().strip() or not p.tables) else 0
    return int(max(text_h, tables) + pp['prev'] + pp['next'])


def _cell_margins(cell, table):
    m = re.search(r'<hp:cellMargin\b([^>]*)/>', cell.suffix)
    if m and 'hasMargin="1"' in cell.prefix:
        a = m.group(1)
    else:
        mm = re.search(r'<hp:inMargin\b([^>]*)/>', table.prefix)
        a = mm.group(1) if mm else ''
    return _num(a, 'left', 510), _num(a, 'right', 510), _num(a, 'top', 141), _num(a, 'bottom', 141)


def _row_heights(t, st):
    rows = []
    span_need = []
    for i, r in enumerate(t.rows):
        hs = [0]
        for c in r.cells:
            l, rr, tp, bt = _cell_margins(c, t)
            need = sum(_para_height(q, c.width - l - rr, st) for q in c.paras) + tp + bt
            need = max(need, c.height if not any(q.touched for q in c.paras) else 0)
            if c.rowspan == 1:
                hs.append(max(need, c.height if not any(q.touched for q in c.paras) else min(c.height, need)))
            else:
                span_need.append((i, c.rowspan, need))
        rows.append(max(hs))
    for i, n, need in span_need:
        have = sum(rows[i:i + n])
        if need > have and i + n - 1 < len(rows):
            rows[i + n - 1] += need - have
    return rows


def _table_height(t, st):
    m = re.search(r'<hp:outMargin\b([^>]*)/>', t.prefix)
    out = (_num(m.group(1), 'top') + _num(m.group(1), 'bottom')) if m else 0
    return sum(_row_heights(t, st)) + out


def estimate(doc):
    """구역마다 어림한 쪽 수와 쪽이 시작되는 문단. [{'section', 'pages', 'starts': [주소], 'gaps': [(주소, 남긴 빈 높이 비율)]}]"""
    st = _Styles(doc)
    out = []
    for s in doc.sections:
        if getattr(s, 'deleted', False):
            continue
        sx = s.xml()
        pg = re.search(r'<hp:pagePr\b[^>]*?\bwidth="(\d+)" height="(\d+)"', sx)
        mg = re.search(r'<hp:margin\b([^>]*)/>', sx)
        land = re.search(r'<hp:pagePr\b[^>]*landscape="(\w+)"', sx)
        pw, ph = (int(pg.group(1)), int(pg.group(2))) if pg else (59528, 84188)
        if land and land.group(1) == 'NARROWLY':        # 가로 쪽
            pw, ph = max(pw, ph), min(pw, ph)
        else:
            pw, ph = min(pw, ph), max(pw, ph)
        a = mg.group(1) if mg else ''
        width = pw - _num(a, 'left') - _num(a, 'right') - _num(a, 'gutter')
        body = ph - sum(_num(a, k) for k in ('header', 'footer', 'top', 'bottom'))
        used, pages, starts, gaps, alone = 0, 1, [], [], []
        recent = []
        heights = {}
        def carried():
            # 다음 문단과 묶인(keepWithNext) 문단들은 함께 다음 쪽으로 간다
            out_ = []
            for q in reversed(recent):
                if st.para.get(H.attr(q.open, 'paraPrIDRef') or '', {}).get('kwn'):
                    out_.append(q)
                else:
                    break
            return out_
        def newpage(p):
            # 다음 쪽으로 넘어간 것 바로 앞이 제목(짧은 글, 한 줄짜리 제목 표)이면 쪽 끝에 홀로 남는다
            heads = []
            for q in reversed(recent):
                short = len(q.text().strip()) <= 20 and (not q.tables or all(len(t.rows) == 1 for t in q.tables))
                if not short:
                    break
                heads.append(q)
            if heads and any(q.text().strip() or q.tables for q in heads):
                alone.append(heads[-1].addr)
        for p in H.flatten(s.paras):
            if not isinstance(p, H.Para):
                continue
            if recent and len(recent) > 3:
                recent.pop(0)
            if (H.attr(p.open, 'pageBreak') == '1') and used > 0:
                pages += 1
                starts.append(p.addr)
                used = 0
            h = _para_height(p, width, st)
            heights[id(p)] = h
            if used + h <= body or used == 0:
                used += h
                while used > body:                       # 한 쪽보다 큰 것
                    pages += 1
                    used -= body
                recent.append(p)
                continue
            splittable = p.tables and all(H.attr(t.prefix, 'pageBreak') in ('CELL', 'TABLE') for t in p.tables)
            if splittable:
                rows = [rh for t in p.tables for rh in _row_heights(t, st)]
                for rh in rows:
                    if used + rh > body and used > 0:
                        mh = 0
                        if rh == rows[0]:
                            moved = carried()
                            mh = sum(heights[id(q)] for q in moved)
                            if moved and mh < used:
                                recent = recent[:len(recent) - len(moved)]
                            else:
                                mh = 0
                            newpage(p)
                        pages += 1
                        starts.append(p.addr)
                        used = mh
                    used += rh
                continue
            moved = carried()
            mh = sum(heights[id(q)] for q in moved)
            if moved and mh < used:
                recent = recent[:len(recent) - len(moved)]
            else:
                moved, mh = [], 0
            gaps.append(((moved[-1] if moved else p).addr, round(1 - (used - mh) / float(body), 2)))
            newpage(p)
            recent = moved[::-1] + [p]
            pages += 1
            starts.append((moved[-1] if moved else p).addr)
            used = mh + h
            while used > body:
                pages += 1
                used -= body
        out.append({'section': s.index, 'pages': pages, 'starts': starts, 'gaps': gaps, 'alone': alone, 'last_fill': round(used / float(body), 2)})
    return out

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
        t = ' '.join(c.text() for tb in p.tables for r in H.flatten(tb.rows) for c in H.flatten(r.cells))
    return t


def _is_heading_like(p):
    """제목처럼 보이는 문단: 글자가 있고 짧으며, 한 줄이고, 본문 표가 아니다."""
    t = _text(p).strip()
    if not t or len(t) > 40 or len(_lines(p)) > 1:
        return False
    if p.tables and any(len(H.flatten(tb.rows)) > 1 for tb in p.tables):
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
        # "글자" 단위의 줄 간격은 바탕글 글자 크기를 따른다 (200 이 그 글자 크기 한 줄. 한글에서 재어 확인함)
        base = re.search(r'<hh:style id="0"[^>]*\bcharPrIDRef="(\d+)"', hd)
        em = self.char.get(base.group(1) if base else '0', (1000,))[0]
        for m in re.finditer(r'<hh:paraPr\b([^>]*)>(.*?)</hh:paraPr>', hd, re.S):
            pid = re.search(r'\bid="(\d+)"', m.group(1))
            if not pid:
                continue
            x = m.group(2)
            g = lambda k: (lambda mm: int(mm.group(1)) if mm else 0)(re.search(r'<hc:%s value="(-?\d+)"' % k, x))
            ls = re.search(r'<hh:lineSpacing type="(\w+)" value="(-?\d+)"(?: unit="(\w+)")?', x)
            lval = int(ls.group(2)) if ls else 160
            if ls and ls.group(3) == 'CHAR' and ls.group(1) != 'PERCENT':
                lval = lval * em // 200
            kwn = re.search(r'<hh:breakSetting\b[^>]*\bkeepWithNext="(\d)"', x)
            self.para[pid.group(1)] = {'kwn': bool(kwn and kwn.group(1) == '1'), 'left': g('left'), 'right': g('right'), 'indent': g('intent'),
                                       'prev': g('prev'), 'next': g('next'),
                                       'ltype': ls.group(1) if ls else 'PERCENT', 'lval': lval}


CHAR_K = {'space': 0.3, 'alnum': 0.55, 'punct': 0.4, 'gp': 0.5, 'wide': 1.0}     # 글자 높이에 대한 너비의 비


def _char_w(c, h, ratio, spacing):
    o = ord(c)
    if c == ' ':
        k = CHAR_K['space']
    elif o < 0x80:
        k = CHAR_K['alnum'] if c.isalnum() else CHAR_K['punct']
    elif 0x2000 <= o <= 0x206F:
        k = CHAR_K['gp']
    else:
        k = CHAR_K['wide']
    return h * (k * ratio / 100.0 + spacing / 100.0)


_RUN = re.compile(r'<hp:run\b[^>]*\bcharPrIDRef="(\d+)"[^>]*>(.*?)</hp:run>|<hp:run\b[^>]*\bcharPrIDRef="(\d+)"[^>]*/>', re.S)


def _cell_touched(c):
    """칸의 문단을 고쳤거나 지웠는가 (지운 문단은 높이에 들지 않는다)."""
    return any(q.touched for q in H.flatten(c.paras)) or any(getattr(q, 'deleted', False) for q in c.paras)


def _deep_touched(p):
    """문단이나 그 안의 표 칸 가운데 고친 곳이 있는가."""
    return p.touched or any(_cell_touched(c) or any(_deep_touched(q) for q in H.flatten(c.paras))
                            for t in p.tables for r in H.flatten(t.rows) for c in H.flatten(r.cells))


_NOPP = {'left': 0, 'right': 0, 'indent': 0, 'prev': 0, 'next': 0, 'ltype': 'PERCENT', 'lval': 160}


_PIECE = re.compile(r'<hp:t(?:\s[^>/]*)?>(.*?)</hp:t>|<hp:(equation|chart|pic)\b.*?</hp:\2>', re.S)


def _object_size(xml):
    """글자처럼 놓인 수식·차트·그림의 (너비, 높이). 글자처럼 놓이지 않았으면 None."""
    m = re.search(r'<hp:sz\b([^>]*)>', xml)
    return (_num(m.group(1), 'width'), _num(m.group(1), 'height')) if m and 'treatAsChar="1"' in xml else None


def _count_lines(p, width, st, pp=None):
    """글자 너비로 어림한 (줄 수, 가장 큰 글자 높이, 글자보다 큰 개체 때문에 더 높아진 만큼)."""
    pp = pp or st.para.get(H.attr(p.open, 'paraPrIDRef') or '', _NOPP)
    own = p.own()
    avail = max(width - pp['left'] - pp['right'], 2000)
    hmax, total, line_w, lines = 0, 0.0, 0.0, 1
    first_avail = avail - max(pp['indent'], 0)
    cur_avail = first_avail
    tall = [0]
    for m in _RUN.finditer(own):
        cid = m.group(1) or m.group(3)
        h, ratio, spacing = st.char.get(cid, (1000, 100, 0))
        seq = []
        for piece in _PIECE.finditer(m.group(2) or ''):
            if piece.group(2):
                size = _object_size(piece.group(0))
                if size:
                    seq.append(size)
            else:
                body = re.sub(r'<hp:tab\b[^>]*/>', '    ', piece.group(1))        # 탭은 빈칸 네 개로 친다
                for k, part in enumerate(re.split(r'<hp:lineBreak\b[^>]*/>', body)):
                    seq.extend((['\n'] if k else []) + list(H.unesc(re.sub(r'<[^>]+>', '', part))))
        if any(not isinstance(c, str) or c.strip() for c in seq) or hmax == 0:
            hmax = max(hmax, h)
        for c in seq:
            if isinstance(c, tuple):
                if line_w and line_w + c[0] > cur_avail:
                    lines += 1
                    line_w = 0.0
                    tall.append(0)
                    cur_avail = avail - max(-pp['indent'], 0)
                line_w += c[0] + 112
                tall[-1] = max(tall[-1], c[1])
                continue
            if c == '\n':                                  # 강제 줄바꿈
                lines += 1
                line_w = 0.0
                tall.append(0)
                cur_avail = avail - max(-pp['indent'], 0)
                continue
            w = _char_w(c, h, ratio, spacing)
            if line_w + w > cur_avail and c != ' ':        # 줄 끝의 빈칸은 줄을 넘기지 않는다
                lines += 1
                line_w = 0.0
                tall.append(0)
                cur_avail = avail - max(-pp['indent'], 0)        # 내어쓰기면 둘째 줄부터 좁다
            line_w += w
    return lines, hmax, sum(max(0, t - (hmax or 1000)) for t in tall)


def _para_height(p, width, st, use_saved=True):
    """문단 하나의 높이 (HWPUNIT). 표가 든 문단은 표 높이도 더한다."""
    return _para_metrics(p, width, st, use_saved)[0]


def _para_metrics(p, width, st, use_saved=True):
    """(높이, 꼬리). 꼬리는 마지막 줄 아래의 줄 간격과 문단 아래 간격으로, 쪽이나 칸의 끝에서는 자리를 차지하지 않는다."""
    pp = st.para.get(H.attr(p.open, 'paraPrIDRef') or '', {'left': 0, 'right': 0, 'indent': 0, 'prev': 0, 'next': 0, 'ltype': 'PERCENT', 'lval': 160})
    own = p.own()
    live = [t for t in p.tables if not getattr(t, 'deleted', False)]        # 지운 표는 자리를 차지하지 않는다
    saved = SEG.findall(own) if use_saved and not p.touched else []
    tables = sum(_table_height(t, st) for t in live)
    inline = all('treatAsChar="1"' in t.prefix for t in live)
    if saved:
        first = _num(saved[0], 'vertpos')
        last = saved[-1]
        tail = max(0, _num(last, 'spacing'))
        # 줄 간격이 100% 아래면 줄 아래 간격이 음수다 (시험지의 문제 번호처럼 다음 줄과 겹쳐 놓인다)
        h = max(_num(last, 'vertpos') + _num(last, 'vertsize') + _num(last, 'spacing') - first, 0)
        if live and inline and not _deep_touched(p) and not _stale_inline(p):
            tables = 0                                   # 손대지 않은 글자처럼 놓인 표는 한글이 적어 둔 줄 높이가 맞다
        elif tables > h:
            tail = 0
        return max(h, tables) + pp['prev'] + pp['next'], tail + pp['next']
    lines, hmax, extra = _count_lines(p, width, st, pp)
    hmax = hmax or 1000
    if pp['ltype'] == 'PERCENT':
        lh = hmax * pp['lval'] / 100.0
    elif pp['ltype'] in ('FIXED', 'AT_LEAST'):
        lh = max(pp['lval'], hmax) if pp['ltype'] == 'AT_LEAST' else pp['lval']
    else:
        lh = hmax + pp['lval']
    text_h = lh * lines + extra if (p.text().strip() or extra or not live) else 0
    tail = max(0, lh - hmax) if pp['ltype'] == 'PERCENT' else 0
    if tables > text_h:
        if inline:
            tables += tail                               # 글자처럼 놓인 표도 한 줄이라 아래에 줄 간격이 붙는다
        else:
            tail = 0
    return int(max(text_h, tables) + pp['prev'] + pp['next']), int(tail + pp['next'])


def _saved_lead(p, prev, st, body):
    """떠 있는 표·그림이 글을 아래로 밀어낸 문단의 높이 (밀어내지 않았으면 0). 문단의 첫 줄이 앞 문단의 끝보다 아래에서 시작하면 그 사이가 떠 있는 것의 자리다.
    줄 높이만으로는 알 수 없어서, 한글이 적어 둔 손대지 않은 두 문단의 줄 기록으로 잰다 (구역의 첫 문단은 쪽 맨 위에서 잰다)."""
    floating = 'treatAsChar="0"' in p.own() or any('treatAsChar="0"' in t.prefix for t in p.tables)
    if not floating or _deep_touched(p) or (prev is not None and _deep_touched(prev)):
        return 0
    a = SEG.findall(p.own())
    b = SEG.findall(prev.own()) if prev is not None else []
    if not a or (prev is not None and not b):
        return 0
    g = lambda q: st.para.get(H.attr(q.open, 'paraPrIDRef') or '', _NOPP)
    end = (_num(b[-1], 'vertpos') + _num(b[-1], 'vertsize') + _num(b[-1], 'spacing') + g(prev)['next']) if b else 0
    d = _num(a[0], 'vertpos') - end - g(p)['prev']
    if not 100 < d < body:
        return 0
    return _num(a[-1], 'vertpos') + _num(a[-1], 'vertsize') + _num(a[-1], 'spacing') + g(p)['next'] - end


def _stale_inline(p):
    """글자처럼 놓인 표의 크기가 줄 기록의 높이와 다르면, 줄 기록은 표를 고치기 전 것이다."""
    segs = SEG.findall(p.own())
    inl = [t for t in p.tables if 'treatAsChar="1"' in t.prefix]
    if not segs or len(inl) != len(p.tables) or len(segs) != len(inl):
        return False
    for a, t in zip(segs, inl):
        m = re.search(r'<hp:sz\b[^>]*\bheight="(\d+)"', t.prefix)
        o = re.search(r'<hp:outMargin\b([^>]*)/>', t.prefix)
        out = (_num(o.group(1), 'top') + _num(o.group(1), 'bottom')) if o else 0
        if m and abs(int(m.group(1)) + out - _num(a, 'vertsize')) > 150:
            return True
    return False


def _cell_margins(cell, table):
    m = re.search(r'<hp:cellMargin\b([^>]*)/>', cell.suffix)
    if m and 'hasMargin="1"' in cell.prefix:
        a = m.group(1)
    else:
        mm = re.search(r'<hp:inMargin\b([^>]*)/>', table.prefix)
        a = mm.group(1) if mm else ''
    return _num(a, 'left', 510), _num(a, 'right', 510), _num(a, 'top', 141), _num(a, 'bottom', 141)


def cell_need(c, t, st):
    """칸의 글이 차지하는 높이 (칸 안 여백 포함). 칸의 마지막 줄 아래 간격은 들지 않는다."""
    l, rr, tp, bt = _cell_margins(c, t)
    ms = [_para_metrics(q, c.width - l - rr, st) for q in H.flatten(c.paras)]
    return sum(m[0] for m in ms) - (ms[-1][1] if ms else 0) + tp + bt


def _row_heights(t, st):
    rows = []
    span_need = []
    for i, r in enumerate(H.flatten(t.rows)):
        hs = [0]
        for c in H.flatten(r.cells):
            l, rr, tp, bt = _cell_margins(c, t)
            ms = [_para_metrics(q, c.width - l - rr, st) for q in H.flatten(c.paras)]
            need = sum(m[0] for m in ms) - (ms[-1][1] if ms else 0) + tp + bt      # 칸의 마지막 줄 아래 간격은 칸 높이에 들지 않는다
            need = max(need, c.height)                   # 칸에 적힌 높이는 가장 작은 높이다 (글을 줄여도 칸은 그대로 남는다)
            if c.rowspan == 1:
                hs.append(need)
            else:
                span_need.append((i, c.rowspan, need))
        rows.append(max(hs))
    for i, n, need in sorted(span_need, key=lambda x: (x[0] + x[1], x[1])):     # 먼저 끝나는 칸, 짧은 칸부터 (긴 칸이 먼저면 모자란 높이를 두 번 더한다)
        have = sum(rows[i:i + n])
        if need > have and i + n - 1 < len(rows):
            rows[i + n - 1] += need - have
    return rows


def _table_height(t, st):
    m = re.search(r'<hp:outMargin\b([^>]*)/>', t.prefix)
    out = (_num(m.group(1), 'top') + _num(m.group(1), 'bottom')) if m else 0
    return sum(_row_heights(t, st)) + out


def estimate(doc, wide_space=False, width_k=1.0, body_k=1.0):
    """구역마다 어림한 쪽 수와 쪽이 시작되는 문단. [{'section', 'pages', 'starts': [주소], 'gaps': [(주소, 남긴 빈 높이 비율)]}]

    wide_space: 빈칸을 반 글자 너비로 본다. 한글은 글꼴에 맞춘 좁은 빈칸(0.3)으로 줄을 나누지만 빈칸을 반 글자로 그리는
    보기 프로그램도 있어, 양쪽 모두에서 들어가는지 볼 때 쓴다 (줄이 더 많이 나온다).
    width_k: 글자 너비에 곱할 값. 한글의 실제 너비는 어림과 1~2% 다르므로, 조금 바꿔 셈해도 같은지 볼 때 쓴다.
    body_k: 쪽 높이에 곱할 값. 꽉 찬 쪽이 한글에서 한 줄 넘칠 수 있는지 볼 때 0.97 쯤으로 준다."""
    if wide_space or width_k != 1.0:
        keep = dict(CHAR_K)
        if wide_space:
            CHAR_K['space'] = 0.5
        for k in CHAR_K:
            CHAR_K[k] *= width_k
        try:
            return estimate(doc, body_k=body_k)
        finally:
            CHAR_K.update(keep)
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
        body = (ph - sum(_num(a, k) for k in ('header', 'footer', 'top', 'bottom'))) * body_k
        used, pages, starts, gaps, alone, carry = 0, 1, [], [], [], []
        recent = []
        heights = {}
        full_width, full_body = width, body
        lay = {'cols': 1, 'col': 0, 'base': 0}            # 단 수, 지금 단, 이 쪽에서 단을 바꾸기 전에 쓴 높이
        def advance():
            """다음 단으로. 마지막 단이었으면 다음 쪽으로 (쪽이 늘었으면 True)."""
            lay['col'] += 1
            if lay['col'] < lay['cols']:
                return False
            lay['col'], lay['base'] = 0, 0
            return True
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
            for q in reversed(recent[-4:]):
                short = len(q.text().strip()) <= 20 and (not q.tables or all(len(H.flatten(t.rows)) == 1 for t in q.tables))
                if not short:
                    break
                heads.append(q)
            if heads and any(q.text().strip() or q.tables for q in heads):
                alone.append(heads[-1].addr)
        plist = [q for q in H.flatten(s.paras) if isinstance(q, H.Para)]
        before = dict((id(n), q) for q, n in zip(plist, plist[1:]))
        for p in plist:
            if len(recent) > 30:
                recent.pop(0)
            cp = re.search(r'<hp:colPr\b([^>]*)>', p.own())
            if cp:                                       # 단 설정 (구역 처음이나 중간에서 바뀐다)
                n = max(1, _num(cp.group(1), 'colCount', 1))
                if n != lay['cols'] or lay['cols'] > 1:
                    lay['base'] += used if lay['cols'] == 1 or lay['col'] == 0 else (full_body - lay['base'])
                    lay['cols'], lay['col'], used = n, 0, 0
                    width = int((full_width - _num(cp.group(1), 'sameGap') * (n - 1)) / n)
            body = max(full_body - lay['base'], 1)
            if (H.attr(p.open, 'pageBreak') == '1') and (used > 0 or lay['col'] > 0 or lay['base'] > 0):
                pages += 1
                starts.append(p.addr)
                used, lay['col'], lay['base'] = 0, 0, 0
                body = full_body
            elif H.attr(p.open, 'columnBreak') == '1' and used > 0:
                if advance():
                    pages += 1
                    starts.append(p.addr)
                    body = full_body
                used = 0
            h, tail = _para_metrics(p, width, st)
            h = _saved_lead(p, before.get(id(p)), st, body) or h
            heights[id(p)] = h
            wide = [t for t in p.tables if 'treatAsChar="1"' not in t.prefix and _num((re.search(r'<hp:sz\b([^>]*)>', t.prefix) or [0, ''])[1], 'width') > width * 1.2]
            if lay['cols'] > 1 and lay['col'] == 0 and used == 0 and wide:       # 모든 단에 걸친 머리 표는 오른쪽 단에서도 자리를 차지한다
                lay['base'] += h
                recent.append(p)
                continue
            if used + h - tail <= body or used == 0:
                used += h
                while used - tail > body:                # 한 쪽(단)보다 큰 것
                    used -= body
                    if advance():
                        pages += 1
                    body = max(full_body - lay['base'], 1)
                recent.append(p)
                continue
            splittable = p.tables and all(H.attr(t.prefix, 'pageBreak') in ('CELL', 'TABLE') for t in p.tables)
            if splittable and all('treatAsChar="1"' in t.prefix for t in p.tables):
                splittable = False                           # 글자처럼 놓인 표는 한글이 행에서 나누지 않고 통째로 넘긴다 (한 쪽보다 커도 새 쪽에서 시작한다)
            if splittable:
                rows = [rh for t in p.tables for rh in _row_heights(t, st)]
                for rh in rows:
                    if used + rh > body and used > 0:
                        mh = 0
                        turned = advance()
                        if rh == rows[0] and turned:
                            moved = carried()
                            mh = sum(heights[id(q)] for q in moved)
                            if moved and mh < used:
                                recent = recent[:len(recent) - len(moved)]
                                carry.append(moved[-1].addr)
                            else:
                                mh = 0
                            newpage(p)
                        if turned:
                            pages += 1
                            starts.append(p.addr)
                        body = max(full_body - lay['base'], 1)
                        used = mh
                    used += rh
                continue
            turned = advance()
            if not turned:                               # 같은 쪽의 다음 단으로 (묶인 앞 문단도 함께)
                moved = carried()
                mh = sum(heights[id(q)] for q in moved)
                if moved and mh < used:
                    carry.append(moved[-1].addr)
                used = h + (mh if moved and mh < used else 0)
                while used - tail > body:
                    used -= body
                    if advance():
                        pages += 1
                    body = max(full_body - lay['base'], 1)
                recent.append(p)
                continue
            moved = carried()
            mh = sum(heights[id(q)] for q in moved)
            if moved and mh < used:
                recent = recent[:len(recent) - len(moved)]
                carry.append(moved[-1].addr)
            else:
                moved, mh = [], 0
            gaps.append(((moved[-1] if moved else p).addr, round(1 - (used - mh) / float(body), 2)))
            newpage(p)
            recent = moved[::-1] + [p]
            pages += 1
            starts.append((moved[-1] if moved else p).addr)
            body = full_body
            used = mh + h
            while used - tail > body:
                used -= body
                if advance():
                    pages += 1
        body = full_body
        out.append({'section': s.index, 'pages': pages, 'starts': starts, 'gaps': gaps, 'alone': alone, 'carry': carry, 'last_fill': round(used / float(body), 2), 'body': body})
    return out

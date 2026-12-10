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

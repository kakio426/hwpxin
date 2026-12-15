#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""서식 살피기: 채울 칸, 체크 표시, 누름틀, 표의 합계.

  python3 form.py 서식.hwpx            # 채울 칸·체크 표시·누름틀 목록과 합계 검산
  python3 form.py 서식.hwpx --json

read_hwpx.py 서식.hwpx --form 과 같다.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H

BOXES = '□☐▢'
CHECKED = '■☑▣☒'
FRAME = re.compile(r'[○◯〇0\.\-~()（）\[\]년월일시분초:/인서명원명개회교건점%·,_＿]*')
TOTAL = re.compile(r'^(?:합계|총계|총합계|소계|계|누계|총액|합)$')
SAMPLE = re.compile(r'(?<![A-Za-z])[OＯ○◯〇]{2,}(?![A-Za-z])|(?<![\d.,])00(?![\d.,]*\d[1-9])(?=\D|$)|홍길동|김철수|이영희')
NUM = re.compile(r'^[\(\[△▲\-−+]?\s*\d[\d,]*(?:\.\d+)?\s*[\)\]]?\s*(?:원|천원|만원|명|개|회|건|점|교|시간|학급|%)?$')


def grid_of(table):
    """(행, 열) -> 칸. 병합된 칸은 차지하는 모든 자리에 들어간다."""
    g = {}
    for r in table.rows:
        if r.deleted:
            continue
        for c in r.cells:
            for dr in range(c.rowspan):
                for dc in range(c.colspan):
                    g[(c.row + dr, c.col + dc)] = c
    return g


def blank_kind(text):
    s = H.squash(text)
    if not s:
        return '빈 칸'
    if s in ('○', '◯', '〇', 'O', 'o', '×', 'X', '-', '0'):      # 표시나 값으로 적은 한 글자
        return None
    if FRAME.fullmatch(s) and not re.fullmatch(r'[\d,.]+', s):
        return '틀만 있음'
    if len(s) <= 40 and SAMPLE.search(' '.join(str(text).split())):
        return '예시 값'                   # "OOO", "OO 학교", "2026. 00. 00.(  ) 00:00", "약 00명", "홍길동"
    return None


def label_for(g, cell):
    """빈 칸의 이름표: 왼쪽으로 가장 가까운 글자 있는 칸, 위로 가장 가까운 글자 있는 칸."""
    left = up = ''
    valueish = lambda t: number(t) is not None or bool(re.fullmatch(r'[\d,.()\s~\-:/]+', t.strip()))
    c = cell.col - 1
    while c >= 0:
        n = g.get((cell.row, c))
        if n is not None and n is not cell and not blank_kind(n.text()) and not valueish(n.text()):
            left = n.text()                    # 숫자만 든 칸은 이름표가 아니라 옆 칸의 값이다
            break
        c -= 1
    r = cell.row - 1
    while r >= 0:
        n = g.get((r, cell.col))
        if n is not None and n is not cell and not blank_kind(n.text()) and not valueish(n.text()):
            if n.colspan <= cell.colspan:      # 표 전체에 걸친 제목 칸은 이름표가 아니다
                up = n.text()
            break
        r -= 1
    return ' '.join(left.split()), ' '.join(up.split())


def number(text):
    s = text.strip()
    if not s or not NUM.match(s):
        return None
    neg = s[0] in '△▲-−(' and not s.startswith('(+')
    m = re.search(r'\d[\d,]*(?:\.\d+)?', s)
    v = float(m.group(0).replace(',', ''))
    return -v if neg else v


def tables_of(doc):
    for sec in doc.sections:
        if sec.deleted:
            continue
        for p in sec.paras:
            if p.deleted:
                continue
            for t in H.walk_tables(p):
                yield t


def scan(doc):
    """채울 칸, 체크 표시, 누름틀을 찾는다."""
    blanks, checks, fields = [], [], []
    deepest = {}
    for t in tables_of(doc):
        g = grid_of(t)
        for r in t.rows:
            if r.deleted:
                continue
            for c in r.cells:
                text = c.text()
                kind = blank_kind(text)
                if kind:
                    left, up = label_for(g, c)
                    if left or up:
                        blanks.append({'at': c.addr, 'kind': kind, 'left': left, 'up': up, 'text': ' '.join(text.split())})
    from edit_hwpx import all_paras
    for p in all_paras(doc):
        text = p.shown() if p.boxes_in() else p.text()             # 양식 개체의 체크 상자도 선택 칸이다
        n_marks = sum(text.count(ch) for ch in BOXES + CHECKED)
        lone = n_marks == 1 and text.lstrip()[:1] in BOXES + CHECKED      # 개조식 머리표(□ 배경)는 체크 표시가 아니다
        if n_marks and re.search(r'[%s]\s*,' % re.escape(BOXES), text):   # "□, △ 등을 사용하여" 같은 본문
            n_marks = 0
        if n_marks and re.search(r'[0-9A-Za-z][%s]|[%s][0-9]' % (re.escape(BOXES), re.escape(BOXES)), text) and n_marks == len(re.findall(r'[0-9A-Za-z][%s]|[%s][0-9]' % (re.escape(BOXES), re.escape(BOXES)), text)):
            n_marks = 0                        # "202□학년도" 처럼 숫자 자리를 비워 둔 것
        if n_marks >= 2 or (n_marks == 1 and (not lone or ('.t' in p.addr and len(text.strip()) <= 40))):
            checks.append({'at': p.addr, 'text': ' '.join(text.split()), 'options': options(text)})
        for m in re.finditer(r'<hp:fieldBegin\b[^>]*>', p.xml() if hasattr(p, 'xml') else ''):
            tag = m.group(0)
            if 'CLICK_HERE' in tag:
                name = re.search(r'\bname="([^"]*)"', tag)
                if len(p.addr) >= len(deepest.get(tag, {'at': ''})['at']):      # 표를 품은 바깥 문단과 겹치지 않게
                    deepest[tag] = {'at': p.addr, 'name': H.unesc(name.group(1)) if name else ''}
    fields = list(deepest.values())
    # 칸이 아니라 글줄 안에 비워 둔 자리: "성명 :", "2027년   월   일", "(    )학년"
    gaps = []
    for p in all_paras(doc):
        text = p.text()
        t = text.strip()
        if not t or len(t) > 80:
            continue
        if (re.search(r'년\s{2,}월\s{2,}일|월\s{2,}일', text) or re.search(r'[가-힣)]\s*[:：]\s*$', t)
                or re.search(r'\(\s{3,}\)', text) or re.search(r'\s{3,}(?:학교|학년|반|번)(?:\s|$)', text)):
            gaps.append({'at': p.addr, 'text': ' '.join(text.split())})
    picks = []
    for p in all_paras(doc):
        text = ' '.join(p.text().split())
        if len(text) > 300 or text.count('/') < 2 or any(ch in text for ch in BOXES + CHECKED):
            continue
        head, sep, body = text.partition(':')
        if not sep:
            head, sep, body = text.partition('：')
        items = [x.strip() for x in (body if sep else text).split('/')]
        if len(items) >= 3 and all(0 < len(x) <= 25 for x in items) and not re.search(r'\d\s*/\s*\d', text):
            picks.append({'at': p.addr, 'items': items})
    return {'blanks': blanks, 'checks': checks, 'fields': fields, 'gaps': gaps, 'picks': picks}


def options(text):
    """체크 표시가 붙은 선택지: [(글자, 표시됨)]. 표시가 글자 앞에 오는 꼴과 뒤에 오는 꼴을 가린다."""
    marks = BOXES + CHECKED
    parts = re.split('([%s])' % re.escape(marks), text)
    if len(parts) < 3:
        return []
    before = parts[0].strip() == '' or len(parts[-1].strip()) > 0     # 표시가 앞에 붙는 꼴
    out = []

    def clean(label):
        label = label.strip(' \t,/·[]')
        if ')' in label and label.count(')') > label.count('('):      # "운전면허) 번호 :" → "운전면허"
            label = label[:label.index(')')] if '(' not in label[:label.index(')')] else label
        return label.strip(' \t,/·[]')
    if before:
        for i in range(1, len(parts) - 1, 2):
            label = clean(parts[i + 1])
            if label:
                out.append((label, parts[i] in CHECKED))
    else:
        for i in range(1, len(parts), 2):
            label = clean(parts[i - 1])
            if label:
                out.append((label, parts[i] in CHECKED))
    return out


SUBTOTAL = frozenset(('소계', '중계'))


def running(g, col, r):
    """이 열의 머리(합계 줄 위의 글자 칸)에 '누계'가 있으면 True."""
    for rr in range(0, r):
        x = g.get((rr, col))
        if x is not None and number(x.text()) is None and '누계' in H.squash(x.text()):
            return True
    return False


def sums(doc, stats=None):
    """합계·소계·계 라고 적힌 행이나 열의 숫자가 나머지의 합과 맞는지 본다. 맞지 않는 것만 돌려준다."""
    problems = []
    for t in tables_of(doc):
        g = grid_of(t)
        if not g:
            continue
        nrows = max(r for r, _ in g) + 1
        ncols = max(c for _, c in g) + 1
        for (r, c), cell in sorted(g.items()):
            if (cell.row, cell.col) != (r, c) or not TOTAL.match(H.squash(cell.text())):
                continue
            is_sub = H.squash(cell.text()) in SUBTOTAL
            # 합계 행: 같은 행의 숫자 칸마다, 위쪽(또는 아래쪽) 숫자들의 합과 비교
            if cell.col == 0 or all(number(g[(r, k)].text()) is None for k in range(0, c) if (r, k) in g):
                span = range(r, r + cell.rowspan)
                for col in range(c + cell.colspan, ncols):
                    tot = g.get((r, col))
                    if tot is None or tot.rowspan > 1:
                        continue
                    tv = number(tot.text())
                    if tv is None:
                        continue
                    if running(g, col, r):
                        continue                    # 누계 열은 줄마다 쌓인 값이라 더하지 않는다
                    for up, rows in ((True, range(r - 1, -1, -1)), (False, range(r + cell.rowspan, nrows))):
                        vals, seen = [], set()
                        for rr in rows:
                            x = g.get((rr, col))
                            if x is None or id(x) in seen or rr in span:
                                continue
                            seen.add(id(x))
                            head = g.get((rr, c))
                            if head is not None and TOTAL.match(H.squash(head.text())):
                                if is_sub:
                                    break           # 소계는 바로 앞 소계·합계 줄까지만 더한다
                                continue            # 합계는 소계 줄을 건너뛰고 원래 칸만 더한다(소계를 두 번 더하지 않는다)
                            v = number(x.text())
                            if v is not None and x.colspan == 1:
                                vals.append(v)
                        if len(vals) >= 2:
                            if stats is not None:
                                stats['checked'] = stats.get('checked', 0) + 1
                            if abs(sum(vals) - tv) > 0.005:
                                if up or r == 0:
                                    label = ' '.join(cell.text().split())
                                    problems.append({'at': tot.addr, 'label': label, 'written': tot.text().strip(), 'sum': fmt(sum(vals)),
                                                     'count': len(vals),
                                                     'msg': '"%s" 에 %s 로 적혀 있으나 위 %d칸의 합은 %s' % (label, tot.text().strip(), len(vals), fmt(sum(vals)))})
                            break
    problems += across(doc, stats)
    # 같은 칸이 위·아래 두 방향에서 걸리는 일을 막는다
    seen, out = set(), []
    for p in problems:
        if p['at'] not in seen:
            seen.add(p['at'])
            out.append(p)
    return out


BASE = re.compile(r'배정|예산|교부|편성|확보')
UNIT = re.compile(r'단가')
QTY = re.compile(r'수량|인원|횟수|개수|일수|차시|^명$|인수|매수')
AMOUNT = re.compile(r'금액|소요액|소요예산|예산액|^합계$|^계$|^금액')
SKIP = re.compile(r'단가|비율|%|율|번호|연번|^순|코드|학년|반|월|일$|기간|비고')


def across(doc, stats=None):
    """행 안의 계산: 배정액 − 집행액 = 잔액, 단가 × 수량 = 금액, 행 끝의 계 = 앞 칸들의 합."""
    out = []
    for t in tables_of(doc):
        g = grid_of(t)
        if not g:
            continue
        nrows = max(r for r, _ in g) + 1
        ncols = max(c for _, c in g) + 1
        # 머리 행: 위에서부터 숫자가 없는 행들 (표 제목처럼 한 칸이 전체를 덮는 행 포함)
        h = -1
        for r in range(nrows):
            cells = {id(g[(r, c)]): g[(r, c)] for c in range(ncols) if (r, c) in g}
            if any(number(c.text()) is not None for c in cells.values()):
                break
            h = r
        if h < 0 or h >= nrows - 1:
            continue
        names = []
        for c in range(ncols):
            seen, parts = set(), []
            for r in range(h + 1):
                x = g.get((r, c))
                if x is not None and id(x) not in seen and x.colspan < ncols:
                    seen.add(id(x))
                    parts.append(H.squash(x.text()))
            names.append(' '.join(p for p in parts if p))
        last = lambda c: names[c].split(' ')[-1] if names[c] else ''

        def cols(rx, exclude=None):
            return [c for c in range(ncols) if rx.search(last(c)) and not (exclude and exclude.search(last(c)))]
        rem = cols(re.compile(r'잔액$'))
        exe = cols(re.compile(r'집행(?:액|금액|실적)?(?:\(원\))?$'), re.compile(r'잔액'))
        base = cols(re.compile(r'(?:배정|예산|교부|편성|확보)(?:액|금액)?(?:\(원\))?$'), re.compile(r'집행|잔액'))
        unit, qty = cols(UNIT), cols(QTY, UNIT)
        amt = cols(AMOUNT, re.compile(r'단가|잔액|집행'))
        tot = [c for c in range(ncols) if TOTAL.match(last(c))]
        for r in range(h + 1, nrows):
            def val(c):
                x = g.get((r, c))
                if x is None or (x.row, x.col) != (r, c) or x.colspan > 1:
                    return None, None
                return number(x.text()), x
            if len(rem) == 1 and len(exe) == 1 and len(base) == 1:
                (b, _), (e, _), (v, cell) = val(base[0]), val(exe[0]), val(rem[0])
                if None not in (b, e, v):
                    if stats is not None:
                        stats['checked'] = stats.get('checked', 0) + 1
                    if abs(b - e - v) > 0.005:
                        out.append({'at': cell.addr, 'label': last(rem[0]), 'written': cell.text().strip(), 'sum': fmt(b - e), 'count': 2,
                                    'msg': '"%s" 에 %s 로 적혀 있으나 %s − %s 는 %s' % (last(rem[0]), cell.text().strip(), fmt(b), fmt(e), fmt(b - e))})
            if len(unit) == 1 and qty and len(amt) == 1 and amt[0] > unit[0]:
                u, _ = val(unit[0])
                qs = [val(c)[0] for c in qty if c < amt[0]]
                a, cell = val(amt[0])
                if u is not None and qs and None not in qs and a is not None:
                    prod = u
                    for q in qs:
                        prod *= q
                    if stats is not None:
                        stats['checked'] = stats.get('checked', 0) + 1
                    if abs(prod - a) > 0.5:
                        out.append({'at': cell.addr, 'label': last(amt[0]), 'written': cell.text().strip(), 'sum': fmt(prod), 'count': 1 + len(qs),
                                    'msg': '"%s" 에 %s 로 적혀 있으나 단가 × 수량은 %s' % (last(amt[0]), cell.text().strip(), fmt(prod))})
            for tc in tot:
                v, cell = val(tc)
                if v is None or tc < 2:
                    continue
                parts = []
                for c in range(tc):
                    if SKIP.search(last(c)) or TOTAL.match(last(c)):
                        continue
                    x, _ = val(c)
                    if x is not None:
                        parts.append(x)
                if len(parts) >= 2:
                    if stats is not None:
                        stats['checked'] = stats.get('checked', 0) + 1
                    if abs(sum(parts) - v) > 0.005 and not (rem or unit):
                        out.append({'at': cell.addr, 'label': last(tc), 'written': cell.text().strip(), 'sum': fmt(sum(parts)), 'count': len(parts),
                                    'msg': '"%s" 에 %s 로 적혀 있으나 왼쪽 %d칸의 합은 %s' % (last(tc), cell.text().strip(), len(parts), fmt(sum(parts)))})
    return out


def fmt(v):
    return '{:,}'.format(int(v)) if abs(v - round(v)) < 1e-9 else '{:,.2f}'.format(v)


def report(doc, width=60):
    res = scan(doc)
    cut = lambda s: s if not width or len(s) <= width else s[:width - 1] + '…'
    lines = []
    lines.append('== 채울 칸 %d개 (주소 | 이름표 | 지금 글자)' % len(res['blanks']))
    per_table = {}
    for b in res['blanks']:
        table = b['at'].rsplit('.r', 1)[0]
        per_table[table] = per_table.get(table, 0) + 1
        if per_table[table] > 24:              # 명부처럼 같은 칸이 줄줄이 이어지는 표
            continue
        label = b['left'] or b['up']
        if b['left'] and b['up'] and b['up'] != b['left']:
            label = '%s / 위: %s' % (b['left'], b['up'])
        lines.append('  %-22s | %s | %s' % (b['at'], cut(label), b['text'] or '(빈 칸)'))
    for table, n in per_table.items():
        if n > 24:
            lines.append('  %s 표에 빈 칸 %d개 더 (같은 꼴의 행이 이어짐. --at %s 로 봄)' % (table, n - 24, table))
    gaps = res.get('gaps') or []
    lines.append('== 글줄 안의 빈자리 %d곳 (칸이 아니라 글자 사이를 비워 둔 곳. replace 나 set 으로 채움)' % len(gaps))
    for gp in gaps[:40]:
        lines.append('  %-22s | %s' % (gp['at'], cut(gp['text'])))
    lines.append('== 체크 표시 %d곳 (주소 | 선택지, ✔는 이미 표시된 것)' % len(res['checks']))
    for c in res['checks']:
        opts = ', '.join(('✔' if on else '') + cut(l) for l, on in c['options']) or cut(c['text'])
        lines.append('  %-22s | %s' % (c['at'], opts))
    if res['fields']:
        lines.append('== 누름틀 %d개' % len(res['fields']))
        for f in res['fields']:
            lines.append('  %-22s | %s' % (f['at'], f['name'] or '(이름 없음)'))
    stats = {}
    bad = sums(doc, stats)
    lines.append('== 합계 검산: 합계 칸 %d개를 봄, %s' % (stats.get('checked', 0), '맞지 않아 보이는 곳 %d개 (표 짜임에 따라 틀린 경고일 수 있으니 직접 확인)' % len(bad) if bad else '맞지 않는 곳 없음'))
    for s in bad:
        lines.append('  %-22s | %s' % (s['at'], s['msg']))
    picks = res.get('picks') or []
    if picks:
        lines.append('== 해당 항목만 남기는 나열 %d곳 (pick 명령으로 고른 것만 남김)' % len(picks))
        for pk in picks:
            lines.append('  %-22s | %s' % (pk['at'], ', '.join(cut(x) for x in pk['items'])))
    return lines, res, bad


def main():
    H.setup_io()
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if len(args) != 1:
        print(__doc__)
        sys.exit(2)
    try:
        doc = H.Document(args[0])
    except H.EditError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    lines, res, bad = report(doc)
    if '--json' in sys.argv:
        print(json.dumps({'blanks': res['blanks'], 'checks': res['checks'], 'fields': res['fields'], 'sums': bad}, ensure_ascii=False, indent=1))
    else:
        print('\n'.join(lines))


if __name__ == '__main__':
    main()

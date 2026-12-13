#!/usr/bin/env python3
"""편집 명령과 만든 HWPX 를 검수한다.

사용법:
  python3 lint.py --ops 명령.json [--facts 사실.json]     # 명령에 적은 글자의 표기 검사
  python3 lint.py --hwpx 결과.hwpx                        # 파일의 구조 검사
  (둘을 함께 줘도 된다)

명령: 본문에 직접 적은 날짜·시각·금액 표기, 사실 값의 형식, 빈칸.
HWPX: 패키지 순서, XML 형식, 서식·그림 참조, 구역 설정, 표의 행·열·병합이 서로 맞는지.
문제가 있으면 종료 코드 1.
"""
import argparse
import json
import os
import re
import sys
import zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H
from facts import Facts, FactError, EMPTY, REF, load_facts

# 사실 값으로 적지 않고 직접 적은 표기를 찾는다.
RAW = [
    (re.compile(r'\d{4}-\d{1,2}-\d{1,2}'), '날짜를 2027-04-21 모양으로 직접 적었습니다. 사실 값으로 옮기고 {{이름|dateday}} 로 쓰세요.'),
    (re.compile(r'\d{4}\.\d{1,2}\.\d{1,2}'), '날짜의 연·월·일 사이에 빈칸이 없습니다. 2027. 4. 21. 로 적습니다.'),
    (re.compile(r'\d{4}\. \d{1,2}\. \d{1,2}(?![\d.])'), '날짜 끝에 마침표가 없습니다. 2027. 4. 21. 로 적습니다.'),
    (re.compile(r'\d{4}년 ?\d{1,2}월 ?\d{1,2}일'), '날짜를 년월일로 적었습니다. 2027. 4. 21. 로 적습니다.'),
    (re.compile(r'(오전|오후) ?\d{1,2}시'), '시각을 오전/오후로 적었습니다. 24시각제 14:00 으로 적습니다.'),
    (re.compile(r'\d{6}\s*-\s*[1-8]\d{6}'), '주민등록번호로 보이는 숫자가 있습니다. 명령이나 사실 파일에 적지 말고 문서에서 직접 채우세요.'),
    (re.compile(r'(?<![\d,])\d{4,}원'), '금액에 천 단위 쉼표가 없습니다. 사실 값으로 옮기고 {{이름|won}} 이나 {{이름|money}} 로 쓰세요.'),
]


def op_strings(op):
    if isinstance(op.get('text'), str):
        yield op['text']
    for v in (op.get('runs') or {}).values():
        if isinstance(v, str):
            yield v
    for v in op.get('cells') or []:
        if isinstance(v, str):
            yield v
    for item in op.get('items') or []:
        for v in (item.values() if isinstance(item, dict) else [item]):
            if isinstance(v, str):
                yield v
    for row in op.get('rows') or []:
        for v in row or []:
            if isinstance(v, str):
                yield v


def lint_ops(spec, values, meta=None):
    problems, notes = [], []
    facts = Facts(values, meta)
    for i, op in enumerate(spec.get('ops') or []):
        where = 'ops[%d] %s %s' % (i, op.get('op'), op.get('at', ''))
        for s in op_strings(op):
            literal = REF.sub('', s)
            for rx, msg in RAW:
                m = rx.search(literal)
                if m:
                    problems.append('%s: "%s" %s' % (where, m.group(0), msg))
            if EMPTY in literal:
                notes.append('%s: 직접 적은 ○○ 가 있습니다. 사실 값을 null 로 두면 빈칸 목록에 잡힙니다.' % where)
            try:
                facts.resolve(s)
            except FactError as e:
                problems.append('%s: %s' % (where, e))
    for k in facts.unfilled:
        notes.append('빈칸: 사실 "%s" 값이 없어 ○○ 로 남습니다.' % k)
    for k in sorted(set(values) - facts.used):
        notes.append('쓰이지 않은 사실: "%s"' % k)
    return problems, notes


def check_table(t, problems):
    rows = t.rows
    ncols = t.ncols
    if int(H.attr(t.prefix, 'rowCnt', '0')) != len(rows):
        problems.append('%s: rowCnt(%s)와 실제 행 수(%d)가 다릅니다.' % (t.addr, H.attr(t.prefix, 'rowCnt'), len(rows)))
    grid = {}
    for ri, r in enumerate(rows):
        for c in r.cells:
            if c.row != ri:
                problems.append('%s: 칸의 행 번호(%d)가 놓인 행(%d)과 다릅니다.' % (c.addr, c.row, ri))
            for y in range(c.row, c.row + c.rowspan):
                for x in range(c.col, c.col + c.colspan):
                    if (y, x) in grid:
                        problems.append('%s: %d행 %d열이 다른 칸(%s)과 겹칩니다.' % (c.addr, y, x, grid[(y, x)]))
                    grid[(y, x)] = c.addr
                    if y >= len(rows) or x >= ncols:
                        problems.append('%s: 병합이 표 밖(%d행 %d열)으로 나갑니다.' % (c.addr, y, x))
    holes = [(y, x) for y in range(len(rows)) for x in range(ncols) if (y, x) not in grid]
    if holes:
        problems.append('%s: 칸이 없는 자리가 있습니다 (행, 열): %s' % (t.addr, holes[:6]))


def lint_hwpx(path):
    problems = []
    if not os.path.exists(path):
        return ['파일이 없습니다: %s' % path]
    if not zipfile.is_zipfile(path):
        return ['%s: HWPX 파일이 아닙니다.' % os.path.basename(path)]
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        if infos[0].filename != 'mimetype' or infos[0].compress_type != zipfile.ZIP_STORED:
            problems.append('mimetype 이 첫 항목이 아니거나 압축되어 있습니다.')
        files = {i.filename: z.read(i.filename) for i in infos}
    names = set(files)
    for n, data in files.items():
        if n.endswith(('.xml', '.hpf', '.rdf')):
            try:
                ET.fromstring(data)
            except ET.ParseError as e:
                problems.append('%s: XML 형식 오류 (%s)' % (n, e))
    if problems:
        return problems
    for must in ('Contents/content.hpf', 'Contents/header.xml'):
        if must not in names:
            problems.append('%s 가 패키지에 없습니다.' % must)
    if problems:
        return problems
    hpf = files.get('Contents/content.hpf', b'').decode('utf-8', 'replace')
    items = {H.attr(i, 'id', ''): H.attr(i, 'href', '') for i in re.findall(r'<opf:item\b[^>]*/>', hpf)}
    for href in items.values():
        if href not in names:
            problems.append('content.hpf 가 가리키는 %s 가 패키지에 없습니다.' % href)
    header = files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
    secs = sorted((n for n in names if H.SECTION_NAME.search(n)), key=lambda n: int(H.SECTION_NAME.search(n).group(1)))
    if [int(H.SECTION_NAME.search(n).group(1)) for n in secs] != list(range(len(secs))):
        problems.append('구역 파일 번호가 0부터 이어지지 않습니다: %s' % secs)
    m = re.search(r'\bsecCnt="(\d+)"', header)
    if m and int(m.group(1)) != len(secs):
        problems.append('header.xml 의 secCnt(%s)가 구역 파일 수(%d)와 다릅니다.' % (m.group(1), len(secs)))
    for n in secs:
        if n not in items.values():
            problems.append('%s 가 content.hpf 목록에 없습니다.' % n)
    defined = {
        'charPrIDRef': set(re.findall(r'<hh:charPr\b[^>]*?\sid="(\d+)"', header)),
        'paraPrIDRef': set(re.findall(r'<hh:paraPr\b[^>]*?\sid="(\d+)"', header)),
        'borderFillIDRef': set(re.findall(r'<hh:borderFill\b[^>]*?\sid="(\d+)"', header)),
        'styleIDRef': set(re.findall(r'<hh:style\b[^>]*?\sid="(\d+)"', header)),
    }
    for n in secs:
        sec = files[n].decode('utf-8', 'replace')
        if H.EMPTY_CTRL.search(sec):
            problems.append('%s: 속이 빈 조종 표시(<hp:ctrl/>)가 %d개 있습니다. 한글이 손상된 문서로 보거나 열다가 꺼질 수 있습니다.'
                            % (n, len(H.EMPTY_CTRL.findall(sec))))
        for ref, ids in defined.items():
            missing = set(re.findall(r'\b%s="(\d+)"' % ref, sec)) - ids
            if missing:
                problems.append('%s: header.xml 에 없는 %s %s' % (n, ref, sorted(missing, key=int)))
        for ref in set(re.findall(r'binaryItemIDRef="([^"]+)"', sec)):
            if ref not in items:
                problems.append('%s: 그림 %s 가 content.hpf 목록에 없습니다.' % (n, ref))
        first_end = sec.find('<hp:linesegarray')
        head = sec[:sec.find('</hp:secPr>') + 1] if '</hp:secPr>' in sec else ''
        if sec.count('<hp:secPr') != 1:
            problems.append('%s: 구역 설정(secPr)이 %d개입니다. 구역마다 하나여야 합니다.' % (n, sec.count('<hp:secPr')))
        elif head.count('<hp:p ') != 1:
            problems.append('%s: 구역 설정(secPr)이 첫 문단에 있지 않습니다.' % n)
    try:
        doc = H.Document(path)
        for s in doc.sections:
            for p in s.paras:
                for t in H.walk_tables(p):
                    check_table(t, problems)
    except H.EditError as e:
        problems.append('구조를 읽지 못했습니다: %s' % e)
    return problems


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--ops')
    ap.add_argument('--facts')
    ap.add_argument('--hwpx')
    ap.add_argument('--letter', help='공문 본문 글(.txt)의 작성 규칙 검사: 항목 기호 순서, 끝 표시, 붙임, 금액, 시각')
    a = ap.parse_args()
    if not a.ops and not a.hwpx and not a.letter:
        ap.error('--ops, --hwpx, --letter 중 하나는 있어야 합니다.')
    problems, notes = [], []
    if a.ops:
        with open(a.ops, encoding='utf-8') as f:
            spec = json.load(f)
        shared = {}
        if a.facts:
            with open(a.facts, encoding='utf-8') as f:
                shared = json.load(f)
        values, meta = load_facts(shared, spec.get('facts') or {})
        problems, notes = lint_ops(spec, values, meta)
    if a.hwpx:
        problems += lint_hwpx(a.hwpx)
        try:                                                   # 글 속 낱말: 맞춤법, 외래어 표기, 차별·비하 표현 (쉬운 말 권고는 공문 본문 검사에서만)
            import words
            import hwpxlib as _H
            from edit_hwpx import all_paras as _paras
            body = '\n'.join(p.text() for p in _paras(_H.Document(a.hwpx)))
            notes += [re.sub(r'^\d+줄: ', '', n) for n in words.notes(body, plain=False)]
        except Exception:
            pass
    if a.letter:
        import gonmun
        import facts as F
        with open(a.letter, encoding='utf-8-sig') as f:
            body = f.read()
        p2, n2 = gonmun.check(body)
        problems += p2 + F.verify_text(body)
        notes += n2
    for p in problems:
        print('문제  ' + p)
    for n in notes:
        print('확인  ' + n)
    print('문제 %d건, 확인 %d건' % (len(problems), len(notes)))
    sys.exit(1 if problems else 0)


if __name__ == '__main__':
    main()

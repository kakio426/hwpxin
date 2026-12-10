#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""명단별 개인 문서: 서식 한 장과 명단으로 한 사람씩 문서를 만든다 (상장, 개인 통지문, 상담 결과 안내 등).

  python3 merge.py 서식.hwpx 명단.xlsx -o 출력폴더 [--name "{{번호}}_{{이름}}"] [--combine 합본.hwpx]
  python3 merge.py 서식.hwpx 명단.csv  -o 출력폴더 --sheet 시트이름 --header 2 --where "반=3"

서식에는 바꿀 자리마다 {{열이름}} 을 적어 둔다 (한글에서 그냥 글자로 적으면 된다). 열이름은 명단의 첫 행(머리 행)
글자와 같아야 한다. {{생년월일|longdate}} 처럼 형식을 붙일 수 있다 (형식은 SKILL.md 의 표).
--ops 로 편집 명령(JSON 목록)을 함께 줄 수 있다. 명령 안의 {{열이름}} 도 사람마다 바뀐다.

- 명단의 빈 칸은 빈 글자로 들어간다.
- --combine 을 주면 모든 사람의 문서를 쪽을 나눠 한 파일로 합친다 (인쇄용).
- 이름이 같은 파일이 나오면 뒤에 번호를 붙인다.
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hwpxlib as H
import facts as F
from edit_hwpx import Editor, all_paras

FIELD = re.compile(r'\{\{\s*([^{}|]+?)\s*(?:\|\s*([^{}]+?)\s*)?\}\}')
NFC = lambda s: unicodedata.normalize('NFC', s)


def read_rows(path, sheet=None, header=1):
    """명단을 [{열이름: 값}] 으로. xlsx, csv, json 을 받는다."""
    low = path.lower()
    if low.endswith('.json'):
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise H.EditError('명단 JSON 은 [{"이름": "…", …}, …] 꼴이어야 합니다.')
        return [{NFC(str(k)).strip(): v for k, v in r.items()} for r in data]
    if low.endswith('.csv'):
        raw = open(path, 'rb').read()
        for enc in ('utf-8-sig', 'cp949'):
            try:
                text = raw.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise H.EditError('CSV 의 글자 인코딩을 알 수 없습니다 (UTF-8 이나 CP949 로 저장해 주세요).')
        table = list(csv.reader(text.splitlines()))
    elif low.endswith(('.xlsx', '.xls')):
        from xlsx import Xlsx, col_num
        if low.endswith('.xls'):
            from xls import Xls as Xlsx
        x = Xlsx(path)
        grid = {}
        for addr, val, _ in x.cells(sheet):
            m = re.fullmatch(r'([A-Z]+)(\d+)', addr.split('!')[-1])
            grid[(int(m.group(2)), col_num(m.group(1)))] = val
        if not grid:
            return []
        rows = max(r for r, _ in grid)
        cols = max(c for _, c in grid)
        table = [[grid.get((r, c), '') for c in range(1, cols + 1)] for r in range(1, rows + 1)]
    else:
        raise H.EditError('명단은 .xlsx, .csv, .json 만 받습니다.')
    if len(table) < header:
        return []
    heads = [NFC(str(h)).strip() for h in table[header - 1]]
    out = []
    for row in table[header:]:
        if not any(str(v).strip() for v in row):
            continue
        out.append({h: (row[i] if i < len(row) else '') for i, h in enumerate(heads) if h})
    return out


def show(value, fmt):
    if value is None or str(value).strip() == '':
        return ''
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if fmt:
        if fmt in ('date', 'dateday', 'md', 'longdate', 'longday', 'longdayfull', 'kmd') and isinstance(value, str):
            m = re.search(r'(\d{4})\D+(\d{1,2})\D+(\d{1,2})', value)
            if m:
                value = '%04d-%02d-%02d' % tuple(int(x) for x in m.groups())
        if fmt in ('num', 'won', 'money', 'cheonwon') and isinstance(value, str) and re.fullmatch(r'-?[\d,]+', value.strip()):
            value = int(value.replace(',', ''))
        return F.format_value(value, fmt)
    return str(value)


def fill(doc, row, where='서식'):
    """문서의 모든 문단(표·글상자·머리말 포함)에서 {{열이름}} 을 그 사람의 값으로 바꾼다."""
    missing = set()
    for p in all_paras(doc):
        guard = 0
        while True:
            text = p.text()
            m = FIELD.search(text)
            if not m or guard > 200:
                break
            guard += 1
            key, fmt = NFC(m.group(1)), m.group(2)
            if key not in row:
                missing.add(key)
                value = ''
            else:
                value = show(row[key], fmt)
            if p.replace_text(m.group(0), value, m.start()) < 0:
                break
    return missing


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', ' ', s).strip()
    return s[:80] or '문서'


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('template')
    ap.add_argument('roster')
    ap.add_argument('-o', '--out', required=True, help='개인별 문서를 둘 폴더')
    ap.add_argument('--name', help='파일 이름 틀 (기본: 첫 열의 값). 예: "{{번호}}_{{이름}}_상장"')
    ap.add_argument('--sheet', help='엑셀 시트 이름')
    ap.add_argument('--header', type=int, default=1, help='명단의 머리 행 번호 (기본 1)')
    ap.add_argument('--where', action='append', default=[], help='이 조건에 맞는 사람만. 예: "반=3"')
    ap.add_argument('--ops', help='사람마다 함께 적용할 편집 명령 (JSON 목록 파일)')
    ap.add_argument('--combine', help='모두를 쪽을 나눠 합친 파일')
    a = ap.parse_args()
    try:
        rows = read_rows(a.roster, a.sheet, a.header)
        for cond in a.where:
            k, _, v = cond.partition('=')
            rows = [r for r in rows if str(r.get(NFC(k.strip()), '')).strip() == v.strip()]
        if not rows:
            raise H.EditError('명단에 사람이 없습니다 (머리 행 번호와 조건을 확인하세요).')
        heads = list(rows[0].keys())
        ops = []
        if a.ops:
            with open(a.ops, encoding='utf-8') as f:
                ops = json.load(f)
            ops = ops.get('ops', ops) if isinstance(ops, dict) else ops
        probe = H.Document(a.template)
        used = set()
        for p in all_paras(probe):
            used |= set(NFC(m.group(1)) for m in FIELD.finditer(p.text()))
        used |= set(NFC(m.group(1)) for m in FIELD.finditer(json.dumps(ops, ensure_ascii=False)))
        if not used:
            raise H.EditError('서식에 바꿀 자리 {{열이름}} 이 없습니다. 한글에서 바꿀 자리에 {{이름}} 처럼 적어 주세요.')
        unknown = sorted(used - set(heads))
        if unknown:
            raise H.EditError('서식의 %s 이 명단의 열에 없습니다. 명단의 열: %s' % (', '.join('{{%s}}' % u for u in unknown), ', '.join(heads)))
        os.makedirs(a.out, exist_ok=True)
        made, seen = [], set()
        for i, row in enumerate(rows, 1):
            doc = H.Document(a.template)
            if ops:
                text = json.dumps(ops, ensure_ascii=False)
                text = FIELD.sub(lambda m: json.dumps(show(row.get(NFC(m.group(1)), ''), m.group(2)), ensure_ascii=False)[1:-1], text)
                Editor(doc, F.Facts({})).run(json.loads(text))
            fill(doc, row)
            pattern = a.name or '{{%s}}' % heads[0]
            name = safe_name(FIELD.sub(lambda m: show(row.get(NFC(m.group(1)), ''), m.group(2)), pattern)) or 'p%d' % i
            base, k = name, 2
            while name in seen:
                name = '%s_%d' % (base, k)
                k += 1
            seen.add(name)
            path = os.path.join(a.out, name + '.hwpx')
            doc.save(path)
            made.append(path)
        print('개인별 문서 %d개: %s' % (len(made), os.path.abspath(a.out)))
        if a.combine:
            import docmerge
            book = H.Document(made[0])
            for path in made[1:]:
                src = H.Document(path)
                last = H.flatten(book.sections[-1].paras)[-1]
                docmerge.import_paras(book, src, H.flatten(src.sections[0].paras), last, page_break=True)
            book.save(a.combine)
            print('합본: %s (%d명, 사람마다 새 쪽)' % (os.path.abspath(a.combine), len(made)))
        if len(probe.sections) > 1 and a.combine:
            print('확인  서식의 구역이 %d개입니다. 합본에는 각 사람의 첫 구역만 들어갑니다.' % len(probe.sections))
    except (H.EditError, F.FactError) as e:
        sys.exit(str(e))


if __name__ == '__main__':
    main()

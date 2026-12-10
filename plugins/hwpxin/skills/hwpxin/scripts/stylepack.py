#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""우리 학교 서식 묶음: 학교가 실제로 쓴 한글 문서 몇 건에서 서식만 뽑아 작은 JSON 으로 저장한다.

  python3 stylepack.py 견본1.hwpx [견본2.hwpx …] -o 우리학교.서식.json

뽑는 것: 용지 방향과 여백, 본문 글꼴과 크기, 제목 글꼴과 크기, 줄 간격, 표 제목 행의 바탕색, 자주 쓰는 항목 기호의 순서.
값마다 견본 몇 건 중 몇 건이 그랬는지 함께 적는다. 견본은 1~10건, .hwp 는 옆에 .hwpx 로 바꿔 읽는다.
본문 글자와 개인정보는 담지 않는다 (글자 수와 모양 번호만 센다). 견본 파일은 건드리지 않는다.

만든 서식 묶음은 newdoc.py --style 우리학교.서식.json 으로 새 문서에 입힌다.
"""
import argparse
import collections
import json
import os
import re
import statistics
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

KIND = 'hwpxin 서식 묶음'
TOKEN = re.compile(r'<hp:p [^>]*>|<hp:run charPrIDRef="\d+"|<hp:t>.*?</hp:t>|<hp:tbl [^>]*>|</hp:tbl>|<hp:tr>|<hp:tc [^>]*>', re.S)
SECTION = re.compile(r'Contents/section(\d+)\.xml$')
SYMBOLS = '□■○●◦◯❍-–·ㆍ▪▫▶▷◆◇◈•'                              # ※ 는 참고 글 표시라 항목 단계로 세지 않는다
NUMBERS = [(re.compile(r'[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ]\.'), 'Ⅰ.'), (re.compile(r'\d{1,2}\.(?=\s)'), '1.'), (re.compile(r'[가나다라마바사아자차카타파하]\.(?=\s)'), '가.'),
           (re.compile(r'\d{1,2}\)'), '1)'), (re.compile(r'[가나다라마바사아자차카타파하]\)'), '가)'), (re.compile(r'\(\d{1,2}\)'), '(1)'),
           (re.compile(r'\([가나다라마바사아자차카타파하]\)'), '(가)'), (re.compile(r'[①-⑳]'), '①'), (re.compile(r'[㉮-㉻]'), '㉮')]
SAME = {'●': '○', '◯': '○', '❍': '○', '◦': '○', '–': '-', 'ㆍ': '·', '•': '·'}     # 같은 뜻으로 쓰는 기호는 하나로 센다


class PackError(Exception):
    """견본을 읽을 수 없을 때. 이유를 한 문장으로 담는다."""


def attr(tag, name, default=None):
    m = re.search(r'\b%s="([^"]*)"' % re.escape(name), tag)
    return m.group(1) if m else default


def to_mm(v):
    return round(int(v) / 283.465)


def marker(text):
    """문단 첫머리의 항목 기호. 없으면 None."""
    for rx, name in NUMBERS:
        if rx.match(text):
            return name
    if text[:1] in SYMBOLS and len(text) > 2 and (text[1] == ' ' or text[0] not in '-–·ㆍ•'):
        return SAME.get(text[0], text[0])
    return None


def read_one(path):
    """문서 하나에서 서식 값을 뽑는다. 글자는 세기만 하고 담지 않는다."""
    name = os.path.basename(path)
    if not os.path.isfile(path):
        raise PackError('파일이 없습니다: %s' % path)
    if not zipfile.is_zipfile(path):
        raise PackError('%s: 한글 문서(.hwpx)가 아닙니다.' % name)
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        secs = sorted((n for n in names if SECTION.search(n)), key=lambda n: int(SECTION.search(n).group(1)))
        if 'Contents/header.xml' not in names or not secs:
            raise PackError('%s: 한글 문서(.hwpx)의 구조가 아닙니다.' % name)
        header = z.read('Contents/header.xml').decode('utf-8', 'replace')
        body = ''.join(z.read(n).decode('utf-8', 'replace') for n in secs)
    m = re.search(r'<hh:fontface lang="HANGUL".*?</hh:fontface>', header, re.S)
    faces = dict(re.findall(r'<hh:font id="(\d+)" face="([^"]*)"', m.group(0))) if m else {}
    chars = {}
    for m in re.finditer(r'<hh:charPr id="(\d+)" height="(\d+)".*?<hh:fontRef hangul="(\d+)"', header, re.S):
        chars[m.group(1)] = (faces.get(m.group(3), ''), int(m.group(2)) / 100.0)
    paras = {}
    for m in re.finditer(r'<hh:paraPr id="(\d+)".*?</hh:paraPr>', header, re.S):
        d = m.group(0)
        g = lambda rx: (lambda x: int(x.group(1)) if x else 0)(re.search(rx, d))
        ls = re.search(r'<hh:lineSpacing type="(\w+)" value="(\d+)"', d)
        paras[m.group(1)] = dict(left=g(r'<hc:left value="(-?\d+)"'), indent=g(r'<hc:intent value="(-?\d+)"'),
                                 line=int(ls.group(2)) if ls and ls.group(1) == 'PERCENT' else None)
    fills = {}
    for m in re.finditer(r'<hh:borderFill id="(\d+)".*?</hh:borderFill>', header, re.S):
        c = re.search(r'<hc:winBrush faceColor="([^"]*)"', m.group(0))
        fills[m.group(1)] = c.group(1).upper() if c and c.group(1).lower() != 'none' else None

    out = {}
    page = re.search(r'<hp:pagePr [^>]*>', body)
    margin = re.search(r'<hp:margin [^>]*header=[^>]*>', body)
    if page and margin:
        out['page'] = ('가로' if attr(page.group(0), 'landscape') == 'NARROWLY' else '세로',) + tuple(
            to_mm(attr(margin.group(0), k, '0')) for k in ('top', 'bottom', 'left', 'right', 'header', 'footer'))
    by_char, by_line = collections.Counter(), collections.Counter()
    early, heads, marks = [], collections.Counter(), {}
    cur_char, para, tables = None, None, []

    def close(p):
        """문단 하나가 끝났을 때: 줄 간격과 항목 기호를 센다."""
        if not p or not p['text'].strip():
            return
        pr = paras.get(p['pid'])
        if not pr:
            return
        if pr['line']:
            by_line[pr['line']] += p['n']                         # 줄 간격은 글자 수로 무게를 둔다 (표의 짧은 칸에 휘둘리지 않게)
        raw = p['text'].replace('　', '  ')
        mk = marker(raw.lstrip())
        if mk:
            size = chars.get(p['cid'], ('', 10))[1]
            lead = len(raw) - len(raw.lstrip())
            marks.setdefault(mk, []).append(pr['left'] + max(pr['indent'], 0) + lead * size * 50)

    for tok in TOKEN.finditer(body):
        t = tok.group(0)
        if t.startswith('<hp:p '):
            close(para)
            para = dict(pid=attr(t, 'paraPrIDRef', '0'), text='', cid=None, n=0)
        elif t.startswith('<hp:run'):
            cur_char = attr(t, 'charPrIDRef')
        elif t.startswith('<hp:t>'):
            text = re.sub(r'<[^>]*>', '', t)
            n = len(re.sub(r'\s', '', text))
            if n and cur_char in chars:
                by_char[chars[cur_char]] += n
                if len(early) < 30 and n >= 2:
                    early.append(chars[cur_char])
            if para is not None:
                para['n'] += n
                if len(para['text']) < 8:
                    para['text'] += text
                    para['cid'] = para['cid'] or cur_char
        elif t.startswith('<hp:tbl '):
            tables.append([int(attr(t, 'rowCnt', '0')), 0])
        elif t == '</hp:tbl>':
            if tables:
                tables.pop()
        elif t == '<hp:tr>':
            if tables:
                tables[-1][1] += 1
        elif t.startswith('<hp:tc ') and tables and tables[-1][0] >= 2 and tables[-1][1] == 1:
            heads[fills.get(attr(t, 'borderFillIDRef'))] += 1      # 두 행 이상인 표의 첫 행 칸
    close(para)

    if by_char:
        out['body'] = by_char.most_common(1)[0][0]
        if early:
            big = max(early, key=lambda fs: fs[1])
            if big[1] > out['body'][1]:
                out['title'] = big
    if by_line:
        out['line'] = by_line.most_common(1)[0][0]
    if heads:
        out['head'] = heads.most_common(1)[0][0] or '없음'
    out['marks'] = {k: (len(v), statistics.median(v)) for k, v in marks.items() if len(v) >= 2}
    return out


def vote(values, total):
    """가장 많이 나온 값과 (그 값이 나온 건수, 전체 건수)."""
    if not values:
        return None
    value, n = collections.Counter(values).most_common(1)[0]
    return value, {'건수': n, '전체': total}


def pack(paths):
    """견본들에서 서식 묶음(dict)을 만든다."""
    docs = [read_one(p) for p in paths]
    total = len(docs)
    out = {'종류': KIND, '견본 수': total}
    v = vote([d['page'] for d in docs if 'page' in d], total)
    if v:
        (way, top, bottom, left, right, head, foot), basis = v
        out['용지'] = dict(방향=way, 여백={'위': top, '아래': bottom, '왼쪽': left, '오른쪽': right, '머리말': head, '꼬리말': foot}, **basis)
    for key, name in (('body', '본문'), ('title', '제목')):
        v = vote([d[key] for d in docs if key in d and d[key][0]], total)
        if v:
            out[name] = dict(글꼴=v[0][0], 크기=v[0][1] if v[0][1] % 1 else int(v[0][1]), **v[1])
    v = vote([d['line'] for d in docs if 'line' in d], total)
    if v:
        out['줄간격'] = dict(값=v[0], **v[1])
    v = vote([d['head'] for d in docs if 'head' in d], total)
    if v and v[0] != '없음':
        out['표제목행'] = dict(바탕색=v[0], **v[1])
    # 항목 기호: 견본의 절반 이상에서 두 번 넘게 쓰인 기호만, 왼쪽에서 시작하는 자리 순으로
    seen = collections.Counter(k for d in docs for k in d['marks'])
    need = (total + 1) // 2
    keep = [k for k, n in seen.items() if n >= need]
    spot = {k: statistics.median([d['marks'][k][1] for d in docs if k in d['marks']]) for k in keep}
    order = sorted(keep, key=lambda k: (spot[k], -seen[k], k))
    sure = len(order) >= 2 and len(set(round(spot[k] / 100) for k in order)) == len(order)   # 자리가 같은 기호가 있으면 순서를 모른다
    if sure:
        out['항목기호'] = {'순서': order[:6], '건수': min(seen[k] for k in order[:6]), '전체': total}
    return out


def summary(s):
    """화면에 낼 쉬운 요약 (줄들의 목록)."""
    basis = lambda d: '견본 %d건 중 %d건' % (d['전체'], d['건수'])
    lines = ['견본 %d건에서 뽑은 서식입니다.' % s['견본 수']]
    if '용지' in s:
        m = s['용지']['여백']
        lines.append('- 용지: %s, 여백 위 %d · 아래 %d · 왼쪽 %d · 오른쪽 %d · 머리말 %d · 꼬리말 %d mm (%s)' % (
            s['용지']['방향'], m['위'], m['아래'], m['왼쪽'], m['오른쪽'], m['머리말'], m['꼬리말'], basis(s['용지'])))
    for name in ('본문', '제목'):
        if name in s:
            lines.append('- %s 글자: %s %spt (%s)' % (name, s[name]['글꼴'], s[name]['크기'], basis(s[name])))
    if '줄간격' in s:
        lines.append('- 줄 간격: %d%% (%s)' % (s['줄간격']['값'], basis(s['줄간격'])))
    if '표제목행' in s:
        lines.append('- 표 제목 행 바탕색: %s (%s)' % (s['표제목행']['바탕색'], basis(s['표제목행'])))
    if '항목기호' in s:
        lines.append('- 항목 기호 순서: %s (%s)' % (' → '.join(s['항목기호']['순서']), basis(s['항목기호'])))
    missing = [n for k, n in (('용지', '용지'), ('본문', '본문 글자'), ('제목', '제목 글자'), ('줄간격', '줄 간격'),
                              ('표제목행', '표 제목 행 바탕색'), ('항목기호', '항목 기호 순서')) if k not in s]
    if missing:
        lines.append('- 견본에서 뚜렷하지 않아 담지 않은 것: %s (새 문서는 이 부분에 기본값을 씁니다)' % ', '.join(missing))
    return lines


def main():
    try:
        import hwpxlib
        hwpxlib.setup_io()
    except ImportError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('samples', nargs='+', help='학교에서 쓴 한글 문서 (.hwpx, .hwp) 1~10건')
    ap.add_argument('-o', '--out', required=True, help='만들 서식 묶음 (.json)')
    a = ap.parse_args()
    if len(a.samples) > 10:
        sys.exit('견본은 10건까지 받습니다 (%d건을 주셨습니다).' % len(a.samples))
    paths = []
    for p in a.samples:
        if p.lower().endswith('.hwp'):
            try:
                import hwp2hwpx
                p = hwp2hwpx.ensure_hwpx(p)
            except Exception as e:                                # 깨진 .hwp 등: 이유만 전한다
                sys.exit('%s: .hwpx 로 바꾸지 못했습니다 (%s).' % (os.path.basename(p), e))
        paths.append(p)
    try:
        s = pack(paths)
    except PackError as e:
        sys.exit('견본을 읽을 수 없습니다. %s' % e)
    try:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump(s, f, ensure_ascii=False, indent=1)
            f.write('\n')
    except OSError as e:
        sys.exit('파일을 쓸 수 없습니다: %s (%s)' % (a.out, e.strerror or e))
    print('\n'.join(summary(s)))
    print('만듦: %s' % a.out)


if __name__ == '__main__':
    main()

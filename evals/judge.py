# -*- coding: utf-8 -*-
"""두 도구가 만든 같은 문제의 결과를 쪽 그림으로 뽑아, 어느 쪽인지 알려 주지 않고 모양을 견준다.

    RHWP_RUNTIME=엔진폴더 SHARP=node_modules python3 evals/judge.py 결과폴더1 결과폴더2 --cases cases_hard [-o 결과.md]

- 같은 쌍을 순서를 바꿔 두 번 묻고, 두 번 다 같은 쪽을 고른 것만 이긴 것으로 센다 (아니면 비김).
- 심판은 claude-haiku-5-5. 쪽 그림은 한글이 아니라 rhwp 로 그린 것이라 수식 글자와 차트 색은 한글과 다르다.
"""
import argparse
import base64
import concurrent.futures as cf
import glob
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile

import run

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'plugins', 'hwpxin', 'skills', 'hwpxin', 'scripts'))
import hwpxlib
import layout


def viewable(path, d):
    """그림을 뽑을 사본. rhwp 는 '다음 문단과 함께'를 모르므로(한글은 안다), 그 때문에 넘어가는 문단 앞에서 단을 나눠 한글과 같게 보이게 한다."""
    try:
        doc = hwpxlib.Document(path)
        heads = {re.match(r'p(\d+)', a).group(1) for a in layout.estimate(doc)[0]['carry']}
        if not heads or len(doc.sections) != 1:
            return path
        for i in heads:
            p = doc.sections[0].paras[int(i)]
            p.open = hwpxlib.set_attr(p.open, 'hp:p', 'columnBreak', '1')
        out = os.path.join(d, '사본.hwpx')
        with zipfile.ZipFile(path) as a, zipfile.ZipFile(out, 'w') as b:
            for n in a.namelist():
                b.writestr(n, doc.sections[0].xml().encode('utf-8') if n == 'Contents/section0.xml' else a.read(n))
        return out
    except Exception:
        return path

ASK = '''초등학교 선생님이 아래 부탁을 했고, 두 사람이 한글 문서를 만들어 왔습니다. 쪽 그림을 보고 어느 쪽이 학교에서 그대로 쓰기에 더 나은지 고르세요.

보는 것: 부탁한 모양을 지켰는지, 글자가 잘리거나 겹치지 않는지, 표와 칸의 짜임과 너비, 여백과 줄 간격, 쪽이 넘어가는 자리, 빈 곳이 어색하지 않은지.
보지 않는 것: 수식 글자가 깨진 네모로 보이는 것, 원그래프가 한 색인 것, 차트에 값이 안 보이는 것은 그림을 뽑은 프로그램 탓이니 세지 않습니다. 글 내용이 더 많다는 것만으로 고르지 않습니다.

<부탁>
%s
</부탁>

마지막 줄에 JSON 하나로 답하세요: {"가의 흠": ["…"], "나의 흠": ["…"], "나은 쪽": "가" 또는 "나" 또는 "비슷"}'''


def pages(work):
    """결과 한글 파일들의 쪽 그림 (파일 2개까지, 파일마다 5쪽까지)."""
    out = []
    files = [p for p in run.output_files(work) if p.endswith('.hwpx')]
    said = ' '.join(re.findall(r'"text": ?"((?:[^"\\\\]|\\\\.)*)"', json.dumps(json.load(open(os.path.join(work, 'transcript.json'), encoding='utf-8'))[-6:], ensure_ascii=False)))
    told = [p for p in files if os.path.splitext(os.path.basename(p))[0] in said]      # 교사에게 이름을 알린 파일만 (시험 삼아 만든 것은 뺀다)
    files = sorted(told or files, key=lambda p: ('정답' in p, p))
    for p in files[:2]:
        d = tempfile.mkdtemp(prefix='judge-')
        r = subprocess.run(['node', os.path.join(HERE, 'look.mjs'), viewable(p, d), d, '5'], capture_output=True, text=True)
        n = (r.stdout.strip().splitlines() or ['?'])[-1]
        for i, f in enumerate(sorted(glob.glob(d + '/p*.png'))):
            with open(f, 'rb') as fh:
                out.append(('파일 %d, %d쪽 (모두 %s쪽)' % (files.index(p) + 1, i + 1, n), base64.b64encode(fh.read()).decode()))
    return out


def once(ask, a, b):
    content = []
    for name, pics in (('가', a), ('나', b)):
        content.append({'type': 'text', 'text': '=== %s ===%s' % (name, '' if pics else ' (한글 파일 없음)')})
        for label, data in pics:
            content += [{'type': 'text', 'text': '%s: %s' % (name, label)},
                        {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': data}}]
    content.append({'type': 'text', 'text': ASK % ask})
    body = {'model': run.MODEL, 'max_tokens': 3000, 'messages': [{'role': 'user', 'content': content}]}
    for _ in range(3):
        try:
            r = run.call_api(body)
            text = ''.join(x.get('text', '') for x in r['content'])
            return json.loads(re.search(r'\{[^{}]*"나은 쪽"[^{}]*\}', text, re.S).group(0))
        except (Exception, SystemExit) as e:
            err = e
    return {'나은 쪽': '비슷', '오류': str(err)[:200]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('one')
    ap.add_argument('two')
    ap.add_argument('--cases', default='cases_hard')
    ap.add_argument('-o', '--out')
    ap.add_argument('--names', default='첫째,둘째')
    a = ap.parse_args()
    asks = {c['id']: c['ask'] for c in importlib.import_module(a.cases).CASES}
    names = a.names.split(',')
    both = sorted(d for d in os.listdir(a.one) if '__' in d and os.path.isdir(os.path.join(a.one, d)) and os.path.isdir(os.path.join(a.two, d)))

    def pair(d):
        x, y = pages(os.path.join(a.one, d)), pages(os.path.join(a.two, d))
        ask = asks[d.rsplit('__', 1)[0]]
        r1, r2 = once(ask, x, y), once(ask, y, x)
        v1 = {'가': 0, '나': 1}.get(r1['나은 쪽'])
        v2 = {'가': 1, '나': 0}.get(r2['나은 쪽'])
        return d, v1 if v1 == v2 else None, (r1.get('가의 흠', []), r2.get('나의 흠', [])), (r1.get('나의 흠', []), r2.get('가의 흠', [])), r1.get('오류') or r2.get('오류')
    with cf.ThreadPoolExecutor(5) as ex:
        got = list(ex.map(pair, both))
    L = ['# 모양 견주기 (눈가림, 순서를 바꿔 두 번)', '', '- %s 나음 **%d**, %s 나음 **%d**, 비김 %d (모두 %d쌍)' % (
        names[0], sum(g[1] == 0 for g in got), names[1], sum(g[1] == 1 for g in got), sum(g[1] is None for g in got), len(got)), '']
    for d, v, fa, fb, err in got:
        L.append('## %s: %s%s' % (d, '비김' if v is None else names[v] + ' 나음', ' (오류: %s)' % err if err else ''))
        for n, f in ((names[0], fa), (names[1], fb)):
            L.append('- %s의 흠: %s' % (n, ' / '.join(str(t) for part in f for t in part) or '없음'))
        L.append('')
    text = '\n'.join(L)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            f.write(text)
    print(text)


if __name__ == '__main__':
    main()

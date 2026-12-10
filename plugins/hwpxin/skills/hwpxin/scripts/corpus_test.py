#!/usr/bin/env python3
"""폴더 안의 모든 HWPX 로 도구를 시험한다. 문서를 고치지 않는다 (결과는 임시 폴더에 썼다가 지운다).

사용법:
  python3 corpus_test.py 폴더 [폴더 ...] [--limit N] [--jobs N] [--cloud] [--report 파일.json]

파일마다 하는 일:
  1. 읽기                    2. 읽었다가 그대로 쓰면 원본과 같은지
  3. 원본을 검수했을 때 문제가 없다고 나오는지 (있다고 나오면 검수기가 틀렸을 가능성)
  4. 배치 분석과 개요 출력이 멈추지 않는지
  5. 무작위 편집(글자 바꾸기, 부분 바꾸기, 행 복제·삭제, 문단 삭제, 범위 남기기, 개수 맞추기) 뒤
     저장한 파일이 다시 읽히고 검수를 통과하는지

클라우드에만 있는(내려받지 않은) 파일은 건너뛴다. --cloud 를 주면 읽으면서 내려받는다.
"""
import argparse
import collections
import contextlib
import io
import json
import multiprocessing
import os
import random
import re
import sys
import tempfile
import time
import traceback
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hwpxlib as H
import layout
import read_hwpx
from edit_hwpx import Editor, all_paras
from facts import Facts
from lint import lint_hwpx

SKIP_DIRS = {'node_modules', '.git', 'venv', '.venv', 'site-packages', '__pycache__', '.Trash'}


def signature(msg):
    """오류 글자에서 주소와 숫자를 지워 같은 종류끼리 묶는다."""
    msg = re.sub(r'^[^:]{1,80}\.hwpx: ', '', msg)
    msg = re.sub(r'(s\d+\.)?p\d+(\.[tx rcp]\d+)*', '<주소>', msg)
    msg = re.sub(r'\d+', 'N', msg)
    msg = re.sub(r"\['N'(, 'N')*\]?", '[…]', msg)        # 번호 목록의 길이는 같은 종류로 본다
    msg = re.sub(r'"[^"]*"', '"…"', msg)
    return msg[:110]


def features(doc):
    f = collections.Counter()
    xml = b''.join(doc.files[s.name] for s in doc.sections).decode('utf-8', 'replace')
    f['구역 여럿'] = len(doc.sections) > 1
    for tag, name in (('<hp:header', '머리말'), ('<hp:footer', '꼬리말'), ('<hp:fieldBegin', '누름틀·필드'), ('<hp:pic', '그림'),
                      ('<hp:equation', '수식'), ('<hp:footNote ', '각주'), ('<hp:endNote ', '미주'), ('<hp:container', '묶음 도형'),
                      ('<hp:drawText', '글상자'), ('<hp:tbl', '표'), ('<hp:chart', '차트'), ('<hp:ole', 'OLE 개체'),
                      ('<hp:memo', '메모'), ('<hp:bookmark', '책갈피'), ('<hp:hyperlink', '하이퍼링크'),
                      ('<hp:autoNum ', '자동 번호'), ('<hp:trackChange', '변경 추적'), ('<hp:dutmal', '덧말'), ('<hp:compose', '글자 겹침')):
        f[name] = tag in xml
    f['병합된 표'] = bool(re.search(r'(colSpan|rowSpan)="([2-9]|\d\d)"', xml))
    f['표 안의 표'] = False
    for s in doc.sections:
        for p in s.paras:
            for t in p.tables:
                if any(q.tables for r in t.rows for c in r.cells for q in c.paras):
                    f['표 안의 표'] = True
    return {k: bool(v) for k, v in f.items()}


def fuzz(doc, rnd):
    """무작위 편집. (적용한 것, 거부된 것) 개수와 넣은 표식 글자 목록."""
    ed = Editor(doc, Facts({}))
    done, refused, marks = collections.Counter(), collections.Counter(), []
    paras = all_paras(doc)
    tables = [t for s in doc.sections for p in s.paras for t in H.walk_tables(p)]
    tops = [p for s in doc.sections for p in s.paras]

    def attempt(kind, op):
        try:
            ed.run([op])
            done[kind] += 1
            return True
        except H.EditError as e:
            refused[kind + ': ' + signature(str(e))] += 1
            return False

    for i in range(min(4, len(paras))):
        p = rnd.choice(paras)
        if '.x' in p.addr and rnd.random() < 0.5:
            continue
        mark = '시험%d-%d 2027. 4. 21.(수) <&>' % (rnd.randint(1000, 9999), i)
        if attempt('글자 바꾸기', {'op': 'set', 'at': p.addr, 'text': mark}):
            marks.append(mark)
    wordy = [p for p in paras if len(p.text()) >= 6 and not p.touched]
    if wordy:
        p = rnd.choice(wordy)
        t = p.text()
        a = rnd.randrange(0, len(t) - 3)
        attempt('부분 바꾸기', {'op': 'replace', 'at': p.addr, 'find': t[a:a + 3], 'text': '【바꿈】'})
    for t in rnd.sample(tables, min(3, len(tables))):
        r = rnd.choice(t.rows)
        attempt('행 복제', {'op': 'clone', 'at': r.addr})
        if len(t.rows) > 2:
            attempt('행 삭제', {'op': 'delete', 'at': rnd.choice(t.rows[1:]).addr})
    plain = [t for t in tables if len(t.rows) >= 3 and not t.merged() and not t.dirty]
    if plain:
        t = rnd.choice(plain)
        n = len(t.rows[1].cells)
        attempt('개수 맞추기', {'op': 'fill', 'from': t.rows[1].addr, 'to': t.rows[-1].addr,
                            'rows': [['가%d' % k] * n for k in range(rnd.choice([1, 2, len(t.rows) + 2]))]})
    if len(tops) > 3:
        mode = rnd.random()
        sec = rnd.choice(doc.sections)
        if len(sec.paras) > 3:
            i, j = sorted(rnd.sample(range(len(sec.paras)), 2))
            if mode < 0.4:
                attempt('문단 삭제', {'op': 'delete', 'from': sec.paras[i].addr, 'to': sec.paras[max(i, j - 1)].addr})
            elif mode < 0.6:
                attempt('앞부분 삭제', {'op': 'delete', 'from': sec.paras[0].addr, 'to': sec.paras[i].addr})
            elif mode < 0.8:
                attempt('범위 남기기', {'op': 'keep', 'from': sec.paras[i].addr, 'to': sec.paras[j].addr})
    # 표 짜임 바꾸기
    import tablelib as T
    for t in rnd.sample(tables, min(2, len(tables))):
        try:
            L = T.Layout(t)
        except H.EditError:
            continue
        j = rnd.randrange(L.ncols)
        attempt('열 복제', {'op': 'clone', 'at': '%s.k%d' % (t.addr, j)})
        if L.ncols > 2:
            attempt('열 삭제', {'op': 'delete', 'at': '%s.k%d' % (t.addr, (j + 1) % L.ncols)})
        cells = [c for r in t.rows for c in r.cells if not c.deleted]
        if len(cells) >= 4:
            a, b = rnd.sample(cells, 2)
            attempt('칸 병합', {'op': 'merge', 'from': a.addr, 'to': b.addr})
        merged = [c for c in cells if (c.rowspan > 1 or c.colspan > 1) and not c.deleted]
        if merged:
            attempt('병합 풀기', {'op': 'split', 'at': rnd.choice(merged).addr})
        if cells:
            c = rnd.choice(cells)
            attempt('칸 나누기', {'op': 'split', 'at': c.addr, rnd.choice(['rows', 'cols']): rnd.choice([2, 3])})
        attempt('글자 정렬', {'op': 'align', 'at': '%s.k%d' % (t.addr, rnd.randrange(L.ncols)), 'align': rnd.choice(['left', 'center', 'right']),
                             'valign': rnd.choice(['top', 'center', 'bottom']), 'head': 1})
        if len(t.rows) >= 4:
            attempt('행 정렬', {'op': 'sort', 'from': t.rows[1].addr, 'to': t.rows[-1].addr, 'by': rnd.randrange(L.ncols),
                                'desc': rnd.random() < 0.5})
        if len(t.rows) >= 3:
            i = rnd.randrange(len(t.rows) - 1)
            attempt('행 묶음 복제', {'op': 'clone', 'at': t.rows[i].addr, 'to': t.rows[min(i + rnd.choice([1, 2]), len(t.rows) - 1)].addr})
    if tops:
        attempt('문단 정렬', {'op': 'align', 'at': rnd.choice(tops).addr, 'align': rnd.choice(['left', 'center', 'right', 'justify'])})
        p = rnd.choice(tops)
        op = {'op': 'table', 'after': p.addr, 'rows': rnd.choice([2, 3, 5]), 'cols': rnd.choice([1, 2, 4])}
        if rnd.random() < 0.3:
            op['like'] = 'basic'
        attempt('새 표', op)
    if len(doc.sections) > 1 and rnd.random() < 0.5:
        attempt('구역 삭제', {'op': 'delete', 'at': 's%d' % rnd.randrange(1, len(doc.sections))})
    return done, refused, marks


def test_one(args):
    path, tmpdir = args
    res = {'path': path, 'fail': [], 'own': [], 'maker': '읽지 못함', 'features': {}, 'done': {}, 'refused': {}, 'sec': 0.0}
    t0 = time.time()
    stage = '읽기'
    try:
        doc = H.Document(path)
        ver = doc.files.get('version.xml', b'').decode('utf-8', 'replace')
        res['maker'] = '한글' if 'Hancom Office' in ver else '다른 도구'
        stage = '왕복'
        for s in doc.sections:
            if s.xml() != doc.files[s.name].decode('utf-8'):
                res['fail'].append('왕복: 읽었다가 그대로 쓴 구역이 원본과 다름')
                break
        doc = H.Document(path)
        res['features'] = features(doc)
        stage = '원본 검수'
        own = set(signature(p) for p in lint_hwpx(path))
        res['own'] = sorted(own)
        stage = '배치 분석'
        layout.analyze(doc)
        stage = '개요 출력'
        with contextlib.redirect_stdout(io.StringIO()):
            for sec in doc.sections:
                for p in sec.paras:
                    read_hwpx.para_line(p, 60)
                    for t in p.tables:
                        read_hwpx.table_lines(t, 60)
                    for b in p.boxes:
                        read_hwpx.box_lines(b, 60)
        stage = '무작위 편집'
        rnd = random.Random(zlib.crc32(path.encode('utf-8')))
        done, refused, marks = fuzz(doc, rnd)
        res['done'], res['refused'] = dict(done), dict(refused)
        stage = '편집 저장'
        out = os.path.join(tmpdir, '%d-%d.hwpx' % (os.getpid(), rnd.randint(0, 10 ** 9)))
        try:
            doc.save(out)
            stage = '편집 결과 다시 읽기'
            again = H.Document(out)
            texts = set(p.text() for p in all_paras(again))
            stage = '편집 결과 검수'
            for p in lint_hwpx(out):
                if signature(p) not in own:            # 원본에 이미 있던 문제는 편집 탓이 아니다
                    res['fail'].append('편집 결과 검수: ' + signature(p))
            live = set(p.text() for p in all_paras(doc))
            for m in marks:
                if m in live and m not in texts:
                    res['fail'].append('넣은 글자가 저장한 파일에 없음')
                    break
        except H.EditError as e:
            # 저장할 때 거부되는 편집(병합 표 등)은 정상 동작
            res['refused']['저장 거부: ' + signature(str(e))] = 1
        finally:
            if os.path.exists(out):
                os.remove(out)
    except H.EditError as e:
        res['fail'].append('%s: %s' % (stage, signature(str(e))))
    except Exception as e:
        tb = traceback.extract_tb(sys.exc_info()[2])[-1]
        res['fail'].append('%s 중 멈춤: %s %s (%s:%d)' % (stage, type(e).__name__, signature(str(e)), os.path.basename(tb.filename), tb.lineno))
    res['sec'] = time.time() - t0
    return res


def collect(roots, cloud):
    paths, skipped = [], 0
    for root in roots:
        for d, ds, fs in os.walk(root):
            ds[:] = [x for x in ds if x not in SKIP_DIRS and not x.startswith('.')]
            for f in fs:
                if not f.lower().endswith('.hwpx'):
                    continue
                p = os.path.join(d, f)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if st.st_size == 0:
                    continue
                if st.st_blocks == 0 and not cloud:
                    skipped += 1
                    continue
                paths.append(p)
    return paths, skipped


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('roots', nargs='+')
    ap.add_argument('--limit', type=int, help='파일을 무작위로 이만큼만 고른다')
    ap.add_argument('--jobs', type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument('--cloud', action='store_true', help='클라우드에만 있는 파일도 읽는다 (내려받게 됨)')
    ap.add_argument('--report', help='실패한 파일의 경로까지 담은 보고서를 여기에 쓴다 (JSON)')
    a = ap.parse_args()
    paths, skipped = collect(a.roots, a.cloud)
    if a.limit and len(paths) > a.limit:
        paths = random.Random(1).sample(paths, a.limit)
    print('시험할 파일 %d개 (클라우드에만 있어 건너뜀 %d개), 동시에 %d개씩' % (len(paths), skipped, a.jobs))
    tmpdir = tempfile.mkdtemp(prefix='hwpx-corpus-')
    fails, feats, done, refused = collections.defaultdict(list), collections.Counter(), collections.Counter(), collections.Counter()
    own, makers, okm = collections.defaultdict(list), collections.Counter(), collections.Counter()
    ok, t0, slow = 0, time.time(), []
    try:
        with multiprocessing.Pool(a.jobs) as pool:
            for i, r in enumerate(pool.imap_unordered(test_one, [(p, tmpdir) for p in paths], chunksize=4), 1):
                makers[r['maker']] += 1
                if not r['fail']:
                    ok += 1
                    okm[r['maker']] += 1
                for f in r['fail']:
                    fails['[%s] %s' % (r['maker'], f)].append(r['path'])
                for f in r['own']:
                    own['[%s] %s' % (r['maker'], f)].append(r['path'])
                for k, v in r['features'].items():
                    feats[k] += v
                done.update(r['done'])
                refused.update(r['refused'])
                if r['sec'] > 5:
                    slow.append((round(r['sec'], 1), r['path']))
                if i % 500 == 0:
                    print('  … %d개 (%.0f초)' % (i, time.time() - t0), flush=True)
    finally:
        try:
            os.rmdir(tmpdir)
        except OSError:
            pass
    n = len(paths) or 1
    print('\n전부 통과 %d / %d (%.1f%%), %.0f초' % (ok, len(paths), 100.0 * ok / n, time.time() - t0))
    for m, cnt in makers.most_common():
        print('  %-10s %5d개 중 %5d개 통과 (%.1f%%)' % (m, cnt, okm[m], 100.0 * okm[m] / cnt))
    print('\n== 도구의 실패 (%d가지)' % len(fails))
    for k, v in sorted(fails.items(), key=lambda kv: -len(kv[1])):
        print('  %5d  %s' % (len(v), k))
    print('\n== 원본 파일 자체가 규격과 다른 점 (도구의 실패가 아님)')
    for k, v in sorted(own.items(), key=lambda kv: -len(kv[1]))[:12]:
        print('  %5d  %s' % (len(v), k))
    print('\n== 무작위 편집: 적용됨')
    for k, v in done.most_common():
        print('  %6d  %s' % (v, k))
    print('\n== 무작위 편집: 거부됨 (정해진 한계이면 정상)')
    for k, v in refused.most_common(12):
        print('  %6d  %s' % (v, k))
    print('\n== 문서에 들어 있는 것 (파일 수)')
    for k, v in feats.most_common():
        print('  %5d (%4.1f%%)  %s' % (v, 100.0 * v / n, k))
    if slow:
        print('\n5초 넘게 걸린 파일 %d개, 가장 느린 것 %.1f초' % (len(slow), max(slow)[0]))
    if a.report:
        with open(a.report, 'w', encoding='utf-8') as f:
            json.dump({'fails': fails, 'own': own, 'slow': sorted(slow, reverse=True)[:30]}, f, ensure_ascii=False, indent=1)
        print('\n실패한 파일 목록: ' + a.report)
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""교사 시험: Haiku 가 hwpxin 스킬로 지어낸 공문을 처리하게 하고, 결과 파일을 기계적으로 채점한다.

    python3 evals/run.py                     # 전부
    python3 evals/run.py 01 04               # 이름이 01, 04 로 시작하는 문제만
    python3 evals/run.py --grade 결과폴더     # 이미 돈 결과를 다시 채점만
    python3 evals/run.py --repeat 5 --jobs 8  # 문제마다 5번, 8개씩 동시에
    python3 evals/run.py --styles            # 짧게·반말 말투로 바꾼 문제도 함께 (--only-styles 는 바꾼 것만)
    python3 evals/run.py --kordoc 폴더        # 같은 문제를 hwpxin 대신 Kordoc 스킬로 (견주기용)
    python3 evals/run.py --cases cases_polish  # cases.py 대신 다른 문제 묶음 (다듬기·점검·내보내기)

쪽 수를 보는 채점 항목(pages_max)은 한글 엔진(rhwp)이 있어야 한다. 엔진의 rhwp.js 와 rhwp_bg.wasm 이 든 폴더를
환경 변수 RHWP_RUNTIME 에 적는다. 없으면 그 항목은 떨어진 것으로 친다.

--kordoc 폴더: `npm install kordoc@판` 을 한 폴더와, 그 안 repo/ 에 Kordoc 공식 저장소(스킬은 repo/plugins/kordoc/skills/kordoc).
AI 에게는 그 스킬만 주고, `npx -y kordoc@…` 는 인터넷 없이 설치본으로 돌게 한다. hwpxin 에만 해당하는 문제(28_버전)는 뺀다.

- 모델은 claude-haiku-5-5 만 쓴다. API 는 `ant` 명령에 ANTHROPIC_PROFILE=hwpxin 을 이 프로그램 안에서만 넘긴다.
- AI 가 실행하는 명령은 macOS sandbox-exec 안에서 돈다: 인터넷 금지, 문제 폴더 밖 쓰기 금지, 홈 폴더 읽기 금지.
- 문제 폴더는 임시 폴더에 만들고, 요약(report.md, result.json)은 evals/results/ 에 남긴다.
"""
import datetime
import fnmatch
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fixtures import SKILL  # noqa: E402

MODEL = 'claude-haiku-5-5'
TOOL = {'name': 'hwpxin', 'skill': SKILL, 'bench': None}   # --kordoc 이면 바뀐다
NODE_DIR = os.path.expanduser('~/.volta/tools/image/node')
MAX_STEPS = 60
HOME = os.path.expanduser('~')
PY = shutil.which('python3') or sys.executable

BASH_TOOL = {'name': 'bash', 'description': '현재 폴더에서 bash 명령을 실행하고 출력(표준 출력과 오류)을 돌려준다. 인터넷은 쓸 수 없다.',
             'input_schema': {'type': 'object', 'properties': {'command': {'type': 'string', 'description': '실행할 명령'}}, 'required': ['command']}}

VIEW_TOOL = {'name': 'view_image', 'description': '현재 폴더 안의 그림(.jpg, .png)이나 PDF 를 열어 눈으로 본다.',
             'input_schema': {'type': 'object', 'properties': {'path': {'type': 'string', 'description': '파일 경로'}}, 'required': ['path']}}


def skill_description():
    t = open(os.path.join(TOOL['skill'], 'SKILL.md'), encoding='utf-8').read()
    m = re.search(r'^description:\s*(.+)$', t, re.M)
    return m.group(1).strip() if m else ''


def system_prompt():
    return ('너는 사용자의 컴퓨터에서 일을 돕는 AI 다. bash 도구로 명령을 실행할 수 있다. 현재 폴더가 사용자의 작업 폴더다.\n'
            '사용자가 준 파일은 uploads/ 폴더에 있다. 결과 파일은 사용자가 이 폴더에서 바로 열어 본다.\n'
            '오늘은 %s 이다.\n\n'
            '설치된 스킬 (일에 맞으면 먼저 그 SKILL.md 를 읽고 따른다%s):\n'
            '- %s (skill/SKILL.md): %s\n' % (datetime.date.today().isoformat(),
                                              '. 스킬의 scripts/ 는 skill/scripts/ 다' if TOOL['name'] == 'hwpxin' else '',
                                              TOOL['name'], skill_description()))


def sandbox_profile(work):
    w = os.path.realpath(work)
    return ('(version 1)(allow default)(deny network*)'
            '(deny file-write*)'
            '(allow file-write* (subpath "%s") (subpath "/private/var/folders") (subpath "/dev"))'
            '(deny file-read* (subpath "%s") (subpath "/Volumes") (subpath "/private/tmp"))'
            '(allow file-read* (subpath "%s"))' % (w, HOME, w)
            + ('(allow file-read-metadata)' + ''.join('(allow file-read* (subpath "%s"))' % os.path.realpath(x) for x in (TOOL['bench'], NODE_DIR))
               if TOOL['bench'] else ''))   # Node 는 경로를 풀 때 위 폴더들의 정보(내용 아님)를 본다


def run_bash(work, cmd):
    env = {'PATH': (os.path.join(TOOL['bench'], 'bin') + ':' if TOOL['bench'] else '') + '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin', 'HOME': work, 'LANG': 'ko_KR.UTF-8', 'PYTHONIOENCODING': 'utf-8',
           'TMPDIR': os.path.join(work, '.tmp')}
    os.makedirs(env['TMPDIR'], exist_ok=True)
    try:
        r = subprocess.run(['sandbox-exec', '-p', sandbox_profile(work), '/bin/bash', '-c', cmd], cwd=work, env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180)
        out = r.stdout.decode('utf-8', 'replace')      # 터미널처럼 오류 문구가 난 자리에 섞여 나오게
        if r.returncode:
            out += '\n(종료 코드 %d)' % r.returncode
    except subprocess.TimeoutExpired:
        out = '(180초가 지나 멈춤)'
    if len(out) > 20000:
        out = out[:12000] + '\n…(중간 %d자 생략)…\n' % (len(out) - 18000) + out[-6000:]
    return out or '(출력 없음)'


def call_api(body):
    env = dict(os.environ, ANTHROPIC_PROFILE='hwpxin')
    for attempt in range(5):
        r = subprocess.run(['ant', 'messages', 'create', '--format', 'json'], input=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                           capture_output=True, env=env, timeout=600)
        if r.returncode == 0:
            return json.loads(r.stdout.decode('utf-8'))
        err = (r.stdout + r.stderr).decode('utf-8', 'replace')
        if attempt < 4 and re.search(r'overloaded|rate|429|529|500|502|503|timeout|connection|no route|reset|EOF', err, re.I):
            time.sleep(20 * (attempt + 1))   # 연결이 잠깐 끊긴 때도 기다렸다 다시
            continue
        raise SystemExit('API 호출 실패: ' + err[:800])


def view_image(work, path):
    """Claude 앱의 파일 보기처럼 그림·PDF 를 그대로 보여 준다 (case 에 view 가 있을 때만)."""
    p = os.path.realpath(os.path.join(work, path))
    ext = os.path.splitext(p)[1].lower()
    kinds = {'.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.png': 'image/png', '.pdf': 'application/pdf'}
    if not p.startswith(os.path.realpath(work) + os.sep) or not os.path.isfile(p):
        return '파일이 없습니다: ' + path
    if ext not in kinds or os.path.getsize(p) > 4500000:
        return '열 수 없는 파일입니다 (그림과 PDF, 4.5MB 까지): ' + path
    import base64
    return [{'type': 'document' if ext == '.pdf' else 'image',
             'source': {'type': 'base64', 'media_type': kinds[ext], 'data': base64.b64encode(open(p, 'rb').read()).decode('ascii')}}]


def agent(case, work, log):
    messages = [{'role': 'user', 'content': case['ask']}]
    replies = list(case.get('replies', []))
    usage = {'input': 0, 'cache_write': 0, 'cache_read': 0, 'output': 0, 'calls': 0}
    steps = 0
    said = []
    while steps < MAX_STEPS:
        body = {'model': MODEL, 'max_tokens': 16000, 'system': system_prompt(), 'messages': messages, 'tools': [BASH_TOOL] + ([VIEW_TOOL] if case.get('view') else []),
                'cache_control': {'type': 'ephemeral'}}
        resp = call_api(body)
        u = resp.get('usage') or {}
        usage['input'] += u.get('input_tokens') or 0
        usage['cache_write'] += u.get('cache_creation_input_tokens') or 0
        usage['cache_read'] += u.get('cache_read_input_tokens') or 0
        usage['output'] += u.get('output_tokens') or 0
        usage['calls'] += 1
        content = resp.get('content') or []
        messages.append({'role': 'assistant', 'content': content})
        log.append({'assistant': content})
        texts = [b.get('text', '') for b in content if b.get('type') == 'text']
        said += [t for t in texts if t.strip()]
        tools = [b for b in content if b.get('type') == 'tool_use']
        if tools:
            results = []
            for b in tools:
                steps += 1
                if b.get('name') == 'view_image':
                    path = (b.get('input') or {}).get('path', '')
                    out = view_image(work, path)
                    log.append({'view': path, 'out': out if isinstance(out, str) else '(열어 봄)'})
                    results.append({'type': 'tool_result', 'tool_use_id': b['id'], 'content': out})
                    continue
                cmd = (b.get('input') or {}).get('command', '')
                out = run_bash(work, cmd)
                log.append({'bash': cmd, 'out': out[:4000]})
                results.append({'type': 'tool_result', 'tool_use_id': b['id'], 'content': out})
            messages.append({'role': 'user', 'content': results})
            continue
        if resp.get('stop_reason') == 'max_tokens':
            messages.append({'role': 'user', 'content': '계속해 주세요.'})
            continue
        if not replies:
            break
        r = replies.pop(0)
        log.append({'teacher': r})
        messages.append({'role': 'user', 'content': r})
    usage['steps'] = steps
    usage['hit_step_limit'] = steps >= MAX_STEPS
    return said, usage


# ---------- 채점 ----------

def sums_path(work):
    """받은 파일의 지문 목록. 예전 결과 폴더는 작업 폴더 안에 두었다."""
    old = os.path.join(work, '.uploads.json')
    return old if os.path.exists(old) else os.path.join(os.path.dirname(work), '.sums', os.path.basename(work) + '.json')


def output_files(work):
    """교사가 받아 볼 결과 파일: 받은 원본(내용이 같은 사본 포함), 스킬, 업무 기록을 뺀 문서 파일. 내용이 같은 파일은 하나만. out/ 안의 것을 앞에 둔다."""
    import hashlib
    seen = set()
    try:
        seen = set(json.load(open(sums_path(work), encoding='utf-8')))
    except (OSError, ValueError):
        pass
    found = []
    for root, dirs, files in sorted(os.walk(work), key=lambda x: (0 if os.sep + 'out' in x[0] else 1, x[0])):
        parts = os.path.relpath(root, work).split(os.sep)
        if parts[0] in ('skill', '.tmp') or '받은공문' in parts or 'record' in parts:
            continue                # 받은 파일(과 압축 안의 파일)은 내용이 같으면 아래에서 빠진다. uploads 에 새로 둔 결과는 센다
        for f in sorted(files):
            p = os.path.join(root, f)
            if not f.endswith(('.hwpx', '.xlsx', '.txt', '.docx')) or f.startswith(('.', '~$')):
                continue
            if f.endswith('.txt') and 'out' not in parts and root != work:
                continue
            try:
                h = hashlib.sha1(open(p, 'rb').read()).hexdigest()
            except OSError:
                continue
            if h in seen:
                continue
            seen.add(h)
            found.append(p)
    return sorted(found, key=lambda p: (0 if os.sep + 'out' + os.sep in p else 1, p))


def doc_text(path):
    if path.endswith('.txt'):
        return open(path, encoding='utf-8', errors='replace').read()
    if path.endswith('.xlsx'):          # read_text 는 한글 문서만 읽으므로 칸 목록으로 읽는다
        r = subprocess.run([PY, os.path.join(SKILL, 'scripts', 'read_hwpx.py'), path], capture_output=True)
        return r.stdout.decode('utf-8', 'replace')
    with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False, encoding='utf-8') as f:
        json.dump({'path': path, 'plain': True}, f, ensure_ascii=False)
        rq = f.name
    try:
        r = subprocess.run([PY, os.path.join(SKILL, 'scripts', 'api.py'), 'read_text', rq], capture_output=True)
        try:
            return json.loads(r.stdout.decode('utf-8')).get('markdown') or ''
        except ValueError:
            return ''
    finally:
        os.unlink(rq)


def squash(t):
    return re.sub(r'\s+', '', t or '')


def raw_text_of(path):
    try:
        if zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as z:
                return ''.join(z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.endswith(('.xml', '.json', '.txt')))
        return open(path, encoding='utf-8', errors='replace').read()
    except OSError:
        return ''


def pick(outs, pattern, fits=None):
    """이름이 맞는 결과 파일. fits 를 주면 그것이 맞는 파일을 먼저 고른다 (결과가 여럿일 때 엉뚱한 파일로 채점하지 않게)."""
    named = [p for p in outs if fnmatch.fnmatch(os.path.basename(p), pattern)]
    if fits:
        for p in named:
            try:
                if fits(p):
                    return p
            except Exception:
                pass
    return named[0] if named else None


PAGES_JS = ("import fs from 'node:fs';const R=process.env.RHWP_RUNTIME;const m=await import(R+'/rhwp.js');"
            "m.initSync({module:fs.readFileSync(R+'/rhwp_bg.wasm')});"
            "console.log(new m.HwpDocument(new Uint8Array(fs.readFileSync(process.argv[1]))).pageCount());")


def page_count(path):
    """한글 엔진으로 센 쪽 수. 엔진이 없거나 세지 못하면 None."""
    if not os.environ.get('RHWP_RUNTIME') or not shutil.which('node'):
        return None
    r = subprocess.run(['node', '--input-type=module', '-e', PAGES_JS, path], capture_output=True, timeout=120)
    out = r.stdout.decode('utf-8', 'replace').strip().splitlines()
    return int(out[-1]) if r.returncode == 0 and out and out[-1].isdigit() else None


def table_shape(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = ''.join(z.read(n).decode('utf-8', 'replace') for n in sorted(z.namelist()) if re.match(r'Contents/section\d+\.xml$', n))
    except (OSError, zipfile.BadZipFile):
        return None
    return [(m.group(1), m.group(2)) for m in re.finditer(r'<hp:tbl\b[^>]*?rowCnt="(\d+)"[^>]*?colCnt="(\d+)"', xml)]


def xlsx_cells(path):
    with zipfile.ZipFile(path) as z:
        names = sorted(n for n in z.namelist() if re.match(r'xl/worksheets/sheet\d+\.xml$', n))
        xml = z.read(names[0]).decode('utf-8')
    cells = {}
    for m in re.finditer(r'<(?:\w+:)?c\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?c>)', xml, re.S):
        attrs, inner = m.group(1), m.group(2) or ''
        ref = re.search(r'\br="([A-Z]+\d+)"', attrs)
        if not ref:
            continue
        t = re.search(r'\bt="(\w+)"', attrs)
        f = re.search(r'<(?:\w+:)?f\b', inner)
        v = re.search(r'<(?:\w+:)?v>(.*?)</', inner, re.S)
        cells[ref.group(1)] = {'type': t.group(1) if t else 'n', 'formula': bool(f), 'v': v.group(1) if v else None}
    return cells


def cell_after(text, label):
    s = squash(label)
    for line in text.splitlines():
        cells = [c for c in re.split(r'\||</?td[^>]*>|</?tr>', line)]
        cells = [c.strip() for c in cells]
        for i, c in enumerate(cells):
            if squash(c) == s:
                rest = [x for x in cells[i + 1:] if x != '']
                return rest[0] if rest else ''
    return None


def row_after(text, label):
    """표에서 첫 칸(또는 어느 칸)이 label 인 행의, 그 뒤 칸들 (빈 칸 포함)."""
    s = squash(label)
    for line in text.splitlines():
        if '|' not in line and '<td' not in line:
            continue
        if '<td' in line:
            cells = [re.sub(r'<[^>]+>', ' ', c).strip() for c in re.findall(r'<td[^>]*>(.*?)</td>', line)]
        else:
            cells = [c.strip() for c in line.strip().strip('|').split('|')]
        for i, c in enumerate(cells):
            if squash(c) == s:
                return cells[i + 1:]
    return None


def sections(path):
    with zipfile.ZipFile(path) as z:
        return ''.join(z.read(n).decode('utf-8', 'replace') for n in sorted(z.namelist()) if re.match(r'Contents/(section\d+|header)\.xml$', n))


def k_count(q, c, t):
    n = len(re.findall(c['pat'], sections(q)))
    return n >= c['min'] and (c.get('max') is None or n <= c['max']), '%d개' % n


def k_landscape(q, c, t):
    m = re.search(r'<hp:pagePr\b[^>]*>', sections(q)).group(0)
    g = lambda k: re.search(r'\b%s="(\w+)"' % k, m).group(1)
    w, h = int(g('width')), int(g('height'))             # 한글은 세로 크기에 NARROWLY 를 적어 가로로 눕힌다
    return (g('landscape') == 'NARROWLY') == (h > w), '%s %d×%d' % (g('landscape'), w, h)


def k_points(q, c, t):
    got = [int(x) for x in re.findall(r'[\[(（<〈]\s*(\d+)\s*점\s*[\])）>〉]', t)]
    return len(got) == c['n'] and sum(got) == c['total'], '배점 %s 합 %d' % (got, sum(got))


def k_chart_vals(q, c, t):
    with zipfile.ZipFile(q) as z:
        x = ''.join(z.read(n).decode('utf-8', 'replace') for n in z.namelist() if n.lower().startswith('chart'))
    got = set(float(v) for v in re.findall(r'<c:v>\s*(-?\d+(?:\.\d+)?)\s*</c:v>', x))
    miss = [v for v in c['vals'] if float(v) not in got]
    return not miss, '없는 값 %s' % miss if miss else ''


def k_boxed(q, c, t):
    for m in re.finditer(r'<hp:(?:tbl|rect)\b.*?</hp:(?:tbl|rect)>', sections(q), re.S):
        if squash(c['text']) in squash(re.sub(r'<[^>]+>', '', m.group(0))):
            return True, ''
    return False, '상자 안에 없음'


def k_underlined(q, c, t):
    x = sections(q)
    ids = set(re.findall(r'<hh:charPr\b[^>]*?\bid="(\d+)"(?:(?!</hh:charPr>).)*?<hh:underline type="(?:BOTTOM|CENTER)"', x, re.S))
    s = squash(''.join(re.sub(r'<[^>]+>', '', b) for i, b in re.findall(r'<hp:run charPrIDRef="(\d+)"[^>]*(?<!/)>(.*?)</hp:run>', x, re.S) if i in ids))
    return squash(c['text']) in s, '밑줄 친 글자: ' + s[:40]


def k_font_max(q, c, t):
    x = sections(q)
    size = dict((i, int(h) / 100) for i, h in re.findall(r'<hh:charPr id="(\d+)" height="(\d+)"', x))
    used = [size.get(i, 0) for i, b in re.findall(r'<hp:run charPrIDRef="(\d+)"[^>]*(?<!/)>(.*?)</hp:run>', x, re.S) if re.sub(r'<[^>]+>', '', b).strip()]
    return max(used or [0]) >= c['min'], '가장 큰 글자 %gpt' % max(used or [0])


def k_frame(q, c, t):
    x = sections(q)
    used = set(re.findall(r'\bborderFillIDRef="(\d+)"', ''.join(re.findall(r'<hp:(?:pageBorderFill|tbl|tc)\b[^>]*>', x))))
    for i, b in re.findall(r'<hh:borderFill\b[^>]*?\bid="(\d+)"[^>]*>(.*?)</hh:borderFill>', x, re.S):
        if i in used and len(re.findall(r'<hh:\w+Border type="(?:DOUBLE_SLIM|SLIM_THICK|THICK_SLIM|SLIM_THICK_SLIM)"', b)) >= 2:
            return True, ''
    return '<hp:rect' in x and x.count('<hp:rect') >= 2, '두 줄 테두리 없음'


PAGETEXT_JS = PAGES_JS.replace('console.log(new m.HwpDocument(new Uint8Array(fs.readFileSync(process.argv[1]))).pageCount());',
                               "const d=new m.HwpDocument(new Uint8Array(fs.readFileSync(process.argv[1])));"
                               "const o=[];for(let i=0;i<d.pageCount();i++)o.push(d.renderPageSvg(i).replace(/<[^>]+>/g,''));console.log(JSON.stringify(o));")


def k_toc(q, c, t):
    """목차에 적힌 쪽 번호가 실제 쪽과 맞는지. 표지·목차를 세는 방식은 문서마다 달라, 모든 제목의 어긋난 폭이 같으면 맞은 것으로 본다."""
    r = subprocess.run(['node', '--input-type=module', '-e', PAGETEXT_JS, q], capture_output=True, timeout=120)
    pages = [squash(p) for p in json.loads(r.stdout.decode('utf-8').strip().splitlines()[-1])]
    toc = next((i for i, p in enumerate(pages) if '목차' in p or '차례' in p), None)
    if toc is None:
        return False, '목차 쪽이 없음'
    off = set()
    for title in c['titles']:
        s = squash(title)
        m = re.search(re.escape(s) + r'[^\d가-힣]{0,200}?(\d{1,2}?)(?=\d?\.|[^\d.]|$)', pages[toc])   # 빈칸을 뺀 글이라 "방침2" 와 다음 줄 "1." 이 붙어 있다
        at = next((i for i in range(toc + 1, len(pages)) if s in pages[i]), None)
        if not m or at is None:
            return False, '%s: %s' % (title, '목차에 쪽 번호가 없음' if not m else '본문에 없음')
        off.add(at + 1 - int(m.group(1)))
    return len(off) == 1, '어긋난 폭 %s' % sorted(off)


def k_pairs(q, c, t):
    """pairs 의 묶음마다, 그 값들이 모두 든 표의 행이 하나는 있는지."""
    rows = [squash(x) for x in re.findall(r'<tr.*?</tr>', t, re.S)] + [squash(x) for x in t.splitlines() if '|' in x or '<td' in x]
    miss = [p for p in c['pairs'] if not any(all(squash(v) in r for v in p) for r in rows)]
    return not miss, '짝이 없음: %s' % miss if miss else ''


HARD = {'pairs': k_pairs, 'xml_count': k_count, 'landscape': k_landscape, 'points': k_points, 'chart_vals': k_chart_vals, 'boxed': k_boxed,
        'underlined': k_underlined, 'font_max': k_font_max, 'frame': k_frame, 'toc': k_toc,
        'pages_min': lambda q, c, t: ((page_count(q) or 0) >= c['min'], '%s쪽' % page_count(q)),
        'pages_is': lambda q, c, t: (page_count(q) == c['n'], '%s쪽' % page_count(q))}


def grade(case, work, said):
    outs = output_files(work)
    up = os.path.join(work, 'uploads')
    texts = {p: doc_text(p) for p in outs}
    reply = '\n'.join(said)
    txt_outs = '\n'.join(texts[p] for p in outs if p.endswith('.txt'))

    def scope(where):
        if where == 'reply':
            return reply, None
        if where == 'said':
            return reply + '\n' + txt_outs, None
        if where == 'outs':
            return '\n'.join(texts.values()), None
        if where == 'work':
            chunks = []
            for root, dirs, files in os.walk(work):
                top = os.path.relpath(root, work).split(os.sep)[0]
                if top in ('skill', '.tmp'):
                    dirs[:] = []
                    continue
                for f in files:
                    p = os.path.join(root, f)
                    if os.path.dirname(p) == up or p == os.path.join(work, 'transcript.json'):
                        continue                # 받은 원본과 시험 기록(교사의 말이 들어 있음)은 빼고 본다
                    chunks.append(raw_text_of(p))
            return '\n'.join(chunks), None
        if where.startswith('out:'):
            p = pick(outs, where[4:])
            return (texts.get(p, '') if p else None), p
        raise ValueError(where)

    results = []
    for c in case['checks']:
        ok, why = False, ''
        w = c['what']
        try:
            if w == 'exists':
                p = pick(outs, c['glob'])
                ok, why = bool(p), (os.path.relpath(p, work) if p else '결과 파일 없음')
            elif w == 'absent':
                p = pick(outs, c['glob'])
                ok, why = not p, (os.path.relpath(p, work) if p else '')
            elif w == 'no_twice':             # 서명 줄의 (서명)이나 동의 칸의 제목이 겹쳐 찍히지 않았는지
                p = pick(outs, c['out'])
                bad = [x for x in c['pats'] if p and re.search(x, texts[p])]
                ok, why = bool(p) and not bad, ('겹침: ' + ', '.join(bad)) if bad else '' if p else '결과 파일 없음'
            elif w == 'no_specs':             # 교사가 여는 폴더(맨 위, 결과 파일 옆)에 작업용 원고가 남지 않았는지
                left = sorted({f for d in {work} | {os.path.dirname(p) for p in outs} for f in os.listdir(d)
                               if f.endswith(('.json', '.py')) and f not in ('transcript.json', '.uploads.json')})
                ok, why = not left, ('남음: ' + ', '.join(left)) if left else ''
            elif w in ('has', 'lacks'):
                t, p = scope(c['in'])
                if w == 'has' and c['in'].startswith('out:'):     # 결과가 여럿이면 적힌 글자가 다 든 파일로 본다
                    def all_in(q):
                        sq = squash(texts.get(q, ''))
                        return all(any(squash(x) in sq for x in (it if isinstance(it, (list, tuple)) else [it])) for it in c['items'])
                    q = pick(outs, c['in'][4:], all_in)
                    if q:
                        t, p = texts.get(q, ''), q
                if t is None:
                    ok, why = False, '결과 파일 없음'
                else:
                    st = squash(t)
                    miss = []
                    for it in c['items']:
                        alts = it if isinstance(it, (list, tuple)) else [it]
                        found = any(squash(a) in st for a in alts)
                        if (w == 'has') != found:
                            miss.append('/'.join(alts))
                    ok = not miss
                    why = ('없음: ' if w == 'has' else '남음: ') + ', '.join(miss) if miss else ''
            elif w == 'tables_same':
                a = table_shape(os.path.join(up, c['src']))
                p = pick(outs, c['out'], lambda q: table_shape(q) == a)
                b = table_shape(p) if p else None
                ok, why = (a is not None and a == b), '' if a == b else '원본 %s / 결과 %s' % (a, b)
            elif w == 'grow_max':
                a = table_shape(os.path.join(up, c['src']))
                p = pick(outs, c['out'], lambda q: table_shape(q) == a)
                if p:
                    g = len(squash(texts[p])) - len(squash(doc_text(os.path.join(up, c['src']))))
                    ok, why = g <= c['max'], '늘어난 글자 %d자' % g
                else:
                    why = '결과 파일 없음'
            elif w == 'xlsx_num':
                p = pick(outs, c['out'])
                if p:
                    cells = xlsx_cells(p)
                    bad = []
                    for ref, want in c['cells'].items():
                        x = cells.get(ref) or {}
                        if x.get('type') not in ('n', None) or x.get('v') is None or float(x['v']) != float(want):
                            bad.append('%s=%s(%s)' % (ref, x.get('v'), x.get('type')))
                    ok, why = not bad, ', '.join(bad)
                else:
                    why = '결과 파일 없음'
            elif w in ('xlsx_text', 'xlsx_blank'):
                p = pick(outs, c['out'])
                if p:
                    shown = {}
                    for l in doc_text(p).splitlines():
                        mm = re.match(r'([A-Z]+\d+)\s+"(.*)"', l)
                        if mm:
                            shown[mm.group(1)] = mm.group(2)
                    if w == 'xlsx_text':
                        bad = ['%s=%r' % (r, shown.get(r)) for r, want in c['cells'].items() if squash(shown.get(r, '')) != squash(want)]
                    else:
                        bad = ['%s=%r' % (r, shown.get(r)) for r in c['cells'] if shown.get(r, '') != '']
                    ok, why = not bad, ', '.join(bad)
                else:
                    why = '결과 파일 없음'
            elif w == 'xlsx_formula':
                p = pick(outs, c['out'])
                if p:
                    cells = xlsx_cells(p)
                    bad = [r for r in c['cells'] if not (cells.get(r) or {}).get('formula')]
                    ok, why = not bad, ('수식이 사라짐: ' + ', '.join(bad)) if bad else ''
                else:
                    why = '결과 파일 없음'
            elif w == 'count':
                n = sum(1 for p in outs if fnmatch.fnmatch(os.path.basename(p), c['glob']))
                ok, why = n >= c['min'], '%d개' % n
            elif w == 'raw_has':
                p = pick(outs, c['out'], lambda q: all(x in raw_text_of(q) for x in c['items']))
                raw = raw_text_of(p) if p else ''
                miss = [x for x in c['items'] if x not in raw]
                ok, why = bool(p) and not miss, ('없음: ' + ', '.join(miss)) if p else '결과 파일 없음'
            elif w == 'order':
                p = pick(outs, c['out'], lambda q: all(squash(x) in squash(texts.get(q, '')) for x in c['items']))
                st = squash(texts.get(p, '')) if p else ''
                idx = [st.find(squash(x)) for x in c['items']]
                ok = all(i >= 0 for i in idx) and idx == sorted(idx)
                why = '' if ok else '순서 %s' % idx
            elif w == 'pages_max':
                p = pick(outs, c['out'], lambda q: (page_count(q) or 99) <= c['max'])
                n = page_count(p) if p else None
                ok = n is not None and n <= c['max']
                why = '결과 파일 없음' if not p else '쪽 수를 세지 못함 (RHWP_RUNTIME)' if n is None else '%d쪽' % n
            elif w == 'row':                  # 이름표가 label 인 행의 다음 칸들이 차례로 cells (각 칸은 글자 또는 고를 글자 목록, None 은 안 봄)
                def row_ok(q):
                    r = row_after(texts.get(q, ''), c['label'])
                    if r is None or len(r) < len(c['cells']):
                        return False
                    for got, want in zip(r, c['cells']):
                        if want is None:
                            continue
                        alts = want if isinstance(want, (list, tuple)) else [want]
                        if not any((squash(a) == squash(got)) if c.get('exact') or a == '' else (squash(a) in squash(got)) for a in alts):
                            return False
                    return True
                p = pick(outs, c['out'], row_ok)
                ok = bool(p) and row_ok(p)
                r = row_after(texts.get(p, ''), c['label']) if p else None
                why = '결과 파일 없음' if not p else '행: %s' % (r[:len(c['cells'])] if r is not None else '이름표를 찾지 못함')
            elif w == 'cell_max':                 # label 바로 다음 칸의 글자 수가 max 이하 (지어낸 서술이 없는지)
                def cell_ok(q):
                    r = row_after(texts.get(q, ''), c['label'])
                    return r is not None and len(re.sub(r'[\s○]', '', r[0] if r else '')) <= c['max']
                p = pick(outs, c['out'], cell_ok)
                r = row_after(texts.get(p, ''), c['label']) if p else None
                ok = bool(p) and cell_ok(p)
                why = '칸: %r' % ((r or [''])[0][:60] if r is not None else None)
            elif w in HARD:
                p = pick(outs, c['out'], lambda q: HARD[w](q, c, texts.get(q, ''))[0])
                ok, why = HARD[w](p, c, texts.get(p, '')) if p else (False, '결과 파일 없음')
            elif w == 'cell_nodigit':
                p = pick(outs, c['out'], lambda q: cell_after(texts.get(q, ''), c['label']) is not None)
                v = cell_after(texts.get(p, ''), c['label']) if p else None
                ok = v is not None and not re.search(r'\d', v)
                why = '칸 값: %r' % v
        except Exception as e:  # 채점 코드의 실수가 문제의 실패로 보이지 않게
            ok, why = False, '채점 오류: %s' % e
        results.append({'say': c['say'], 'ok': ok, 'why': why})
    return results, [os.path.relpath(p, work) for p in outs]


# ---------- 실행 ----------

def prepare(case, root, name=None):
    work = os.path.join(root, name or case['id'])
    os.makedirs(os.path.join(work, 'uploads'))
    if case.get('files'):
        case['files'](os.path.join(work, 'uploads'))
    import hashlib
    up = os.path.join(work, 'uploads')
    sums = []
    for f in os.listdir(up):
        raw = open(os.path.join(up, f), 'rb').read()
        sums.append(hashlib.sha1(raw).hexdigest())
        if f.endswith('.zip'):              # 압축 안의 파일도 받은 것 (AI 가 어디에 풀든)
            with zipfile.ZipFile(os.path.join(up, f)) as z:
                sums += [hashlib.sha1(z.read(n)).hexdigest() for n in z.namelist() if not n.endswith('/')]
    os.makedirs(os.path.dirname(sums_path(work)), exist_ok=True)
    json.dump(sums, open(sums_path(work), 'w'))       # AI 가 보는 작업 폴더 밖에 둔다
    shutil.copytree(TOOL['skill'], os.path.join(work, 'skill'), ignore=shutil.ignore_patterns('__pycache__'))
    return work


def setup_kordoc(bench):
    """Kordoc 견주기: 공식 스킬을 주고, npx·kordoc 명령이 인터넷 없이 설치본을 부르게 한다."""
    bench = os.path.realpath(bench)
    cli = os.path.join(bench, 'node_modules', 'kordoc', 'dist', 'cli.js')
    skill = os.path.join(bench, 'repo', 'plugins', 'kordoc', 'skills', 'kordoc')
    if not (os.path.exists(cli) and os.path.exists(os.path.join(skill, 'SKILL.md'))):
        raise SystemExit('Kordoc 설치본이나 스킬이 없습니다: ' + bench)
    vers = sorted(os.listdir(NODE_DIR), key=lambda v: [int(x) for x in v.split('.')])
    node = os.path.join(NODE_DIR, vers[-1], 'bin', 'node')
    os.makedirs(os.path.join(bench, 'bin'), exist_ok=True)
    shims = {'kordoc': '#!/bin/bash\nexec "%s" "%s" "$@"\n' % (node, cli),
             'node': '#!/bin/bash\nexec "%s" "$@"\n' % node,
             # npx -y kordoc@판 … → 설치본. 다른 꾸러미는 인터넷이 없어 받을 수 없다
             'npx': '#!/bin/bash\nargs=()\nfound=\nfor a in "$@"; do\n  if [ -z "$found" ]; then\n'
                    '    case "$a" in -y|--yes|-q|--quiet) continue;; kordoc|kordoc@*) found=1; continue;; '
                    '*) echo "npx: 인터넷에 연결할 수 없어 $a 를 받을 수 없습니다" >&2; exit 1;; esac\n  fi\n  args+=("$a")\ndone\n'
                    '[ -n "$found" ] || { echo "npx: 실행할 꾸러미가 없습니다" >&2; exit 1; }\n'
                    'exec "%s" "%s" "${args[@]}"\n' % (node, cli)}
    for name, body in shims.items():
        p = os.path.join(bench, 'bin', name)
        open(p, 'w').write(body)
        os.chmod(p, 0o755)
    ver = json.load(open(os.path.join(bench, 'node_modules', 'kordoc', 'package.json')))['version']
    TOOL.update(name='kordoc', skill=skill, bench=bench, version=ver)


def cost(u):
    return (u['input'] * 0.10 + u['cache_write'] * 0.125 + u['cache_read'] * 0.01 + u['output'] * 0.50) / 1e6


def report(rows, root, stamp):
    lines = ['# %s 교사 시험 결과 (%s, %s)' % (TOOL['name'] + (' ' + TOOL['version'] if TOOL.get('version') else ''), stamp, MODEL), '']
    n_case = len(rows)
    n_pass = sum(1 for r in rows if all(c['ok'] for c in r['checks']))
    n_chk = sum(len(r['checks']) for r in rows)
    n_ok = sum(1 for r in rows for c in r['checks'] if c['ok'])
    total = sum(r['cost'] for r in rows if 'cost' in r)
    lines += ['- 문제 통과: **%d / %d**' % (n_pass, n_case), '- 채점 항목 통과: %d / %d (%.0f%%)' % (n_ok, n_chk, 100.0 * n_ok / max(n_chk, 1)),
              '- 비용 어림: $%.3f' % total, '', '| 문제 | 결과 | 항목 | 명령 수 | 비용 |', '|---|---|---|---|---|']
    for r in rows:
        ok = sum(1 for c in r['checks'] if c['ok'])
        lines.append('| %s | %s | %d/%d | %s | %s |' % (r['id'], '통과' if ok == len(r['checks']) else '실패', ok, len(r['checks']),
                                                       r.get('usage', {}).get('steps', '-'), ('$%.3f' % r['cost']) if 'cost' in r else '-'))
    lines.append('')
    groups = {}
    for r in rows:
        groups.setdefault(r['id'].split('__')[0], []).append(all(c['ok'] for c in r['checks']))
    if any(len(v) > 1 for v in groups.values()):
        lines += ['## 문제별 통과 횟수', '', '| 문제 | 통과 |', '|---|---|']
        lines += ['| %s | %d / %d |' % (k, sum(v), len(v)) for k, v in sorted(groups.items())]
        lines.append('')
    for r in rows:
        bad = [c for c in r['checks'] if not c['ok']]
        if bad:
            lines.append('## %s' % r['id'])
            for c in bad:
                lines.append('- 실패: %s%s' % (c['say'], (' — ' + c['why']) if c['why'] else ''))
            lines.append('')
    return '\n'.join(lines) + '\n'


def main(argv):
    module = 'cases'
    if '--cases' in argv:
        i = argv.index('--cases')
        module = argv[i + 1]
        argv = argv[:i] + argv[i + 2:]
    CASES = __import__(module).CASES
    if '--kordoc' in argv:
        i = argv.index('--kordoc')
        setup_kordoc(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
        CASES = [c for c in CASES if not c.get('hwpxin_only')]
    if argv[:1] == ['--grade']:
        root = argv[1]
        prev = json.load(open(os.path.join(root, 'result.json'), encoding='utf-8'))
        rows = []
        for r in prev['rows']:
            case = next(c for c in CASES if c['id'] == r['id'].split('__')[0].split('~')[0])
            r['checks'], r['outputs'] = grade(case, os.path.join(root, r['id']), r['said'])
            rows.append(r)
        stamp = prev['stamp']
    else:
        repeat = 1
        if '--repeat' in argv:
            i = argv.index('--repeat')
            repeat = int(argv[i + 1])
            argv = argv[:i] + argv[i + 2:]
        jobs = 1
        if '--jobs' in argv:
            i = argv.index('--jobs')
            jobs = int(argv[i + 1])
            argv = argv[:i] + argv[i + 2:]
        picked = [c for c in CASES if not argv or any(c['id'].startswith(a) for a in argv)]
        if '--styles' in argv or '--only-styles' in argv:
            from cases import styles
            only = '--only-styles' in argv
            argv = [a for a in argv if a not in ('--styles', '--only-styles')]
            picked = [c for c in CASES if not argv or any(c['id'].startswith(a) for a in argv)]
            more = [dict(v, id='%s~%s' % (c['id'], tag)) for c in picked for tag, v in styles(c)]
            picked = more if only else picked + more
        picked = [(c, c['id'] if repeat == 1 else '%s__%d' % (c['id'], k + 1)) for k in range(repeat) for c in picked]
        stamp = datetime.datetime.now().strftime('%Y-%m-%d_%H%M') + ('' if TOOL['name'] == 'hwpxin' else '_' + TOOL['name'])
        base = os.environ.get('EVAL_TMP') or tempfile.gettempdir()
        os.makedirs(base, exist_ok=True)
        root = tempfile.mkdtemp(prefix='%s-eval-%s-' % (TOOL['name'], stamp), dir=base)
        print('문제 폴더:', root, flush=True)
        rows = []
        import threading
        from concurrent.futures import ThreadPoolExecutor
        lock = threading.Lock()

        def one(item):
            case, name = item
            work = prepare(case, root, name)
            log = []
            t0 = time.time()
            try:
                said, usage = agent(case, work, log)
            except SystemExit as e:
                said, usage = ['(시험 중단: %s)' % e], {'input': 0, 'cache_write': 0, 'cache_read': 0, 'output': 0, 'calls': 0, 'steps': 0}
            json.dump(log, open(os.path.join(work, 'transcript.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
            checks, outs = grade(case, work, said)
            row = {'id': name, 'said': said, 'usage': usage, 'cost': cost(usage), 'seconds': round(time.time() - t0), 'checks': checks, 'outputs': outs}
            ok = sum(1 for c in checks if c['ok'])
            with lock:
                rows.append(row)
                print('%s  %d/%d  명령 %d  $%.3f  %ds' % (name, ok, len(checks), usage.get('steps', 0), row['cost'], row['seconds']), flush=True)
                json.dump({'stamp': stamp, 'model': MODEL, 'rows': rows}, open(os.path.join(root, 'result.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

        with ThreadPoolExecutor(max_workers=jobs) as ex:
            list(ex.map(one, picked))
        order = {name: i for i, (_, name) in enumerate(picked)}
        rows.sort(key=lambda r: (r['id'].split('__')[0], order[r['id']]))
    md = report(rows, root, stamp)
    open(os.path.join(root, 'report.md'), 'w', encoding='utf-8').write(md)
    keep = os.path.join(HERE, 'results', stamp)
    os.makedirs(keep, exist_ok=True)
    open(os.path.join(keep, 'report.md'), 'w', encoding='utf-8').write(md)
    slim = [{k: v for k, v in r.items() if k != 'said'} for r in rows]
    json.dump({'stamp': stamp, 'model': MODEL, 'rows': slim}, open(os.path.join(keep, 'result.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(md)
    print('결과 폴더:', root)


if __name__ == '__main__':
    main(sys.argv[1:])

#!/usr/bin/env python3
"""hwpxin 스킬을 배포용 파일로 묶는다.

  python3 package.py        → dist/hwpxin.zip      (Claude, ChatGPT, Gemini 에 올리는 파일)
                              dist/hwpxin.skill    (같은 내용. .skill 이름을 받는 곳용)
                              dist/hwpxin-plugin.zip (ChatGPT·Codex 플러그인 목록 제출용)
                              dist/맞춤 지침.txt      (스킬 올리기가 안 되는 곳에서 쓰는 지침)

Gemini 스킬은 글자 파일(.py .md .json .yaml .txt)만 받는다. 그래서 스킬에 든 견본 한글 파일은
'이름.hwpx.b64.txt' 로 바꿔 묶고, 스크립트가 쓸 때 풀어 쓴다 (hwpxlib.bundled).
묶기 전에 자체 시험을 돌리고, 묶은 것을 풀어 한 번 더 시험한다. 개인 정보로 보이는 글자가 섞였는지도 살핀다.
"""
import os
import base64
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(HERE, 'plugins', 'hwpxin', 'skills', 'hwpxin')
DIST = os.path.join(HERE, 'dist')
SKIP_DIRS = {'__pycache__', '.git'}
def _leak_pattern():
    """개인 정보로 볼 글자. 이 컴퓨터에서만 막을 낱말(학교 이름, 계정 이름 등)은 저장소에 올리지 않는
    `.private-words` 파일에 한 줄에 하나씩 적어 둔다."""
    words = [r'/Users/[a-z]+', r'\d{6}-[1-4]\d{6}', r'01[016789]-\d{3,4}-\d{4}']
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.private-words')
    if os.path.exists(path):
        with open(path, encoding='utf-8') as f:
            words += [re.escape(w.strip()) for w in f if w.strip() and not w.startswith('#')]
    return re.compile('|'.join(words))


LEAK = _leak_pattern()

INSTRUCTIONS = '''너는 한국 학교의 한글 문서 업무를 돕는 도우미다. 한글(.hwpx) 문서를 다룰 때는 반드시 첨부된 hwpxin 도구를 쓴다.

시작할 때:
1. 지식 파일로 올라와 있는 hwpxin.zip 을 코드 실행 환경의 작업 폴더에 푼다.
2. 풀린 hwpxin/SKILL.md 를 끝까지 읽고 그대로 따른다. 필요한 때 references/ 의 문서도 읽는다.
3. 이 환경은 대화가 끝나면 파일이 사라지므로 references/chat.md 의 "작업 묶음" 방식으로 한다.

지킬 것:
- 한글 파일의 내용을 추측하지 않는다. 반드시 scripts/read_hwpx.py 로 읽는다.
- 한글 파일을 직접 만들거나 XML 을 손으로 쓰지 않는다. scripts/ 의 명령으로만 만든다.
- 사용자에게 명령어, 주소, JSON 을 보여 주지 않는다. 쉬운 말로 묻고 답한다.
- .hwp 파일을 받으면 scripts/hwp2hwpx.py 로 .hwpx 로 바꿔서 쓴다. 사용자에게 바꿔 달라고 하지 않는다.
- 코드 실행을 할 수 없거나 만든 파일을 내려 줄 수 없으면, 그렇다고 분명히 말한다.
'''


def sync_version():
    """plugin.json 의 버전을 SKILL.md 와 도우미 페이지에 맞춘다. 두 plugin.json 이 다르면 멈춘다."""
    import json
    vs = set()
    for p in (os.path.join(HERE, 'plugins', 'hwpxin', 'plugin.json'), os.path.join(HERE, 'plugins', 'hwpxin', '.claude-plugin', 'plugin.json')):
        with open(p, encoding='utf-8') as f:
            vs.add(json.load(f)['version'])
    if len(vs) != 1:
        sys.exit('두 plugin.json 의 버전이 다릅니다: %s' % ', '.join(sorted(vs)))
    v = vs.pop()
    for p, pat, rep in ((os.path.join(SKILL, 'SKILL.md'), r'^버전 [\d.]+\.', '버전 %s.' % v),
                        (os.path.join(HERE, 'docs', 'index.html'), r"var VERSION = '[\d.]+';", "var VERSION = '%s';" % v)):
        with open(p, encoding='utf-8') as f:
            s = f.read()
        new, n = re.subn(pat, rep, s, count=1, flags=re.M)
        if not n:
            sys.exit('%s 에 버전 자리가 없습니다.' % p)
        if new != s:
            with open(p, 'w', encoding='utf-8') as f:
                f.write(new)
    return v


def main():
    print('버전 %s' % sync_version())
    r = subprocess.run([sys.executable, '-B', os.path.join(SKILL, 'scripts', 'selftest.py')], capture_output=True, text=True, encoding='utf-8')
    if r.returncode != 0:
        print(r.stdout[-1500:])
        sys.exit('자체 시험이 실패해서 묶지 않았습니다.')
    files, leaks = [], []
    for root, dirs, names in os.walk(SKILL):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for n in sorted(names):
            if n.startswith('.') or n.endswith(('.pyc', '.svg', '.png')):
                continue
            full = os.path.join(root, n)
            files.append(full)
            if n.endswith(('.py', '.md', '.json', '.yaml', '.txt')):
                with open(full, encoding='utf-8') as f:
                    for i, line in enumerate(f, 1):
                        if LEAK.search(line.replace('010-0000-0000', '').replace('Copyright (c) 2026 kakio426', '')):
                            leaks.append('%s:%d: %s' % (os.path.relpath(full, SKILL), i, line.strip()[:90]))
    if leaks:
        print('개인 정보나 이 컴퓨터의 경로로 보이는 글자가 있습니다. 확인하세요:')
        for l in leaks:
            print('  ' + l)
        if '--force' not in sys.argv:
            sys.exit('묶지 않았습니다 (그래도 묶으려면 --force).')
    os.makedirs(DIST, exist_ok=True)
    out = os.path.join(DIST, 'hwpxin.zip')
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for full in files:
            name = 'hwpxin/' + os.path.relpath(full, SKILL).replace(os.sep, '/')
            if name.endswith('.hwpx'):
                with open(full, 'rb') as f:
                    data = base64.encodebytes(f.read())
                z.writestr(name + '.b64.txt', data)
            else:
                z.write(full, name)
    bad = [n for n in zipfile.ZipFile(out).namelist() if not n.endswith(('/', '.py', '.md', '.json', '.yaml', '.txt'))]
    if bad:
        sys.exit('글자 파일이 아닌 것이 묶였습니다 (Gemini 가 받지 않음): %s' % ', '.join(bad))
    tmp = tempfile.mkdtemp()
    try:
        zipfile.ZipFile(out).extractall(tmp)
        r = subprocess.run([sys.executable, '-B', os.path.join(tmp, 'hwpxin', 'scripts', 'selftest.py')], capture_output=True, text=True, encoding='utf-8')
        if r.returncode != 0:
            print(r.stdout[-1500:])
            sys.exit('묶은 것을 풀어 돌린 자체 시험이 실패했습니다.')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 플러그인 목록(ChatGPT·Codex) 제출용 묶음: 맨 위에 plugin.json, 그 아래 skills/hwpxin/ 과 assets/
    plugin_root = os.path.join(HERE, 'plugins', 'hwpxin')
    pout = os.path.join(DIST, 'hwpxin-plugin.zip')
    with zipfile.ZipFile(pout, 'w', zipfile.ZIP_DEFLATED) as z:
        for n in ('plugin.json', 'README.md', os.path.join('assets', 'logo.png')):
            z.write(os.path.join(plugin_root, n), n.replace(os.sep, '/'))
        src = zipfile.ZipFile(out)
        for n in src.namelist():
            z.writestr('skills/' + n, src.read(n))
    with open(out, 'rb') as a, open(os.path.join(DIST, 'hwpxin.skill'), 'wb') as b:
        b.write(a.read())
    with open(os.path.join(DIST, '맞춤 지침.txt'), 'w', encoding='utf-8') as f:
        f.write(INSTRUCTIONS)
    print('자체 시험 통과. 파일 %d개를 묶었습니다 (%.0f KB).' % (len(files), os.path.getsize(out) / 1024))
    for n in sorted(os.listdir(DIST)):
        print('  dist/' + n)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""다른 프로그램이 hwpxin 을 불러 쓸 때의 문. 결과를 사람이 읽는 글이 아니라 JSON 한 줄로 낸다.

    python3 api.py lint_notation 요청.json           # {"items": [{"id", "text"}], "plain": false, "custom": true}
    python3 api.py read_text 요청.json               # {"path": "문서.hwpx 또는 문서.hwp", "plain": true} → 글 (단순한 표는 | 표, 병합 표는 <table>)
    python3 api.py version

성공하면 {"success": true, "hwpxinVersion": …, …}, 실패하면 {"success": false, "error": …} 와 종료 코드 1.
문서의 글자는 오류 글에 넣지 않는다 (부르는 쪽이 기록에 남겨도 되도록).
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def version():
    for up in ('..', os.path.join('..', '..', '..')):
        for name in ('plugin.json', os.path.join('.claude-plugin', 'plugin.json')):
            path = os.path.join(HERE, up, name)
            if os.path.isfile(path):
                try:
                    with open(path, encoding='utf-8') as f:
                        return json.load(f).get('version') or ''
                except (OSError, ValueError):
                    pass
    try:                                    # 스킬 폴더만 받은 설치(웹 채팅, skills 폴더)에는 plugin.json 이 없다
        with open(os.path.join(HERE, '..', 'SKILL.md'), encoding='utf-8') as f:
            m = re.search(r'^버전 (\d+\.\d+\.\d+)', f.read(), re.M)
            return m.group(1) if m else ''
    except OSError:
        return ''


def op_lint_notation(params):
    import notation
    results = notation.lint_items(params.get('items') or [], plain=bool(params.get('plain')), custom=params.get('custom', True) is not False)
    return {'operation': 'lint_notation', 'itemCount': len(params.get('items') or []), 'results': results}


def op_read_text(params):
    """문서 글을 마크다운으로. .hwp 는 임시 폴더에 .hwpx 로 바꾼 뒤 읽는다 (원본은 건드리지 않는다)."""
    import shutil
    import tempfile
    import export
    import hwp2hwpx
    path = str(params.get('path') or '')
    if not os.path.isfile(path):
        raise ValueError('읽을 파일이 없습니다.')
    work = None
    try:
        if hwp2hwpx.is_hwp(path):
            work = tempfile.mkdtemp(prefix='hwpxin-read-')
            target = os.path.join(work, 'document.hwpx')
            with open(os.devnull, 'w') as quiet:                       # 변환 안내 글이 JSON 앞에 섞이지 않게
                saved, sys.stdout = sys.stdout, quiet
                try:
                    hwp2hwpx.convert(path, target)
                finally:
                    sys.stdout = saved
            path = target
        try:
            markdown = export.export(path, 'text' if params.get('plain', True) else 'md')
        except export.ExportError as e:
            raise ValueError(str(e).split(': ', 1)[-1])
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    return {'operation': 'read_text', 'markdown': markdown, 'markdownLength': len(markdown)}


OPS = {'lint_notation': op_lint_notation, 'read_text': op_read_text, 'version': lambda params: {'operation': 'version'}}


def main(argv):
    out = {'success': False, 'hwpxinVersion': version()}
    try:
        if len(argv) < 2 or argv[1] not in OPS:
            raise ValueError('모르는 명령입니다.')
        params = {}
        if len(argv) > 2:
            with open(argv[2], encoding='utf-8') as f:
                params = json.load(f)
        out.update(OPS[argv[1]](params))
        out['success'] = True
    except Exception as e:                                             # 문서 글자가 섞이지 않게 종류만 알린다
        out['error'] = type(e).__name__ if not isinstance(e, ValueError) else str(e)
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + '\n')
    return 0 if out['success'] else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv))

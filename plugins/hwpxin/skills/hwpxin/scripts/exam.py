#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""시험지 만들기: 문항 목록(JSON)을 기존 시험지 양식에 넣어 새 시험지와 정답표를 만든다.

  python3 exam.py 문항.json -o 시험지.hwpx [--key 정답표.hwpx]

문항.json:
{
 "template": "양식.hwpx",                 # 기존 시험지 (문항 모양을 빌려 온다)
 "roles": {                               # 양식에서 문항 부분마다 본으로 쓸 문단 주소
   "number": "p3", "ask": "p4", "ask_blank": "p24", "option": "p25", "short": "p85",
   "essay": "p18", "gap": "p7", "head": "p21", "box": "p22", "picture": {"source": "다른양식.hwpx", "at": "p3"}
 },
 "header": [{"op": "set", "at": "p0.t0.r0.c1", "text": "사회\\n3-2"}],   # 머리 띠 고치기 (편집 명령)
 "body": ["p1", "p176"],                  # 양식의 문항 부분 (지운다)
 "questions": [
   {"std": "[4사03-01]", "kind": "선택형", "q": "…무엇입니까?", "opts": ["…", "…"], "ans": "①"},
   {"std": "…", "kind": "단답형", "q": "…쓰시오.", "short": true, "img": "그림/봉수대.jpg", "ans": "봉수대"},
   {"std": "…", "kind": "서술형", "q": "…쓰시오.", "essay": true, "ans": "(예시) …"},
   {"head": "※ 다음 대화를 읽고 물음에 답하시오.", "talk": [["지호", ": …"], ["하린", ": …"]], "q": "…", "opts": […]},
   {"q": "다음 설명에 알맞은 말을 쓰시오.", "box": "…", "short": true}
 ],
 "credits": "※ 사진 출처: …"
}

- 선택형의 답 칸 "(      )" 은 양식처럼 점선 탭 뒤에 둔다 (ask_blank 문단의 탭 모양을 그대로 쓴다).
  발문의 마지막 줄에 답 칸이 들어갈 자리가 없으면 줄을 바꿔 다음 줄 끝에 둔다. 한 줄의 폭은 양식에 저장된
  줄 배치 기록으로 잰다.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hwpxlib as H

BLANK = '(      )'


def width(text):
    w = 0.0
    for ch in text:
        if ch == ' ':
            w += 0.5
        elif unicodedata.east_asian_width(ch) in ('W', 'F', 'A') or '가' <= ch <= '힣':
            w += 1.0
        else:
            w += 0.55
    return w


def measure_line(doc, para_pr):
    """양식에서 같은 문단 모양의 문단들이 한 줄에 담은 글자 폭 (줄 배치 기록 기준)."""
    widths = []
    for sec in doc.sections:
        for p in sec.paras:
            if H.attr(p.open, 'paraPrIDRef') != para_pr or p.tables or p.boxes:
                continue
            own = p.own()
            pos = [int(v) for v in re.findall(r'<hp:lineseg textpos="(\d+)"', own)]
            text = ''.join(H.unesc(re.sub(r'<hp:tab\b[^>]*/>', '\t', inner)) for _, _, _, inner in p._slots())
            for a, b in zip(pos, pos[1:]):
                seg = text[a:b]
                if '\t' not in seg and seg.strip():
                    widths.append(width(seg))
    return statistics.median(widths) if len(widths) >= 3 else None


def estimate_line(doc, para):
    """줄 배치 기록이 없을 때: 단 너비 ÷ 글자 하나의 폭 (글자 크기·장평·자간으로 셈)."""
    import tablelib as T
    header = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
    m = re.search(r'<hp:run charPrIDRef="(\d+)"', para.own())
    cp = re.search(r'<hh:charPr\b[^>]*?\sid="%s"[^>]*>.*?</hh:charPr>' % (m.group(1) if m else '0'), header, re.S)
    if not cp:
        return None
    height = int(H.attr(cp.group(0), 'height', '1000'))
    ratio = re.search(r'<hh:ratio\b[^>]*\bhangul="(-?\d+)"', cp.group(0))
    space = re.search(r'<hh:spacing\b[^>]*\bhangul="(-?\d+)"', cp.group(0))
    adv = height * (int(ratio.group(1)) if ratio else 100) / 100.0 * (1 + (int(space.group(1)) if space else 0) / 100.0)
    return T.column_width(doc) / adv if adv > 0 else None


def last_line(text, line):
    cur = 0.0
    for ch in text:
        w = width(ch)
        cur = w if cur + w > line else cur + w
    return cur


GAP_MM = 8          # 2단으로 바꿀 때 단 사이 간격
MARGIN_MM = 13      # 공통 양식을 2단으로 바꿀 때 왼쪽·오른쪽 여백 (단이 좁아 보기가 자주 넘어가지 않게)


def pick_columns(spec):
    """단 수. 적혀 있으면 그대로. 공통 양식은 문제 푸는 시험지면 2단, 서술형·논술형만 있으면 1단."""
    if spec.get('columns'):
        return int(spec['columns'])
    if spec.get('base') != '공통':
        return None                                         # 받은 양식은 그 양식의 단 수를 따른다
    qs = spec['questions']
    return 1 if qs and all(q.get('essay') and not q.get('opts') for q in qs) else 2


def template_columns(doc):
    first = doc.sections[0].paras[0].own()
    m = re.search(r'<hp:colPr\b[^>]*>', first)
    return (int(H.attr(m.group(0), 'colCount', '1')), int(H.attr(m.group(0), 'sameGap', '0') or 0)) if m else (1, 0)


def build_ops(spec, line, cols=None):
    R = spec['roles']
    two = {'op': 'columns', 'count': cols, 'gap': GAP_MM, 'line': 'dash', 'span': spec.get('span', [])}
    if spec.get('base') == '공통' or spec.get('margin'):
        two['margin'] = spec.get('margin', MARGIN_MM)
    ops = ([two] if cols and cols > 1
           else [{'op': 'columns', 'count': 1, 'span': spec.get('span', [])}] if cols else []) + list(spec.get('header', []))
    anchor = spec.get('after', 'p0')
    answer_w = width(BLANK) + 0.5

    block = []                      # 지금 문항의 문단 이름들 (한 쪽에 함께 두려고)

    def put(role, text=None, name=None, keep_number=False):
        if role not in R:
            return
        name = name or '문단%d' % len(ops)
        if role != 'gap':
            block.append(name)
        op = {'op': 'clone', 'at': R[role], 'after': anchor}
        if keep_number:
            op['keep_number'] = True    # 선택지는 문항마다 ①부터 (앞 문항의 ⑤ 다음 ⑥ 으로 올리지 않게)
        if text is not None:
            op['text'] = text
        if name:
            op['as'] = name
        ops.append(op)

    for n, q in enumerate(spec['questions'], 1):
        del block[:]
        box_table = isinstance(R.get('box'), str) and '.t' in R.get('box', '')
        if q.get('head'):
            put('head', q['head'])
            if q.get('talk') and box_table:
                ops.append({'op': 'table', 'after': anchor, 'rows': 1, 'cols': 1, 'like': R['box'], 'head': 0, 'as': '상자%d' % n,
                            'cells': [['\n'.join(who + said for who, said in q['talk'])]]})
                ops.append({'op': 'align', 'at': '상자%d.t0' % n, 'align': 'justify'})
                block.append('상자%d' % n)
            elif q.get('talk'):
                put('box', name='지문%d' % n)
                ops.append({'op': 'fill', 'from': '지문%d.x0.p0' % n, 'to': '지문%d.x0.p%d' % (n, q.get('box_paras', 5)),
                            'items': [{'0': who, '1': said} for who, said in q['talk']]})
        ask = q['q'].rstrip()
        if ask.endswith(BLANK):
            ask = ask[:-len(BLANK)].rstrip()
        if 'number' in R:
            put('number', str(n))
        else:
            ask = '%d. %s' % (n, ask)                       # 번호 문단이 따로 없는 양식: 발문 앞에 번호
        if q.get('opts'):
            sep = '\n\t' if line and last_line(ask, line) + answer_w > line else '\t'
            if 'ask_blank' in R:
                put('ask_blank', ask + sep + BLANK, name='발문%d' % n)
                if cols:                                    # 단 너비가 바뀌었으니 점선 탭을 새 단의 오른쪽 끝으로
                    ops.append({'op': 'tabstop', 'at': '발문%d' % n})
            else:                                           # 점선 탭이 없는 양식: 발문 문단에 오른쪽 점선 탭을 더한다
                put('ask', ask + sep + BLANK, name='발문%d' % n)
                ops.append({'op': 'tabstop', 'at': '발문%d' % n})
        else:
            put('ask', ask)
        if q.get('box') and box_table:
            ops.append({'op': 'table', 'after': anchor, 'rows': 1, 'cols': 1, 'like': R['box'], 'head': 0, 'cells': [[q['box']]],
                        'as': '설명상자%d' % n})
            ops.append({'op': 'align', 'at': '설명상자%d.t0' % n, 'align': 'justify'})
            block.append('설명상자%d' % n)
        elif q.get('box'):
            put('box', name='설명%d' % n)
            ops.append({'op': 'fill', 'from': '설명%d.x0.p0' % n, 'to': '설명%d.x0.p%d' % (n, q.get('box_paras', 5)),
                        'items': [{'0': '', '1': q['box']}]})
        if q.get('img'):
            pic = R['picture']
            if isinstance(pic, dict):
                ops.append({'op': 'import', 'source': pic['source'], 'from': pic['at'], 'to': pic['at'], 'after': anchor, 'as': '그림%d' % n})
                block.append('그림%d' % n)
            else:
                put('picture', name='그림%d' % n)
            ops.append({'op': 'image', 'at': '그림%d' % n, 'file': q['img'], 'width': q.get('img_width', 55)})
        for k, o in enumerate(q.get('opts', [])):
            put('option', '①②③④⑤⑥⑦⑧⑨⑩'[k] + ' ' + o, keep_number=True)
        if q.get('short'):
            put('short', '(                    )')
        if q.get('essay'):
            put('essay')
        # 한 문항이 두 쪽에 갈라지지 않게: 마지막 문단만 빼고 '다음 문단과 함께' (서술형 칸은 표라 따로 둔다)
        if len(block) > 1:
            ops.append({'op': 'keep', 'at': block[:-1], 'with_next': True})
        del block[:]
        for _ in range(q.get('gaps', spec.get('gaps', 2))):
            put('gap')
    if spec.get('credits'):
        put('option', spec['credits'])
    a, b = spec['body']
    ops.append({'op': 'delete', 'from': a, 'to': b})
    ops += spec.get('cleanup', [])
    return ops


def key_ops(spec):
    """정답표: 양식의 머리 띠만 남기고 번호·성취기준·유형·정답 표를 넣는다."""
    rows = [['번호', '성취기준', '유형', '정답 (서술형은 예시 답)']]
    for n, q in enumerate(spec['questions'], 1):
        rows.append([str(n), q.get('std', ''), q.get('kind', ''), q.get('ans', '')])
    ops = ([{'op': 'columns', 'count': 1}] if spec.get('key_columns', 1) else []) + list(spec.get('header', []))
    ops.append({'op': 'table', 'after': spec.get('after', 'p0'), 'rows': len(rows), 'cols': 4, 'widths': [1, 2.4, 1.6, 9], 'head': 1,
                'cells': rows, 'as': '정답표'})
    ops.append({'op': 'align', 'at': '정답표.t0', 'align': 'center'})
    ops.append({'op': 'align', 'at': '정답표.t0.k3', 'align': 'left', 'head': 1})
    a, b = spec['body']
    ops.append({'op': 'delete', 'from': a, 'to': b})
    ops += spec.get('cleanup', [])
    return ops


ASSET = os.path.join(os.path.dirname(HERE), 'assets', '평가지')


def apply_common(spec):
    """스킬에 든 공통 평가지 양식을 쓴다. 머리 띠는 subject·unit·school·grade·class 로 채운다."""
    with open(os.path.join(ASSET, '평가지_양식.json'), encoding='utf-8') as f:
        common = json.load(f)
    spec['template'] = os.path.join(ASSET, '평가지_양식.hwpx')
    for k in ('roles', 'body', 'cleanup', 'span'):
        spec.setdefault(k, common[k])
    spec.setdefault('gaps', common.get('gaps', 2))
    F = common['fields']
    school = spec.get('school') or '            초등학교'
    line = common['school_line'].format(school=school, grade=spec.get('grade', '   '), klass=spec.get('class', '   '))
    spec['header'] = [{'op': 'set', 'at': F['subject'], 'text': spec.get('subject', '')},
                      {'op': 'set', 'at': F['unit'], 'text': spec.get('unit', '')},
                      {'op': 'set', 'at': F['school_line'], 'text': line}] + spec.get('header', [])


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('spec')
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--key', help='정답·성취기준 표 파일')
    a = ap.parse_args()
    base = H.arg_dir(a.spec)
    spec = json.loads(H.read_text_arg(a.spec))
    if spec.get('base') == '공통':
        apply_common(spec)
    template = os.path.join(base, spec['template'])
    doc = H.Document(template)
    line = None
    roles = spec['roles']
    try:
        model = doc.find(roles.get('ask_blank') or roles['ask'])
        line = measure_line(doc, H.attr(model.open, 'paraPrIDRef')) or estimate_line(doc, model)
    except (H.EditError, KeyError):
        pass
    cols = pick_columns(spec)
    have, gap0 = template_columns(doc)
    if cols == have:
        cols = None                                         # 양식이 이미 그 단 수다
    if cols and line:
        import tablelib as T
        full = T.column_width(doc) * have + gap0 * (have - 1)
        if cols > 1 and (spec.get('base') == '공통' or spec.get('margin')):
            page = re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"', doc.sections[0].paras[0].own())
            if page:
                full = int(page.group(1)) - 2 * int(spec.get('margin', MARGIN_MM) * 283.465)
        line = line * ((full - int(GAP_MM * 283.465) * (cols - 1)) / float(cols)) / T.column_width(doc)
    jobs = [(build_ops(spec, line, cols), a.out)]
    if a.key:
        jobs.append((key_ops(spec), a.key))
    for ops, out in jobs:
        tmp = os.path.join(base, '.%s.ops.json' % os.path.splitext(os.path.basename(out))[0])
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'source': spec['template'], 'ops': ops}, f, ensure_ascii=False, indent=1)
        r = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'edit_hwpx.py'), tmp, '-o', os.path.abspath(out)],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode:
            sys.exit((r.stdout + r.stderr).strip()[-800:])
        os.remove(tmp)
        print('만듦:', out)
    print('단 수:', cols or have, '(양식은 %d단)' % have if cols else '(양식 그대로)')
    print('발문 한 줄 폭(양식에서 잰 값):', round(line, 1) if line else '잴 수 없음 (답 칸 줄바꿈 판정 안 함)')


if __name__ == '__main__':
    main()

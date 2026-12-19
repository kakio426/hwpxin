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
import objects as O

BLANK = '(      )'
MATH = re.compile(r'\$[^$]+\$')


def width(text):
    w = 0.0
    for ch in O.plain(text):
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
    for ch in O.plain(text):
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


Q_KEYS = ('std', 'kind', 'q', 'points', 'opts', 'ans', 'why', 'short', 'essay', 'lines', 'space', 'head', 'talk', 'text', 'text_title', 'group', 'box', 'box_paras',
          'view', 'table', 'chart', 'img', 'img_width', 'gaps', 'goal', 'level', 'hard')
POINTS = re.compile(r'[\[(]\s*(\d+(?:\.\d+)?)\s*점\s*[\])]')


def prepare(spec, base):
    """문항을 검사하고 다듬는다: 배점을 발문 끝에 [10점] 으로, 수학이면 3/4 을 위아래 분수로, 차트·그림은 자리 표시로.
    (배점 합계 또는 None, 분수로 바꾼 수, 넣을 개체 목록)을 낸다."""
    objects, changed, pts = [], 0, []
    math = spec.get('math', '수학' in spec.get('subject', ''))

    def fix(v):
        nonlocal changed
        if isinstance(v, str):
            v, n = O.slash_to_math(v) if math else (v, 0)
            changed += n
            O.parts(v) and [O.math_box(t) for kind, t, _, _ in O.parts(v) if kind == 'math']       # 틀린 수식은 만들기 전에 알린다
            return v
        if isinstance(v, list):
            return [fix(x) for x in v]
        return dict((k, fix(x) if k == 'text' else x) for k, x in v.items()) if isinstance(v, dict) else v

    qs = spec['questions']
    n = 0
    for i, q in enumerate(qs, 1):
        where = '%d번 문항' % i
        extra = set(q) - set(Q_KEYS)
        if extra:
            raise O.ObjectError('%s: 모르는 이름입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (where, ', '.join(sorted(extra)), ', '.join(Q_KEYS)))
        if not q.get('q'):
            raise O.ObjectError('%s: 발문(q)이 없습니다.' % where)
        for k in ('text', 'box'):                                 # 문단의 목록으로 적어도 된다
            if isinstance(q.get(k), list) and all(isinstance(x, str) for x in q[k]):
                q[k] = '\n'.join(q[k])
        for k in ('q', 'opts', 'ans', 'why', 'box', 'view', 'text', 'text_title', 'head'):
            if q.get(k):
                q[k] = fix(q[k])
        if len(q.get('opts') or []) > 10:
            raise O.ObjectError('%s: 보기는 10개까지입니다.' % where)
        said = POINTS.search(q['q'])
        if said and q.get('points') is None:
            q['points'] = float(said.group(1)) if '.' in said.group(1) else int(said.group(1))
        if q.get('points') is None and spec.get('points') is not None:
            q['points'] = spec['points']                          # 모든 문항에 같은 배점
        pts.append(q.get('points'))
        if q.get('points') is not None and not said:
            ask = q['q'].rstrip()
            if ask.endswith(BLANK):
                ask = ask[:-len(BLANK)].rstrip()
            q['q'] = '%s [%s점]' % (ask, q['points'])
        if q.get('group') or q.get('text'):
            k = q.get('group', 1)
            if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= len(qs) - i + 1:
                raise O.ObjectError('%s: group 은 이 지문으로 푸는 문항 수입니다 (남은 문항은 %d개).' % (where, len(qs) - i + 1))
            head = re.sub(r'^\s*(※|\[[^\]]*\])\s*', '', q.get('head') or '다음 글을 읽고 물음에 답하시오.')
            q['head'] = ('[%d~%d] ' % (i, i + k - 1) if k > 1 else '※ ') + head
        if q.get('table'):
            import newdoc
            try:
                q['table'] = newdoc.check_table(fix_table(q['table'], fix), where, base)
            except newdoc.SpecError as e:
                raise O.ObjectError(str(e))
        if q.get('space') is not None:
            if isinstance(q['space'], bool) or not isinstance(q['space'], (int, float)) or not 10 <= q['space'] <= 200:
                raise O.ObjectError('%s: space 는 풀이를 쓸 빈 상자의 높이(mm, 10~200)입니다.' % where)
            q['essay'] = True
        if q.get('chart'):
            q['chart'] = O.check_chart(q['chart'], where)
            q['chart'].setdefault('limit', None)
            objects.append(q['chart'])
            q['chart_at'] = '\u27e6chart:%d\u27e7' % (len(objects) - 1)
        if q.get('img') and not spec['roles'].get('picture'):
            path = q['img'] if os.path.isabs(q['img']) else os.path.join(base, q['img'])
            O.read_picture(path)
            objects.append({'file': path, 'width': q.get('img_width', 55)})
            q['img_at'] = '\u27e6image:%d\u27e7' % (len(objects) - 1)
    if any(p is not None for p in pts):
        lack = [str(i + 1) for i, p in enumerate(pts) if p is None]
        if lack:
            raise O.ObjectError('배점이 있는 문항과 없는 문항이 섞였습니다. %s번 문항에 points 를 적습니다.' % ', '.join(lack))
        n = sum(pts)
        if spec.get('total') is not None and abs(n - spec['total']) > 1e-9:
            raise O.ObjectError('배점을 모두 더하면 %g점인데 %g점이 되어야 합니다. 문항별 배점: %s.' % (n, spec['total'], ', '.join('%d번 %g' % (i + 1, p) for i, p in enumerate(pts))))
        return n, changed, objects
    return None, changed, objects


def fix_table(t, fix):
    return dict((k, [fix(r) for r in v] if k in ('rows', 'head') and isinstance(v, list) else v) for k, v in t.items()) if isinstance(t, dict) else t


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

    one = pick_columns(spec) == 1

    def words(text, name, title=None):
        """글 상자 하나 (지문, 보기). title 은 가운데에 놓는 첫 줄."""
        R_box = R.get('box')
        ops.append({'op': 'table', 'after': anchor, 'rows': 1, 'cols': 1, 'like': R_box if isinstance(R_box, str) and '.t' in R_box else 'basic', 'head': 0,
                    'cells': [[(title + '\n' if title else '') + text]], 'as': name})
        ops.append({'op': 'align', 'at': name + '.t0', 'align': 'justify' if one else 'left'})        # 양쪽 맞춤은 좁은 단에서 낱말 사이가 벌어진다
        ops.append({'op': 'shape', 'at': name + '.t0', 'size': spec.get('text_size', 12 if one else 11.5), 'line': 160, 'force': True})
        ops.append({'op': 'shape', 'at': name, 'before': 3, 'after': 5, 'force': True})
        if title:
            ops.append({'op': 'align', 'at': name + '.t0.r0.c0.p0', 'align': 'center'})
        block.append(name)

    def thing(token, name):
        """차트나 그림 한 문단 (만든 뒤에 objects.embed 가 개체로 바꾼다)."""
        ops.append({'op': 'clone', 'at': R.get('gap', R['ask']), 'after': anchor, 'text': token, 'as': name})
        ops.append({'op': 'shape', 'at': name, 'line': 110, 'before': 4, 'after': 4, 'force': True})
        ops.append({'op': 'align', 'at': name, 'align': 'center'})
        block.append(name)

    for n, q in enumerate(spec['questions'], 1):
        del block[:]
        box_table = isinstance(R.get('box'), str) and '.t' in R.get('box', '')
        if q.get('head'):
            put('head', q['head'])
            if q.get('text') and not q.get('talk'):
                words(q['text'], '지문글%d' % n, q.get('text_title'))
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
        tail = re.search(r' (\[\d+(?:\.\d+)?점\])$', ask)
        if tail and line:                                   # [20점] 이 줄 끝에서 갈라지면 통째로 다음 줄로
            before = last_line(ask[:tail.start()] + ' ', line)
            if before <= line < before + width(tail.group(1)) + 0.3:
                ask = ask[:tail.start()] + '\n' + tail.group(1)
        if q.get('opts'):
            sep = '\n\t' if line and last_line(ask.split('\n')[-1], line) + answer_w > line else '\t'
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
        if q.get('view'):
            v = q['view']
            words('\n'.join(v) if isinstance(v, list) else v, '보기상자%d' % n, '<보 기>')
        if q.get('table'):
            table_ops(q['table'], '표%d' % n, anchor, ops)
            block.append('표%d' % n)
        if q.get('chart_at'):
            thing(q['chart_at'], '차트%d' % n)
        if q.get('img_at'):
            thing(q['img_at'], '그림%d' % n)
        elif q.get('img'):
            pic = R['picture']
            if isinstance(pic, dict):
                ops.append({'op': 'import', 'source': pic['source'], 'from': pic['at'], 'to': pic['at'], 'after': anchor, 'as': '그림%d' % n})
                block.append('그림%d' % n)
            else:
                put('picture', name='그림%d' % n)
            ops.append({'op': 'image', 'at': '그림%d' % n, 'file': q['img'], 'width': q.get('img_width', 55)})
        marked = ['①②③④⑤⑥⑦⑧⑨⑩'[k] + ' ' + o for k, o in enumerate(q.get('opts', []))]
        if marked and spec.get('base') == '공통' and line:         # 짧은 보기는 한 줄에 (들어갈 때만)
            for gap in ('   ', '  '):
                if width(MATH.sub('나', gap.join(marked))) <= line * spec.get('_option', 1) * 0.98:
                    marked = [gap.join(marked)]
                    break
        for o in marked:
            put('option', o, keep_number=True)
        if q.get('short'):
            put('short', '(                    )')
        if q.get('space'):                                  # 풀이를 쓸 빈 상자 (높이 mm)
            ops.append({'op': 'table', 'after': anchor, 'rows': 1, 'cols': 1, 'like': 'basic', 'head': 0,
                        'cells': [['\n' * max(0, int(round(q['space'] / 6.8)) - 1)]], 'as': '풀이상자%d' % n})
            ops.append({'op': 'shape', 'at': '풀이상자%d.t0' % n, 'size': 12, 'line': 160, 'force': True})
            ops.append({'op': 'shape', 'at': '풀이상자%d' % n, 'before': 4, 'after': 4, 'force': True})
            block.append('풀이상자%d' % n)
        elif q.get('essay'):
            put('essay', name='서술칸%d' % n)
            if q.get('lines') and R.get('essay'):
                rows = spec.get('essay_rows', 1)
                ops.append({'op': 'fill', 'from': '서술칸%d.t0.r0' % n, 'to': '서술칸%d.t0.r%d' % (n, rows - 1), 'rows': [['']] * int(q['lines'])})
        # 한 문항이 두 쪽에 갈라지지 않게: 마지막 문단만 빼고 '다음 문단과 함께' (서술형 칸은 표라 따로 둔다)
        if len(block) > 1:
            ops.append({'op': 'keep', 'at': block[:-1], 'with_next': True, 'lines': True})
        del block[:]
        for _ in range(q.get('gaps', spec.get('gaps', 2)) if n < len(spec['questions']) else 0):   # 마지막 문항 뒤의 빈 줄은 빈 쪽을 만들 수 있다
            put('gap')
            if spec.get('_tight'):
                ops.append({'op': 'shape', 'at': ops[-1]['as'], 'line': 100, 'force': True})
    if spec.get('credits'):
        put('option', spec['credits'])
    a, b = spec['body']
    ops.append({'op': 'delete', 'from': a, 'to': b})
    ops += spec.get('cleanup', [])
    return ops


def table_ops(t, name, anchor, ops):
    """newdoc.check_table 을 거친 표를 편집 명령으로: 표를 놓고 글자를 넣고 칸을 합친다."""
    cells = [[None] * t['ncols'] for _ in t['grid']]
    merges = []
    for r, row in enumerate(t['grid']):
        for c, v in row:
            cells[r][c] = v['text']
            if v['cols'] > 1 or v['rows'] > 1:
                merges.append({'op': 'merge', 'from': '%s.t0.r%d.c%d' % (name, r, c), 'to': '%s.t0.r%d.c%d' % (name, r + v['rows'] - 1, c + v['cols'] - 1)})
    op = {'op': 'table', 'after': anchor, 'rows': len(cells), 'cols': t['ncols'], 'like': 'basic', 'head': t['nhead'], 'cells': cells, 'as': name}
    if t.get('widths'):
        op['widths'] = t['widths']
    ops.append(op)
    ops.append({'op': 'align', 'at': name + '.t0', 'align': 'center'})
    ops += merges


def key_doc(spec, total):
    """정답표 원고 (newdoc 원고): 정답과 해설 표, 평가 내용을 적었으면 이원목적분류표."""
    qs = spec['questions']
    num = lambda v: '%g' % v if isinstance(v, (int, float)) else str(v or '')
    say = lambda v: ', '.join(map(str, v)) if isinstance(v, list) else str(v if v is not None else '')
    cols = [('번호', 1.4, 'center', lambda i, q: str(i)), ('성취기준', 2.6, 'center', lambda i, q: q.get('std', '')),
            ('유형', 1.8, 'center', lambda i, q: q.get('kind', '')), ('배점', 1.3, 'center', lambda i, q: num(q.get('points'))),
            ('정답 (서술형은 예시 답)' if any(q.get('essay') for q in qs) else '정답', 5 if any(q.get('why') for q in qs) else 9, None, lambda i, q: say(q.get('ans'))),
            ('해설', 8, 'left', lambda i, q: say(q.get('why')))]
    cols = [c for c in cols if c[0] == '번호' or c[0].startswith('정답') or any(c[3](1, q) for q in qs)]
    long = any(len(say(q.get('ans'))) > 14 for q in qs)
    title = ' '.join(x for x in ('%s학년' % spec['grade'] if str(spec.get('grade') or '').strip() else '', spec.get('subject', ''), spec.get('unit', ''), '정답과 해설' if len(cols) > 2 and cols[-1][0] == '해설' else '정답') if x)
    body = [{'p': title.replace('\n', ' '), 'size': 16, 'bold': True, 'align': 'center', 'font': '돋움'}]
    if spec.get('school'):
        body.append({'p': spec['school'], 'align': 'right'})
    body.append({'table': {'head': [c[0] for c in cols], 'rows': [[c[3](i, q) for c in cols] for i, q in enumerate(qs, 1)],
                           'widths': [c[1] for c in cols], 'align': [c[2] or ('left' if long else 'center') for c in cols]}})
    if any(q.get('goal') or q.get('level') for q in qs):
        levels = spec.get('levels') or ['지식', '이해', '적용']
        hards = ['상', '중', '하']
        for i, q in enumerate(qs, 1):
            if q.get('level') not in levels or q.get('hard') not in hards or not q.get('goal'):
                raise O.ObjectError('%d번 문항: 이원목적분류표에는 문항마다 goal(평가 내용), level(%s 가운데 하나), hard(상·중·하 가운데 하나)가 있어야 합니다.' % (i, '·'.join(levels)))
        tall = lambda t: {'text': t, 'rows': 2}
        heads = [[tall('번호'), tall('평가 내용'), {'text': '행동 영역', 'cols': len(levels)}, {'text': '난이도', 'cols': 3}]
                 + ([tall('배점')] if total is not None else []) + [tall('정답')], levels + hards]
        rows = [[str(i), q['goal']] + ['○' if q['level'] == v else '' for v in levels] + ['○' if q['hard'] == v else '' for v in hards]
                + ([num(q['points'])] if total is not None else []) + [{'text': say(q.get('ans')) if len(O.plain(say(q.get('ans')))) <= 12 else '정답표 참조', 'align': 'center'}] for i, q in enumerate(qs, 1)]
        count = lambda k, names: [str(sum(1 for q in qs if q[k] == v)) for v in names]
        rows.append([{'text': t, 'bold': True, 'shade': '#F2F2F2'} if not isinstance(t, dict) else t for t in
                     [{'text': '합계', 'cols': 2, 'bold': True, 'shade': '#F2F2F2'}] + count('level', levels) + count('hard', hards) + ([num(total)] if total is not None else []) + ['%d문항' % len(qs)]])
        body += [{'gap': 8}, {'p': '이원목적분류표', 'size': 14, 'bold': True, 'align': 'center', 'font': '돋움'},
                 {'table': {'head': heads, 'rows': rows, 'widths': [1.5, 7] + [1.6] * len(levels) + [1.0] * 3 + ([1.6] if total is not None else []) + [3.2],
                            'align': ['center', 'left'] + ['center'] * (len(levels) + 4 + (total is not None))}}]
    return {'preset': '자유', 'title': title.replace('\n', ' '), 'body': body}


ASSET = os.path.join(os.path.dirname(HERE), 'assets', '평가지')


def apply_common(spec):
    """스킬에 든 공통 평가지 양식을 쓴다. 머리 띠는 subject·unit·school·grade·class 로 채운다."""
    with open(os.path.join(ASSET, '평가지_양식.json'), encoding='utf-8') as f:
        common = json.load(f)
    spec['template'] = os.path.join(ASSET, '평가지_양식.hwpx')
    for k in ('roles', 'body', 'cleanup', 'span'):
        spec.setdefault(k, common[k])
    spec['roles'] = {k: v for k, v in spec['roles'].items() if k != 'picture'}      # 그림은 새로 만들어 넣는다
    spec.setdefault('essay_rows', 4)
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
    spec = O.load_json(H.read_text_arg(a.spec))
    tell_gaps = 'gaps' in spec
    if spec.get('base') == '공통':
        apply_common(spec)
    try:
        total, changed, objects = prepare(spec, base)
    except O.ObjectError as e:
        sys.exit('문항을 쓸 수 없습니다. %s' % e)
    template = os.path.join(base, spec['template'])
    doc = H.Document(template)
    line = None
    roles = spec['roles']
    try:
        model = doc.find(roles.get('ask_blank') or roles['ask'])
        line = measure_line(doc, H.attr(model.open, 'paraPrIDRef')) or estimate_line(doc, model)
        here, there = estimate_line(doc, model), estimate_line(doc, doc.find(roles['option']))      # 보기는 발문과 자간·글자 크기가 다르다
        spec['_option'] = there / here if here and there else 1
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
    import layout

    def make(out):
        ops = build_ops(spec, line, cols)
        tmp = os.path.join(base, '.%s.ops.json' % os.path.splitext(os.path.basename(out))[0])
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'source': spec['template'], 'ops': ops}, f, ensure_ascii=False, indent=1)
        r = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'edit_hwpx.py'), tmp, '-o', os.path.abspath(out)],
                           capture_output=True, text=True, encoding='utf-8')
        if r.returncode:
            sys.exit((r.stdout + r.stderr).strip()[-800:])
        os.remove(tmp)
        room = None
        if objects:                                         # 그림과 차트는 단 너비를 넘지 않게
            import tablelib as T
            made = H.Document(out)
            room = T.column_width(made) - 600
            for ob in objects:
                ob.update(limit=room, tall=20000, pt=9)
        made = H.Document(out)                              # 양식에 남아 있던 줄 자리 기록은 새 문항과 맞지 않는다
        for sec in made.sections:
            for p in (q for top in sec.paras for q in H.walk_paras(top)):
                p.parts = [H.LINESEG_RE.sub('', x) if isinstance(x, str) else x for x in p.parts]
        made.save(out)
        O.embed(os.path.abspath(out), objects)
        est = layout.estimate(H.Document(out))
        return sum(e['pages'] for e in est), est[-1]['last_fill']
    pages, fill = make(a.out)
    tight = False
    if spec.get('base') == '공통' and pages > 1 and not tell_gaps:      # 문항 사이를 한 줄로 좁혀 쪽이 줄면 그렇게 낸다
        trial = a.out + '.좁힘.hwpx'
        try:
            for spec['gaps'], spec['_tight'] in ((1, False), (1, True)):
                now, filled = make(trial)
                if now < pages:
                    os.replace(trial, a.out)
                    pages, fill, tight = now, filled, True
                    break
        finally:
            if os.path.exists(trial):
                os.remove(trial)
    print('만듦:', a.out)
    H.tell_private_spec(a.spec, a.out)
    if a.key:
        import newdoc
        try:
            newdoc.build(key_doc(spec, total), a.key, base=base)
        except (newdoc.SpecError, O.ObjectError) as e:
            sys.exit('정답표를 만들지 못했습니다. %s' % e)
        print('만듦:', a.key)
    print('쪽 수(어림): %d쪽, 마지막 쪽이 %d%% 참%s' % (pages, round(fill * 100), ' (문항 사이를 좁혀 쪽을 줄임)' if tight else ''))
    if total is not None:
        print('배점 합계: %g점 (%d문항)' % (total, len(spec['questions'])))
    if changed:
        print('빗금 분수 %d개를 위아래 분수(한글 수식)로 바꿨습니다. 그대로 두려면 "math": false.' % changed)
    print('단 수:', cols or have, '(양식은 %d단)' % have if cols else '(양식 그대로)')
    print('발문 한 줄 폭(양식에서 잰 값):', round(line, 1) if line else '잴 수 없음 (답 칸 줄바꿈 판정 안 함)')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""편집 명령(JSON)으로 HWPX 문서를 고쳐 새 파일로 저장한다. 원본은 바꾸지 않는다.

사용법:
  python3 edit_hwpx.py 명령.json -o 결과.hwpx [--source 견본.hwpx] [--facts 사실.json]

명령.json:
  {"source": "견본.hwpx",
   "facts": {"행사일": "2027-04-21"},
   "ops": [
     {"op": "set",    "at": "p20.t0.r1.c0", "text": "새 제목"},
     {"op": "set",    "at": "p31", "runs": {"3": "일시", "4": ": {{행사일|dateday}}"}},
     {"op": "clone",  "at": "p31", "text": "같은 모양의 새 문단"},
     {"op": "clone",  "at": "p36.t0.r2", "cells": ["가", "나", "다"]},
     {"op": "delete", "from": "p1", "to": "p19"}
   ]}

주소는 read_hwpx.py 가 보여주는 원본 기준 주소다. 자세한 규칙은 references/ops.md.
결과 요약과, 손대지 않아 원본 글자가 그대로 남은 곳의 목록을 출력한다.
"""
import argparse
import collections
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H
import tablelib as T
from facts import Facts, FactError, load_facts

# 손대지 않은 글자 가운데 숫자가 든 것은 이전 문서의 날짜·인원·금액·연락처일 가능성이 높다
STALE = re.compile(r'\d|[\w.]+@[\w.]+')


class Editor:
    def __init__(self, doc, facts):
        self.doc, self.facts = doc, facts
        self.kept_seal, self.restyled = [], []
        self.cloned, self.renumbered = [], []
        self._runs = None                # 고치기 전 본문의 (글자 모양, 글자 수, 문단 글자 수)
        self.made_tables = []
        self.objects = []                # 저장한 뒤 넣을 차트·그림
        self.count = {'set': 0, 'replace': 0, 'check': 0, 'pick': 0, 'sort': 0, 'align': 0, 'shape': 0, 'page': 0, 'fit': 0, 'import': 0, 'image': 0, 'chart': 0, 'columns': 0, 'tabstop': 0, 'mark': 0, 'merge': 0, 'split': 0, 'table': 0, 'clone': 0, 'fill': 0, 'keep': 0, 'delete': 0}

    def val(self, v):
        return self.facts.resolve(v)

    # ---------------------------------------------------------------- set
    def apply_content(self, node, op, where):
        keys = [k for k in ('text', 'runs', 'cells') if k in op]
        if not keys:
            return False
        if isinstance(node, H.Para):
            if 'cells' in op:
                raise H.EditError('%s: cells 는 표의 행에 씁니다. 문단에는 text 나 runs 를 씁니다.' % where)
            old = node.text()
            if not looks_guide(old):             # 한 칸이 여러 줄인 보기("- 협의회비" / "0000원×0명")는 칸 전체로 본다
                cell = next((c for _, _, c in self.doc.cells() if any(q is node for q in H.flatten(c.paras))), None)
                if cell is not None and SAMPLE_VALUE.search(cell.text()):
                    old = cell.text()
            if 'runs' in op:
                node.set_runs({int(k): self.val(v) for k, v in op['runs'].items()})
                if not op.get('keep_style') and any(str(self.val(v) or '').strip() for v in op['runs'].values()) and looks_guide(old):
                    self.unguide_para(node)
            if 'text' in op:
                if 'runs' in op:
                    raise H.EditError('%s: text 와 runs 는 함께 쓸 수 없습니다.' % where)
                text = self.val(op['text'])
                for q, line in self.split_items(node, text):
                    was = q.text()
                    q.set_text(line)
                    if str(line or '').strip() and not op.get('keep_style'):
                        self.unsqueeze(q, was)
                    if not op.get('keep_style') and str(line or '').strip() and looks_guide(old):
                        self.unguide_para(q)
        elif isinstance(node, H.ParaHolder):
            if 'text' not in op:
                raise H.EditError('%s: 칸에는 text 를 씁니다. 칸 안의 특정 문단은 주소 끝에 .p0 을 붙여 가리킵니다.' % where)
            self.put_cell(node, self.val(op['text']), op)
        elif isinstance(node, H.Row):
            cells = op.get('cells')
            if cells is None:
                raise H.EditError('%s: 행에는 cells 를 씁니다.' % where)
            live = H.flatten(node.cells)        # 열을 넣고 빼거나 병합한 뒤에는 지금 보이는 칸
            if len(cells) != len(live):
                raise H.EditError('%s: 이 행의 칸은 %d개인데 cells 는 %d개입니다. 바꾸지 않을 칸은 null 로 둡니다.'
                                  % (where, len(live), len(cells)))
            for c, v in zip(live, cells):
                if v is not None:
                    self.put_cell(c, self.val(v), op)
        else:
            raise H.EditError('%s: 표 전체나 구역에는 글자를 넣을 수 없습니다. 칸이나 문단을 가리키세요.' % where)
        return True

    def unsqueeze(self, para, old):
        """한 줄에 넣으려고 자간을 심하게 좁힌 글(-8% 아래)에 더 짧은 글을 넣었으면, 같은 문단의 덜 좁힌 자간으로 되돌린다."""
        if len(para.text().strip()) >= len(old.strip()):
            return
        header = self.doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')

        def gap(i):
            m = re.search(r'<hh:charPr\b[^>]*?\sid="%s"[^>]*>.*?</hh:charPr>' % i, header, re.S)
            m = m and re.search(r'<hh:spacing\b[^>]*?hangul="(-?\d+)"', m.group(0))
            return int(m.group(1)) if m else 0
        ids = set(re.findall(r'<hp:run charPrIDRef="(\d+)"', para.own()))
        mild = max([gap(i) for i in ids if gap(i) <= 0] or [0])
        if mild < -15:                                   # 줄 전체가 눌려 있으면 -5 로. 제목처럼 조금 좁힌 것은 그 학교가 정한 모양이라 둔다
            mild = -5
        new = {i: T.char_with_shape(self.doc, i, spacing=(False, mild)) for i in ids if gap(i) < -8 and gap(i) < mild}
        if new:
            para.parts = [re.sub(r'(<hp:run charPrIDRef=")(\d+)(")', lambda m: m.group(1) + new.get(m.group(2), m.group(2)) + m.group(3), x)
                          if isinstance(x, str) else x for x in para.parts]

    def close_gaps(self, ops):
        """내용을 크게 지운 상자는 지운 만큼 높이를 줄인다 (한글은 저장된 칸 높이를 지켜 큰 빈자리가 남는다). fit 이 있으면 거기서 한다."""
        cut = [o for o in ops if isinstance(o, dict) and o.get('op') == 'delete' and re.search(r'\.c\d+\.p\d+', str(o.get('at') or o.get('from') or ''))]
        if cut and getattr(self, 'needs', None) and not any(isinstance(o, dict) and o.get('op') == 'fit' for o in ops):
            self.closed = T.shrink_cells(self.doc, self.needs, least=4000)

    def split_items(self, para, text):
        """본문 문단에 글머리표로 시작하는 줄을 여럿 넣으면 줄마다 문단을 하나씩 만든다: [(문단, 글)].
        한 문단 안에서 줄만 바꾸면 둘째 줄부터 내어쓰기 자리로 밀려 글머리표가 어긋난다."""
        lines = [x for x in str(text or '').split('\n') if x.strip()]
        if len(lines) < 2 or not all(H.ITEM.match(x) for x in lines):
            return [(para, text)]
        if para.tables or re.search(r'<hp:(?:lineBreak|header|footer|pic|container|rect|equation|chart|fieldBegin|bookmark|footNote|endNote|insertBegin|deleteBegin)\b', para.own()):
            return [(para, text)]
        out = [(para, lines[0])]
        for line in lines[1:]:
            c = H.clone_node(para)
            c.open = re.sub(r'\b(pageBreak|columnBreak)="1"', r'\1="0"', c.open)
            out.append((c, line))
        for (a, _), (b, _) in zip(out, out[1:]):
            a.after.insert(0, b)
        return out

    SEAL = re.compile(r'\((?:인|서명|직인|서명또는인|인또는서명|서명또는날인|印)\)')

    def guide_styles(self):
        """안내 문구에 쓰인 것으로 볼 글자 모양 번호: 검정이 아닌 색이거나 기울임."""
        if not hasattr(self, '_guide'):
            self._guide = set()
            header = self.doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
            for m in re.finditer(r'<hh:charPr\b[^>]*\bid="(\d+)"[^>]*>(.*?)</hh:charPr>', header, re.S):
                color = re.search(r'\btextColor="([^"]*)"', m.group(0))
                dark = color is None or color.group(1).upper() in ('#000000', 'NONE', '#000000FF')
                if not dark or '<hh:italic' in m.group(2):
                    self._guide.add(m.group(1))
        return self._guide

    def put_cell(self, cell, text, op):
        """칸에 글자를 넣는다. 서명 표시 (인) 은 남기고, 안내 문구의 색·기울임 글자 모양은 물려받지 않는다."""
        old = cell.text()
        text = '' if text is None else str(text)
        mark = self.SEAL.fullmatch(H.squash(old))
        if mark and text.strip() and not self.SEAL.search(H.squash(text)):
            text = text.rstrip() + ' ' + old.strip()
            self.kept_seal.append(cell.addr)
        cell.set_text(text)
        if op.get('keep_style') or not text.strip() or not H.squash(old) or not isinstance(cell, H.Cell):
            return
        guide = self.guide_styles()
        if not guide:
            return
        paras = H.flatten(cell.paras)
        ids = set(i for p in paras for part in p.parts if isinstance(part, str) for i in re.findall(r'<hp:run charPrIDRef="(\d+)"', part))
        if not ids or not ids <= guide:
            return                                   # 안내 문구 모양으로만 된 칸이 아니다
        plain = self.plain_style(cell, guide)
        if plain is None:
            return
        for p in paras:
            p.parts = [re.sub(r'(<hp:run charPrIDRef=")(\d+)(")', lambda m: m.group(1) + plain + m.group(3), part)
                       if isinstance(part, str) else part for part in p.parts]
        self.restyled.append(cell.addr)

    def unguide_para(self, para):
        """본문 문단이 안내 문구(청색·기울임) 모양뿐이었으면, 문서 본문에서 크기가 가장 가까운 보통 글자 모양으로 바꾼다.
        양식의 빈 줄은 안내 문구 모양으로 남아 있는 일이 많아, 그대로 쓰면 채운 글이 파랗게 나온다."""
        guide = self.guide_styles()
        parts = [x for x in para.parts if isinstance(x, str)]
        ids = set(i for x in parts for i in re.findall(r'<hp:run charPrIDRef="(\d+)"', x))
        if not guide or not ids or not ids <= guide:
            return
        cell = next((c for _, _, c in self.doc.cells() if any(q is para for q in H.flatten(c.paras))), None)
        plain = (self.plain_style(cell, guide) if cell is not None else None) or self.body_style(guide)
        if plain is None:
            return
        para.parts = [re.sub(r'(<hp:run charPrIDRef=")(\d+)(")', lambda m: m.group(1) + plain + m.group(3), x)
                      if isinstance(x, str) else x for x in para.parts]
        if not (para.addr or '').endswith('+'):          # 줄을 나누며 만든 문단은 원래 문단 주소 하나로 알린다
            self.restyled.append(para.addr or '문단')

    def note_runs(self):
        """고치기 전 본문에 쓰인 글자 모양을 적어 둔다 (안내 문구를 지우거나 바꾼 뒤에는 원래 크기를 알 수 없다)."""
        self._runs = []
        for sec in self.doc.sections:
            for p in sec.paras:
                own, whole = p.own(), len(p.text().strip())
                for m in re.finditer(r'<hp:run charPrIDRef="(\d+)"[^>]*?(?:/>|>(.*?)</hp:run>)', own, re.S):
                    words = ''.join(re.findall(r'<hp:t\b[^>]*>(.*?)</hp:t>', m.group(2) or '', re.S))
                    self._runs.append((m.group(1), len(re.sub(r'<[^>]+>', '', words).strip()), whole))

    def body_style(self, guide):
        """본문 글에 쓸 보통 글자 모양 번호. 크기는 글이 가장 많은 크기를 따르고, 그 크기의 보통 모양이 없으면 만든다."""
        if self._runs is None:
            self.note_runs()
        header = self.doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
        height, bold = {}, set()
        for m in re.finditer(r'<hh:charPr\b([^>]*)>(.*?)</hh:charPr>', header, re.S):
            i, h = re.search(r'\sid="(\d+)"', m.group(1)), re.search(r'\sheight="(\d+)"', m.group(1))
            if i:
                height[i.group(1)] = int(h.group(1)) if h else 1000
                if '<hh:bold' in m.group(2):
                    bold.add(i.group(1))
        written, seen = collections.Counter(), collections.Counter()
        size, lines, every = collections.Counter(), 0, collections.Counter()
        for i, n, whole in self._runs or []:
            every[height.get(i, 1000)] += n
            if i in guide:
                continue
            seen[i] += 1
            if n:
                written[i] += n
                size[height.get(i, 1000)] += n
                lines += whole >= 15
        if not seen:
            return None
        # 글이 거의 안내 문구뿐인 빈 양식에서는 제목 한 줄이 '가장 많이 쓴 글'이 되어 버린다. 그때는 안내 문구까지 세어 크기를 정한다.
        # 본문이 넉넉하면 안내 문구의 크기는 보지 않는다 (안내용이라 작게 쓰는 일이 많다).
        size = size if lines >= 3 and sum(size.values()) * 2 >= sum(every.values()) else every
        if not +size:
            return None
        want = max(size, key=lambda h: (size[h], -h))
        rank = lambda i: (i in bold, -written[i], -seen[i], int(i))
        same = [i for i in seen if height.get(i, 1000) == want and i not in bold]
        if same:
            return min(same, key=rank)
        near = min(seen, key=lambda i: (i in bold, abs(height.get(i, 1000) - want), -written[i]))
        return T.char_with_shape(self.doc, near, size=(False, want / 100.0), force=True)

    def plain_style(self, cell, guide):
        """같은 표에서 값이 들어갈 칸이 쓰는 보통 글자 모양: 빈 칸들의 것을 먼저 보고, 없으면 표에서 가장 흔한 것."""
        for t, r, c in self.doc.cells():
            if c is cell:
                table = t
                break
        else:
            return None
        blank, every = collections.Counter(), collections.Counter()
        for r in table.rows:
            for c in r.cells:
                if c is cell or r.deleted:
                    continue
                for p in H.flatten(c.paras):
                    for part in p.parts:
                        if isinstance(part, str):
                            for i in re.findall(r'<hp:run charPrIDRef="(\d+)"', part):
                                if i not in guide:
                                    every[i] += 1
                                    if not H.squash(c.text()):
                                        blank[i] += 1
        pick = blank or every
        return pick.most_common(1)[0][0] if pick else None

    def target(self, op):
        if 'near' in op:
            return self.doc.find_label(op['near'], op.get('side', 'right'))
        return self.doc.find(op['at'])

    def op_set(self, op, where):
        node = self.target(op)
        self.check_alive(node, where)
        if not self.apply_content(node, op, where):
            raise H.EditError('%s: set 에는 text, runs, cells 중 하나가 있어야 합니다.' % where)

    # ---------------------------------------------------------------- clone
    def op_clone(self, op, where):
        src = self.doc.find(op['at'])
        if isinstance(src, T.Column):
            return self.clone_col(src, op, where)
        if not isinstance(src, (H.Para, H.Row)):
            raise H.EditError('%s: 복제는 문단, 표의 행(r), 표의 열(k)만 됩니다. 표를 통째로 복제하려면 그 표가 든 문단을 복제하세요.' % where)
        name = op.get('as')
        if name is not None:
            self.check_name(name, where)
        srcs = [src]
        if 'to' in op:
            if not isinstance(src, H.Row):
                raise H.EditError('%s: to 는 행 묶음을 복제할 때만 씁니다 (from 은 at).' % where)
            last = self.doc.find(op['to'])
            table = self.doc.owner.get(id(src))
            if not isinstance(last, H.Row) or self.doc.owner.get(id(last)) is not table:
                raise H.EditError('%s: at 과 to 는 같은 표의 행이어야 합니다.' % where)
            L = T.Layout(table, where)
            i0, i1 = sorted((L.index(src), L.index(last)))
            srcs = L.rows[i0:i1 + 1]
        before = 'before' in op
        anchor = self.doc.find(op['before'] if before else op.get('after', op.get('to', op['at'])))
        if type(anchor) is not type(src):
            raise H.EditError('%s: 문단은 문단 옆에, 행은 행 옆에만 넣을 수 있습니다.' % where)
        news = [H.clone_node(x, name if k == 0 else None) for k, x in enumerate(srcs)]
        if isinstance(src, H.Row):
            table = self.doc.owner[id(src)]
            if self.doc.owner.get(id(anchor)) is not table:
                raise H.EditError('%s: 행은 같은 표 안에만 넣을 수 있습니다.' % where)
            for n in news:
                self.doc.owner[id(n)] = table
            T.insert_rows(table, news, anchor, before, where, srcs=srcs)
        else:
            # 같은 자리에 여러 번 넣으면 넣은 순서대로 놓인다.
            (anchor.before if before else anchor.after).append(news[0])
            if not op.get('keep_number'):       # 번호를 직접 정한 복제(시험지 선택지 등)는 앞 번호에 이어 올리지 않는다
                self.cloned.append(news[0])
        if name:
            self.doc.names[name] = news[0]
        if 'rows' in op:
            if len(op['rows']) != len(news):
                raise H.EditError('%s: 복제한 행은 %d개인데 rows 는 %d개입니다.' % (where, len(news), len(op['rows'])))
            for n, cells in zip(news, op['rows']):
                self.apply_content(n, {'cells': cells}, where)
        else:
            self.apply_content(news[0], op, where)

    def renumber_clones(self):
        """복제한 문단이 ①·❶·기호 글꼴 번호로 시작하면, 앞 같은 모양 문단의 번호 다음 것으로 올린다 (③ 다음 복제가 ③ 으로 남지 않게)."""
        if not self.cloned:
            return
        mine = {id(c) for c in self.cloned}
        def lead(p):
            t = p.text().lstrip()
            return t[:1] if t and glyph_family(t[0]) else ''
        def ppr(p):
            m = re.search(r'paraPrIDRef="(\d+)"', p.own())
            return m.group(1) if m else None
        for sec in self.doc.sections:
            seen = []
            for p in H.flatten(sec.paras):
                if not isinstance(p, H.Para):
                    continue
                g = lead(p)
                if g and id(p) in mine:
                    prev = next((q for q in reversed(seen) if ppr(q) == ppr(p) and glyph_family(lead(q)) == glyph_family(g)), None)
                    if prev is not None and ord(g) <= ord(lead(prev)):
                        ng = chr(ord(lead(prev)) + 1)
                        if glyph_family(ng) == glyph_family(g):
                            for i, x in enumerate(p.parts):
                                if isinstance(x, str) and re.search(r'<hp:t>[^<]*' + re.escape(g), x):
                                    p.parts[i] = re.sub(r'(<hp:t>[^<]*?)' + re.escape(g), lambda m: m.group(1) + ng, x, count=1)
                                    p.touched = True
                                    self.renumbered.append(p)
                                    break
                if g:
                    seen.append(p)

    def check_name(self, name, where):
        if not re.fullmatch(r'[A-Za-z가-힣_][\w가-힣]*', name) or re.fullmatch(r'[sptxrck]\d+', name):
            raise H.EditError('%s: as 의 이름 %r 은 쓸 수 없습니다. 글자로 시작하고 주소 조각(p3 등)과 겹치지 않게 짓습니다.' % (where, name))
        if name in self.doc.names:
            raise H.EditError('%s: 이름 %r 을 이미 썼습니다.' % (where, name))

    def clone_col(self, col, op, where):
        target = col
        before = 'before' in op
        if 'after' in op or 'before' in op:
            target = self.doc.find(op['before'] if before else op['after'])
            if not isinstance(target, T.Column) or target.table is not col.table or target.orig != col.orig:
                raise H.EditError('%s: 열은 복제한 열의 바로 옆(before/after 에 같은 열)에만 넣습니다.' % where)
        table = col.table
        if table.colmap is None:
            table.colmap = list(range(T.Layout(table).ncols))
        name = op.get('as')
        if name is not None:
            self.check_name(name, where)
        T.insert_col(table, col.current(), before=before, texts=op.get('cells'), grow=bool(op.get('grow')), where=where)
        if name:
            self.doc.names[name] = T.insert_col.last

    # ---------------------------------------------------------------- merge / split / table / pick
    def op_merge(self, op, where):
        a, b = self.doc.find(op['from']), self.doc.find(op['to'])
        if not isinstance(a, H.Cell) or not isinstance(b, H.Cell):
            raise H.EditError('%s: merge 의 from 과 to 는 표의 칸 주소입니다 (p3.t0.r1.c0).' % where)
        if a.deleted or b.deleted:
            raise H.EditError('%s: 지운 칸은 병합할 수 없습니다.' % where)
        ta, tb = self.table_of(a), self.table_of(b)
        if ta is None or ta is not tb:
            raise H.EditError('%s: 같은 표의 칸이어야 합니다.' % where)
        T.merge(ta, a, b, where)

    def op_split(self, op, where):
        c = self.doc.find(op['at'])
        if not isinstance(c, H.Cell):
            raise H.EditError('%s: split 의 at 은 표의 칸 주소입니다.' % where)
        t = self.table_of(c)
        if t is None or c.deleted:
            raise H.EditError('%s: 지운 칸이거나 표에서 찾지 못한 칸입니다.' % where)
        if t.colmap is None:
            t.colmap = list(range(T.Layout(t).ncols))
        T.split(t, c, op.get('rows'), op.get('cols'), where)

    def table_of(self, cell):
        t = self.doc.cell_owner.get(id(cell))
        if t is not None:
            return t
        for t, r, c in self.doc.cells():
            if c is cell:
                return t
        for sec in self.doc.sections:
            for top in sec.paras:
                for t in H.walk_tables(top):
                    for r in H.flatten(t.rows):
                        if any(x is cell for x in H.flatten(r.cells)):
                            return t
        return None

    def op_table(self, op, where):
        before = 'before' in op
        if not before and 'after' not in op:
            raise H.EditError('%s: table 에는 넣을 자리 after(또는 before)가 있어야 합니다.' % where)
        anchor = self.doc.find(op['before'] if before else op['after'])
        if not isinstance(anchor, H.Para):
            raise H.EditError('%s: 새 표는 문단 옆에 넣습니다 (after 에 문단 주소).' % where)
        cells = op.get('cells')
        nrows = op.get('rows', len(cells) if cells else None)
        ncols = op.get('cols', max(len(r) for r in cells) if cells else None)
        if not nrows or not ncols:
            raise H.EditError('%s: rows 와 cols (또는 cells) 가 있어야 합니다.' % where)
        like = op.get('like')
        model = None
        if like == 'basic':
            model = 'basic'
        elif like:
            model = self.doc.find(like)
            if not isinstance(model, H.Table):
                raise H.EditError('%s: like 는 표의 주소입니다 (p16.t0) 또는 "basic".' % where)
        name = op.get('as')
        if name is not None:
            self.check_name(name, where)
        para, source = T.build_table(self.doc, anchor, int(nrows), int(ncols), model, op.get('head'), op.get('widths'), where)
        H.label(para, name or (anchor.addr + '+'))
        (anchor.before if before else anchor.after).append(para)
        if name:
            self.doc.names[name] = para
        self.made_tables.append((where, source))
        if cells:
            t = para.tables[0]
            for r, vals in zip(t.rows, cells):
                if len(vals) > len(r.cells):
                    raise H.EditError('%s: 한 행의 글자가 열 수(%d)보다 많습니다.' % (where, len(r.cells)))
                for c, v in zip(r.cells, vals):
                    if v is not None:
                        c.set_text(self.val(v))

    def op_sort(self, op, where):
        """표의 행들을 기준 열로 정렬한다. 칸의 내용만 옮기고 테두리·병합은 제자리에 둔다."""
        a, b = self.doc.find(op['from']), self.doc.find(op['to'])
        if not isinstance(a, H.Row) or not isinstance(b, H.Row):
            raise H.EditError('%s: sort 의 from 과 to 는 표의 행 주소입니다 (p5.t0.r1).' % where)
        table = self.doc.owner.get(id(a))
        if table is None or self.doc.owner.get(id(b)) is not table:
            raise H.EditError('%s: from 과 to 는 같은 표의 행이어야 합니다.' % where)
        by = op.get('by')
        if by is None:
            raise H.EditError('%s: sort 에는 기준 열 by 가 있어야 합니다 (열 번호, 여러 개면 목록).' % where)
        bys = by if isinstance(by, list) else [by]
        desc = op.get('desc', False)
        descs = desc if isinstance(desc, list) else [desc] * len(bys)
        if len(descs) != len(bys) or not all(isinstance(x, int) for x in bys):
            raise H.EditError('%s: by 는 열 번호(정수) 목록이고, desc 는 그와 같은 길이의 목록이거나 true/false 입니다.' % where)
        L = T.Layout(table, where)
        lo, hi = sorted((L.index(a), L.index(b)))
        T.sort_rows(table, L.rows[lo:hi + 1], list(zip(bys, [bool(x) for x in descs])), op.get('renumber'), where)

    def op_align(self, op, where):
        """글자 정렬: 문단·칸·행·열·표 전체의 가로 정렬(align)과 칸의 세로 정렬(valign)."""
        h = op.get('align')
        v = op.get('valign')
        if h is None and v is None:
            raise H.EditError('%s: align 에는 align(왼쪽·가운데·오른쪽·양쪽) 이나 valign(위·가운데·아래) 이 있어야 합니다.' % where)
        if h is not None and str(h).lower() not in T.ALIGN:
            raise H.EditError('%s: align 은 left, center, right, justify, distribute (또는 왼쪽, 가운데, 오른쪽, 양쪽, 배분) 중 하나입니다.' % where)
        if v is not None and str(v).lower() not in T.VALIGN:
            raise H.EditError('%s: valign 은 top, center, bottom (또는 위, 가운데, 아래) 중 하나입니다.' % where)
        h = T.ALIGN[str(h).lower()] if h is not None else None
        v = T.VALIGN[str(v).lower()] if v is not None else None
        node = self.target(op)
        if isinstance(node, H.Para):
            if v:
                raise H.EditError('%s: 세로 정렬(valign)은 표의 칸에만 씁니다.' % where)
            T.align_paras(self.doc, [node], h)
            return
        T.align_cells(self.doc, self.cells_of(node, op, where, 'align'), h, v)

    def cells_of(self, node, op, where, kind):
        """칸·행·열·표 주소가 가리키는 칸들. 열과 표는 head 로 위에서 몇 행을 뺀다."""
        head = int(op.get('head', 0) or 0)
        if isinstance(node, H.Cell):
            cells = [node]
        elif isinstance(node, H.Row):
            cells = H.flatten(node.cells)
        elif isinstance(node, (H.Table, T.Column, T.NewColumn)):
            table = node if isinstance(node, H.Table) else node.table
            L = T.Layout(table, where)
            if isinstance(node, H.Table):
                cells = [c for c in L.cells if L.pos[id(c)][0] >= head]
            else:
                j = node.current() if isinstance(node, T.Column) else None
                pick = node.cells if isinstance(node, T.NewColumn) else [
                    c for c in L.cells if L.span(c)[1] == j and L.span(c)[3] == j]
                cells = [c for c in pick if id(c) in L.pos and L.pos[id(c)][0] >= head]
        else:
            raise H.EditError('%s: %s 은 문단, 칸, 행, 열(k), 표(t) 에 씁니다.' % (where, kind))
        if not cells:
            raise H.EditError('%s: 바꿀 칸이 없습니다.' % where)
        return cells

    def op_shape(self, op, where):
        """모양: 문단·칸·행·열·표의 글자 크기(size)·자간(spacing)·장평(ratio)·줄 간격(line)·문단 위아래 간격(before, after), 칸 안 여백(pad)."""
        want = {k: T.shape_value(k, op[k]) for k in ('size', 'spacing', 'ratio', 'line', 'before', 'after') if op.get(k) is not None}
        pad = T.side_values(op['pad'], ('top', 'bottom', 'left', 'right'), 'pad(칸 안 여백)', 50) if op.get('pad') is not None else None
        if not want and not pad:
            raise H.EditError('%s: shape 에는 size(글자 크기 pt), spacing(자간 %%), ratio(장평 %%), line(줄 간격 %%), before·after(문단 위·아래 간격 pt), pad(칸 안 여백 mm) 가운데 하나는 있어야 합니다.' % where)
        force = bool(op.get('force'))
        targets = op['at'] if isinstance(op.get('at'), list) else [None]
        paras = []
        for a in targets:
            node = self.target(op) if a is None else self.doc.find(a)
            if isinstance(node, H.Para):
                if pad:
                    raise H.EditError('%s: 칸 안 여백(pad)은 표, 행, 열, 칸에만 씁니다.' % where)
                paras.append(node)
                continue
            cells = self.cells_of(node, op, where, 'shape')
            for c in cells:
                paras.extend(H.flatten(c.paras))
            if pad:
                T.pad_cells(self.table_of(cells[0]), cells, pad, whole=isinstance(node, H.Table) and not int(op.get('head', 0) or 0), force=force)
        if want:
            T.shape_paras(self.doc, paras, force=force, **want)

    def op_page(self, op, where):
        """쪽 여백(mm). 구역을 적지 않으면 모든 구역에."""
        if not isinstance(op.get('margin'), dict) or not op['margin']:
            raise H.EditError('%s: page 에는 margin 이 있어야 합니다 (예: {"위": 15, "아래": 15}). 이름은 위, 아래, 왼쪽, 오른쪽, 머리말, 꼬리말.' % where)
        margin = T.side_values(op['margin'], ('top', 'bottom', 'left', 'right', 'header', 'footer'), 'margin(쪽 여백)', 100)
        secs = self.doc.sections
        if 'section' in op:
            i = int(str(op['section']).lstrip('s') or 0)
            if not 0 <= i < len(secs):
                raise H.EditError('%s: 구역 %s 이 없습니다 (구역은 %d개).' % (where, op['section'], len(secs)))
            secs = [secs[i]]
        done = 0
        for sec in secs:
            try:
                T.page_margins(self.doc, sec, margin, fit=op.get('fit', True), force=bool(op.get('force')))
            except H.EditError as e:
                if 'section' in op or len(secs) == 1 or '쪽 설정이 없습니다' not in str(e):
                    raise
                continue
            done += 1
        if not done:
            raise H.EditError('%s: 쪽 설정을 찾지 못했습니다.' % where)

    def op_fit(self, op, where):
        """쪽 수에 맞추기: 모양을 덜 건드리는 것부터 조금씩 줄이며 쪽 수를 어림해, 목표 쪽 수가 되면 멈춘다.
        글자는 한 자도 바꾸지 않는다. 한계까지 줄여도 안 되면 아무것도 바꾸지 않고 알린다."""
        import layout as LY
        try:
            target = int(op.get('pages'))
        except (TypeError, ValueError):
            target = 0
        if isinstance(op.get('pages'), bool) or target < 1:
            raise H.EditError('%s: fit 에는 pages 가 있어야 합니다 (맞출 쪽 수, 예: {"op": "fit", "pages": 1}).' % where)
        doc = self.doc
        FULL = 0.95                                      # 마지막 쪽이 이보다 차 있으면 한글에서는 넘칠 수 있다 (어림은 두세 줄 틀린다)

        def plain():
            est = LY.estimate(doc)
            return sum(r['pages'] for r in est), (est[-1]['last_fill'] if est else 0)

        def count():
            # 한글의 줄 나눔(좁은 빈칸)과 빈칸을 넓게 그리는 보기 프로그램, 둘 가운데 더 길게 나오는 쪽을 따른다
            wide = LY.estimate(doc, wide_space=True)
            return max(plain(), (sum(r['pages'] for r in wide), (wide[-1]['last_fill'] if wide else 0)))

        def fits(now, fill):
            # 어림이 한 쪽쯤 틀릴 수 있어, 마지막 쪽이 꽉 찬 것으로 나오면 한 단계 더 줄인다
            return now < target or (now == target and fill <= FULL)

        def body():
            return [p for sec in doc.sections if not sec.deleted for p in H.flatten(sec.paras) if isinstance(p, H.Para)]

        def holders():
            for p in body():                             # 표가 든 문단의 줄 기록은 표 높이가 바뀌면 맞지 않는다
                if p.tables:
                    T.relayout(p)

        def gaps():
            return T.shape_paras(doc, body(), before=('pct', 50), after=('pct', 50))

        def margins():
            done = 0
            for sec in doc.sections:
                if sec.deleted:
                    continue
                m = re.search(r'<hp:margin\b[^>]*>', sec.xml())
                if not m:
                    continue
                cur = {k: int(H.attr(m.group(0), k, '0') or 0) / T.MM for k in ('top', 'bottom', 'header', 'footer')}
                want = {}
                for side, other in (('top', 'header'), ('bottom', 'footer')):
                    new = max(cur[side] - 5, 10 - cur[other], 0)
                    if new < cur[side] - 0.05:
                        want[side] = (False, round(new, 1))
                try:
                    done += bool(want and T.page_margins(doc, sec, want)[0])
                except H.EditError:
                    pass
            return done

        def pads():
            done = 0
            for p in body():
                for t in p.tables:
                    tag = re.search(r'<hp:inMargin\b[^>]*>', t.prefix)
                    if tag and max(int(H.attr(tag.group(0), k, '0') or 0) for k in ('top', 'bottom')) > 90:
                        cells = [c for r in H.flatten(t.rows) for c in H.flatten(r.cells)]
                        T.pad_cells(t, cells, {'top': (False, 0.3), 'bottom': (False, 0.3)}, whole=True)
                        done += 1
            holders()
            return done

        def lines():
            return T.shape_paras(doc, body(), line=(True, -5), force='clamp')

        def sizes():
            return T.shape_paras(doc, body(), size=('pct', 95), force='clamp')

        def narrow():
            return T.shape_paras(doc, body(), spacing=(True, -5), ratio=(True, -5), force='clamp')

        def cells():
            n = T.shrink_cells(doc, getattr(self, 'needs', None) or {})
            self.needs = T.cell_needs(doc)
            return n

        steps = [('글을 줄인 표 칸의 높이를 글이 줄어든 만큼 줄임', cells), ('문단 위·아래 간격을 절반으로 줄임', gaps), ('쪽의 위·아래 여백을 5mm 줄임', margins), ('표 칸의 위·아래 여백을 0.3mm 로 줄임', pads),
                 ] + [('줄 간격을 5 줄임', lines)] * 6 + [
                 ('문단 위·아래 간격을 다시 절반으로 줄임', gaps), ('본문 글자 크기를 5% 줄임', sizes), ('본문 글자 크기를 5% 더 줄임', sizes),
                 ('본문 자간과 장평을 5 줄임', narrow)]
        before = plain()[0]
        now, fill, did = count()[0], count()[1], []
        if cells():                                      # 글을 줄인 칸은 쪽 수와 상관없이 먼저 줄인다 (안 그러면 칸이 빈 채로 남는다)
            did.append(steps[0][0])
            now, fill = count()
        for label, step in steps[1:]:
            if fits(now, fill):
                break
            if step():
                did.append(label)
                now, fill = count()
        if now > target and plain()[0] <= target:        # 한글의 줄 나눔으로는 들어가고, 빈칸을 넓게 보면 넘친다: 들어갔다고 하되 아슬아슬하다고 알린다
            now, fill = target, 1.0
        same = collections.Counter(did)                  # 같은 일을 여러 번 했으면 한 줄로 ("줄 간격을 5 줄임 (4번)")
        did = ['%s (%d번)' % (d, same[d]) if same[d] > 1 else d for d in dict.fromkeys(did)]
        over = self.lines_over(now, fill, target) if now > target else ''
        if now > target and not op.get('best'):
            raise H.EditError('%s: 모양을 한계까지 줄여도 %d쪽에 들어가지 않습니다 (어림으로 %d쪽, 마지막 쪽이 %d%% 참. 지금은 %d쪽). '
                              '%s글자 크기와 간격을 더 줄이면 읽기 어려워집니다. 글을 줄이거나 %d쪽으로 두자고 사용자에게 권합니다. 문서는 바꾸지 않았습니다. '
                              '넘치는 양이 마지막 쪽의 10%% 아래면 어림이 틀렸을 수 있으니, "best": true 를 더해 줄일 수 있는 만큼 줄인 문서를 만들고 한글에서 쪽 수를 봐 달라고 합니다.'
                              % (where, target, now, round(fill * 100), before, over, now))
        self.fit_report = {'목표 쪽 수': target, '고치기 전(어림)': before, '고친 뒤(어림)': now, '한 일': did or ['이미 들어가 있어 바꾸지 않음']}
        multi = any(int(n) > 1 for sec in doc.sections if not sec.deleted for n in re.findall(r'<hp:colPr\b[^>]*colCount="(\d+)"', sec.xml()))
        if now <= target and multi:              # 여러 단은 단마다 채워지는 것을 어림해서 한 쪽쯤 틀리는 일이 잦다
            self.fit_report['아슬아슬함'] = ('어림으로는 %d쪽이지만, 단이 둘 이상인 문서는 어림이 한 쪽쯤 틀릴 수 있습니다. '
                                        '사용자에게 한글에서 쪽 수를 봐 달라고 알립니다.' % now)
        elif now == target and fill > FULL and did:
            self.fit_report['아슬아슬함'] = ('어림으로는 %d쪽이지만 마지막 쪽이 꽉 찼습니다. 한글에서는 한두 줄이 다음 쪽으로 넘어갈 수 있습니다. '
                                        '글을 두세 줄 더 줄일 수 있으면 줄이고, 아니면 사용자에게 이것을 알립니다.' % now)
        if now > target:
            self.fit_report['못 맞춤'] = '한계까지 줄였지만 어림으로는 %d쪽이고 마지막 쪽이 %d%% 찹니다. %s사용자에게 이것을 알리고 한글에서 쪽 수를 봐 달라고 합니다.' % (now, round(fill * 100), over)

    def lines_over(self, now, fill, target):
        """목표 쪽을 넘친 양을 글줄 수로 알린다 (몇 %% 찼다고만 하면 얼마나 줄일지 몰라 조금씩 여러 번 줄이게 된다)."""
        import layout as LY
        est = LY.estimate(self.doc)
        header = self.doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
        size = {}
        for m in re.finditer(r'<hh:charPr\b([^>]*)>', header):
            i, h = re.search(r'\sid="(\d+)"', m.group(1)), re.search(r'\sheight="(\d+)"', m.group(1))
            if i and h:
                size[i.group(1)] = int(h.group(1))
        used = collections.Counter()
        for p in all_paras(self.doc):
            i = re.search(r'<hp:run charPrIDRef="(\d+)"', p.own())
            used[size.get(i.group(1), 1000) if i else 1000] += len(p.text().strip())
        one = (used.most_common(1)[0][0] if used else 1000) * 1.6
        n = max(1, int(math.ceil((now - target - 1 + fill) * est[-1]['body'] / one)))
        return '본문 글줄로 약 %d줄이 넘칩니다. 글을 줄인다면 한 번에 %d줄쯤 줄입니다 (문장을 짧게 해 줄 수 자체가 줄어야 합니다). ' % (n, n + 3)

    def op_import(self, op, where):
        """다른 한글 문서의 문단들을 가져와 붙인다. 가져오기 전에 그 문서에 ops 를 먼저 적용할 수 있다."""
        import docmerge
        path = op.get('source')
        if not path:
            raise H.EditError('%s: import 에는 가져올 문서 source 가 있어야 합니다.' % where)
        if not os.path.isabs(path):
            for base in (getattr(self, 'base_dir', None), os.getcwd()):
                if base and os.path.exists(os.path.join(base, path)):
                    path = os.path.join(base, path)
                    break
        src = H.Document(path)
        if op.get('ops'):
            sub = Editor(src, self.facts)
            try:
                sub.run(op['ops'])
            except H.EditError as e:
                raise H.EditError('%s (가져올 문서 %s 에 적용한 ops): %s' % (where, os.path.basename(path), e))
        a, b = op.get('from', 'p0'), op.get('to', op.get('from'))
        sec = src.sections[0]
        m = re.fullmatch(r'(?:s(\d+)\.)?p(\d+)', a)
        n = re.fullmatch(r'(?:s(\d+)\.)?p(\d+)', b) if b else None
        if not m or not n or m.group(1) != n.group(1):
            raise H.EditError('%s: from 과 to 는 가져올 문서의 같은 구역 최상위 문단 주소입니다 (p3, s1.p3).' % where)
        sec = src.sections[int(m.group(1) or 0)]
        lo, hi = sorted((int(m.group(2)), int(n.group(2))))
        if hi >= len(sec.paras):
            raise H.EditError('%s: 가져올 문서에는 문단이 p%d 까지 있습니다.' % (where, len(sec.paras) - 1))
        paras = H.flatten(sec.paras[lo:hi + 1])
        before = 'before' in op
        if not before and 'after' not in op:
            raise H.EditError('%s: 붙일 자리 after(또는 before)가 있어야 합니다.' % where)
        anchor = self.doc.find(op['before'] if before else op['after'])
        if not isinstance(anchor, H.Para):
            raise H.EditError('%s: 붙일 자리는 문단 주소입니다.' % where)
        made = docmerge.import_paras(self.doc, src, paras, anchor, before, bool(op.get('page_break')), bool(op.get('column_break')))
        name = op.get('as')
        if name:
            self.check_name(name, where)
            self.doc.names[name] = made[-1]

    def op_chart(self, op, where):
        """차트 넣기: after 문단 아래에 가운데로. {"op": "chart", "after": "p5", "type": "막대", "cat": […], "series": {…}}"""
        import objects as O
        try:
            c = O.check_chart({k: v for k, v in op.items() if k not in ('op', 'after', 'before', 'as')}, where)
        except O.ObjectError as e:
            raise H.EditError(str(e))
        self.put_object(op, where, 'chart', c)

    def put_object(self, op, where, kind, ob):
        """문단 하나를 새로 만들어 자리 표시를 넣는다. 저장한 뒤 finish_objects 가 개체로 바꾼다."""
        before = 'before' in op
        if not before and 'after' not in op:
            raise H.EditError('%s: 넣을 자리 after(또는 before)에 문단 주소를 적습니다.' % where)
        anchor = self.doc.find(op['before'] if before else op['after'])
        if not isinstance(anchor, H.Para):
            raise H.EditError('%s: after 는 문단 주소입니다.' % where)
        name = op.get('as')
        if name is not None:
            self.check_name(name, where)
        pp, cp = T._base_style(self.doc)
        para = H.Para('<hp:p id="0" paraPrIDRef="%s" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0"><hp:run charPrIDRef="%s"><hp:t>\u27e6%s:%d\u27e7</hp:t></hp:run></hp:p>' % (pp, cp, kind, len(self.objects)))
        self.objects.append(ob)
        H.label(para, name or (anchor.addr + '+'))
        (anchor.before if before else anchor.after).append(para)
        if name:
            self.doc.names[name] = para
        T.shape_paras(self.doc, [para], force=True, **{k: T.shape_value(k, v) for k, v in (('line', 110), ('before', 4), ('after', 4))})
        T.align_paras(self.doc, [para], 'CENTER')

    def op_image(self, op, where):
        """그림 바꾸기·넣기: at 문단의 그림을 file 로 바꾸거나, like 의 그림 문단을 after 에 복제해 바꾼다."""
        import docmerge
        if op.get('remove'):
            para = self.doc.find(op['at'])
            if not isinstance(para, H.Para):
                raise H.EditError('%s: 그림을 뺄 문단 주소를 at 에 주세요.' % where)
            n = sum(len(docmerge.PIC_RE.findall(x)) for x in para.parts if isinstance(x, str))
            if not n:
                raise H.EditError('%s: 이 문단에 그림이 없습니다.' % where)
            para.parts = [docmerge.PIC_RE.sub('', x) if isinstance(x, str) else x for x in para.parts]
            para._changed()
            return
        path = op.get('file')
        if not path:
            raise H.EditError('%s: image 에는 그림 파일 file 이 있어야 합니다 (그림을 빼려면 "remove": true).' % where)
        if not os.path.isabs(path):
            for base in (getattr(self, 'base_dir', None), os.getcwd()):
                if base and os.path.exists(os.path.join(base, path)):
                    path = os.path.join(base, path)
                    break
        if not os.path.exists(path):
            raise H.EditError('%s: 그림 파일이 없습니다: %s' % (where, op['file']))
        if 'like' in op:
            model = self.doc.find(op['like'])
            anchor = self.doc.find(op.get('after') or op.get('before') or op['like'])
            if not isinstance(model, H.Para) or not isinstance(anchor, H.Para):
                raise H.EditError('%s: like 와 after 는 문단 주소입니다.' % where)
            para = H.clone_node(model, op.get('as'))
            (anchor.before if 'before' in op else anchor.after).append(para)
            if op.get('as'):
                self.check_name(op['as'], where)
                self.doc.names[op['as']] = para
        elif 'at' not in op:                                 # 빌릴 그림 문단이 없으면 새로 만든다
            import objects as O
            try:
                O.read_picture(path)
            except O.ObjectError as e:
                raise H.EditError('%s: %s' % (where, e))
            self.put_object(op, where, 'image', {'file': path, 'width': op.get('width') or 80})
            return
        else:
            para = self.doc.find(op['at'])
            if not isinstance(para, H.Para):
                raise H.EditError('%s: image 의 at 은 그림이 든 문단 주소입니다.' % where)
        docmerge.put_image(self.doc, para, path, op.get('width'))

    def op_columns(self, op, where):
        """구역의 단 수를 바꾼다 (2단 시험지 양식으로 1단 정답표를 만들 때, 1단 양식으로 2단 시험지를 만들 때).

        gap(mm): 단 사이 간격, line(dash·solid·none): 단 사이 선, span: 두 단에 걸쳐 둘 표(머리 표)의 주소 목록,
        margin(mm): 왼쪽·오른쪽 쪽 여백 (span 표는 새 본문 너비에 맞춘다),
        fit: 단보다 넓은 표를 단 너비로 줄인다 (단 수를 늘릴 때 기본)."""
        n = int(op.get('count', 1))
        if not 1 <= n <= 8:
            raise H.EditError('%s: count 는 1~8 입니다.' % where)
        sec = self.doc.sections[int(str(op.get('section', 's0')).lstrip('s') or 0)]
        first = sec.paras[0]
        col_re = re.compile(r'<hp:colPr\b[^>]*?(?:/>|>.*?</hp:colPr>)', re.S)
        for k, part in enumerate(first.parts):
            m = isinstance(part, str) and col_re.search(part)
            if not m:
                continue
            tag = re.match(r'<hp:colPr\b[^>]*?(?=/?>)', m.group(0)).group(0)
            inner = re.search(r'>(.*)</hp:colPr>', m.group(0), re.S)
            inner = inner.group(1) if inner else ''
            tag = H.set_attr(tag + '>', 'hp:colPr', 'colCount', n)[:-1]
            if 'gap' in op:
                tag = H.set_attr(tag + '>', 'hp:colPr', 'sameGap', int(float(op['gap']) * 283.465))[:-1]
            elif n == 1:
                tag = H.set_attr(tag + '>', 'hp:colPr', 'sameGap', 0)[:-1]
            if 'line' in op or n == 1:
                kind = {'dash': 'DASH', 'dot': 'DOT', 'solid': 'SOLID', 'line': 'SOLID'}.get(str(op.get('line', 'none')).lower())
                inner = re.sub(r'<hp:colLine\b[^>]*/>', '', inner)
                if kind and n > 1:
                    inner = '<hp:colLine type="%s" width="0.12 mm" color="#000000"/>' % kind + inner
            new = tag + ('>%s</hp:colPr>' % inner if inner else '/>')
            first.parts[k] = part[:m.start()] + new + part[m.end():]
            first._changed()
            break
        else:
            raise H.EditError('%s: 이 구역의 첫 문단에 단 설정이 없습니다.' % where)
        spans = op.get('span', [])
        spans = [spans] if isinstance(spans, str) else list(spans)
        wide = []

        def scale(t, f):
            sz = re.search(r'<hp:sz\b[^>]*>', t.prefix)
            t.prefix = H.set_attr(t.prefix, 'hp:sz', 'width', int(int(H.attr(sz.group(0), 'width', '0') or 0) * f))
            for r in t.rows:
                for c in r.cells:
                    c.put('hp:cellSz', 'width', int(c.width * f))
            if t.colw:
                t.colw = [int(x * f) for x in t.colw]

        grow = 1.0
        if 'margin' in op:
            mg = int(float(op['margin']) * 283.465)
            for k, part in enumerate(first.parts):
                m = isinstance(part, str) and re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"[^>]*>\s*<hp:margin\b[^>]*>', part)
                if m:
                    tag = re.search(r'<hp:margin\b[^>]*>', m.group(0)).group(0)
                    old = int(m.group(1)) - int(H.attr(tag, 'left', '0')) - int(H.attr(tag, 'right', '0'))
                    new = H.set_attr(H.set_attr(m.group(0), 'hp:margin', 'left', mg), 'hp:margin', 'right', mg)
                    first.parts[k] = part[:m.start()] + new + part[m.end():]
                    grow = (int(m.group(1)) - 2 * mg) / float(old)
                    break
            else:
                raise H.EditError('%s: 이 구역의 첫 문단에 쪽 설정이 없습니다.' % where)
        for ad in spans:                                    # 머리 표: 쪽 너비 그대로 두 단 위에 걸친다
            t = self.doc.find(ad)
            if not isinstance(t, H.Table):
                raise H.EditError('%s: span 은 표 주소입니다 (%s).' % (where, ad))
            wide.append(t)
            if grow != 1.0:
                scale(t, grow)
            if n > 1:
                for name, v in (('treatAsChar', 0), ('flowWithText', 1), ('allowOverlap', 0), ('vertRelTo', 'PAGE'), ('horzRelTo', 'PAGE'),
                                ('vertAlign', 'TOP'), ('horzAlign', 'LEFT'), ('vertOffset', 0), ('horzOffset', 0)):
                    t.prefix = H.set_attr(t.prefix, 'hp:pos', name, v)
                t.prefix = H.set_attr(t.prefix, 'hp:tbl', 'textWrap', 'TOP_AND_BOTTOM')
                t.prefix = H.set_attr(t.prefix, 'hp:outMargin', 'bottom', max(1417, int(H.attr(
                    re.search(r'<hp:outMargin\b[^>]*>', t.prefix).group(0), 'bottom', '0') or 0)))
            else:
                t.prefix = H.set_attr(t.prefix, 'hp:pos', 'treatAsChar', 1)
        if n > 1 and wide:
            # 걸친 표가 든 문단은 첫 단에만 빈 줄로 남는다. 그 줄을 1pt 로 줄여 두 단이 같은 높이에서 시작하게 한다.
            header = self.doc.files['Contents/header.xml'].decode('utf-8')
            for p in sec.paras:
                if not any(t in wide for t in p.tables) or p.text().strip():
                    continue
                cid = re.search(r'<hp:run charPrIDRef="(\d+)"', p.own())
                cp = cid and re.search(r'<hh:charPr\b[^>]*?\sid="%s"[^>]*>.*?</hh:charPr>' % cid.group(1), header, re.S)
                pp = re.search(r'<hh:paraPr\b[^>]*?\sid="%s"[^>]*>.*?</hh:paraPr>' % re.escape(H.attr(p.open, 'paraPrIDRef', '0')), header, re.S)
                if not cp or not pp:
                    continue
                small = T._header_add(self.doc, 'charPr', 'charProperties', re.sub(r'\bheight="\d+"', 'height="100"', cp.group(0), count=1))
                tight = re.sub(r'<hh:lineSpacing\b[^>]*/>', '<hh:lineSpacing type="PERCENT" value="100" unit="HWPUNIT"/>', pp.group(0))
                tight = re.sub(r'(<hc:(?:prev|next) value=")\d+', r'\g<1>0', tight)
                p.open = H.set_attr(p.open, 'hp:p', 'paraPrIDRef', T._header_add(self.doc, 'paraPr', 'paraProperties', tight))
                p.parts = [re.sub(r'(<hp:run charPrIDRef=")\d+', r'\g<1>%s' % small, x) if isinstance(x, str) else x for x in p.parts]
                p._changed()
                header = self.doc.files['Contents/header.xml'].decode('utf-8')
        if op.get('fit', n > 1):
            limit = T.column_width(self.doc)
            for p in sec.paras:
                for t in p.tables:
                    if t in wide or getattr(t, 'deleted', False):
                        continue
                    sz = re.search(r'<hp:sz\b[^>]*>', t.prefix)
                    w = int(H.attr(sz.group(0), 'width', '0') or 0) if sz else 0
                    if w > limit:
                        scale(t, (limit - 300) / float(w))
                        p._changed()

    def op_tabstop(self, op, where):
        """문단에 오른쪽 끝 점선 탭을 둔다 (발문 끝의 '······ (      )' 답 칸). 글자 속 \\t 가 이 탭이 된다."""
        p = self.doc.find(op['at'])
        if not isinstance(p, H.Para):
            raise H.EditError('%s: tabstop 의 at 은 문단 주소입니다.' % where)
        pos = int(float(op['pos']) * 283.465) if op.get('pos') else T.column_width(self.doc) - int(op.get('inset', 0))
        leader = {'dot': 'DASH', 'dash': 'DASH', 'none': 'NONE', 'line': 'SOLID'}.get(str(op.get('leader', 'dot')).lower(), 'DASH')
        new = T.para_with_right_tab(self.doc, H.attr(p.open, 'paraPrIDRef'), pos, leader)
        p.open = H.set_attr(p.open, 'hp:p', 'paraPrIDRef', new)
        code = '3' if leader != 'NONE' else '0'
        p.parts = [re.sub(r'<hp:tab\b[^>]*/>', T.TAB_IN_TEXT % code, x) if isinstance(x, str) else x for x in p.parts]
        p._changed()

    def op_keep(self, op, where):
        if 'with_next' in op or 'lines' in op:
            return self.keep_together(op, where)
        return self.op_keep_range(op, where)

    def keep_together(self, op, where):
        """문단들을 다음 문단과 같은 쪽에 두거나(with_next), 문단 안에서 쪽이 나뉘지 않게(lines) 한다."""
        targets = op['at'] if isinstance(op.get('at'), list) else [op['at']]
        for a in targets:
            p = self.doc.find(a)
            if not isinstance(p, H.Para):
                raise H.EditError('%s: %s 는 문단이 아닙니다.' % (where, a))
            new = T.para_with_break(self.doc, H.attr(p.open, 'paraPrIDRef'), op.get('with_next'), op.get('lines'))
            p.open = H.set_attr(p.open, 'hp:p', 'paraPrIDRef', new)

    def op_pick(self, op, where):
        """'가족: 갈등 / 폭력 / 방임' 처럼 나열된 것 가운데 고른 것만 남긴다."""
        node = self.target(op)
        paras = [node] if isinstance(node, H.Para) else H.flatten(node.paras) if isinstance(node, H.ParaHolder) else []
        want = op.get('choose')
        wants = [H.squash(self.val(w)) for w in (want if isinstance(want, list) else [want])] if want is not None else None
        if not wants:
            raise H.EditError('%s: pick 에는 choose (남길 항목) 가 있어야 합니다.' % where)
        found = set()
        for p in paras:
            text = p.text()
            colon = max(text.rfind(':', 0, max(text.find('/'), 0)), text.rfind('：', 0, max(text.find('/'), 0)))
            body_at = colon + 1 if colon >= 0 else 0
            body = text[body_at:]
            if body.count('/') < 1:
                continue
            spans, pos = [], body_at
            for seg in body.split('/'):
                spans.append((pos, pos + len(seg), seg))
                pos += len(seg) + 1
            keep = [any(H.squash(seg).startswith(w) for w in wants) for _, _, seg in spans]
            for (a, b, seg), k in zip(spans, keep):
                if k:
                    found |= {w for w in wants if H.squash(seg).startswith(w)}
            if not any(keep):
                continue
            # 뒤에서부터 지운다 (앞의 위치가 바뀌지 않게)
            kept_idx = [i for i, k in enumerate(keep) if k]
            for i in reversed(range(len(spans))):
                if keep[i]:
                    continue
                a, b, seg = spans[i]
                cur = p.text()
                if i + 1 < len(spans) and any(keep[i + 1:]) or i < kept_idx[0]:
                    cut_a, cut_b = a, b + 1          # 뒤의 빗금까지
                else:
                    cut_a, cut_b = a - 1, b          # 앞의 빗금부터
                piece = cur[cut_a:cut_b]
                if p.replace_text(piece, '', cut_a) < 0:
                    raise H.EditError('%s: "%s" 를 지우지 못했습니다.' % (where, seg.strip()))
        missing = [w for w in wants if w not in found]
        if missing:
            raise H.EditError('%s: 나열된 항목에서 %s 을 찾지 못했습니다.' % (where, ', '.join(missing)))

    # ---------------------------------------------------------------- fill
    def op_fill(self, op, where):
        """나란한 문단들이나 표의 행들을 목록의 개수에 맞춘다: 바꾸고, 모자라면 복제하고, 남으면 지운다."""
        a, b = op.get('from'), op.get('to', op.get('from'))
        items = op.get('rows') if 'rows' in op else op.get('items')
        if a is None or items is None:
            raise H.EditError('%s: fill 에는 from(과 to), 그리고 items 또는 rows 가 있어야 합니다.' % where)
        pa, ia = a.rsplit('.', 1) if '.' in a else ('', a)
        pb, ib = b.rsplit('.', 1) if '.' in b else ('', b)
        if pa != pb or ia[0] != ib[0] or ia[0] not in 'pr':
            raise H.EditError('%s: from 과 to 는 나란한 문단들이거나 같은 표의 행들이어야 합니다.' % where)
        lo, hi = sorted((int(ia[1:]), int(ib[1:])))
        prefix = pa + '.' if pa else ''
        nodes = [self.doc.find('%s%s%d' % (prefix, ia[0], i)) for i in range(lo, hi + 1)]
        is_row = isinstance(nodes[0], H.Row)
        if is_row != ('rows' in op):
            raise H.EditError('%s: 문단에는 items, 표의 행에는 rows 를 씁니다.' % where)
        if not items:
            raise H.EditError('%s: 목록이 비어 있습니다. 모두 없애려면 delete 를 쓰세요.' % where)

        def put(node, item):
            if is_row:
                self.apply_content(node, {'cells': item}, where)
            elif isinstance(item, dict):
                self.apply_content(node, {'runs': item}, where)
            else:
                self.apply_content(node, {'text': item}, where)

        n, k = len(items), len(nodes)
        if n <= k:
            # 마지막 것은 마지막 자리에 둔다 (표의 맨 아래 테두리 등 끝 모양을 살리려고)
            keep = nodes[:n - 1] + [nodes[-1]] if n > 0 else []
            gone = [node for node in nodes if not any(node is x for x in keep)]
            if is_row and gone:
                T.delete_rows(self.doc.owner[id(gone[0])], gone, where)
            else:
                for node in gone:
                    node.deleted = True
            for node, item in zip(keep, items):
                put(node, item)
        else:
            # 가운데 모양의 것을 복제해 마지막 것 앞에 끼운다
            model = nodes[-2] if k >= 2 else nodes[-1]
            for node, item in zip(nodes[:-1], items[:k - 1]):
                put(node, item)
            extra = items[k - 1:-1] if k >= 2 else items[1:]
            anchor = nodes[-2] if k >= 2 else nodes[-1]
            for item in extra:
                new = H.clone_node(model)
                if is_row:
                    table = self.doc.owner[id(model)]
                    self.doc.owner[id(new)] = table
                    T.insert_rows(table, [new], anchor, False, where, srcs=[model])
                else:
                    anchor.after.append(new)
                put(new, item)
            if k >= 2:
                put(nodes[-1], items[-1])
            else:
                put(nodes[0], items[0])

    # ---------------------------------------------------------------- keep
    def op_keep_range(self, op, where):
        """이 범위의 문단만 남기고 문서의 나머지를 모두 지운다 (서식 하나만 떼어 낼 때)."""
        a, b = op.get('from'), op.get('to', op.get('from'))
        if a is None:
            raise H.EditError('%s: keep 에는 from(과 to)이 있어야 합니다.' % where)
        na, nb = self.doc.find(a), self.doc.find(b)
        if not isinstance(na, H.Para) or not isinstance(nb, H.Para):
            raise H.EditError('%s: keep 의 from 과 to 는 최상위 문단이어야 합니다 (p12 또는 s1.p3).' % where)
        hit = None
        for sec in self.doc.sections:
            ia = next((i for i, p in enumerate(sec.paras) if p is na), None)
            ib = next((i for i, p in enumerate(sec.paras) if p is nb), None)
            if ia is not None and ib is not None:
                hit = (sec, min(ia, ib), max(ia, ib))
        if hit is None:
            raise H.EditError('%s: from 과 to 는 같은 구역의 최상위 문단이어야 합니다.' % where)
        for sec in self.doc.sections:
            if sec is not hit[0]:
                sec.deleted = True
                continue
            for i, p in enumerate(sec.paras):
                if not hit[1] <= i <= hit[2]:
                    p.deleted = True

    # ---------------------------------------------------------------- replace
    def op_replace(self, op, where):
        """문단이나 칸의 글자 가운데 find 를 text 로 바꾼다. 나머지 글자와 모양은 그대로 둔다."""
        node = self.target(op)
        find = op.get('find')
        if not find or 'text' not in op:
            raise H.EditError('%s: replace 에는 find 와 text 가 있어야 합니다.' % where)
        new = self.val(op['text'])
        paras = [node] if isinstance(node, H.Para) else H.flatten(node.paras) if isinstance(node, H.ParaHolder) else None
        if paras is None:
            raise H.EditError('%s: replace 는 문단이나 칸에 씁니다.' % where)
        for p in paras:
            old = p.text()
            if p.replace_text(find, new) >= 0:
                if not op.get('keep_style') and SAMPLE_VALUE.search(old) and not SAMPLE_VALUE.search(p.text()):
                    self.unguide_para(p)         # 보기 값을 실제 값으로 바꿨으면 보기의 파란색을 물려받지 않는다
                return
        shown = ' / '.join(p.text() for p in paras)
        raise H.EditError('%s: "%s" 을 찾지 못했습니다. 그 자리의 글자: "%s"' % (where, find, shown[:120]))

    # ---------------------------------------------------------------- mark
    MARK_COLORS = {'yellow': '#FFFF00', '노랑': '#FFFF00', 'green': '#B5E61D', '초록': '#B5E61D',
                   'blue': '#99D9EA', '파랑': '#99D9EA', 'pink': '#FFAEC9', '분홍': '#FFAEC9'}

    def op_mark(self, op, where):
        """형광펜: 문단·칸·행·표의 글자에 배경색을 칠한다 (find 만 주면 그 글자가 든 문단을 문서 전체에서 찾는다).
        off 면 칠한 것을 지운다. 글자는 바꾸지 않는다."""
        color = 'none' if op.get('off') else op.get('color', 'yellow')
        color = self.MARK_COLORS.get(str(color).lower(), color)
        if color != 'none' and not re.fullmatch(r'#[0-9A-Fa-f]{6}', str(color)):
            raise H.EditError('%s: color 는 yellow, green, blue, pink 또는 #RRGGBB 입니다.' % where)
        find = op.get('find')
        if 'at' in op or 'near' in op:
            node = self.target(op)
            self.check_alive(node, where)
            if isinstance(node, H.Para):
                paras = H.walk_paras(node)
            elif isinstance(node, H.ParaHolder):
                paras = [q for p in H.flatten(node.paras) for q in H.walk_paras(p)]
            elif isinstance(node, H.Row):
                paras = [q for c in H.flatten(node.cells) for p in H.flatten(c.paras) for q in H.walk_paras(p)]
            elif isinstance(node, H.Table):
                paras = [q for r in H.flatten(node.rows) for c in H.flatten(r.cells) for p in H.flatten(c.paras) for q in H.walk_paras(p)]
            else:
                raise H.EditError('%s: mark 는 문단, 칸, 행, 표에 씁니다.' % where)
        elif find:
            paras = all_paras(self.doc)
        else:
            raise H.EditError('%s: mark 에는 at, near, find 가운데 하나가 있어야 합니다.' % where)
        if find:
            key = re.sub(r'\s+', '', find)
            paras = [p for p in paras if key in re.sub(r'\s+', '', p.text())]
            if not paras:
                if getattr(self.facts, 'mark', False):
                    return          # 기록용으로 값 자리를 ⟦이름⟧ 으로 둔 판에서는 ○○ 가 없다 (task.py build 가 한 번 더 돈다)
                raise H.EditError('%s: "%s" 이 든 문단을 찾지 못했습니다.' % (where, find))
            if not op.get('whole') and color != 'none':
                T.shade_text(self.doc, paras, find, color)    # 찾은 글자에만 (문단이 통째로 칠해져 눈에 띄지 않게 되지 않도록)
                return
        T.shade_paras(self.doc, paras, color)

    # ---------------------------------------------------------------- check
    def op_check(self, op, where):
        """□ 남 □ 여 같은 선택지에서 choose 에 적은 것에 표시한다 (□→■, ☐→☑). 다른 글자는 그대로 둔다."""
        node = self.target(op)
        want = op.get('choose')
        if want is None:
            raise H.EditError('%s: check 에는 choose 가 있어야 합니다 (표시할 선택지의 글자, 여러 개면 목록).' % where)
        wants = [self.val(w) for w in (want if isinstance(want, list) else [want])]
        paras = [node] if isinstance(node, H.Para) else H.flatten(node.paras) if isinstance(node, H.ParaHolder) else None
        if isinstance(node, H.Row):                                # 선택지가 칸마다 하나씩 놓인 행 (양식 체크 상자가 흔히 이렇다)
            paras = [p for c in H.flatten(node.cells) for p in H.flatten(c.paras)]
        if paras is None:
            raise H.EditError('%s: check 는 문단이나 칸, 행에 씁니다.' % where)
        on = {'□': '■', '☐': '☑', '▢': '■'}
        if op.get('mark'):                     # 표시할 기호를 정해 줄 때 (☑, ■, ▣, √ 등)
            on = {k: str(op['mark']) for k in on}
        box = '[□☐▢]'
        chosen = {}
        form_hit = set()
        for w in wants:
            key = H.squash(w)
            done = False
            holders = [p for p in paras if any(H.squash(cap) == key for cap, _ in p.boxes_in())]      # 양식 개체의 체크 상자
            if len(holders) > 1 or holders and sum(H.squash(cap) == key for cap, _ in holders[0].boxes_in()) > 1:
                raise H.EditError('%s: "%s" 체크 상자가 여러 개입니다. 더 좁은 자리(칸이나 문단)를 at 으로 주세요.' % (where, w))
            if holders:
                holders[0].set_box(w, True)
                form_hit.add(key)
                continue
            for p in paras:
                text = p.text()
                marks = [m for m in re.finditer('[□☐▢■☑▣☒]', text)]
                if not marks:
                    continue
                before = text[:marks[0].start()].strip() == '' or text[marks[-1].end():].strip() != ''
                hits = []
                for i, m in enumerate(marks):
                    if before:
                        label = text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
                    else:
                        label = text[marks[i - 1].end() if i else 0:m.start()]
                    lab = H.squash(label.strip(' \t,/·'))
                    if lab == key or (lab.startswith(key) and not lab[len(key):len(key) + 1].isalnum() and not ('가' <= lab[len(key):len(key) + 1] <= '힣')):
                        hits.append(m)
                if len(hits) > 1:
                    raise H.EditError('%s: "%s" 선택지가 %d개입니다. 그 자리의 글자: "%s"' % (where, w, len(hits), text[:100]))
                if hits:
                    m = hits[0]
                    if m.group(0) in on:
                        if p.replace_text(m.group(0), on[m.group(0)], m.start()) < 0:
                            raise H.EditError('%s: "%s" 의 표시를 바꾸지 못했습니다.' % (where, w))
                    chosen.setdefault(id(p), (p, set()))[1].add(m.start())
                    done = True
                    break
            if not done:
                shown = ' / '.join(p.text() for p in paras)
                raise H.EditError('%s: 선택지 "%s" 을 찾지 못했습니다. 그 자리의 글자: "%s"' % (where, w, shown[:120]))
        if form_hit and not op.get('keep_others'):               # 고르지 않은 체크 상자는 끈다
            for p in paras:
                for cap, on_ in p.boxes_in():
                    if on_ and H.squash(cap) not in form_hit:
                        p.set_box(cap, False)
        if not op.get('keep_others'):
            self.uncheck_others(chosen)

    # 표시 기호는 모두 한 글자라, 바꿔도 글자 위치가 달라지지 않는다
    OFF = {'■': '□', '☑': '☐', '▣': '□', '☒': '☐'}

    def uncheck_others(self, chosen):
        """고르지 않은 선택지에 이미 있던 표시를 지운다 (choose 가 표시될 전부가 되도록)."""
        for p, keep in chosen.values():
            text = p.text()
            for m in re.finditer('[■☑▣☒]', text):
                if m.start() not in keep:
                    p.replace_text(m.group(0), self.OFF[m.group(0)], m.start())

    # ---------------------------------------------------------------- delete
    def op_delete(self, op, where):
        if 'at' in op:
            nodes = [self.doc.find(op['at'])]
        elif 'from' in op and 'to' in op:
            a, b = self.doc.find(op['from']), self.doc.find(op['to'])
            pa, ia = op['from'].rsplit('.', 1) if '.' in op['from'] else ('', op['from'])
            pb, ib = op['to'].rsplit('.', 1) if '.' in op['to'] else ('', op['to'])
            if pa != pb or ia[0] != ib[0] or ia[0] not in 'prsk':
                raise H.EditError('%s: from 과 to 는 같은 곳에 나란히 있는 문단들, 같은 표의 행들·열들, 또는 구역들이어야 합니다.' % where)
            lo, hi = sorted((int(ia[1:]), int(ib[1:])))
            prefix = pa + '.' if pa else ''
            nodes = [self.doc.find('%s%s%d' % (prefix, ia[0], i)) for i in range(lo, hi + 1)]
        else:
            raise H.EditError('%s: delete 에는 at 또는 from 과 to 가 있어야 합니다.' % where)
        rows = [n for n in nodes if isinstance(n, H.Row)]
        if rows:
            T.delete_rows(self.doc.owner[id(rows[0])], rows, where)
        cols = [n for n in nodes if isinstance(n, T.Column)]
        if cols:
            T.delete_cols(cols[0].table, [c.current() for c in cols], grow=bool(op.get('grow')), where=where)
        for n in nodes:
            if isinstance(n, (H.Row, T.Column)):
                continue
            if isinstance(n, H.Section):
                n.deleted = True
            elif isinstance(n, H.Para):
                n.deleted = True
            elif isinstance(n, H.ParaHolder):
                raise H.EditError('%s: 칸은 지울 수 없습니다. 비우려면 set 으로 text 를 "" 로 두세요.' % where)
            elif isinstance(n, H.Table):
                n.deleted = True          # 문단 안의 표 하나만 지운다 (문단의 다른 표·글자는 남는다)
                for p in (q for s in self.doc.sections for top in s.paras for q in H.walk_paras(top)):
                    if any(t is n for t in p.tables):
                        T.relayout(p)     # 지운 표의 높이가 줄 기록에 남으면 쪽 수를 잘못 센다
            else:
                raise H.EditError('%s: 이것은 지울 수 없습니다.' % where)

    def check_alive(self, node, where):
        if getattr(node, 'deleted', False):
            raise H.EditError('%s: 지운 곳에는 글자를 넣을 수 없습니다.' % where)

    def run(self, ops):
        if any(isinstance(op, dict) and op.get('op') == 'fit' for op in ops) or any(isinstance(o, dict) and o.get('op') == 'delete' and '.c' in str(o.get('at') or o.get('from') or '') for o in ops):
            self.needs = T.cell_needs(self.doc)          # 글을 줄인 칸의 높이를 fit 에서 줄이려고 고치기 전의 높이를 재 둔다
        for i, op in enumerate(ops):
            where = 'ops[%d]' % i
            kind = op.get('op')
            if kind not in self.count:
                raise H.EditError('%s: op 는 set, replace, check, pick, clone, fill, keep, delete, merge, split, table, sort, align, shape, page, fit, import, image, chart, columns, tabstop, mark 중 하나입니다 (받은 값: %r).' % (where, kind))
            allowed = {'set': {'op', 'at', 'near', 'side', 'text', 'runs', 'cells', 'keep_style'},
                       'clone': {'op', 'at', 'to', 'after', 'before', 'as', 'text', 'runs', 'cells', 'rows', 'grow', 'keep_number'},
                       'merge': {'op', 'from', 'to'},
                       'split': {'op', 'at', 'rows', 'cols'},
                       'table': {'op', 'after', 'before', 'rows', 'cols', 'like', 'head', 'widths', 'cells', 'as'},
                       'pick': {'op', 'at', 'near', 'side', 'choose'},
                       'sort': {'op', 'from', 'to', 'by', 'desc', 'renumber'},
                       'align': {'op', 'at', 'near', 'side', 'align', 'valign', 'head'},
                       'shape': {'op', 'at', 'near', 'side', 'head', 'size', 'spacing', 'ratio', 'line', 'before', 'after', 'pad', 'force'},
                       'page': {'op', 'margin', 'section', 'fit', 'force'},
                       'fit': {'op', 'pages', 'best'},
                       'mark': {'op', 'at', 'near', 'side', 'find', 'color', 'off', 'whole'},
                       'image': {'op', 'at', 'like', 'after', 'before', 'file', 'width', 'as', 'remove'},
                       'chart': {'op', 'after', 'before', 'as', 'type', 'cat', 'series', 'title', 'unit', 'size', 'min', 'max', 'step', 'labels', 'colors'},
                       'columns': {'op', 'count', 'section', 'gap', 'line', 'span', 'fit', 'margin'},
                       'tabstop': {'op', 'at', 'pos', 'inset', 'leader'},
                       'import': {'op', 'source', 'from', 'to', 'after', 'before', 'ops', 'page_break', 'column_break', 'as'},
                       'fill': {'op', 'from', 'to', 'items', 'rows'},
                       'keep': {'op', 'from', 'to', 'at', 'with_next', 'lines'},
                       'replace': {'op', 'at', 'near', 'side', 'find', 'text', 'keep_style'},
                       'check': {'op', 'at', 'near', 'side', 'choose', 'mark', 'keep_others'},
                       'delete': {'op', 'at', 'from', 'to', 'grow'}}[kind]
            extra = set(op) - allowed
            if extra:
                raise H.EditError('%s: %s 에 쓸 수 없는 키 %s. 쓸 수 있는 키: %s' % (where, kind, sorted(extra), ', '.join(sorted(allowed - {'op'}))))
            if kind in ('set', 'clone', 'replace', 'check', 'pick', 'split', 'align', 'shape') and 'at' not in op and not (kind in ('set', 'replace', 'check', 'pick', 'align', 'shape') and 'near' in op):
                raise H.EditError('%s: at 이 없습니다 (set 은 near 로 이름표를 줘도 됩니다).' % where)
            try:
                getattr(self, 'op_' + kind)(op, where)
            except H.EditError as e:
                raise H.EditError(str(e) if str(e).startswith('ops[') else '%s: %s' % (where, e))
            self.count[kind] += 1


def plain_text(path):
    """공문 본문·붙임의 글자 (명단 순서 같은 작성 규칙을 찾을 때 쓴다). 읽지 못하면 빈 글."""
    low = path.lower()
    try:
        if low.endswith('.odt'):
            from odt import OdtDoc
            return '\n'.join(p.plain for p in OdtDoc(path).paras)
        if low.endswith('.hwpx'):
            d = H.Document(path)
            return '\n'.join(q.text() for sec in d.sections for p in sec.paras for q in H.walk_paras(p))
        if low.endswith(('.docx', '.pptx')):
            from office import OfficeDoc
            return '\n'.join(p.plain for p in OfficeDoc(path).paras)
    except Exception:
        pass
    return ''


def nearby_texts(source, out=None, limit=8):
    """원본과 같은 폴더에 함께 온 문서들(공문 본문 등)의 글자."""
    d = os.path.dirname(os.path.abspath(source))
    skip = {os.path.abspath(source), os.path.abspath(out) if out else ''}
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return []
    found = []
    for n in names:
        p = os.path.join(d, n)
        if p in skip or not n.lower().endswith(('.odt', '.hwpx', '.docx')) or os.path.getsize(p) > 5 << 20:
            continue
        found.append(plain_text(p))
        if len(found) >= limit:
            break
    return found


def period_notes(written, title, source, out, own=''):
    """적어 넣은 날짜가 공문(서식 자체와, 같은 폴더에 함께 온 같은 일의 문서)의 운영 기간 밖이면 알릴 글."""
    from facts import held_periods, outside
    words = [w for w in re.findall(r'[가-힣]{2,}', title or '') if not re.search(r'신청|계획|보고|안내|양식|서식|학년도|학교|붙임', w)]
    periods = held_periods(own)
    for t in nearby_texts(source, out) if any(re.search(r'\d', x) for _, x in written) else []:
        if sum(w in t for w in words) * 2 >= len(words):              # 같은 폴더의 다른 일 문서와 견주지 않는다
            periods += [p for p in held_periods(t) if p not in periods]
    bad = outside(written, periods)
    if not bad:
        return ''
    return '!! 사용자에게 꼭 알릴 것: 공문의 기간 밖인 날짜를 적었습니다\n%s\n   → 적은 값은 그대로 두고, 이 날짜가 맞는지 답에서 묻는다.' % '\n'.join('   - ' + x for x in bad)


def written_dates(doc):
    """이번에 글자를 넣은 칸과 문단의 (이름표, 글). 칸의 이름표는 같은 줄의 왼쪽 칸과 그 열의 머리 칸."""
    out, seen = [], set()
    for t, r, c in doc.cells():
        seen.update(id(p) for p in c.paras)
        new = [p.text() for p in c.paras if p.touched and re.search(r'\d', p.text())]
        if not new:
            continue
        label = []
        for q in H.flatten(r.cells):
            if q is c:
                break
            if not any(p.touched for p in q.paras):
                label.append(q.text())
        rows = H.flatten(t.rows)
        if rows and rows[0] is not r:
            label += [q.text() for q in H.flatten(rows[0].cells) if q.col == c.col and not any(p.touched for p in q.paras)]
        out.append((' '.join(' '.join(label).split()), '\n'.join(new)))
    for p in all_paras(doc):
        if id(p) not in seen and p.touched:
            m = re.search(r'\d', p.text())
            if m:
                out.append((p.text()[:m.start()], p.text()))
    return out


def xlsx_dates(x, ops, facts):
    """엑셀에 적어 넣은 날짜의 (이름표, 글) 과 서식의 첫 글. 이름표는 같은 행의 왼쪽과 같은 열의 위쪽 글."""
    from xlsx import col_num
    grid, title = {}, ''
    first = x.sheets[0][0]
    place = lambda sh, cell: (sh or first, int(re.sub(r'\D', '', cell)), col_num(re.sub(r'\d', '', cell).upper()))
    for name, _ in x.sheets:
        for addr, val, _f in x.cells(name):
            title = title or str(val)
            grid[place(name, addr.rpartition('!')[2])] = str(val)
    out = []
    for op in ops or []:
        if op.get('op') == 'set' and isinstance(op.get('text'), str):
            sh, _, cell = op['at'].rpartition('!')
            s, r, c = place(sh, cell)
            label = [v for (s2, r2, c2), v in sorted(grid.items()) if s2 == s and (r2 == r and c2 < c or c2 == c and r2 < r) and not re.search(r'\d', v)]
            out.append((' '.join(label), facts.resolve(op['text'])))
    return out, title


def first_line(paras):
    return next((p.text() for p in paras if p.text().strip()), '')


def all_paras(doc):
    """문서의 모든 문단을 최종 순서대로 (표의 칸과 글상자 안 포함)."""
    out = []
    for sec in doc.sections:
        if sec.deleted:
            continue
        for top in H.flatten(sec.paras):
            out.extend(H.walk_paras(top))
    return out


# 값 자리만 잡은 보기 (00구입 0000원×0회)
SAMPLE_VALUE = re.compile(r'(?<![\d,])0{2,}\s*(?:원|구입|명|회)|[×xX*]\s*0+\s*(?:원|개|명|회)')
GUIDE_WORDS = re.compile(r'^\s*[※*]|작성|기재|입력|예시|삭제|참고하여|이곳에|여기에|' + SAMPLE_VALUE.pattern)


def looks_guide(old):
    """고치기 전 글이 안내 문구였는지 (빈 줄이거나 ※·작성·예시 같은 말). 청색 제목처럼 꾸민 글은 모양을 그대로 둔다."""
    return not str(old or '').strip() or bool(GUIDE_WORDS.search(str(old)))


def glyph_family(c):
    """번호 기호의 무리 이름 (①…, ❶…, ⑴…, ⒈…, 기호 글꼴의 사용자 정의 글자). 번호 기호가 아니면 None."""
    if not c:
        return None
    o = ord(c)
    for name, lo, hi in (('circled', 0x2460, 0x2473), ('paren', 0x2474, 0x2487), ('dot', 0x2488, 0x249B),
                         ('neg', 0x2776, 0x277F), ('sans', 0x2780, 0x2789), ('negsans', 0x278A, 0x2793)):
        if lo <= o <= hi:
            return name
    if 0xE000 <= o <= 0xF8FF or 0xF0000 <= o <= 0x10FFFD:
        return 'pua%x' % (o >> 4)          # 기호 글꼴 번호는 대개 이웃한 자리에 줄지어 있다
    return None


def apply_ops(source, ops, facts, keep_header=True, base_dir=None):
    """견본에 명령을 적용한 문서와 편집기를 돌려준다 (저장은 하지 않는다)."""
    doc = H.Document(source)
    for sec in doc.sections:
        sec.carry = keep_header
    ed = Editor(doc, facts)
    ed.base_dir = base_dir or os.path.dirname(os.path.abspath(source))
    ed.note_runs()
    ed.run(ops or [])
    ed.renumber_clones()
    ed.close_gaps(ops or [])
    return doc, ed


def finish_objects(ed, ops, path):
    """저장한 파일에 차트·그림을 넣고, 명령의 글에 적은 $수식$ 을 한글 수식으로 바꾼다. (수식 수, 바꾸지 못한 수식 설명) 을 낸다."""
    import objects as O
    found, bad = set(), []

    def look(v, key=None):
        if isinstance(v, str) and key not in ('op', 'at', 'from', 'to', 'after', 'before', 'find', 'near', 'file', 'source', 'as', 'like'):
            for m in re.finditer(O.MATH, ed.val(v) or ''):
                t = m.group(0).strip('$')
                try:
                    O.math_box(t)
                    found.add(t)
                except O.ObjectError as e:
                    bad.append(str(e))
        elif isinstance(v, dict):
            for k, x in v.items():
                look(x, k)
        elif isinstance(v, list):
            for x in v:
                look(x, key)
    look(ops or [])
    if not found and not ed.objects:
        return 0, bad
    limit = T.column_width(ed.doc) - 600
    for ob in ed.objects:
        ob.setdefault('limit', limit)
        ob.setdefault('tall', 60000)
    return O.embed(os.path.abspath(path), ed.objects, only=found, marks=False), bad


# "※ 제출 시 파란색 예시문구 삭제", "<제출 시 작성 유의사항 삭제>" 처럼 낼 때 지우라는 안내
DROP_LINE = re.compile(r'제출\s*(?:시|할\s*때|전)[^\n]{0,25}(?:삭제|지우|지워|지울)|(?:안내|예시|유의\s*사항|작성\s*요령)\s*(?:문구|글|상자|내용)?\S{0,2}\s*(?:는|은|를|을)?\s*(?:모두\s*)?(?:삭제|지우고|지운\s*뒤)')


def guide_left(doc):
    """제출할 때 지우라는 안내가 손대지 않고 남은 곳: [(지우는 명령, 글)]."""
    out = []
    for sec in doc.sections:
        if sec.deleted:
            continue
        for top in H.flatten(sec.paras):
            hit = [p for p in H.walk_paras(top) if not p.touched and DROP_LINE.search(p.text())]
            if not hit or not top.addr or top.addr.endswith('+'):
                continue
            words = sum(len(p.text().strip()) for p in H.walk_paras(top))
            boxes = [c for t in top.tables for r in H.flatten(t.rows) for c in H.flatten(r.cells)]
            # 안내만 든 문단이나 한 칸짜리 안내 상자는 통째로, 다른 글과 함께 있으면 그 줄만
            if (hit[0] is top and not top.tables) or (hit[0] is not top and len(boxes) == 1 and words < 1200):
                out.append(({'op': 'delete', 'at': top.addr}, hit[0].text().strip()))
            else:
                out += [({'op': 'set', 'at': p.addr, 'text': ''}, p.text().strip()) for p in hit if p.addr]
    return out


def untouched(doc):
    """손대지 않아 원본 글자가 그대로 남은 문단."""
    out = []
    for sec in doc.sections:
        if sec.deleted:
            continue
        for top in H.flatten(sec.paras):
            for p in H.walk_paras(top):
                t = p.text()
                if not p.touched and H.WORD.search(t):
                    out.append((p.addr, t))
    return out


def fill_xlsx(source, ops, facts, values, out):
    """엑셀 서식은 칸의 값만 채운다 (set, clear). 업무 폴더의 build 와 같은 검사를 한다."""
    from xlsx import Xlsx, XlsxError, fill
    try:
        x = Xlsx(source)
        _, blanked, bad = fill(x, ops, facts.resolve, values)
        x.save(out)
    except (XlsxError, FactError) as e:
        raise SystemExit(str(e))
    print(json.dumps({'out': os.path.abspath(out), 'ops': len(ops or []), 'unfilled': facts.unfilled},
                     ensure_ascii=False, indent=1))
    try:
        note = period_notes(*xlsx_dates(x, ops, facts), source=source, out=out)
    except Exception:
        note = ''                       # 알림을 못 만들어도 채운 파일은 그대로 전한다
    if note:
        print(note)
    for where, val, why in bad:
        print('문제  %s: "%s" 는 양식의 입력 규칙에 맞지 않습니다 (%s).' % (where, val, why))
    if blanked:
        print('값을 모르는 숫자 칸 %d곳은 ○○ 대신 비워 두었습니다 (수식이 셈하는 칸): %s' % (len(blanked), ', '.join(blanked)))
    if bad:
        raise SystemExit(1)


MASKED = re.compile(r'\d{2,4}\s*-\s*[*●Xx×]{2,}|[*●Xx×]{3,}\s*-\s*\d{3,4}|\d{6}\s*-\s*\d?[*●Xx×]{5,}')
NUMBER = re.compile(r'\d{2,4}-\d{3,4}-\d{4}|\d{6}-\d{7}')


def hand_masked(ops):
    """편집 명령이 전화·주민번호를 ****·●● 로 바꾸는 것인지 (가리기를 손으로 한 것)."""
    for op in ops or []:
        if not isinstance(op, dict):
            continue
        new = ' '.join(str(v) for k, v in op.items() if k in ('text', 'cells', 'runs', 'rows', 'items'))
        if MASKED.search(new) or (NUMBER.search(str(op.get('find', ''))) and re.search(r'[*●Xx×]{3,}', new)):
            return True
    return False


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('ops', help="명령 파일 (.json). '-' 이면 표준 입력에서 읽는다")
    ap.add_argument('-o', '--out', required=True)
    ap.add_argument('--source', help='견본 HWPX (명령 파일의 source 보다 우선)')
    ap.add_argument('--facts', help='여러 문서가 함께 쓰는 사실 파일(JSON)')
    ap.add_argument('--keep-meta', action='store_true', help='원본의 제목·작성자·날짜 정보를 지우지 않는다')
    ap.add_argument('--max-untouched', type=int, default=200)
    a = ap.parse_args()
    import objects
    spec = objects.load_json(H.read_text_arg(a.ops))
    if isinstance(spec, list):          # 명령 목록만 적은 파일도 받는다
        spec = {'ops': spec}
    source = a.source or spec.get('source')
    if not source:
        raise SystemExit('견본을 정하지 않았습니다. 명령 파일에 "source" 를 넣거나 --source 를 주세요.')
    if not os.path.isabs(source) and not a.source:
        near_ops = os.path.join(H.arg_dir(a.ops), source)
        # 명령 파일이 있는 폴더 기준이 먼저다. 거기 없고 지금 폴더 기준으로는 있으면 그것을 쓴다 (흔한 착각)
        def there(x):
            return os.path.exists(H.bundled(x))   # 묶음 안의 양식은 글자 형태로 들어 있다
        source = near_ops if there(near_ops) or not there(source) else os.path.abspath(source)
    if not os.path.exists(H.bundled(source)):
        raise SystemExit('견본 파일을 찾지 못했습니다: %s\n명령 파일의 "source" 는 명령 파일이 있는 폴더 기준 경로이거나 절대 경로여야 합니다.' % source)
    if os.path.abspath(source) == os.path.abspath(a.out):
        raise SystemExit('견본과 결과가 같은 파일입니다. 견본은 덮어쓰지 않습니다.')
    shared = {}
    if a.facts:
        with open(a.facts, encoding='utf-8') as f:
            shared = json.load(f)
    values, meta = load_facts(shared, spec.get('facts') or {})
    facts = Facts(values, meta)
    if source.lower().endswith('.xlsx'):
        return fill_xlsx(source, spec.get('ops'), facts, values, a.out)
    try:
        ops = spec.get('ops')
        base = H.arg_dir(a.ops)
        doc, ed = apply_ops(source, ops, facts, spec.get('keep_header', True), base_dir=base)
        fix, order_note = (None, None) if spec.get('keep_order') else T.name_order_check(doc, nearby_texts(source, a.out), ops)
        if fix:
            facts = Facts(values, meta)
            doc, ed = apply_ops(source, list(ops or []) + [fix], facts, spec.get('keep_header', True), base_dir=base)
        doc.save(a.out, clean_meta=not a.keep_meta)
        formulas, bad_math = finish_objects(ed, spec.get('ops'), a.out)
        left = untouched(doc)
    except (H.EditError, FactError) as e:
        raise SystemExit(str(e))
    stale = [(ad, t) for ad, t in left if STALE.search(t)]
    print(json.dumps({'out': os.path.abspath(a.out), 'ops': ed.count, 'unfilled': facts.unfilled,
                      'unused_facts': sorted(set(values) - facts.used),
                      'untouched': len(left), 'untouched_with_numbers': len(stale),
                      **({'fit': ed.fit_report} if getattr(ed, 'fit_report', None) else {})}, ensure_ascii=False, indent=1))
    if getattr(ed, 'fit_report', None):
        print('쪽 수는 화면 없이 어림한 값입니다 (여섯 번에 한 번쯤 한 쪽 차이가 납니다). 사용자에게 무엇을 줄였는지 알리고, 한글에서 열어 쪽 수를 확인해 달라고 합니다.')
    paras = all_paras(doc)
    note = period_notes(written_dates(doc), first_line(paras), source, a.out, '\n'.join(p.text() for p in paras if not p.touched))
    if note:
        print('\n' + note)
    note = H.many_forms_note(doc, spec.get('ops'))
    if note:
        print('\n' + note)
    if hand_masked(spec.get('ops')):
        print('\n!! 번호를 손으로 가린 명령이 있습니다. 개인정보 가리기는 redact.py 로 한다 (문서 안 미리보기 글자와 문서 정보까지 지운다). '
              '이 파일은 버리고 redact.py 로 다시 만든다. 사용자에게 답할 때 가린 원래 번호를 다시 적지 않는다.')
    if formulas:
        print('\n글에 적은 $…$ %d개를 한글 수식으로 넣었습니다.' % formulas)
    for x in bad_math:
        print('\n$ 표시를 글자 그대로 두었습니다: ' + x)
    if order_note:
        print('\n' + order_note)
    if ed.kept_seal:
        print('\n서명 표시를 남기고 그 앞에 글자를 넣은 칸: ' + ', '.join(ed.kept_seal))
    if getattr(ed, 'closed', 0):
        print('\n내용을 지운 상자의 높이를 지운 만큼 줄였습니다 (큰 빈자리가 남지 않게). 한글에서 봐 달라고 사용자에게 알립니다.')
    if ed.restyled:
        print('\n안내 문구의 색·기울임 대신 보통 글자 모양으로 넣은 곳 (모양을 그대로 두려면 명령에 "keep_style": true): ' + ', '.join(ed.restyled))
    if ed.renumbered:
        print('\n복제한 문단의 번호 기호를 앞 번호 다음 것으로 올린 곳 %d개 (뒤에 원래 있던 번호는 그대로이니 한글에서 확인)' % len(ed.renumbered))
    drop = guide_left(doc)
    if drop:
        print('\n!! 양식이 제출할 때 지우라고 한 안내가 남아 있습니다. 교사에게 미루지 말고, 아래 명령을 더해 원본에서 다시 만듭니다 (안내에 적힌 할 일은 답에서 알립니다):')
        for op, t in drop:
            print('  %s   ← "%s"' % (json.dumps(op, ensure_ascii=False), t[:60]))
    if left:
        print('\n손대지 않아 원본 글자가 그대로 남은 곳 (! 는 숫자가 들어 있어 이전 문서의 날짜·인원·연락처일 수 있는 곳):')
        order = stale + [x for x in left if x not in stale]
        for ad, t in order[:a.max_untouched]:
            t = t.replace('\n', '⏎')
            print('%s %-24s "%s"' % ('!' if STALE.search(t) else ' ', ad, t if len(t) <= 70 else t[:70] + '…'))
        if len(order) > a.max_untouched:
            print('  … 외 %d곳 (--max-untouched 로 더 볼 수 있음)' % (len(order) - a.max_untouched))


if __name__ == '__main__':
    main()

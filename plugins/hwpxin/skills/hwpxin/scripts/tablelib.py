# -*- coding: utf-8 -*-
"""표의 짜임 바꾸기: 행과 행 묶음 넣고 빼기, 열 넣고 빼기, 칸 병합·분할, 새 표 만들기.

원칙: 새 표나 칸을 처음부터 그리지 않는다. 문서에 이미 있는 칸과 표를 복제해 모양을 바꾼다.
표가 하나도 없는 문서에서만 기본 테두리 정의를 문서에 더한다.

바꿀 때마다 표의 격자(행 × 열)를 다시 계산해, 모든 자리가 정확히 한 칸으로 덮이는지 확인한다.
칸의 위치 번호(cellAddr), 표의 행·열 수, 칸 너비는 저장할 때 normalize() 가 다시 쓴다.
"""
import copy
import json
import random
import re

import hwpxlib as H


# ---------------------------------------------------------------- 격자

class Layout:
    """지금(편집이 반영된) 표의 격자. 한글과 같은 규칙으로 칸을 놓는다: 행마다 칸을 차례로, 비어 있는 첫 열부터."""

    def __init__(self, table, where=''):
        self.table = table
        self.rows = H.flatten(table.rows)
        self.pos, self.grid, self.cells, self.row_of = {}, {}, [], {}
        where = where or table.addr
        for i, r in enumerate(self.rows):
            col = 0
            for c in H.flatten(r.cells):
                while (i, col) in self.grid:
                    col += 1
                for a in range(c.rowspan):
                    for b in range(c.colspan):
                        key = (i + a, col + b)
                        if key in self.grid:
                            raise H.EditError('%s: 표의 칸이 서로 겹칩니다 (%d행 %d열).' % (where, key[0] + 1, key[1] + 1))
                        self.grid[key] = c
                self.pos[id(c)] = (i, col)
                self.row_of[id(c)] = r
                self.cells.append(c)
                col += c.colspan
        self.nrows = len(self.rows)
        if not self.nrows:
            raise H.EditError('%s: 표의 행을 모두 지울 수는 없습니다.' % where)
        self.ncols = max(j for _, j in self.grid) + 1 if self.grid else 0
        for (i, j) in self.grid:
            if i >= self.nrows:
                raise H.EditError('%s: 세로로 병합된 칸이 표 아래로 넘칩니다.' % where)
        for i in range(self.nrows):
            for j in range(self.ncols):
                if (i, j) not in self.grid:
                    raise H.EditError('%s: 표의 %d행 %d열 자리가 비었습니다 (칸 짜임이 맞지 않음).' % (where, i + 1, j + 1))

    def span(self, c):
        i, j = self.pos[id(c)]
        return i, j, i + c.rowspan - 1, j + c.colspan - 1

    def index(self, row):
        for i, r in enumerate(self.rows):
            if r is row:
                return i
        raise H.EditError('%s: 지운 행입니다.' % row.addr)

    def heights(self):
        """행마다의 높이. 세로 병합만 있는 행은 병합 칸의 높이에서 나눠 정한다."""
        hs = [None] * self.nrows
        for c in self.cells:
            if c.rowspan == 1:
                i = self.pos[id(c)][0]
                hs[i] = max(hs[i] or 0, c.height)
        for _ in range(3):
            for c in self.cells:
                if c.rowspan > 1:
                    i0, _, i1, _ = self.span(c)
                    unknown = [i for i in range(i0, i1 + 1) if hs[i] is None]
                    if unknown:
                        known = sum(hs[i] for i in range(i0, i1 + 1) if hs[i] is not None)
                        share = max((c.height - known) // len(unknown), 1)
                        for i in unknown:
                            hs[i] = share
        return [h or 1000 for h in hs]

    def col_widths(self):
        """열마다의 너비 (칸 너비로부터 열 경계를 풀어서)."""
        n = self.ncols
        b = [None] * (n + 1)
        b[0] = 0
        cons = []
        for c in self.cells:
            _, j, _, j1 = self.span(c)
            cons.append((j, j1 + 1, c.width))
        changed = True
        while changed:
            changed = False
            for a, e, w in cons:
                if b[a] is not None and b[e] is None:
                    b[e] = b[a] + w
                    changed = True
                elif b[e] is not None and b[a] is None:
                    b[a] = b[e] - w
                    changed = True
        if b[n] is None:
            b[n] = int(float(H.attr(re.search(r'<hp:sz\b[^>]*>', self.table.prefix).group(0), 'width', '0') or 0)) or 1000 * n
        # 알 수 없는 경계는 앞뒤의 아는 경계 사이를 고르게 나눈다
        j = 0
        while j < n:
            if b[j + 1] is None:
                k = j + 1
                while b[k] is None:
                    k += 1
                for t in range(j + 1, k):
                    b[t] = b[j] + (b[k] - b[j]) * (t - j) // (k - j)
                j = k
            else:
                j += 1
        ws = [b[j + 1] - b[j] for j in range(n)]
        return [max(w, 100) for w in ws]


def blank_cell(cell):
    """칸을 빈 칸으로: 첫 문단의 모양만 남기고 글자·그림·표를 비운다."""
    first = H.flatten(cell.paras)[0] if H.flatten(cell.paras) else cell.paras[0]
    own = first.own()
    m = re.search(r'<hp:run charPrIDRef="(\d+)"', own)
    xml = '%s<hp:run charPrIDRef="%s"><hp:t/></hp:run></hp:p>' % (first.open, m.group(1) if m else '0')
    p = H.Para(xml)
    p.touched = True
    cell.paras = [p]
    H.label(cell, cell.addr)
    return cell


def new_cell(src):
    c = H.clone_node(src)
    return blank_cell(c)


def set_span(c, rs=None, cs=None):
    if rs is not None:
        c.put('hp:cellSpan', 'rowSpan', rs)
    if cs is not None:
        c.put('hp:cellSpan', 'colSpan', cs)


def set_height(c, h):
    c.put('hp:cellSz', 'height', max(int(h), 1))


def table_height(table, delta):
    m = re.search(r'<hp:sz\b[^>]*\bheight="(\d+)"', table.prefix)
    if m:
        table.prefix = H.set_attr(table.prefix, 'hp:sz', 'height', max(int(m.group(1)) + int(delta), 1))


def reflow_text(cell):
    """칸 너비가 바뀌면 줄 배치 기록을 지워 한글이 다시 계산하게 한다."""
    for p in H.walk_paras(cell):
        p._changed()


def insert_cell(L, row, cell, col):
    """행에 칸을 열 순서에 맞게 끼워 넣는다 (L 은 끼우기 전의 격자)."""
    live = [c for c in H.flatten(row.cells) if id(c) in L.pos]
    nxt = next((c for c in live if L.pos[id(c)][1] > col), None)
    if nxt is not None:
        nxt.before.append(cell)
    elif live:
        last = live[-1]
        # 같은 칸 뒤에 앞서 끼운 칸들이 있으면 그 뒤에 둔다
        last.after.append(cell)
    else:
        row.cells.append(cell)


def finish(table, where):
    table.dirty = True
    return Layout(table, where)


def ensure_colw(table, L):
    if table.colw is None:
        table.colw = L.col_widths()


def keep_width(table, total):
    """열 너비를 비례로 맞춰 표 전체 너비를 total 로 둔다."""
    ws = table.colw
    s = sum(ws)
    if s <= 0 or total <= 0:
        return
    out = [max(int(round(w * total / s)), 100) for w in ws]
    out[-1] += total - sum(out)
    table.colw = out


def colmap_shift(table, at, n):
    """지금 열 번호 at 이후에 n 개 열이 생기거나(+) 없어졌다(-)."""
    out = []
    for v in table.colmap:
        if v is None:
            out.append(None)
        elif n > 0 and v > at:
            out.append(v + n)
        elif n < 0 and v >= at:
            out.append(None if v < at - n else v + n)
        else:
            out.append(v)
    table.colmap = out


# ---------------------------------------------------------------- 행

def insert_rows(table, new_rows, anchor, before=False, where='', srcs=None):
    """새 행들(복제본)을 anchor 행의 앞이나 뒤에 넣는다. 세로 병합은 자리에 맞게 늘린다.
    srcs: 복제한 원래 행들. 주면 새 칸을 원래 칸과 같은 열에 둔다."""
    L = Layout(table, where)
    m = len(new_rows)
    want = {}                              # id(새 칸) -> 놓을 열
    if srcs:
        for nr, sr in zip(new_rows, srcs):
            for nc, sc in zip(H.flatten(nr.cells), H.flatten(sr.cells)):
                if id(sc) in L.pos:
                    want[id(nc)] = L.pos[id(sc)][1]
    # 넣는 행들 안의 세로 병합은 넣는 묶음 안으로 줄인다 (묶음 밖으로 이어질 수 없다)
    for k, r in enumerate(new_rows):
        for c in H.flatten(r.cells):
            if c.rowspan > m - k:
                set_span(c, rs=m - k)
    (anchor.before if before else anchor.after).extend(new_rows)
    rows_now = H.flatten(table.rows)
    f = next(i for i, r in enumerate(rows_now) if r is new_rows[0])
    boundary = f - 1                      # 이 행(이전 격자 기준) 뒤에 들어간다
    crossing, cross_cols = [], set()
    if boundary >= 0:
        seen = set()
        for j in range(L.ncols):
            c = L.grid[(boundary, j)]
            i0, _, i1, _ = L.span(c)
            if i1 > boundary:
                cross_cols.add(j)
                if id(c) not in seen:
                    seen.add(id(c))
                    crossing.append(c)
    occ = {(k, j): None for k in range(m) for j in cross_cols}
    for k, r in enumerate(new_rows):
        col = 0
        for c in H.flatten(r.cells):
            if id(c) in want and want[id(c)] >= col:
                col = want[id(c)]
            while (k, col) in occ:
                col += 1
            for a in range(c.rowspan):
                for b in range(c.colspan):
                    key = (k + a, col + b)
                    if key in occ or col + b >= L.ncols:
                        _undo(anchor, before, new_rows)
                        raise H.EditError('%s: 넣는 행의 칸이 표의 다른 칸과 겹치거나 표 밖으로 나갑니다. 넣을 자리와 짜임이 같은 행을 복제하세요.' % where)
                    occ[key] = c
            col += c.colspan
    # 열마다 새 행 가운데 비는 행: 맨 위부터 이어져야 하고, 위 칸을 그만큼 늘려 채운다
    ext = {}
    for j in range(L.ncols):
        miss = [k for k in range(m) if (k, j) not in occ]
        if miss and miss != list(range(len(miss))):
            _undo(anchor, before, new_rows)
            raise H.EditError('%s: 넣는 행들의 짜임이 서로 맞지 않습니다 (%d열).' % (where, j + 1))
        ext[j] = len(miss)
    extend = []
    if any(ext.values()):
        if boundary < 0:
            _undo(anchor, before, new_rows)
            raise H.EditError('%s: 표 맨 위에 넣을 행에 빈 열 %s 이 있습니다.' % (where, sorted(j + 1 for j in ext if ext[j])))
        seen = set()
        for j in sorted(j for j in ext if ext[j]):
            c = L.grid[(boundary, j)]
            i0, j0, i1, j1 = L.span(c)
            if i1 != boundary or any(ext.get(x, 0) != ext[j] for x in range(j0, j1 + 1)):
                _undo(anchor, before, new_rows)
                raise H.EditError('%s: 넣을 자리의 %s열을 채울 칸이 없습니다. 병합 짜임이 같은 행을 복제하세요.'
                                  % (where, ', '.join(str(x + 1) for x in sorted(x for x in ext if ext[x]))))
            if id(c) not in seen:
                seen.add(id(c))
                extend.append((c, ext[j]))
    # 높이
    hs = []
    for r in new_rows:
        one = [c.height for c in H.flatten(r.cells) if c.rowspan == 1]
        hs.append(max(one) if one else None)
    fallback = [h for h in L.heights()]
    hs = [h if h is not None else (fallback[boundary] if boundary >= 0 else fallback[0]) for h in hs]
    for k, r in enumerate(new_rows):
        for c in H.flatten(r.cells):
            if c.rowspan > 1:
                set_height(c, sum(hs[k:k + c.rowspan]))
            elif c.height != hs[k]:
                set_height(c, hs[k])
    tot = sum(hs)
    for c in crossing:
        set_span(c, rs=c.rowspan + m)
        set_height(c, c.height + tot)
    for c, e in extend:
        set_span(c, rs=c.rowspan + e)
        set_height(c, c.height + sum(hs[:e]))
    table_height(table, tot)
    for r in new_rows:
        r.orig = None
    if boundary == L.nrows - 1 and L.nrows >= 3 and not before:
        _hand_off_bottom(L, boundary)
    try:
        L2 = finish(table, where)
    except H.EditError:
        _undo(anchor, before, new_rows)
        raise
    for r in new_rows:
        for c in H.flatten(r.cells):
            if id(c) in want and L2.pos[id(c)][1] != want[id(c)]:
                raise H.EditError('%s: 넣은 행의 칸이 원래 열에 놓이지 않습니다 (병합 짜임이 다른 자리). 넣을 자리와 짜임이 같은 행을 복제하세요.' % where)
    return L2


def _hand_off_bottom(L, last):
    """표 맨 아래에 행을 붙였으면, 원래 맨 아래 행의 칸은 바로 위 행의 테두리를 쓰게 한다
    (맨 아래의 굵은 선이 가운데에 남지 않게). 새 행은 맨 아래 행의 복제라 맨 아래 모양을 가진다."""
    for j in range(L.ncols):
        c = L.grid[(last, j)]
        up = L.grid.get((last - 1, j))
        if up is None or up is c or L.pos[id(c)] != (last, j):
            continue
        if c.rowspan == 1 and up.rowspan == 1 and c.colspan == up.colspan and L.pos[id(up)][1] == j:
            bf = H.attr(up.prefix, 'borderFillIDRef')
            if bf is not None:
                c.prefix = H.set_attr(c.prefix, 'hp:tc', 'borderFillIDRef', bf)


def _undo(anchor, before, new_rows):
    lst = anchor.before if before else anchor.after
    for r in new_rows:
        if r in lst:
            lst.remove(r)


def delete_rows(table, rows, where=''):
    """행들을 지운다. 세로 병합은 줄이고, 병합이 시작되는 행을 지우면 병합 칸을 아래 행으로 옮긴다."""
    L = Layout(table, where)
    dels = set(L.index(r) for r in rows if not r.deleted)
    if not dels:
        return L
    if len(dels) >= L.nrows:
        raise H.EditError('%s: 표의 행을 모두 지울 수는 없습니다. 표를 없애려면 표가 든 문단을 지우세요.' % where)
    hs = L.heights()
    moves = []
    for c in L.cells:
        i0, j0, i1, _ = L.span(c)
        gone = [i for i in range(i0, i1 + 1) if i in dels]
        if not gone:
            continue
        left = c.rowspan - len(gone)
        if left <= 0:
            continue
        set_span(c, rs=left)
        set_height(c, c.height - sum(hs[i] for i in gone))
        if i0 in dels:
            target = next(i for i in range(i0, i1 + 1) if i not in dels)
            moves.append((c, target, j0))
    for r in rows:
        r.deleted = True
    for c, target, j0 in moves:
        insert_cell(L, L.rows[target], c, j0)
    table_height(table, -sum(hs[i] for i in dels))
    return finish(table, where)


# ---------------------------------------------------------------- 열

class Column:
    """표의 열 하나 (주소 p3.t0.k2: 원본 표의 3번째 열)."""
    kind = 'k'

    def __init__(self, table, orig):
        self.table, self.orig = table, orig
        self.addr = '%s.k%d' % (table.addr, orig)

    def current(self):
        if self.table.colmap is None or self.orig >= len(self.table.colmap):
            raise H.EditError('%s: 그런 열이 없습니다.' % self.addr)
        j = self.table.colmap[self.orig]
        if j is None:
            raise H.EditError('%s: 지운 열입니다.' % self.addr)
        return j


class NewColumn:
    """복제해 만든 열 (as 로 이름을 붙이면 이름.r3 처럼 원본 행 번호로 그 열의 칸을 가리킨다)."""
    kind = 'k'

    def __init__(self, table, cells, owners):
        self.table, self.cells = table, cells
        self.by_row = {id(owners[id(c)]): c for c in cells}
        self.addr = table.addr + '.k+'

    def cell(self, row):
        c = self.by_row.get(id(row))
        if c is None:
            raise H.EditError('%s: 새 열에서 이 행(%s)에는 따로 만든 칸이 없습니다 (위 칸이 세로로 병합되었거나 가로로 걸친 칸).' % (self.addr, row.addr))
        return c


def insert_col(table, j, before=False, texts=None, grow=False, where=''):
    """j 열을 복제해 그 옆에 새 열을 둔다. j 열을 가로로 걸친 칸은 넓어진다."""
    L = Layout(table, where)
    ensure_colw(table, L)
    total = sum(table.colw)
    made, seen, owners = [], set(), {}
    for i in range(L.nrows):
        c = L.grid[(i, j)]
        if id(c) in seen:
            continue
        seen.add(id(c))
        _, j0, _, j1 = L.span(c)
        if j0 == j1:
            n = new_cell(c)
            # 같은 열을 여러 번 복제하면 만든 차례대로 놓인다
            (c.before if before else c.after).append(n)
            made.append(n)
            owners[id(n)] = L.row_of[id(c)]
        else:
            set_span(c, cs=c.colspan + 1)
            reflow_text(c)
    texts = texts or []
    if len(texts) > len(made):
        raise H.EditError('%s: 새 열의 칸은 %d개인데 글자는 %d개입니다.' % (where, len(made), len(texts)))
    for c, t in zip(made, texts):
        if t is not None:
            c.set_text(str(t))
    table.colw.insert(j if before else j + 1, table.colw[j])
    insert_col.last = NewColumn(table, made, owners)
    colmap_shift(table, j - 1 if before else j, 1)
    if not grow:
        keep_width(table, total)
    finish(table, where)
    return made


def delete_cols(table, cols, grow=False, where=''):
    L = Layout(table, where)
    cols = sorted(set(cols))
    if len(cols) >= L.ncols:
        raise H.EditError('%s: 표의 열을 모두 지울 수는 없습니다.' % where)
    ensure_colw(table, L)
    total = sum(table.colw)
    for c in L.cells:
        _, j0, _, j1 = L.span(c)
        k = sum(1 for j in cols if j0 <= j <= j1)
        if not k:
            continue
        if k >= c.colspan:
            c.deleted = True
        else:
            set_span(c, cs=c.colspan - k)
            reflow_text(c)
    for j in reversed(cols):
        del table.colw[j]
        colmap_shift(table, j, -1)
    if not grow:
        keep_width(table, total)
    for r in L.rows:
        if not H.flatten(r.cells):
            raise H.EditError('%s: 열을 지우면 칸이 하나도 남지 않는 행이 생깁니다.' % where)
    finish(table, where)


# ---------------------------------------------------------------- 병합·분할

def merge(table, a, b, where=''):
    """두 칸을 모서리로 하는 네모 안의 칸들을 하나로 합친다. 글자는 차례로 이어 붙인다."""
    L = Layout(table, where)
    if id(a) not in L.pos or id(b) not in L.pos:
        raise H.EditError('%s: 같은 표의 남아 있는 칸 둘을 주세요.' % where)
    r0, c0, r1, c1 = L.span(a)
    s0, d0, s1, d1 = L.span(b)
    top, left, bot, right = min(r0, s0), min(c0, d0), max(r1, s1), max(c1, d1)
    while True:          # 네모에 걸친 칸이 모두 들어오도록 넓힌다
        grown = False
        for c in L.cells:
            i0, j0, i1, j1 = L.span(c)
            if i1 >= top and i0 <= bot and j1 >= left and j0 <= right:
                if i0 < top or i1 > bot or j0 < left or j1 > right:
                    top, left, bot, right = min(top, i0), min(left, j0), max(bot, i1), max(right, j1)
                    grown = True
        if not grown:
            break
    inside = [c for c in L.cells if top <= L.span(c)[0] and L.span(c)[2] <= bot and left <= L.span(c)[1] and L.span(c)[3] <= right]
    keep = L.grid[(top, left)]
    if len(inside) == 1:
        return keep
    for i in range(top + 1, bot + 1):
        row_cells = [c for c in H.flatten(L.rows[i].cells) if c not in inside]
        if not row_cells:
            raise H.EditError('%s: 병합하면 칸이 하나도 남지 않는 행(%d행)이 생깁니다. 그 행을 지우는 편이 맞습니다.' % (where, i + 1))
    ensure_colw(table, L)
    hs = L.heights()
    moved = []
    for c in inside:
        if c is keep:
            continue
        if H.squash(c.text()):
            for p in H.flatten(c.paras):
                q = H.clone_node(p)
                q.touched = True
                moved.append(q)
        c.deleted = True
    keep.paras[-1].after.extend(moved)       # 한 목록에 나란히 (사슬로 이으면 너무 깊어진다)
    set_span(keep, rs=bot - top + 1, cs=right - left + 1)
    set_height(keep, sum(hs[top:bot + 1]))
    reflow_text(keep)
    H.label(keep, keep.addr)
    finish(table, where)
    return keep


def _parts(total, n):
    base, extra = divmod(total, n)
    return [base + (1 if k < extra else 0) for k in range(n)]


def split(table, cell, rows=None, cols=None, where=''):
    """칸을 나눈다. rows·cols 를 안 주면 병합을 풀어 낱칸으로 돌린다."""
    if rows and cols:
        raise H.EditError('%s: rows 와 cols 를 함께 쓸 수 없습니다. 두 번에 나눠 쓰세요.' % where)
    L = Layout(table, where)
    if id(cell) not in L.pos:
        raise H.EditError('%s: 지운 칸입니다.' % where)
    i0, j0, i1, j1 = L.span(cell)
    rs, cs = cell.rowspan, cell.colspan
    hs = L.heights()
    ensure_colw(table, L)
    if not rows and not cols:
        if rs == 1 and cs == 1:
            raise H.EditError('%s: 병합된 칸이 아닙니다. 나눌 수를 rows 나 cols 로 주세요.' % where)
        set_span(cell, rs=1, cs=1)
        set_height(cell, hs[i0])
        reflow_text(cell)
        same_row = []
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                if (i, j) == (i0, j0):
                    continue
                n = new_cell(cell)
                set_height(n, hs[i])
                if i == i0:
                    same_row.append(n)
                else:
                    insert_cell(L, L.rows[i], n, j)
        cell.after[0:0] = same_row
        finish(table, where)
        return
    if cols:
        n = int(cols)
        if n < 2:
            raise H.EditError('%s: cols 는 2 이상입니다.' % where)
        if n <= cs:
            sizes = _parts(cs, n)
            set_span(cell, cs=sizes[0])
            reflow_text(cell)
            pieces = []
            for s in sizes[1:]:
                p = new_cell(cell)
                set_span(p, cs=s)
                pieces.append(p)
            cell.after[0:0] = pieces
        else:
            extra = n - cs
            for c in L.cells:          # 마지막 열을 가로지르는 다른 칸은 넓힌다
                if c is cell:
                    continue
                _, a, _, b = L.span(c)
                if a <= j1 <= b:
                    set_span(c, cs=c.colspan + extra)
            w = table.colw[j1]
            table.colw[j1:j1 + 1] = _parts(w, extra + 1)
            colmap_shift(table, j1, extra)
            set_span(cell, cs=1)
            reflow_text(cell)
            pieces = [new_cell(cell) for _ in range(n - 1)]
            for p in pieces:
                set_span(p, cs=1)
            cell.after[0:0] = pieces
        finish(table, where)
        return
    n = int(rows)
    if n < 2:
        raise H.EditError('%s: rows 는 2 이상입니다.' % where)
    if n <= rs:
        sizes = _parts(rs, n)
        set_span(cell, rs=sizes[0])
        set_height(cell, sum(hs[i0:i0 + sizes[0]]))
        at = i0 + sizes[0]
        for s in sizes[1:]:
            p = new_cell(cell)
            set_span(p, rs=s)
            set_height(p, sum(hs[at:at + s]))
            insert_cell(L, L.rows[at], p, j0)
            at += s
        finish(table, where)
        return
    # 행이 모자라면 칸의 마지막 행 아래에 새 행을 만든다
    extra = n - rs
    last = L.rows[i1]
    h_new = max(cell.height // n, 500)
    new_rows = []
    for _ in range(extra):
        r = copy.deepcopy(last)
        r.cells, r.before, r.after, r.deleted, r.orig = [], [], [], False, None
        H.label(r, last.addr + '+')
        new_rows.append(r)
    for c in L.cells:
        if c is cell:
            continue
        a, _, b, _ = L.span(c)
        if a <= i1 <= b:
            set_span(c, rs=c.rowspan + extra)
            set_height(c, c.height + h_new * extra)
    set_span(cell, rs=1)
    set_height(cell, hs[i0] if rs == 1 else hs[i0])
    at = i0 + 1
    for i in range(1, rs):
        p = new_cell(cell)
        set_span(p, rs=1)
        set_height(p, hs[i0 + i])
        insert_cell(L, L.rows[i0 + i], p, j0)
    for r in new_rows:
        p = new_cell(cell)
        set_span(p, rs=1)
        set_height(p, h_new)
        r.cells.append(p)
        H.label(p, r.addr + '.c0')
    last.after[0:0] = new_rows
    for r in new_rows:
        r.lead = last.lead if last.lead.strip() == '' else ''
    table_height(table, h_new * extra)
    finish(table, where)


# ---------------------------------------------------------------- 저장할 때

def normalize(table):
    """칸 위치 번호, 행·열 수, 칸 너비를 지금 짜임에 맞게 쓴다 (몇 번 불려도 결과가 같다)."""
    L = Layout(table)
    for c in L.cells:
        i, j = L.pos[id(c)]
        c.put('hp:cellAddr', 'colAddr', j)
        c.put('hp:cellAddr', 'rowAddr', i)
    table.prefix = H.set_attr(table.prefix, 'hp:tbl', 'rowCnt', L.nrows)
    table.prefix = H.set_attr(table.prefix, 'hp:tbl', 'colCnt', L.ncols)
    if table.colw is not None:
        if len(table.colw) != L.ncols:
            raise H.EditError('%s: 열 너비 계산이 맞지 않습니다 (%d / %d).' % (table.addr, len(table.colw), L.ncols))
        for c in L.cells:
            _, j, _, j1 = L.span(c)
            w = sum(table.colw[j:j1 + 1])
            if c.width != w:
                c.put('hp:cellSz', 'width', w)
                reflow_text(c)
        table.prefix = H.set_attr(table.prefix, 'hp:sz', 'width', sum(table.colw))


# ---------------------------------------------------------------- 새 표

def _visible(header, bf_id):
    m = re.search(r'<hh:borderFill id="%s"[^>]*>(.*?)</hh:borderFill>' % re.escape(str(bf_id)), header, re.S)
    if not m:
        return False
    return bool(re.search(r'<hh:(?:left|right|top|bottom)Border type="(?!NONE)', m.group(1)))


def _fill_of(header, bf_id):
    m = re.search(r'<hh:borderFill id="%s"[^>]*>(.*?)</hh:borderFill>' % re.escape(str(bf_id)), header, re.S)
    if not m:
        return ''
    f = re.search(r'faceColor="([^"]*)"', m.group(1))
    return f.group(1).lower() if f and f.group(1).lower() not in ('none', '#ffffff') else ''


def _holder(doc, table):
    """표가 든 문단."""
    for sec in doc.sections:
        for top in sec.paras:
            for p in H.walk_paras(top):
                if any(t is table for t in p.tables):
                    return p
    return None


def pick_model(doc):
    """새 표의 본으로 삼을 표: 테두리가 보이고, 병합이 적고, 행·열이 여럿인 최상위 표."""
    header = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
    best, score = None, -1
    tops = set()
    for sec in doc.sections:
        for p in sec.paras:
            for t in p.tables:
                tops.add(id(t))
    for sec in doc.sections:
        for p in sec.paras:
            for t in H.walk_tables(p):
                try:
                    L = Layout(t)
                except H.EditError:
                    continue
                if L.nrows < 2 or L.ncols < 2:
                    continue
                vis = sum(_visible(header, H.attr(c.prefix, 'borderFillIDRef', '')) for c in L.cells) / len(L.cells)
                if vis < 0.5:
                    continue
                unit = sum(1 for c in L.cells if c.rowspan == 1 and c.colspan == 1) / len(L.cells)
                s = unit + vis + (0.5 if id(t) in tops else 0) + min(L.nrows, 6) / 20.0
                if s > score:
                    best, score = t, s
    return best


def _pick(L, rows_or_cols, kind):
    """본 표에서 위치 종류(앞·가운데·끝)마다 쓸 행 또는 열 번호."""
    n = rows_or_cols
    first, last = 0, n - 1
    if n <= 2:
        mid = last
    else:
        # 낱칸이 가장 많은 가운데 행(열)
        def units(k):
            if kind == 'r':
                return sum(1 for j in range(L.ncols) if L.grid[(k, j)].rowspan == 1 and L.grid[(k, j)].colspan == 1)
            return sum(1 for i in range(L.nrows) if L.grid[(i, k)].rowspan == 1 and L.grid[(i, k)].colspan == 1)
        mid = max(range(1, n - 1), key=lambda k: (units(k), -k))
    return first, mid, last


def _cell_style(c):
    first = H.flatten(c.paras)[0] if H.flatten(c.paras) else None
    own = first.own() if first else ''
    m = re.search(r'<hp:run charPrIDRef="(\d+)"', own)
    return (H.attr(c.prefix, 'borderFillIDRef', ''), H.attr(first.open, 'paraPrIDRef', '') if first else '', m.group(1) if m else '')


def _text_width(doc, anchor):
    """새 표가 들어갈 자리의 너비."""
    for t, r, c in doc.cells():
        for p in H.walk_paras(c):
            if p is anchor:
                return max(c.width - 1020, 2000)
    sec_xml = doc.sections[0].raw
    now = doc.sections[0].paras[0].own() if doc.sections[0].paras else ''      # 쪽 여백을 바꿨으면 바꾼 값으로
    m = re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"[^>]*>.*?<hp:margin\b[^>]*>', now, re.S) or \
        re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"[^>]*>.*?<hp:margin\b[^>]*>', sec_xml, re.S)
    if m:
        tag = re.search(r'<hp:margin\b[^>]*>', m.group(0)).group(0)
        w = int(m.group(1)) - int(H.attr(tag, 'left', '0')) - int(H.attr(tag, 'right', '0')) - int(H.attr(tag, 'gutter', '0'))
        land = re.search(r'<hp:pagePr\b[^>]*\blandscape="NARROWLY"', m.group(0))
        if land:
            h = re.search(r'<hp:pagePr\b[^>]*\bheight="(\d+)"', m.group(0))
            if h:
                w = int(h.group(1)) - int(H.attr(tag, 'left', '0')) - int(H.attr(tag, 'right', '0'))
        first = doc.sections[0].paras[0].own() if doc.sections[0].paras else ''
        col = re.search(r'<hp:colPr\b[^>]*\bcolCount="(\d+)"[^>]*>', first) or re.search(r'<hp:colPr\b[^>]*\bcolCount="(\d+)"[^>]*>', sec_xml)
        if col and int(col.group(1)) > 1:             # 다단 편집이면 한 단의 너비
            n = int(col.group(1))
            gap = int(H.attr(col.group(0), 'sameGap', '0') or 0)
            w = (w - gap * (n - 1)) // n
        return max(w - 600, 5000)
    return 42000


SPLIT_ROWS = 10     # 이 행 수 이상인 새 표는 쪽을 넘어 나뉘게 만든다
ROW_H = 2400        # 새 표 한 행의 기본 높이 (HWPUNIT, 글자 한 줄과 여백)

BASIC_BF = ('<hh:borderFill id="%d" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
            '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>'
            '<hh:leftBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:rightBorder type="SOLID" width="0.12 mm" color="#000000"/>'
            '<hh:topBorder type="SOLID" width="0.12 mm" color="#000000"/><hh:bottomBorder type="SOLID" width="0.12 mm" color="#000000"/>'
            '<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>%s</hh:borderFill>')
BASIC_FILL = '<hc:fillBrush><hc:winBrush faceColor="#E7E6E6" hatchColor="#999999" alpha="0"/></hc:fillBrush>'


def _basic_borderfills(doc):
    """기본 표 테두리(보통 칸, 머리 칸) 정의를 문서에 더하고 그 번호를 돌려준다."""
    if getattr(doc, '_basic_bf', None):
        return doc._basic_bf
    name = 'Contents/header.xml'
    if name not in doc.files:
        raise H.EditError('문서에 header.xml 이 없어 표 테두리를 만들 수 없습니다.')
    header = doc.files[name].decode('utf-8')
    m = re.search(r'<hh:borderFills itemCnt="(\d+)">', header)
    if not m or '</hh:borderFills>' not in header:
        raise H.EditError('문서의 테두리 목록을 찾지 못해 표를 만들 수 없습니다.')
    ids = [int(x) for x in re.findall(r'<hh:borderFill id="(\d+)"', header)]
    a = max(ids + [0]) + 1
    fill = BASIC_FILL if 'xmlns:hc=' in header[:3000] else ''
    add = BASIC_BF % (a, '') + BASIC_BF % (a + 1, fill)
    header = header.replace('</hh:borderFills>', add + '</hh:borderFills>', 1)
    header = header.replace(m.group(0), '<hh:borderFills itemCnt="%d">' % (int(m.group(1)) + 2), 1)
    doc.files[name] = header.encode('utf-8')
    doc._basic_bf = (str(a), str(a + 1))
    return doc._basic_bf


def _base_style(doc):
    header = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
    m = re.search(r'<hh:style id="0"[^>]*>', header)
    pp, cp = (H.attr(m.group(0), 'paraPrIDRef', '0'), H.attr(m.group(0), 'charPrIDRef', '0')) if m else ('0', '0')
    # 바탕글이 없는 모양을 가리키는 문서도 있다: 그때는 실제로 있는 첫 모양을 쓴다
    paras = re.findall(r'<hh:paraPr id="(\d+)"', header)
    chars = re.findall(r'<hh:charPr id="(\d+)"', header)
    if paras and pp not in paras:
        pp = paras[0]
    if chars and cp not in chars:
        cp = chars[0]
    return pp, cp


def _zorder(doc):
    z = 0
    for sec in doc.sections:
        for v in re.findall(r'\bzOrder="(\d+)"', sec.raw):
            z = max(z, int(v))
    doc._z = max(getattr(doc, '_z', 0), z) + 1
    return doc._z


BASIC_TBL = ('<hp:tbl id="%(id)d" zOrder="%(z)d" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
             'dropcapstyle="None" pageBreak="CELL" repeatHeader="1" rowCnt="%(R)d" colCnt="%(C)d" cellSpacing="0" '
             'borderFillIDRef="%(bf)s" noAdjust="0"><hp:sz width="%(W)d" widthRelTo="ABSOLUTE" height="%(H)d" heightRelTo="ABSOLUTE" protect="0"/>'
             '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
             'horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
             '<hp:outMargin left="283" right="283" top="283" bottom="283"/><hp:inMargin left="510" right="510" top="141" bottom="141"/>')
BASIC_TC = ('<hp:tc name="" header="%(head)d" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="%(bf)s">'
            '<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="CENTER" linkListIDRef="0" linkListNextIDRef="0" '
            'textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0"><hp:p id="2147483648" paraPrIDRef="%(pp)s" styleIDRef="0" '
            'pageBreak="0" columnBreak="0" merged="0"><hp:run charPrIDRef="%(cp)s"><hp:t/></hp:run></hp:p></hp:subList>'
            '<hp:cellAddr colAddr="%(c)d" rowAddr="%(r)d"/><hp:cellSpan colSpan="1" rowSpan="1"/><hp:cellSz width="%(w)d" height="%(h)d"/>'
            '<hp:cellMargin left="510" right="510" top="141" bottom="141"/></hp:tc>')


def build_table(doc, anchor, nrows, ncols, like=None, head=None, widths=None, where=''):
    """새 표가 든 문단을 만든다 (문서에 넣지는 않는다). like: 본으로 삼을 표 (None 이면 고른다, 'basic' 이면 기본 표)."""
    if nrows < 1 or ncols < 1 or nrows * ncols > 2000:
        raise H.EditError('%s: 행과 열은 1 이상이고, 칸은 2000개 이하여야 합니다.' % where)
    model = None if like == 'basic' else (like or pick_model(doc))
    total = _text_width(doc, anchor)
    ratio = widths or [1] * ncols
    if len(ratio) != ncols or any((not isinstance(x, (int, float))) or x <= 0 for x in ratio):
        raise H.EditError('%s: widths 는 열 수(%d)만큼의 양수 목록입니다.' % (where, ncols))
    rows_xml = []
    if model is None:
        body, headbf = _basic_borderfills(doc)
        pp, cp = _base_style(doc)
        head = 1 if head is None else int(head)
        cw = _scale([float(x) for x in ratio], total)
        h = 2400
        for i in range(nrows):
            cells = ''.join(BASIC_TC % {'head': 1 if i < head else 0, 'bf': headbf if i < head else body, 'pp': pp, 'cp': cp,
                                        'c': j, 'r': i, 'w': cw[j], 'h': h} for j in range(ncols))
            rows_xml.append('<hp:tr>%s</hp:tr>' % cells)
        prefix = BASIC_TBL % {'id': random.randint(1000000000, 2100000000), 'z': _zorder(doc), 'R': nrows, 'C': ncols,
                              'bf': body, 'W': sum(cw), 'H': h * nrows}
        holder_open = '<hp:p id="0" paraPrIDRef="%s" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">' % pp
        run_cp = cp
        source = '기본 표'
    else:
        L = Layout(model, where)
        header = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
        rpos = _pick(L, L.nrows, 'r')
        cpos = _pick(L, L.ncols, 'c')
        top_style = [_cell_style(L.grid[(0, j)]) for j in range(L.ncols)]
        mid_style = [_cell_style(L.grid[(rpos[1], j)]) for j in range(L.ncols)]
        if head is None:
            fills_top = [_fill_of(header, s[0]) for s in top_style]
            fills_mid = [_fill_of(header, s[0]) for s in mid_style]
            head = 1 if (top_style != mid_style and (any(fills_top) != any(fills_mid) or
                                                     [s[2] for s in top_style] != [s[2] for s in mid_style])) else 0
        head = int(head)
        hs = L.heights()
        width = sum(model.colw) if model.colw else int(float(H.attr(re.search(r'<hp:sz\b[^>]*>', model.prefix).group(0), 'width', '0') or 0)) or sum(L.col_widths())
        holder = _holder(doc, model)
        # 표 너비는 들어갈 자리(본문 한 단 또는 칸)의 너비를 따른다
        cw = _scale([float(x) for x in ratio], total)
        for i in range(nrows):
            if i < head:
                rk = 0
            elif i == nrows - 1 and nrows > 1:
                rk = rpos[2]
            else:
                rk = rpos[1] if (head or i > 0) else (rpos[1] if L.nrows > 1 else 0)
            if head == 0 and i == 0 and nrows > 1 and top_style == mid_style:
                rk = 0
            cells = []
            for j in range(ncols):
                ck = cpos[0] if j == 0 else (cpos[2] if j == ncols - 1 else cpos[1])
                t = L.grid[(rk, ck)]
                c = copy.deepcopy(t)
                c.before, c.after, c.deleted = [], [], False
                blank_cell(c)
                for p in H.walk_paras(c):
                    p.parts = [H.fresh_ids(x) if isinstance(x, str) else x for x in p.parts]
                set_span(c, 1, 1)
                c.put('hp:cellAddr', 'colAddr', j)
                c.put('hp:cellAddr', 'rowAddr', i)
                c.put('hp:cellSz', 'width', cw[j])
                # 행 높이는 한 줄 높이 정도로 둔다 (본 표의 큰 답 칸 높이를 물려받지 않게). 글이 길면 한글이 늘린다
                set_height(c, min(hs[rk] if t.rowspan == 1 else max(t.height // t.rowspan, 1000), ROW_H))
                cells.append(c.xml())
            rows_xml.append('<hp:tr>%s</hp:tr>' % ''.join(cells))
        prefix = re.sub(r'<hp:caption\b.*?</hp:caption>', '', model.prefix, flags=re.S)
        prefix = H.fresh_ids(prefix)
        prefix = H.set_attr(prefix, 'hp:tbl', 'rowCnt', nrows)
        prefix = H.set_attr(prefix, 'hp:tbl', 'colCnt', ncols)
        prefix = H.set_attr(prefix, 'hp:tbl', 'zOrder', _zorder(doc))
        prefix = H.set_attr(prefix, 'hp:sz', 'width', sum(cw))
        prefix = H.set_attr(prefix, 'hp:sz', 'height', min(hs[0], ROW_H) * nrows)
        if holder is not None:
            holder_open = holder.open
            before = ''
            for part in holder.parts:
                if part is model:
                    break
                if isinstance(part, str):
                    before += part
            runs = re.findall(r'<hp:run charPrIDRef="(\d+)"', before)
            run_cp = runs[-1] if runs else '0'
        else:
            holder_open = anchor.open
            run_cp = '0'
        source = model.addr
    if nrows >= SPLIT_ROWS:
        # 글자처럼 취급하는 표는 쪽을 넘어 나뉘지 않는다. 행이 많은 표는 본문과 함께 흐르며 나뉘게 둔다
        pos = re.search(r'<hp:pos\b[^>]*/>', prefix)
        if pos:
            new = pos.group(0)
            for k, v in (('treatAsChar', '0'), ('flowWithText', '1'), ('allowOverlap', '0'), ('vertRelTo', 'PARA'),
                         ('horzRelTo', 'COLUMN'), ('vertAlign', 'TOP'), ('horzAlign', 'LEFT'), ('vertOffset', '0'), ('horzOffset', '0')):
                new = re.sub(r'\b%s="[^"]*"' % k, '%s="%s"' % (k, v), new)
            prefix = prefix.replace(pos.group(0), new, 1)
        prefix = H.set_attr(prefix, 'hp:tbl', 'pageBreak', 'CELL')
        prefix = H.set_attr(prefix, 'hp:tbl', 'repeatHeader', '1')
    holder_open = re.sub(r'\bid="\d+"', 'id="0"', holder_open, count=1)
    holder_open = re.sub(r'\bpageBreak="1"', 'pageBreak="0"', holder_open)
    table_xml = prefix + ''.join(rows_xml) + '</hp:tbl>'
    para_xml = '%s<hp:run charPrIDRef="%s">%s<hp:t/></hp:run></hp:p>' % (holder_open, run_cp, table_xml)
    p = H.Para(para_xml)
    p.touched = True
    for q in H.walk_paras(p):
        q.touched = True
    return p, source


def _scale(ratio, total):
    s = sum(ratio)
    out = [max(int(total * r / s), 300) for r in ratio]
    out[-1] += int(total) - sum(out)
    return out


# ---------------------------------------------------------------- 정렬

TOTAL_ROW = re.compile(r'^(?:합계|총계|총합계|소계|계|누계|총액|합)$')
DATE_KEY = re.compile(r'(\d{4})\s*[.년\-/]\s*(\d{1,2})\s*[.월\-/]\s*(\d{1,2})')
NUM_KEY = re.compile(r'^[\(\[△▲\-−+]?\s*\d[\d,]*(?:\.\d+)?')


def sort_value(text):
    """칸 글자를 비교할 값으로: ('date', …), ('num', …), ('text', …), 빈 칸은 None."""
    t = ' '.join(text.split())
    if not t:
        return None
    m = DATE_KEY.search(t)
    if m:
        return ('date', (int(m.group(1)), int(m.group(2)), int(m.group(3))))
    m = NUM_KEY.match(t)
    if m:
        s = m.group(0)
        neg = s.lstrip()[:1] in '△▲-−(' 
        v = float(re.sub(r'[^\d.]', '', s) or 0)
        return ('num', -v if neg else v)
    return ('text', H.squash(t))


def sort_rows(table, rows, keys, renumber=None, where=''):
    """rows(이어진 행들)의 칸 내용을 keys 순서로 바꾼다. 행과 칸의 모양(테두리·병합)은 제자리에 둔다.
    keys: [(열 번호, 내림차순 여부)]. renumber: 정렬 뒤 1, 2, 3… 으로 다시 매길 열 번호."""
    L = Layout(table, where)
    idx = sorted(L.index(r) for r in rows)
    if idx != list(range(idx[0], idx[-1] + 1)):
        raise H.EditError('%s: 정렬할 행은 이어져 있어야 합니다.' % where)
    if len(idx) < 2:
        return
    i0, i1 = idx[0], idx[-1]
    rows = [L.rows[i] for i in idx]
    shape = None
    for i, r in zip(idx, rows):
        for j in range(L.ncols):
            c = L.grid[(i, j)]
            a, _, b, _ = L.span(c)
            if a != i or b != i:
                raise H.EditError('%s: 정렬할 범위(%d~%d행)에 세로로 병합된 칸이 있어 정렬할 수 없습니다. 병합이 없는 행만 범위로 주세요.'
                                  % (where, i0 + 1, i1 + 1))
        sig = [(L.pos[id(c)][1], c.colspan) for c in H.flatten(r.cells)]
        if shape is None:
            shape = sig
        elif sig != shape:
            raise H.EditError('%s: %d행의 칸 짜임이 다른 행과 달라 정렬할 수 없습니다 (가로 병합이 다름).' % (where, i + 1))
        first = next((c.text() for c in H.flatten(r.cells) if H.squash(c.text())), '')
        if TOTAL_ROW.match(H.squash(first)):
            raise H.EditError('%s: %d행은 "%s" 행입니다. 합계 행은 정렬 범위에서 빼 주세요.' % (where, i + 1, ' '.join(first.split())))
    col_of = {}
    for k, (j, _) in enumerate(shape):
        col_of[j] = k
    for j, _ in keys:
        if j not in col_of:
            raise H.EditError('%s: 기준 열 %d 이 이 행들에 따로 있는 칸이 아닙니다 (가로 병합 안쪽이거나 표 밖). 열 번호는 read_hwpx.py --full 의 "열N" 입니다.' % (where, j))
    cells = [H.flatten(r.cells) for r in rows]
    vals = [[sort_value(cs[col_of[j]].text()) for j, _ in keys] for cs in cells]
    # 열마다 비교 방식: 빈 칸이 아닌 값이 모두 숫자(날짜)이면 그 값으로, 아니면 글자로
    kinds = []
    for k in range(len(keys)):
        ks = set(v[k][0] for v in vals if v[k] is not None)
        kinds.append(ks.pop() if len(ks) == 1 else 'text')

    def key_of(pos):
        out = []
        for k, (j, desc) in enumerate(keys):
            v = vals[pos][k]
            if v is None:
                out.append((1, 0))                    # 빈 칸은 늘 뒤로
                continue
            x = v[1] if v[0] == kinds[k] else H.squash(cells[pos][col_of[j]].text())
            if kinds[k] == 'text':
                x = str(x)
            out.append((0, _Rev(x) if desc else x))
        return out
    order = sorted(range(len(rows)), key=key_of)
    if order == list(range(len(rows))):
        return order
    moved = [[c.paras for c in cs] for cs in cells]
    for pos, src in enumerate(order):
        for c, paras in zip(cells[pos], moved[src]):
            c.paras = paras
            for p in H.flatten(paras):
                p.touched = True
            H.label(c, c.addr)
    if renumber is not None:
        if renumber not in col_of:
            raise H.EditError('%s: 번호를 다시 매길 열 %d 이 이 행들에 따로 있는 칸이 아닙니다.' % (where, renumber))
        start = None
        for cs in cells:
            v = sort_value(cs[col_of[renumber]].text())
            if v and v[0] == 'num':
                start = int(v[1]) if start is None else min(start, int(v[1]))
        start = 1 if start is None else start
        for k, cs in enumerate(cells):
            cs[col_of[renumber]].set_text(str(start + k))
    return order


class _Rev:
    """내림차순 비교용."""
    def __init__(self, v):
        self.v = v

    def __lt__(self, other):
        return self.v > other.v

    def __eq__(self, other):
        return self.v == other.v


# ---------------------------------------------------------------- 글자 정렬

ALIGN = {'left': 'LEFT', 'center': 'CENTER', 'right': 'RIGHT', 'justify': 'JUSTIFY', 'distribute': 'DISTRIBUTE',
         '왼쪽': 'LEFT', '가운데': 'CENTER', '오른쪽': 'RIGHT', '양쪽': 'JUSTIFY', '배분': 'DISTRIBUTE'}
VALIGN = {'top': 'TOP', 'center': 'CENTER', 'middle': 'CENTER', 'bottom': 'BOTTOM', '위': 'TOP', '가운데': 'CENTER', '아래': 'BOTTOM'}


def para_with_align(doc, pp_id, horizontal):
    """pp_id 문단 모양에서 가로 정렬만 horizontal 인 문단 모양 번호. 같은 것이 있으면 빌리고, 없으면 하나 더한다."""
    name = 'Contents/header.xml'
    header = doc.files[name].decode('utf-8')
    m = re.search(r'<hh:paraPr id="%s"[^>]*>.*?</hh:paraPr>' % re.escape(str(pp_id)), header, re.S)
    if not m:
        raise H.EditError('문단 모양 %s 을 찾지 못했습니다.' % pp_id)
    src = m.group(0)
    cur = re.search(r'<hh:align\b[^>]*\bhorizontal="([A-Z_]+)"', src)
    if cur and cur.group(1) == horizontal:
        return str(pp_id)
    want = re.sub(r'(<hh:align\b[^>]*\bhorizontal=")[A-Z_]+(")', lambda x: x.group(1) + horizontal + x.group(2), src)
    if want == src:
        raise H.EditError('문단 모양 %s 에 정렬 항목이 없습니다.' % pp_id)
    body = lambda x: re.sub(r'^<hh:paraPr id="\d+"', '<hh:paraPr id=""', x)
    key = body(want)
    for other in re.finditer(r'<hh:paraPr id="(\d+)"[^>]*>.*?</hh:paraPr>', header, re.S):
        if body(other.group(0)) == key:
            return other.group(1)
    ids = [int(x) for x in re.findall(r'<hh:paraPr id="(\d+)"', header)]
    new_id = max(ids) + 1
    new = re.sub(r'^<hh:paraPr id="\d+"', '<hh:paraPr id="%d"' % new_id, want)
    cnt = re.search(r'<hh:paraProperties itemCnt="(\d+)">', header)
    if not cnt or '</hh:paraProperties>' not in header:
        raise H.EditError('문서의 문단 모양 목록을 찾지 못해 정렬을 바꿀 수 없습니다.')
    header = header.replace('</hh:paraProperties>', new + '</hh:paraProperties>', 1)
    header = header.replace(cnt.group(0), '<hh:paraProperties itemCnt="%d">' % (int(cnt.group(1)) + 1), 1)
    doc.files[name] = header.encode('utf-8')
    return str(new_id)


def align_paras(doc, paras, horizontal):
    n = 0
    for p in paras:
        pp = H.attr(p.open, 'paraPrIDRef')
        if pp is None:
            continue
        new = para_with_align(doc, pp, horizontal)
        if new != pp:
            p.open = H.set_attr(p.open, 'hp:p', 'paraPrIDRef', new)
            p.parts = [H.LINESEG_RE.sub('', x) if isinstance(x, str) else x for x in p.parts]
            n += 1
    return n


def char_with_shade(doc, cp_id, color):
    """cp_id 글자 모양에서 글자 배경색(형광펜)만 color 인 글자 모양 번호. color 가 'none' 이면 배경을 없앤다."""
    name = 'Contents/header.xml'
    header = doc.files[name].decode('utf-8')
    m = re.search(r'<hh:charPr id="%s"[^>]*>.*?</hh:charPr>' % re.escape(str(cp_id)), header, re.S)
    if not m:
        raise H.EditError('글자 모양 %s 을 찾지 못했습니다.' % cp_id)
    src = m.group(0)
    head = re.match(r'<hh:charPr\b[^>]*>', src).group(0)
    if 'shadeColor=' in head:
        new_head = re.sub(r'\bshadeColor="[^"]*"', 'shadeColor="%s"' % color, head)
    else:
        new_head = head[:-1] + ' shadeColor="%s">' % color
    if new_head == head:
        return str(cp_id)
    want = new_head + src[len(head):]
    body = lambda x: re.sub(r'^<hh:charPr id="\d+"', '<hh:charPr id=""', x)
    key = body(want)
    for other in re.finditer(r'<hh:charPr id="(\d+)"[^>]*>.*?</hh:charPr>', header, re.S):
        if body(other.group(0)) == key:
            return other.group(1)
    new_id = max(int(x) for x in re.findall(r'<hh:charPr id="(\d+)"', header)) + 1
    new = re.sub(r'^<hh:charPr id="\d+"', '<hh:charPr id="%d"' % new_id, want)
    cnt = re.search(r'<hh:charProperties itemCnt="(\d+)">', header)
    if not cnt or '</hh:charProperties>' not in header:
        raise H.EditError('문서의 글자 모양 목록을 찾지 못해 표시할 수 없습니다.')
    header = header.replace('</hh:charProperties>', new + '</hh:charProperties>', 1)
    header = header.replace(cnt.group(0), '<hh:charProperties itemCnt="%d">' % (int(cnt.group(1)) + 1), 1)
    doc.files[name] = header.encode('utf-8')
    return str(new_id)


def shade_paras(doc, paras, color):
    """문단들의 글자(표·글상자 속 글자는 빼고 그 문단 자신의 글자) 배경색을 바꾼다. 바꾼 문단 수."""
    cache, n = {}, 0
    def swap(m):
        old = m.group(1)
        if old not in cache:
            cache[old] = char_with_shade(doc, old, color)
        return m.group(0).replace('charPrIDRef="%s"' % old, 'charPrIDRef="%s"' % cache[old])
    for p in paras:
        before = list(p.parts)
        p.parts = [re.sub(r'<hp:run\b[^>]*\bcharPrIDRef="(\d+)"', swap, x) if isinstance(x, str) else x for x in p.parts]
        if p.parts != before:
            p.touched = True
            n += 1
    return n


def shade_text(doc, paras, find, color):
    """문단에서 find 글자에만 배경색을 칠한다. 글자 칸을 그 글자 앞·뒤로 나눈다.
    글자가 여러 칸에 걸치거나 칸 안에 다른 표시가 섞여 나눌 수 없으면 그 칸 전체를 칠한다. 칠한 곳 수."""
    cache, n = {}, 0
    def shaded(old):
        if old not in cache:
            cache[old] = char_with_shade(doc, old, color)
        return cache[old]
    key = H.esc(find)
    run = re.compile(r'(<hp:run\b[^>]*\bcharPrIDRef=")(\d+)("[^>]*>)<hp:t>([^<]*)</hp:t></hp:run>')
    def split(m):
        nonlocal n
        head, cp, tail, text = m.groups()
        if key not in text:
            return m.group(0)
        out = []
        for i, piece in enumerate(text.split(key)):
            if i:
                out.append('%s%s%s<hp:t>%s</hp:t></hp:run>' % (head, shaded(cp), tail, key))
                n += 1
            if piece:
                out.append('%s%s%s<hp:t>%s</hp:t></hp:run>' % (head, cp, tail, piece))
        return ''.join(out)
    for p in paras:
        before = list(p.parts)
        p.parts = [run.sub(split, x) if isinstance(x, str) else x for x in p.parts]
        if p.parts != before:
            p.touched = True
        elif re.sub(r'\s+', '', find) in re.sub(r'\s+', '', p.text()):
            n += shade_paras(doc, [p], color)          # 나눌 수 없는 모양이면 문단째
    return n


def align_cells(doc, cells, horizontal=None, vertical=None):
    n = 0
    for c in cells:
        if horizontal:
            n += align_paras(doc, H.flatten(c.paras), horizontal)
        if vertical and H.attr(re.search(r'<hp:subList\b[^>]*>', c.prefix).group(0), 'vertAlign') != vertical:
            c.prefix = H.set_attr(c.prefix, 'hp:subList', 'vertAlign', vertical)
            n += 1
    return n


# ---------------------------------------------------------------- 글자 크기·자간·장평·줄 간격

SHAPE_RANGE = {'size': (1, 4096, '글자 크기(pt)'), 'spacing': (-50, 50, '자간(%)'),
               'ratio': (50, 200, '장평(%)'), 'line': (0, 500, '줄 간격(%)'),
               'before': (0, 100, '문단 위 간격(pt)'), 'after': (0, 100, '문단 아래 간격(pt)')}


def shape_value(key, v):
    """명령에 적힌 값을 (상대인지, 숫자) 로. 숫자는 그 값으로, "+1"·"-5" 같은 글자는 지금 값에 더하고, "50%" 는 지금 값의 50% 로 한다."""
    lo, hi, label = SHAPE_RANGE[key]
    if isinstance(v, str) and v.strip().endswith('%'):
        try:
            n = float(v.strip()[:-1])
        except ValueError:
            raise H.EditError('%s 의 비율은 "50%%" 처럼 적습니다 (받은 값: %r).' % (label, v))
        if not 0 <= n <= 400:
            raise H.EditError('%s 의 비율은 0%%~400%% 사이입니다 (받은 값: %r).' % (label, v))
        return 'pct', n
    rel = isinstance(v, str) and v.strip()[:1] in '+-' and v.strip() != ''
    try:
        n = float(str(v).strip())
    except ValueError:
        raise H.EditError('%s 은 숫자여야 합니다 (받은 값: %r).' % (label, v))
    if isinstance(v, bool) or (not rel and not lo <= n <= hi):
        raise H.EditError('%s 은 %s~%s 사이입니다 (받은 값: %r).' % (label, lo, hi, v))
    return rel, n


# 이보다 더 줄이면 글이 눈에 띄게 찌그러지거나 읽기 어렵다. 사용자가 그래도 좋다고 했을 때만("force") 넘는다.
SHAPE_FLOOR = {'spacing': lambda cur: -10, 'ratio': lambda cur: 90,
               'size': lambda cur: max(8, cur * 0.8), 'line': lambda cur: max(100, cur - 30)}
SHAPE_WHY = {'spacing': '자간을 -10% 보다 더 좁히면 글자가 붙어 보입니다',
             'ratio': '장평을 90% 보다 더 줄이면 글자가 홀쭉해 보입니다',
             'size': '글자를 지금 크기의 80% 아래나 8pt 아래로 줄이면 읽기 어렵습니다',
             'line': '줄 간격을 지금보다 30 넘게 줄이거나 100% 아래로 줄이면 줄이 붙어 보입니다'}


def _shaped(key, cur, want, force=False):
    lo, hi, label = SHAPE_RANGE[key]
    rel, n = want
    new = max(lo, min(hi, cur * n / 100.0 if rel == 'pct' else cur + n if rel else n))
    if force == 'clamp' and key in SHAPE_FLOOR and new < cur:
        return max(new, min(cur, SHAPE_FLOOR[key](cur)))      # 한계에서 멈춘다 (쪽 수에 맞출 때)
    if not force and key in SHAPE_FLOOR and new < cur and new < SHAPE_FLOOR[key](cur) - 0.001:
        raise H.EditError('%s (지금 %g → %g). 이 글은 모양을 줄여서 넣기에는 너무 깁니다. 글을 줄이거나 칸·줄 수를 늘리는 쪽을 사용자에게 권하고, '
                          '사용자가 그래도 줄이라고 하면 "force": true 를 더합니다.' % (SHAPE_WHY[key], cur, new))
    return new


def char_with_shape(doc, cp_id, size=None, spacing=None, ratio=None, force=False):
    """cp_id 글자 모양에서 크기·자간·장평만 바꾼 글자 모양 번호 (같은 것이 있으면 빌린다). 자간·장평은 일곱 언어 모두."""
    header = doc.files['Contents/header.xml'].decode('utf-8')
    m = re.search(r'<hh:charPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:charPr>' % re.escape(str(cp_id)), header, re.S)
    if not m:
        raise H.EditError('글자 모양 %s 을 찾지 못했습니다.' % cp_id)
    x = m.group(0)
    if size is not None:
        def height(h):
            cur = int(h.group(2)) / 100.0
            if not force and cur <= 8 and size[0] and _shaped('size', cur, size, True) < cur:
                return h.group(0)            # 이미 8pt 아래인 글자(자리만 잡는 작은 글자)는 더 줄이지 않고 그대로 둔다
            return '%s%d%s' % (h.group(1), round(_shaped('size', cur, size, force) * 100), h.group(3))
        x = re.sub(r'^(<hh:charPr\b[^>]*?\bheight=")(\d+)(")', height, x)
    for key, tag, want in (('spacing', 'spacing', spacing), ('ratio', 'ratio', ratio)):
        if want is None:
            continue
        def each(t):
            return re.sub(r'(="\s*)(-?\d+)(")', lambda a: '%s%d%s' % (a.group(1), round(_shaped(key, int(a.group(2)), want, force)), a.group(3)), t.group(0))
        x = re.sub(r'<hh:%s\b[^>]*/>' % tag, each, x, count=1)
    if x == m.group(0):
        return str(cp_id)
    return _header_add(doc, 'charPr', 'charProperties', x)


def para_with_shape(doc, pp_id, line=None, before=None, after=None, force=False):
    """pp_id 문단 모양에서 줄 간격('글자에 따라 line %')과 문단 위·아래 간격(pt)만 바꾼 문단 모양 번호 (같은 것이 있으면 빌린다)."""
    header = doc.files['Contents/header.xml'].decode('utf-8')
    m = re.search(r'<hh:paraPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:paraPr>' % re.escape(str(pp_id)), header, re.S)
    if not m:
        raise H.EditError('문단 모양 %s 을 찾지 못했습니다.' % pp_id)
    x = m.group(0)
    if line is not None:
        def fix(t):
            tag = t.group(0)
            percent = H.attr(tag, 'type', 'PERCENT') == 'PERCENT'
            if line[0] and not percent:
                raise H.EditError('이 문단의 줄 간격은 %% 가 아니라 고정 값이어서 더하거나 뺄 수 없습니다. 줄 간격을 숫자로 적어 주세요 (예: 160).')
            cur = int(H.attr(tag, 'value', '160')) if percent else 160
            if not force and percent and cur <= 100 and line[0] and _shaped('line', cur, line, True) < cur:
                return tag                   # 이미 100% 아래인 줄 간격은 더 줄이지 않고 그대로 둔다
            new = _shaped('line', cur, line, force or not percent)
            tag = re.sub(r'\bunit="[^"]*"', 'unit="HWPUNIT"', re.sub(r'\btype="[^"]*"', 'type="PERCENT"', tag))
            return re.sub(r'\bvalue="[^"]*"', 'value="%d"' % round(new), tag)
        x = re.sub(r'<hh:lineSpacing\b[^>]*/>', fix, x)
    for key, tag, want in (('before', 'prev', before), ('after', 'next', after)):
        if want is None:
            continue
        # 새 단위를 아는 한글용(1pt = 100)과 그 밖(1pt = 200) 두 벌이 함께 적힌다. 한 벌뿐이면 200.
        scales = [100, 200] if len(re.findall(r'<hc:%s\b[^>]*/>' % tag, x)) == 2 else [200, 200]
        def gap(t):
            k = scales.pop(0) if scales else 200
            return re.sub(r'\bvalue="(-?\d+)"', lambda v: 'value="%d"' % round(_shaped(key, int(v.group(1)) / float(k), want, force) * k), t.group(0), count=1)
        x = re.sub(r'<hc:%s\b[^>]*/>' % tag, gap, x)
    if x == m.group(0):
        return str(pp_id)
    return _header_add(doc, 'paraPr', 'paraProperties', x)


def relayout(p):
    """줄 배치 기록을 지워 한글이 다시 계산하게 한다 (글자를 고친 것으로 치지는 않는다)."""
    p.parts = [H.LINESEG_RE.sub('', x) if isinstance(x, str) else x for x in p.parts]


def shape_paras(doc, paras, size=None, spacing=None, ratio=None, line=None, before=None, after=None, force=False):
    """문단들(표·글상자 속은 빼고 그 문단 자신의 글자)의 글자 크기·자간·장평·줄 간격·문단 위아래 간격을 바꾼다. 바뀐 문단 수."""
    chars, pps, n = {}, {}, 0
    def swap(m):
        old = m.group(1)
        if old not in chars:
            chars[old] = char_with_shape(doc, old, size, spacing, ratio, force)
        return m.group(0).replace('charPrIDRef="%s"' % old, 'charPrIDRef="%s"' % chars[old])
    for p in paras:
        before_parts, opened = list(p.parts), p.open
        if size is not None or spacing is not None or ratio is not None:
            p.parts = [re.sub(r'<hp:run\b[^>]*\bcharPrIDRef="(\d+)"', swap, x) if isinstance(x, str) else x for x in p.parts]
        pp = H.attr(p.open, 'paraPrIDRef')
        if (line is not None or before is not None or after is not None) and pp is not None:
            if pp not in pps:
                pps[pp] = para_with_shape(doc, pp, line, before, after, force)
            if pps[pp] != pp:
                p.open = H.set_attr(p.open, 'hp:p', 'paraPrIDRef', pps[pp])
        if p.parts != before_parts or p.open != opened:
            relayout(p)
            n += 1
    return n


# ---------------------------------------------------------------- 글이 줄어든 칸의 높이

def _tables(doc):
    """문서의 모든 표를 (표가 든 문단, 표) 로. 바깥 표가 안의 표보다 먼저 나온다."""
    out = []
    for sec in doc.sections:
        if getattr(sec, 'deleted', False):
            continue
        for top in H.flatten(sec.paras):
            for p in H.walk_paras(top):
                out.extend((p, t) for t in p.tables if not getattr(t, 'deleted', False))
    return out


def cell_needs(doc):
    """칸마다 지금 글이 차지하는 높이 {id(칸): 높이}. 글을 고치기 전에 재 두었다가 shrink_cells 에 준다."""
    import layout as LY
    st = LY._Styles(doc)
    return {id(c): LY.cell_need(c, t, st) for _, t in _tables(doc) for r in H.flatten(t.rows) for c in H.flatten(r.cells)}


def shrink_cells(doc, before, least=50):
    """글을 줄인 칸이 든 행의 높이를, 글이 줄어든 만큼 줄인다 (줄인 행 수).

    한글은 칸에 적힌 높이를 가장 작은 높이로 쓰므로, 글만 줄이면 칸이 빈 채로 남아 쪽 수가 줄지 않는다.
    글이 줄어든 행만 그 행의 글 높이까지 줄인다. 글이 늘었거나 그대로인 행, 손대지 않은 행은 건드리지 않는다.
    least 보다 적게 줄어든 행은 두고, least 를 크게 주면 줄어든 만큼만 줄여 처음에 있던 여유는 남긴다 (내용을 지운 상자)."""
    import layout as LY
    st = LY._Styles(doc)
    done, shrunk = 0, set()
    tops = set(id(p) for sec in doc.sections for p in H.flatten(sec.paras)) if least > 50 else ()
    for holder, t in reversed(_tables(doc)):             # 안의 표부터
        if id(holder) in tops and 'treatAsChar="1"' not in t.prefix:
            # 본문에 띄워 놓은 표는 줄이면 뒤의 표가 겹쳐 올 수 있어 높이를 둔다. 안의 상자가 줄었으면 글이 위에서 시작하게만 한다
            for c in (c for r in H.flatten(t.rows) for c in H.flatten(r.cells)):
                if any(id(x) in shrunk for q in H.flatten(c.paras) for x in q.tables):
                    c.prefix = H.set_attr(c.prefix, 'hp:subList', 'vertAlign', 'TOP')
            continue
        try:
            L = Layout(t)
        except H.EditError:
            continue
        cut = 0
        for i in range(L.nrows):
            cells = [c for c in L.cells if L.pos[id(c)][0] == i and c.rowspan == 1]
            if not cells or any(id(c) not in before for c in cells):
                continue                                  # 새로 생긴 칸이 든 행은 견줄 값이 없다
            def edited(c):
                return (any(getattr(q, 'deleted', False) for q in c.paras)
                        or any(q.touched or any(id(x) in shrunk for x in q.tables) for p0 in H.flatten(c.paras) for q in H.walk_paras(p0)))
            if not any(edited(c) for c in cells):
                continue
            h0 = max(c.height for c in cells)
            n0 = max(before[id(c)] for c in cells)
            n1 = max(LY.cell_need(c, t, st) for c in cells)
            new = max(min(h0, n1), 282)                   # 글을 줄인 행은 글 높이까지 (한글은 글이 더 필요하면 다시 늘린다)
            if least > 50:                                # 꽉 찼던 칸은 글 높이에 조금 더한 만큼, 여유가 있던 칸은 여유를 남긴다
                new = min(h0, max(int(n1 * 1.05), 0 if n0 >= h0 * 0.85 else h0 - (n0 - n1)))
            d = h0 - new
            if n1 >= n0 or d < least:
                continue
            for c in L.cells:
                top, _, bottom, _ = L.span(c)
                if top <= i <= bottom and c.height - d >= 282:
                    set_height(c, c.height - d if c.rowspan > 1 else min(c.height, new))
            cut += d
            done += 1
        if cut:
            table_height(t, -cut)
            shrunk.add(id(t))
            relayout(holder)
    return done


# ---------------------------------------------------------------- 칸 안 여백, 쪽 여백

MM = 283.465
SIDES = {'위': 'top', '아래': 'bottom', '왼쪽': 'left', '오른쪽': 'right', '머리말': 'header', '꼬리말': 'footer',
         'top': 'top', 'bottom': 'bottom', 'left': 'left', 'right': 'right', 'header': 'header', 'footer': 'footer'}
SIDE_KO = {'top': '위', 'bottom': '아래', 'left': '왼쪽', 'right': '오른쪽', 'header': '머리말', 'footer': '꼬리말'}
PAD_FLOOR = {'left': 1.0, 'right': 1.0, 'top': 0.3, 'bottom': 0.3}      # mm. 이보다 좁으면 글자가 선에 붙는다


def side_values(v, sides, label, hi):
    """여백 값(숫자 하나면 네 변 모두, 아니면 {"위": 2, …})을 {'top': (상대인지, mm), …} 로."""
    if not isinstance(v, dict):
        v = {k: v for k in ('top', 'bottom', 'left', 'right')}
    out = {}
    for k, x in v.items():
        side = SIDES.get(str(k).lower())
        if side not in sides:
            raise H.EditError('%s 에 쓸 수 없는 이름 %r. 쓸 수 있는 이름: %s' % (label, k, ', '.join(SIDE_KO[x] for x in sides)))
        rel = isinstance(x, str) and x.strip()[:1] in ('+', '-')
        try:
            n = float(str(x).strip())
        except ValueError:
            raise H.EditError('%s 의 %s 은 숫자(mm)여야 합니다 (받은 값: %r).' % (label, k, x))
        if isinstance(x, bool) or (not rel and not 0 <= n <= hi):
            raise H.EditError('%s 의 %s 은 0~%g mm 사이입니다 (받은 값: %r).' % (label, k, hi, x))
        out[side] = (rel, n)
    return out


def _side(cur, want, hi):
    rel, n = want
    return max(0, min(int(hi * MM), int(round(cur + n * MM if rel else n * MM))))


def pad_cells(table, cells, pad, whole=False, force=False):
    """칸 안 여백(mm)을 바꾼다. whole 이면 표의 기본 안 여백도 함께. 위·아래를 줄인 만큼 칸 높이도 줄인다 (글이 더 필요하면 한글이 다시 늘린다)."""
    tag = re.search(r'<hp:inMargin\b[^>]*>', table.prefix)
    base = {k: int(H.attr(tag.group(0), k, '0') or 0) for k in PAD_FLOOR} if tag else {'left': 510, 'right': 510, 'top': 141, 'bottom': 141}
    saved, n = {}, 0
    for c in cells:
        own = re.search(r'<hp:tc\b[^>]*\bhasMargin="1"', c.prefix) and re.search(r'<hp:cellMargin\b[^>]*>', c.suffix)
        cur = {k: int(H.attr(own.group(0), k, '0') or 0) for k in PAD_FLOOR} if own else dict(base)
        cur = {k: (base[k] if v > 100000 else v) for k, v in cur.items()}
        new = dict(cur)
        for k, want in pad.items():
            new[k] = _side(cur[k], want, 50)
            if not force and new[k] < cur[k] and new[k] < int(PAD_FLOOR[k] * MM):
                raise H.EditError('칸 안의 %s 여백을 %g mm 아래로 줄이면 글자가 선에 붙습니다 (지금 %.1f → %.1f mm). 사용자가 그래도 줄이라고 하면 "force": true 를 더합니다.'
                                  % (SIDE_KO[k], PAD_FLOOR[k], cur[k] / MM, new[k] / MM))
        if new == cur:
            continue
        if not re.search(r'<hp:cellMargin\b', c.suffix):
            continue
        c.prefix = H.set_attr(c.prefix, 'hp:tc', 'hasMargin', 1)
        for k in PAD_FLOOR:
            c.put('hp:cellMargin', k, new[k])
        d = (cur['top'] + cur['bottom']) - (new['top'] + new['bottom'])
        if d > 0 and c.height:
            set_height(c, c.height - d)
            if c.rowspan == 1:
                saved[c.row] = min(saved.get(c.row, d), d)
        if (new['left'], new['right']) != (cur['left'], cur['right']):
            for p in H.walk_paras(c):
                relayout(p)
        n += 1
    if whole and tag:
        for k, want in pad.items():
            table.prefix = H.set_attr(table.prefix, 'hp:inMargin', k, _side(base[k], want, 50))
        table_height(table, -sum(saved.values()))
    return n


def page_margins(doc, sec, margin, fit=True, force=False):
    """구역의 쪽 여백(mm)을 바꾼다. 글 너비가 줄어 넘치게 된 표는 fit 이면 비율대로 줄인다. (바꿨는지, 줄인 표 수)"""
    first = sec.paras[0]
    for k, part in enumerate(first.parts):
        m = isinstance(part, str) and re.search(r'<hp:pagePr\b[^>]*>\s*<hp:margin\b[^>]*>', part)
        if m:
            break
    else:
        raise H.EditError('이 구역의 첫 문단에 쪽 설정이 없습니다.')
    tag = re.search(r'<hp:margin\b[^>]*>', m.group(0)).group(0)
    cur = {s: int(H.attr(tag, s, '0') or 0) for s in ('top', 'bottom', 'left', 'right', 'header', 'footer')}
    new = dict(cur)
    for s, want in margin.items():
        new[s] = _side(cur[s], want, 100)
    if new == cur:
        return False, 0
    if not force:
        for name, a, b in (('왼쪽', 'left', None), ('오른쪽', 'right', None), ('위(위 + 머리말)', 'top', 'header'), ('아래(아래 + 꼬리말)', 'bottom', 'footer')):
            was, now = cur[a] + (cur[b] if b else 0), new[a] + (new[b] if b else 0)
            if now < was and now < int(10 * MM) - 5:
                raise H.EditError('쪽의 %s 여백을 10 mm 아래로 줄이면 인쇄할 때 글이 잘릴 수 있습니다 (지금 %.0f → %.0f mm). 이 문서는 여백을 줄여서 맞추기에는 너무 깁니다. '
                                  '사용자가 그래도 줄이라고 하면 "force": true 를 더합니다.' % (name, was / MM, now / MM))
    out = m.group(0)
    for s in cur:
        out = H.set_attr(out, 'hp:margin', s, new[s])
    first.parts[k] = part[:m.start()] + out + part[m.end():]
    scaled = 0
    if (new['left'], new['right']) != (cur['left'], cur['right']):
        width = int(H.attr(re.match(r'<hp:pagePr\b[^>]*>', m.group(0)).group(0), 'width', '0') or 0) - int(H.attr(tag, 'gutter', '0') or 0)
        limit = width - new['left'] - new['right']
        col = re.search(r'<hp:colPr\b[^>]*\bcolCount="(\d+)"[^>]*>', first.own())
        if col and int(col.group(1)) > 1:
            cnt = int(col.group(1))
            limit = (limit - int(H.attr(col.group(0), 'sameGap', '0') or 0) * (cnt - 1)) // cnt
        for p in sec.paras:
            relayout(p)
            for t in (p.tables if fit else ()):
                sz = re.search(r'<hp:sz\b[^>]*>', t.prefix)
                w = int(H.attr(sz.group(0), 'width', '0') or 0) if sz else 0
                if w > limit > 0 and not getattr(t, 'deleted', False):
                    f = (limit - 300) / float(w)
                    t.prefix = H.set_attr(t.prefix, 'hp:sz', 'width', int(w * f))
                    for r in t.rows:
                        for c in r.cells:
                            c.put('hp:cellSz', 'width', int(c.width * f))
                            reflow_text(c)
                    if t.colw:
                        t.colw = [int(v * f) for v in t.colw]
                    scaled += 1
    return True, scaled


# ---------------------------------------------------------------- 오른쪽 점선 탭

TAB_PR = ('<hh:tabPr id="%(id)s" autoTabLeft="0" autoTabRight="0"><hp:switch>'
          '<hp:case hp:required-namespace="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar">'
          '<hh:tabItem pos="%(pos)d" type="RIGHT" leader="%(leader)s" unit="HWPUNIT"/></hp:case>'
          '<hp:default><hh:tabItem pos="%(pos2)d" type="RIGHT" leader="%(leader)s"/></hp:default></hp:switch></hh:tabPr>')
TAB_IN_TEXT = '<hp:tab width="1000" leader="%s" type="2"/>'


def _header_add(doc, tag, cont, xml):
    import docmerge
    return docmerge.Merger(doc, doc).add(tag, xml)


def para_with_right_tab(doc, pp_id, pos, leader='DASH'):
    """pp_id 문단 모양에 '오른쪽 끝 점선 탭' 하나를 둔 문단 모양 번호 (같은 것이 있으면 빌린다)."""
    name = 'Contents/header.xml'
    header = doc.files[name].decode('utf-8')
    src = re.search(r'<hh:paraPr id="%s"[^>]*>.*?</hh:paraPr>' % re.escape(str(pp_id)), header, re.S)
    if not src:
        raise H.EditError('문단 모양 %s 을 찾지 못했습니다.' % pp_id)
    if 'xmlns:hp=' not in header[:4000]:
        raise H.EditError('이 문서의 header.xml 에는 탭 정의를 더할 수 없습니다.')
    tab_id = _header_add(doc, 'tabPr', 'tabProperties', TAB_PR % {'id': '0', 'pos': pos, 'pos2': pos * 2, 'leader': leader})
    para = re.sub(r'\btabPrIDRef="\d+"', 'tabPrIDRef="%s"' % tab_id, src.group(0), count=1)
    return _header_add(doc, 'paraPr', 'paraProperties', para)


def column_width(doc):
    """첫 구역 본문 한 단의 너비 (HWPUNIT)."""
    sec = doc.sections[0]
    first = sec.paras[0].own() if sec.paras else sec.raw
    page = re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"[^>]*>.*?<hp:margin\b[^>]*>', first, re.S) or \
        re.search(r'<hp:pagePr\b[^>]*\bwidth="(\d+)"[^>]*>.*?<hp:margin\b[^>]*>', sec.raw, re.S)
    if not page:
        return 42000
    tag = re.search(r'<hp:margin\b[^>]*>', page.group(0)).group(0)
    w = int(page.group(1)) - int(H.attr(tag, 'left', '0')) - int(H.attr(tag, 'right', '0')) - int(H.attr(tag, 'gutter', '0'))
    col = re.search(r'<hp:colPr\b[^>]*\bcolCount="(\d+)"[^>]*>', first)
    if col and int(col.group(1)) > 1:
        n = int(col.group(1))
        w = (w - int(H.attr(col.group(0), 'sameGap', '0') or 0) * (n - 1)) // n
    return w


def para_with_break(doc, pp_id, keep_next=None, keep_lines=None):
    """pp_id 문단 모양에서 '다음 문단과 함께'·'문단 보호'만 바꾼 문단 모양 번호 (같은 것이 있으면 빌린다)."""
    header = doc.files['Contents/header.xml'].decode('utf-8')
    src = re.search(r'<hh:paraPr id="%s"[^>]*>.*?</hh:paraPr>' % re.escape(str(pp_id)), header, re.S)
    if not src:
        raise H.EditError('문단 모양 %s 을 찾지 못했습니다.' % pp_id)
    x = src.group(0)
    if keep_next is not None:
        x = re.sub(r'(<hh:breakSetting\b[^>]*\bkeepWithNext=")\d(")', lambda m: m.group(1) + ('1' if keep_next else '0') + m.group(2), x)
    if keep_lines is not None:
        x = re.sub(r'(<hh:breakSetting\b[^>]*\bkeepLines=")\d(")', lambda m: m.group(1) + ('1' if keep_lines else '0') + m.group(2), x)
    if x == src.group(0):
        return str(pp_id)
    return _header_add(doc, 'paraPr', 'paraProperties', x)


# ---------------------------------------------------------------- 명단 순서 점검

ORDER_RULE = re.compile(r'[^\n]{0,30}?(?:가나다|이름|성명)\s*(?:순|차례)[^\n]{0,15}')
NAME_HEADS = {'이름', '성명', '학생명', '학생이름', '학생성명', '교원명', '교사명', '성명(한글)', '이름(한글)', '참가자', '참가자명'}
NUM_HEADS = {'번호', '연번', '순번', '순', 'no', 'no.'}
GROUP_HEADS = {'학년', '반', '학급', '학년반', '학년-반', '학년/반'}
BLANK_NAME = re.compile(r'^[○◯O0\-–—·.]*$')


def order_rule(texts):
    """글들 가운데 이름순(가나다순) 작성을 요구하는 말. 없으면 None."""
    for t in texts:
        for line in (t or '').splitlines():
            m = ORDER_RULE.search(line)
            if m and not re.search(r'역순|무관|상관\s*없', m.group(0)):
                return ' '.join(m.group(0).split())
    return None


def _name_list(table):
    """머리 행에 이름 칸이 있는 표의 (이름 열, 묶음 열들, [(행 주소, 이름, 묶음 값)]). 명단 표가 아니면 None."""
    try:
        L = Layout(table)
    except H.EditError:
        return None
    for i in range(min(3, L.nrows)):
        heads = {}
        for j in range(L.ncols):
            c = L.grid[(i, j)]
            if L.pos[id(c)] == (i, j):
                heads[H.squash(c.text())] = j
        col = next((heads[h] for h in heads if h in NAME_HEADS), None)
        if col is None:
            continue
        groups = [heads[h] for h in heads if h in GROUP_HEADS]
        num = next((heads[h] for h in heads if h.lower() in NUM_HEADS), None)
        start = i + L.grid[(i, col)].rowspan
        rows = []
        for r in range(start, L.nrows):
            c = L.grid[(r, col)]
            if L.pos[id(c)][0] != r:
                continue
            name = H.squash(c.text())
            if not name or BLANK_NAME.match(name) or TOTAL_ROW.match(name):
                continue
            rows.append((L.rows[r].addr, name, tuple(sort_value(L.grid[(r, g)].text()) or ('text', '') for g in groups)))
        return col, groups, num, rows
    return None


def name_order_check(doc, texts=(), ops=None):
    """공문·서식이 이름순(가나다순)을 요구하는데 명단 표의 이름이 그 순서가 아닌 곳.
    (sort 명령 또는 None, 알릴 글 또는 None). 명령에 sort 가 없으면 더할 sort 명령을 낸다."""
    own = []
    for sec in doc.sections:
        if not getattr(sec, 'deleted', False):
            own.extend(q.text() for p in sec.paras for q in H.walk_paras(p))
    rule = order_rule(['\n'.join(own)] + list(texts))
    if not rule:
        return None, None
    grouped = bool(re.search(r'학년|반별|학급', rule))
    for sec in doc.sections:
        if getattr(sec, 'deleted', False):
            continue
        for p in sec.paras:
            for t in H.walk_tables(p):
                got = _name_list(t)
                if not got or len(got[3]) < 2:
                    continue
                col, groups, num, rows = got
                use_groups = grouped and groups
                key = (lambda r: r[2] + (('text', r[1]),)) if use_groups else (lambda r: ('text', r[1]))
                if [key(r) for r in rows] == sorted(key(r) for r in rows):
                    continue
                op = {'op': 'sort', 'from': rows[0][0], 'to': rows[-1][0], 'by': (groups + [col]) if use_groups else col}
                if num is not None:
                    op['renumber'] = num
                names = ', '.join(r[1] for r in rows)
                if any((o or {}).get('op') == 'sort' for o in ops or []):
                    return None, ('공문·서식의 "%s" 에 따르면 이름순이어야 하는데 sort 뒤에도 %s 표의 이름이 그 순서가 아닙니다: %s. '
                                  'sort 의 범위와 기준 열을 확인한다 (예: %s).' % (rule, t.addr, names, json.dumps(op, ensure_ascii=False)))
                return op, ('공문·서식의 "%s" 에 따라 %s 표의 이름을 가나다순으로 정렬했습니다 (원래 순서: %s). '
                            '순서를 그대로 두어야 하면 명령 파일에 "keep_order": true 를 적는다.' % (rule, t.addr, names))
    return None, None


def json_list(v):
    return '[%s]' % ', '.join(map(str, v)) if isinstance(v, list) else str(v)

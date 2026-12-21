"""HWPX 문서를 읽고 고치는 공용 모델 (표준 라이브러리만 사용).

XML 을 파서로 다시 직렬화하지 않는다. 원본 문자열을 문단·표·행·칸 단위로 잘라 두고,
손댄 부분만 바꿔 다시 이어 붙인다. 손대지 않은 부분은 원본 그대로 나간다.

주소
  p12                 첫 구역의 12번째 최상위 문단 (0부터)
  s1.p0               둘째 구역의 첫 문단
  p36.t0              그 문단의 첫 표
  p36.t0.r2           표의 행
  p36.t0.r2.c3        행 안의 칸 (그 행에 실제로 있는 칸의 순서)
  p36.t0.r2.c3.p0     칸 안의 문단
  p42.x0.p0           표가 아닌 글상자·머리말·꼬리말 안의 문단
주소의 번호는 언제나 원본 기준이다. 복제하거나 지워도 다른 주소는 변하지 않는다.
"""
import copy
import os
import random
import re
import zipfile
import zlib

TAG = re.compile(r'<(/?)([A-Za-z0-9_:.\-]+)((?:"[^"]*"|\'[^\']*\'|[^>"\'])*?)(/?)>')
SLOT_RE = re.compile(r'<hp:t>(.*?)</hp:t>|<hp:t/>', re.S)
DEL_MARK = re.compile(r'<hp:delete(Begin|End)\b([^>]*)/?>')        # 변경 추적의 지운 구간 표시. <hp:t> 안이나 <hp:ctrl> 안에 있다
TEXT_OR_DEL = re.compile(r'<hp:t>(.*?)</hp:t>|<hp:delete(Begin|End)\b([^>]*)/?>', re.S)
FORM_BOX = re.compile(r'<hp:(checkBtn|radioBtn)\b([^>]*)>')           # 양식 개체의 체크 상자·라디오 단추 (글자는 caption 에 있다)
TEXT_OR_BOX = re.compile(r'<hp:t>(.*?)</hp:t>|<hp:(?:checkBtn|radioBtn)\b([^>]*)>', re.S)
LINESEG_RE = re.compile(r'<hp:linesegarray>.*?</hp:linesegarray>', re.S)
CAPTION = '<hp:subList hwpxin=""/>'                      # 표 머리에서 제목 글을 떼어 낸 자리
CAPTION_RE = re.compile(r'(?<=>)<hp:subList\b[^>]*(?<!/)>.*</hp:subList>(?=\s*</hp:caption>)', re.S)      # 첫 행 앞의 subList 는 제목뿐이다
CONTAINER_RE = re.compile(r'<hp:(tbl|subList)[\s>]')
WORD = re.compile(r'[0-9A-Za-z가-힣]')
ENCLOSED = re.compile('[\u2460-\u24ff\u2776-\u2793\u3251-\u325f\u3280-\u32bf]')


def _numbered(t):
    """글자가 동그라미·괄호 번호(①, ⑴, ㉑)로 시작하는지."""
    t = str(t).lstrip()
    return bool(t) and bool(ENCLOSED.match(t[0]))
SECTION_NAME = re.compile(r'Contents/section(\d+)\.xml$')


class EditError(Exception):
    pass


def read_text_arg(path):
    """명령·원고 파일의 글자. '-' 이면 표준 입력에서 읽는다 (작업 파일을 따로 만들지 않아도 된다)."""
    import sys
    if path == '-':
        return sys.stdin.buffer.read().decode('utf-8-sig')
    with open(path, encoding='utf-8-sig') as f:
        return f.read()


def arg_dir(path):
    """상대 경로의 기준 폴더: 명령 파일이 있는 곳, 표준 입력이면 지금 폴더."""
    import os
    return os.getcwd() if path == '-' else os.path.dirname(os.path.abspath(path))


def setup_io():
    """한글이 깨지거나 출력 오류로 멈추지 않게 한다 (Windows 의 cp949 콘솔 대비)."""
    import sys
    for s in (sys.stdout, sys.stderr):
        try:
            if s.isatty():
                s.reconfigure(errors='replace')
            else:
                s.reconfigure(encoding='utf-8', errors='replace')
        except (AttributeError, ValueError):
            pass


# ---------------------------------------------------------------- 문자열 도구

def children(xml, start, end):
    """xml[start:end] 구간의 직계 자식 요소를 (이름, 시작, 끝)으로 돌려준다."""
    depth = 0
    cs = name = None
    for m in TAG.finditer(xml, start, end):
        close, n, _, selfc = m.groups()
        if close:
            depth -= 1
            if depth == 0:
                yield name, cs, m.end()
        elif selfc:
            if depth == 0:
                yield n, m.start(), m.end()
        else:
            if depth == 0:
                cs, name = m.start(), n
            depth += 1


def element_end(xml, start):
    """start 에서 시작하는 요소가 끝나는 위치."""
    m = TAG.match(xml, start)
    if m.group(4):
        return m.end()
    name, depth = m.group(2), 0
    for t in TAG.finditer(xml, start):
        if t.group(2) != name:
            continue
        if t.group(1):
            depth -= 1
        elif not t.group(4):
            depth += 1
        if depth == 0:
            return t.end()
    raise EditError('닫히지 않은 요소: ' + name)


def squash(s):
    """빈칸과 줄바꿈을 모두 뺀 글자 (이름표를 견줄 때 쓴다)."""
    return re.sub(r'\s+', '', s or '')


def esc(text):
    text = str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return text.replace('\r\n', '\n').replace('\n', '<hp:lineBreak/>')


def unesc(text):
    text = text.replace('<hp:lineBreak/>', '\n').replace('<hp:tab/>', '\t')
    if 'Space' in text:                  # 묶음 빈칸·고정폭 빈칸도 빈칸이다 (버리면 낱말이 붙어 읽힌다)
        text = re.sub(r'<hp:(?:nb|fw)Space\b[^>]*/>', ' ', text)
    text = re.sub(r'<[^>]+>', '', text)
    return text.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'").replace('&amp;', '&')


def attr(tag, name, default=None):
    m = re.search(r'\b%s="([^"]*)"' % re.escape(name), tag)
    return m.group(1) if m else default


def set_attr(xml, element, name, value):
    """xml 안의 첫 element 태그에서 속성 값을 바꾼다."""
    def repl(m):
        return re.sub(r'(\b%s=")[^"]*' % re.escape(name), lambda a: a.group(1) + str(value), m.group(0), count=1)
    return re.sub(r'<%s\b[^>]*>' % re.escape(element), repl, xml, count=1)


def fresh_ids(xml):
    """복제한 개체가 원본과 같은 번호를 갖지 않게 한다."""
    def new(m):
        return m.group(1) + str(random.randint(1000000000, 2100000000)) + '"'
    xml = re.sub(r'(<hp:(?:tbl|pic|container|rect|ellipse|line|arc|polygon|curve|equation)\b[^>]*?\sid=")[1-9]\d*"', new, xml)
    return re.sub(r'(\binstid=")\d+"', new, xml)


# ---------------------------------------------------------------- 문서 모델

class Node:
    kind = ''

    def __init__(self):
        self.addr = ''
        self.lead = ''      # 이 요소 바로 앞에 있던 요소 사이 글자 (다른 도구가 넣은 줄바꿈·들여쓰기 등)
        self.before = []    # 이 노드 앞에 끼워 넣은 복제본
        self.after = []     # 이 노드 뒤에 끼워 넣은 복제본
        self.deleted = False

    def emit(self):
        out = [n.emit() for n in self.before]
        if not self.deleted:
            out.append(self.lead + self.xml())
        out += [n.emit() for n in self.after]
        return ''.join(out)


# 글머리표나 번호로 시작하는 줄
ITEM = re.compile(r'\s*(?:[○●◯ㅇ□■▪◦•·‧∙◆◇▶▷※☞❍➤]\s*\S|[-–*]\s+\S|\d{1,2}[.)]\s+\S|[가-하][.)]\s+\S|[①-⑳]\s*\S)')


def emit_all(nodes):
    return ''.join(n.emit() for n in nodes)


def flatten(nodes):
    """끼워 넣은 것을 포함해, 지우지 않은 노드를 최종 순서대로."""
    out = []
    for n in nodes:
        out += flatten(n.before)
        if not n.deleted:
            out.append(n)
        out += flatten(n.after)
    return out


def split_kids(xml, name, make):
    """요소 xml 의 직계 자식 가운데 name 인 것들을 노드로 만든다. (머리, 노드들, 꼬리). 자식 사이 글자는 각 노드의 lead 에 둔다."""
    kids = [(s, e) for n, s, e in children(xml, TAG.match(xml).end(), xml.rindex('</')) if n == name]
    if not kids:
        return xml, [], ''
    nodes = []
    for i, (s, e) in enumerate(kids):
        node = make(xml[s:e])
        if i:
            node.lead = xml[kids[i - 1][1]:s]
        nodes.append(node)
    return xml[:kids[0][0]], nodes, xml[kids[-1][1]:]


def parse_parts(inner):
    """문단 안쪽을 [문자열 | Table | Box ...] 로 나눈다."""
    parts, start, pos = [], 0, 0
    while True:
        m = CONTAINER_RE.search(inner, pos)
        if not m:
            break
        end = element_end(inner, m.start())
        if TAG.match(inner, m.start()).group(4):      # 내용 없는 요소
            pos = end
            continue
        parts.append(inner[start:m.start()])
        parts.append(Table(inner[m.start():end]) if m.group(1) == 'tbl' else Box(inner[m.start():end]))
        start = pos = end
    parts.append(inner[start:])
    return parts


class Para(Node):
    kind = 'p'

    def __init__(self, xml):
        Node.__init__(self)
        m = TAG.match(xml)
        self.open = m.group(0)
        if m.group(4):
            self.parts, self.close = [''], ''
        else:
            close = xml.rindex('</')
            self.close = xml[close:]
            self.parts = parse_parts(xml[m.end():close])
        self.touched = False

    @property
    def tables(self):
        return [p for p in self.parts if isinstance(p, Table)]

    @property
    def boxes(self):
        return [p for p in self.parts if isinstance(p, Box)]

    def own(self):
        return ''.join(p for p in self.parts if isinstance(p, str))

    def xml(self):
        return self.open + ''.join(p if isinstance(p, str) else ('' if getattr(p, 'deleted', False) else p.xml())
                                   for p in self.parts) + self.close

    # 글자 칸(slot): 이 문단에 직접 속한 <hp:t> 들. 표나 글상자 안의 것은 세지 않는다.
    def _slots(self):
        out = []
        for pi, part in enumerate(self.parts):
            if isinstance(part, str):
                for m in SLOT_RE.finditer(part):
                    out.append((pi, m.start(), m.end(), m.group(1) or ''))
        return out

    def slots(self):
        """[(글자모양 번호, 글자)] 를 순서대로."""
        out = []
        for pi, s, e, inner in self._slots():
            before = ''.join(p for p in self.parts[:pi] if isinstance(p, str)) + self.parts[pi][:s]
            cps = re.findall(r'<hp:run charPrIDRef="(\d+)"', before)
            out.append((cps[-1] if cps else '?', unesc(inner)))
        return out

    del_in = 0        # 이 문단이 시작할 때 이미 열려 있는 "지운 구간" 의 겹 수 (변경 추적). mark_deletions 가 정한다
    del_skip = ()     # 짝이 되는 끝 표시가 없는 시작 표시의 Id. 깨진 파일에서 뒤 본문이 모두 지운 글이 되지 않게 세지 않는다

    def text(self):
        """문단의 글자. 변경 추적으로 지운 구간의 글자는 빼고, 넣은 글자는 넣어서 낸다 (한글 화면의 최종본과 같게)."""
        own = self.own()
        if not self.del_in and 'hp:delete' not in own:
            return ''.join(t for _, t in self.slots())
        return self._final(own)[0]

    def _live(self, xml, depth):
        """xml 조각에서 지운 구간의 글자를 뺀다. (고친 xml, 끝났을 때의 겹 수). 표시(deleteBegin·deleteEnd)도 뺀다."""
        out, at = [], 0
        for m in TEXT_OR_DEL.finditer(xml):
            out.append(xml[at:m.start()])
            at = m.end()
            if m.group(2):                                         # <hp:t> 밖(제어 안)에 놓인 표시
                depth = self._step(depth, m.group(2), m.group(3))
                continue
            inner, pos, keep = m.group(1) or '', 0, []
            for d in DEL_MARK.finditer(inner):
                if not depth:
                    keep.append(inner[pos:d.start()])
                depth = self._step(depth, d.group(1), d.group(2))
                pos = d.end()
            if not depth:
                keep.append(inner[pos:])
            out.append('<hp:t>' + ''.join(keep) + '</hp:t>')
        out.append(xml[at:])
        return ''.join(out), depth

    def boxes_in(self):
        """이 문단의 양식 체크 상자·라디오 단추: [(글자, 표시됐나)]"""
        return [(unesc(attr(m.group(2), 'caption', '')), attr(m.group(2), 'value', '') == 'CHECKED') for m in FORM_BOX.finditer(self.own())]

    def shown(self):
        """읽는 사람에게 보일 글자. text() 에 양식 체크 상자를 "☐ 글자" / "☑ 글자" 로 더한 것이다.
        고치는 쪽(text, replace_text)의 글자 위치와는 다르니 읽기에만 쓴다."""
        own = self.own()
        if '<hp:checkBtn' not in own and '<hp:radioBtn' not in own:
            return self.text()
        xml = self._live(own, self.del_in)[0] if (self.del_in or 'hp:delete' in own) else own
        out = []
        for m in TEXT_OR_BOX.finditer(xml):
            if m.group(2) is not None:
                piece = ('☑ ' if attr(m.group(2), 'value', '') == 'CHECKED' else '☐ ') + unesc(attr(m.group(2), 'caption', ''))
                if out and out[-1] and not out[-1][-1].isspace():
                    out.append(' ')
                out.append(piece)
            else:
                t = unesc(m.group(1) or '')
                if t and out and out[-1] and out[-1][0] in '☑☐' and not t[0].isspace():
                    out.append(' ')
                out.append(t)
        return ''.join(out)

    def set_box(self, caption, on):
        """caption 인 체크 상자·라디오 단추의 표시를 켜거나 끈다. 바꾼 개수를 돌려준다."""
        n = 0
        for pi, part in enumerate(self.parts):
            if not isinstance(part, str):
                continue
            def fix(m):
                nonlocal n
                if squash(unesc(attr(m.group(2), 'caption', ''))) != squash(caption):
                    return m.group(0)
                n += 1
                return re.sub(r'\bvalue="[^"]*"', 'value="%s"' % ('CHECKED' if on else 'UNCHECKED'), m.group(0), 1)
            self.parts[pi] = FORM_BOX.sub(fix, part)
        if n:
            self.touched = True
        return n

    def _final(self, own=None):
        """(지운 구간을 뺀 글자, 문단이 끝날 때의 겹 수)"""
        xml, depth = self._live(self.own() if own is None else own, self.del_in)
        return ''.join(unesc(m.group(1) or '') for m in SLOT_RE.finditer(xml)), depth

    def live_parts(self):
        """[(조각, 지운 구간 안인가)]. 글자 조각은 지운 글자를 뺀 xml 로 준다. 수정 기록이 없으면 parts 그대로다."""
        if not self.del_in and 'hp:delete' not in self.own():
            return [(part, False) for part in self.parts]
        out, depth = [], self.del_in
        for part in self.parts:
            if isinstance(part, str):
                part, depth = self._live(part, depth)
                out.append((part, False))
            else:
                out.append((part, depth > 0))
        return out

    def _step(self, depth, kind, attrs):
        if kind == 'End':
            return max(0, depth - 1)
        return depth if attr(attrs, 'Id') in self.del_skip else depth + 1

    def has_deleted(self):
        """변경 추적으로 지운 글자가 이 문단에 걸쳐 있나."""
        return bool(self.del_in) or 'hp:delete' in self.own()

    def dominant(self):
        """통째로 바꿀 때 글자가 들어갈 칸: 글자가 가장 긴 칸. 글자 있는 칸이 없으면 마지막 칸."""
        sl = self.slots()
        wordy = [(len(t), -i, i) for i, (_, t) in enumerate(sl) if WORD.search(t)]
        if wordy:
            return max(wordy)[2]
        return len(sl) - 1

    def signature(self):
        sl = self.slots()
        cp = sl[self.dominant()][0] if sl else (re.findall(r'<hp:run charPrIDRef="(\d+)"', self.own()) or ['?'])[0]
        return '%s/%s' % (attr(self.open, 'paraPrIDRef', '?'), cp)

    def _ensure_slot(self):
        if self._slots():
            return
        for pi, part in enumerate(self.parts):
            if not isinstance(part, str):
                continue
            m = re.search(r'<hp:run\b[^>]*?(/?)>', part)
            if not m:
                continue
            if m.group(1):
                new = m.group(0)[:-2] + '><hp:t></hp:t></hp:run>'
            else:
                new = m.group(0) + '<hp:t></hp:t>'
            self.parts[pi] = part[:m.start()] + new + part[m.end():]
            return
        # 런이 하나도 없는 문단: 맨 앞에 런을 하나 만든다 (글자 모양은 문서의 기본 0번)
        if isinstance(self.parts[0], str):
            self.parts[0] = '<hp:run charPrIDRef="0"><hp:t></hp:t></hp:run>' + self.parts[0]
            return
        raise EditError('%s: 글자를 넣을 런이 없는 문단입니다.' % self.addr)

    def set_runs(self, mapping):
        """{칸 번호: 글자}. 나머지 칸은 그대로 둔다."""
        if self.has_deleted() or '<hp:insertBegin' in self.own():
            raise EditError('%s: 수정 기록(변경 추적)이 남은 문단이라 고치지 않았습니다. 한글에서 변경 내용을 모두 적용하거나 '
                            '취소해 수정 기록을 없앤 뒤 저장한 파일을 주세요.' % self.addr)
        self._ensure_slot()
        sl = self._slots()
        for i in mapping:
            if not 0 <= i < len(sl):
                raise EditError('%s: 글자 칸 %d 이 없습니다. 이 문단의 칸은 0~%d 입니다.' % (self.addr, i, len(sl) - 1))
        for i in sorted(mapping, reverse=True):
            pi, s, e, inner = sl[i]
            part = self.parts[pi]
            body = esc(mapping[i])
            if '\t' in body:
                # 글자 속 탭은 그 자리에 있던 탭(점선 채움·오른쪽 맞춤 등)의 모양을 그대로 쓴다
                tab = re.search(r'<hp:tab\b[^>]*/>', inner) or re.search(r'<hp:tab\b[^>]*/>', self.own())
                body = body.replace('\t', tab.group(0) if tab else '<hp:tab/>')
            self.parts[pi] = part[:s] + '<hp:t>' + body + '</hp:t>' + part[e:]
        self._changed()

    def set_text(self, text):
        """글자를 통째로 바꾼다. 글머리표·빈칸만 든 칸은 두고, 글자가 든 칸은 하나로 합친다."""
        self._ensure_slot()
        sl = self.slots()
        d = self.dominant()
        if text == '' or text is None:
            self.set_runs({i: '' for i in range(len(sl))})    # 통째로 비우면 글머리표도 지운다 (빈 칸에 "- " 만 남지 않게)
            return
        old = self.text().lstrip()
        new = str(text)
        if old and (0xE000 <= ord(old[0]) <= 0xF8FF or ord(old[0]) >= 0xF0000) and new.lstrip().startswith('•'):
            # 읽기 화면은 기호 글꼴 번호를 • 로 보여 준다. 그 • 를 그대로 적으면 원래 번호 기호로 넣는다.
            k = len(new) - len(new.lstrip())
            text = new[:k] + old[0] + new.lstrip()[1:]
        mapping = {i: '' for i, (_, t) in enumerate(sl) if WORD.search(t)}
        # 남겨 두는 글머리표("- ", "○ ")와 같은 표를 새 글자도 앞에 달고 있으면 한 번만 찍히게 뗀다 ("- - 구입" 이 되지 않게)
        mark = ''.join(t for i, (_, t) in enumerate(sl) if i < d and i not in mapping).strip()
        if mark and str(text).lstrip().startswith(mark):
            text = str(text).lstrip()[len(mark):].lstrip()
        elif mark and not WORD.search(mark) and len(mark) <= 2 and ITEM.match(str(text)):
            # 다른 글머리표를 달고 온 글이면 옛 표를 지운다 ("※ ○ 잘된 점" 이 되지 않게)
            mapping.update((i, '') for i in range(d))
        own = sl[d][1] if 0 <= d < len(sl) else ''
        if own.strip() and not WORD.search(own) and str(text).strip() and not str(text).lstrip().startswith(own.strip()) \
                and not (_numbered(own) and _numbered(str(text))):
            # 동그라미 번호(⑦)만 든 칸을 다른 번호(⑧)로 바꾸면 옛 번호를 남기지 않는다
            # 글머리표(" ○ ")만 든 문단이면 표를 남기고 그 뒤에 글을 잇는다 (표가 사라지지 않게)
            text = own.rstrip() + ' ' + str(text).lstrip()
        mapping[d] = text
        self.set_runs(mapping)

    def replace_text(self, old, new, start=0):
        """문단 글자 가운데 start 뒤의 첫 old 를 new 로 바꾼다. 글자 칸의 나뉨과 모양은 유지한다.
        바꾼 글자가 끝나는 위치를 돌려주고, 찾지 못하면 -1."""
        texts = [t for _, t in self.slots()]
        whole = ''.join(texts)
        a = whole.find(old, start) if old else -1
        if a < 0:
            return -1
        b = a + len(old)
        mapping, pos, placed = {}, 0, False
        for i, t in enumerate(texts):
            s, e = pos, pos + len(t)
            pos = e
            if e <= a or s >= b:
                continue
            head = t[:max(a - s, 0)]
            tail = t[b - s:] if b <= e else ''
            mapping[i] = head + ('' if placed else new) + tail
            placed = True
        if not placed:
            return -1
        self.set_runs(mapping)
        return a + len(new)

    def _changed(self):
        self.parts = [LINESEG_RE.sub('', p) if isinstance(p, str) else p for p in self.parts]
        self.touched = True


class ParaHolder(Node):
    """문단 목록을 품는 것 (칸, 글상자)."""

    def _split(self, xml, sub_xml_start=0):
        return split_kids(xml, 'hp:p', Para)

    def text(self):
        return '\n'.join(p.text() for p in flatten(self.paras))

    def shown(self):
        return '\n'.join(p.shown() for p in flatten(self.paras))

    def set_text(self, text):
        """줄마다 문단 하나. 문단이 모자라면 마지막 문단을 복제하고, 남으면 지운다."""
        lines = str(text).split('\n')
        live = flatten(self.paras)
        if not live:
            raise EditError('%s: 문단이 없는 칸입니다.' % self.addr)
        for i, line in enumerate(lines):
            if i < len(live):
                live[i].set_text(line)
            else:
                c = clone_node(live[-1])
                c.set_text(line)
                live[-1].after.append(c)
                live.append(c)
        for p in live[len(lines):]:
            p.deleted = True


class Box(ParaHolder):
    kind = 'x'

    def __init__(self, xml):
        Node.__init__(self)
        self.prefix, self.paras, self.suffix = self._split(xml)

    def xml(self):
        return self.prefix + emit_all(self.paras) + self.suffix


class Cell(ParaHolder):
    kind = 'c'

    def __init__(self, xml):
        Node.__init__(self)
        sub = [(s, e) for n, s, e in children(xml, TAG.match(xml).end(), xml.rindex('</')) if n == 'hp:subList']
        if not sub:
            raise EditError('subList 가 없는 표 칸입니다.')
        s, e = sub[0]
        pre, self.paras, suf = self._split(xml[s:e])
        self.prefix, self.suffix = xml[:s] + pre, suf + xml[e:]

    def xml(self):
        return self.prefix + emit_all(self.paras) + self.suffix

    def _num(self, element, name):
        m = re.search(r'<%s\b[^>]*\b%s="(\d+)"' % (element, name), self.suffix)
        return int(m.group(1)) if m else 0

    col = property(lambda self: self._num('hp:cellAddr', 'colAddr'))
    row = property(lambda self: self._num('hp:cellAddr', 'rowAddr'))
    colspan = property(lambda self: self._num('hp:cellSpan', 'colSpan') or 1)
    rowspan = property(lambda self: self._num('hp:cellSpan', 'rowSpan') or 1)
    height = property(lambda self: self._num('hp:cellSz', 'height'))
    width = property(lambda self: self._num('hp:cellSz', 'width'))

    def put(self, element, name, value):
        self.suffix = set_attr(self.suffix, element, name, value)

    def cols(self):
        return set(range(self.col, self.col + self.colspan))


class Row(Node):
    kind = 'r'

    def __init__(self, xml):
        Node.__init__(self)
        self.open, self.cells, self.close = split_kids(xml, 'hp:tc', Cell)
        if not self.cells:
            raise EditError('칸이 없는 표의 행입니다.')
        self.orig = None      # 원본에서의 행 번호. 복제본은 None

    def xml(self):
        return self.open + emit_all(self.cells) + self.close

    def height(self):
        hs = [c.height for c in self.cells if c.rowspan == 1]
        return max(hs) if hs else 0


class Table(Node):
    kind = 't'

    def __init__(self, xml):
        Node.__init__(self)
        self.prefix, self.rows, self.suffix = split_kids(xml, 'hp:tr', Row)
        self.caption = None      # 표에 달린 제목(캡션). 표 머리에는 CAPTION 자리만 남긴다. 주소는 표 주소 뒤에 .x0
        m = CAPTION_RE.search(self.prefix)
        if m:
            self.caption = Box(m.group(0))
            self.prefix = self.prefix[:m.start()] + CAPTION + self.prefix[m.end():]
        if not self.rows:
            raise EditError('행이 없는 표입니다.')
        for i, r in enumerate(self.rows):
            r.orig = i
        self.dirty = False
        self.colw = None      # 열 너비 (열을 바꾸거나 칸을 병합·분할할 때 계산)
        self.colmap = None    # 원본 열 번호 -> 지금 열 번호

    ncols = property(lambda self: int(attr(self.prefix, 'colCnt', '0')))

    def merged(self):
        return any(c.rowspan > 1 or c.colspan > 1 for r in self.rows for c in r.cells)

    def xml(self):
        if self.dirty:
            import tablelib
            tablelib.normalize(self)
        head = self.prefix.replace(CAPTION, self.caption.xml(), 1) if self.caption is not None else self.prefix
        return head + emit_all(self.rows) + self.suffix


def label(node, addr):
    """노드와 그 아래 모든 것에 주소를 붙인다."""
    node.addr = addr
    if isinstance(node, Para):
        for i, t in enumerate(node.tables):
            label(t, '%s.t%d' % (addr, i))
        for i, b in enumerate(node.boxes):
            label(b, '%s.x%d' % (addr, i))
    elif isinstance(node, Table):
        for i, r in enumerate(node.rows):
            label(r, '%s.r%d' % (addr, i))
        if node.caption is not None:
            label(node.caption, addr + '.x0')
    elif isinstance(node, Row):
        for i, c in enumerate(node.cells):
            label(c, '%s.c%d' % (addr, i))
    elif isinstance(node, ParaHolder):
        for i, p in enumerate(node.paras):
            label(p, '%s.p%d' % (addr, i))


EMPTY_CTRL = re.compile(r'<hp:ctrl\s*/>|<hp:ctrl>\s*</hp:ctrl>')
SETUP_RE = re.compile(r'<hp:secPr\b.*?</hp:secPr>|<hp:ctrl><hp:colPr\b[^>]*/></hp:ctrl>', re.S)
CARRY_RE = re.compile(r'<hp:ctrl><hp:pageNum\b[^>]*/></hp:ctrl>|<hp:ctrl><hp:(header|footer)\b.*?</hp:\1></hp:ctrl>', re.S)


def clone_node(node, addr=None):
    c = copy.deepcopy(node)
    c.before, c.after, c.deleted = [], [], False
    if isinstance(c, Row):
        c.orig = None
    if isinstance(c, Para):
        if '<hp:header' in c.own() or '<hp:footer' in c.own():
            raise EditError('%s: 머리말·꼬리말이 든 문단은 복제할 수 없습니다.' % node.addr)
        # 구역 설정은 구역에 하나만 있어야 한다
        c.parts = [SETUP_RE.sub('', p) if isinstance(p, str) else p for p in c.parts]
        c.parts = [fresh_ids(p) if isinstance(p, str) else p for p in c.parts]
        for t in walk_tables(c):
            t.prefix = fresh_ids(t.prefix)
        c.touched = False
    label(c, addr or (node.addr + '+'))
    return c


def mark_deletions(paras, skip=(), depth=0):
    """변경 추적의 지운 구간은 문단을 넘어 이어질 수 있다. 한 이야기(구역 본문, 칸, 글상자) 안에서 겹 수를 이어 준다."""
    for p in paras:
        p.del_in, p.del_skip = depth, skip
        for part, gone in p.live_parts():
            if isinstance(part, Table):
                if part.caption is not None:
                    mark_deletions(part.caption.paras, skip, 99 if gone else 0)
                for r in part.rows:
                    for c in r.cells:
                        mark_deletions(c.paras, skip, 99 if gone else 0)       # 지운 구간 안의 표는 칸의 글자도 지운 것이다
            elif isinstance(part, ParaHolder):
                mark_deletions(part.paras, skip, 99 if gone else 0)
        if depth or 'hp:delete' in p.own():
            depth = p._final()[1]


def tell_private_spec(spec, out):
    """원고(JSON)는 작업용이라고 일러 준다. 교사가 받는 폴더에 남거나 답에 이름이 나오지 않게."""
    if spec == '-':
        return
    near = os.path.dirname(os.path.abspath(spec)) == os.path.dirname(os.path.abspath(out))
    print('원고(%s)는 작업용입니다.%s 사용자에게는 한글 파일만 알립니다.' % (
        os.path.basename(spec), ' 결과와 같은 폴더에 있으니 전하기 전에 치우세요.' if near else ''))


def walk_paras(node):
    """node 아래의 모든 문단 (자신 포함, 최종 순서, 지운 것 제외)."""
    if isinstance(node, Para):
        yield node
        for part in node.parts:
            if not isinstance(part, str) and not getattr(part, 'deleted', False):
                for p in walk_paras(part):
                    yield p
    elif isinstance(node, Table):
        if node.caption is not None:
            for p in walk_paras(node.caption):
                yield p
        for r in flatten(node.rows):
            for c in flatten(r.cells):
                for p in walk_paras(c):
                    yield p
    elif isinstance(node, ParaHolder):
        for q in flatten(node.paras):
            for p in walk_paras(q):
                yield p


def walk_tables(node):
    if isinstance(node, Para):
        for part in node.parts:
            if getattr(part, 'deleted', False):
                continue
            if isinstance(part, Table):
                yield part
                for r in flatten(part.rows):
                    for c in flatten(r.cells):
                        for p in flatten(c.paras):
                            for t in walk_tables(p):
                                yield t
            elif isinstance(part, Box):
                for p in part.paras:
                    for t in walk_tables(p):
                        yield t


class Section:
    def __init__(self, index, name, xml):
        self.index, self.name = index, name
        decl_end = xml.index('?>') + 2 if xml.lstrip().startswith('<?xml') else 0
        root = TAG.search(xml, decl_end)
        tail = xml.rindex('</')
        kids = [(s, e) for n, s, e in children(xml, root.end(), tail) if n == 'hp:p']
        self.raw = xml
        self.paras = []
        if kids:
            self.head, self.tail = xml[:kids[0][0]], xml[kids[-1][1]:]
            for i, (s, e) in enumerate(kids):
                p = Para(xml[s:e])
                if i:
                    p.lead = xml[kids[i - 1][1]:s]
                self.paras.append(p)
        else:
            self.head, self.tail = xml, ''
        for i, p in enumerate(self.paras):
            label(p, ('p%d' % i) if index == 0 else ('s%d.p%d' % (index, i)))
        self.deleted = False
        self.moved = []

    def xml(self):
        if not self.paras:
            return self.raw                      # 문단이 없는 구역은 그대로 둔다
        live = flatten(self.paras)
        if not live:
            raise EditError('구역 s%d 의 문단을 모두 지울 수는 없습니다. 구역을 통째로 지우려면 delete 의 at 에 "s%d" 를 쓰세요.'
                            % (self.index, self.index))
        first = live[0]
        if first is not self.paras[0] and 'pageBreak="1"' in first.open:
            # 앞 문단을 지워 첫 문단이 됐으면, 그 문단의 쪽 나눔은 빈 쪽만 만든다
            first.open = first.open.replace('pageBreak="1"', 'pageBreak="0"', 1)
        setup, carry, cp = '', '', '0'
        if '<hp:secPr' not in first.own():
            # 구역 설정이 든 문단을 지웠거나 그 앞에 문단이 끼어들었다면, 구역 설정을 첫 문단으로 옮긴다.
            donor = next((p for p in self.paras if '<hp:secPr' in p.own()), None)
            if donor is not None:
                own = donor.own()
                setup = ''.join(m.group(0) for m in SETUP_RE.finditer(own))
                cp = (re.findall(r'<hp:run charPrIDRef="(\d+)"', own) or ['0'])[0]
                if not donor.deleted:
                    donor.parts = [SETUP_RE.sub('', p) if isinstance(p, str) else p for p in donor.parts]
        # 지운 문단에 걸려 있던 머리말·꼬리말·쪽 번호도 함께 옮긴다 (서식만 떼어 낼 때 사라지지 않게).
        for p in self.paras:
            if p.deleted and getattr(self, 'carry', True) and not getattr(p, '_carried', False):
                p._carried = True                    # 여러 번 불려도 한 번만 옮긴다
                for m in CARRY_RE.finditer(p.xml()):
                    carry += m.group(0)
                    kind = '쪽 번호' if 'pageNum' in m.group(0)[:30] else ('머리말' if m.group(1) == 'header' else '꼬리말')
                    self.moved.append('%s (%s 에 있던 것)' % (kind, p.addr))
        if setup or carry:
            run = '<hp:run charPrIDRef="%s">%s</hp:run>' % (cp, setup) if setup else ''
            if carry:
                run += '<hp:run charPrIDRef="%s">%s</hp:run>' % (cp, carry)
            # 문자열이 아니라 구조로 넣어야, 옮긴 머리말 안의 문단도 문서의 문단으로 세어진다
            at = None
            if not setup:
                # 구역 설정이 첫 문단에 그대로 있으면, 옮긴 것을 구역 설정 바로 뒤(단 설정 뒤)에 둔다.
                # 한글이 쓰는 순서와 같고, 구역 설정이 문단의 맨 앞에 남는다.
                for i, part in enumerate(first.parts):
                    if isinstance(part, str) and '<hp:secPr' in part:
                        m = re.search(r'</hp:secPr>|<hp:secPr\b[^>]*/>', part)
                        if m:
                            cut = m.end()
                            c = re.match(r'\s*<hp:ctrl>\s*<hp:colPr\b[^>]*/>\s*</hp:ctrl>', part[cut:])
                            if c:
                                cut += c.end()
                            at = (i, cut)
                        break
            if at:
                i, cut = at
                part = first.parts[i]
                first.parts[i:i + 1] = [part[:cut]] + parse_parts(carry) + [part[cut:]]
            else:
                first.parts[0:0] = parse_parts(run)
            label(first, first.addr)
        return self.head + emit_all(self.paras) + self.tail


RDF_HEAD = ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
            '<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" rdf:resource="Contents/header.xml"/></rdf:Description>'
            '<rdf:Description rdf:about="Contents/header.xml"><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#HeaderFile"/></rdf:Description>')
RDF_SEC = ('<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" rdf:resource="%s"/></rdf:Description>'
           '<rdf:Description rdf:about="%s"><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#SectionFile"/></rdf:Description>')
RDF_TAIL = '<rdf:Description rdf:about=""><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#Document"/></rdf:Description></rdf:RDF>'


def bundled(path):
    """스킬에 든 견본 문서를 찾는다. 글자 파일만 받는 곳(Gemini 스킬 등)에 올리려고
    견본을 '이름.hwpx.b64.txt' 로 바꿔 묶었으면, 임시 폴더에 풀어 그 경로를 준다."""
    import base64, os, tempfile
    packed = path + '.b64.txt'
    if os.path.isfile(path) or not os.path.isfile(packed):
        return path
    out = os.path.join(tempfile.gettempdir(), 'hwpxin-bundled', os.path.basename(path))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(packed, 'rb') as f:
        data = base64.b64decode(f.read())
    with open(out, 'wb') as f:
        f.write(data)
    return out


class Document:
    tracked = False      # 수정 기록(변경 추적)의 지운 글자가 남아 있나

    def __init__(self, path):
        import os
        path = bundled(path)
        if not os.path.isfile(path):
            raise EditError('파일이 없습니다: %s' % path)
        base = os.path.basename(path)
        try:
            with open(path, 'rb') as f:
                magic = f.read(8)
        except OSError:
            raise EditError('%s: 파일을 읽지 못했습니다. 클라우드(OneDrive, 구글 드라이브 등)에만 있는 파일이면 '
                            '먼저 컴퓨터에 내려받고, 한글에서 열려 있으면 닫은 뒤 다시 해 주세요.' % base)
        how = '한글에서 열어 "파일 → 다른 이름으로 저장" 에서 파일 형식을 "한글 표준 문서 (*.hwpx)" 로 바꿔 저장한 뒤 그 파일을 주세요.'
        if magic.startswith(b'\xd0\xcf\x11\xe0'):
            raise EditError('%s: 예전 형식(.hwp)의 한글 문서입니다. 먼저 "python3 scripts/hwp2hwpx.py 파일.hwp" 로 .hwpx 로 바꾼 뒤 '
                            '그 파일로 다시 해 주세요 (사용자에게 시키지 말고 직접 실행).' % base)
        if magic.startswith(b'%PDF'):
            raise EditError('%s: PDF 파일입니다. PDF 는 읽기만 됩니다 (read_hwpx.py 로 읽거나 받은 공문으로 넣기). '
                            '고치거나 채우려면 한글 파일(.hwpx, .hwp)이 필요합니다.' % base)
        if not magic:
            raise EditError('%s: 내용이 없는 빈 파일입니다. 내려받다 끊겼을 수 있으니 다시 받아 주세요.' % base)
        if magic.startswith((b'\xff\xd8\xff', b'\x89PNG', b'GIF8')) or base.lower().endswith('.heic'):
            raise EditError('%s: 사진·그림 파일입니다. 그림을 볼 수 있으면 이 파일을 직접 열어 눈으로 읽고, 옮긴 이름·숫자·날짜는 '
                            '원본과 대조해 달라고 한다. 볼 수 없으면 글자가 살아 있는 파일로 달라고 한다.' % base)
        try:
            z = zipfile.ZipFile(path)
        except zipfile.BadZipFile:
            raise EditError('%s: HWPX 문서가 아닙니다. 확장자만 .hwpx 이거나 파일이 손상되었습니다. .hwp 문서라면 %s' % (base, how))
        except OSError:
            raise EditError('%s: 파일을 끝까지 읽지 못했습니다. 클라우드에만 있는 파일이면 먼저 컴퓨터에 내려받아 주세요.' % base)
        try:
            with z:
                self.order = [i.filename for i in z.infolist() if not i.is_dir()]
                self.files = {n: z.read(n) for n in self.order}
                self.source = os.path.abspath(path)
                self.original = dict(self.files)        # 저장할 때 바뀌지 않은 항목은 원본 바이트를 그대로 옮긴다
        except (zipfile.BadZipFile, OSError, RuntimeError, zlib.error):
            raise EditError('%s: 파일이 손상되어 일부를 읽지 못했습니다. 다시 내려받거나 한글에서 다시 저장해 주세요.' % base)
        if any(n.startswith('word/') or n.startswith('xl/') or n.startswith('ppt/') for n in self.order):
            raise EditError('%s: 한글 문서가 아니라 MS 오피스 문서입니다. 워드(.docx)와 파워포인트(.pptx)는 읽기만 됩니다 (read_hwpx.py).' % base)
        if b'encryption-data' in self.files.get('META-INF/manifest.xml', b''):
            raise EditError('%s: 암호가 걸린 문서입니다. 한글에서 열어 문서 암호를 해제한 뒤 다시 저장해 주세요.' % base)
        names = sorted((n for n in self.order if SECTION_NAME.search(n)),
                       key=lambda n: int(SECTION_NAME.search(n).group(1)))
        if not names:
            raise EditError('%s: 본문이 들어 있지 않습니다. HWPX 문서가 맞는지 확인해 주세요.' % base)
        self.sections = []
        for i, n in enumerate(names):
            try:
                text = self.files[n].decode('utf-8')
                if '<hs:sec' not in text and ':sec ' not in text[:3000] and ':sec>' not in text[:3000]:
                    raise ValueError
                self.sections.append(Section(i, n, text))
                if '<hp:deleteBegin' in text:                      # 변경 추적(수정 기록)이 남은 문서
                    ends = set(re.findall(r'<hp:deleteEnd\b[^>]*?\bId="([^"]*)"', text))
                    begins = re.findall(r'<hp:deleteBegin\b[^>]*?\bId="([^"]*)"', text)
                    mark_deletions(self.sections[-1].paras, tuple(b for b in begins if b not in ends))
                    self.tracked = True
            except (UnicodeDecodeError, ValueError, AttributeError):
                raise EditError('%s: 본문(%s)을 읽을 수 없습니다. 한글 문서의 본문 형식이 아니거나 손상·암호화된 파일입니다. '
                                '한글에서 열리는 문서라면 다시 저장한 뒤 주세요.' % (base, n))
        self.names = {}     # 복제본에 붙인 이름
        self.owner = {}     # id(행) -> 그 행이 속한 표
        self.cell_owner = {}  # id(칸) -> 그 칸이 속한 표

    # ------------------------------------------------------------ 주소 찾기
    def find(self, addr):
        toks = str(addr).split('.')
        if toks[0] in self.names:
            node, toks = self.names[toks[0]], toks[1:]
            if type(node).__name__ == 'NewColumn':
                if len(toks) != 1 or not re.fullmatch(r'r\d+', toks[0]):
                    raise EditError('%s: 새 열의 칸은 이름.r3 처럼 원본 행 번호로 가리킵니다.' % addr)
                i = int(toks[0][1:])
                if i >= len(node.table.rows):
                    raise EditError('%s: 그런 행이 없습니다.' % addr)
                c = node.cell(node.table.rows[i])
                self.cell_owner[id(c)] = node.table
                return c
        else:
            sec = self.sections[0]
            m = re.fullmatch(r's(\d+)', toks[0])
            if m:
                i = int(m.group(1))
                if i >= len(self.sections):
                    raise EditError('%s: 구역은 s0~s%d 까지 있습니다.' % (addr, len(self.sections) - 1))
                sec, toks = self.sections[i], toks[1:]
                if not toks:
                    return sec
            node = sec
        for ti, tok in enumerate(toks):
            m = re.fullmatch(r'([ptxrck])(\d+)', tok)
            if not m:
                raise EditError('%s: 주소 조각 %r 을 읽을 수 없습니다. p12, p3.t0.r1.c2 같은 모양으로 적습니다.' % (addr, tok))
            k, i = m.group(1), int(m.group(2))
            if k == 'p' and isinstance(node, (Section, ParaHolder)):
                seq = node.paras
            elif k == 't' and isinstance(node, Para):
                seq = node.tables
            elif k == 'x' and isinstance(node, Para):
                seq = node.boxes
            elif k == 'x' and isinstance(node, Table):
                seq = [node.caption] if node.caption is not None else []
            elif k == 'r' and isinstance(node, Table):
                seq = node.rows
            elif k == 'c' and isinstance(node, Row):
                seq = node.cells
            elif k == 'k' and isinstance(node, Table):
                import tablelib
                if node.colmap is None:
                    node.colmap = list(range(tablelib.Layout(node).ncols))
                if i >= len(node.colmap):
                    raise EditError('%s: 그런 열이 없습니다 (열은 k0~k%d).' % (addr, len(node.colmap) - 1))
                if ti != len(toks) - 1:
                    raise EditError('%s: 열(k) 뒤에는 다른 주소 조각이 올 수 없습니다.' % addr)
                return tablelib.Column(node, i)
            else:
                raise EditError('%s: %r 는 여기서 쓸 수 없습니다. 문단 아래에는 t(표)·x(글상자), 표 아래에는 r(행)·k(열)·x0(표 제목), 행 아래에는 c(칸), 칸 아래에는 p(문단)가 옵니다.' % (addr, tok))
            if i >= len(seq):
                what = {'p': '문단', 't': '표', 'x': '글상자', 'r': '행', 'c': '칸'}[k]
                if not seq:
                    raise EditError('%s: 여기에는 %s가 없습니다 (%r).' % (addr, what, tok))
                raise EditError('%s: %r 가 없습니다 (%s는 0~%d 까지 있음).' % (addr, tok, what, len(seq) - 1))
            if k == 'r':
                self.owner[id(seq[i])] = node
            if k == 'c':
                self.cell_owner[id(seq[i])] = self.owner.get(id(node))
            node = seq[i]
        return node

    # ------------------------------------------------------------ 글자로 찾기
    def cells(self):
        """문서의 모든 표 칸을 (표, 행, 칸) 으로."""
        for sec in self.sections:
            if sec.deleted:
                continue
            for p in sec.paras:
                if p.deleted:               # 지운 문단 안의 칸은 찾지 않는다
                    continue
                for t in walk_tables(p):
                    for r in t.rows:
                        if r.deleted:
                            continue
                        for c in r.cells:
                            if c.deleted:
                                continue
                            self.owner[id(r)] = t
                            yield t, r, c

    def neighbor(self, table, row, cell, side):
        """칸의 오른쪽 칸 또는 아래 칸. 없으면 None."""
        if side == 'right':
            i = row.cells.index(cell)
            return row.cells[i + 1] if i + 1 < len(row.cells) else None
        ri = table.rows.index(row) + cell.rowspan
        if ri >= len(table.rows):
            return None
        for c in table.rows[ri].cells:
            if c.col <= cell.col < c.col + c.colspan:
                return c
        return None

    def find_label(self, label, side='right'):
        """글자가 label 인 칸을 찾아 그 옆(right)·아래(below)·자신(self)의 칸을 돌려준다."""
        key = squash(label)
        if not key:
            raise EditError('near 에 찾을 글자가 없습니다.')
        exact, partial = [], []
        for t, r, c in self.cells():
            txt = squash(c.text())
            if txt == key:
                exact.append((t, r, c))
            elif key in txt:
                partial.append((t, r, c))
        hits = exact or partial
        if not hits:
            raise EditError('"%s" 이 든 표의 칸을 찾지 못했습니다. read_hwpx.py --find 로 확인하세요.' % label)
        if len(hits) > 1:
            raise EditError('"%s" 이 든 칸이 %d개입니다 (%s). 더 긴 글자를 쓰거나 at 으로 주소를 적으세요.'
                            % (label, len(hits), ', '.join(c.addr for _, _, c in hits[:6])))
        t, r, c = hits[0]
        if side == 'self':
            return c
        if side not in ('right', 'below'):
            raise EditError('side 는 right, below, self 중 하나입니다.')
        n = self.neighbor(t, r, c, side)
        if n is None:
            raise EditError('"%s" 칸(%s)의 %s에 칸이 없습니다.' % (label, c.addr, '오른쪽' if side == 'right' else '아래'))
        return n

    # ------------------------------------------------------------ 저장
    def save(self, path, clean_meta=True):
        files = dict(self.files)
        live = [s for s in self.sections if not s.deleted]
        if not live:
            raise EditError('구역을 모두 지울 수는 없습니다.')
        for s in self.sections:
            files.pop(s.name, None)
        texts, new_names = [], []
        for i, s in enumerate(live):
            name = 'Contents/section%d.xml' % i
            # 속이 빈 <hp:ctrl/> 는 규격에 없는 것이다. 한글은 이것이 든 원본은 "손상된 문서"로 막지만,
            # 줄 배치 기록(linesegarray)을 뺀 결과 파일에서는 막지 못하고 꺼진다.
            xml = EMPTY_CTRL.sub('', s.xml())
            files[name] = xml.encode('utf-8')
            new_names.append(name)
            texts.append(xml)
        header = ''
        if 'Contents/header.xml' in files:
            header = files['Contents/header.xml'].decode('utf-8')
            header = re.sub(r'\bsecCnt="\d+"', 'secCnt="%d"' % len(live), header, count=1)
            files['Contents/header.xml'] = header.encode('utf-8')
        if 'Contents/content.hpf' not in files:      # 규격의 일부만 갖춘 파일: 구역만 바꿔 쓴다
            write_package(path, files, self.order + new_names, self)
            return
        hpf = files['Contents/content.hpf'].decode('utf-8')
        # 쓰이지 않는 그림은 패키지에서 뺀다 (지운 쪽의 로고 등이 남지 않게).
        used = set(re.findall(r'binaryItemIDRef="([^"]+)"', header + ''.join(texts)))
        for item in re.findall(r'<opf:item\b[^>]*/>', hpf):
            href, iid = attr(item, 'href', ''), attr(item, 'id', '')
            if SECTION_NAME.search(href) or (href.startswith('BinData/') and iid not in used):
                hpf = hpf.replace(item, '')
                if href.startswith('BinData/'):
                    files.pop(href, None)
        sec_items = ''.join('<opf:item id="section%d" href="%s" media-type="application/xml"/>' % (i, n)
                            for i, n in enumerate(new_names))
        hpf = hpf.replace('</opf:manifest>', sec_items + '</opf:manifest>', 1)
        spine = '<opf:spine><opf:itemref idref="header" linear="yes"/>' + ''.join(
            '<opf:itemref idref="section%d" linear="yes"/>' % i for i in range(len(live))) + '</opf:spine>'
        hpf = re.sub(r'<opf:spine>.*?</opf:spine>', lambda m: spine, hpf, flags=re.S)
        if clean_meta:
            hpf = re.sub(r'<opf:title>.*?</opf:title>', '<opf:title/>', hpf, flags=re.S)
            hpf = re.sub(r'(<opf:meta name="[^"]*" content="text")>[^<]*</opf:meta>', r'\1/>', hpf)
        files['Contents/content.hpf'] = hpf.encode('utf-8')
        if 'META-INF/container.rdf' in files:
            files['META-INF/container.rdf'] = (RDF_HEAD + ''.join(RDF_SEC % (n, n) for n in new_names) + RDF_TAIL).encode('utf-8')
        # 미리보기는 원본의 것이므로 글자는 새로 쓰고 그림은 뺀다.
        files.pop('Preview/PrvImage.png', None)
        preview = '\r\n'.join(unesc(''.join(m.group(1) or '' for m in SLOT_RE.finditer(t))) for t in texts)
        files['Preview/PrvText.txt'] = preview[:2000].encode('utf-8')
        write_package(path, files, self.order, self)


def write_package(path, files, order, doc=None):
    """mimetype 을 첫 항목, 무압축으로 두고 나머지를 압축해 쓴다. doc 을 주면 바뀌지 않은 항목은 원본 바이트를 그대로 옮긴다."""
    if doc is not None and getattr(doc, 'source', None):
        import os as _os
        import ziprw
        if _os.path.abspath(path) != doc.source:
            ziprw.write(path, files, order, doc.source, doc.original)
            return
        tmp = path + '.tmp-hwpxin'
        ziprw.write(tmp, files, order, doc.source, doc.original)
        _os.replace(tmp, path)
        return
    names = ['mimetype'] if 'mimetype' in files else []
    for n in order:
        if n in files and n not in names:
            names.append(n)
    names += sorted(n for n in files if n not in names)
    with zipfile.ZipFile(path, 'w') as z:
        for n in names:
            data = files[n]
            if isinstance(data, str):
                data = data.encode('utf-8')
            info = zipfile.ZipInfo(n, date_time=(2020, 1, 1, 0, 0, 0))
            stored = n == 'mimetype'
            info.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            z.writestr(info, data, compresslevel=None if stored else zlib.Z_DEFAULT_COMPRESSION)


FORM_HEAD = re.compile(r'\s*(?:(?:\d{1,2}|[Ⅰ-Ⅻ]|[가-하])[.)]\s*)?([\[［<〈【]\s*(?:별지\s*)?(?:제\s*)?서식\s*(?:제\s*)?\d+\s*호?\s*(?:서식)?\s*[\]］>〉】][^\[［<〈【\n]{0,24}'
                       r'|별지\s*제?\s*\d+\s*호\s*서식[^\n]{0,24})')


def form_heads(doc):
    """문서에 든 서식 머리([서식 2] 참여 신청서, <서식 1>, 별지 제1호 서식 …). [(이름, 주소, 끝 주소)] — 끝 주소는 다음 서식 앞 문단."""
    found = []
    for sec in doc.sections:
        if getattr(sec, 'deleted', False):
            continue
        tops = list(sec.paras)
        for i, p in enumerate(tops):
            m = FORM_HEAD.match(p.text())
            if m:
                label = re.sub(r'\s*\d{4}\.\s*\d+\.\s*\d+\..*$', '', m.group(1)).strip()
                if label not in [f[0] for f in found]:
                    found.append([label, p.addr, tops[-1].addr, sec, i])
    for k in range(len(found) - 1):
        if found[k][3] is found[k + 1][3] and found[k + 1][4] > 0:
            found[k][2] = found[k][3].paras[found[k + 1][4] - 1].addr
    return [(f[0], f[1], f[2]) for f in found]


def many_forms_note(doc, ops):
    """서식이 여럿인 파일을 하나도 덜어 내지 않고 채웠으면 알릴 글. 아니면 None."""
    forms = form_heads(doc)
    if len(forms) < 2:
        return None
    sec = doc.sections[0]
    first = next((i for i, p in enumerate(sec.paras) if p.addr == forms[0][1]), 0)
    front = [p for p in sec.paras[:first] if p.text().strip() or '<hp:tbl' in p.own()]
    keeps = [o for o in ops or [] if (o or {}).get('op') == 'keep']
    if keeps:
        idx = {p.addr: i for i, p in enumerate(sec.paras)}
        start = min(idx.get(o.get('from'), first) for o in keeps)
        if front and start < first:
            return ('남긴 범위(keep)에 서식이 아닌 안내·계획 부분 %s~%s 도 들어 있습니다. 공문이 서식만 내라고 했으면 from 을 서식 머리(%s)부터로 고친다.'
                    % (sec.paras[start].addr, sec.paras[first - 1].addr, ', '.join('%s %s' % (f[0], f[1]) for f in forms)))
        return None
    if any((o or {}).get('op') == 'delete' for o in ops or []):
        return None
    lead = (' 그 앞 %s~%s 는 서식이 아닌 안내·계획 부분이다.' % (sec.paras[0].addr, sec.paras[first - 1].addr)) if front else ''
    return ('이 파일에는 서식이 %d개 있고 모두 남아 있습니다: %s.%s 공문이나 사용자가 그중 하나만 내라고 했으면 '
            '사용자에게 묻지 말고 그 서식 범위만 keep 으로 남겨 다시 만든다 (예: {"op": "keep", "from": "%s", "to": "%s"}). '
            '모두 내라고 했거나 말이 없으면 그대로 둔다.'
            % (len(forms), ', '.join('%s(%s~%s)' % f for f in forms), lead, forms[0][1], forms[0][2]))

"""ODT 문서(업무관리시스템에서 내려받은 공문 본문)의 글자를 읽는다. 읽기 전용.

주소는 p0, p1, ... (글자가 있는 문단을 순서대로 센 것) 하나뿐이다.
"""
import bisect
import re
import zipfile


class OdtPara:
    def __init__(self, addr, text, cell=''):
        self.addr, self.plain = addr, text
        self.cell = cell                  # 표 안의 글이면 "표1 2행 1칸". 주소(p번호)는 표와 상관없이 그대로다

    def text(self):
        return self.plain


def table_places(xml, table, row, cells, span=None):
    """XML 안의 위치를 주면 그 글이 어느 표의 몇째 행·칸인지("표1 2행 1칸") 내는 함수. 표 밖이면 빈 글자.
    cells: 칸 태그들 (합쳐져 가려진 칸의 태그도). span: 칸 바로 뒤에서 가로로 합친 수를 찾는 정규식."""
    rx = re.compile(r'<(/?)(%s)(?=[\s/>])([^>]*)>' % '|'.join([table, row] + cells))
    marks, stack, count = [(0, '')], [], 0
    for m in rx.finditer(xml):
        shut, tag, attrs = m.group(1), m.group(2), m.group(3)
        if tag == table:
            if not shut and not attrs.endswith('/'):
                count += 1
                stack.append([count, 0, 0, 0])            # 표 번호, 행, 지금 칸, 다음 칸
            elif shut and stack:
                stack.pop()
        elif not stack:
            continue
        elif tag == row:
            if not shut:
                stack[-1][1:] = [stack[-1][1] + 1, 0, 0]
        elif not shut:
            t = stack[-1]
            n = span.match(xml, m.end()) if span else None
            t[2], t[3] = t[3] + 1, t[3] + (int(n.group(1)) if n else 1)
        marks.append((m.end(), '표%d %d행 %d칸' % tuple(stack[-1][:3]) if stack and stack[-1][2] else ''))
    starts = [a for a, _ in marks]
    return lambda pos: marks[bisect.bisect_right(starts, pos) - 1][1]


class OdtDoc:
    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            xml = z.read('content.xml').decode('utf-8')
        body = xml[xml.find('<office:body'):]
        self.paras = []
        place = table_places(body, 'table:table', 'table:table-row', ['table:table-cell', 'table:covered-table-cell'])
        for m in re.finditer(r'<text:(p|h)\b[^>]*?(?:/>|>(.*?)</text:\1>)', body, re.S):
            inner = m.group(2) or ''
            inner = re.sub(r'<text:s\b[^>]*text:c="(\d+)"[^>]*/>', lambda s: ' ' * int(s.group(1)), inner)
            inner = re.sub(r'<text:(s|tab)\b[^>]*/>', ' ', inner)
            inner = re.sub(r'<text:line-break\s*/>', '\n', inner)
            t = re.sub(r'<[^>]+>', '', inner)
            for a, b in (('&lt;', '<'), ('&gt;', '>'), ('&quot;', '"'), ('&apos;', "'"), ('&amp;', '&')):
                t = t.replace(a, b)
            if t.strip():
                self.paras.append(OdtPara('p%d' % len(self.paras), t, place(m.start())))

    def find(self, addr):
        m = re.fullmatch(r'p(\d+)', str(addr))
        if not m or int(m.group(1)) >= len(self.paras):
            raise ValueError('%s: 본문의 문단은 p0~p%d 입니다.' % (addr, len(self.paras) - 1))
        return self.paras[int(m.group(1))]

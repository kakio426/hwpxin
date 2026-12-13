"""XLSX 서식을 읽고 칸의 값을 채운다 (표준 라이브러리만 사용).

서식(글꼴, 테두리, 병합, 열 너비)은 그대로 두고 칸의 값만 바꾼다.
주소는 '시트이름!B3' 또는 첫 시트라면 'B3'.
"""
import re
import zipfile
import zlib

NS = r'(?:\w+:)?'          # 한컴 셀은 모든 태그에 x: 접두어를 붙인다
CELL = re.compile(r'<(%s)c\b([^>]*?)(?:/>|>(.*?)</\1c>)' % NS, re.S)


def texts(xml):
    return ''.join(re.findall(r'<%st\b[^>]*>(.*?)</%st>' % (NS, NS), xml, re.S))


class XlsxError(Exception):
    pass


def _unesc(s):
    for a, b in (('&lt;', '<'), ('&gt;', '>'), ('&quot;', '"'), ('&apos;', "'"), ('&amp;', '&')):
        s = s.replace(a, b)
    return s


def _esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _attr(tag, name):
    m = re.search(r'\b%s="([^"]*)"' % name, tag)
    return m.group(1) if m else None


def col_num(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


class Xlsx:
    def __init__(self, path):
        if not zipfile.is_zipfile(path):
            raise XlsxError('XLSX 파일이 아닙니다 (옛 .xls 이거나 암호가 걸린 파일일 수 있습니다). 엑셀에서 .xlsx 로 다시 저장해 주세요.')
        with zipfile.ZipFile(path) as z:
            self.order = [i.filename for i in z.infolist() if not i.is_dir()]
            self.files = {n: z.read(n) for n in self.order}
        wb = self.files['xl/workbook.xml'].decode('utf-8')
        rels = self.files['xl/_rels/workbook.xml.rels'].decode('utf-8')
        target = {_attr(m, 'Id'): _attr(m, 'Target') for m in re.findall(r'<Relationship\b[^>]*>', rels)}
        self.sheets = []      # (이름, 파일 경로)
        for m in re.findall(r'<%ssheet\b[^>]*>' % NS, wb):
            t = target.get(_attr(m, 'r:id'), '')
            t = t[1:] if t.startswith('/') else 'xl/' + t
            self.sheets.append((_unesc(_attr(m, 'name')), t))
        self.strings = []
        if 'xl/sharedStrings.xml' in self.files:
            sst = self.files['xl/sharedStrings.xml'].decode('utf-8')
            for si in re.findall(r'<%ssi\b[^>]*?(?:/>|>(.*?)</%ssi>)' % (NS, NS), sst, re.S):
                si = re.sub(r'<%srPh\b.*?</%srPh>' % (NS, NS), '', si or '', flags=re.S)       # 후리가나 제외
                self.strings.append(_unesc(texts(si)))

    def _sheet(self, name=None):
        if name is None:
            return self.sheets[0]
        for s in self.sheets:
            if s[0] == name:
                return s
        raise XlsxError('시트 "%s" 가 없습니다. 있는 시트: %s' % (name, ', '.join(s[0] for s in self.sheets)))

    def _value(self, attrs, inner):
        t = _attr(attrs, 't')
        if inner is None:
            return ''
        if t == 'inlineStr':
            return _unesc(texts(inner))
        v = re.search(r'<%sv>(.*?)</%sv>' % (NS, NS), inner, re.S)
        if not v:
            return ''
        if t == 's':
            return self.strings[int(v.group(1))]
        return _unesc(v.group(1))

    def cells(self, sheet=None):
        """(주소, 값, 수식 여부) 를 값이 있는 칸만 순서대로."""
        name, path = self._sheet(sheet)
        xml = self.files[path].decode('utf-8')
        for m in CELL.finditer(xml):
            val = self._value(m.group(2), m.group(3))
            formula = bool(m.group(3) and re.search(r'<%sf\b' % NS, m.group(3)))
            if val != '' or formula:
                yield _attr(m.group(2), 'r'), val, formula

    def get(self, addr):
        """'시트!B3' 또는 'B3' 칸의 값 (없으면 빈 글자)."""
        sheet = None
        if '!' in addr:
            sheet, addr = addr.rsplit('!', 1)
        for a, v, _ in self.cells(sheet):
            if a == addr:
                return v
        return ''

    def merged(self, sheet=None):
        name, path = self._sheet(sheet)
        return re.findall(r'<%smergeCell ref="([^"]+)"' % NS, self.files[path].decode('utf-8'))

    def set(self, addr, value):
        """칸의 값을 바꾼다. 서식 번호(s)는 유지한다. 수식 칸은 거부한다."""
        sheet = None
        if '!' in addr:
            sheet, addr = addr.rsplit('!', 1)
        m = re.fullmatch(r'([A-Z]+)(\d+)', addr)
        if not m:
            raise XlsxError('%s: 칸 주소는 B3 또는 시트이름!B3 모양으로 적습니다.' % addr)
        name, path = self._sheet(sheet)
        xml = self.files[path].decode('utf-8')
        P = re.search(r'<(%s)sheetData\b' % NS, xml).group(1)       # 이 파일이 쓰는 접두어
        if isinstance(value, bool) or value is None or value == '':
            body, t = '', None
        elif isinstance(value, (int, float)):
            body, t = '<%sv>%s</%sv>' % (P, value, P), None
        else:
            keep = ' xml:space="preserve"' if str(value) != str(value).strip() or '\n' in str(value) else ''
            body, t = '<%sis><%st%s>%s</%st></%sis>' % (P, P, keep, _esc(value), P, P), 'inlineStr'

        def cell_xml(style):
            a = ' r="%s"' % addr + (' s="%s"' % style if style else '') + (' t="%s"' % t if t else '')
            return '<%sc%s>%s</%sc>' % (P, a, body, P) if body else '<%sc%s/>' % (P, a)

        cm = re.search(r'<%sc\b[^>]*\br="%s"[^>]*?(?:/>|>.*?</%sc>)' % (NS, addr, NS), xml, re.S)
        if cm:
            if re.search(r'<%sf\b' % NS, cm.group(0)):
                raise XlsxError('%s!%s 는 수식이 든 칸입니다. 수식은 바꾸지 않습니다.' % (name, addr))
            style = _attr(cm.group(0)[:cm.group(0).find('>') + 1], 's')
            xml = xml[:cm.start()] + cell_xml(style) + xml[cm.end():]
        else:
            rm = re.search(r'<%srow\b[^>]*\br="%s"[^>]*?(/>|>(.*?)</%srow>)' % (NS, m.group(2), NS), xml, re.S)
            if not rm:
                raise XlsxError('%s!%s: 서식에 없는 행입니다. 서식에 이미 있는 행의 칸만 채울 수 있습니다.' % (name, addr))
            head_end = xml.find('>', rm.start()) + 1
            if rm.group(1) == '/>':
                head = xml[rm.start():head_end - 2]
                xml = xml[:rm.start()] + head + '>' + cell_xml(None) + '</%srow>' % P + xml[rm.end():]
            else:
                inner_start, inner = head_end, rm.group(2)
                pos, want = len(inner), col_num(m.group(1))
                for c in CELL.finditer(inner):
                    ref = _attr(c.group(2), 'r') or ''
                    if col_num(re.match(r'[A-Z]+', ref).group(0)) > want:
                        pos = c.start()
                        break
                xml = xml[:inner_start + pos] + cell_xml(None) + xml[inner_start + pos:]
        self.files[path] = xml.encode('utf-8')

    def save(self, path):
        # 계산 결과 캐시가 있으면 엑셀이 열 때 다시 계산하게 한다
        self.files.pop('xl/calcChain.xml', None)
        ct = self.files['[Content_Types].xml'].decode('utf-8')
        self.files['[Content_Types].xml'] = re.sub(r'<Override[^>]*calcChain[^>]*/>', '', ct).encode('utf-8')
        rels = self.files['xl/_rels/workbook.xml.rels'].decode('utf-8')
        self.files['xl/_rels/workbook.xml.rels'] = re.sub(r'<Relationship[^>]*calcChain[^>]*/>', '', rels).encode('utf-8')
        # 저장된 수식 결과(예: SUM 의 0)를 믿지 말고 열 때 다시 계산하라고 적는다
        wb = self.files['xl/workbook.xml'].decode('utf-8')
        m = re.search(r'<(\w+:)?calcPr\b([^>]*?)(/?)>', wb)
        if m and 'fullCalcOnLoad' not in m.group(2):
            wb = wb[:m.start()] + '<%scalcPr%s fullCalcOnLoad="1"%s>' % (m.group(1) or '', m.group(2), m.group(3)) + wb[m.end():]
        elif not m:
            # 순서를 지켜 definedNames(없으면 sheets) 바로 뒤에 넣는다
            pm = re.search(r'</(\w+:)?definedNames>', wb) or re.search(r'</(\w+:)?sheets>', wb)
            if pm:
                wb = wb[:pm.end()] + '<%scalcPr fullCalcOnLoad="1"/>' % (pm.group(1) or '') + wb[pm.end():]
        self.files['xl/workbook.xml'] = wb.encode('utf-8')
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
            for n in self.order:
                if n in self.files:
                    z.writestr(n, self.files[n])

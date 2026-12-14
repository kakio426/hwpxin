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


def split_addr(addr):
    """'B3' → (2, 3). '$B$3' 도 받는다."""
    m = re.fullmatch(r'\$?([A-Z]+)\$?(\d+)', addr.strip())
    if not m:
        return None
    return col_num(m.group(1)), int(m.group(2))


def col_name(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def expand(ref):
    """'B3:C5' 나 'B3' 를 칸 주소 목록으로. 너무 큰 범위(열 전체 등)는 앞 2000칸까지만."""
    out = []
    for part in ref.replace('$', '').split():
        a, _, b = part.partition(':')
        p, q = split_addr(a), split_addr(b or a)
        if not p or not q:
            continue
        for r in range(min(p[1], q[1]), max(p[1], q[1]) + 1):
            for c in range(min(p[0], q[0]), max(p[0], q[0]) + 1):
                out.append('%s%d' % (col_name(c), r))
                if len(out) >= 2000:
                    return out
    return out


OPS_KO = {'between': '%s 이상 %s 이하', 'notBetween': '%s 미만 또는 %s 초과', 'equal': '%s 와 같음', 'notEqual': '%s 가 아님',
          'greaterThan': '%s 초과', 'lessThan': '%s 미만', 'greaterThanOrEqual': '%s 이상', 'lessThanOrEqual': '%s 이하'}
TYPE_KO = {'whole': '정수', 'decimal': '수', 'textLength': '글자 수', 'date': '날짜', 'time': '시각'}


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

    def formula_refs(self, sheet=None):
        """이 시트의 수식이 참조하는 같은 시트의 칸 주소 집합 (SUM(B3:B8) 의 B3…B8 등)."""
        name, path = self._sheet(sheet)
        xml = self.files[path].decode('utf-8')
        refs = set()
        for f in re.findall(r'<%sf\b[^>]*>(.*?)</%sf>' % (NS, NS), xml, re.S):
            f = _unesc(f)
            f = re.sub(r"'[^']*'![$A-Z0-9:]+|\b\w+![$A-Z0-9:]+", '', f)       # 다른 시트 참조는 뺀다
            for m in re.finditer(r'\$?[A-Z]{1,3}\$?\d+(?::\$?[A-Z]{1,3}\$?\d+)?', f):
                refs.update(expand(m.group(0)))
        return refs

    def validations(self, sheet=None):
        """양식에 걸린 입력 규칙. [{'cells': [...], 'type', 'operator', 'f1', 'f2', 'blank': bool}]"""
        name, path = self._sheet(sheet)
        xml = self.files[path].decode('utf-8')
        out = []
        for m in re.finditer(r'<(%s)dataValidation\b([^>]*?)(?:/>|>(.*?)</\1dataValidation>)' % NS, xml, re.S):
            attrs, inner = m.group(2), m.group(3) or ''
            f1 = re.search(r'<%sformula1>(?:<%sf>)?(.*?)(?:</%sf>)?</%sformula1>' % (NS, NS, NS, NS), inner, re.S)
            f2 = re.search(r'<%sformula2>(?:<%sf>)?(.*?)(?:</%sf>)?</%sformula2>' % (NS, NS, NS, NS), inner, re.S)
            sq = _attr(attrs, 'sqref') or ''
            if not sq:
                sm = re.search(r'<%ssqref>(.*?)</%ssqref>' % (NS, NS), inner, re.S)
                sq = sm.group(1) if sm else ''
            typ = _attr(attrs, 'type') or 'any'
            if typ in ('any', 'custom'):
                continue
            out.append({'cells': expand(sq), 'sqref': sq, 'type': typ, 'operator': _attr(attrs, 'operator') or 'between',
                        'f1': _unesc(f1.group(1)) if f1 else '', 'f2': _unesc(f2.group(1)) if f2 else '',
                        'blank': _attr(attrs, 'allowBlank') == '1', 'sheet': name})
        return out

    def _operand(self, f, sheet, offset):
        """규칙의 식 하나를 값으로. 수, 같은 시트 칸 주소(상대 주소는 칸만큼 옮김). 모르면 None."""
        f = f.strip().lstrip('=')
        try:
            return float(f)
        except ValueError:
            pass
        m = re.fullmatch(r'(\$?)([A-Z]{1,3})(\$?)(\d+)', f)
        if not m:
            return None
        c, r = col_num(m.group(2)), int(m.group(4))
        if not m.group(1):
            c += offset[0]
        if not m.group(3):
            r += offset[1]
        v = self.get('%s!%s%d' % (sheet, col_name(c), r))
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    def choices(self, rule):
        """목록 규칙의 고를 수 있는 값."""
        f = rule['f1'].strip()
        if f.startswith('"') and f.endswith('"'):
            return [x.strip() for x in f[1:-1].split(',')]
        sh, _, ref = f.lstrip('=').rpartition('!')
        sh = sh.strip("'") or rule['sheet']
        try:
            return [v for v in (self.get('%s!%s' % (sh, a)) for a in expand(ref)) if v != '']
        except XlsxError:
            return None

    def describe(self, rule):
        if rule['type'] == 'list':
            ch = self.choices(rule)
            return '고르는 칸: %s' % (', '.join(ch) if ch else rule['f1'])
        op = OPS_KO.get(rule['operator'], rule['operator'] + ' %s %s')
        args = (rule['f1'], rule['f2']) if op.count('%s') == 2 else (rule['f1'],)
        return '%s, %s' % (TYPE_KO.get(rule['type'], rule['type']), op % args)

    def check_rules(self, sheet=None, only=None):
        """채운 값이 입력 규칙을 어기는 칸: [(주소, 값, 규칙 설명)]. only 가 있으면 그 칸만 본다."""
        name, _ = self._sheet(sheet)
        bad = []
        for rule in self.validations(name):
            top = split_addr(rule['cells'][0]) if rule['cells'] else None
            for a in rule['cells']:
                if only is not None and a not in only:
                    continue
                v = self.get('%s!%s' % (name, a))
                if v == '':
                    continue
                if rule['type'] == 'list':
                    ch = self.choices(rule)
                    if ch and str(v).strip() not in ch:
                        bad.append((a, v, self.describe(rule)))
                    continue
                if rule['type'] not in ('whole', 'decimal', 'textLength'):
                    continue
                if rule['type'] == 'textLength':
                    x = float(len(str(v)))
                else:
                    try:
                        x = float(v)
                    except ValueError:
                        bad.append((a, v, self.describe(rule) + ' (숫자가 아님)'))
                        continue
                    if rule['type'] == 'whole' and x != int(x):
                        bad.append((a, v, self.describe(rule)))
                        continue
                p = split_addr(a)
                off = (p[0] - top[0], p[1] - top[1]) if top and p else (0, 0)
                lo, hi = self._operand(rule['f1'], name, off), self._operand(rule['f2'], name, off)
                o = rule['operator']
                if lo is None or (o in ('between', 'notBetween') and hi is None):
                    continue
                ok = {'between': lambda: lo <= x <= hi, 'notBetween': lambda: not lo <= x <= hi, 'equal': lambda: x == lo,
                      'notEqual': lambda: x != lo, 'greaterThan': lambda: x > lo, 'lessThan': lambda: x < lo,
                      'greaterThanOrEqual': lambda: x >= lo, 'lessThanOrEqual': lambda: x <= lo}.get(o, lambda: True)()
                if not ok:
                    bad.append((a, v, self.describe(rule)))
        return bad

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


PLAIN_NUM = re.compile(r'-?(?:0|[1-9]\d*)(?:\.\d+)?')


def as_number(v):
    """'52', '3.5' 처럼 숫자만 든 글자는 숫자로 (엑셀에 손으로 칠 때와 같다). '010…', '1,234' 는 글자 그대로."""
    if isinstance(v, str) and PLAIN_NUM.fullmatch(v.strip()):
        t = v.strip()
        return float(t) if '.' in t else int(t)
    return v


def fill(x, ops, resolve=lambda v: v, values=None):
    """편집 명령(set, clear)으로 칸을 채운다. task.py build 와 edit_hwpx.py 가 같이 쓴다.

    돌려주는 것: (채운 칸 {시트: 칸들}, ○○ 대신 비워 둔 칸, 입력 규칙에 어긋난 [(주소, 값, 이유)]).
    """
    values = values or {}
    touched, blanked, numeric = {}, [], {}

    def numeric_cells(sh):
        if sh not in numeric:
            cells = set(x.formula_refs(sh))
            for rule in x.validations(sh):
                if rule['type'] in ('whole', 'decimal'):
                    cells.update(rule['cells'])
            numeric[sh] = cells
        return numeric[sh]

    def split(i, addr):
        sh, _, cell = addr.rpartition('!')
        m = re.fullmatch(r'([A-Za-z]+)(\d+)', cell)
        if not m:
            raise XlsxError('ops[%d]: 칸 주소 "%s" 를 읽지 못했습니다 (예: A5).' % (i, addr))
        return sh or None, col_num(m.group(1).upper()), int(m.group(2))

    for i, op in enumerate(ops or []):
        if op.get('op') == 'clear' and 'from' in op and 'to' in op:
            # 예시 행 비우기: 범위 안에서 값이 든 칸만 비운다 (수식 칸은 그대로)
            sh, c1, r1 = split(i, op['from'])
            _, c2, r2 = split(i, op['to'])
            for addr, val, is_formula in list(x.cells(sh)):
                _, c, r = split(i, addr)
                if min(c1, c2) <= c <= max(c1, c2) and min(r1, r2) <= r <= max(r1, r2) and not is_formula and val != '':
                    x.set((sh + '!' if sh else '') + addr.rpartition('!')[2], '')
            continue
        if op.get('op') != 'set' or 'at' not in op or 'text' not in op:
            raise XlsxError('ops[%d]: 엑셀에는 {"op": "set", "at": "B3", "text": "..."} 와 {"op": "clear", "from": "A5", "to": "K24"} 만 쓸 수 있습니다.' % i)
        v = op['text']
        got = as_number(resolve(v) if isinstance(v, str) else v)
        # 칸에 숫자 사실 하나만 들어가면 글자가 아니라 숫자로 쓴다 (그래야 양식의 SUM 이 센다)
        m = re.fullmatch(r'\s*\{\{\s*([^|{}]+?)\s*(?:\|\s*(?:plain|num)\s*)?\}\}\s*', v) if isinstance(v, str) else None
        sh, _, cell = op['at'].rpartition('!')
        sh = sh or x.sheets[0][0]
        if m:
            num = values.get(m.group(1).strip())
            if isinstance(num, (int, float)) and not isinstance(num, bool):
                got = num
            elif num in (None, '') and cell in numeric_cells(sh):
                got = ''                # 수식이 셈하는 칸에 ○○ 를 넣으면 합계가 깨진다. 비워 두고 알린다
                blanked.append(op['at'])
        x.set(op['at'], got)
        touched.setdefault(sh, set()).add(cell)
    bad = []
    for sh, cells in touched.items():
        for addr, val, why in x.check_rules(sh, only=cells):
            bad.append((addr if sh == x.sheets[0][0] else '%s!%s' % (sh, addr), val, why))
    return touched, blanked, bad

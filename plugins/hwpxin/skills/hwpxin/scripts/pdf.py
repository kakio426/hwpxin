"""PDF 문서의 글자를 읽는다. 읽기 전용.

주소는 p0, p1, ... (글자가 있는 문단을 순서대로 센 것) 하나뿐이다. ODT 본문과 같은 모양이다.

읽는 길은 둘이다.
  1. 실행 환경에 PDF 도구(pdfminer.six, pypdf, PyPDF2)가 이미 있으면 그것을 쓴다.
  2. 없으면 이 파일의 자체 해석기로 읽는다 (Python 표준 라이브러리만 씀).
스캔한 그림으로 된 PDF 는 글자가 없어서 읽지 못한다. 암호·보안이 걸린 PDF 도 자체 해석기로는 읽지 못한다.
표는 칸 구분 없이 줄 단위 글자로만 나온다.
"""
import re
import zlib

from odt import OdtDoc, OdtPara


class PdfError(Exception):
    pass


# ───────────────────────── 객체 해석 ─────────────────────────

class Ref:
    __slots__ = ('num',)

    def __init__(self, num):
        self.num = num


class Name(str):
    pass


class Stream:
    __slots__ = ('dict', 'raw')

    def __init__(self, d, raw):
        self.dict, self.raw = d, raw


WS = b' \t\r\n\x0c\x00'
DELIM = b'()<>[]{}/%'
_NUM = re.compile(rb'[+-]?(?:\d+\.?\d*|\.\d+)')
_ESC = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\x0c', b'(': b'(', b')': b')', b'\\': b'\\'}


class Lexer:
    def __init__(self, data, pos=0):
        self.d, self.p = data, pos

    def skip(self):
        d, n = self.d, len(self.d)
        while self.p < n:
            c = d[self.p]
            if c in WS:
                self.p += 1
            elif c == 0x25:                                   # % 주석
                while self.p < n and d[self.p] not in b'\r\n':
                    self.p += 1
            else:
                break

    def token(self):
        """다음 토큰. (종류, 값). 종류: num, name, str, op, [, ], <<, >>, eof"""
        self.skip()
        d, p = self.d, self.p
        if p >= len(d):
            return 'eof', None
        c = d[p:p + 1]
        if c == b'/':
            q = p + 1
            while q < len(d) and d[q] not in WS and d[q] not in DELIM:
                q += 1
            self.p = q
            raw = re.sub(rb'#([0-9A-Fa-f]{2})', lambda m: bytes([int(m.group(1), 16)]), d[p + 1:q])
            return 'name', Name(raw.decode('latin-1'))
        if c == b'(':
            out, depth, q = bytearray(), 1, p + 1
            while q < len(d):
                ch = d[q:q + 1]
                if ch == b'\\':
                    nx = d[q + 1:q + 2]
                    if nx in _ESC:
                        out += _ESC[nx]; q += 2
                    elif nx.isdigit():
                        m = re.match(rb'[0-7]{1,3}', d[q + 1:q + 4])
                        out.append(int(m.group(), 8) & 255); q += 1 + len(m.group())
                    elif nx in (b'\r', b'\n'):
                        q += 3 if d[q + 1:q + 3] == b'\r\n' else 2
                    else:
                        out += nx; q += 2
                    continue
                if ch == b'(':
                    depth += 1
                elif ch == b')':
                    depth -= 1
                    if not depth:
                        q += 1
                        break
                out += ch
                q += 1
            self.p = q
            return 'str', bytes(out)
        if c == b'<':
            if d[p + 1:p + 2] == b'<':
                self.p = p + 2
                return '<<', None
            q = d.find(b'>', p)
            q = len(d) if q < 0 else q
            hx = re.sub(rb'[^0-9A-Fa-f]', b'', d[p + 1:q])
            if len(hx) % 2:
                hx += b'0'
            self.p = q + 1
            return 'str', bytes.fromhex(hx.decode('ascii'))
        if c == b'>' and d[p + 1:p + 2] == b'>':
            self.p = p + 2
            return '>>', None
        if c in (b'[', b']'):
            self.p = p + 1
            return c.decode(), None
        if c in (b'{', b'}', b')', b'>'):
            self.p = p + 1
            return 'op', c.decode()
        m = _NUM.match(d, p)
        if m and (m.end() >= len(d) or d[m.end()] in WS or d[m.end()] in DELIM):
            self.p = m.end()
            s = m.group()
            return 'num', (float(s) if b'.' in s else int(s))
        q = p
        while q < len(d) and d[q] not in WS and d[q] not in DELIM:
            q += 1
        self.p = max(q, p + 1)
        return 'op', d[p:self.p].decode('latin-1')

    def obj(self, tok=None):
        """객체 하나. 참조(n g R)도 알아본다."""
        kind, val = tok or self.token()
        if kind == 'num' and isinstance(val, int) and val >= 0:
            save = self.p
            k2, v2 = self.token()
            if k2 == 'num' and isinstance(v2, int):
                k3, v3 = self.token()
                if k3 == 'op' and v3 == 'R':
                    return Ref(val)
            self.p = save
            return val
        if kind in ('num', 'name', 'str'):
            return val
        if kind == '[':
            out = []
            while True:
                t = self.token()
                if t[0] in (']', 'eof'):
                    return out
                out.append(self.obj(t))
        if kind == '<<':
            out = {}
            while True:
                t = self.token()
                if t[0] in ('>>', 'eof'):
                    return out
                if t[0] != 'name':
                    continue
                out[str(t[1])] = self.obj()
        if kind == 'op':
            return {'true': True, 'false': False}.get(val)
        return None


def _predict(data, parms):
    pred = parms.get('Predictor', 1)
    if pred in (1, None):
        return data
    cols = parms.get('Columns', 1)
    bpp = max(1, parms.get('Colors', 1) * parms.get('BitsPerComponent', 8) // 8)
    row = (cols * parms.get('Colors', 1) * parms.get('BitsPerComponent', 8) + 7) // 8
    if pred == 2:
        out = bytearray(data)
        for r in range(0, len(out), row):
            for i in range(r + bpp, min(r + row, len(out))):
                out[i] = (out[i] + out[i - bpp]) & 255
        return bytes(out)
    out, prev = bytearray(), bytearray(row)
    for r in range(0, len(data) - row, row + 1):
        ft, line = data[r], bytearray(data[r + 1:r + 1 + row])
        for i in range(len(line)):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            c = prev[i - bpp] if i >= bpp else 0
            if ft == 1:
                line[i] = (line[i] + a) & 255
            elif ft == 2:
                line[i] = (line[i] + b) & 255
            elif ft == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif ft == 4:
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        out += line
        prev = line
    return bytes(out)


def _lzw(data):
    out, table, bits, code_len, buf, nbits, prev = bytearray(), None, 0, 9, 0, 0, None

    def reset():
        return [bytes([i]) for i in range(256)] + [b'', b'']
    table = reset()
    for byte in data:
        buf = (buf << 8) | byte
        nbits += 8
        while nbits >= code_len:
            code = (buf >> (nbits - code_len)) & ((1 << code_len) - 1)
            nbits -= code_len
            if code == 256:
                table, code_len, prev = reset(), 9, None
                continue
            if code == 257:
                return bytes(out)
            if prev is None:
                entry = table[code] if code < len(table) else b''
            elif code < len(table):
                entry = table[code]
                table.append(prev + entry[:1])
            else:
                entry = prev + prev[:1]
                table.append(entry)
            out += entry
            prev = entry
            if len(table) + 1 >= (1 << code_len) and code_len < 12:
                code_len += 1
    return bytes(out)


class Pdf:
    """PDF 파일의 객체를 읽는다. 교차 참조표를 믿지 않고 파일 전체에서 'n g obj' 를 찾는다."""

    def __init__(self, data):
        if not data.startswith(b'%PDF'):
            head = data[:1024].find(b'%PDF')
            if head < 0:
                raise PdfError('PDF 파일이 아닙니다.')
            data = data[head:]
        self.data = data
        self.objs = {}
        self.trailer = {}
        self._scan()
        self._objstms()
        if 'Encrypt' in self.trailer:
            raise PdfError('암호나 보안(복사·편집 제한)이 걸린 PDF 라서 읽지 못했습니다. '
                           '보안이 없는 PDF 나 한글 파일(.hwpx)로 주세요.')

    def _scan(self):
        d, end = self.data, 0
        for m in re.finditer(rb'(?<![0-9])(\d{1,10})[ \t\r\n]+(\d{1,5})[ \t\r\n]+obj\b', d):
            if m.start() < end:
                continue
            lx = Lexer(d, m.end())
            try:
                val = lx.obj()
            except (RecursionError, ValueError, IndexError):
                continue
            lx.skip()
            if isinstance(val, dict) and d[lx.p:lx.p + 6] == b'stream':
                s = lx.p + 6
                s += 2 if d[s:s + 2] == b'\r\n' else 1 if d[s:s + 1] in (b'\n', b'\r') else 0
                ln = val.get('Length')
                if isinstance(ln, Ref):
                    ln = self._peek_int(ln.num)
                e = s + ln if isinstance(ln, int) and d[s + ln:s + ln + 20].lstrip(b'\r\n ').startswith(b'endstream') else -1
                if e < 0:
                    e = d.find(b'endstream', s)
                    e = len(d) if e < 0 else e
                    while e > s and d[e - 1] in b'\r\n':
                        e -= 1
                        if d[e:e + 1] == b'\n' and d[e - 1:e] == b'\r':
                            e -= 1
                        break
                val = Stream(val, d[s:e])
                end = e
                if val.dict.get('Type') == 'XRef':
                    for k in ('Root', 'Encrypt', 'Info'):
                        if k in val.dict:
                            self.trailer[k] = val.dict[k]
            else:
                end = lx.p
            self.objs[int(m.group(1))] = val
        for m in re.finditer(rb'trailer\s*<<', d):
            t = Lexer(d, m.end() - 2).obj()
            if isinstance(t, dict):
                for k in ('Root', 'Encrypt', 'Info'):
                    if k in t:
                        self.trailer[k] = t[k]

    def _peek_int(self, num):
        m = re.search(rb'(?<![0-9])%d[ \t\r\n]+\d+[ \t\r\n]+obj\s*(\d+)' % num, self.data)
        return int(m.group(1)) if m else None

    def _objstms(self):
        for o in list(self.objs.values()):
            if isinstance(o, Stream) and o.dict.get('Type') == 'ObjStm':
                body = self.decode(o)
                if body is None:
                    continue
                n, first = o.dict.get('N', 0), o.dict.get('First', 0)
                lx = Lexer(body)
                pairs = []
                for _ in range(n):
                    a, b = lx.token(), lx.token()
                    if a[0] != 'num' or b[0] != 'num':
                        break
                    pairs.append((a[1], b[1]))
                for num, off in pairs:
                    if num not in self.objs or not isinstance(self.objs[num], Stream):
                        try:
                            self.objs[num] = Lexer(body, first + off).obj()
                        except (RecursionError, ValueError, IndexError):
                            pass

    def get(self, x):
        seen = 0
        while isinstance(x, Ref) and seen < 20:
            x = self.objs.get(x.num)
            seen += 1
        return x

    def decode(self, st):
        """스트림의 압축을 푼다. 풀지 못하면 None."""
        data = st.raw
        filters = self.get(st.dict.get('Filter')) or []
        parms = self.get(st.dict.get('DecodeParms')) or {}
        if not isinstance(filters, list):
            filters, parms = [filters], [parms]
        elif not isinstance(parms, list):
            parms = [parms] * len(filters)
        for i, f in enumerate(filters):
            f = self.get(f)
            pm = self.get(parms[i]) if i < len(parms) else {}
            pm = pm if isinstance(pm, dict) else {}
            try:
                if f in ('FlateDecode', 'Fl'):
                    try:
                        data = zlib.decompress(data)
                    except zlib.error:
                        data = zlib.decompressobj().decompress(data)
                    data = _predict(data, pm)
                elif f in ('ASCIIHexDecode', 'AHx'):
                    hx = re.sub(rb'[^0-9A-Fa-f]', b'', data.split(b'>')[0])
                    data = bytes.fromhex((hx + (b'0' if len(hx) % 2 else b'')).decode())
                elif f in ('ASCII85Decode', 'A85'):
                    import base64
                    body = data.strip()
                    body = body[2:] if body.startswith(b'<~') else body
                    data = base64.a85decode(body.split(b'~>')[0], adobe=False)
                elif f in ('LZWDecode', 'LZW'):
                    data = _predict(_lzw(data), pm)
                else:
                    return None
            except Exception:
                return None
        return data

    def pages(self):
        root = self.get(self.trailer.get('Root'))
        if not isinstance(root, dict):
            root = next((o for o in self.objs.values() if isinstance(o, dict) and o.get('Type') == 'Catalog'), None)
        out, seen = [], set()

        def walk(node, res, depth=0):
            node = self.get(node)
            if not isinstance(node, dict) or id(node) in seen or depth > 60:
                return
            seen.add(id(node))
            res = self.get(node.get('Resources')) or res
            if node.get('Type') == 'Pages' or 'Kids' in node:
                for k in self.get(node.get('Kids')) or []:
                    walk(k, res, depth + 1)
            else:
                out.append((node, res))
        if root:
            walk(root.get('Pages'), {})
        if not out:
            for o in self.objs.values():
                if isinstance(o, dict) and o.get('Type') == 'Page':
                    out.append((o, self.get(o.get('Resources')) or {}))
        return out


# ───────────────────────── 글꼴 ─────────────────────────

GLYPHS = {'space': ' ', 'exclam': '!', 'quotedbl': '"', 'numbersign': '#', 'dollar': '$', 'percent': '%', 'ampersand': '&',
          'quotesingle': "'", 'parenleft': '(', 'parenright': ')', 'asterisk': '*', 'plus': '+', 'comma': ',', 'hyphen': '-',
          'minus': '-', 'period': '.', 'slash': '/', 'zero': '0', 'one': '1', 'two': '2', 'three': '3', 'four': '4', 'five': '5',
          'six': '6', 'seven': '7', 'eight': '8', 'nine': '9', 'colon': ':', 'semicolon': ';', 'less': '<', 'equal': '=',
          'greater': '>', 'question': '?', 'at': '@', 'bracketleft': '[', 'backslash': '\\', 'bracketright': ']',
          'asciicircum': '^', 'underscore': '_', 'grave': '`', 'braceleft': '{', 'bar': '|', 'braceright': '}',
          'asciitilde': '~', 'bullet': '•', 'endash': '–', 'emdash': '—', 'quoteleft': '‘', 'quoteright': '’',
          'quotedblleft': '“', 'quotedblright': '”', 'periodcentered': '·', 'degree': '°', 'multiply': '×', 'divide': '÷',
          'ellipsis': '…', 'nbspace': ' ', 'copyright': '©', 'registered': '®', 'plusminus': '±', 'section': '§'}


def _cmap(text):
    """ToUnicode CMap 을 읽어 (코드→글자, 코드 바이트 수들) 을 낸다."""
    table, widths = {}, set()
    hexes = lambda s: re.findall(rb'<([0-9A-Fa-f\s]*)>', s)
    val = lambda h: int(re.sub(rb'\s', b'', h) or b'0', 16)

    def uni(h):
        h = re.sub(rb'\s', b'', h)
        try:
            return bytes.fromhex(h.decode()).decode('utf-16-be', 'ignore')
        except ValueError:
            return ''
    for blk in re.findall(rb'begincodespacerange(.*?)endcodespacerange', text, re.S):
        for h in hexes(blk)[::2]:
            widths.add(max(1, len(re.sub(rb'\s', b'', h)) // 2))
    for blk in re.findall(rb'beginbfchar(.*?)endbfchar', text, re.S):
        hs = hexes(blk)
        for a, b in zip(hs[::2], hs[1::2]):
            table[(max(1, len(re.sub(rb'\s', b'', a)) // 2), val(a))] = uni(b)
    for blk in re.findall(rb'beginbfrange(.*?)endbfrange', text, re.S):
        for m in re.finditer(rb'<([0-9A-Fa-f\s]*)>\s*<([0-9A-Fa-f\s]*)>\s*(\[[^\]]*\]|<[0-9A-Fa-f\s]*>)', blk):
            n = max(1, len(re.sub(rb'\s', b'', m.group(1))) // 2)
            lo, hi, dst = val(m.group(1)), val(m.group(2)), m.group(3)
            if hi - lo > 70000:
                continue
            if dst.startswith(b'['):
                for i, h in enumerate(hexes(dst)):
                    if lo + i <= hi:
                        table[(n, lo + i)] = uni(h)
            else:
                base = uni(dst[1:-1])
                if base:
                    for i in range(hi - lo + 1):
                        table[(n, lo + i)] = base[:-1] + chr(min(0x10FFFF, ord(base[-1]) + i))
    widths |= {k[0] for k in table}
    return table, sorted(widths) or [1]


class Font:
    def __init__(self, pdf, fd):
        self.pdf = pdf
        self.table, self.lens, self.codec, self.simple, self.unknown = {}, [1], None, None, False
        self.widths, self.dw = {}, 1000.0
        sub = fd.get('Subtype')
        tu = pdf.get(fd.get('ToUnicode'))
        if isinstance(tu, Stream):
            body = pdf.decode(tu)
            if body:
                self.table, self.lens = _cmap(body)
        enc = pdf.get(fd.get('Encoding'))
        if sub == 'Type0':
            self.composite = True
            if not self.table:
                self.lens = [2]
            name = str(enc) if isinstance(enc, str) else ''
            if name.startswith(('KSCms-UHC', 'KSC-EUC', 'KSCpc-EUC', 'KSC-H', 'KSC-V')):
                self.codec = 'cp949'
            elif name.startswith(('UniKS-UCS2', 'UniKS-UTF16', 'UniJIS-UCS2', 'UniGB-UCS2', 'UniCNS-UCS2', 'UniJIS-UTF16')):
                self.codec = 'utf-16-be'
            elif not self.table:
                self.unknown = True
            d = pdf.get(fd.get('DescendantFonts')) or []
            d = pdf.get(d[0]) if d else {}
            if isinstance(d, dict):
                self.dw = float(pdf.get(d.get('DW')) or 1000)
                w, i = pdf.get(d.get('W')) or [], 0
                while i < len(w) - 1:
                    a, b = pdf.get(w[i]), pdf.get(w[i + 1])
                    if isinstance(b, list):
                        for j, x in enumerate(b):
                            self.widths[a + j] = float(pdf.get(x) or 0)
                        i += 2
                    elif i + 2 < len(w):
                        c = float(pdf.get(w[i + 2]) or 0)
                        if isinstance(a, int) and isinstance(b, int) and b - a < 70000:
                            for cid in range(a, b + 1):
                                self.widths[cid] = c
                        i += 3
                    else:
                        break
        else:
            self.composite = False
            self.dw = 500.0
            base = 'cp1252'
            diffs = {}
            if isinstance(enc, str):
                base = {'MacRomanEncoding': 'mac_roman', 'WinAnsiEncoding': 'cp1252'}.get(str(enc), 'latin-1')
            elif isinstance(enc, dict):
                b = pdf.get(enc.get('BaseEncoding'))
                base = {'MacRomanEncoding': 'mac_roman', 'WinAnsiEncoding': 'cp1252'}.get(str(b), 'cp1252')
                code = 0
                for x in pdf.get(enc.get('Differences')) or []:
                    x = pdf.get(x)
                    if isinstance(x, int):
                        code = x
                    elif isinstance(x, str):
                        g = str(x)
                        ch = GLYPHS.get(g)
                        if ch is None and len(g) == 1:
                            ch = g
                        if ch is None:
                            m = re.fullmatch(r'uni([0-9A-Fa-f]{4})|u([0-9A-Fa-f]{4,6})', g)
                            if m:
                                ch = chr(int(m.group(1) or m.group(2), 16))
                        if ch is not None:
                            diffs[code] = ch
                        code += 1
            self.simple = (base, diffs)
            first = pdf.get(fd.get('FirstChar')) or 0
            for i, x in enumerate(pdf.get(fd.get('Widths')) or []):
                self.widths[first + i] = float(pdf.get(x) or 0)

    def codes(self, raw):
        """바이트열을 (코드, 바이트 수) 로 자른다."""
        if not self.composite and not self.table:
            return [(b, 1) for b in raw]
        if self.codec == 'cp949':
            out, i = [], 0
            while i < len(raw):
                if raw[i] >= 0x81 and i + 1 < len(raw):
                    out.append(((raw[i] << 8) | raw[i + 1], 2)); i += 2
                else:
                    out.append((raw[i], 1)); i += 1
            return out
        out, i = [], 0
        while i < len(raw):
            for n in self.lens:
                if i + n <= len(raw) and ((n, int.from_bytes(raw[i:i + n], 'big')) in self.table or n == self.lens[-1]):
                    break
            n = min(n, len(raw) - i)
            out.append((int.from_bytes(raw[i:i + n], 'big'), n))
            i += n
        return out

    def char(self, code, n):
        t = self.table.get((n, code))
        if t is not None:
            return t
        if self.codec:
            try:
                return code.to_bytes(n, 'big').decode(self.codec)
            except (UnicodeDecodeError, OverflowError):
                return ''
        if self.simple:
            base, diffs = self.simple
            if code in diffs:
                return diffs[code]
            try:
                return bytes([code & 255]).decode(base)
            except UnicodeDecodeError:
                return ''
        return ''

    def width(self, code, ch):
        w = self.widths.get(code)
        if w is None:
            w = self.dw if not (self.codec and ch and ord(ch[0]) < 128) else 500.0
        return w / 1000.0


# ───────────────────────── 쪽의 글자 조각 ─────────────────────────

def _mul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


IDENT = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def page_chunks(pdf, page, res, stats):
    """한 쪽의 글자 조각 [(x0, y, x1, 크기, 글자)] 을 낸다."""
    chunks, fonts = [], {}

    def font_of(res, name):
        key = (id(res), name)
        if key not in fonts:
            fd = pdf.get((pdf.get(res.get('Font')) or {}).get(name)) if isinstance(res, dict) else None
            fonts[key] = Font(pdf, fd) if isinstance(fd, dict) else None
        return fonts[key]

    def run(data, res, ctm, depth):
        lx = Lexer(data)
        stack, gs = [], []
        tm = tlm = IDENT
        font, size, tc, tw, tz, tl, rise = None, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0

        def show(raw):
            nonlocal tm
            if font is None:
                return
            text, adv = [], 0.0
            for code, n in font.codes(raw):
                ch = font.char(code, n)
                if font.unknown or (not ch and code):
                    stats['undecoded'] += 1
                w = font.width(code, ch) * size + tc + (tw if n == 1 and code == 32 else 0.0)
                adv += w * tz
                text.append(ch)
            s = ''.join(text)
            m = _mul((1, 0, 0, 1, 0, rise), _mul(tm, ctm))
            end = _mul((1, 0, 0, 1, adv, rise), _mul(tm, ctm))
            scale = (abs(m[0] * m[3] - m[1] * m[2]) ** 0.5) * size or size
            if s.strip('\x00'):
                stats['chars'] += len(s.strip())
                chunks.append((m[4], m[5], end[4], scale, s.replace('\x00', '')))
            elif s:
                chunks.append((m[4], m[5], end[4], scale, ' '))
            tm = _mul((1, 0, 0, 1, adv, 0), tm)

        while True:
            kind, val = lx.token()
            if kind == 'eof':
                break
            if kind in ('num', 'name', 'str'):
                stack.append(val)
                continue
            if kind in ('[', '<<'):
                stack.append(lx.obj((kind, val)))
                continue
            if kind != 'op':
                continue
            op, args = val, stack
            stack = []
            try:
                if op == 'BT':
                    tm = tlm = IDENT
                elif op == 'Tf':
                    font, size = font_of(res, str(args[-2])), float(args[-1])
                elif op in ('Td', 'TD'):
                    if op == 'TD':
                        tl = -float(args[-1])
                    tlm = _mul((1, 0, 0, 1, float(args[-2]), float(args[-1])), tlm)
                    tm = tlm
                elif op == 'Tm':
                    tm = tlm = tuple(float(x) for x in args[-6:])
                elif op == 'T*':
                    tlm = _mul((1, 0, 0, 1, 0, -tl), tlm)
                    tm = tlm
                elif op == 'TL':
                    tl = float(args[-1])
                elif op == 'Tc':
                    tc = float(args[-1])
                elif op == 'Tw':
                    tw = float(args[-1])
                elif op == 'Tz':
                    tz = float(args[-1]) / 100.0
                elif op == 'Ts':
                    rise = float(args[-1])
                elif op == 'Tj':
                    if isinstance(args[-1], bytes):
                        show(args[-1])
                elif op in ("'", '"'):
                    if op == '"' and len(args) >= 3:
                        tw, tc = float(args[-3]), float(args[-2])
                    tlm = _mul((1, 0, 0, 1, 0, -tl), tlm)
                    tm = tlm
                    if isinstance(args[-1], bytes):
                        show(args[-1])
                elif op == 'TJ':
                    for x in args[-1] if args and isinstance(args[-1], list) else []:
                        if isinstance(x, bytes):
                            show(x)
                        elif isinstance(x, (int, float)):
                            tm = _mul((1, 0, 0, 1, -x / 1000.0 * size * tz, 0), tm)
                elif op == 'cm':
                    ctm = _mul(tuple(float(x) for x in args[-6:]), ctm)
                elif op == 'q':
                    gs.append((ctm, font, size, tc, tw, tz, tl, rise))
                elif op == 'Q':
                    if gs:
                        ctm, font, size, tc, tw, tz, tl, rise = gs.pop()
                elif op == 'Do' and depth < 6:
                    xo = pdf.get((pdf.get(res.get('XObject')) or {}).get(str(args[-1])))
                    if isinstance(xo, Stream) and xo.dict.get('Subtype') == 'Form':
                        body = pdf.decode(xo)
                        if body:
                            mt = pdf.get(xo.dict.get('Matrix'))
                            sub = _mul(tuple(float(pdf.get(v)) for v in mt), ctm) if isinstance(mt, list) and len(mt) == 6 else ctm
                            run(body, pdf.get(xo.dict.get('Resources')) or res, sub, depth + 1)
                    elif isinstance(xo, Stream) and xo.dict.get('Subtype') == 'Image':
                        stats['images'] += 1
                elif op == 'BI':                                   # 줄 안 그림: 자료 끝(EI)까지 건너뛴다
                    e = re.compile(rb'[\s]EI(?=[\s]|$)').search(lx.d, lx.p)
                    lx.p = e.end() if e else len(lx.d)
                    stats['images'] += 1
            except (IndexError, TypeError, ValueError):
                pass

    contents = pdf.get(page.get('Contents'))
    parts = contents if isinstance(contents, list) else [contents]
    data = b'\n'.join(filter(None, (pdf.decode(s) for s in map(pdf.get, parts) if isinstance(s, Stream))))
    run(data, res if isinstance(res, dict) else {}, IDENT, 0)
    return chunks


# ───────────────────────── 조각 → 줄 → 문단 ─────────────────────────

def lines_of(chunks):
    """글자 조각을 줄로 묶는다. [(y, x0, x1, 크기, 글자)]"""
    rows = []
    for c in sorted(chunks, key=lambda c: (-c[1], c[0])):
        for r in rows[-6:]:
            if abs(r['y'] - c[1]) <= max(r['size'], c[3]) * 0.45:
                r['items'].append(c)
                break
        else:
            rows.append({'y': c[1], 'size': c[3], 'items': [c]})
    out = []
    for r in rows:
        items = sorted(r['items'], key=lambda c: c[0])
        text, last = '', None
        for c in items:
            if last is not None:
                gap = c[0] - last
                if gap > c[3] * 1.5:
                    text = text.rstrip() + '   '
                elif gap > c[3] * 0.22 and not text.endswith(' ') and not c[4].startswith(' '):
                    text += ' '
            text += c[4]
            last = max(c[2], c[0])
        if text.strip():
            sizes = {}
            for c in items:
                sizes[round(c[3], 1)] = sizes.get(round(c[3], 1), 0) + len(c[4])
            out.append((r['y'], items[0][0], max(c[2] for c in items), max(sizes, key=sizes.get), text.rstrip()))
    return out


BULLET = re.compile(r'\s*(?:[□○◦●■◆▶▷▸►‣※ㅇ*·•\-–▪◇☞➜→❍◯]|\d{1,2}[.)]|[가-하][.)]|\(\d{1,2}\)|\([가-하]\)|[①-⑳]|제\s*\d+\s*[조항])')


def paragraphs_of(lines):
    """한 쪽의 줄을 문단으로 잇는다. 쪽 너비를 다 채운 줄 뒤에 보통 간격으로 오는 줄은 같은 문단으로 본다."""
    if not lines:
        return []
    right = max(l[2] for l in lines)
    left = min(l[1] for l in lines)
    span = max(right - left, 1.0)
    out, cur, prev = [], None, None
    for l in lines:
        y, x0, x1, size, text = l
        joined = False
        if prev is not None and cur is not None:
            full = prev[2] >= right - span * 0.06
            near = 0 < prev[0] - y <= max(prev[3], size) * 2.1
            if full and near and not BULLET.match(text) and '   ' not in prev[4].strip() and abs(size - prev[3]) < 0.6:
                sep = '' if cur.endswith('-') else ' '
                cur = cur + sep + text.strip()
                joined = True
        if not joined:
            if cur is not None:
                out.append(cur)
            cur = text.strip()
        prev = l
    if cur is not None:
        out.append(cur)
    return out


# ───────────────────────── 깔려 있는 도구 쓰기 ─────────────────────────

def _with_pdfminer(path):
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer, LTTextLine, LTChar
    pages = []
    for layout in extract_pages(path):
        chunks = []

        def walk(node):
            for el in node:
                if isinstance(el, LTTextLine):
                    t = el.get_text().rstrip('\n')
                    if t.strip():
                        size = next((c.size for c in el if isinstance(c, LTChar)), el.height) or el.height
                        chunks.append((el.x0, el.y0, el.x1, size, t))
                elif isinstance(el, LTTextContainer) or hasattr(el, '__iter__'):
                    try:
                        walk(el)
                    except TypeError:
                        pass
        walk(layout)
        pages.append(chunks)
    return pages


def _with_pypdf(path):
    try:
        from pypdf import PdfReader
    except ImportError:
        from PyPDF2 import PdfReader
    pages = []
    for pg in PdfReader(path).pages:
        y, chunks = 100000.0, []
        for line in (pg.extract_text() or '').splitlines():
            if line.strip():
                chunks.append((0.0, y, 0.0, 10.0, line.rstrip()))
                y -= 30.0                                      # 줄 위치를 모르므로 줄마다 따로 둔다
        pages.append(chunks)
    return pages


def _with_own(path, stats):
    with open(path, 'rb') as f:
        pdf = Pdf(f.read())
    pages = pdf.pages()
    if not pages:
        raise PdfError('PDF 에서 쪽을 찾지 못했습니다. 파일이 손상되었을 수 있습니다.')
    return [page_chunks(pdf, pg, res, stats) for pg, res in pages]


def read_pages(path, engine=None):
    """쪽별 글자 조각과 읽은 방법을 낸다. engine: None(자동), 'own', 'pdfminer', 'pypdf'

    자동일 때: 글자 위치까지 주는 pdfminer 가 있으면 그것을, 없으면 자체 해석기를 쓴다.
    자체 해석기가 못 읽거나(보안 PDF 등) 글자를 많이 놓치면 pypdf 가 있을 때 그것으로 다시 읽는다."""
    stats = {'chars': 0, 'undecoded': 0, 'images': 0}
    count = lambda pages: sum(len(''.join(c[4] for c in p).strip()) for p in pages)
    if engine == 'own':
        return _with_own(path, stats), 'own', stats
    if engine in ('pdfminer', 'pypdf'):
        try:
            return (_with_pdfminer(path) if engine == 'pdfminer' else _with_pypdf(path)), engine, stats
        except ImportError:
            raise PdfError('%s 가 이 환경에 없습니다.' % engine)
        except Exception as e:
            raise PdfError('PDF 를 읽지 못했습니다 (%s).' % e)
    try:
        pages = _with_pdfminer(path)
        if count(pages):
            return pages, 'pdfminer', stats
    except Exception:                                          # 없거나 실패하면 다음 방법으로
        pass
    own = err = None
    try:
        own = _with_own(path, stats)
    except PdfError as e:
        err = e
    except (RecursionError, MemoryError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
        err = PdfError('PDF 를 읽다가 멈췄습니다 (%s). 파일이 손상되었거나 드문 형식입니다.' % type(e).__name__)
    n = count(own) if own else 0
    if own is None or n < 10 * len(own) or stats['undecoded'] > max(20, n * 0.05):
        try:
            other = _with_pypdf(path)
            if count(other) > n:
                stats['undecoded'] = 0
                return other, 'pypdf', stats
        except Exception:
            pass
    if own is None:
        raise err
    return own, 'own', stats


class PdfDoc(OdtDoc):
    """PDF 한 건. 글자가 있는 문단을 p0, p1, … 로 준다."""

    def __init__(self, path, engine=None):
        try:
            pages, self.engine, stats = read_pages(path, engine)
        except PdfError:
            raise
        except (RecursionError, MemoryError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:
            raise PdfError('PDF 를 읽다가 멈췄습니다 (%s). 파일이 손상되었거나 드문 형식입니다.' % type(e).__name__)
        self.pages = len(pages)
        self.paras, self.page_of = [], []
        for i, chunks in enumerate(pages):
            for t in paragraphs_of(lines_of(chunks)):
                t = re.sub(r'[ \t]{4,}', '   ', t)
                if t.strip():
                    self.paras.append(OdtPara('p%d' % len(self.paras), t))
                    self.page_of.append(i + 1)
        chars = sum(len(p.plain.strip()) for p in self.paras)
        self.notes = []
        if chars < 10 * max(1, self.pages):
            raise PdfError('글자가 없는 PDF 입니다 (%d쪽). 스캔하거나 사진으로 만든 문서로 보입니다. '
                           '글자가 살아 있는 PDF 나 한글 파일(.hwpx)로 주세요.' % self.pages)
        bad = sum(p.plain.count('�') for p in self.paras) + stats['undecoded']
        if bad > max(20, chars * 0.05):
            self.notes.append('글꼴 정보가 없어 풀지 못한 글자가 %d개쯤 있습니다. 숫자와 이름은 원문과 대조해 주세요.' % bad)
        self.notes.append('PDF 의 표는 칸 구분 없이 줄 단위 글자로만 읽습니다. 표의 숫자는 원문과 대조해 주세요.')

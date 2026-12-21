"""PDF 문서의 글자를 읽는다. 읽기 전용.

주소는 p0, p1, ... (글자가 있는 문단을 순서대로 센 것) 하나뿐이다. ODT 본문과 같은 모양이다.

읽는 길은 둘이다.
  1. 실행 환경에 PDF 도구(pdfminer.six, pypdf, PyPDF2)가 이미 있으면 그것을 쓴다.
  2. 없으면 이 파일의 자체 해석기로 읽는다 (Python 표준 라이브러리만 씀).
스캔한 그림으로 된 PDF 는 글자가 없어서 읽지 못한다.
복사·편집 제한만 걸린 PDF(여는 암호 없음, RC4·AES-128)는 자체 해석기가 풀어서 읽는다.
열 때 암호를 묻는 PDF 와 최신 방식(AES-256) 보안 PDF 는 자체 해석기로는 읽지 못한다.
선이 그려진 표는 칸으로 나눠 읽는다 (자체 해석기로 읽을 때). 한 행이 한 문단이고 칸은 " | " 로 나뉜다.
선이 없는 표는 글자 사이 간격으로 칸을 어림한다 (세 줄 넘게 줄이 맞을 때만). 어림한 것은 알림에 적는다.
쪽을 넘어 이어진 표의 되풀이된 제목 행은 한 번만 적는다.
"""
import hashlib
import re
import struct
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
    __slots__ = ('dict', 'raw', 'crypt')

    def __init__(self, d, raw):
        self.dict, self.raw = d, raw
        self.crypt = None                 # 보안 PDF: 아직 풀지 않은 스트림이면 (객체 번호, 세대 번호)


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


# ───────────────────────── 보안(복사·편집 제한) 풀기 ─────────────────────────

_PAD = bytes.fromhex('28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A')
NEED_PASSWORD = ('열 때 암호를 넣어야 하는 PDF 라서 읽지 못했습니다. '
                 '암호를 푼 PDF 나 한글 파일(.hwpx)로 주세요.')
NEW_SECURITY = ('최신 방식 보안(AES-256)이 걸린 PDF 라서 읽지 못했습니다. '
                '보안이 없는 PDF 나 한글 파일(.hwpx)로 주세요.')
ODD_SECURITY = ('표준이 아닌 보안(인증서·전용 보안 프로그램)이 걸린 PDF 라서 읽지 못했습니다. '
                '보안이 없는 PDF 나 한글 파일(.hwpx)로 주세요.')


def _rc4(key, data):
    s = list(range(256))
    j, n = 0, len(key)
    for i in range(256):
        j = (j + s[i] + key[i % n]) & 255
        s[i], s[j] = s[j], s[i]
    out = bytearray(len(data))
    i = j = 0
    for k, c in enumerate(data):
        i = (i + 1) & 255
        a = s[i]
        j = (j + a) & 255
        b = s[j]
        s[i], s[j] = b, a
        out[k] = c ^ s[(a + b) & 255]
    return bytes(out)


def _aes_cbc(key, data):
    """AES-128-CBC 복호. 앞 16바이트가 초기값(IV)이고 끝의 채움(PKCS#5)을 뗀다."""
    from hwp5 import aes128_ecb_decrypt
    n = (len(data) // 16) * 16
    if n < 32:
        return b''
    plain = aes128_ecb_decrypt(key, data[16:n])
    out = bytes(a ^ b for a, b in zip(plain, data[:n - 16]))
    pad = out[-1] if out else 0
    return out[:-pad] if 1 <= pad <= 16 and len(out) >= pad else out


class Security:
    """표준 보안 처리기 (V1·V2·V4, R2~R4). 여는 암호가 비어 있는 PDF 만 푼다."""

    def __init__(self, enc, ids):
        g = lambda k, d=None: enc.get(k, d)
        if g('Filter') not in (None, 'Standard'):
            raise PdfError(ODD_SECURITY)
        v, r = g('V', 0), g('R', 2)
        if v == 5 or (isinstance(r, int) and r >= 5):
            raise PdfError(NEW_SECURITY)
        if v not in (1, 2, 4) or r not in (2, 3, 4):
            raise PdfError(ODD_SECURITY)
        o, u, perm = g('O'), g('U'), g('P')
        if not isinstance(o, bytes) or not isinstance(u, bytes) or not isinstance(perm, (int, float)):
            raise PdfError(ODD_SECURITY)
        self.stm = self.str = 'V2'                       # 스트림과 문자열을 푸는 방법: None, 'V2'(RC4), 'AESV2'
        if v == 4:
            cf = g('CF') if isinstance(g('CF'), dict) else {}

            def method(name):
                if name in (None, 'Identity'):
                    return None
                f = cf.get(str(name))
                m = f.get('CFM') if isinstance(f, dict) else None
                if m in (None, 'None'):
                    return None
                if m == 'AESV3':
                    raise PdfError(NEW_SECURITY)
                if m not in ('V2', 'AESV2'):
                    raise PdfError(ODD_SECURITY)
                return str(m)
            self.stm, self.str = method(g('StmF')), method(g('StrF'))
        self.meta = g('EncryptMetadata') is not False    # False 면 메타데이터 스트림은 암호화하지 않은 것
        bits = g('Length', 40)
        sizes = [5] if r == 2 else []
        if isinstance(bits, int) and 40 <= bits <= 128:
            sizes.append(bits // 8)
        sizes += [16, 5]                                 # 길이를 잘못 적은 파일 대비
        first = ids[0] if isinstance(ids, list) and ids and isinstance(ids[0], bytes) else b''
        base = _PAD + o[:32] + struct.pack('<i', int(perm) if int(perm) < 2 ** 31 else int(perm) - 2 ** 32) + first
        if r >= 4 and not self.meta:
            base += b'\xff\xff\xff\xff'
        self.key = None
        for n in dict.fromkeys(sizes):
            key = hashlib.md5(base).digest()
            if r >= 3:
                for _ in range(50):
                    key = hashlib.md5(key[:n]).digest()
            key = key[:n]
            if r == 2:
                ok = _rc4(key, _PAD) == u[:32]
            else:
                x = _rc4(key, hashlib.md5(_PAD + first).digest())
                for i in range(1, 20):
                    x = _rc4(bytes(b ^ i for b in key), x)
                ok = x == u[:16]
            if ok:
                self.key = key
                break
        if self.key is None:
            raise PdfError(NEED_PASSWORD)

    def _run(self, how, data, num, gen):
        if how is None or not data:
            return data
        salt = b'sAlT' if how == 'AESV2' else b''
        k = hashlib.md5(self.key + struct.pack('<I', num)[:3] + struct.pack('<H', gen & 0xFFFF) + salt).digest()
        k = k[:min(len(self.key) + 5, 16)]
        return _aes_cbc(k, data) if how == 'AESV2' else _rc4(k, data)

    def string(self, data, num, gen):
        return self._run(self.str, data, num, gen)

    def stream(self, st, num, gen):
        d = st.dict
        if d.get('Type') == 'XRef' or (d.get('Type') == 'Metadata' and not self.meta):
            return st.raw
        f = d.get('Filter')
        if 'Crypt' in (f if isinstance(f, list) else [f]):   # 스트림마다 따로 정한 방법: Identity 만 알아본다
            pm = d.get('DecodeParms')
            pm = pm[0] if isinstance(pm, list) and pm else pm
            if not isinstance(pm, dict) or pm.get('Name', 'Identity') == 'Identity':
                return st.raw
        return self._run(self.stm, st.raw, num, gen)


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
        self.gens = {}                    # 객체 번호 -> 세대 번호 (보안 PDF 를 풀 때 쓴다)
        self.trailer = {}
        self.sec = None
        self._locked = set()              # 문자열을 아직 풀지 않은 객체 번호
        self._scan()
        if 'Encrypt' in self.trailer:
            self._unlock()
        self._objstms()

    def _unlock(self):
        """보안 PDF: 열쇠를 구하고, 객체마다 쓸 때 풀도록 표시해 둔다.
        객체 스트림 안의 객체와 교차 참조 스트림, 보안 사전 자신은 따로 암호화되어 있지 않다."""
        ref = self.trailer['Encrypt']
        enc = self.objs.get(ref.num) if isinstance(ref, Ref) else ref
        if not isinstance(enc, dict):
            raise PdfError(ODD_SECURITY)
        enc = {k: (self.objs.get(v.num) if isinstance(v, Ref) else v) for k, v in enc.items()}
        ids = self.trailer.get('ID')
        ids = self.objs.get(ids.num) if isinstance(ids, Ref) else ids
        self.sec = Security(enc, ids)
        skip = ref.num if isinstance(ref, Ref) else None
        for num, o in self.objs.items():
            if num == skip:
                continue
            if isinstance(o, Stream):
                if o.dict.get('Type') != 'XRef':
                    o.crypt = (num, self.gens.get(num, 0))
                    self._locked.add(num)
            elif isinstance(o, (dict, list, bytes)):
                self._locked.add(num)

    def _plain(self, num):
        """객체 안의 문자열을 푼다 (처음 쓸 때 한 번)."""
        self._locked.discard(num)
        gen, sec = self.gens.get(num, 0), self.sec

        def walk(x, depth=0):
            if isinstance(x, bytes):
                return sec.string(x, num, gen)
            if depth > 40:
                return x
            if isinstance(x, list):
                x[:] = [walk(v, depth + 1) for v in x]
            elif isinstance(x, dict):
                for k in x:
                    x[k] = walk(x[k], depth + 1)
            return x
        o = self.objs.get(num)
        if isinstance(o, Stream):
            walk(o.dict)
        else:
            self.objs[num] = walk(o)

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
                    for k in ('Root', 'Encrypt', 'Info', 'ID'):
                        if k in val.dict:
                            self.trailer[k] = val.dict[k]
            else:
                end = lx.p
            self.objs[int(m.group(1))] = val
            self.gens[int(m.group(1))] = int(m.group(2))
        for m in re.finditer(rb'trailer\s*<<', d):
            t = Lexer(d, m.end() - 2).obj()
            if isinstance(t, dict):
                for k in ('Root', 'Encrypt', 'Info', 'ID'):
                    if k in t:
                        self.trailer[k] = t[k]

    def _peek_int(self, num):
        if not hasattr(self, '_ints'):                         # 값이 숫자인 객체를 한 번만 훑어 적어 둔다 (큰 PDF 에서 매번 찾으면 느리다)
            self._ints = {}
            for m in re.finditer(rb'(?<![0-9])(\d{1,10})[ \t\r\n]+\d+[ \t\r\n]+obj\s*(\d+)', self.data):
                self._ints.setdefault(int(m.group(1)), int(m.group(2)))
        return self._ints.get(num)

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
                            self._locked.discard(num)          # 객체 스트림 안의 객체는 따로 암호화되지 않는다
                        except (RecursionError, ValueError, IndexError):
                            pass

    def get(self, x):
        seen = 0
        while isinstance(x, Ref) and seen < 20:
            if x.num in self._locked:
                self._plain(x.num)
            x = self.objs.get(x.num)
            seen += 1
        return x

    def decode(self, st):
        """스트림의 압축을 푼다. 풀지 못하면 None."""
        if st.crypt is not None:                               # 보안 PDF: 처음 쓸 때 한 번 푼다
            st.raw, st.crypt = self.sec.stream(st, *st.crypt), None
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
                elif f == 'Crypt':                             # 보안은 위에서 이미 풀었다
                    pass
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
    """한 쪽의 글자 조각 [(x0, y, x1, 크기, 글자)] 을 낸다. 그려진 선은 stats['lines'] 에 쪽별로 쌓는다."""
    chunks, fonts, segs = [], {}, []

    def font_of(res, name):
        key = (id(res), name)
        if key not in fonts:
            fd = pdf.get((pdf.get(res.get('Font')) or {}).get(name)) if isinstance(res, dict) else None
            fonts[key] = Font(pdf, fd) if isinstance(fd, dict) else None
        return fonts[key]

    def run(data, res, ctm, depth):
        lx = Lexer(data)
        stack, gs = [], []
        path, start, cur = [], None, None                          # 그리는 중인 길: ('l', 점, 점) / ('r', 네 꼭짓점)
        tm = tlm = IDENT

        def pt(x, y):
            return (ctm[0] * x + ctm[2] * y + ctm[4], ctm[1] * x + ctm[3] * y + ctm[5])

        def paint(stroke, fill):
            for item in path:
                if item[0] == 'l':
                    if stroke:
                        segs.append(item[1] + item[2])
                    continue
                a, b, c, d = item[1]
                w, h = abs(c[0] - a[0]), abs(c[1] - a[1])
                if fill and not stroke and min(w, h) <= 3.0:       # 가는 채운 네모 = 선
                    if w >= h:
                        y = (a[1] + c[1]) / 2
                        segs.append((min(a[0], c[0]), y, max(a[0], c[0]), y))
                    else:
                        x = (a[0] + c[0]) / 2
                        segs.append((x, min(a[1], c[1]), x, max(a[1], c[1])))
                else:
                    for u, v in ((a, b), (b, c), (c, d), (d, a)):
                        segs.append(u + v)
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
                elif op == 'm':
                    start = cur = pt(float(args[-2]), float(args[-1]))
                elif op == 'l':
                    nxt = pt(float(args[-2]), float(args[-1]))
                    if cur is not None:
                        path.append(('l', cur, nxt))
                    cur = nxt
                elif op in ('c', 'v', 'y'):                        # 곡선은 끝점만 따라간다
                    cur = pt(float(args[-2]), float(args[-1]))
                elif op == 'h':
                    if cur is not None and start is not None and cur != start:
                        path.append(('l', cur, start))
                    cur = start
                elif op == 're':
                    x, y, w, h = (float(v) for v in args[-4:])
                    path.append(('r', (pt(x, y), pt(x + w, y), pt(x + w, y + h), pt(x, y + h))))
                    start = cur = pt(x, y)
                elif op in ('S', 's', 'f', 'F', 'f*', 'B', 'B*', 'b', 'b*', 'n'):
                    if op in ('s', 'b', 'b*') and cur is not None and start is not None and cur != start:
                        path.append(('l', cur, start))
                    if op != 'n' and len(segs) < 60000:
                        paint(op in ('S', 's', 'B', 'B*', 'b', 'b*'), op in ('f', 'F', 'f*', 'B', 'B*', 'b', 'b*'))
                    path, start, cur = [], None, None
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
    stats.setdefault('lines', []).append(segs)
    return chunks


# ───────────────────────── 선 → 표 ─────────────────────────

TOL = 2.5


def _collapse(items):
    """같은 줄 위에 놓인 선 토막 (자리, 시작, 끝) 을 이어 붙인다."""
    out = []
    for pos, lo, hi in sorted(items):
        for o in reversed(out[-12:]):
            if abs(o[0] - pos) <= 1.5 and lo <= o[2] + 3.0 and hi >= o[1] - 3.0:
                o[1], o[2] = min(o[1], lo), max(o[2], hi)
                break
        else:
            out.append([pos, lo, hi])
    return [tuple(o) for o in out if o[2] - o[1] >= 5.0]


def _cluster(vals):
    out = []
    for v in sorted(vals):
        if out and v - out[-1][-1] <= TOL:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(g) / len(g) for g in out]


def tables_of(segs):
    """그려진 선에서 표를 찾는다. [{'x0','x1','y0','y1', 'rows', 'cols', 'cells': [(행, 열, 행수, 열수, 네모)]}] 를 낸다.

    가로선과 세로선이 만나 이루는 격자를 표로 본다. 칸 사이 선이 없으면 병합된 칸이다."""
    hs = _collapse([((s[1] + s[3]) / 2, min(s[0], s[2]), max(s[0], s[2])) for s in segs if abs(s[1] - s[3]) <= 1.0 and abs(s[0] - s[2]) > abs(s[1] - s[3])])
    vs = _collapse([((s[0] + s[2]) / 2, min(s[1], s[3]), max(s[1], s[3])) for s in segs if abs(s[0] - s[2]) <= 1.0 and abs(s[1] - s[3]) > abs(s[0] - s[2])])
    if len(hs) < 2 or not vs or len(hs) + len(vs) > 4000:
        return []
    n = len(hs)
    parent = list(range(n + len(vs)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, (y, x0, x1) in enumerate(hs):
        for j, (x, y0, y1) in enumerate(vs):
            if x0 - TOL <= x <= x1 + TOL and y0 - TOL <= y <= y1 + TOL:
                parent[root(i)] = root(n + j)
    groups = {}
    for i in range(len(parent)):
        groups.setdefault(root(i), []).append(i)
    tables = []
    for g in groups.values():
        gh = [hs[i] for i in g if i < n]
        gv = [vs[i - n] for i in g if i >= n]
        if len(gh) < 2 or not gv:
            continue
        xs = _cluster([v[0] for v in gv] + [min(h[1] for h in gh), max(h[2] for h in gh)])
        ys = _cluster([h[0] for h in gh] + [min(v[1] for v in gv), max(v[2] for v in gv)])
        ys.reverse()                                               # 위에서 아래로
        cols, rows = len(xs) - 1, len(ys) - 1
        if cols < 1 or rows < 1 or cols * rows < 2 or cols > 60 or rows > 400:
            continue

        def has_v(ci, r):                                          # 열 경계 ci 에, 행 r 높이만큼의 세로선이 있나
            mid = (ys[r] + ys[r + 1]) / 2
            return any(abs(v[0] - xs[ci]) <= TOL and v[1] - TOL <= mid <= v[2] + TOL for v in gv)

        def has_h(ri, c):
            mid = (xs[c] + xs[c + 1]) / 2
            return any(abs(h[0] - ys[ri]) <= TOL and h[1] - TOL <= mid <= h[2] + TOL for h in gh)
        par = list(range(rows * cols))

        def rt(i):
            while par[i] != i:
                par[i] = par[par[i]]
                i = par[i]
            return i
        for r in range(rows):
            for c in range(cols):
                if c + 1 < cols and not has_v(c + 1, r):
                    par[rt(r * cols + c)] = rt(r * cols + c + 1)
                if r + 1 < rows and not has_h(r + 1, c):
                    par[rt(r * cols + c)] = rt((r + 1) * cols + c)
        box = {}
        for i in range(rows * cols):
            r, c = divmod(i, cols)
            b = box.setdefault(rt(i), [r, c, r, c])
            b[0], b[1], b[2], b[3] = min(b[0], r), min(b[1], c), max(b[2], r), max(b[3], c)
        cells = sorted((b[0], b[1], b[2] - b[0] + 1, b[3] - b[1] + 1, (xs[b[1]], ys[b[2] + 1], xs[b[3] + 1], ys[b[0]]))
                       for b in box.values())
        if len(cells) < 2:
            continue
        home = {}                                                  # 격자 칸 (행, 열) → 그 칸이 속한 병합 칸의 첫 자리
        for i in range(rows * cols):
            b = box[rt(i)]
            home[divmod(i, cols)] = (b[0], b[1])
        tables.append(dict(x0=xs[0], x1=xs[-1], y0=ys[-1], y1=ys[0], rows=rows, cols=cols, cells=cells, xs=xs, ys=ys, home=home))
    tables.sort(key=lambda t: -t['y1'])
    return tables


def page_blocks(chunks, segs, loose=True):
    """한 쪽을 문단 글자의 목록으로 낸다. 표는 행마다 "| 칸 | 칸 |" 한 문단이 된다.

    (문단 목록, 문단마다의 종류) 를 낸다. 종류는 글이면 None, 표의 행이면 (쪽 안 표 번호, 'T' 선 있는 표 / 'L' 선 없는 표)"""
    tables = tables_of(segs) if segs else []
    inside = [[] for _ in tables]
    rest = []
    for c in chunks:
        px, py = c[0] + min(c[3] * 0.3, max(0.0, c[2] - c[0]) / 2), c[1] + c[3] * 0.3
        for ti, t in enumerate(tables):
            if t['x0'] - TOL <= px <= t['x1'] + TOL and t['y0'] - TOL <= py <= t['y1'] + TOL:
                inside[ti].append((px, py, c))
                break
        else:
            rest.append(c)
    made = []
    for t, got in zip(tables, inside):
        if not got:
            made.append(None)
            continue
        rows = [[''] * t['cols'] for _ in range(t['rows'])]
        bucket = {}
        for px, py, ch in got:                                     # 글자 조각마다 격자 칸 하나를 정한다
            c = max(0, min(t['cols'] - 1, sum(1 for x in t['xs'][1:-1] if px >= x)))
            r = max(0, min(t['rows'] - 1, sum(1 for y in t['ys'][1:-1] if py <= y)))
            bucket.setdefault(t['home'][(r, c)], []).append(ch)
        for (r, c), mine in bucket.items():
            rows[r][c] = ' '.join(re.sub(r'\s{2,}', ' ', l[4]).replace('|', '¦') for l in lines_of(mine))
        filled = [[i for i, x in enumerate(row) if x.strip()] for row in rows]
        if not any(len(f) >= 2 for f in filled) and len({i for f in filled for i in f}) < 2:
            made.append(None)                                      # 글자가 한 열에만 있으면 꾸밈 상자로 보고 표로 읽지 않는다
            rest += [ch for _, _, ch in got]
            continue
        made.append(['| ' + ' | '.join(row) + ' |' for row in rows if any(x.strip() for x in row)])
    blocks = [((t['y0'] + t['y1']) / 2, rows, 'T') for t, rows in zip(tables, made) if rows is not None]
    if loose:
        found, rest = loose_tables(rest)
        blocks += [(y, rows, 'L') for y, rows in found]
    blocks.sort(key=lambda b: -b[0])
    lines = lines_of(rest)
    out, kinds, at = [], [], 0

    def text(ls):
        ps = paragraphs_of(ls)
        out.extend(ps)
        kinds.extend([None] * len(ps))
    for n, (mid, rows, kind) in enumerate(blocks):
        above = [l for l in lines[at:] if l[0] > mid]
        text(above)
        at += len(above)
        out.extend(rows)
        kinds.extend([(n, kind)] * len(rows))
    text(lines[at:])
    return out, kinds


def _row_groups(chunks):
    """글자 조각을 줄로 묶어 위에서 아래로 낸다. 줄마다 (y, 크기, 조각들)"""
    rows = []
    for c in sorted(chunks, key=lambda c: (-c[1], c[0])):
        if not c[4].strip():
            continue
        for r in rows[-6:]:
            if abs(r[0] - c[1]) <= max(r[1], c[3]) * 0.45:
                r[2].append(c)
                break
        else:
            rows.append([c[1], c[3], [c]])
    return rows


def loose_tables(chunks):
    """선이 없는 표를 글자 간격으로 찾는다. ([(가운데 y, 행 글자들)], 표에 들지 않은 조각) 을 낸다.

    세 줄 넘게 이어서, 줄마다 글자 덩어리가 둘 이상이고 덩어리 사이 빈 자리가 위아래로 곧게 이어지면 표로 본다.
    어림이라 틀릴 수 있어, 읽은 쪽에서 "간격으로 어림했다" 고 알린다."""
    rows = _row_groups(chunks)
    info = []
    for y, size, items in rows:
        items.sort(key=lambda c: c[0])
        cells = []
        for c in items:
            x0, x1 = c[0], max(c[2], c[0])
            if cells and x0 - cells[-1][1] <= max(size * 1.0, 5.0):
                cells[-1][1] = max(cells[-1][1], x1)
                cells[-1][2].append(c)
            else:
                cells.append([x0, x1, [c]])
        info.append((y, size, cells))

    def rivers(cover, size):
        cover = sorted(cover)
        merged = [list(cover[0])]
        for a, b in cover[1:]:
            if a <= merged[-1][1] + max(size * 0.8, 4.0):
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        return [(merged[k][1] + merged[k + 1][0]) / 2 for k in range(len(merged) - 1)]
    found, used, i = [], set(), 0
    while i < len(info):
        if len(info[i][2]) < 2:
            i += 1
            continue
        block, cover, j = [i], [(c[0], c[1]) for c in info[i][2]], i + 1
        while j < len(info):
            y, size, cells = info[j]
            py, psize = info[j - 1][0], info[j - 1][1]
            step = py - y
            if step > max(size, psize) * 3.2 or (len(cells) < 2 and step > max(size, psize) * 1.7):
                break
            more = cover + [(c[0], c[1]) for c in cells]
            if not rivers(more, size):
                break
            cover = more
            block.append(j)
            j += 1
        while block and len(info[block[-1]][2]) < 2:
            block.pop()
        multi = [k for k in block if len(info[k][2]) >= 2]
        if len(multi) < 3:
            i += 1
            continue
        size = info[block[0]][1]
        cuts = rivers([(c[0], c[1]) for k in block for c in info[k][2]], size)
        table, edges = [], [[] for _ in range(len(cuts) + 1)]
        for k in block:
            cells = info[k][2]
            row = [[] for _ in range(len(cuts) + 1)]
            for c in cells:
                ci = sum(1 for x in cuts if (c[0] + c[1]) / 2 > x)
                row[ci] += c[2]
                if len(cells) >= 2:
                    edges[ci].append((c[0], c[1]))
            if len(cells) < 2 and table:                           # 칸 안에서 줄이 넘어간 글자는 윗 행에 잇는다
                for ci, part in enumerate(row):
                    table[-1][ci] += part
            else:
                table.append(row)
        texts = [[' '.join(re.sub(r'\s{2,}', ' ', l[4]).replace('|', '¦') for l in lines_of(part)) for part in row] for row in table]
        ncol = len(cuts) + 1
        cols = [[r[ci] for r in texts if r[ci].strip()] for ci in range(ncol)]
        longs = [sum(len(x) for x in col) / max(1, len(col)) for col in cols]

        def lined(ci):                                             # 그 열의 칸들이 왼쪽·오른쪽·가운데 가운데 하나로 줄이 맞나
            es = edges[ci]
            if len(es) < 2:
                return True
            for pick in (lambda e: e[0], lambda e: e[1], lambda e: (e[0] + e[1]) / 2):
                vals = sorted(pick(e) for e in es)
                mid = vals[len(vals) // 2]
                if sum(1 for v in vals if abs(v - mid) <= max(size * 0.7, 4.0)) >= len(vals) * 0.6:
                    return True
            return False
        marks = any(col and sum(1 for x in col if len(x.strip()) <= 1 or BULLET.fullmatch(x.strip())) >= len(col) * 0.7 for col in cols)
        full = sum(len(col) for col in cols) / float(max(1, ncol * len(texts)))
        if (marks or full < 0.6 or min(longs) > 10 or not all(len(col) >= max(1, len(texts) * 0.4) for col in cols)
                or not all(lined(ci) for ci in range(ncol))):
            i += 1                                                 # 글머리표, 듬성듬성한 줄, 두 단 본문, 줄이 안 맞는 글은 표가 아니다
            continue
        for k in block:
            for c in info[k][2]:
                used.update(id(x) for x in c[2])
        found.append(((info[block[0]][0] + info[block[-1]][0]) / 2, ['| ' + ' | '.join(r) + ' |' for r in texts]))
        i = block[-1] + 1
    return found, [c for c in chunks if id(c) not in used]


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
    stats['secured'] = pdf.sec is not None
    return [page_chunks(pdf, pg, res, stats) for pg, res in pages]


def read_pages(path, engine=None):
    """쪽별 글자 조각과 읽은 방법을 낸다. engine: None(자동), 'own', 'pdfminer', 'pypdf'

    자동일 때: 글자 위치까지 주는 pdfminer 가 있으면 그것을, 없으면 자체 해석기를 쓴다.
    자체 해석기가 못 읽거나(보안 PDF 등) 글자를 많이 놓치면 pypdf 가 있을 때 그것으로 다시 읽는다."""
    stats = {'chars': 0, 'undecoded': 0, 'images': 0, 'lines': []}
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
            try:                                               # 표가 있고 자체 해석기도 글자를 다 읽으면 그쪽을 쓴다
                mine = _with_own(path, stats)
                solid = lambda ps: sum(len(re.sub(r'\s', '', c[4])) for pg in ps for c in pg)
                if (len(mine) == len(pages) and solid(mine) >= solid(pages) * 0.98
                        and stats['undecoded'] <= solid(mine) * 0.005
                        and (any(tables_of(s) for s in stats['lines']) or any(loose_tables(pg)[0] for pg in mine))):
                    return mine, 'own', stats
            except Exception:
                pass
            stats.update(chars=0, undecoded=0, images=0, lines=[])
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
        self.paras, self.page_of, self.tables, self.loose = [], [], 0, 0
        segs = stats.get('lines') or []
        own = self.engine == 'own'
        last = None                                            # 앞 쪽 마지막 표의 (첫 행, 칸 수)
        for i, chunks in enumerate(pages):
            texts, kinds = page_blocks(chunks, segs[i] if own and i < len(segs) else [], loose=own)
            ids = []
            for k in kinds:
                if k is not None and k not in ids:
                    ids.append(k)
            tail = 0
            if ids:
                end = max(n for n, k in enumerate(kinds) if k == ids[-1])
                tail = sum(1 for n in range(end + 1, len(texts)) if len(texts[n].strip()) > 12 or n > end + 1)
            self.tables += sum(1 for k in ids if k[1] == 'T')
            self.loose += sum(1 for k in ids if k[1] == 'L')
            first = next((n for n, k in enumerate(kinds) if k is not None), None)
            skip = None
            if (last and first is not None and first <= 2 and kinds[first][1] == 'T'
                    and texts[first] == last[0] and texts[first].count('|') == last[1]):
                nxt = kinds[first + 1] if first + 1 < len(kinds) else None
                if nxt == kinds[first]:                        # 쪽을 넘어 이어진 표의 되풀이된 제목 행은 한 번만 적는다
                    skip = first
                    self.joined = getattr(self, 'joined', 0) + 1
            last = None
            if ids and ids[-1][1] == 'T' and not tail:         # 쪽 끝에 놓인 선 있는 표만 다음 쪽으로 이어질 수 있다
                n0 = kinds.index(ids[-1])
                last = (texts[n0], texts[n0].count('|'))
            for n, t in enumerate(texts):
                if n == skip:
                    continue
                t = re.sub(r'[ \t]{4,}', '   ', t)
                if t.strip():
                    self.paras.append(OdtPara('p%d' % len(self.paras), t))
                    self.page_of.append(i + 1)
        chars = sum(len(p.plain.strip()) for p in self.paras)
        self.notes = []
        if chars < 10 * max(1, self.pages):
            raise PdfError('글자가 없는 PDF 입니다 (%d쪽). 스캔하거나 사진으로 만든 문서로 보입니다. '
                           '그림을 볼 수 있으면 이 파일을 직접 열어 눈으로 읽고, 옮긴 이름·숫자·날짜는 원본과 대조해 달라고 한다. '
                           '볼 수 없으면 글자가 살아 있는 PDF 나 한글 파일(.hwpx)로 달라고 한다.' % self.pages)
        bad = sum(p.plain.count('�') for p in self.paras) + stats['undecoded']
        if bad > max(20, chars * 0.05):
            self.notes.append('글꼴 정보가 없어 풀지 못한 글자가 %d개쯤 있습니다. 숫자와 이름은 원문과 대조해 주세요.' % bad)
        if stats.get('secured') and self.engine == 'own':
            self.notes.append('복사·편집 제한이 걸린 PDF 를 풀어서 읽었습니다 (읽기만 했고 파일은 그대로입니다).')
        if self.tables:
            self.notes.append('선이 그려진 표 %d개를 칸으로 나눠 읽었습니다 (한 행이 한 문단, 칸은 | 로 나뉨). '
                              '표의 숫자는 원문과 대조해 주세요.' % self.tables)
        if self.loose:
            self.notes.append('선이 없는 표로 보이는 곳 %d개는 글자 사이 간격으로 칸을 어림했습니다. '
                              '칸이 밀리거나 합쳐졌을 수 있으니 원문과 꼭 대조해 주세요.' % self.loose)
        if getattr(self, 'joined', 0):
            self.notes.append('쪽을 넘어 이어진 표 %d곳에서 되풀이된 제목 행을 한 번만 적었습니다.' % self.joined)
        if not self.tables and not self.loose:
            self.notes.append('표를 찾지 못했습니다. 표가 있다면 칸 구분 없이 줄 단위 글자로 나옵니다. '
                              '표의 숫자는 원문과 대조해 주세요.')

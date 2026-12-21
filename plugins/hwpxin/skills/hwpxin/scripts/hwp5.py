"""예전 한글 문서(.hwp, HWP 5.x)를 읽는다. 변환(hwp2hwpx.py)의 재료를 만드는 읽기 전용 해석기다.

본 제품은 한글과컴퓨터의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

Python 표준 라이브러리만 쓴다. 파일은 OLE 복합 문서(CFB)이고, 그 안의 DocInfo(글꼴·모양 목록)와
BodyText/Section*(본문)이 레코드의 나열이다. 암호 문서는 읽지 못한다. 배포용 문서는 읽는다.
"""
import struct
import zlib


class HwpError(Exception):
    pass


# ───────────────────────── OLE 복합 문서 ─────────────────────────

class Cfb:
    def __init__(self, data):
        if data[:8] != b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
            raise HwpError('한글(.hwp) 문서가 아닙니다.')
        self.d = data
        self.ss = 1 << struct.unpack_from('<H', data, 0x1E)[0]
        self.mss = 1 << struct.unpack_from('<H', data, 0x20)[0]
        nfat, dir0, _, self.cutoff, mfat0, nmfat, difat0, ndifat = struct.unpack_from('<IIIIIIII', data, 0x2C)
        difat = list(struct.unpack_from('<109I', data, 0x4C))
        sec, guard = difat0, 0
        while sec < 0xFFFFFFFA and guard < 10000:
            blk = struct.unpack_from('<%dI' % (self.ss // 4), data, self._off(sec))
            difat += blk[:-1]
            sec, guard = blk[-1], guard + 1
        self.fat = []
        for s in difat[:nfat]:
            if s < 0xFFFFFFFA and self._off(s) + self.ss <= len(data):
                self.fat += struct.unpack_from('<%dI' % (self.ss // 4), data, self._off(s))
        self.minifat = []
        raw = self._chain(mfat0) if nmfat else b''
        self.minifat = list(struct.unpack_from('<%dI' % (len(raw) // 4), raw)) if raw else []
        d = self._chain(dir0)
        self.entries = []
        for i in range(0, len(d) - 127, 128):
            nlen = struct.unpack_from('<H', d, i + 0x40)[0]
            name = d[i:i + max(0, min(nlen, 64) - 2)].decode('utf-16-le', 'replace')
            typ = d[i + 0x42]
            left, right, child = struct.unpack_from('<III', d, i + 0x44)
            start, size = struct.unpack_from('<IQ', d, i + 0x74)
            self.entries.append((name, typ, left, right, child, start, size & 0xFFFFFFFF))
        self.mini = self._chain(self.entries[0][5], self.entries[0][6]) if self.entries else b''
        self.paths = {}
        self._walk(self.entries[0][4], '', 0) if self.entries else None

    def _off(self, sec):
        return (sec + 1) * self.ss

    def _chain(self, sec, size=None):
        out, n = [], 0
        while sec < 0xFFFFFFFA and n < len(self.fat) + 2:
            o = self._off(sec)
            out.append(self.d[o:o + self.ss])
            sec = self.fat[sec] if sec < len(self.fat) else 0xFFFFFFFE
            n += 1
        b = b''.join(out)
        return b if size is None else b[:size]

    def _walk(self, idx, prefix, depth):
        stack = [idx]
        seen = set()
        while stack:
            i = stack.pop()
            if i >= len(self.entries) or i in seen or depth > 40:
                continue
            seen.add(i)
            name, typ, left, right, child, start, size = self.entries[i]
            stack += [left, right]
            if typ == 2:
                self.paths[prefix + name] = i
            elif typ == 1:
                self._walk(child, prefix + name + '/', depth + 1)

    def names(self):
        return list(self.paths)

    def read(self, path):
        i = self.paths.get(path)
        if i is None:
            return None
        _, _, _, _, _, start, size = self.entries[i]
        if size < self.cutoff:
            out, sec, n = [], start, 0
            while sec < 0xFFFFFFFA and n < len(self.minifat) + 2:
                out.append(self.mini[sec * self.mss:(sec + 1) * self.mss])
                sec = self.minifat[sec] if sec < len(self.minifat) else 0xFFFFFFFE
                n += 1
            return b''.join(out)[:size]
        return self._chain(start, size)


# ───────────────────────── 레코드 ─────────────────────────

T = 0x10
TAG = dict(DOCUMENT_PROPERTIES=T, ID_MAPPINGS=T + 1, BIN_DATA=T + 2, FACE_NAME=T + 3, BORDER_FILL=T + 4, CHAR_SHAPE=T + 5,
           TAB_DEF=T + 6, NUMBERING=T + 7, BULLET=T + 8, PARA_SHAPE=T + 9, STYLE=T + 10, DISTRIBUTE=T + 12,
           PARA_HEADER=T + 50, PARA_TEXT=T + 51, PARA_CHAR_SHAPE=T + 52, PARA_LINE_SEG=T + 53, PARA_RANGE_TAG=T + 54,
           CTRL_HEADER=T + 55, LIST_HEADER=T + 56, PAGE_DEF=T + 57, FOOTNOTE_SHAPE=T + 58, PAGE_BORDER_FILL=T + 59,
           SHAPE_COMPONENT=T + 60, TABLE=T + 61, SHAPE_LINE=T + 62, SHAPE_RECT=T + 63, SHAPE_ELLIPSE=T + 64,
           SHAPE_ARC=T + 65, SHAPE_POLYGON=T + 66, SHAPE_CURVE=T + 67, SHAPE_OLE=T + 68, SHAPE_PICTURE=T + 69,
           SHAPE_CONTAINER=T + 70, CTRL_DATA=T + 71, EQEDIT=T + 72, SHAPE_TEXTART=T + 74)
globals().update(TAG)


class Rec:
    __slots__ = ('tag', 'level', 'data', 'kids')

    def __init__(self, tag, level, data):
        self.tag, self.level, self.data, self.kids = tag, level, data, []

    def first(self, tag):
        return next((k for k in self.kids if k.tag == tag), None)


def records(data):
    out, p, n = [], 0, len(data)
    while p + 4 <= n:
        h = struct.unpack_from('<I', data, p)[0]
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, h >> 20
        p += 4
        if size == 0xFFF:
            if p + 4 > n:
                break
            size = struct.unpack_from('<I', data, p)[0]
            p += 4
        out.append(Rec(tag, level, data[p:p + size]))
        p += size
    return out


def tree(recs):
    """레코드를 단계(level)에 따라 부모-자식으로 엮는다. 맨 위 레코드 목록을 낸다."""
    top, stack = [], []
    for r in recs:
        while stack and stack[-1].level >= r.level:
            stack.pop()
        (stack[-1].kids if stack else top).append(r)
        stack.append(r)
    return top


class Reader:
    def __init__(self, data, pos=0):
        self.d, self.p = data, pos

    def left(self):
        return len(self.d) - self.p

    def take(self, fmt):
        size = struct.calcsize('<' + fmt)
        if self.p + size > len(self.d):
            raw = self.d[self.p:] + b'\x00' * (self.p + size - len(self.d))
            self.p = len(self.d)
            vals = struct.unpack('<' + fmt, raw)
        else:
            vals = struct.unpack_from('<' + fmt, self.d, self.p)
            self.p += size
        return vals[0] if len(vals) == 1 else vals

    def wstr(self):
        n = self.take('H')
        s = self.d[self.p:self.p + n * 2].decode('utf-16-le', 'replace')
        self.p += n * 2
        return s


# ───────────────────────── AES-128 복호 (배포용 문서) ─────────────────────────

def _aes_tables():
    sbox, p, q = [0] * 256, 1, 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) & 0xFF ^ ((q << 2) | (q >> 6)) & 0xFF ^ ((q << 3) | (q >> 5)) & 0xFF ^ ((q << 4) | (q >> 4)) & 0xFF
        sbox[p] = (x ^ 0x63) & 0xFF
        if p == 1:
            break
    sbox[0] = 0x63
    inv = [0] * 256
    for i, v in enumerate(sbox):
        inv[v] = i
    return sbox, inv


def _gmul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = ((a << 1) ^ 0x11B) if a & 0x80 else a << 1
        b >>= 1
    return r & 0xFF


def aes128_ecb_decrypt(key, data):
    sbox, inv = _aes_tables()
    w = [list(key[i:i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = [sbox[t[1]] ^ rcon, sbox[t[2]], sbox[t[3]], sbox[t[0]]]
            rcon = _gmul(rcon, 2)
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    rk = [sum(w[r * 4:r * 4 + 4], []) for r in range(11)]
    m9, m11, m13, m14 = ([_gmul(i, k) for i in range(256)] for k in (9, 11, 13, 14))
    out = bytearray()
    for b in range(0, len(data) - 15, 16):
        s = [data[b + i] ^ rk[10][i] for i in range(16)]
        for r in range(9, -1, -1):
            s = [inv[s[(i - 4 * (i % 4)) % 16]] for i in range(16)]          # 행 되돌리기 + 바이트 되돌리기
            s = [s[i] ^ rk[r][i] for i in range(16)]
            if r:
                t = []
                for c in range(0, 16, 4):
                    a0, a1, a2, a3 = s[c:c + 4]
                    t += [m14[a0] ^ m11[a1] ^ m13[a2] ^ m9[a3], m9[a0] ^ m14[a1] ^ m11[a2] ^ m13[a3],
                          m13[a0] ^ m9[a1] ^ m14[a2] ^ m11[a3], m11[a0] ^ m13[a1] ^ m9[a2] ^ m14[a3]]
                s = t
        out += bytes(s)
    return bytes(out)


def _undistribute(raw):
    """배포용 문서의 구역 스트림을 푼다. 맨 앞 256바이트 레코드에 열쇠가 숨어 있다."""
    recs_head = struct.unpack_from('<I', raw, 0)[0]
    if recs_head & 0x3FF != DISTRIBUTE or (recs_head >> 20) != 256:
        raise HwpError('배포용 문서의 형식을 알아보지 못했습니다.')
    blob = bytearray(raw[4:260])
    seed = struct.unpack_from('<I', blob, 0)[0]
    state = seed

    def rand():
        nonlocal state
        state = (state * 214013 + 2531011) & 0xFFFFFFFF
        return (state >> 16) & 0x7FFF
    n, key = 0, 0
    for i in range(256):
        if n == 0:
            key = rand() & 0xFF
            n = (rand() & 0xF) + 1
        if i >= 4:
            blob[i] ^= key
        n -= 1
    off = 4 + (seed & 0xF)
    return aes128_ecb_decrypt(bytes(blob[off:off + 16]), raw[260:])


# ───────────────────────── 문서 정보 ─────────────────────────

def color(v):
    """COLORREF(0x00BBGGRR) → '#RRGGBB'. 0xFFFFFFFF 는 색 없음."""
    if v == 0xFFFFFFFF or (v >> 24) == 0xFF:
        return 'none'
    return '#%02X%02X%02X' % (v & 255, (v >> 8) & 255, (v >> 16) & 255)


def parse_docinfo(recs, version):
    info = dict(faces=[[] for _ in range(7)], border_fills=[], char_shapes=[], tab_defs=[], numberings=[], bullets=[],
                para_shapes=[], styles=[], bin_data=[], start=dict(page=1, footnote=1, endnote=1, pic=1, tbl=1, equation=1),
                sections=1)
    counts, face_seen = [], 0
    for r in recs:
        rd = Reader(r.data)
        if r.tag == DOCUMENT_PROPERTIES:
            sec, page, fn, en, pic, tbl, eq = rd.take('7H')
            info['sections'] = sec
            info['start'] = dict(page=page, footnote=fn, endnote=en, pic=pic, tbl=tbl, equation=eq)
        elif r.tag == ID_MAPPINGS:
            counts = list(struct.unpack_from('<%di' % (len(r.data) // 4), r.data))
        elif r.tag == BIN_DATA:
            attr = rd.take('H')
            kind = attr & 0xF
            item = dict(kind=kind, compress=(attr >> 4) & 3, id=0, ext='', path='')
            if kind == 0:
                item['path'] = rd.wstr()
                rd.wstr()
            else:
                item['id'] = rd.take('H')
                item['ext'] = rd.wstr() if kind == 1 else ''
            info['bin_data'].append(item)
        elif r.tag == FACE_NAME:
            attr = rd.take('B')
            f = dict(name=rd.wstr(), alt=None, alt_type=0, panose=None, hft=(attr & 3) == 2)     # 아래 두 비트: 1 TTF, 2 HFT(한글 전용 글꼴)
            if attr & 0x80:
                f['alt_type'] = rd.take('B')
                f['alt'] = rd.wstr()
            if attr & 0x40:
                f['panose'] = rd.take('10B')
            lang, acc = 0, 0
            for i, c in enumerate(counts[1:8]):
                acc += c
                if face_seen < acc:
                    lang = i
                    break
            else:
                lang = 6
            info['faces'][lang].append(f)
            face_seen += 1
        elif r.tag == BORDER_FILL:
            attr = rd.take('H')
            b = dict(attr=attr, sides=[])
            for _ in range(4):
                t, w, c = rd.take('BBI')
                b['sides'].append((t, w, c))
            b['diagonal'] = rd.take('BBI')
            ftype = rd.take('I') if rd.left() >= 4 else 0
            b['fill'] = None
            if ftype & 1 and rd.left() >= 12:
                face, hatch, pattern = rd.take('IIi')
                b['fill'] = (face, hatch, pattern)
            info['border_fills'].append(b)
        elif r.tag == CHAR_SHAPE:
            c = dict(face=rd.take('7H'), ratio=rd.take('7B'), spacing=rd.take('7b'), rel=rd.take('7B'), offset=rd.take('7b'))
            c['size'], c['attr'] = rd.take('iI')
            c['shadow_gap'] = rd.take('2b')
            c['color'], c['underline_color'], c['shade'], c['shadow_color'] = rd.take('4I')
            c['border_fill'] = rd.take('H') if rd.left() >= 2 else 0
            c['strike_color'] = rd.take('I') if rd.left() >= 4 else 0
            info['char_shapes'].append(c)
        elif r.tag == TAB_DEF:
            attr = rd.take('I')
            n = rd.take('i') if rd.left() >= 4 else 0
            items = []
            for _ in range(max(0, min(n, 200))):
                if rd.left() < 8:
                    break
                pos, typ, fill, _ = rd.take('IBBH')
                items.append((pos, typ, fill))
            info['tab_defs'].append(dict(attr=attr, items=items))
        elif r.tag == NUMBERING:
            levels = []
            for _ in range(7):
                attr, width, dist, cs = rd.take('IhhI')
                levels.append(dict(attr=attr, width=width, dist=dist, char_shape=cs, fmt=rd.wstr()))
            start = rd.take('H') if rd.left() >= 2 else 1
            starts = list(rd.take('7I')) if rd.left() >= 28 else [1] * 7
            info['numberings'].append(dict(levels=levels, start=start, starts=starts))
        elif r.tag == BULLET:
            attr, width, dist, cs = rd.take('IhhI')
            ch = rd.take('H')
            info['bullets'].append(dict(attr=attr, width=width, dist=dist, char_shape=cs, char=chr(ch) if ch else ''))
        elif r.tag == PARA_SHAPE:
            p = dict(zip(('attr', 'left', 'right', 'indent', 'prev', 'next', 'spacing'), rd.take('I6i')))
            p['tab'], p['numbering'], p['border_fill'] = rd.take('3H')
            p['border_offset'] = rd.take('4h')
            p['attr2'] = rd.take('I') if rd.left() >= 4 else 0
            if rd.left() >= 8:
                p['attr3'], p['spacing'] = rd.take('II')
                p['spacing_type'] = p['attr3'] & 0x1F
            else:
                p['attr3'], p['spacing_type'] = 0, p['attr'] & 3
            info['para_shapes'].append(p)
        elif r.tag == STYLE:
            s = dict(name=rd.wstr(), eng=rd.wstr())
            attr, s['next'], s['lang'], s['para_shape'], s['char_shape'] = rd.take('BBhHH')
            s['kind'] = attr & 7
            info['styles'].append(s)
    return info


# ───────────────────────── 본문 ─────────────────────────

CHAR_CTRL = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}        # 한 글자 자리
INLINE = {4, 5, 6, 7, 8, 9, 19, 20}                            # 8글자 자리, 딸린 레코드 없음
# 나머지 1~23 은 8글자 자리를 차지하고 CTRL_HEADER 레코드가 딸린다


class Para:
    """문단 하나. items 는 ('t', 글자) / ('c', 제어 레코드) / ('tab',) / ('br',) / ('nbsp',) / ('fwsp',) / ('hyphen',)
    를 글자 위치와 함께 순서대로 담는다: [(위치, 항목)]"""
    __slots__ = ('para_shape', 'style', 'brk', 'items', 'shapes', 'ctrls', 'nchars')

    def __init__(self):
        self.para_shape = self.style = self.brk = self.nchars = 0
        self.items, self.shapes, self.ctrls = [], [(0, 0)], []


def parse_para(rec):
    p = Para()
    rd = Reader(rec.data)
    n, _, p.para_shape, p.style, p.brk = rd.take('IIHBB')
    p.nchars = n & 0x7FFFFFFF
    text = rec.first(PARA_TEXT)
    cs = rec.first(PARA_CHAR_SHAPE)
    if cs is not None and len(cs.data) >= 8:
        vals = struct.unpack_from('<%dI' % (len(cs.data) // 4), cs.data)
        p.shapes = list(zip(vals[0::2], vals[1::2]))
    p.ctrls = [k for k in rec.kids if k.tag == CTRL_HEADER]
    ci = 0
    if text is not None:
        u = struct.unpack_from('<%dH' % (len(text.data) // 2), text.data)
        i, buf, start = 0, [], 0
        while i < len(u):
            c = u[i]
            if c >= 32:
                if not buf:
                    start = i
                buf.append(c)
                i += 1
                continue
            if buf:
                p.items.append((start, ('t', _text(buf))))
                buf = []
            if c in CHAR_CTRL:
                kind = {10: 'br', 24: 'hyphen', 30: 'nbsp', 31: 'fwsp'}.get(c)
                if kind:
                    p.items.append((i, (kind,)))
                i += 1
            elif c in INLINE:
                if c == 9:
                    p.items.append((i, ('tab',)))
                elif c == 4:
                    p.items.append((i, ('fend',)))
                i += 8
            else:
                if ci < len(p.ctrls):
                    p.items.append((i, ('c', p.ctrls[ci])))
                    ci += 1
                i += 8
        if buf:
            p.items.append((start, ('t', _text(buf))))
    for k in p.ctrls[ci:]:                                         # 글자 자리와 짝이 맞지 않은 제어도 잃지 않는다
        p.items.append((p.nchars, ('c', k)))
    return p


def _text(units):
    return struct.pack('<%dH' % len(units), *units).decode('utf-16-le', 'replace')


def ctrl_id(rec):
    return rec.data[3::-1].decode('latin-1') if len(rec.data) >= 4 else ''


def split_caption(rec, tag):
    """개체 레코드의 자식을 (제목(캡션)의 것, 개체 자신의 것) 으로 나눈다. 제목의 문단 목록은 개체 레코드(tag)보다 앞에 온다."""
    at = next((i for i, k in enumerate(rec.kids) if k.tag == tag), 0)
    return rec.kids[:at], rec.kids[at:]


def para_lists(rec, kids=None):
    """제어 레코드에 딸린 문단 목록들. [(LIST_HEADER 레코드, [문단 레코드])]
    칸·머리말·각주처럼 LIST_HEADER 뒤에 같은 단계의 PARA_HEADER 가 이어진다. kids 를 주면 그 자식들만 본다."""
    out, cur = [], None
    for k in (rec.kids if kids is None else kids):
        if k.tag == LIST_HEADER:
            cur = (k, [])
            out.append(cur)
        elif k.tag == PARA_HEADER and cur is not None:
            cur[1].append(k)
    return out


class Hwp:
    def __init__(self, path):
        with open(path, 'rb') as f:
            data = f.read()
        if data[:4] == b'HWP ' or data[:17] == b'HWP Document File':
            raise HwpError('아주 오래된 한글 형식(HWP 3.x 이하)이라 변환하지 못합니다. '
                           '한글에서 열어 "다른 이름으로 저장 → HWPX" 로 바꿔 주세요.')
        try:
            self.cfb = Cfb(data)
        except (struct.error, IndexError):
            raise HwpError('파일이 손상되어 읽지 못했습니다. 다시 내려받아 주세요.')
        head = self.cfb.read('FileHeader')
        if not head or not head.startswith(b'HWP Document File'):
            raise HwpError('한글(.hwp) 문서가 아닙니다. 다른 프로그램의 문서로 보입니다.')
        v = struct.unpack_from('<I', head, 32)[0]
        self.version = (v >> 24, (v >> 16) & 255, (v >> 8) & 255, v & 255)
        self.flags = struct.unpack_from('<I', head, 36)[0]
        if self.flags & 2:
            raise HwpError('암호가 걸린 문서입니다. 한글에서 열어 문서 암호를 해제하고 다시 저장한 뒤 주세요.')
        self.compressed = bool(self.flags & 1)
        self.distributed = bool(self.flags & 4)
        try:
            self.info = parse_docinfo(records(self._stream('DocInfo')), self.version)
            self.sections = []
            i = 0
            while True:
                name = ('ViewText/Section%d' if self.distributed else 'BodyText/Section%d') % i
                if name not in self.cfb.paths:
                    break
                self.sections.append(tree(records(self._stream(name, body=True))))
                i += 1
        except (struct.error, zlib.error, IndexError, ValueError) as e:
            raise HwpError('문서를 읽다가 멈췄습니다 (%s). 파일이 손상되었을 수 있습니다.' % type(e).__name__)
        if not self.sections:
            raise HwpError('본문이 들어 있지 않습니다.')

    def _stream(self, name, body=False):
        raw = self.cfb.read(name)
        if raw is None:
            raise HwpError('문서 안에 %s 가 없습니다.' % name)
        if body and self.distributed:
            raw = _undistribute(raw)
        if self.compressed:
            try:
                return zlib.decompress(raw, -15)
            except zlib.error:
                return zlib.decompressobj(-15).decompress(raw)
        return raw

    def bin(self, item):
        """묶음 자료(그림 등) 한 건의 바이트."""
        name = 'BinData/BIN%04X.%s' % (item['id'], item['ext'])
        raw = self.cfb.read(name)
        if raw is None:
            low = {k.lower(): k for k in self.cfb.paths}
            raw = self.cfb.read(low.get(name.lower(), ''))
        if raw is None:
            return None
        packed = self.compressed if item['compress'] == 0 else item['compress'] == 1
        if packed:
            try:
                return zlib.decompress(raw, -15)
            except zlib.error:
                try:
                    return zlib.decompressobj(-15).decompress(raw)
                except zlib.error:
                    return raw
        return raw

    def text(self):
        """문서의 글자만 (시험·검수용). 표의 칸과 머리말·각주 안의 글자도 차례로 담는다."""
        out = []

        def walk(recs):
            for r in recs:
                if r.tag != PARA_HEADER:
                    continue
                p = parse_para(r)
                line = []
                for _, it in p.items:
                    if it[0] == 't':
                        line.append(it[1])
                    elif it[0] in ('tab', 'nbsp', 'fwsp'):
                        line.append(' ')
                    elif it[0] == 'br':
                        line.append('\n')
                out.append(''.join(line))
                for c in p.ctrls:
                    for _, paras in para_lists(c):
                        walk(paras)
                    for k in c.kids:                               # 글상자처럼 더 깊이 든 문단
                        if k.tag not in (LIST_HEADER, PARA_HEADER):
                            for _, paras in para_lists(k):
                                walk(paras)
        for sec in self.sections:
            walk(sec)
        return '\n'.join(out)


if __name__ == '__main__':
    import sys
    h = Hwp(sys.argv[1])
    print('판', h.version, '압축', h.compressed, '배포용', h.distributed, '구역', len(h.sections))
    print(h.text()[:3000])

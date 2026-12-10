"""예전 엑셀 파일(.xls)을 읽는다. 읽기 전용 (표준 라이브러리만 사용).

읽는 모양은 xlsx.Xlsx 와 같다: sheets 는 (시트 이름, _) 목록, cells(시트) 는 (주소, 값, 수식 여부).
주소는 '시트이름!B3' 또는 첫 시트라면 'B3'.

.xls 라는 이름으로 오는 파일은 세 가지다.
  1. 진짜 예전 엑셀 (OLE 복합 문서 안의 BIFF8·BIFF5 레코드)
  2. 웹 시스템이 내려 준 HTML 표나 XML 스프레드시트 (파일이 '<' 로 시작한다)
  3. 이름만 .xls 인 .xlsx (xlsx.Xlsx 로 넘긴다)
날짜 서식이 걸린 숫자는 'YYYY-MM-DD' (시간이 있으면 'YYYY-MM-DD HH:MM')로 낸다.
암호가 걸린 파일은 읽지 못한다.
"""
import datetime
import html
import re
import struct

from hwp5 import Cfb
from xlsx import XlsxError


class XlsError(XlsxError):
    pass


SAVE_AS = '엑셀에서 열어 .xlsx 로 다시 저장한 뒤 그 파일을 주세요.'
READ_ONLY = '예전 엑셀(.xls)은 읽기만 됩니다. 채우려면 ' + SAVE_AS

# 레코드 번호
BOF, EOF, CONTINUE, FILEPASS, CODEPAGE, DATEMODE = 0x0809, 0x000A, 0x003C, 0x002F, 0x0042, 0x0022
FORMAT, XF, BOUNDSHEET, SST, MERGED = 0x041E, 0x00E0, 0x0085, 0x00FC, 0x00E5
LABELSST, LABEL, RSTRING, RK, MULRK, NUMBER, FORMULA, STRING, BOOLERR = (
    0x00FD, 0x0204, 0x00D6, 0x027E, 0x00BD, 0x0203, 0x0006, 0x0207, 0x0205)

ERRORS = {0x00: '#NULL!', 0x07: '#DIV/0!', 0x0F: '#VALUE!', 0x17: '#REF!', 0x1D: '#NAME?', 0x24: '#NUM!', 0x2A: '#N/A'}
# 내장 서식 번호 가운데 날짜·시간인 것
DATE_IDS = {14, 15, 16, 17, 27, 28, 29, 30, 31, 36, 50, 51, 52, 53, 54, 57, 58}
TIME_IDS = {18, 19, 20, 21, 32, 33, 34, 35, 45, 46, 47, 55, 56}
WITH_SECONDS = {19, 21, 46, 47}
CODEPAGES = {949: 'cp949', 1361: 'johab', 932: 'cp932', 936: 'gbk', 950: 'big5', 1200: 'utf-16-le', 65001: 'utf-8',
             10000: 'mac_roman', 10003: 'cp949', 32768: 'mac_roman', 32769: 'cp1252'}


def col_name(n):
    """0 -> A, 25 -> Z, 26 -> AA"""
    s = ''
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def number_text(v):
    """숫자를 글자로. 정수는 '.0' 없이, 소수는 엑셀이 보여 주는 15자리까지."""
    if v != v or v in (float('inf'), float('-inf')):
        return ''
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    s = '%.15g' % v
    if 'e' in s or 'E' in s:
        from decimal import Decimal
        s = format(Decimal(s), 'f')
        if '.' in s:
            s = s.rstrip('0').rstrip('.')
    return s


def date_kind(fmt_id, fmt):
    """서식이 날짜·시간이면 (날짜 있음, 시간 있음, 초 있음, 누적 시간), 아니면 None."""
    if fmt is None:
        if fmt_id == 22:
            return True, True, False, False
        if fmt_id in DATE_IDS:
            return True, False, False, False
        if fmt_id in TIME_IDS:
            return False, True, fmt_id in WITH_SECONDS, fmt_id == 46
        return None
    s = fmt.split(';')[0]
    s = re.sub(r'"[^"]*"?', '', s)                       # 따옴표 안의 글자
    s = re.sub(r'\\.|_.|\*.', '', s)                     # \글자, _글자(빈칸), *글자(채움)
    elapsed = bool(re.search(r'\[(h+|m+|s+)\]', s, re.I))
    s = re.sub(r'\[[^\]]*\]', '', s)                     # [$-412], [빨강], [>100] 같은 것
    s = re.sub(r'AM/PM|A/P|오전/오후|General|Standard', '', s, flags=re.I)
    low = s.lower()
    if not re.search(r'[ymdhs]', low) and not elapsed:
        return None
    if re.search(r'[0#?@]', low) and not re.search(r'[ymdh]', low) and not re.search(r's+\.0', low) and not elapsed:
        return None                                      # 숫자 서식에 섞인 글자
    has_time = bool(re.search(r'[hs]', low)) or elapsed
    has_date = bool(re.search(r'[yd]', low)) or ('m' in low and not has_time)
    return has_date, has_time, 's' in low, elapsed


def date_text(v, kind, d1904):
    """엑셀 날짜 일련번호를 글자로. 날짜로 볼 수 없는 값이면 None."""
    has_date, has_time, secs, elapsed = kind
    if not 0 <= v < 2958466:
        return None
    total = int(round(v * 86400))
    days, rest = divmod(total, 86400)
    h, rest = divmod(rest, 3600)
    m, s = divmod(rest, 60)
    if has_time and not has_date:
        if elapsed or days:
            h += days * 24 if elapsed else 0
        return '%02d:%02d:%02d' % (h, m, s) if secs or s else '%02d:%02d' % (h, m)
    if d1904:
        day = datetime.date(1904, 1, 1) + datetime.timedelta(days=days)
    elif days >= 61:
        day = datetime.date(1899, 12, 30) + datetime.timedelta(days=days)
    elif days >= 1:
        day = datetime.date(1899, 12, 31) + datetime.timedelta(days=days)     # 엑셀은 1900년 2월 29일이 있다고 센다
    else:
        return None
    out = day.isoformat()
    if has_time and (h or m or s):
        out += ' %02d:%02d' % (h, m) + (':%02d' % s if secs or s else '')
    return out


# ───────────────────────── BIFF 레코드 ─────────────────────────

def _records(data, pos=0):
    """(번호, 내용) 을 차례로. 끝이 잘린 파일은 읽은 데까지만."""
    n = len(data)
    while pos + 4 <= n:
        rid, size = struct.unpack_from('<HH', data, pos)
        pos += 4
        yield rid, data[pos:pos + size]
        pos += size


class _Chunks:
    """레코드 하나와 뒤따르는 CONTINUE 들을 이어 읽는다.
    글자가 레코드 경계에서 끊기면 다음 레코드 첫 바이트가 1바이트/2바이트 글자 표시다."""

    def __init__(self, chunks):
        self.chunks, self.ci, self.p = chunks, 0, 0

    def more(self):
        while self.ci < len(self.chunks) and self.p >= len(self.chunks[self.ci]):
            self.ci, self.p = self.ci + 1, 0
        return self.ci < len(self.chunks)

    def raw(self, n):
        out = b''
        while n > 0 and self.more():
            part = self.chunks[self.ci][self.p:self.p + n]
            self.p += len(part)
            n -= len(part)
            out += part
        return out

    def num(self, fmt):
        size = struct.calcsize(fmt)
        b = self.raw(size)
        if len(b) < size:
            raise XlsError('엑셀 파일의 글자 목록이 중간에 끊겨 있습니다. 파일이 손상되었을 수 있습니다. ' + SAVE_AS)
        return struct.unpack(fmt, b)[0]

    def chars(self, cch, high):
        out = []
        while cch > 0:
            if self.ci >= len(self.chunks):
                break
            if self.p >= len(self.chunks[self.ci]):
                self.ci, self.p = self.ci + 1, 0
                if self.ci >= len(self.chunks):
                    break
                high = self.chunks[self.ci][0] & 1 if self.chunks[self.ci] else high
                self.p = 1
                continue
            chunk = self.chunks[self.ci]
            if high:
                n = min(cch, (len(chunk) - self.p) // 2)
                if n == 0:                               # 2바이트 글자가 반쪽만 남은 깨진 파일
                    self.p = len(chunk)
                    continue
                out.append(chunk[self.p:self.p + 2 * n].decode('utf-16-le', 'replace'))
                self.p += 2 * n
            else:
                n = min(cch, len(chunk) - self.p)
                out.append(chunk[self.p:self.p + n].decode('latin-1'))
                self.p += n
            cch -= n
        return ''.join(out)

    def string(self, len_fmt='<H'):
        """BIFF8 유니코드 문자열 하나 (서식 조각과 후리가나는 건너뛴다)."""
        cch = self.num(len_fmt)
        flags = self.num('<B')
        runs = self.num('<H') if flags & 0x08 else 0
        ext = self.num('<I') if flags & 0x04 else 0
        s = self.chars(cch, flags & 1)
        self.raw(4 * runs + ext)
        return s


def _clean(s):
    return s.replace('\r\n', '\n').replace('\r', '\n').replace('\x00', '')


class _Sheet:
    def __init__(self, name):
        self.name = name
        self.values = {}          # (행, 열) -> (값, 수식 여부)
        self.merges = []


class Xls:
    """예전 엑셀 파일 한 건. xlsx.Xlsx 와 같은 방법으로 읽는다 (쓰기는 안 된다)."""

    def __init__(self, path):
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except OSError:
            raise XlsError('파일을 읽지 못했습니다. 클라우드에만 있는 파일이면 먼저 컴퓨터에 내려받고, '
                           '엑셀에서 열려 있으면 닫은 뒤 다시 해 주세요.')
        self._inner = None
        self._sheets = []
        self.kind = '엑셀(.xls)'
        if not data.strip(b'\x00 \r\n\t'):
            raise XlsError('내용이 없는 빈 파일입니다. 내려받다 끊겼을 수 있으니 다시 받아 주세요.')
        head = data[:4096].lstrip(b'\xef\xbb\xbf\xff\xfe \t\r\n\x00')
        if data[:8] == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':
            self._biff(data)
        elif data[:2] == b'PK':
            from xlsx import Xlsx
            self._inner = Xlsx(path)                      # 이름만 .xls 인 .xlsx
            self.kind = '엑셀(.xlsx 형식)'
        elif head[:1] == b'<':
            self._markup(data)
        elif data[:2] in (b'\x09\x00', b'\x09\x02', b'\x09\x04') or data[:4] == b'\x09\x08\x10\x00':
            raise XlsError('아주 오래된 형식의 엑셀 파일이라 읽지 못했습니다. ' + SAVE_AS)
        else:
            raise XlsError('엑셀 파일이 아닙니다. 확장자만 .xls 이거나 파일이 손상되었습니다.')
        if self._inner is None and not self._sheets:
            raise XlsError('시트를 찾지 못했습니다. 파일이 손상되었을 수 있습니다. ' + SAVE_AS)

    # ------------------------------------------------------------ 읽는 방법 (Xlsx 와 같음)
    @property
    def sheets(self):
        if self._inner is not None:
            return self._inner.sheets
        return [(s.name, i) for i, s in enumerate(self._sheets)]

    def _sheet(self, name=None):
        if name is None:
            return self._sheets[0]
        for s in self._sheets:
            if s.name == name:
                return s
        raise XlsError('시트 "%s" 가 없습니다. 있는 시트: %s' % (name, ', '.join(s.name for s in self._sheets)))

    def cells(self, sheet=None):
        """(주소, 값, 수식 여부) 를 값이 있는 칸만 순서대로."""
        if self._inner is not None:
            for item in self._inner.cells(sheet):
                yield item
            return
        vals = self._sheet(sheet).values
        for r, c in sorted(vals):
            val, formula = vals[(r, c)]
            if val != '' or formula:
                yield '%s%d' % (col_name(c), r + 1), val, formula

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
        if self._inner is not None:
            return self._inner.merged(sheet)
        return ['%s%d:%s%d' % (col_name(c1), r1 + 1, col_name(c2), r2 + 1) for r1, r2, c1, c2 in self._sheet(sheet).merges]

    def set(self, addr, value):
        raise XlsError(READ_ONLY)

    def save(self, path):
        raise XlsError(READ_ONLY)

    # ------------------------------------------------------------ 진짜 .xls (BIFF)
    def _biff(self, data):
        try:
            cfb = Cfb(data)
            names = {n.lower(): n for n in cfb.names()}
            wb = cfb.read(names['workbook']) if 'workbook' in names else cfb.read(names['book']) if 'book' in names else None
        except XlsError:
            raise
        except Exception:
            raise XlsError('엑셀 파일의 짜임을 읽지 못했습니다. 파일이 손상되었을 수 있습니다. ' + SAVE_AS)
        if not wb:
            if any(n.lower() in ('worddocument', 'powerpoint document', 'fileheader') for n in cfb.names()):
                raise XlsError('엑셀 파일이 아니라 다른 문서(워드·파워포인트·한글)입니다. 확장자를 확인해 주세요.')
            if any('encrypt' in n.lower() for n in cfb.names()):
                raise XlsError('암호가 걸린 엑셀 파일입니다. 엑셀에서 열어 암호를 해제하고 다시 저장한 뒤 주세요.')
            raise XlsError('엑셀 내용이 들어 있지 않은 파일입니다. ' + SAVE_AS)
        try:
            self._workbook(wb)
        except XlsError:
            raise
        except (struct.error, IndexError, ValueError, KeyError, UnicodeDecodeError):
            raise XlsError('엑셀 파일을 읽다가 멈췄습니다. 파일이 손상되었거나 드문 형식입니다. ' + SAVE_AS)

    def _workbook(self, wb):
        recs = list(_records(wb))
        if not recs or recs[0][0] != BOF or len(recs[0][1]) < 4:
            raise XlsError('엑셀 파일의 첫머리를 읽지 못했습니다. 파일이 손상되었을 수 있습니다. ' + SAVE_AS)
        biff8 = struct.unpack_from('<H', recs[0][1], 0)[0] >= 0x0600
        codec, d1904 = 'cp949', False
        formats, xfs, bounds, strings = {}, [], [], []

        def text8(b, pos, len_fmt='<H'):
            """레코드 안의 문자열 하나 (BIFF8 은 유니코드, BIFF5 는 코드 페이지 글자)."""
            if biff8:
                rd = _Chunks([b])
                rd.p = pos
                return _clean(rd.string(len_fmt))
            n = struct.unpack_from(len_fmt, b, pos)[0]
            start = pos + struct.calcsize(len_fmt)
            return _clean(b[start:start + n].decode(codec, 'replace'))

        # 1) 통합 문서 전체 정보: 글자 목록, 서식, 시트 이름
        i = 0
        while i < len(recs):
            rid, b = recs[i]
            if rid == EOF:
                break
            if rid == FILEPASS:
                raise XlsError('암호가 걸린 엑셀 파일입니다. 엑셀에서 열어 암호를 해제하고 다시 저장한 뒤 주세요.')
            if rid == CODEPAGE and len(b) >= 2:
                cp = struct.unpack_from('<H', b)[0]
                codec = CODEPAGES.get(cp, 'cp%d' % cp)
                try:
                    b''.decode(codec)
                except LookupError:
                    codec = 'cp949'
            elif rid == DATEMODE and len(b) >= 2:
                d1904 = struct.unpack_from('<H', b)[0] == 1
            elif rid == FORMAT and len(b) >= 4:
                try:
                    formats[struct.unpack_from('<H', b)[0]] = text8(b, 2, '<H' if biff8 else '<B')
                except (XlsError, struct.error):
                    pass
            elif rid == XF and len(b) >= 4:
                xfs.append(struct.unpack_from('<H', b, 2)[0])
            elif rid == BOUNDSHEET and len(b) >= 7:
                off, _vis, typ = struct.unpack_from('<IBB', b)
                bounds.append((off, typ, text8(b, 6, '<B')))
            elif rid == SST:
                chunks = [b]
                while i + 1 < len(recs) and recs[i + 1][0] == CONTINUE:
                    i += 1
                    chunks.append(recs[i][1])
                rd = _Chunks(chunks)
                rd.raw(4)
                for _ in range(rd.num('<I')):
                    if not rd.more():
                        break
                    strings.append(_clean(rd.string()))
            i += 1

        kinds = {}

        def kind_of(xf):
            if xf not in kinds:
                fid = xfs[xf] if xf < len(xfs) else 0
                kinds[xf] = date_kind(fid, formats.get(fid))
            return kinds[xf]

        def num(v, xf):
            k = kind_of(xf)
            if k:
                t = date_text(v, k, d1904)
                if t is not None:
                    return t
            return number_text(v)

        def rk(v):
            if v & 2:
                x = float(struct.unpack('<i', struct.pack('<I', v))[0] >> 2)
            else:
                x = struct.unpack('<d', struct.pack('<II', 0, v & 0xFFFFFFFC))[0]
            return x / 100.0 if v & 1 else x

        # 2) 시트마다 칸의 값
        for off, typ, name in bounds:
            if typ != 0:                                 # 차트·매크로 시트는 건너뛴다
                continue
            sh = _Sheet(name)
            self._sheets.append(sh)
            it = _records(wb, off)
            first = next(it, None)
            if not first or first[0] != BOF:
                continue
            pending, depth = None, 1                     # pending: 글자 결과를 기다리는 수식 칸
            for rid, b in it:
                if rid == BOF:
                    depth += 1
                    continue
                if rid == EOF:
                    depth -= 1
                    if depth <= 0:
                        break
                    continue
                if depth > 1:                            # 시트 안에 끼어 있는 차트
                    continue
                if rid == STRING and pending is not None:
                    try:
                        sh.values[pending] = (text8(b, 0), True)
                    except (XlsError, struct.error):
                        pass
                    pending = None
                    continue
                if rid in (LABELSST, LABEL, RSTRING, RK, NUMBER, FORMULA, BOOLERR) and len(b) >= 6:
                    r, c, xf = struct.unpack_from('<HHH', b)
                    if rid == LABELSST and len(b) >= 10:
                        k = struct.unpack_from('<I', b, 6)[0]
                        sh.values[(r, c)] = (strings[k] if k < len(strings) else '', False)
                    elif rid in (LABEL, RSTRING):
                        sh.values[(r, c)] = (text8(b, 6), False)
                    elif rid == RK and len(b) >= 10:
                        sh.values[(r, c)] = (num(rk(struct.unpack_from('<I', b, 6)[0]), xf), False)
                    elif rid == NUMBER and len(b) >= 14:
                        sh.values[(r, c)] = (num(struct.unpack_from('<d', b, 6)[0], xf), False)
                    elif rid == BOOLERR and len(b) >= 8:
                        sh.values[(r, c)] = (ERRORS.get(b[6], '#N/A') if b[7] else ('TRUE' if b[6] else 'FALSE'), False)
                    elif rid == FORMULA and len(b) >= 14:
                        res = b[6:14]
                        if res[6:8] == b'\xff\xff':
                            if res[0] == 0:
                                pending = (r, c)
                                sh.values[(r, c)] = ('', True)
                            elif res[0] == 1:
                                sh.values[(r, c)] = ('TRUE' if res[2] else 'FALSE', True)
                            elif res[0] == 2:
                                sh.values[(r, c)] = (ERRORS.get(res[2], '#N/A'), True)
                            else:
                                sh.values[(r, c)] = ('', True)
                        else:
                            sh.values[(r, c)] = (num(struct.unpack('<d', res)[0], xf), True)
                elif rid == MULRK and len(b) >= 12:
                    r, c = struct.unpack_from('<HH', b)
                    for k in range((len(b) - 6) // 6):
                        xf, v = struct.unpack_from('<HI', b, 4 + 6 * k)
                        sh.values[(r, c + k)] = (num(rk(v), xf), False)
                elif rid == MERGED and len(b) >= 2:
                    for k in range(min(struct.unpack_from('<H', b)[0], (len(b) - 2) // 8)):
                        sh.merges.append(struct.unpack_from('<HHHH', b, 2 + 8 * k))

    # ------------------------------------------------------------ HTML·XML 로 된 .xls
    def _markup(self, data):
        text = _decode(data)
        self.kind = '엑셀(.xls, 웹에서 내려받은 표)'
        if re.search(r'<(?:\w+:)?Workbook\b[^>]*urn:schemas-microsoft-com:office:spreadsheet', text[:4000]):
            self._xml2003(text)
        else:
            self._html(text)
        if not any(s.values for s in self._sheets):
            raise XlsError('표가 들어 있지 않은 파일입니다 (이름만 .xls 인 웹 문서). 원래 화면에서 엑셀로 다시 내려받아 주세요.')

    def _html(self, text):
        sh = _Sheet('Sheet1')
        m = re.search(r'<x:Name>(.*?)</x:Name>', text, re.S)
        if m and _inline(m.group(1)).strip():
            sh.name = _inline(m.group(1)).strip()
        self._sheets.append(sh)
        text = re.sub(r'<!--.*?-->|<(script|style|head|title)\b.*?</\1\s*>', '', text, flags=re.S | re.I)
        taken = set()                                    # 병합으로 이미 차지한 자리
        row, col = -1, 0
        pos, cell, in_table = 0, None, 0                 # cell: (행, 열, 글자 조각들)

        def close():
            nonlocal cell
            if cell is not None:
                t = _inline(''.join(cell[2]))
                if t:
                    sh.values[(cell[0], cell[1])] = (t, False)
                cell = None

        def loose(s):
            """표 밖의 글자 (제목 등)는 한 줄씩 A열에 둔다."""
            nonlocal row
            t = _inline(s)
            if t:
                row += 1
                sh.values[(row, 0)] = (t, False)

        for m in re.finditer(r'<(/?)(table|tr|td|th)\b([^>]*)>', text, re.I):
            between = text[pos:m.start()]
            pos = m.end()
            if cell is not None:
                cell[2].append(between)
            elif not in_table:
                loose(between)
            end, tag, attrs = m.group(1), m.group(2).lower(), m.group(3)
            if tag == 'table':
                in_table = max(0, in_table + (-1 if end else 1))
                if cell is not None:
                    cell[2].append(' ')
                continue
            if tag == 'tr':
                if cell is not None and in_table > 1:    # 칸 안의 표: 글자만 그 칸에 잇는다
                    cell[2].append('\n' if not end else '')
                    continue
                close()
                if not end:
                    row, col = row + 1, 0
                continue
            if cell is not None and in_table > 1:
                cell[2].append(' ')
                continue
            close()
            if end:
                continue
            if row < 0:
                row = 0
            while (row, col) in taken:
                col += 1
            rs, cs = _span(attrs, 'rowspan'), _span(attrs, 'colspan')
            for dr in range(rs):
                for dc in range(cs):
                    taken.add((row + dr, col + dc))
            if rs > 1 or cs > 1:
                sh.merges.append((row, row + rs - 1, col, col + cs - 1))
            cell = (row, col, [])
            col += cs
        if cell is not None:
            cell[2].append(text[pos:])
        elif not in_table:
            loose(text[pos:])
        close()

    def _xml2003(self, text):
        for ws in re.finditer(r'<(?:\w+:)?Worksheet\b([^>]*)>(.*?)</(?:\w+:)?Worksheet>', text, re.S):
            name = re.search(r'\bss:Name="([^"]*)"', ws.group(1))
            sh = _Sheet(html.unescape(name.group(1)) if name else 'Sheet%d' % (len(self._sheets) + 1))
            self._sheets.append(sh)
            row = -1
            for rm in re.finditer(r'<(?:\w+:)?Row\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?Row>)', ws.group(2), re.S):
                idx = re.search(r'\bss:Index="(\d+)"', rm.group(1))
                row = int(idx.group(1)) - 1 if idx else row + 1
                col = -1
                for cm in re.finditer(r'<(?:\w+:)?Cell\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?Cell>)', rm.group(2) or '', re.S):
                    idx = re.search(r'\bss:Index="(\d+)"', cm.group(1))
                    col = int(idx.group(1)) - 1 if idx else col + 1
                    across, down = (int(x.group(1)) if x else 0 for x in (
                        re.search(r'\bss:MergeAcross="(\d+)"', cm.group(1)), re.search(r'\bss:MergeDown="(\d+)"', cm.group(1))))
                    dm = re.search(r'<(?:\w+:)?Data\b([^>]*)>(.*?)</(?:\w+:)?Data>', cm.group(2) or '', re.S)
                    formula = bool(re.search(r'\bss:Formula=', cm.group(1)))
                    val = ''
                    if dm:
                        val = html.unescape(re.sub(r'<[^>]+>', '', dm.group(2))).replace('\r\n', '\n').replace('\r', '\n')
                        if 'ss:Type="DateTime"' in dm.group(1):
                            val = re.sub(r'T00:00:00(\.0+)?$', '', val).replace('T', ' ')
                            val = re.sub(r'\.0+$', '', val)
                        elif 'ss:Type="Number"' in dm.group(1):
                            try:
                                val = number_text(float(val))
                            except ValueError:
                                pass
                    if val != '' or formula:
                        sh.values[(row, col)] = (val, formula)
                    if across or down:
                        sh.merges.append((row, row + down, col, col + across))
                    col += across


def _decode(data):
    """웹 문서의 글자 인코딩을 알아낸다: BOM, 문서에 적힌 charset, UTF-8, CP949 순서."""
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', 'replace')
    if data[:3] == b'\xef\xbb\xbf':
        return data[3:].decode('utf-8', 'replace')
    m = re.search(rb'(?:charset|encoding)\s*=\s*["\']?\s*([\w-]+)', data[:4096], re.I)
    tries = []
    if m:
        name = m.group(1).decode('ascii', 'replace').lower()
        tries.append('cp949' if name in ('euc-kr', 'ks_c_5601-1987', 'ksc5601', 'x-windows-949', 'ms949') else name)
    for enc in tries + ['utf-8', 'cp949']:
        try:
            return data.decode(enc)
        except (UnicodeDecodeError, LookupError):
            pass
    return data.decode('cp949', 'replace')


def _inline(s):
    """HTML 조각을 글자로: 줄바꿈 태그는 줄바꿈으로, 나머지 태그는 지운다."""
    s = re.sub(r'\s+', ' ', s)
    s = re.sub(r'<br\b[^>]*>|</(?:p|div|li|h\d)\s*>', '\n', s, flags=re.I)
    s = re.sub(r'<[^>]*>', '', s)
    s = html.unescape(s).replace('\xa0', ' ')
    return '\n'.join(l.strip() for l in s.split('\n')).strip()


def _span(attrs, name):
    m = re.search(r'\b%s\s*=\s*["\']?(\d+)' % name, attrs, re.I)
    return max(1, min(int(m.group(1)), 1000)) if m else 1


if __name__ == '__main__':
    import sys
    try:
        x = Xls(sys.argv[1])
        for i, (name, _) in enumerate(x.sheets):
            for addr, val, formula in x.cells(name):
                print('%s\t%s%s' % (addr if i == 0 else '%s!%s' % (name, addr), val.replace('\n', '⏎'), ' [수식]' if formula else ''))
    except IndexError:
        raise SystemExit('사용법: python3 xls.py 파일.xls')
    except XlsxError as e:
        raise SystemExit('%s' % e)

"""사실(facts) 값과 공문서 표기 포매터.

본문 문자열 안의 {{이름}} 또는 {{이름|형식}} 을 사실 값으로 바꾼다.
값은 기계가 읽는 형태로 적고, 표기는 포매터가 만든다.

  날짜      "2027-04-21"           시각 포함  "2027-04-21T14:00"
  시각      "14:00"                금액/수    300000
  기간      ["2027-04-21", "2027-04-23"]

형식:
  date      2027. 4. 21.
  dateday   2027. 4. 21.(수)
  md        4. 21.(수)
  time      14:00
  datetime  2027. 4. 21.(수) 14:00
  num       300,000
  won       300,000원
  money     금300,000원(금삼십만원)
  cheonwon  300천원  (값은 원 단위로 적는다)
  dday      3일 남음 / 51일 지남 / 오늘  (실행한 날 기준. 글 결과물에만 쓴다)
  (없음)    값 그대로. 날짜 모양이면 dateday, 정수면 num 을 적용한다.

값이 없거나 null 이면 ○○ 를 넣고 빈칸 목록에 기록한다.
"""
import datetime
import re

EMPTY = '○○'
HAND = '(직접 입력)'      # 예전 판이 민감 항목 자리에 넣던 표시. 예전 업무 폴더를 읽을 때만 쓴다
REF = re.compile(r'\{\{\s*([^{}|]+?)\s*(?:\|\s*([a-z]+)\s*)?\}\}')
DAYS = '월화수목금토일'


class FactError(ValueError):
    pass


def _dt(v):
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v
    s = str(v).strip()
    try:
        if 'T' in s or ' ' in s:
            return datetime.datetime.fromisoformat(s.replace(' ', 'T'))
        return datetime.date.fromisoformat(s)
    except ValueError:
        raise FactError('날짜는 2027-04-21 또는 2027-04-21T14:00 형태로 적습니다: %r' % v)


def _time(v):
    if isinstance(v, (datetime.datetime, datetime.time)):
        return '%02d:%02d' % (v.hour, v.minute)
    m = re.fullmatch(r'(\d{1,2}):(\d{2})', str(v).strip())
    if not m or int(m.group(1)) > 24 or int(m.group(2)) > 59:
        raise FactError('시각은 24시각제 14:00 형태로 적습니다: %r' % v)
    return '%02d:%s' % (int(m.group(1)), m.group(2))


def _int(v):
    if isinstance(v, bool):
        raise FactError('숫자가 아닙니다: %r' % v)
    if isinstance(v, int):
        return v
    s = str(v).replace(',', '').strip()
    if not re.fullmatch(r'-?\d+', s):
        raise FactError('정수로 적습니다 (쉼표와 단위 없이): %r' % v)
    return int(s)


def hangul_number(n):
    """300000 -> 삼십만. 금액 표기용."""
    if n == 0:
        return '영'
    if n < 0:
        raise FactError('음수 금액은 한글로 적을 수 없습니다: %d' % n)
    digits = '영일이삼사오육칠팔구'
    small = ['', '십', '백', '천']
    big = ['', '만', '억', '조', '경']
    out = []
    group = 0
    while n:
        n, part = divmod(n, 10000)
        if part:
            s = ''
            for i in range(4):
                part, d = divmod(part, 10)
                if d:
                    s = digits[d] + small[i] + s
            out.append(s + big[group])
        group += 1
        if group >= len(big) and n:
            raise FactError('너무 큰 수입니다.')
    return ''.join(reversed(out))


def f_date(v):
    d = _dt(v)
    return '%d. %d. %d.' % (d.year, d.month, d.day)


def f_dateday(v):
    d = _dt(v)
    return '%s(%s)' % (f_date(d), DAYS[d.weekday()])


def f_md(v):
    d = _dt(v)
    return '%d. %d.(%s)' % (d.month, d.day, DAYS[d.weekday()])


def f_longdate(v):
    d = _dt(v)
    return '%d년 %d월 %d일' % (d.year, d.month, d.day)


def f_longday(v):
    d = _dt(v)
    return '%s(%s)' % (f_longdate(d), DAYS[d.weekday()])


def f_longdayfull(v):
    d = _dt(v)
    return '%s(%s요일)' % (f_longdate(d), DAYS[d.weekday()])


def f_kmd(v):
    d = _dt(v)
    return '%d월 %d일(%s)' % (d.month, d.day, DAYS[d.weekday()])


def f_datetime(v):
    d = _dt(v)
    if not isinstance(d, datetime.datetime):
        raise FactError('시각이 없습니다. 2027-04-21T14:00 형태로 적습니다: %r' % v)
    return '%s %s' % (f_dateday(d), _time(d))


def f_num(v):
    return format(_int(v), ',')


def f_won(v):
    return f_num(v) + '원'


def f_money(v):
    n = _int(v)
    return '금%s원(금%s원)' % (format(n, ','), hangul_number(n))


def f_dday(v):
    d = _dt(v)
    d = d.date() if isinstance(d, datetime.datetime) else d
    left = (d - datetime.date.today()).days
    return '오늘' if left == 0 else ('%d일 남음' % left if left > 0 else '%d일 지남' % -left)


def f_cheonwon(v):
    n = _int(v)
    if n % 1000:
        raise FactError('천원 단위로 떨어지지 않는 금액입니다: %s' % format(n, ','))
    return format(n // 1000, ',') + '천원'


# 값이 아직 없을 때 ○○ 앞뒤에 남길 글자 (금액의 "원" 등)
EMPTY_WRAP = {'won': ('', '원'), 'cheonwon': ('', '천원'), 'money': ('금', '원')}

FORMATS = {'longdate': f_longdate, 'longday': f_longday, 'longdayfull': f_longdayfull, 'kmd': f_kmd, 'plain': lambda v: str(v),
           'dday': f_dday, 'cheonwon': f_cheonwon, 'date': f_date, 'dateday': f_dateday, 'md': f_md, 'time': _time, 'datetime': f_datetime,
           'num': f_num, 'won': f_won, 'money': f_money}


def _auto(v):
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return f_num(v)
    s = str(v)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
        return f_dateday(s)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?', s):
        return f_datetime(s)
    return s


def format_value(v, fmt=None):
    if isinstance(v, (list, tuple)):
        return ' ~ '.join(format_value(x, fmt) for x in v)
    if fmt is None:
        return _auto(v)
    if fmt not in FORMATS:
        raise FactError('모르는 형식 %r. 쓸 수 있는 형식: %s' % (fmt, ', '.join(FORMATS)))
    return FORMATS[fmt](v)


MARK_L, MARK_R = '⟦', '⟧'          # ⟦이름|형식⟧ : 값 대신 넣는 표시 (출처 기록용)
MARK = re.compile(MARK_L + r'([^|' + MARK_R + r']+)\|([a-z]*)' + MARK_R)


def load_facts(*objs):
    """사실 파일 여러 개를 합친다 (뒤의 것이 우선). (값 목록, 부가 정보 목록)을 돌려준다.

    값은 그대로 적거나 {"value": 값, "kind": 종류, "source": {...}, "note": ...} 로 적는다.
    """
    values, meta = {}, {}
    for obj in objs:
        if not obj:
            continue
        body = obj.get('facts', obj) if isinstance(obj, dict) else {}
        for k, v in body.items():
            if isinstance(v, dict) and ('value' in v or 'kind' in v or 'source' in v):
                meta[k] = {x: y for x, y in v.items() if x != 'value'}
                values[k] = v.get('value')
            else:
                values[k] = v
                meta.setdefault(k, {})
    return values, meta


DATE_RE = re.compile(r'(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?')
MD_RE = re.compile(r'(?<![\d.])(\d{1,2})\s*\.\s*(\d{1,2})\s*\.')
TIME_RE = re.compile(r'(\d{1,2}):(\d{2})')
DAY_RE = re.compile(r'\(([월화수목금토일])(?:요일)?\)')
NUM_RE = re.compile(r'-?\d[\d,]*')


def weekday_problem(text):
    """글자 안의 '날짜(요일)' 이 실제 요일과 다르면 설명을 돌려준다."""
    out = []
    for m in re.finditer(r'(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.?\s*\(([월화수목금토일])\)', text):
        try:
            d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            out.append('%s: 없는 날짜입니다.' % m.group(0))
            continue
        if DAYS[d.weekday()] != m.group(4):
            out.append('%s: 이 날은 %s요일입니다.' % (m.group(0), DAYS[d.weekday()]))
        # 기간의 끝 날짜가 연도(와 월)를 줄여 적혔을 때: "2026. 6. 1.(월) ~ 6. 5.(금)", "2026. 11. 10.(화)∼21.(토)"
        e = re.match(r'(?:\s*\d{1,2}:\d{2})?\s*[~∼～\-–]\s*(?!\d{4}\s*\.)(?:(\d{1,2})\s*\.\s*)?(\d{1,2})\s*\.?\s*\(([월화수목금토일])\)',
                     text[m.end():])
        if e:
            month = int(e.group(1)) if e.group(1) else d.month
            year = d.year + 1 if month < d.month else d.year
            try:
                d2 = datetime.date(year, month, int(e.group(2)))
            except ValueError:
                continue
            if DAYS[d2.weekday()] != e.group(3):
                out.append('%s%s: 끝 날짜 %d. %d. %d. 은 %s요일입니다.' % (
                    m.group(0), e.group(0), year, month, d2.day, DAYS[d2.weekday()]))
    return out


def verify_text(text):
    """글자 안의 요일과 금액 한글 표기가 맞는지 검산한다. 문제 설명의 목록."""
    out = weekday_problem(text)
    for m in re.finditer(r'금\s*([\d,]+)\s*원\s*\(금\s*([^)]*?)\s*원\)', text):
        try:
            n = int(m.group(1).replace(',', ''))
        except ValueError:
            continue
        if hangul_number(n) != m.group(2).replace(' ', ''):
            out.append('%s: 한글 표기가 숫자와 다릅니다 (맞는 표기: 금%s원).' % (m.group(0), hangul_number(n)))
    return out


_Y = r'(\d{4})\s*[.년]\s*(\d{1,2})\s*[.월]\s*(\d{1,2})\s*[.일]?'
_MD = r'(\d{1,2})\s*[.월]\s*(\d{1,2})\s*[.일]'
_WD = r'\s*(?:\([월화수목금토일](?:요일)?\))?'
PERIOD_RE = re.compile(r'([가-힣·]+(?: [가-힣·]+)?)\s*[:：]?\s*' + _Y + _WD + r'\s*(?:~|∼|～|-|–|부터)\s*(?:(\d{4})\s*[.년]\s*)?' + _MD)
NOT_HELD = re.compile(r'신청|접수|제출|모집|보유|보존|보관|공고|등록|응답|응모|계약|회신|작성|준비|평가|조사|투표|납부|근무|재직|경력')      # 행사가 열리는 기간이 아닌 것
HELD_DAY = re.compile(r'희망|일자|일시|날짜|기간|방문|체험|실시|이용|대여|행사|운영|교육일')
NOT_HELD_DAY = re.compile(r'작성|제출|기한|마감|접수|시행|회신|신청일|신청 일|오늘|생년|생일|보유|보존')


def held_periods(text):
    """글 안의 "운영 기간: 2027. 1. 4.(월) ~ 2027. 2. 26.(금)" 같은 기간. [(이름, 첫날, 끝날)]. 신청·접수 기간은 뺀다."""
    out = []
    for m in PERIOD_RE.finditer(text or ''):
        name = ' '.join(m.group(1).split())
        if not name.endswith('기간') or NOT_HELD.search(name):
            continue
        try:
            a = datetime.date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
            b = datetime.date(int(m.group(5) or a.year), int(m.group(6)), int(m.group(7)))
        except ValueError:
            continue
        if a <= b and (name, a, b) not in out:
            out.append((name, a, b))
    return out


def outside(written, periods):
    """적어 넣은 날짜 가운데 공문의 기간 밖인 것. written 은 [(이름표, 글)]. 해를 안 적은 날짜는 기간의 해로 본다."""
    out = []
    if not periods:
        return out
    years = sorted({y for _, a, b in periods for y in range(a.year, b.year + 1)})
    for label, text in written:
        if not HELD_DAY.search(label) or NOT_HELD_DAY.search(label):
            continue
        rest, found = text, []
        for m in re.finditer(_Y, text):
            found.append((m.group(0), [tuple(map(int, m.groups()))]))
            rest = rest.replace(m.group(0), ' ', 1)
        for m in re.finditer(r'(?<![\d.])' + _MD, rest):
            found.append((m.group(0), [(y, int(m.group(1)), int(m.group(2))) for y in years]))
        for shown, days in found:
            cand = []
            for d in days:
                try:
                    cand.append(datetime.date(*d))
                except ValueError:
                    pass
            if cand and not any(a <= d <= b for d in cand for _, a, b in periods):
                names = ', '.join('%s(%s ~ %s)' % (n, f_dateday(a.isoformat()), f_dateday(b.isoformat())) for n, a, b in periods)
                line = '"%s" 에 적은 %s 은(는) 공문의 %s 밖입니다.' % (' '.join(label.split())[:40], shown.strip(), names)
                if line not in out:
                    out.append(line)
    return out


def unformat(text, fmt, old):
    """문서에 적힌 글자를 사실 값으로 되돌린다. (값, 경고 또는 None). 못 읽으면 FactError."""
    text = text.strip()
    if isinstance(old, (list, tuple)):
        parts = [p for p in re.split(r'\s*~\s*', text)]
        if len(parts) != len(old):
            raise FactError('기간의 값 개수가 달라졌습니다: %r' % text)
        vals, warns = [], []
        for part, o in zip(parts, old):
            v, w = unformat(part, fmt, o)
            vals.append(v)
            if w:
                warns.append(w)
        return vals, '; '.join(warns) or None
    kind = fmt
    if kind is None:
        if isinstance(old, bool):
            kind = 'str'
        elif isinstance(old, int):
            kind = 'num'
        elif isinstance(old, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', old):
            kind = 'dateday'
        elif isinstance(old, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?', old):
            kind = 'datetime'
        else:
            kind = 'str'
    warn = None
    if kind == 'plain':
        return (int(text) if isinstance(old, int) and re.fullmatch(r'-?\d+', text) else text), None
    if kind in ('longdate', 'longday', 'longdayfull', 'kmd'):
        kind = 'date'
    if kind in ('date', 'dateday', 'md', 'datetime'):
        m = DATE_RE.search(text) or re.search(r'(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일', text)
        if m:
            y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            m = MD_RE.search(text) or re.search(r'(\d{1,2})\s*월\s*(\d{1,2})\s*일', text)
            if not m or not old:
                raise FactError('날짜를 읽지 못했습니다: %r' % text)
            y, mo, d = _dt(old).year, int(m.group(1)), int(m.group(2))
        try:
            date = datetime.date(y, mo, d)
        except ValueError:
            raise FactError('없는 날짜입니다: %r' % text)
        dm = DAY_RE.search(text)
        if dm and DAYS[date.weekday()] != dm.group(1):
            warn = '%d. %d. %d. 은 %s요일인데 (%s)로 적혀 있습니다.' % (y, mo, d, DAYS[date.weekday()], dm.group(1))
        if kind == 'datetime':
            tm = TIME_RE.search(text[m.end():])
            if not tm:
                raise FactError('시각을 읽지 못했습니다: %r' % text)
            return '%04d-%02d-%02dT%02d:%s' % (y, mo, d, int(tm.group(1)), tm.group(2)), warn
        return date.isoformat(), warn
    if kind == 'time':
        m = TIME_RE.search(text)
        if not m:
            raise FactError('시각을 읽지 못했습니다: %r' % text)
        return '%02d:%s' % (int(m.group(1)), m.group(2)), None
    if kind == 'dday':
        return old, None            # 날마다 달라지는 글자라 되읽지 않는다
    if kind == 'cheonwon':
        m = NUM_RE.search(text)
        if not m:
            raise FactError('숫자를 읽지 못했습니다: %r' % text)
        return int(m.group(0).replace(',', '')) * 1000, None
    if kind in ('num', 'won', 'money'):
        m = NUM_RE.search(text)
        if not m:
            raise FactError('숫자를 읽지 못했습니다: %r' % text)
        n = int(m.group(0).replace(',', ''))
        if kind == 'money':
            hm = re.search(r'\(금([^)]*)원\)', text)
            if hm and hm.group(1) != hangul_number(n):
                warn = '숫자는 %s 인데 한글 표기는 "%s" 입니다 (맞는 표기: %s).' % (format(n, ','), hm.group(1), hangul_number(n))
        return n, warn
    return text, None


class Facts:
    def __init__(self, values=None, meta=None, mark=False):
        self.values = values or {}
        self.meta = meta or {}
        self.mark = mark     # True 면 값 대신 ⟦이름|형식⟧ 표시를 넣는다
        self.unfilled = []   # 값이 없어 ○○ 로 남긴 이름
        self.used = set()

    def resolve(self, text):
        if not isinstance(text, str):
            text = str(text)

        def repl(m):
            key, fmt = m.group(1), m.group(2)
            self.used.add(key)
            if self.mark:
                if fmt and fmt not in FORMATS:
                    raise FactError('사실 "%s": 모르는 형식 %r' % (key, fmt))
                return MARK_L + key + '|' + (fmt or '') + MARK_R
            v = self.values.get(key)
            if v is None or v == '':
                if key not in self.unfilled:
                    self.unfilled.append(key)
                pre, post = EMPTY_WRAP.get(fmt, ('', ''))
                return pre + EMPTY + post
            try:
                return format_value(v, fmt)
            except FactError as e:
                raise FactError('사실 "%s": %s' % (key, e))

        return REF.sub(repl, text)

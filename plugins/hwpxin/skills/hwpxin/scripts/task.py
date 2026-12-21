#!/usr/bin/env python3
"""업무 한 건(들어온 공문과 그에 대한 결과물)을 폴더 하나로 다룬다.

사용법:
  python3 task.py init --inbound 공문.hwpx [...] [--dir 폴더] [--title 제목] [--school 학교정보.json]
  python3 task.py check [폴더]             # 사실의 출처 대조, 받은 공문의 요일·금액 검산
  python3 task.py build [폴더] [--force]   # ops/ 와 text/ 로 결과물 만들기
  python3 task.py sync  [폴더] [--apply] [--prefer file|facts]
                                          # 한글에서 고친 파일 점검: 바뀐 값 되받기, 다른 결과물로 전파, 배치 점검

업무 폴더:
  task.json    제목, 받은 공문 경로, 학교 정보 경로
  facts.json   이 업무의 사실 (값마다 출처)
  ops/이름.json   한글 결과물 하나의 편집 명령 (edit_hwpx.py 와 같은 형식)
  text/이름.txt   글 결과물의 틀 ({{이름|형식}} 사용)
  out/         결과물
  record/      결과물의 어느 글자가 어느 사실에서 왔는지의 기록
"""
import argparse
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import sys
import unicodedata
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H
import facts as F
import layout
import form
from odt import OdtDoc, OdtPara
from xlsx import Xlsx, XlsxError, fill as xlsx_fill


class XlsxDoc:
    """받은 엑셀 파일을 사실의 출처로 쓸 수 있게 감싼다."""

    def __init__(self, path):
        if path.lower().endswith('.xls'):
            from xls import Xls
            self.x = Xls(path)
        else:
            self.x = Xlsx(path)
        self.paras = []
        for i, (name, _) in enumerate(self.x.sheets):
            for addr, val, _f in self.x.cells(name):
                self.paras.append(OdtPara(addr if i == 0 else '%s!%s' % (name, addr), val))

    def find(self, addr):
        for p in self.paras:
            if p.addr == addr:
                return p
        raise ValueError('%s: 값이 있는 칸이 아닙니다. read_hwpx.py 로 칸 주소를 확인하세요.' % addr)
from edit_hwpx import apply_ops, finish_objects, all_paras, untouched, plain_text, STALE
import tablelib as T
from lint import lint_hwpx, RAW

NFC = lambda s: unicodedata.normalize('NFC', s)
SCHOOL_NAME = '학교정보.json'
SCHOOL_SKELETON = {'facts': {k: None for k in ('학교명', '학교_주소', '학교_전화', '학교장', '교감', '담당자', '담당자_직위', '학급수', '학생수', '교원수')}}


def die(msg):
    raise SystemExit(msg)


def read_json(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return default
        die('파일이 없습니다: %s' % path)
    with open(path, encoding='utf-8') as f:
        try:
            return json.load(f)
        except ValueError as e:
            die('%s: JSON 형식 오류 (%s)' % (path, e))


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


PRIVATE = re.compile(r'\d{6}\s*-\s*[1-8]\d{6}|01[016789][-. ]?\d{3,4}[-. ]?\d{4}|(?<!\d)(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?!\d)|[\w.+-]+@[\w-]+\.[\w.]+')


def digest(text):
    return 'H:' + hashlib.sha256(text.encode('utf-8')).hexdigest()[:20]


def rec_item(addr, text):
    """기록에 남길 문단 하나. 주민등록번호·휴대전화·생년월일(8자리)·전자우편 모양이 있으면 글자 대신 지문만 남긴다."""
    if PRIVATE.search(text):
        return {'a': addr, 'h': digest(text)}
    return {'a': addr, 't': text}


def rec_key(item):
    return item['t'] if 't' in item else item['h']


def cur_key(text):
    return digest(text) if PRIVATE.search(text) else text


def hide(text):
    """화면에 낼 글자에서 개인정보로 보이는 부분을 가린다."""
    return PRIVATE.sub('(개인정보로 보이는 글자)', text)


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def norm(s):
    return re.sub(r'\s+', ' ', s).strip()


class Task:
    def __init__(self, d):
        self.dir = os.path.abspath(d or '.')
        self.meta = read_json(os.path.join(self.dir, 'task.json'))
        self.facts_path = os.path.join(self.dir, 'facts.json')
        self._docs = {}

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def resolve(self, p):
        """기록된 경로를 지금 컴퓨터의 경로로. 다른 컴퓨터(Windows ↔ Mac)에서 만든 업무 폴더도 열리도록,
        적힌 자리에 없으면 같은 이름의 파일을 업무 폴더와 그 바깥 폴더에서 찾는다."""
        windows = bool(re.match(r'^[A-Za-z]:[\\/]|^\\\\', p))
        if os.path.isabs(p) and not windows:
            full = p
        elif windows:
            full = None
        else:
            full = os.path.normpath(os.path.join(self.dir, p.replace('\\', '/')))
        if full and os.path.exists(full):
            return full
        name = NFC(re.split(r'[\\/]', p)[-1])
        for d in (self.dir, os.path.dirname(self.dir), os.path.join(self.dir, '받은공문')):
            try:
                for f in os.listdir(d):
                    if NFC(f) == name:
                        return os.path.join(d, f)
            except OSError:
                pass
        return full or os.path.join(self.dir, name)

    def inbound(self, i=0):
        paths = self.meta.get('inbound') or []
        if not 0 <= i < len(paths):
            die('받은 공문 %d번이 없습니다 (task.json 의 inbound 에 %d개 있음).' % (i, len(paths)))
        p = self.resolve(paths[i])
        if p not in self._docs:
            if not os.path.exists(p):
                die('받은 공문을 찾지 못했습니다: %s' % p)
            low = p.lower()
            if low.endswith(('.docx', '.pptx')):
                from office import OfficeDoc, OfficeError
                try:
                    self._docs[p] = OfficeDoc(p)
                except OfficeError as e:
                    die('%s: %s' % (os.path.basename(p), e))
            elif low.endswith('.pdf'):
                from pdf import PdfDoc, PdfError
                try:
                    self._docs[p] = PdfDoc(p)
                except PdfError as e:
                    die('%s: %s' % (os.path.basename(p), e))
            else:
                self._docs[p] = OdtDoc(p) if low.endswith('.odt') else XlsxDoc(p) if low.endswith(('.xlsx', '.xls')) else H.Document(p)
        return self._docs[p]

    def school_path(self):
        p = self.meta.get('school')
        return self.resolve(p) if p else None

    def load_facts(self):
        sp = self.school_path()
        school = read_json(sp, {}) if sp else {}
        own = read_json(self.facts_path, {'facts': {}})
        values, meta = F.load_facts(school, own)
        fill_calcs(values, meta)
        school_keys = set((school.get('facts', school) or {}).keys()) - set((own.get('facts', own) or {}).keys())
        return values, meta, school_keys

    def source_of(self, spec):
        s = spec.get('source', 'inbound:0')
        m = re.fullmatch(r'inbound:(\d+)', s)
        if m:
            paths = self.meta.get('inbound') or []
            i = int(m.group(1))
            if i >= len(paths):
                die('source "%s": 받은 공문이 %d개뿐입니다.' % (s, len(paths)))
            return self.resolve(paths[i])
        return self.resolve(s)

    def op_files(self):
        return sorted(p for p in glob.glob(self.path('ops', '*.json')))

    def text_files(self):
        return sorted(glob.glob(self.path('text', '*.txt')))


# ------------------------------------------------------------------ init

READABLE = ('.hwpx', '.odt', '.xlsx', '.xls', '.pdf', '.docx', '.pptx')


def zip_name(info):
    """압축 파일 안 이름. 한국 윈도에서 묶은 압축은 이름이 cp949 라 그대로 읽으면 깨진다."""
    n = info.filename
    if not info.flag_bits & 0x800:
        try:
            n = n.encode('cp437').decode('cp949')
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return NFC(n)


def unzip_inbound(path, into):
    """받은 압축 파일을 into 아래에 풀고, 읽을 수 있는 파일(.hwp 포함) 경로를 낸다."""
    import zipfile
    got = []
    dest = os.path.join(into, re.sub(r'[\\/:*?"<>|]', ' ', NFC(os.path.splitext(os.path.basename(path))[0])).strip())
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        die('%s: 압축 파일을 풀지 못했습니다. 깨졌거나 zip 이 아닌 압축(알집 등)입니다. 풀어서 안의 파일을 주세요.' % os.path.basename(path))
    with z:
        for info in z.infolist():
            if info.is_dir():
                continue
            parts = [q for q in re.split(r'[\\/]', zip_name(info)) if q not in ('', '.', '..')]
            if not parts or parts[-1].startswith(('.', '~$')) or '__MACOSX' in parts:
                continue
            out = os.path.join(dest, *[re.sub(r'[:*?"<>|]', ' ', q) for q in parts])
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, 'wb') as dst:
                shutil.copyfileobj(src, dst)
            if out.lower().endswith(READABLE + ('.hwp',)):
                got.append(out)
            else:
                print('  압축 안에 있지만 읽지 못하는 파일:', os.path.relpath(out, into))
    print('압축 파일을 풀었습니다: %s (읽을 파일 %d개)' % (os.path.basename(path), len(got)))
    return sorted(got)


def cmd_init(a):
    inbound = [os.path.abspath(p) for p in a.inbound]
    for p in inbound:
        if not os.path.exists(p):
            die('받은 공문을 찾지 못했습니다: %s' % p)
        if not p.lower().endswith(READABLE + ('.hwp', '.zip')):
            die('%s: HWPX(붙임), ODT(본문), XLSX(엑셀), PDF·워드·파워포인트(읽기만) 파일만 읽을 수 있습니다. 예전 한글 파일(.hwp)과 zip 압축은 주면 바꾸거나 풀어서 씁니다.' % os.path.basename(p))
    d = a.dir
    if not d:
        stem = NFC(os.path.splitext(os.path.basename(inbound[0]))[0])
        stem = re.sub(r'^\([^)]*\([^)]*\)[^)]*\)\s*', '', stem)       # 문서번호 머리 떼기
        d = os.path.join(os.path.dirname(inbound[0]), '_대응_' + re.sub(r'[\\/:*?"<>|]', ' ', stem)[:40].strip())
    d = os.path.abspath(d)
    if os.path.exists(os.path.join(d, 'task.json')):
        die('이미 업무 폴더입니다: %s' % d)
    first = inbound[0]                       # 업무 이름은 처음 받은 파일(압축이면 압축 파일) 이름에서
    got = os.path.join(d, '받은공문')        # 바꾸거나 푼 파일은 업무 폴더 안에 둔다 (받은 파일 옆을 어지르지 않게)
    flat = []
    for p in inbound:
        flat.extend(unzip_inbound(p, got) if p.lower().endswith('.zip') else [p])
    inbound = []
    for p in flat:
        if p.lower().endswith('.hwp'):
            import hwp2hwpx, hwp5
            try:
                p = hwp2hwpx.ensure_hwpx(p, into=os.path.dirname(p) if p.startswith(got) else got)
            except hwp5.HwpError as e:
                if p.startswith(got):        # 압축 안의 파일 하나를 못 바꾸면 알리고 넘어간다
                    print('  %s: %s' % (os.path.basename(p), e))
                    continue
                die('%s: %s' % (os.path.basename(p), e))
        inbound.append(p)
    if not inbound:
        die('읽을 수 있는 파일이 없습니다.')
    school = a.school
    if not school:
        cur = os.path.dirname(inbound[0])
        for _ in range(5):
            cand = os.path.join(cur, SCHOOL_NAME)
            if os.path.exists(cand):
                school = cand
                break
            cur = os.path.dirname(cur)
    if school and not os.path.exists(school):
        write_json(os.path.abspath(school), SCHOOL_SKELETON)
        print('학교 정보 파일을 새로 만들었습니다 (값은 비어 있음):', os.path.abspath(school))
    for sub in ('ops', 'text', 'out', 'record'):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    title = a.title
    if not title:                   # 공문 파일 이름에서 문서번호 머리를 뗀 것
        title = NFC(os.path.splitext(os.path.basename(first))[0])
        title = re.sub(r'^\([^)]*\([^)]*\)[^)]*\)\s*', '', title)
        title = re.sub(r'^\[[^\]]*\]\s*|^(?:붙임|본문)\s*\d*\s*', '', title)[:40].strip() or NFC(os.path.basename(d))
    write_json(os.path.join(d, 'task.json'), {
        'title': title,
        'inbound': [os.path.relpath(p, d) if a.relative else p for p in inbound],
        'school': os.path.abspath(school) if school else None})
    write_json(os.path.join(d, 'facts.json'), {'facts': {}})
    print('업무 폴더:', d)
    print('학교 정보:', os.path.abspath(school) if school else '없음. --school 경로 를 주면 빈 파일을 만들어 연결합니다 (여러 업무가 함께 쓰는 파일)')


# ------------------------------------------------------------------ check

def node_text(node):
    if isinstance(node, OdtPara):
        return node.plain
    if isinstance(node, H.Para):
        t = node.shown()
        return t + ' ' + ' '.join(node_text(x) for x in node.tables + node.boxes)
    if isinstance(node, H.Table):
        return ' '.join(node_text(r) for r in ([node.caption] if node.caption is not None else []) + node.rows)
    if isinstance(node, H.Row):
        return ' '.join(c.shown() for c in node.cells)
    if isinstance(node, H.ParaHolder):
        return ' '.join(node_text(p) for p in node.paras)
    if isinstance(node, H.Section):
        return ' '.join(node_text(p) for p in node.paras)
    return ''


def quote_times(quote):
    """인용문에 적힌 시각들 (시, 분). 16:00, 16시, 16시 30분, 오후 4시 를 모두 읽는다."""
    got = {(int(h), int(m)) for h, m in F.TIME_RE.findall(quote)}
    for pm, h, m in re.findall(r'(오후\s*)?(?<!\d)(\d{1,2})\s*시(?!간|수|기|각)(?:\s*(\d{1,2})\s*분)?', quote):
        h = int(h) + (12 if pm and int(h) < 12 else 0)
        got.add((h, int(m or 0)))
    return got


def value_in_quote(value, quote):
    """인용한 원문에 값이 실제로 들어 있는지. 판단할 수 없으면 None."""
    if isinstance(value, (list, tuple)):
        rs = [value_in_quote(v, quote) for v in value]
        return None if any(r is None for r in rs) else all(rs)
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        found = set()
        for m in F.NUM_RE.findall(quote):
            if m.replace(',', '').lstrip('-').isdigit():
                found.add(int(m.replace(',', '')))
        # 2백만원, 200만원, 10,000천원, 3억 처럼 단위를 붙여 적은 수
        units = {'천': 10 ** 3, '만': 10 ** 4, '십만': 10 ** 5, '백만': 10 ** 6, '천만': 10 ** 7, '억': 10 ** 8}
        for num, unit in re.findall(r'(\d[\d,]*)\s*(천만|백만|십만|만|천|억)', quote):
            found.add(int(num.replace(',', '')) * units[unit])
        return value in found
    s = str(value)
    m = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?.*', s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        full = any((int(a), int(b), int(c)) == (y, mo, d) for a, b, c in F.DATE_RE.findall(quote))
        short = any((int(a), int(b)) == (mo, d) for a, b in F.MD_RE.findall(quote)) \
            or re.search(r'(?<![\d/])%d\s*/\s*%d(?![\d/])' % (mo, d), quote) is not None     # 4/19(월)
        korean = re.search(r'%d\s*월\s*%d\s*일' % (mo, d), quote) is not None
        yy = any((2000 + int(a), int(b), int(c)) == (y, mo, d)        # '26.11.20. 처럼 연도를 두 자리로 적은 경우
                 for a, b, c in re.findall(r"(?<!\d)['’‘`]?(\d{2})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})(?!\d)", quote))
        ok = full or short or korean or yy
        if ok and m.group(4):
            ok = (int(m.group(4)), int(m.group(5))) in quote_times(quote)
        return ok
    if re.fullmatch(r'\d{1,2}:\d{2}', s):
        return (int(s.split(':')[0]), int(s.split(':')[1])) in quote_times(quote)
    return True if H.squash(s) in H.squash(quote) else None      # 풀어 쓴 글은 자동으로 판단하지 않는다


CALCS = {'sum': '더하면', 'diff': '첫째에서 나머지를 빼면', 'product': '곱하면'}


def check_calc(k, v, src, values, meta):
    """계산한 값의 출처 {"calc": "sum"|"diff"|"product", "of": [사실 이름…]} 를 대조한다. 문제가 있으면 그 글을 돌려준다."""
    how, names = src.get('calc'), src.get('of') or []
    if how not in CALCS or not isinstance(names, list) or len(names) < 2:
        return '사실 "%s": 계산 출처는 {"calc": "sum", "of": ["사실1", "사실2"]} 꼴입니다 (calc 는 sum, diff, product 중 하나, of 는 두 개 이상).' % k
    missing = [n for n in names if n not in values]
    if missing:
        return '사실 "%s": 계산에 쓴 사실 %s 이 사실 파일에 없습니다.' % (k, ', '.join(missing))
    if any(n == k for n in names):
        return '사실 "%s": 자기 자신으로 계산할 수 없습니다.' % k
    nums = [values[n] for n in names]
    if any(x in (None, '') for x in nums):
        if v not in (None, ''):
            return '사실 "%s": 계산에 쓴 사실 가운데 값이 없는 것이 있는데 값이 적혀 있습니다 (%s).' % (
                k, ', '.join(n for n in names if values[n] in (None, '')))
        return None
    try:
        nums = [int(str(x).replace(',', '')) for x in nums]
    except ValueError:
        return '사실 "%s": 계산에 쓴 사실의 값이 수가 아닙니다.' % k
    want = sum(nums) if how == 'sum' else (nums[0] - sum(nums[1:]) if how == 'diff' else __import__('functools').reduce(lambda a, b: a * b, nums))
    try:
        got = int(str(v).replace(',', '')) if v not in (None, '') else None
    except ValueError:
        got = None
    if got != want:
        return '사실 "%s": %s 을(를) %s %s 인데 값이 %s 입니다 (값을 비워 두면 계산해 넣습니다).' % (
            k, ', '.join(names), CALCS[how], format(want, ','), format(got, ',') if got is not None else show(v))
    return None


def fill_calcs(values, meta):
    """값을 비워 둔 계산 사실을 채운다 (사실끼리 이어진 계산도 차례로)."""
    for _ in range(5):
        changed = False
        for k, m in meta.items():
            src = (m or {}).get('source')
            if isinstance(src, dict) and 'calc' in src and values.get(k) in (None, ''):
                names = src.get('of') or []
                try:
                    nums = [int(str(values[n]).replace(',', '')) for n in names]
                except (KeyError, ValueError, TypeError):
                    continue
                how = src.get('calc')
                values[k] = sum(nums) if how == 'sum' else (nums[0] - sum(nums[1:]) if how == 'diff' else __import__('functools').reduce(lambda a, b: a * b, nums))
                changed = True
        if not changed:
            break
    return values


NOT_IN_PERIOD = re.compile(r'작성|제출|기한|마감|접수|시행|공문|회신|오늘|신청일|생년|생일')


def period_notes(values, meta):
    """사용자가 정한 날짜가 공문의 기간(운영 기간 등) 밖이면 알린다.
    사실에 "within": "기간 사실 이름" 이 있으면 그 기간과, 없으면 공문에서 읽은 기간 모두와 견준다
    (작성일·제출일·기한처럼 기간 밖이 당연한 날짜는 이름으로 거른다)."""
    import datetime
    def day(v):
        try:
            return datetime.date.fromisoformat(str(v)[:10])
        except ValueError:
            return None
    periods = {}
    for k, v in values.items():
        src = (meta.get(k) or {}).get('source')
        if isinstance(v, list) and len(v) == 2 and isinstance(src, dict) and day(v[0]) and day(v[1]):
            periods[k] = (day(v[0]), day(v[1]))
    out = []
    for k, v in sorted(values.items()):
        m = meta.get(k) or {}
        want = m.get('within')
        if m.get('kind') == 'deadline' or k in periods:
            continue
        dates = [day(x) for x in (v if isinstance(v, list) else [v])] if isinstance(v, (str, list)) else []
        dates = [x for x in dates if x]
        if not dates:
            continue
        if want:
            if want not in periods:
                out.append('사실 "%s": "within" 의 "%s" 는 공문에서 읽은 기간 사실이 아닙니다.' % (k, want))
                continue
            cand = {want: periods[want]}
        elif m.get('source') == 'user' and periods and not NOT_IN_PERIOD.search(k):
            cand = periods
        else:
            continue
        for x in dates:
            if not any(a <= x <= b for a, b in cand.values()):
                names = ', '.join('%s(%s ~ %s)' % (n, F.f_dateday(a.isoformat()), F.f_dateday(b.isoformat())) for n, (a, b) in cand.items())
                out.append('날짜 "%s": %s 이 공문의 %s 밖입니다. 맞는지 사용자에게 확인한다.' % (k, F.f_dateday(x.isoformat()), names))
    return out


def check(task):
    problems, notes = [], []
    values, meta, school_keys = task.load_facts()
    cited, loose = 0, []
    for k in sorted(values):
        m, v = meta.get(k) or {}, values[k]
        if k in school_keys:
            continue
        src = m.get('source')
        if src in (None, ''):
            if v not in (None, ''):
                notes.append('사실 "%s": 출처가 없습니다. 사용자가 준 값이면 "source": "user" 로 적으세요.' % k)
            continue
        if isinstance(src, str):
            orig = m.get('original')
            if isinstance(orig, dict) and orig.get('value') not in (None, '', v):
                notes.append('사실 "%s": 공문에는 %s 인데 사용자가 한글에서 %s 로 고쳤습니다 (의도한 것인지 확인).' % (k, show(orig.get('value')), show(v)))
            continue                    # "user" 등: 문서에서 온 값이 아님
        if 'calc' in src:
            msg = check_calc(k, v, src, values, meta)
            if msg:
                problems.append(msg)
            else:
                cited += 1
            continue
        quote, at = src.get('quote', ''), src.get('at')
        if not at or not quote:
            problems.append('사실 "%s": source 에 at 과 quote 가 모두 있어야 합니다 (여러 사실을 더하거나 뺀 값이면 {"calc": "sum", "of": [사실 이름…]}).' % k)
            continue
        try:
            node = task.inbound(int(src.get('doc', 0))).find(at)
        except (H.EditError, ValueError) as e:
            problems.append('사실 "%s": 출처 주소를 찾지 못했습니다 (%s)' % (k, e))
            continue
        actual = node_text(node)
        if H.squash(quote.replace('⏎', '')) not in H.squash(actual):
            shown = norm(actual)
            problems.append('사실 "%s": 공문의 %s 에 인용한 글 "%s" 이 없습니다. 그 자리의 글자: "%s"'
                            % (k, at, quote, shown if len(shown) <= 120 else shown[:120] + '…'))
            continue
        cited += 1
        inside = value_in_quote(v, quote)
        if inside is False:
            problems.append('사실 "%s": 값 %s 이 인용한 글 "%s" 에 들어 있지 않습니다.' % (k, json.dumps(v, ensure_ascii=False), quote))
        elif inside is None and v not in (None, ''):
            loose.append(k)
    import datetime
    today = datetime.date.today()
    for k in sorted(values):
        if (meta.get(k) or {}).get('kind') == 'deadline' and isinstance(values[k], str):
            try:
                d = datetime.date.fromisoformat(values[k][:10])
            except ValueError:
                continue
            left = (d - today).days
            if left < 0 and (meta.get(k) or {}).get('late_ok'):
                notes.append('기한 "%s": %s 은 지났습니다 (사용자가 늦게 내도 된다고 함. 다시 묻지 않는다).' % (k, F.f_dateday(values[k])))
            elif left < 0:
                notes.append('기한 "%s": %s 은 이미 %d일 지났습니다. 늦게 내도 되는지 사용자에게 한 번 묻고, 된다고 하면 이 사실에 "late_ok": true 를 적는다.'
                             % (k, F.f_dateday(values[k]), -left))
            else:
                notes.append('기한 "%s": %s 까지 %d일 남았습니다.' % (k, F.f_dateday(values[k]), left))
    notes += period_notes(values, meta)
    if loose:
        notes.append('풀어 쓴 값이라 인용문과 자동으로 맞춰 보지 못한 사실 %d개 (뜻이 맞는지 직접 확인): %s' % (len(loose), ', '.join(loose)))
    # 받은 공문 자체의 검산
    read = not any(isinstance(v, list) and len(v) == 2 and isinstance((meta.get(k) or {}).get('source'), dict) for k, v in values.items())
    held = []                           # 기간을 사실로 적지 않았어도 공문의 글에서 찾아 견준다
    for i in range(len(task.meta.get('inbound') or [])):
        doc = task.inbound(i)
        if read:
            held += F.held_periods('\n'.join(p.text() for p in (doc.paras if isinstance(doc, (OdtDoc, XlsxDoc)) else all_paras(doc))))
        for p in (doc.paras if isinstance(doc, (OdtDoc, XlsxDoc)) else all_paras(doc)):
            for msg in F.verify_text(p.text()):
                notes.append('받은 공문 %d번 %s: %s' % (i, p.addr, msg))
    mine = [(k, F.f_dateday(str(x)[:10])) for k, v in sorted(values.items()) if (meta.get(k) or {}).get('source') == 'user' and (meta.get(k) or {}).get('kind') != 'deadline'
            for x in (v if isinstance(v, list) else [v]) if re.match(r'\d{4}-\d{2}-\d{2}', str(x))]
    notes += ['날짜 ' + x + ' 맞는지 사용자에게 확인한다.' for x in F.outside(mine, held)]
    return problems, notes, cited


def cmd_check(a):
    task = Task(a.dir)
    problems, notes, cited = check(task)
    for p in problems:
        print('문제  ' + p)
    for n in notes:
        print('확인  ' + n)
    print('출처 대조 통과 %d건, 문제 %d건, 확인 %d건' % (cited, len(problems), len(notes)))
    sys.exit(1 if problems else 0)


# ------------------------------------------------------------------ build

def literal_numbers(tpl_text):
    """사실에서 오지 않고 직접 적힌 숫자."""
    lit = F.MARK.sub(' ', tpl_text)
    # 날짜·시각·금액·인원처럼 사실로 옮길 만한 것만: 단위가 붙었거나, 쉼표·점·쌍점이 들었거나, 네 자리 이상
    out = []
    for m in re.finditer(r'\d[\d,.:]*\d|\d', lit):
        n = m.group(0)
        tail = lit[m.end():m.end() + 3]
        if re.search(r'[,.:]', n) or len(n) >= 4 or re.match(r'\s*(?:원|천원|만원|명|년|월|일|시|분|개|회|교|학급|%|박)', tail):
            out.append(n)
    return out


def tpl_of(text):
    return text if F.MARK.search(text) else None


def make_record(task, name, source, out, values, used, tdoc):
    out_doc = H.Document(out)
    po, pt = all_paras(out_doc), all_paras(tdoc)
    if len(po) != len(pt):
        die('내부 오류: %s 의 문단 수가 맞지 않습니다 (%d / %d).' % (name, len(po), len(pt)))
    paras = []
    for o, t in zip(po, pt):
        tp = tpl_of(t.text())
        if tp:
            rec = {'a': o.addr, 't': o.text(), 'tpl': tp}       # 사실에 묶인 문단은 되읽어야 하므로 글자를 둔다
        else:
            rec = rec_item(o.addr, o.text())
        paras.append(rec)
    write_json(task.path('record', name + '.json'), {
        'name': name, 'source': source, 'out': os.path.relpath(out, task.dir), 'sha': sha(out),
        'facts': {k: values.get(k) for k in sorted(used)}, 'paras': paras})
    return out_doc


def build_texts(task, values, meta, report):
    for tf in task.text_files():
        name = os.path.splitext(os.path.basename(tf))[0]
        with open(tf, encoding='utf-8') as f:
            src = f.read()
        fx = F.Facts(values, meta)
        try:
            body = fx.resolve(src)
            marked = F.Facts(values, meta, mark=True).resolve(src)
        except F.FactError as e:
            die('text/%s.txt: %s' % (name, e))
        out = task.path('out', name + '.txt')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(body)
        report['outputs'].append(os.path.relpath(out, task.dir))
        report['unfilled'] |= set(fx.unfilled)
        report['used'] |= fx.used
        for ln, line in enumerate(marked.split('\n'), 1):
            lit = F.MARK.sub('', line)
            for rx, msg in RAW:
                m = rx.search(lit)
                if m:
                    d = re.fullmatch(r'(\d{4})\s*[.-]\s*(\d{1,2})\s*[.-]\s*(\d{1,2})\.?', m.group(0))
                    fix = ' → %d. %d. %d.' % tuple(int(x) for x in d.groups()) if d else ''
                    report['notes'].append('text/%s.txt %d줄: "%s"%s 표기를 확인하세요 (%s 공문의 글자를 그대로 옮긴 것이면 두어도 됩니다)'
                                           % (name, ln, m.group(0), fix, msg.split('.')[0] + '.'))
            nums = [n for n in literal_numbers(line) if len(n.replace(',', '')) >= 2]
            if nums:
                report['literal'].append('text/%s.txt %d줄: %s' % (name, ln, ', '.join(nums)))
        for msg in F.verify_text(body):
            report['problems'].append('out/%s.txt: %s' % (name, msg))
        import gonmun
        if gonmun.is_letter(name, body):
            probs, notes = gonmun.check(body)
            report['problems'] += ['out/%s.txt %s (공문 작성 규칙)' % (name, m) for m in probs]
            report['notes'] += ['out/%s.txt %s' % (name, m) for m in notes]


def build_xlsx(task, name, spec, source, values, meta, report):
    """엑셀 서식의 칸을 채운다. set 과 at(칸 주소), text 만 쓴다. 되받기 대상은 아니다."""
    out = task.path('out', name + '.xlsx')
    fx = F.Facts(values, meta)
    try:
        x = Xlsx(source)
        try:
            _, blanked, bad = xlsx_fill(x, spec.get('ops'), fx.resolve, values)
        except XlsxError as e:
            die('ops/%s.json %s' % (name, e))
        for where, val, why in bad:
            report['problems'].append('out/%s.xlsx %s: "%s" 는 양식의 입력 규칙에 맞지 않습니다 (%s).' % (name, where, val, why))
        if blanked:
            report['notes'].append('out/%s.xlsx: 값을 모르는 숫자 칸 %d곳은 ○○ 대신 비워 두었습니다 (수식이 셈하는 칸): %s'
                                   % (name, len(blanked), ', '.join(blanked[:15])))
        x.save(out)
    except (XlsxError, F.FactError, KeyError) as e:
        die('ops/%s.json: %s' % (name, e))
    report['outputs'].append(os.path.relpath(out, task.dir))
    report['unfilled'] |= set(fx.unfilled)
    report['doc_unfilled'] |= set(fx.unfilled)
    report['used'] |= fx.used
    report['notes'].append('out/%s.xlsx: 엑셀 결과물은 값이 바뀌면 build --force 로 다시 만듭니다 (sync 가 고쳐 주지 않음). 엑셀에서 열어 서식이 그대로인지 확인하세요.' % name)


# 손대지 않은 원본 글자 가운데 눈여겨볼 것
STALE_NUM = re.compile(r'\d{2,}|\d\s*(?:월|일|년|명|원|회|차|교|개|시|분)|[\w.]+@[\w.]+')
GUIDE = re.compile(r'예시|예\)|예:|\(예|기재|기입|작성\s*요령|작성\s*가능|유의|삭제|00|○○|이내|※')


PAGE_LIMIT = re.compile(r'\d+\s*(?:쪽|매|페이지)\s*(?:\([^)]{0,12}\)\s*)?(?:이내|초과\s*금지|를?\s*넘지\s*않)')


def page_limits(source, ops):
    """양식(남긴 범위 안)에 적힌 분량 제한 글귀. 남기기(keep)가 있으면 그 범위의 것만 본다."""
    if not str(source).lower().endswith('.hwpx'):
        return []
    try:
        doc = H.Document(source)
    except Exception:
        return []
    spans = [(o.get('from'), o.get('to')) for o in ops if o.get('op') == 'keep' and o.get('from')]
    def num(addr):
        m = re.match(r'p(\d+)', str(addr or ''))
        return int(m.group(1)) if m else None
    found = []
    for sec in doc.sections:
        for p in sec.paras:
            i = num(p.addr)
            if spans and not any(num(f) is not None and i is not None and num(f) <= i <= (num(t) if num(t) is not None else num(f)) for f, t in spans):
                continue
            for q in H.walk_paras(p):
                found += [m.group(0) for m in PAGE_LIMIT.finditer(q.text())]
    return sorted(set(found))


def cmd_build(a):
    task = Task(a.dir)
    problems, notes, cited = check(task)
    if problems and not a.force:
        for p in problems:
            print('문제  ' + p)
        die('사실에 문제가 있어 만들지 않았습니다. 고친 뒤 다시 실행하세요 (--force 로 무시).')
    values, meta, school_keys = task.load_facts()
    report = {'outputs': [], 'unfilled': set(), 'used': set(), 'problems': [], 'literal': [], 'stale': [], 'notes': [], 'guide': [], 'doc_unfilled': set(), 'moved': {}}
    for of in task.op_files():
        name = os.path.splitext(os.path.basename(of))[0]
        spec = read_json(of)
        source = task.source_of(spec)
        if source.lower().endswith('.xlsx'):
            build_xlsx(task, name, spec, source, values, meta, report)
            continue
        out = task.path('out', name + '.hwpx')
        rec_path = task.path('record', name + '.json')
        if os.path.exists(out) and os.path.exists(rec_path) and not a.force:
            old_rec = read_json(rec_path)
            if old_rec.get('hand'):
                die('out/%s.hwpx 는 사용자가 한글에서 고친 내용이 들어 있는 파일입니다 (sync 로 반영됨). 다시 만들면 그 내용이 사라집니다.\n'
                    '값만 바꾸려면 facts.json 을 고치고 sync --apply 를 쓰고, 고친 내용을 버리고 새로 만들려면 build --force 를 쓰세요.' % name)
            if sha(out) != old_rec.get('sha'):
                die('out/%s.hwpx 는 만든 뒤에 고쳐진 파일입니다. 다시 만들면 고친 내용이 사라집니다.\n'
                    '고친 내용을 살리려면 sync 를 쓰고, 버리고 새로 만들려면 build --force 를 쓰세요.' % name)
        try:
            fx = F.Facts(values, meta)
            keep = spec.get('keep_header', True)
            ops = list(spec.get('ops') or [])
            doc, ed = apply_ops(source, ops, fx, keep, base_dir=task.dir)
            fix, order = (None, None) if spec.get('keep_order') else T.name_order_check(
                doc, [plain_text(task.resolve(p)) for p in task.meta.get('inbound') or []], ops)
            if fix:
                tdoc, _ = apply_ops(source, ops, F.Facts(values, meta, mark=True), keep, base_dir=task.dir)
                if '⟦' in node_text(tdoc.owner.get(id(tdoc.find(fix['from'])))):
                    order = ('%s 표의 이름이 사실 값({{…}})이라 자동으로 정렬하지 않았습니다. 이름을 가나다순으로 적거나 sort 명령을 더한다. %s'
                             % (fix['from'].rsplit('.', 1)[0], order))
                    fix = None
                else:
                    ops.append(fix)
                    fx = F.Facts(values, meta)
                    doc, ed = apply_ops(source, ops, fx, keep, base_dir=task.dir)
            doc.save(out)
            finish_objects(ed, ops, out)
            tdoc, _ = apply_ops(source, ops, F.Facts(values, meta, mark=True), keep, base_dir=task.dir)
            for sec in tdoc.sections:               # 저장할 때와 같은 정리(구역 설정·머리말 옮기기)를 거치게 한다
                if not sec.deleted:
                    sec.xml()
        except (H.EditError, F.FactError) as e:
            die('ops/%s.json: %s' % (name, e))
        out_doc = make_record(task, name, os.path.relpath(source, task.dir), out, values, fx.used, tdoc)
        many = H.many_forms_note(doc, spec.get('ops'))
        if many:
            report['notes'].append('out/%s.hwpx: %s' % (name, many))
        if order:
            report['notes'].append('out/%s.hwpx: %s' % (name, order))
        moved = [w.split(' (')[0] for sec in doc.sections for w in getattr(sec, 'moved', [])]
        if moved:
            report['notes'].append('out/%s.hwpx: 지운 문단에 있던 %s 을(를) 남은 첫 문단으로 옮겼습니다. 따라오지 않게 하려면 명령 파일에 "keep_header": false 를 적으세요.'
                                   % (name, ', '.join(sorted(set(moved)))))
        limits = page_limits(source, spec.get('ops') or [])
        try:
            est = layout.estimate(H.Document(out))
        except Exception:
            est = []
        pages = sum(e['pages'] for e in est)
        gaps = ['%s 앞 쪽의 %d%%' % (g, round(r * 100)) for e in est for g, r in e['gaps'] if r >= 0.25]
        if est:
            line = 'out/%s.hwpx: 분량 어림 약 %d쪽, 표지가 있으면 표지 포함 (글자 크기·너비로 셈한 근사치)' % (name, pages)
            if gaps:
                line += '. 표가 통째로 다음 쪽으로 넘어가 비는 곳: ' + ', '.join(gaps) + ' (표 칸 글을 줄이거나 표 앞 글을 줄이면 당겨진다)'
            alone = [a for e in est for a in e.get('alone', [])]
            if alone:
                line += '. 쪽 끝에 홀로 남는 제목: %s (앞 글을 줄이거나, keep 의 with_next 로 제목을 다음 내용과 묶기)' % ', '.join(alone)
            if limits:
                want = [int(re.match(r'\d+', x).group(0)) + (1 if '표지' in x else 0) for x in limits]
                line += '. 양식의 분량 제한: %s' % ', '.join('"%s"' % x for x in limits)
                if pages > min(want):
                    line += ' → 약 %d쪽 넘습니다. 줄여야 합니다' % (pages - min(want))
            report['notes'].append(line)
        report['outputs'].append(os.path.relpath(out, task.dir))
        report['unfilled'] |= set(fx.unfilled)
        report['doc_unfilled'] |= set(fx.unfilled)
        report['used'] |= fx.used
        report['problems'] += ['out/%s.hwpx: %s' % (name, p) for p in lint_hwpx(out)]
        found = form.scan(out_doc)
        left = ['%s(%s)' % (b['at'], (b['left'] or b['up'])[:14]) for b in found['blanks']
                if b['kind'] != '예시 값' and not re.fullmatch(r'[○\s]*○○[○\s]*원?', b['text'])]   # ○○ 는 위의 "값을 모름"에 이미 나온다
        samples = ['%s(%s: %s)' % (b['at'], (b['left'] or b['up'])[:14], b['text'][:20]) for b in found['blanks']
                   if b['kind'] == '예시 값' and '○○' not in b['text']]
        if samples:
            report['notes'].append('out/%s.hwpx: 양식의 예시 값이 그대로 남은 칸 %d개 (채우거나 지울 것): %s'
                                   % (name, len(samples), ', '.join(samples[:8]) + (' …' if len(samples) > 8 else '')))
        if left:
            shown = left if getattr(a, 'all', False) else left[:8]
            report['notes'].append('out/%s.hwpx: 아직 비어 있는 칸 %d개 (채울 칸인지 확인): %s%s'
                                   % (name, len(left), ', '.join(shown), '' if len(shown) == len(left) else ' … (--all 로 전부, 또는 read_hwpx.py --form)'))
        unchecked = [c['at'] for c in found['checks'] if len(c['options']) >= 2 and not any(on for _, on in c['options'])]
        if unchecked:
            report['notes'].append('out/%s.hwpx: 아무것도 표시하지 않은 선택 칸 %d곳 (check 명령으로 표시): %s'
                                   % (name, len(unchecked), ', '.join(unchecked[:8])))
        if 'BinData/' in ''.join(out_doc.files) and any(o.get('op') in ('keep', 'delete') for o in spec.get('ops') or []):
            pics = sum(n.startswith('BinData/') for n in out_doc.files)
            report['notes'].append('out/%s.hwpx: 그림 %d개가 남아 있습니다. 원본의 도장·서명·스캔 그림이 딸려 오지 않았는지 한글에서 확인하세요.' % (name, pics))
        for bad in form.sums(out_doc):
            report.setdefault('sums', []).append('out/%s.hwpx %s' % (name, bad['at']))
            report['notes'].append('out/%s.hwpx %s: %s 입니다 (표 짜임에 따라 틀린 경고일 수 있음).' % (name, bad['at'], bad['msg']))
        for p in all_paras(tdoc):
            if p.touched:
                nums = [n for n in literal_numbers(p.text()) if len(n.replace(',', '')) >= 2]
                if nums:
                    report['literal'].append('ops/%s.json → %s: %s' % (name, p.addr, ', '.join(nums)))
        for p in all_paras(doc):
            for msg in F.verify_text(p.text()):
                report['problems'].append('out/%s.hwpx %s: %s' % (name, p.addr, msg))
        # 손대지 않은 글자를 결과 파일의 주소로 보여 준다
        for mem, outp in zip(all_paras(doc), all_paras(out_doc)):
            t = mem.text()
            if mem.touched or not H.WORD.search(t):
                continue
            if STALE_NUM.search(t):
                report['stale'].append((name, outp.addr, t))
            elif GUIDE.search(t):
                report['guide'].append((name, outp.addr, t))
    build_texts(task, values, meta, report)
    print(json.dumps({
        'outputs': report['outputs'],
        'unfilled': sorted(report['unfilled']),
        'unused_facts': sorted(k for k in values if k not in report['used'] and k not in school_keys),
        'sum_mismatch': report.get('sums', []),
    }, ensure_ascii=False, indent=1))
    for p in report['problems']:
        print('문제  ' + p)
    for n in notes:
        print('확인  ' + n)
    if report['literal']:
        print('\n사실에서 오지 않고 직접 적은 숫자 (맞는지 확인하고, 날짜·금액·인원이면 사실로 옮기세요):')
        for line in report['literal']:
            print('  ' + line)
    school_used = sorted(k for k in report['used'] if k in school_keys and values.get(k) not in (None, ''))
    if school_used:
        print('\n학교 정보에서 온 값 (맞는지 확인):')
        for k in school_used:
            print('  %s = %s' % (k, show(values[k])))
    for n in report['notes']:
        print('확인  ' + n)
    for title, items in (('손대지 않은 원본 글자 중 날짜·수가 든 곳 (이전 문서의 정보가 아닌지 확인)', report['stale']),
                         ('손대지 않은 원본 글자 중 안내·예시 문구로 보이는 곳 (제출 전에 지울 것인지 확인)', report['guide'])):
        if items:
            print('\n%s: %d곳. 주소는 결과 파일 기준' % (title, len(items)))
            limit = len(items) if a.all else 15
            for name, ad, t in items[:limit]:
                t = hide(t.replace('\n', '⏎'))
                print('  %s %-20s "%s"' % (name, ad, t if len(t) <= 56 else t[:56] + '…'))
            if len(items) > limit:
                print('  … 외 %d곳 (전부 보려면 build 에 --all)' % (len(items) - limit))
    sys.exit(1 if report['problems'] else 0)


# ------------------------------------------------------------------ sync

def align(old, new):
    """옛 글자 목록의 각 항목이 새 목록의 몇 번째인지 (없으면 None). 추가된 새 항목의 번호 목록도 돌려준다."""
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    mapping, added = [None] * len(old), []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            for k in range(i2 - i1):
                mapping[i1 + k] = j1 + k
        elif tag == 'replace':
            if i2 - i1 == j2 - j1:
                for k in range(i2 - i1):
                    mapping[i1 + k] = j1 + k
            else:
                j = j1
                for i in range(i1, i2):
                    best, bj = 0.0, None
                    for jj in range(j, j2):
                        r = difflib.SequenceMatcher(None, old[i], new[jj]).ratio()
                        if r > best:
                            best, bj = r, jj
                    if bj is not None and best >= 0.5:
                        mapping[i] = bj
                        added += list(range(j, bj))
                        j = bj + 1
                added += list(range(j, j2))
        elif tag == 'insert':
            added += list(range(j1, j2))
    return mapping, added


DAY = r'\([월화수목금토일](?:요일)?\)'
PIECE = {
    'date': r'\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.',
    'dateday': r'\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.\s*' + DAY,
    'md': r'\d{1,2}\.\s*\d{1,2}\.\s*' + DAY,
    'time': r'\d{1,2}:\d{2}',
    'longdate': r'\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일',
    'longday': r'\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일\s*' + DAY,
    'longdayfull': r'\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일\s*' + DAY,
    'kmd': r'\d{1,2}\s*월\s*\d{1,2}\s*일\s*' + DAY,
    'cheonwon': r'-?\d[\d,]*천원',
    'datetime': r'\d{4}\.\s*\d{1,2}\.\s*\d{1,2}\.\s*' + DAY + r'\s*\d{1,2}:\d{2}',
    'num': r'-?\d[\d,]*',
    'won': r'-?\d[\d,]*원',
    'money': r'금\s*\d[\d,]*원\s*\(금[^)]*원\)',
}


def piece_pattern(fmt, base):
    """값 하나가 문서에 적히는 모양의 정규식. 모양을 알 수 없으면 None (아무 글자나)."""
    one = base[0] if isinstance(base, (list, tuple)) and base else base
    kind = fmt
    if kind is None:
        if isinstance(one, bool):
            kind = None
        elif isinstance(one, int):
            kind = 'num'
        elif isinstance(one, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}', one):
            kind = 'dateday'
        elif isinstance(one, str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?', one):
            kind = 'datetime'
    pat = PIECE.get(kind)
    if pat is None:
        return None
    if isinstance(base, (list, tuple)) and len(base) > 1:
        pat = r'\s*~\s*'.join([pat] * len(base))
    pre, post = F.EMPTY_WRAP.get(kind, ('', ''))
    empty = '(?:%s)?%s(?:%s)?' % (re.escape(pre), re.escape(F.EMPTY), re.escape(post)) if pre or post else re.escape(F.EMPTY)
    return '(?:%s|%s|%s)' % (empty, re.escape(F.HAND), pat)


def tpl_regex(tpl, base=None, loose=False):
    """틀에서 값 자리를 찾아내는 정규식과 (이름, 형식) 목록. loose 면 값의 모양을 따지지 않는다."""
    base = base or {}
    parts = F.MARK.split(tpl)      # 글자, 이름, 형식, 글자, 이름, 형식, 글자
    rx, refs = '', []
    for i in range(0, len(parts), 3):
        lit = parts[i]
        if i == 0:
            lit = lit.lstrip()
        if i == len(parts) - 1:
            lit = lit.rstrip()
        rx += re.sub(r'(\\\s)+', lambda m: r'\s*', re.escape(lit))
        if i + 2 < len(parts):
            key, fmt = parts[i + 1], parts[i + 2] or None
            pat = None if loose else piece_pattern(fmt, base.get(key))
            rx += '(%s)' % (pat or '.+?')
            refs.append((key, fmt))
    return re.compile(r'^\s*' + rx + r'\s*$', re.S), refs


def match_tpl(tpl, text, base):
    """(값 글자 목록, (이름, 형식) 목록) 또는 (None, 목록)."""
    rx, refs = tpl_regex(tpl, base)
    m = rx.match(text)
    if not m and len(refs) == 1:
        m = tpl_regex(tpl, base, loose=True)[0].match(text)   # 값이 하나뿐이면 모양이 달라도 읽어 본다
    return ([m.group(g + 1) for g in range(len(refs))] if m else None), refs


def same(a, b):
    return json.dumps(a, ensure_ascii=False, sort_keys=True) == json.dumps(b, ensure_ascii=False, sort_keys=True)


def show(v):
    return json.dumps(v, ensure_ascii=False)


def cmd_sync(a):
    task = Task(a.dir)
    values, meta, school_keys = task.load_facts()
    recs = []
    for rp in sorted(glob.glob(task.path('record', '*.json'))):
        rec = read_json(rp)
        out = task.path(rec['out'])
        if not os.path.exists(out):
            print('확인  %s 가 없습니다. 건너뜁니다.' % rec['out'])
            continue
        doc = H.Document(out)
        paras = all_paras(doc)
        mapping, added = align([rec_key(p) for p in rec['paras']], [cur_key(p.text()) for p in paras])
        recs.append({'rec': rec, 'path': rp, 'out': out, 'doc': doc, 'paras': paras, 'map': mapping, 'added': added,
                     'changed': sha(out) != rec.get('sha')})
    if not recs:
        die('기록이 없습니다. 먼저 build 로 결과물을 만드세요.')

    # 1. 파일에 적힌 값 읽기
    file_vals, pieces, warns, manual = {}, {}, [], []
    day_doubt = []
    for r in recs:
        name = r['rec']['name']
        for i, old in enumerate(r['rec']['paras']):
            j = r['map'][i]
            if 'tpl' not in old:
                was = old.get('t', '(개인정보로 보여 기록하지 않은 글자)')
                if j is None:
                    if 'h' in old or H.WORD.search(was):
                        manual.append('%s: 지워짐  "%s"' % (name, was[:60]))
                elif cur_key(r['paras'][j].text()) != rec_key(old):
                    manual.append('%s %s: "%s" → "%s"' % (name, r['paras'][j].addr, was[:40], hide(r['paras'][j].text())[:40]))
                continue
            if j is None:
                warns.append('%s: 사실에 묶인 문단을 찾지 못했습니다 (지워졌거나 많이 바뀜): "%s"' % (name, old['t'][:50]))
                continue
            cur = r['paras'][j].text()
            got_all, refs = match_tpl(old['tpl'], cur, r['rec']['facts'])
            if got_all is None:
                warns.append('%s %s: 사실에 묶인 문단인데 값을 읽지 못했습니다 (고정 글자가 바뀌었거나 값의 표기가 규칙과 다름). 이 문단은 건드리지 않습니다: "%s"'
                             % (name, r['paras'][j].addr, cur[:50]))
                continue
            pieces[(id(r), i)] = got_all
            if cur == old['t']:
                continue
            for (key, fmt), got in zip(refs, pieces[(id(r), i)]):
                base = r['rec']['facts'].get(key)
                if F.EMPTY in got or got.strip() == F.HAND or fmt == 'dday':
                    continue
                try:
                    v, w = F.unformat(got, fmt, base)
                except F.FactError as e:
                    warns.append('%s %s: "%s" 의 값을 읽지 못했습니다 (%s)' % (name, r['paras'][j].addr, key, e))
                    continue
                if w:
                    warns.append('%s %s: %s' % (name, r['paras'][j].addr, w))
                    day_doubt.append('%s %s: %s' % (name, r['paras'][j].addr, w))
                if not same(v, base):
                    file_vals.setdefault(key, []).append((v, name, r['paras'][j].addr))
        for j in r['added']:
            t = r['paras'][j].text()
            if H.WORD.search(t):
                manual.append('%s %s: 추가됨  "%s"' % (name, r['paras'][j].addr, hide(t)[:60]))

    # 2. 되받을 값 정하기 (기록 당시 값 / 파일의 값 / 사실 파일의 값)
    pulls, conflicts = {}, []
    for key, found in file_vals.items():
        distinct = []
        for v, _, _ in found:
            if not any(same(v, d) for d in distinct):
                distinct.append(v)
        where = ', '.join('%s %s' % (n, ad) for _, n, ad in found)
        if len(distinct) > 1:
            conflicts.append('사실 "%s": 결과물마다 다른 값으로 고쳐졌습니다 (%s): %s' % (key, where, ', '.join(show(d) for d in distinct)))
            continue
        base = next(r['rec']['facts'].get(key) for r in recs if key in r['rec']['facts'])
        if key in school_keys and base not in (None, ''):
            if a.prefer != 'file':
                warns.append('사실 "%s" 은 학교 정보의 값(%s)입니다. 문서에서 %s 로 고쳐졌지만 학교 정보 파일은 바꾸지 않습니다. 학교 정보를 바꾸려면 --prefer file 을 붙이세요.'
                             % (key, show(base), show(distinct[0])))
                continue
        if not same(values.get(key), base) and not same(values.get(key), distinct[0]):
            if a.prefer == 'file':
                pulls[key] = (base, distinct[0], where)
            elif a.prefer == 'facts':
                pass
            else:
                conflicts.append('사실 "%s": 문서에서는 %s, 사실 파일에서는 %s 로 각각 바뀌었습니다 (%s). --prefer file 또는 --prefer facts 로 정하세요.'
                                 % (key, show(distinct[0]), show(values.get(key)), where))
        elif not same(values.get(key), distinct[0]):
            pulls[key] = (base, distinct[0], where)

    print('== 한글에서 고친 값 (사실로 되받을 것)')
    for key, (base, new, where) in pulls.items():
        print('  %s: %s → %s   (%s)' % (key, show(base), show(new), where))
    if not pulls:
        print('  없음')
    for c in conflicts:
        print('충돌  ' + c)
    for w in warns:
        print('확인  ' + w)
    if manual:
        print('\n== 사실과 무관하게 손으로 고친 곳 (%d곳, 그대로 유지됩니다)' % len(manual))
        for m in manual[:40]:
            print('  ' + m)
        if len(manual) > 40:
            print('  … 외 %d곳' % (len(manual) - 40))

    # 3. 배치와 검산
    print('\n== 배치 (한글이 저장한 줄 배치 기록 기준, 쪽수는 근사치)')
    for r in recs:
        res = layout.analyze(r['doc'])
        total = len(r['paras'])
        unknown = sum('<hp:linesegarray' not in p.own() for p in r['paras'])
        if unknown:
            print('  %s: 아직 알 수 없음 (문단 %d개 중 %d개에 배치 기록이 없음. 한글에서 열고 저장한 뒤 다시 실행하세요)'
                  % (r['rec']['out'], total, unknown))
        else:
            print('  %s: 약 %d쪽' % (r['rec']['out'], sum(x['pages'] for x in res)))
            for x in res:
                for n in x['notes']:
                    print('    ' + n)
        for p in r['paras']:
            for msg in F.verify_text(p.text()):
                print('  검산  %s %s: %s' % (r['rec']['name'], p.addr, msg))

    stale_facts = any(not same(values.get(k), r['rec']['facts'].get(k)) for r in recs for k in r['rec']['facts'])
    if a.apply and day_doubt and not a.trust_date:
        print('\n날짜와 요일이 서로 맞지 않는 곳이 있어 반영하지 않았습니다:')
        for d in day_doubt:
            print('  ' + d)
        print('사용자에게 날짜와 요일 중 어느 쪽이 맞는지 물으세요. 날짜가 맞으면 --apply --trust-date (요일을 날짜에 맞춰 고침). '
              '요일이 맞으면 사실 파일의 날짜를 고친 뒤 --apply --prefer facts.')
        sys.exit(1)
    pending = sorted(set(k for r in recs for k in r['rec']['facts'] if not same(values.get(k), r['rec']['facts'].get(k)) and k not in pulls))
    if pending:
        print('\n== 사실 파일에서 바뀐 값 (결과물에 넣을 것)')
        for k in pending:
            print('  %s: %s' % (k, show(values.get(k))))
    if not a.apply:
        if pulls or conflicts or stale_facts or manual:
            print('\n반영하려면 --apply 를 붙여 다시 실행하세요. 지금은 아무것도 바꾸지 않았습니다.')
        else:
            print('\n반영할 것이 없습니다.')
        sys.exit(2 if conflicts else 0)
    if conflicts:
        die('\n충돌이 있어 반영하지 않았습니다.')

    # 4. 사실 파일 갱신
    for path, keys in ((task.school_path(), [k for k in pulls if k in school_keys]),
                       (task.facts_path, [k for k in pulls if k not in school_keys])):
        if not keys or not path:
            continue
        own = read_json(path, {'facts': {}})
        body = own['facts'] if isinstance(own.get('facts'), dict) else own
        for key in keys:
            base, new, where = pulls[key]
            if isinstance(body.get(key), dict):
                body[key]['value'] = new
                body[key]['note'] = '한글에서 고침 (%s)' % where
                if isinstance(body[key].get('source'), dict):
                    # 공문에서 읽은 값을 사람이 바꿨다. 출처는 이제 사용자이고, 공문의 원래 자리는 따로 남긴다.
                    body[key]['original'] = {'value': base, 'source': body[key]['source']}
                    body[key]['source'] = 'user'
            else:
                body[key] = {'value': new, 'source': 'user', 'note': '한글에서 고침 (%s)' % where}
            values[key] = new
        write_json(path, own)

    # 5. 사실 → 결과물 전파 (고친 파일 위에 값만 바꿔 넣는다)
    pushed = []
    for r in recs:
        count = 0
        for i, old in enumerate(r['rec']['paras']):
            j = r['map'][i]
            if 'tpl' not in old or j is None or (id(r), i) not in pieces:
                continue
            p = r['paras'][j]
            refs = tpl_regex(old['tpl'])[1]
            pos = 0
            for (key, fmt), cur_piece in zip(refs, pieces[(id(r), i)]):
                v = values.get(key)
                want = F.EMPTY if v in (None, '') else F.format_value(v, fmt)
                if want == cur_piece:
                    at = p.text().find(cur_piece, pos)
                    pos = at + len(cur_piece) if at >= 0 else pos
                    continue
                end = p.replace_text(cur_piece, want, pos)
                if end < 0:
                    print('확인  %s %s: "%s" 자리를 찾지 못해 바꾸지 못했습니다.' % (r['rec']['name'], p.addr, key))
                else:
                    pos = end
                    count += 1
        if count:
            shutil.copyfile(r['out'], r['out'][:-5] + '.prev.hwpx')
            r['doc'].save(r['out'], clean_meta=False)
            pushed.append((r['rec']['out'], count))
        if count or r['changed']:
            # 지금 파일을 새 기준으로 삼는다
            doc2 = H.Document(r['out'])
            paras2 = all_paras(doc2)
            inv = {j: i for i, j in enumerate(r['map']) if j is not None}
            new_paras = []
            for j, p in enumerate(paras2):
                i = inv.get(j)
                if i is not None and 'tpl' in r['rec']['paras'][i] and (id(r), i) in pieces:
                    tpl = r['rec']['paras'][i]['tpl']
                    item = {'a': p.addr, 't': p.text(), 'tpl': tpl}
                else:
                    item = rec_item(p.addr, p.text())
                new_paras.append(item)
            r['rec']['paras'] = new_paras
            r['rec']['sha'] = sha(r['out'])
            r['rec']['hand'] = True              # 사람이 고친 파일이다. build 가 덮어쓰지 않게 한다
        r['rec']['facts'] = {k: values.get(k) for k in r['rec']['facts']}
        write_json(r['path'], r['rec'])

    report = {'outputs': [], 'unfilled': set(), 'used': set(), 'problems': [], 'literal': [], 'stale': [], 'notes': [], 'guide': [], 'doc_unfilled': set(), 'moved': {}}
    build_texts(task, values, meta, report)
    print('\n== 반영함')
    print('  사실 파일: %d개 값 갱신' % len(pulls))
    for out, c in pushed:
        print('  %s: %d곳 바꿈 (이전 파일은 .prev.hwpx 로 보관)' % (out, c))
    if report['outputs']:
        print('  글 결과물 다시 만듦: ' + ', '.join(report['outputs']))
    for p in report['problems']:
        print('문제  ' + p)


# ------------------------------------------------------------------ pack / unpack
# 채팅창처럼 폴더가 남지 않는 곳에서, 업무 폴더 전체를 파일 하나로 주고받는다.

BUNDLE_MARK = 'hwpxin-bundle.txt'
OLD_MARKS = ('hwpx-doc-bundle.txt',)          # 이름을 바꾸기 전에 만든 묶음


def cmd_pack(a):
    task = Task(a.dir)
    meta = dict(task.meta)
    extra = []          # (묶음 안의 이름, 실제 경로)
    used = set()

    def take(folder, path):
        if os.path.abspath(path).startswith(task.dir + os.sep):     # 풀어 놓은 묶음: 이미 업무 폴더 안에 있다
            return NFC(os.path.relpath(path, task.dir).replace(os.sep, '/'))
        name = NFC(os.path.basename(path))
        k, stem = 1, name
        while (folder + '/' + name) in used:
            k += 1
            name = '%d_%s' % (k, stem)
        used.add(folder + '/' + name)
        extra.append((folder + '/' + name, path))
        return folder + '/' + name

    inbound = []
    for i, p0 in enumerate(meta.get('inbound') or []):
        real = task.resolve(p0)
        if not os.path.exists(real):
            die('받은 공문을 찾지 못했습니다: %s' % real)
        inbound.append(take('받은공문', real))
    meta['inbound'] = inbound
    sp = task.school_path()
    if sp and os.path.exists(sp):
        if os.path.abspath(sp) != os.path.join(task.dir, SCHOOL_NAME):
            extra.append((SCHOOL_NAME, sp))
        meta['school'] = SCHOOL_NAME
    else:
        meta['school'] = None
    label = re.sub(r'[\\/:*?"<>|]', ' ', NFC(meta.get('title') or os.path.basename(task.dir))).strip()[:40] or '업무'
    out = os.path.abspath(a.output or os.path.join(os.path.dirname(task.dir), label + '_작업묶음.zip'))
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(BUNDLE_MARK, 'hwpxin 작업 묶음. 고친 문서와 함께 이 파일을 다시 주면 이어서 작업합니다.\n')
        z.writestr('task.json', json.dumps(meta, ensure_ascii=False, indent=1))
        for root, dirs, files in os.walk(task.dir):
            dirs.sort()
            for f in sorted(files):
                full = os.path.join(root, f)
                rel = NFC(os.path.relpath(full, task.dir).replace(os.sep, '/'))
                if rel in ('task.json', BUNDLE_MARK) + OLD_MARKS or (rel == SCHOOL_NAME and extra and extra[-1][0] == SCHOOL_NAME) or '.prev.' in f or f.startswith('.') or os.path.abspath(full) == out:
                    continue
                if rel.startswith('ops/') and f.endswith('.json'):
                    spec = read_json(full)
                    src = spec.get('source') if isinstance(spec, dict) else None
                    if src and os.path.isabs(src):
                        spec['source'] = take('견본', src)
                        z.writestr(rel, json.dumps(spec, ensure_ascii=False, indent=1))
                        continue
                z.write(full, rel)
        for name, real in extra:
            z.write(real, name)
    print('작업 묶음:', out)
    print('사용자에게 결과물(out/)과 함께 이 파일을 내려 준다. 한글에서 고친 뒤에는 고친 파일과 이 묶음을 같이 올리면 이어서 한다.')


def cmd_unpack(a):
    if not os.path.isfile(a.bundle):
        die('작업 묶음을 찾지 못했습니다: %s' % a.bundle)
    try:
        z = zipfile.ZipFile(a.bundle)
    except zipfile.BadZipFile:
        die('%s: 작업 묶음(zip)이 아닙니다.' % os.path.basename(a.bundle))
    d = os.path.abspath(a.dir or os.path.splitext(a.bundle)[0])
    with z:
        names = [n for n in z.namelist() if not n.endswith('/')]
        if not ({BUNDLE_MARK} | set(OLD_MARKS)) & set(names) or 'task.json' not in names:
            die('%s: hwpxin 이 만든 작업 묶음이 아닙니다.' % os.path.basename(a.bundle))
        if os.path.exists(os.path.join(d, 'task.json')):
            die('이미 업무 폴더가 있습니다: %s (다른 곳에 풀려면 --dir)' % d)
        for n in names:
            dest = os.path.normpath(os.path.join(d, *NFC(n).split('/')))
            if not dest.startswith(d + os.sep):
                die('작업 묶음 안에 이상한 경로가 있습니다: %s' % n)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, 'wb') as f:
                f.write(z.read(n))
    for sub in ('ops', 'text', 'out', 'record'):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    outs = {NFC(f): f for f in os.listdir(os.path.join(d, 'out'))}
    loose = lambda s: re.sub(r'(\s*\(\d+\)|\s*-\s*복사본|\s*사본)+(?=\.[^.]+$)', '', NFC(s)).replace(' ', '')
    by_loose = {}
    for k in outs:
        by_loose.setdefault(loose(k), []).append(k)
    print('업무 폴더:', d)
    for e in a.edited or []:
        if not os.path.isfile(e):
            die('고친 파일을 찾지 못했습니다: %s' % e)
        name = NFC(os.path.basename(e))
        hit = name if name in outs else None
        if not hit:
            cands = by_loose.get(loose(name), [])
            hit = cands[0] if len(cands) == 1 else None
        if not hit:
            die('%s: 이 묶음의 결과물 이름과 맞지 않습니다. 결과물: %s\n      이름을 바꿔 저장했다면 어느 결과물인지 사용자에게 물어 --as 로 알려 주세요 (예: --as "%s=%s").'
                % (name, ', '.join(sorted(outs)) or '없음', name, (sorted(outs) or ['결과물.hwpx'])[0]))
        shutil.copyfile(e, os.path.join(d, 'out', outs[hit]))
        print('고친 파일을 넣었습니다: %s → out/%s' % (name, outs[hit]))
    for pair in a.as_ or []:
        src, _, dst = pair.partition('=')
        if NFC(dst) not in outs or not os.path.isfile(src):
            die('--as %s: "고친파일=결과물이름" 으로 적습니다. 결과물: %s' % (pair, ', '.join(sorted(outs))))
        shutil.copyfile(src, os.path.join(d, 'out', outs[NFC(dst)]))
        print('고친 파일을 넣었습니다: %s → out/%s' % (os.path.basename(src), outs[NFC(dst)]))
    print('이제 task.py sync "%s" 로 고친 내용을 확인한다.' % d)


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('init')
    p.add_argument('--inbound', nargs='+', required=True)
    p.add_argument('--dir')
    p.add_argument('--title')
    p.add_argument('--school')
    p.add_argument('--relative', action='store_true', help='받은 공문을 상대 경로로 기록한다')
    p.set_defaults(fn=cmd_init)
    for name, fn in (('check', cmd_check), ('build', cmd_build), ('sync', cmd_sync)):
        p = sub.add_parser(name)
        p.add_argument('dir', nargs='?', default='.')
        if name == 'build':
            p.add_argument('--force', action='store_true', help='사실에 문제가 있거나 결과물이 고쳐져 있어도 새로 만든다')
            p.add_argument('--all', action='store_true', help='남은 글자 목록을 자르지 않고 모두 보인다')
        if name == 'sync':
            p.add_argument('--apply', action='store_true')
            p.add_argument('--prefer', choices=['file', 'facts'])
            p.add_argument('--trust-date', action='store_true', help='날짜와 요일이 맞지 않을 때 날짜를 믿고 요일을 고친다')
        p.set_defaults(fn=fn)
    p = sub.add_parser('pack', help='업무 폴더를 파일 하나로 묶는다 (채팅창에서 주고받을 때)')
    p.add_argument('dir', nargs='?', default='.')
    p.add_argument('-o', '--output')
    p.set_defaults(fn=cmd_pack)
    p = sub.add_parser('unpack', help='작업 묶음을 풀고, 사용자가 고친 파일을 제자리에 넣는다')
    p.add_argument('bundle')
    p.add_argument('edited', nargs='*', help='사용자가 한글에서 고쳐 다시 준 파일들')
    p.add_argument('--dir')
    p.add_argument('--as', dest='as_', action='append', metavar='고친파일=결과물이름')
    p.set_defaults(fn=cmd_unpack)
    a = ap.parse_args()
    try:
        a.fn(a)
    except (H.EditError, F.FactError) as e:
        die(str(e))


if __name__ == '__main__':
    main()

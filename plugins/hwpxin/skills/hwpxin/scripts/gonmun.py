# -*- coding: utf-8 -*-
"""공문 본문 글의 작성 규칙 검사.

근거 (법령 원문으로 확인한 것만 넣는다):
- 행정업무의 운영 및 혁신에 관한 규정 시행규칙 제2조제1항: 항목 기호 1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮
- 같은 시행규칙 제2조제2항: 금액은 아라비아 숫자로 쓰고 괄호 안에 한글로. 예) 금113,560원(금일십일만삼천오백육십원)
- 같은 시행규칙 제4조제4항: 본문이 끝난 줄 다음에 "붙임" 과 첨부물의 이름·수량. 둘 이상이면 항목을 나눠 적는다
- 같은 시행규칙 제4조제5항: 본문(붙임이 있으면 붙임)의 마지막 글자에서 한 글자 띄우고 "끝"
- 같은 규정(영) 제7조제5항: 시·분은 24시각제, 글자를 생략하고 쌍점. 예) 14:30
- 같은 조 제5항: 날짜는 숫자로 적고 연·월·일의 글자 대신 그 자리에 온점. (예시는 법령에 없고 편람에 2011. 12. 12.)
- 같은 조 제4항: 숫자는 특별한 사유가 없으면 아라비아 숫자
- 시행규칙 제4조제4항: 붙임에는 첨부물의 명칭과 수량
- 영 제7조제1항: 한글로 적고, 필요하면 괄호 안에 한자나 외국어를 함께 적는다 (외국어를 앞에 두지 않는다)

법령이 아니라 「행정업무운영 편람」의 관행인 것은 "관행" 이라고 밝혀서 알린다 (틀렸다고 하지 않는다):
월·일 앞에 0 을 붙이지 않음, 시각은 두 자리(09:00), 항목 기호 뒤 한 칸, "끝" 앞 한 글자(두 칸), "붙임" 뒤에 쌍점 없음,
붙임이 하나면 번호 없음.
온점 뒤 한 칸 띄우기는 실제 공문 142건 중 69건이 지키지 않아 알리지 않는다. "붙임" 뒤 두 칸은 글자만으로 가릴 수 없어 뺐다.
영 제7조제5항 단서("특별한 사유가 있으면 다른 방법")가 있어 날짜·시각은 모두 "확인" 으로만 알린다.
"""
import re

LEVELS = [
    ('1.', re.compile(r'\d{1,2}\.(?!\d)')),
    ('가.', re.compile(r'[가나다라마바사아자차카타파하]\.')),
    ('1)', re.compile(r'\d{1,2}\)')),
    ('가)', re.compile(r'[가나다라마바사아자차카타파하]\)')),
    ('(1)', re.compile(r'\(\d{1,2}\)')),
    ('(가)', re.compile(r'\([가나다라마바사아자차카타파하]\)')),
    ('①', re.compile(r'[①-⑳]')),
    ('㉮', re.compile(r'[㉮-㉻]')),
]
HANGUL_ORDER = '가나다라마바사아자차카타파하'
HEAD = re.compile(r'^(\s*)(\d{1,2}\.(?!\d)|[가나다라마바사아자차카타파하]\.|\d{1,2}\)|[가나다라마바사아자차카타파하]\)|\(\d{1,2}\)|\([가나다라마바사아자차카타파하]\)|[①-⑳]|[㉮-㉻])')
TIME_WORDS = re.compile(r'(오전|오후)\s*\d{1,2}\s*시(\s*\d{1,2}\s*분)?|\b\d{1,2}\s*시\s*\d{1,2}\s*분')
MONEY = re.compile(r'(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{4,})\s*원(?!\s*\()')


YMD_WORDS = re.compile(r'(\d{4})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일')
MD_WORDS = re.compile(r'(?<![\d년])(?<!년 )(\d{1,2})월\s*(\d{1,2})일')
NO_LAST_DOT = re.compile(r'(?<![\d.])\d{4}\.\s?\d{1,2}\.\s?\d{1,2}(?![\d.])')
HOUR_ONLY = re.compile(r'(?<![\d:.])(\d{1,2})\s*시(?=\s*(?:까지|부터|에(?![가-힣])|경|정각|~|-|,|\)|$))')
HANGUL_WON = re.compile(r'(?<![금(가-힣\d])(?<!\d )[일이삼사오육칠팔구십백천만억]{2,}\s*원(?![장칙권래인천리료서본고])')
COUNT_WORD = re.compile(r'\d+\s*(?:부|매|개|건|종|권|장|쪽|식|통)|각\s*\d')
ZERO_DATE = re.compile(r'(?<![\d.])\d{4}\.\s?(?:0\d\.|\d{1,2}\.\s?0\d\.)')
HYPHEN_DATE = re.compile(r'(?<![/=&?#%.\w-])((?:19|20)\d{2})-(\d{1,2})-(\d{1,2})(?![/\w-])')
MIXED_WON = re.compile(r'(?<![\d,.])\d+\s*(?:(?:십|백|천)?\s*만(?:\s*\d+\s*천)?|천|백만|억)\s*원')
GEUM_GAP = re.compile(r'금\s+\d[\d,]*\s*원')
FOREIGN_FIRST = re.compile(r'(?<![A-Za-z])([A-Z]{2,5})\s*\(([가-힣][가-힣 ]{1,14})\)')
SHORT_TIME = re.compile(r'(?<![\d:])\d:\d{2}(?![\d:])')
TIGHT_ITEM = re.compile(r'^\s*(?:\d{1,2}\.|[가나다라마바사아자차카타파하]\.|\d{1,2}\)|[가나다라마바사아자차카타파하]\))(?=[^\s\d.)])')


def style_notes(lines):
    """날짜·시각·숫자·붙임의 표기를 살핀다. 모두 "확인" 으로 낸다. 같은 종류는 세 곳까지만 적는다."""
    found = {}

    def add(kind, ln, msg):
        found.setdefault(kind, []).append('%d줄: %s' % (ln, msg))
    for ln, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        for m in YMD_WORDS.finditer(line):
            add('ymd', ln, '"%s" → 날짜는 연·월·일 글자 대신 온점으로 적습니다 (예: %s. %s. %s.)' % (
                m.group(0), m.group(1), int(m.group(2)), int(m.group(3))))
        for m in MD_WORDS.finditer(line):
            add('ymd', ln, '"%s" → 날짜는 월·일 글자 대신 온점으로 적습니다 (예: %d. %d.)' % (m.group(0), int(m.group(1)), int(m.group(2))))
        for m in re.finditer(r'(?<![\d.])(\d{4})\.\s?(\d{1,2})월', line):
            add('ymd', ln, '"%s" → 연은 온점, 월은 글자로 섞어 적었습니다. 온점으로 맞춥니다 (예: %s. %d.)' % (m.group(0), m.group(1), int(m.group(2))))
        for m in NO_LAST_DOT.finditer(line):
            add('dot', ln, '"%s" → 일 뒤에도 온점을 찍습니다 (예: 2027. 4. 21.(수))' % m.group(0))
        for m in HOUR_ONLY.finditer(line):
            if not TIME_WORDS.search(line):
                add('hour', ln, '"%s" → 시각은 24시각제로 쌍점을 찍어 적습니다 (예: %02d:00)' % (m.group(0), int(m.group(1)) % 24))
        for m in HANGUL_WON.finditer(line):
            add('hangul', ln, '"%s" → 숫자는 아라비아 숫자로 적습니다 (금액은 금300,000원(금삼십만원) 꼴)' % m.group(0))
        for m in HYPHEN_DATE.finditer(line):
            add('ymd', ln, '"%s" → 날짜는 온점으로 적습니다 (예: %s. %d. %d.)' % (m.group(0), m.group(1), int(m.group(2)), int(m.group(3))))
        for m in MIXED_WON.finditer(line):
            add('hangul', ln, '"%s" → 금액은 아라비아 숫자로 끝까지 적습니다 (예: 15,000원. 공문의 금액은 금15,000원(금일만오천원) 꼴)' % m.group(0))
        for m in GEUM_GAP.finditer(line):
            add('geum', ln, '"%s" → "금" 과 숫자는 붙여 적습니다 (예: 금113,560원(금일십일만삼천오백육십원))' % m.group(0))
        for m in FOREIGN_FIRST.finditer(line):
            add('foreign', ln, '"%s" → 한글을 먼저 적고 외국어는 괄호 안에 적습니다 (예: %s(%s))' % (m.group(0), m.group(2).strip(), m.group(1)))
        if re.match(r'붙\s*임\s*[:：]', s):
            add('attach_colon', ln, '관행: "붙임" 뒤에 쌍점을 찍지 않고 두 칸 띄웁니다 (예: "붙임  계획서 1부.")')
        if re.search(r'(?<=\S)(?<!\s)\s끝\.?\s*$', line) and not re.search(r'\s{2,}끝\.?\s*$', line):
            add('end_gap', ln, '관행: "끝" 앞은 한 글자(두 칸) 띄웁니다 (예: "… 1부.  끝.")')
        for m in ZERO_DATE.finditer(line):
            add('zero', ln, '관행: "%s" → 월·일 앞에 0 을 붙이지 않습니다 (예: 2027. 4. 1.)' % m.group(0))
        for m in SHORT_TIME.finditer(line):
            add('short', ln, '관행: "%s" → 시는 두 자리로 적습니다 (예: 0%s)' % (m.group(0), m.group(0)))
        if TIGHT_ITEM.match(line):
            add('item_gap', ln, '관행: 항목 기호 뒤는 한 칸 띄웁니다 ("%s")' % s[:12])
    out = []
    for kind in ('ymd', 'dot', 'hour', 'hangul', 'geum', 'foreign', 'zero', 'short', 'item_gap', 'attach_colon', 'end_gap'):
        got = found.get(kind) or []
        out += got[:3]
        if len(got) > 3:
            out.append('%s 같은 곳이 %d곳 더 있습니다' % (got[0].split(':')[0], len(got) - 3))
    return out


def level_of(token):
    for i, (_, rx) in enumerate(LEVELS):
        if rx.fullmatch(token):
            return i
    return None


def ordinal(token):
    d = re.search(r'\d+', token)
    if d:
        return int(d.group())
    h = re.search(r'[가나다라마바사아자차카타파하]', token)
    if h and h.group() in HANGUL_ORDER:
        return HANGUL_ORDER.index(h.group()) + 1
    c = token.strip()
    if '①' <= c <= '⑳':
        return ord(c) - ord('①') + 1
    if '㉮' <= c <= '㉻':
        return ord(c) - ord('㉮') + 1
    return None


ATTACH = re.compile(r'^붙\s*임(?=\s|\d|$)')
FIRSTS = ('1.', '가.', '1)', '가)', '(1)', '(가)', '①', '㉮')


def item_of(line):
    """줄 머리의 항목 기호. 없으면 None. "6. 22.(월)" 같은 날짜와 "01." 같은 목록 번호는 항목 기호가 아니다."""
    m = HEAD.match(line)
    if not m:
        return None
    tok, rest = m.group(2), line[m.end():]
    if re.fullmatch(r'\d{1,2}\.', tok):
        if tok.startswith('0') or re.match(r'\s*\d{1,2}\s*(?:\.|\(|~|$)', rest):
            return None
    return tok


def attach_block(lines):
    """붙임 목록이 시작하는 줄 번호(0부터). 없으면 None.

    본문 안에서 "붙임 2(서식)를 참고" 처럼 붙임을 가리키는 줄과 가리려고, 그 줄 아래가 모두 붙임 항목일 때만 목록으로 본다."""
    for i in range(len(lines) - 1, -1, -1):
        if not ATTACH.match(lines[i].strip()):
            continue
        after = [l for l in lines[i + 1:] if l.strip()]
        loose = sum(1 for l in after if item_of(l) is None)
        if len(after) <= 30 and loose <= 2:
            return i
        return None
    return None


def check(text):
    """(문제, 확인) 목록. 각 항목은 'n줄: 설명'."""
    problems, notes = [], []
    lines = text.split('\n')
    ends = [i for i, l in enumerate(lines) if re.search(r'끝\.\s*$|\s끝\s*$', l)]
    if ends:                      # 받은 공문은 "끝." 뒤에 발신 명의·결재란·주소가 이어진다. 그 부분은 본문이 아니다
        for i in range(ends[0] + 1, len(lines)):
            if item_of(lines[i]) and level_of(item_of(lines[i])) <= 1 or ATTACH.match(lines[i].strip()):
                problems.append('%d줄: "끝." 뒤에 본문이 이어집니다. "끝." 은 본문(붙임이 있으면 붙임)의 마지막에만 씁니다' % (ends[0] + 1))
                break
        lines = lines[:ends[0] + 1]
    att = attach_block(lines)
    body = lines if att is None else lines[:att]
    stack = []                    # [(level, 마지막 순번)]
    prev_line = ''
    for ln, line in enumerate(body, 1):
        s = line.strip()
        if not s:
            continue
        tok = item_of(line)
        lv = level_of(tok) if tok else None
        if TIME_WORDS.search(s):
            notes.append('%d줄: "%s" → 시각은 24시각제로 쌍점을 찍어 적습니다 (예: 14:30)' % (ln, TIME_WORDS.search(s).group(0)))
        if lv is None:
            prev_line = s
            continue
        num = ordinal(tok)
        while stack and stack[-1][0] > lv:
            stack.pop()
        if stack and stack[-1][0] == lv:
            prev = stack[-1][1]
            if num is not None and prev is not None and num != prev + 1 and num != 1:      # 1 로 돌아가면 새 목록이다
                notes.append('%d줄: 항목 "%s" 앞이 %s 입니다. 순서가 이어지는지 확인하세요' % (ln, tok, prev))
            stack[-1] = (lv, num)
        else:
            parent = stack[-1][0] if stack else -1
            if lv > parent + 1:
                want = LEVELS[parent + 1][0]
                # ①·㉮ 는 실제 공문에서 나열 기호로도 흔히 쓰여 틀렸다고 하지 않고 확인으로만 알린다
                (notes if lv >= 6 else problems).append(
                    '%d줄: "%s" 앞에 "%s" 단계가 빠졌습니다 (항목 기호 순서: 1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮)'
                    % (ln, tok, want))
            if num not in (None, 1) and FIRSTS[lv] not in prev_line:        # 앞 줄 안에 첫 기호가 있으면 줄만 안 바뀐 것이다
                notes.append('%d줄: 항목 "%s" 가 첫 항목인데 1(가)로 시작하지 않습니다' % (ln, tok))
            stack.append((lv, num))
        prev_line = s
    for ln, line in enumerate(lines, 1):
        for mm in MONEY.finditer(line):
            if '금' + mm.group(1) in line or re.match(r'\s*\(\s*금?\s*[일이삼사오육칠팔구십백천만억]', line[mm.end():]):
                continue
            notes.append('%d줄: "%s" → 공문의 금액은 괄호 안에 한글로도 적습니다 (예: 금113,560원(금일십일만삼천오백육십원)). 표의 금액이면 그대로 두어도 됩니다'
                         % (ln, mm.group(0)))
    filled = [i for i, l in enumerate(lines) if l.strip()]
    if filled:
        body_end = filled[-1] + 1
        last = lines[body_end - 1].rstrip()
        if not re.search(r'끝\.?$', last) and '이하 빈칸' not in last:
            problems.append('%d줄: 본문%s 마지막에 "끝." 표시가 없습니다 (마지막 글자에서 한 글자 띄우고 "끝.")'
                            % (body_end, '(붙임)' if att is not None else ''))
        elif re.search(r'\S끝\.?$', last):
            problems.append('%d줄: "끝" 앞을 한 글자 띄웁니다 (예: "… 1부.  끝.")' % body_end)
    if att is not None:
        items = []                # [줄 번호, 항목 기호 또는 None, 글자]
        for i in range(att, len(lines)):
            s = lines[i].strip()
            if not s:
                continue
            if i == att:
                s = ATTACH.sub('', s, 1).strip()
            s = re.sub(r'\s*끝\.?$', '', s)
            tok = item_of(s)
            if i == att or tok:
                items.append([i + 1, tok, s])
            elif items:
                items[-1][2] += ' ' + s                             # 줄이 넘어간 붙임 이름
        named = [x for x in items if x[2]]
        numbered = [x for x in named if x[1]]
        if len(named) >= 2 and not numbered:
            notes.append('%d줄: 붙임이 둘 이상이면 1. 2. 처럼 번호를 붙입니다' % (att + 1))
        if len(named) == 1 and numbered:
            notes.append('%d줄: 관행: 붙임이 하나면 번호 없이 적습니다 (예: "붙임  계획서 1부.  끝.")' % (att + 1))
        want = 1
        for ln, tok, s in numbered:
            n = ordinal(tok)
            if len(numbered) >= 2 and n is not None and n != want:
                notes.append('%d줄: 붙임 번호 "%s" 의 순서를 확인하세요 (%d번째 붙임)' % (ln, tok, want))
            want += 1
        for ln, tok, s in named:
            if not COUNT_WORD.search(s) and '이하 빈칸' not in s:
                notes.append('%d줄: 붙임 "%s" 에 수량이 없습니다. 첨부물의 이름과 수량을 적습니다 (예: 계획서 1부.)' % (ln, s[:30]))
    notes += style_notes(lines)
    import words
    notes += words.notes('\n'.join(lines))                       # 맞춤법, 외래어, 차별 표현, 쉬운 말
    return problems, notes


def is_letter(name, text):
    """공문 본문으로 보이는 글인지: 이름에 회신·공문·기안이 들었거나, 수신·제목 줄로 시작한다."""
    if re.search(r'회신|공문|기안|시행문', name):
        return True
    head = [l.strip() for l in text.split('\n') if l.strip()][:3]
    return any(l.startswith('수신') for l in head) and any(l.startswith('제목') for l in head)

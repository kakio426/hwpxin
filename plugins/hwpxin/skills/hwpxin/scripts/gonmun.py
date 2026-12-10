# -*- coding: utf-8 -*-
"""공문 본문 글의 작성 규칙 검사.

근거 (법령 원문으로 확인한 것만 넣는다):
- 행정업무의 운영 및 혁신에 관한 규정 시행규칙 제2조제1항: 항목 기호 1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮
- 같은 시행규칙 제2조제2항: 금액은 아라비아 숫자로 쓰고 괄호 안에 한글로. 예) 금113,560원(금일십일만삼천오백육십원)
- 같은 시행규칙 제4조제4항: 본문이 끝난 줄 다음에 "붙임" 과 첨부물의 이름·수량. 둘 이상이면 항목을 나눠 적는다
- 같은 시행규칙 제4조제5항: 본문(붙임이 있으면 붙임)의 마지막 글자에서 한 글자 띄우고 "끝"
- 같은 규정(영) 제7조제5항: 시·분은 24시각제, 글자를 생략하고 쌍점. 예) 14:30
"""
import re

LEVELS = [
    ('1.', re.compile(r'\d{1,2}\.(?!\d)')),
    ('가.', re.compile(r'[가-하]\.')),
    ('1)', re.compile(r'\d{1,2}\)')),
    ('가)', re.compile(r'[가-하]\)')),
    ('(1)', re.compile(r'\(\d{1,2}\)')),
    ('(가)', re.compile(r'\([가-하]\)')),
    ('①', re.compile(r'[①-⑳]')),
    ('㉮', re.compile(r'[㉮-㉻]')),
]
HANGUL_ORDER = '가나다라마바사아자차카타파하'
HEAD = re.compile(r'^(\s*)(\S+)\s')
TIME_WORDS = re.compile(r'(오전|오후)\s*\d{1,2}\s*시(\s*\d{1,2}\s*분)?|\b\d{1,2}\s*시\s*\d{1,2}\s*분')
MONEY = re.compile(r'(?<![\d,])(\d{1,3}(?:,\d{3})+|\d{4,})\s*원(?!\s*\()')


def level_of(token):
    for i, (_, rx) in enumerate(LEVELS):
        if rx.fullmatch(token):
            return i
    return None


def ordinal(token):
    d = re.search(r'\d+', token)
    if d:
        return int(d.group())
    h = re.search(r'[가-하]', token)
    if h and h.group() in HANGUL_ORDER:
        return HANGUL_ORDER.index(h.group()) + 1
    c = token.strip()
    if '①' <= c <= '⑳':
        return ord(c) - ord('①') + 1
    if '㉮' <= c <= '㉻':
        return ord(c) - ord('㉮') + 1
    return None


def check(text):
    """(문제, 확인) 목록. 각 항목은 'n줄: 설명'."""
    problems, notes = [], []
    lines = text.split('\n')
    stack = []                    # [(level, 마지막 순번)]
    attach = None
    body_end = None
    for ln, line in enumerate(lines, 1):
        s = line.strip()
        if not s:
            continue
        body_end = ln
        if s.startswith('붙임'):
            attach = ln
            stack = []
            rest = s[2:].strip()
            m = HEAD.match(rest + ' ')
            if m and level_of(m.group(2)) is not None:
                stack = [(level_of(m.group(2)), ordinal(m.group(2)))]
            continue
        m = HEAD.match(line + ' ')
        lv = level_of(m.group(2)) if m else None
        if lv is None:
            for _ in range(1):
                if TIME_WORDS.search(s):
                    t = TIME_WORDS.search(s).group(0)
                    notes.append('%d줄: "%s" → 시각은 24시각제로 쌍점을 찍어 적습니다 (예: 14:30)' % (ln, t))
            continue
        num = ordinal(m.group(2))
        while stack and stack[-1][0] > lv:
            stack.pop()
        if stack and stack[-1][0] == lv:
            prev = stack[-1][1]
            if num is not None and prev is not None and num != prev + 1:
                notes.append('%d줄: 항목 "%s" 앞이 %s 입니다. 순서가 이어지는지 확인하세요' % (ln, m.group(2), prev))
            stack[-1] = (lv, num)
        else:
            parent = stack[-1][0] if stack else -1
            if attach is None and lv > parent + 1:
                want = LEVELS[parent + 1][0]
                problems.append('%d줄: "%s" 앞에 "%s" 단계가 빠졌습니다 (항목 기호 순서: 1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮)'
                                % (ln, m.group(2), want))
            if num not in (None, 1):
                notes.append('%d줄: 항목 "%s" 가 첫 항목인데 1(가)로 시작하지 않습니다' % (ln, m.group(2)))
            stack.append((lv, num))
        if TIME_WORDS.search(s):
            notes.append('%d줄: "%s" → 시각은 24시각제로 쌍점을 찍어 적습니다 (예: 14:30)' % (ln, TIME_WORDS.search(s).group(0)))
    for ln, line in enumerate(lines, 1):
        for mm in MONEY.finditer(line):
            if '금' + mm.group(1) in line or re.search(r'\d\s*원\s*\(', line[mm.start():mm.end() + 3]):
                continue
            notes.append('%d줄: "%s" → 공문의 금액은 괄호 안에 한글로도 적습니다 (예: 금113,560원(금일십일만삼천오백육십원)). 표의 금액이면 그대로 두어도 됩니다'
                         % (ln, mm.group(0)))
    if body_end:
        last = lines[body_end - 1].rstrip()
        if not re.search(r'끝\.?$', last) and '이하 빈칸' not in last:
            problems.append('%d줄: 본문%s 마지막에 "끝." 표시가 없습니다 (마지막 글자에서 한 글자 띄우고 "끝.")'
                            % (body_end, '(붙임)' if attach else ''))
        elif re.search(r'\S끝\.?$', last):
            problems.append('%d줄: "끝" 앞을 한 글자 띄웁니다 (예: "… 1부.  끝.")' % body_end)
        for ln, line in enumerate(lines[:body_end - 1], 1):
            if re.search(r'\s끝\.\s*$', line):
                problems.append('%d줄: "끝." 은 본문(붙임이 있으면 붙임)의 마지막 줄에만 씁니다' % ln)
    if attach:
        rows = [l.strip() for l in lines[attach - 1:body_end] if l.strip()]
        first = rows[0][2:].strip()
        numbered = [r for r in rows if level_of((HEAD.match(r.replace('붙임', '', 1).strip() + ' ') or [None, None, ''])[2] or '') is not None]
        if len(rows) > 1 and len(numbered) < len(rows):
            notes.append('%d줄: 붙임이 둘 이상이면 1. 2. 처럼 번호를 붙입니다' % attach)
        if len(rows) == 1 and level_of((HEAD.match(first + ' ') or [None, None, ''])[2] or '') is not None:
            notes.append('%d줄: 붙임이 하나면 번호 없이 적습니다 (예: "붙임  계획서 1부.  끝.")' % attach)
    return problems, notes


def is_letter(name, text):
    """공문 본문으로 보이는 글인지: 이름에 회신·공문·기안이 들었거나, 수신·제목 줄로 시작한다."""
    if re.search(r'회신|공문|기안|시행문', name):
        return True
    head = [l.strip() for l in text.split('\n') if l.strip()][:3]
    return any(l.startswith('수신') for l in head) and any(l.startswith('제목') for l in head)

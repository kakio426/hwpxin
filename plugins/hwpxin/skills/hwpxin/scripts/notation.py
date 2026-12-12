# -*- coding: utf-8 -*-
"""글 한 덩어리(문단, 표 칸)의 표기를 살펴, 고칠 자리와 바꿀 말을 자료로 돌려준다.

gonmun.py 가 공문 본문 전체의 짜임(항목 기호 순서, 붙임, 끝 표시)을 사람이 읽는 문장으로 알린다면,
이 파일은 문단 하나만 보고 알 수 있는 것(날짜·시각·금액 표기, 낱말)을 글자 위치와 함께 낸다.
화면이 그 자리를 표시하고 한 번에 고칠 수 있게 하려는 것이다. 정규식은 gonmun.py·words.py 의 것을 그대로 쓴다.

    findings("2026년 4월 5일 14시까지")
    → [{'rule': 'DATE_KOREAN', 'severity': 'warning', 'message': …, 'match': '2026년 4월 5일',
        'start': 0, 'end': 12, 'replacement': '2026. 4. 5.', 'basis': '영 제7조제5항'}, …]

replacement 가 None 이면 바꿀 말을 정할 수 없다는 뜻이다 (자리만 알린다).
"""
import re

import gonmun as G
import words as W
from facts import hangul_number

LAW_DATE = '행정업무의 운영 및 혁신에 관한 규정 제7조제5항'
LAW_NUM = '행정업무의 운영 및 혁신에 관한 규정 제7조제4항'
LAW_MONEY = '행정업무의 운영 및 혁신에 관한 규정 시행규칙 제2조제2항'
LAW_LANG = '행정업무의 운영 및 혁신에 관한 규정 제7조제1항'
CUSTOM = '행정업무운영 편람의 관행'

UNIT = {'억': 100000000, '천만': 10000000, '백만': 1000000, '십만': 100000, '만': 10000, '천': 1000}
HDIGIT = {c: i for i, c in enumerate('영일이삼사오육칠팔구')}
HSMALL = {'십': 10, '백': 100, '천': 1000}
HBIG = {'만': 10000, '억': 100000000}

DATE_MIXED = re.compile(r'(?<![\d.])(\d{4})\.\s?(\d{1,2})월')
TIME_FULL = re.compile(r'(오전|오후)?\s*(\d{1,2})\s*시\s*(\d{1,2})\s*분|(오전|오후)\s*(\d{1,2})\s*시(?!\s*\d)')
ZERO_FULL = re.compile(r'(?<![\d.])(\d{4})\.(\s?)(\d{1,2})\.(?:(\s?)(\d{1,2})\.)?')
HANGUL_MISMATCH = re.compile(r'금\s*([\d,]+)\s*원\s*\(금\s*([^)]*?)\s*원\)')


def mixed_won(text):
    """'1만5천원', '35만원', '2백만원' → 원 단위 정수. 읽지 못하면 None."""
    body = re.sub(r'\s|원$', '', text)
    total, pos = 0, 0
    for m in re.finditer(r'(\d+)(억|천만|백만|십만|만|천)', body):
        if m.start() != pos:
            return None
        total += int(m.group(1)) * UNIT[m.group(2)]
        pos = m.end()
    return total if pos == len(body) and total else None


def hangul_won(text):
    """'삼십만 원', '오천원' → 정수. 읽지 못하면 None."""
    body = re.sub(r'\s|원$', '', text)
    total = part = num = 0
    for ch in body:
        if ch in HDIGIT:
            num = HDIGIT[ch]
        elif ch in HSMALL:
            part += (num or 1) * HSMALL[ch]
            num = 0
        elif ch in HBIG:
            total += (part + num or 1) * HBIG[ch]
            part = num = 0
        else:
            return None
    total += part + num
    return total or None


def _won(n):
    return format(n, ',') + '원'


def _hhmm(ampm, hour, minute):
    hour = int(hour)
    if ampm == '오후' and hour < 12:
        hour += 12
    if ampm == '오전' and hour == 12:
        hour = 0
    if hour > 24 or int(minute) > 59:
        return None
    return '%02d:%02d' % (hour % 24, int(minute))


def _add(out, rule, sev, m_start, m_end, text, replacement, message, basis):
    match = text[m_start:m_end]
    if replacement == match:
        replacement = None
    out.append({'rule': rule, 'severity': sev, 'message': message, 'match': match,
                'start': m_start, 'end': m_end, 'replacement': replacement, 'basis': basis})


# 겹치면 앞의 것이 이긴다
PRIORITY = ['MONEY_HANGUL_MISMATCH', 'DATE_KOREAN', 'DATE_HYPHEN', 'DATE_MIXED', 'DATE_ZERO_PAD', 'DATE_NO_END_DOT',
            'TIME_KOREAN', 'TIME_HOUR_ONLY', 'TIME_ONE_DIGIT', 'MONEY_GEUM_SP', 'MONEY_CHEONWON', 'MONEY_HANGUL_ONLY',
            'FOREIGN_FIRST', 'SPELLING_ERROR', 'DUEUM_ERROR', 'LOANWORD_ERROR', 'DISCRIMINATORY_TERM', 'PLAIN_LANGUAGE']


def findings(text, plain=False, custom=True):
    """글 한 덩어리의 지적 목록 (시작 위치 순). plain=True 면 쉬운 말 권고도, custom=False 면 편람 관행은 빼고 낸다."""
    out = []
    for m in G.YMD_WORDS.finditer(text):
        _add(out, 'DATE_KOREAN', 'warning', m.start(), m.end(), text, '%s. %d. %d.' % (m.group(1), int(m.group(2)), int(m.group(3))),
             '날짜는 연·월·일 글자 대신 온점으로 적습니다.', LAW_DATE)
    for m in G.MD_WORDS.finditer(text):
        _add(out, 'DATE_KOREAN', 'warning', m.start(), m.end(), text, '%d. %d.' % (int(m.group(1)), int(m.group(2))),
             '날짜는 월·일 글자 대신 온점으로 적습니다.', LAW_DATE)
    for m in G.HYPHEN_DATE.finditer(text):
        _add(out, 'DATE_HYPHEN', 'warning', m.start(), m.end(), text, '%s. %d. %d.' % (m.group(1), int(m.group(2)), int(m.group(3))),
             '날짜는 붙임표가 아니라 온점으로 적습니다.', LAW_DATE)
    for m in DATE_MIXED.finditer(text):
        tail = text[m.end():m.end() + 1]
        _add(out, 'DATE_MIXED', 'warning', m.start(), m.end(), text,
             None if tail in ('말', '초', '중') else '%s. %d.' % (m.group(1), int(m.group(2))),
             '연은 온점, 월은 글자로 섞어 적었습니다. 온점으로 맞춥니다.', LAW_DATE)
    for m in G.NO_LAST_DOT.finditer(text):
        _add(out, 'DATE_NO_END_DOT', 'warning', m.start(), m.end(), text, m.group(0) + '.',
             '날짜의 일 뒤에도 온점을 찍습니다.', LAW_DATE)
    if custom:
        for m in ZERO_FULL.finditer(text):
            if m.group(3).startswith('0') or (m.group(5) or '').startswith('0'):
                fixed = '%s.%s%d.' % (m.group(1), m.group(2), int(m.group(3)))
                if m.group(5):
                    fixed += '%s%d.' % (m.group(4), int(m.group(5)))
                _add(out, 'DATE_ZERO_PAD', 'warning', m.start(), m.end(), text, fixed, '관행: 월·일 앞에 0 을 붙이지 않습니다.', CUSTOM)
    for m in TIME_FULL.finditer(text):
        fixed = _hhmm(m.group(1), m.group(2), m.group(3)) if m.group(2) else _hhmm(m.group(4), m.group(5), 0)
        _add(out, 'TIME_KOREAN', 'warning', m.start() + (len(m.group(0)) - len(m.group(0).lstrip())), m.end(), text, fixed,
             '시각은 24시각제로 쌍점을 찍어 적습니다.', LAW_DATE)
    for m in G.HOUR_ONLY.finditer(text):
        _add(out, 'TIME_HOUR_ONLY', 'warning', m.start(), m.end(), text, '%02d:00' % (int(m.group(1)) % 24) if int(m.group(1)) <= 24 else None,
             '시각은 24시각제로 쌍점을 찍어 적습니다.', LAW_DATE)
    if custom:
        for m in G.SHORT_TIME.finditer(text):
            _add(out, 'TIME_ONE_DIGIT', 'warning', m.start(), m.end(), text, '0' + m.group(0), '관행: 시는 두 자리로 적습니다.', CUSTOM)
    for m in HANGUL_MISMATCH.finditer(text):
        try:
            n = int(m.group(1).replace(',', ''))
        except ValueError:
            continue
        if hangul_number(n) != m.group(2).replace(' ', ''):
            _add(out, 'MONEY_HANGUL_MISMATCH', 'error', m.start(), m.end(), text, '금%s원(금%s원)' % (format(n, ','), hangul_number(n)),
                 '금액의 한글 표기가 숫자와 다릅니다.', LAW_MONEY)
    for m in G.GEUM_GAP.finditer(text):
        _add(out, 'MONEY_GEUM_SP', 'warning', m.start(), m.end(), text, re.sub(r'금\s+', '금', m.group(0)),
             '"금" 과 숫자는 붙여 적습니다.', LAW_MONEY)
    for m in G.MIXED_WON.finditer(text):
        n = mixed_won(m.group(0))
        _add(out, 'MONEY_CHEONWON', 'warning', m.start(), m.end(), text, _won(n) if n else None,
             '금액은 아라비아 숫자로 끝까지 적습니다.', LAW_NUM)
    for m in G.HANGUL_WON.finditer(text):
        n = hangul_won(m.group(0))
        _add(out, 'MONEY_HANGUL_ONLY', 'warning', m.start(), m.end(), text, _won(n) if n else None,
             '숫자는 아라비아 숫자로 적습니다.', LAW_NUM)
    for m in G.FOREIGN_FIRST.finditer(text):
        _add(out, 'FOREIGN_FIRST', 'warning', m.start(), m.end(), text, '%s(%s)' % (m.group(2).strip(), m.group(1)),
             '한글을 먼저 적고 외국어는 괄호 안에 적습니다.', LAW_LANG)
    kinds = {'맞춤법': ('SPELLING_ERROR', 'error'), '외래어': ('LOANWORD_ERROR', 'warning'),
             '차별': ('DISCRIMINATORY_TERM', 'warning'), '쉬운': ('PLAIN_LANGUAGE', 'info')}
    for name, pairs, _ in W._COMPILED:
        rule, sev = next(v for k, v in kinds.items() if name.startswith(k))
        if rule == 'PLAIN_LANGUAGE' and not plain:
            continue
        for rx, fix in pairs:
            for m in rx.finditer(text):
                rid = 'DUEUM_ERROR' if rule == 'SPELLING_ERROR' and m.group(0).startswith('년') else rule
                _add(out, rid, sev, m.start(), m.end(), text, W.replacement(m.group(0), fix), '%s: %s' % (name.split(' (')[0], fix), W.BASIS[rule])
    rank = {r: i for i, r in enumerate(PRIORITY)}
    out.sort(key=lambda f: (rank.get(f['rule'], 99), f['start']))
    kept = []
    for f in out:
        if all(f['end'] <= k['start'] or f['start'] >= k['end'] for k in kept):
            kept.append(f)
    kept.sort(key=lambda f: f['start'])
    return kept


def lint_items(items, plain=False, custom=True, max_items=400, max_text=4000, max_total=60000):
    """[{id, text}] → [{id, findings}] (지적이 있는 항목만). 상한을 넘는 항목은 살피지 않는다."""
    results, total = [], 0
    for item in (items or [])[:max_items]:
        text = str((item or {}).get('text') or '')
        if not text.strip() or len(text) > max_text:
            continue
        total += len(text)
        if total > max_total:
            break
        found = findings(text, plain=plain, custom=custom)
        if found:
            results.append({'id': item.get('id'), 'findings': found})
    return results


def apply(text, found):
    """replacement 가 있는 지적을 모두 반영한 글."""
    for f in sorted((f for f in found if f.get('replacement') is not None), key=lambda f: -f['start']):
        text = text[:f['start']] + f['replacement'] + text[f['end']:]
    return text

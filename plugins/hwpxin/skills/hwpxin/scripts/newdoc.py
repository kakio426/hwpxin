#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""새 한글 문서 만들기: 견본 없이, 원고(JSON)만으로 깔끔한 .hwpx 를 만든다.

  python3 newdoc.py 원고.json -o 결과.hwpx [--preset 보고서] [--style 우리학교.서식.json]

원고.json:
{
 "preset": "보고서",                       # 보고서 | 계획서 | 회의록 | 개조식 | 가정통신문 | 신청서 | 공문
 "title": "2027학년도 학부모 공개수업 운영 결과",
 "meta": {"날짜": "2027. 4. 21.", "부서": "교무기획부"},
 "body": [
   {"h1": "추진 개요"},
   {"items": ["일시: …", {"text": "대상: …", "items": ["1~2학년: …"]}]},
   {"table": {"head": ["구분", "인원"], "rows": [["1학년", "58"]]}},
   {"note": "※ 세부 일정은 붙임 참조"},
   {"sign": "2027. 4. 21.\\n가람초등학교장"}
 ]
}

- 기호와 번호(□ ○ - / Ⅰ. 1. 가. …)는 문서 종류에 맞춰 자동으로 붙는다. 원고에는 글자만 적는다.
- {{이름|형식}} 자리표시는 손대지 않고 그대로 둔다 (task.py 가 나중에 채운다).
- 만든 파일은 read_hwpx.py 로 읽고 edit_hwpx.py 로 고칠 수 있다. 줄 나눔은 한글이 열 때 다시 계산한다.
- 자세한 원고 형식과 문서 종류별 모양은 references/newdoc.md.

다른 스크립트에서는 build(spec, out_path) 로 쓴다.
"""
import argparse
import copy
import json
import math
import os
import re
import sys
import unicodedata
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import objects as O

NS = ('xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
      'xmlns:hp10="http://www.hancom.co.kr/hwpml/2016/paragraph" xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
      'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head" '
      'xmlns:hhs="http://www.hancom.co.kr/hwpml/2011/history" xmlns:hm="http://www.hancom.co.kr/hwpml/2011/master-page" '
      'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf" xmlns:dc="http://purl.org/dc/elements/1.1/" '
      'xmlns:opf="http://www.idpf.org/2007/opf/" xmlns:ooxmlchart="http://www.hancom.co.kr/hwpml/2016/ooxmlchart" '
      'xmlns:hwpunitchar="http://www.hancom.co.kr/hwpml/2016/HwpUnitChar" xmlns:epub="http://www.idpf.org/2007/ops" '
      'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"')
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes" ?>'
UNITCHAR = 'http://www.hancom.co.kr/hwpml/2016/HwpUnitChar'
LANGS = ['HANGUL', 'LATIN', 'HANJA', 'JAPANESE', 'OTHER', 'SYMBOL', 'USER']
LKEY = ['hangul', 'latin', 'hanja', 'japanese', 'other', 'symbol', 'user']

# 한글이 깔린 곳이면 어디에나 있는 글꼴만 쓴다. 순서가 글꼴 번호다.
FONTS = ['함초롬바탕', '함초롬돋움', '맑은 고딕']
ROLES = {'바탕': '함초롬바탕', '돋움': '함초롬돋움', '고딕': '맑은 고딕'}   # 쓰임새 → 글꼴 이름 (서식 묶음이 바꿀 수 있다)
FONT_INFO = ['familyType="FCAT_GOTHIC" weight="6" proportion="4" contrast="0" strokeVariation="1" armStyle="1" '
             'letterform="1" midline="1" xHeight="1"'] * 2 + [
             'familyType="FCAT_GOTHIC" weight="5" proportion="3" contrast="2" strokeVariation="0" armStyle="0" '
             'letterform="2" midline="0" xHeight="4"']

PAPER = (59528, 84188)                                            # A4 (HWPUNIT, 1mm 는 약 283.46)
MARGIN_MM = {'위': 20, '아래': 15, '왼쪽': 20, '오른쪽': 20, '머리말': 10, '꼬리말': 10}
LETTER_MM = {'위': 15, '아래': 15}                               # 가정통신문: 실물에 가장 흔한 여백
LETTER_TIGHT = {'위': 10, '아래': 10, '머리말': 0, '꼬리말': 0}     # 한 장에 안 들어갈 때 쓰는 여백 (실물에도 있다)
CELL_PAD = (510, 510, 141, 141)                                   # 칸 안 여백: 왼쪽, 오른쪽, 위, 아래

BLOCKS = ('h1', 'h2', 'p', 'items', 'table', 'chart', 'image', 'gap', 'note', 'pagebreak', 'sign', 'reply', 'attach', 'consent', 'confirm', 'cards')
BESIDE = {'items': ('restart',), 'p': ('size', 'bold', 'align', 'font', 'color'), 'image': ('width', 'caption')}   # 블록과 나란히 적는 이름
REPLY_ROWS = [['학년 반 번호', '      학년      반      번'], ['학생 이름', ''], ['보호자 이름', ''], ['보호자 연락처', '']]
REPLY_ROW_MM = 7                                                   # 회신서 칸 높이: 손으로 적을 수 있게
VALIGN = {'위': 'TOP', '가운데': 'CENTER', '아래': 'BOTTOM', 'top': 'TOP', 'center': 'CENTER', 'bottom': 'BOTTOM'}
ALIGN = {'left': 'LEFT', 'center': 'CENTER', 'right': 'RIGHT', '왼쪽': 'LEFT', '가운데': 'CENTER', '오른쪽': 'RIGHT'}


class SpecError(Exception):
    """원고가 잘못되었을 때. 이유를 한 문장으로 담는다."""


def mm(v):
    return int(round(v * 283.465))


def esc(s):
    out = []
    for ch in s:
        o = ord(ch)
        if ch == '&':
            out.append('&amp;')
        elif ch == '<':
            out.append('&lt;')
        elif ch == '>':
            out.append('&gt;')
        elif ch == '"':
            out.append('&quot;')
        elif ch == '\t':
            out.append(' ')
        elif o < 32 or 0xD800 <= o <= 0xDFFF or o in (0xFFFE, 0xFFFF):
            continue                                              # XML 에 담을 수 없는 글자
        else:
            out.append(ch)
    return ''.join(out)


def em(text):
    """글자 폭의 어림값 (글자 크기를 1로 볼 때). 내어쓰기 폭과 표의 줄 수를 어림하는 데만 쓴다."""
    w = 0.0
    for ch in O.plain(O.TOKEN.sub('', text)):
        if ch == ' ':
            w += 0.5                                              # 한글은 빈칸을 글자 크기의 절반으로 둔다
        elif ch in '.,:;\'':
            w += 0.3
        elif ch in '()[]-·':
            w += 0.4
        elif unicodedata.east_asian_width(ch) in ('W', 'F', 'A'):
            w += 1.0
        else:
            w += 0.55
    return w


# ───────────────────────── 번호와 기호 ─────────────────────────

HANGUL_ROWS = ['가나다라마바사아자차카타파하', '거너더러머버서어저처커터퍼허', '고노도로모보소오조초코토포호', '구누두루무부수우주추쿠투푸후']


def hangul(n):
    flat = ''.join(HANGUL_ROWS)
    return flat[n - 1] if 1 <= n <= len(flat) else str(n)


def roman(n):
    if 1 <= n <= 12:
        return chr(0x2160 + n - 1)                                # Ⅰ ~ Ⅻ
    out = ''
    for v, s in ((1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'), (100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'),
                 (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I')):
        while n >= v:
            out += s
            n -= v
    return out


def circled(n):
    if 1 <= n <= 20:
        return chr(0x2460 + n - 1)                                # ① ~ ⑳
    if 21 <= n <= 35:
        return chr(0x3251 + n - 21)
    if 36 <= n <= 50:
        return chr(0x32B1 + n - 36)
    return '(%d)' % n


def circled_hangul(n):
    return chr(0x326E + n - 1) if 1 <= n <= 14 else '(%s)' % hangul(n)   # ㉮ ~ ㉻


# 행정업무운영 편람의 항목 기호 순서: 1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮
NUMBERED = {
    'Ⅰ.': lambda n: roman(n) + '.',
    '1.': lambda n: '%d.' % n,
    '가.': lambda n: hangul(n) + '.',
    '1)': lambda n: '%d)' % n,
    '가)': lambda n: hangul(n) + ')',
    '(1)': lambda n: '(%d)' % n,
    '(가)': lambda n: '(%s)' % hangul(n),
    '①': circled,
    '㉮': circled_hangul,
}


def L(mark, font, size, bold, left, prev):
    """항목 단계 하나: 기호(또는 번호 형식), 글꼴, 크기(pt), 굵게, 왼쪽 여백(pt), 문단 위 간격(pt)."""
    return dict(mark=mark, font=font, size=size, bold=bold, left=left, prev=prev)


PHRASE = re.compile(r'(위한|통한|따른|대한|의한|높이는|기르는|키우는|만드는|함께하는)$')   # 제목에서 줄을 바꾸기 좋은 자리


def two_lines(text, size, room):
    """제목이 room(pt)보다 길면 낱말 사이에서 두 줄로 나눈다. "…을 위한" 뒤처럼 뜻이 끊기는 자리가 먼저, 없으면 고르게."""
    words = text.split()
    if em(text) * size <= room or len(words) < 2 or '\n' in text:
        return text.split('\n')
    cuts = [i for i in range(1, len(words)) if PHRASE.search(words[i - 1])
            and max(em(' '.join(words[:i])), em(' '.join(words[i:]))) * size <= room]
    k = min(cuts or range(1, len(words)), key=lambda i: max(em(' '.join(words[:i])), em(' '.join(words[i:]))) + (4 if words[i - 1].endswith('의') else 0))   # '과학의 / 날' 처럼 나누지 않는다
    return [' '.join(words[:k]), ' '.join(words[k:])]


def tallness(text):
    """글 한 줄의 높이 (글자 크기를 1로 볼 때). 분수 같은 수식이 들면 1보다 크다."""
    return max([1.0] + [b.up + b.down for b in (O.math_box(t) for kind, t, _, _ in O.parts(text) if kind == 'math')])


GRID = dict(outer=('SOLID', '0.4'), inner=('SOLID', '0.12'), sides=True, head='#E6E6E6')

# 문서 종류별 모양. 크기는 pt, 여백은 mm. 법이나 규정으로 정해진 값이 아니라 흔히 쓰는 기본값이다.
PRESETS = {
    '보고서': dict(
        line=160, body=14, title=('box', 20), meta='line', pagenum=False,
        levels=[L('□', '돋움', 15, True, 0, 12), L('○', '바탕', 14, False, 8, 4), L('-', '바탕', 13, False, 22, 2),
                L('·', '바탕', 12, False, 34, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(8, 0), note=(22, 12), table=11, sign=16, open=True),
    '개조식': dict(
        line=150, body=12, title=('underline', 16), meta='line', pagenum=False,
        levels=[L('□', '돋움', 13, True, 0, 10), L('○', '바탕', 12, False, 7, 3), L('-', '바탕', 12, False, 19, 1),
                L('·', '바탕', 11, False, 31, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(7, 0), note=(19, 11), table=10.5, sign=14, open=True),
    '계획서': dict(
        line=160, body=12, title=('strips', 20), meta='line', pagenum=True, chips=True, dots=True,
        levels=[L('Ⅰ.', '돋움', 15, True, 0, 16), L('1.', '바탕', 13, False, 2, 6), L('가.', '바탕', 12, False, 14, 2),
                L('1)', '바탕', 12, False, 28, 1), L('가)', '바탕', 12, False, 40, 1), L('(1)', '바탕', 12, False, 52, 1),
                L('(가)', '바탕', 12, False, 64, 1), L('①', '바탕', 12, False, 76, 1), L('㉮', '바탕', 12, False, 88, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(2, 12), note=(14, 11), table=11, sign=16, open=True),
    '회의록': dict(
        line=160, body=12, title=('plain', 22), meta='table', pagenum=False,
        levels=[L('1.', '돋움', 13, True, 0, 12), L('가.', '바탕', 12, True, 8, 4), L('○', '바탕', 12, False, 8, 3),
                L('-', '바탕', 12, False, 20, 1), L('·', '바탕', 11, False, 32, 1)],
        base={None: 2, 'h1': 2, 'h2': 2}, p=(8, 0), note=(20, 11), table=11, sign=14),
    '가정통신문': dict(
        line=165, body=12, title=('plain', 17), meta='letter', pagenum=False,
        levels=[L('■', '돋움', 12, True, 0, 10), L('1.', '바탕', 12, False, 4, 3), L('가.', '바탕', 12, False, 16, 1),
                L('-', '바탕', 12, False, 30, 1), L('·', '바탕', 11, False, 42, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(0, 12), note=(4, 11), table=11, sign=18),
    # 신청서·동의서: 가운데 제목, 적을 칸은 왼쪽 이름 칸이 회색인 표, 끝에 확인 글·날짜·서명·받는 사람.
    '신청서': dict(
        line=160, body=12, title=('plain', 20), meta='table', pagenum=False,
        levels=[L('■', '돋움', 12, True, 0, 10), L('1.', '바탕', 12, False, 4, 3), L('가.', '바탕', 12, False, 16, 1),
                L('-', '바탕', 12, False, 30, 1), L('·', '바탕', 11, False, 42, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(0, 12), note=(4, 11), table=10.5, sign=16),
    # 공문 본문: 업무관리시스템(K-에듀파인)이 수신·제목·결재·발신을 맡으므로 제목 없이 본문만 만든다.
    # 항목 기호는 행정업무의 운영 및 혁신에 관한 규정 시행규칙 제2조제1항의 순서, 단계마다 2타(한 글자)씩 들어간다.
    '공문': dict(
        line=160, body=12, title=('none', 15), meta='none', pagenum=False,
        levels=[L('1.', '바탕', 12, False, 0, 4), L('가.', '바탕', 12, False, 12, 2), L('1)', '바탕', 12, False, 24, 1),
                L('가)', '바탕', 12, False, 36, 1), L('(1)', '바탕', 12, False, 48, 1), L('(가)', '바탕', 12, False, 60, 1),
                L('①', '바탕', 12, False, 72, 1), L('㉮', '바탕', 12, False, 84, 1)],
        base={None: 0, 'h1': 1, 'h2': 2}, p=(0, 0), note=(12, 11), table=11, sign=16),
    # 자유: 제목도 원고의 블록으로 직접 놓는 문서 (상장, 안내판, 이름표처럼 글자 크기와 자리가 문서의 전부인 것)
    '자유': dict(
        line=160, body=12, title=('none', 20), meta='none', pagenum=False,
        levels=[L('□', '돋움', 14, True, 0, 10), L('○', '바탕', 12, False, 7, 3), L('-', '바탕', 12, False, 19, 1),
                L('·', '바탕', 11, False, 31, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(0, 0), note=(0, 11), table=11, sign=18),
}
BORDERS = {'기본': {}, '점선': dict(outer=('DASH', '0.12'), inner=('DASH', '0.12')), '두줄': dict(outer=('DOUBLE_SLIM', '0.5')),
           '없음': dict(outer=None, inner=None), '굵게': dict(outer=('SOLID', '0.7')),
           '상자': dict(sides=True), '트임': dict(sides=False)}             # 왼쪽·오른쪽 바깥 선이 있는 표, 없는 표
STRIPS = (('#0066FF', '#FFCC00'), ('#339900', '#FF0000'))             # 계획서 제목 위아래의 색 띠 (교육청·학교 실물에 가장 흔한 색)
DOTS = ('○', '-', '·')                                              # 계획서의 근거·목적·방침처럼 장 바로 아래에 늘어놓는 항목의 기호
MARKS = {'○': (True, 1), '1.': (False, 1), '가.': (False, 2)}          # 원고의 "항목기호": (점을 쓰는가, 장 바로 아래 항목의 단계)
BANDS = {'색': 'strips', '검정': 'band', '없음': 'plain'}               # 원고의 "제목띠": 계획서 제목의 모양
CHIP = '#1F3B7B'                                                   # 장 제목 번호 상자의 남색
FRAMES = {'한줄': ('SOLID', '0.5'), '두줄': ('DOUBLE_SLIM', '1.0'), '굵게': ('SOLID', '1.5')}                # 쪽 둘레 테두리
META_BARE = ('날짜', '작성일', '부서', '학교명', '기관', '소속')           # 이름표 없이 값만 적는 항목
META_WIDE = ('참석자', '불참자', '안건', '회의명', '배부처')               # 회의록 표에서 한 줄을 다 쓰는 항목


# ───────────────────────── header.xml 에 실을 모양 ─────────────────────────

RIGHT_TAB = ('<hh:tabPr id="%d" autoTabLeft="0" autoTabRight="0"><hp:switch><hp:case hp:required-namespace="%s">'
             '<hh:tabItem pos="%d" type="RIGHT" leader="DASH" unit="HWPUNIT"/></hp:case><hp:default>'
             '<hh:tabItem pos="%d" type="RIGHT" leader="DASH"/></hp:default></hp:switch></hh:tabPr>')


class Book:
    """글자 모양·문단 모양·테두리를 처음 쓸 때 등록하고 번호를 돌려준다. 같은 모양은 같은 번호다."""

    def __init__(self, roles=None):
        self.chars, self.paras, self.fills, self.tabs = {}, {}, {}, {}
        self.fonts = list(FONTS)
        self.roles = dict(ROLES, **(roles or {}))
        self.fill()                                               # 1: 선 없음
        self.fill(brush='none')                                   # 2: 선 없음 (글자·문단의 기본 테두리)
        self.char()                                               # 0: 바탕글
        self.para()

    def char(self, font='바탕', size=10, bold=False, color='#000000', gap=0):
        """gap 은 자간(%)."""
        name = self.roles.get(font, font)                         # 쓰임새 이름이 아니면 글꼴 이름 그대로
        if name not in self.fonts:
            self.fonts.append(name)
        key = (self.fonts.index(name), int(round(size * 100)), bool(bold), color, int(gap))
        return self.chars.setdefault(key, len(self.chars))

    def para(self, align='JUSTIFY', left=0, indent=0, prev=0, next=0, line=160, keep=False, word='KEEP_WORD', tab=0):
        """여백과 간격은 pt. indent 가 음수면 내어쓰기. tab 은 오른쪽 점선 탭의 자리(HWPUNIT)."""
        key = (align, int(round(left * 100)), int(round(indent * 100)), int(round(prev * 100)), int(round(next * 100)),
               int(line), bool(keep), word, self.tabs.setdefault(tab, len(self.tabs) + 3) if tab else 0)
        return self.paras.setdefault(key, len(self.paras))

    def fill(self, left=None, right=None, top=None, bottom=None, brush=None):
        """변마다 (선 종류, 굵기 mm) 또는 None(선 없음). brush 는 바탕색."""
        key = (left, right, top, bottom, brush)
        return self.fills.setdefault(key, len(self.fills) + 1)

    def xml(self):
        o = [XML, '<hh:head %s version="1.5" secCnt="1">' % NS,
             '<hh:beginNum page="1" footnote="1" endnote="1" pic="1" tbl="1" equation="1"/><hh:refList>',
             '<hh:fontfaces itemCnt="7">']
        for lang in LANGS:
            o.append('<hh:fontface lang="%s" fontCnt="%d">' % (lang, len(self.fonts)))
            for i, name in enumerate(self.fonts):
                info = '<hh:typeInfo %s/>' % FONT_INFO[i] if i < len(FONT_INFO) else ''
                o.append('<hh:font id="%d" face="%s" type="TTF" isEmbedded="0">%s</hh:font>' % (i, esc(name), info))
            o.append('</hh:fontface>')
        o.append('</hh:fontfaces><hh:borderFills itemCnt="%d">' % len(self.fills))
        for (left, right, top, bottom, brush), i in sorted(self.fills.items(), key=lambda kv: kv[1]):
            o.append('<hh:borderFill id="%d" threeD="0" shadow="0" centerLine="NONE" breakCellSeparateLine="0">'
                     '<hh:slash type="NONE" Crooked="0" isCounter="0"/><hh:backSlash type="NONE" Crooked="0" isCounter="0"/>' % i)
            for name, side in (('left', left), ('right', right), ('top', top), ('bottom', bottom)):
                kind, width, color = (tuple(side or ('NONE', '0.1')) + ('#000000',))[:3]
                o.append('<hh:%sBorder type="%s" width="%s mm" color="%s"/>' % (name, kind, width, color))
            o.append('<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>')
            if brush:
                o.append('<hc:fillBrush><hc:winBrush faceColor="%s" hatchColor="#000000" alpha="0"/></hc:fillBrush>' % brush)
            o.append('</hh:borderFill>')
        o.append('</hh:borderFills><hh:charProperties itemCnt="%d">' % len(self.chars))
        seven = lambda tag, v: '<hh:%s %s/>' % (tag, ' '.join('%s="%d"' % (k, v) for k in LKEY))
        for (font, height, bold, color, gap), i in sorted(self.chars.items(), key=lambda kv: kv[1]):
            o.append('<hh:charPr id="%d" height="%d" textColor="%s" shadeColor="none" useFontSpace="0" useKerning="0" '
                     'symMark="NONE" borderFillIDRef="2">' % (i, height, color))
            o.append(seven('fontRef', font) + seven('ratio', 100) + seven('spacing', gap) + seven('relSz', 100) + seven('offset', 0))
            if bold:
                o.append('<hh:bold/>')
            o.append('<hh:underline type="NONE" shape="SOLID" color="#000000"/><hh:strikeout shape="NONE" color="#000000"/>'
                     '<hh:outline type="NONE"/><hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/></hh:charPr>')
        o.append('</hh:charProperties><hh:tabProperties itemCnt="%d"><hh:tabPr id="0" autoTabLeft="0" autoTabRight="0"/>'
                 '<hh:tabPr id="1" autoTabLeft="1" autoTabRight="0"/><hh:tabPr id="2" autoTabLeft="0" autoTabRight="1"/>'
                 '%s</hh:tabProperties><hh:numberings itemCnt="1"><hh:numbering id="1" start="0">' % (
                     3 + len(self.tabs), ''.join(RIGHT_TAB % (i, UNITCHAR, pos, pos * 2) for pos, i in self.tabs.items())))
        heads = [('DIGIT', '^1.'), ('HANGUL_SYLLABLE', '^2.'), ('DIGIT', '^3)'), ('HANGUL_SYLLABLE', '^4)'), ('DIGIT', '(^5)'),
                 ('HANGUL_SYLLABLE', '(^6)'), ('CIRCLED_DIGIT', '^7'), ('CIRCLED_HANGUL_SYLLABLE', '^8'), ('HANGUL_JAMO', ''),
                 ('ROMAN_SMALL', '')]
        for lv, (fmt, body) in enumerate(heads):
            o.append('<hh:paraHead start="1" level="%d" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" '
                     'textOffsetType="PERCENT" textOffset="50" numFormat="%s" charPrIDRef="4294967295" checkable="0"%s' % (
                         lv + 1, fmt, '>%s</hh:paraHead>' % body if body else '/>'))
        o.append('</hh:numbering></hh:numberings><hh:paraProperties itemCnt="%d">' % len(self.paras))
        for (align, left, indent, prev, nxt, line, keep, word, tab), i in sorted(self.paras.items(), key=lambda kv: kv[1]):
            o.append('<hh:paraPr id="%d" tabPrIDRef="%d" condense="0" fontLineHeight="0" snapToGrid="1" '
                     'suppressLineNumbers="0" checked="0"><hh:align horizontal="%s" vertical="BASELINE"/>'
                     '<hh:heading type="NONE" idRef="0" level="0"/><hh:breakSetting breakLatinWord="KEEP_WORD" '
                     'breakNonLatinWord="%s" widowOrphan="0" keepWithNext="%d" keepLines="0" pageBreakBefore="0" '
                     'lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/>' % (i, tab, align, word, keep))
            # 문단 여백은 두 번 적는다: 새 단위를 아는 한글은 값 그대로, 모르는 한글은 두 배 값
            block = lambda k: ('<hh:margin><hc:intent value="%d" unit="HWPUNIT"/><hc:left value="%d" unit="HWPUNIT"/>'
                               '<hc:right value="0" unit="HWPUNIT"/><hc:prev value="%d" unit="HWPUNIT"/>'
                               '<hc:next value="%d" unit="HWPUNIT"/></hh:margin><hh:lineSpacing type="PERCENT" value="%d" '
                               'unit="HWPUNIT"/>' % (indent * k, left * k, prev * k, nxt * k, line))
            o.append('<hp:switch><hp:case hp:required-namespace="%s">%s</hp:case><hp:default>%s</hp:default></hp:switch>'
                     '<hh:border borderFillIDRef="2" offsetLeft="0" offsetRight="0" offsetTop="0" offsetBottom="0" '
                     'connect="0" ignoreMargin="0"/></hh:paraPr>' % (UNITCHAR, block(1), block(2)))
        o.append('</hh:paraProperties><hh:styles itemCnt="1"><hh:style id="0" type="PARA" name="바탕글" engName="Normal" '
                 'paraPrIDRef="0" charPrIDRef="0" nextStyleIDRef="0" langID="1042" lockForm="0"/></hh:styles></hh:refList>'
                 '<hh:compatibleDocument targetProgram="HWP201X"><hh:layoutCompatibility/></hh:compatibleDocument>'
                 '<hh:docOption><hh:linkinfo path="" pageInherit="0" footnoteInherit="0"/></hh:docOption>'
                 '<hh:trackchageConfig flags="56"/></hh:head>')
        return ''.join(o)


# ───────────────────────── 본문 ─────────────────────────

NOTE_PR = ('<hp:footNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/>'
           '<hp:noteLine length="-1" type="SOLID" width="0.12 mm" color="#000000"/>'
           '<hp:noteSpacing betweenNotes="283" belowLine="567" aboveLine="850"/><hp:numbering type="CONTINUOUS" newNum="1"/>'
           '<hp:placement place="EACH_COLUMN" beneathText="0"/></hp:footNotePr>'
           '<hp:endNotePr><hp:autoNumFormat type="DIGIT" userChar="" prefixChar="" suffixChar=")" supscript="0"/>'
           '<hp:noteLine length="14692344" type="SOLID" width="0.12 mm" color="#000000"/>'
           '<hp:noteSpacing betweenNotes="0" belowLine="567" aboveLine="850"/><hp:numbering type="CONTINUOUS" newNum="1"/>'
           '<hp:placement place="END_OF_DOCUMENT" beneathText="0"/></hp:endNotePr>')
SUBLIST = ('<hp:subList id="" textDirection="HORIZONTAL" lineWrap="BREAK" vertAlign="%s" linkListIDRef="0" '
           'linkListNextIDRef="0" textWidth="0" textHeight="0" hasTextRef="0" hasNumRef="0">')
NUM_HERE = '<hp:ctrl><hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT" sideChar="-"/></hp:ctrl>'
NUM_FROM_1 = '<hp:ctrl><hp:newNum num="1" numType="PAGE"/></hp:ctrl>'
P_OPEN = '<hp:p id="0" paraPrIDRef="%d" styleIDRef="0" pageBreak="%d" columnBreak="0" merged="0">'


def cell(paras, span=1, shade=None, valign='CENTER', header=0, min_h=0, bare=False, rspan=1):
    """표의 칸 하나. paras 는 [(글자, 글자 모양 번호, 문단 모양 번호, 글자 크기 pt)].
    min_h 는 칸의 가장 작은 높이(HWPUNIT), bare 면 테두리 없는 칸, rspan 은 아래로 합친 행 수."""
    return dict(paras=paras, span=span, shade=shade, valign=valign, header=header, min_h=min_h, bare=bare, rspan=rspan)


class Maker:
    def __init__(self, preset, margins, pagenum, wide=False, frame=None, flex=None):
        self.P = preset
        self.paper = PAPER[::-1] if wide else PAPER
        self.wide, self.frame = wide, frame
        self.flex = flex or {}                                    # 남는 높이를 나눠 가진 빈 줄·표: {차례: 높이}
        self.nflex = 0
        self.fixed = []                                           # 높이를 정한 빈 자리 [(문단 차례, 높이)]
        self.flexes = []                                          # [(문단 차례, 무게)]
        self.objects, self.toc, self.toc_pages = [], [], []
        self.book = Book(preset.get('roles'))
        self.grid = dict(GRID, head=preset.get('head', GRID['head']), sides=not preset.get('open'))
        self.chips, self.hold, self.reply_at = False, False, None  # 장 제목을 번호 상자로, 다음 문단과 붙여 둘지, 회신서가 시작하는 문단
        self.m = {k: mm(v) for k, v in margins.items()}
        self.width = self.paper[0] - self.m['왼쪽'] - self.m['오른쪽']        # 글이 놓이는 폭
        self.body_h = self.paper[1] - sum(self.m[k] for k in ('위', '아래', '머리말', '꼬리말'))
        self.pagenum = pagenum
        self.ctrl = NUM_HERE if pagenum else ''                   # 다음 문단에 실을 쪽 번호 설정
        self.out, self.plain = [], []
        self.ids = 0
        self.brk = False                                          # 다음 문단을 새 쪽에서 시작
        self.counts = [0] * len(preset['levels'])
        self.base = preset['base'][None]
        self.dots = False                                         # 지금 놓는 항목을 번호 대신 ○ - · 로 (계획서의 장 바로 아래)
        self.ntables = 0

    # ── 문단
    def run(self, text, cid):
        return '<hp:run charPrIDRef="%d"><hp:t>%s</hp:t></hp:run>' % (cid, esc(text)) if text else '<hp:run charPrIDRef="%d"/>' % cid

    def add(self, inner, pid, plain=''):
        """최상위 문단 하나를 본문에 붙인다. 첫 문단에는 구역 설정(쪽 크기와 여백)을 싣는다."""
        head = ''
        if not self.out:
            head = '<hp:run charPrIDRef="0">%s</hp:run>' % self.secpr()
        if self.ctrl:
            head += '<hp:run charPrIDRef="0">%s</hp:run>' % self.ctrl
            self.ctrl = ''
        self.out.append(P_OPEN % (pid, 1 if self.brk and self.out else 0) + head + inner + '</hp:p>')
        self.brk = False
        self.plain.append(O.plain(O.TOKEN.sub('', plain)))

    def text(self, text, cid, pid, mark=''):
        """글자 문단. 기호가 있으면 기호와 글자를 칸을 나눠 싣는다 (글자만 바꿔도 기호가 남게)."""
        inner = (self.run(mark, cid) if mark else '') + self.run(text, cid)
        self.add(inner, pid, mark + text)

    def secpr(self):
        m = self.m
        o = ['<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" tabStop="8000" tabStopVal="4000" '
             'tabStopUnit="HWPUNIT" outlineShapeIDRef="1" memoShapeIDRef="0" textVerticalWidthHead="0" masterPageCnt="0">'
             '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
             '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
             '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" border="SHOW_ALL" fill="SHOW_ALL" '
             'hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
             '<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
             '<hp:pagePr landscape="%s" width="%d" height="%d" gutterType="LEFT_ONLY">'
             '<hp:margin header="%d" footer="%d" gutter="0" left="%d" right="%d" top="%d" bottom="%d"/></hp:pagePr>%s' % (
                 'NARROWLY' if self.wide else 'WIDELY', PAPER[0], PAPER[1], m['머리말'], m['꼬리말'], m['왼쪽'], m['오른쪽'], m['위'], m['아래'], NOTE_PR)]
        for kind in ('BOTH', 'EVEN', 'ODD'):
            o.append('<hp:pageBorderFill type="%s" borderFillIDRef="%d" textBorder="PAPER" headerInside="0" footerInside="0" '
                     'fillArea="PAPER"><hp:offset left="%d" right="%d" top="%d" bottom="%d"/></hp:pageBorderFill>' % (
                         (kind, self.book.fill(*[self.frame] * 4) if self.frame else 1) + (3402 if self.frame else 1417,) * 4))
        o.append('</hp:secPr><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>')
        return ''.join(o)

    # ── 표
    def tbl(self, rows, widths, style, inline, repeat=0, grow=None):
        """rows 는 cell() 들의 목록의 목록 (위나 왼쪽 칸에 합쳐져 가려진 자리는 적지 않는다). widths 는 열 폭(HWPUNIT).
        (표 XML, 미리보기 글자, 글자처럼 놓았는지)를 낸다.
        inline 이 참이면 표만 든 문단 안에 글자처럼 놓는다 (아래 글과 겹치지 않지만 쪽을 넘지 못한다).
        None 이면 예상 높이로 정한다: 본문 높이의 60% 이하면 글자처럼, 더 길면 문단에 매달아 쪽을 넘길 수 있게.
        grow 는 제목 행을 뺀 행마다 더할 높이의 목록 (쪽을 채우는 표)."""
        ncols, nrows = len(widths), len(rows)
        PAD = style.get('pad') or CELL_PAD
        grid, placed = {}, []                                     # grid[(행, 열)] = 그 자리를 차지한 칸
        for r, row in enumerate(rows):
            col, line = 0, []
            for c in row:
                while (r, col) in grid:
                    col += 1
                for i in range(c['rspan']):
                    for j in range(c['span']):
                        grid[(r + i, col + j)] = c
                line.append((col, sum(widths[col:col + c['span']]), c))
                col += c['span']
            placed.append(line)
        heights, spans = [], []
        for r, line in enumerate(placed):
            h = int((PAD[2] + PAD[3] + 1000) * 1.05)
            h = 0 if any(c['rspan'] == 1 for _, _, c in line) else h
            for col, w, c in line:
                inner = max(w - PAD[0] - PAD[1], 1000)
                need = PAD[2] + PAD[3]
                for text, _, _, size in c['paras']:
                    token = O.TOKEN.search(text)
                    if token:
                        need += self.fit_object(int(token.group(2)), inner)
                        continue
                    lines = max(1, int(math.ceil(em(text) * size * 100 / inner)))
                    need += int(lines * size * 100 * max(1.3, tallness(text) + 0.15))
                need = int(max(need, c['min_h']) * 1.05)          # 한글이 잡는 높이보다 작지 않게 5% 더
                if c['rspan'] == 1:
                    h = max(h, need)
                else:
                    spans.append((r, c['rspan'], need))
            heights.append(h + (grow[r - repeat] if grow and r >= repeat else 0))
        for r, n, need in spans:                                  # 세로로 합친 칸의 글이 넘치면 걸친 행들이 나눠 늘어난다
            lack = need - sum(heights[r:r + n])
            for i in range(r, r + n):
                heights[i] += max(0, lack) // n
        split = inline is None                                    # 본문 표: 쪽 경계에서 칸 단위로 나뉠 수 있게 적는다
        if inline is None:
            inline = sum(heights) <= self.body_h * (1 if grow else 0.6)
        outer, inner_line = style['outer'], style['inner']
        side = outer if style['sides'] else None
        top = outer if style.get('top', True) else None
        self.ids += 1
        self.ntables += 1
        total = sum(widths)
        o = ['<hp:tbl id="%d" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
             'dropcapstyle="None" pageBreak="%s" repeatHeader="%d" rowCnt="%d" colCnt="%d" cellSpacing="0" '
             'borderFillIDRef="%d" noAdjust="0"><hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" '
             'protect="0"/><hp:pos treatAsChar="%d" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
             'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
             '<hp:outMargin left="141" right="141" top="141" bottom="141"/>'
             '<hp:inMargin left="%d" right="%d" top="%d" bottom="%d"/>' % (
                 1000000000 + self.ids, 'CELL' if split else 'NONE', 1 if repeat else 0, nrows, ncols,
                 1 if style.get('frameless') else self.book.fill(side, side, top, outer), total, sum(heights), 1 if inline else 0, *PAD)]

        def edge(c, spots, rim):
            """칸의 한 변: 표의 가장자리면 rim, 테두리 없는 칸과 맞닿으면 바깥 선, 아니면 안쪽 선."""
            if c['bare']:
                return None
            if not any(at in grid for at in spots):
                return rim
            return outer if any(at in grid and grid[at]['bare'] for at in spots) else inner_line

        for r, line in enumerate(placed):
            o.append('<hp:tr>')
            for col, w, c in line:
                R, C = range(r, r + c['rspan']), range(col, col + c['span'])
                fid = self.book.fill(edge(c, [(i, col - 1) for i in R], side), edge(c, [(i, col + c['span']) for i in R], side),
                                     edge(c, [(r - 1, j) for j in C], top), edge(c, [(r + c['rspan'], j) for j in C], outer), c['shade'])
                paras = ''.join(P_OPEN % (pid, 0) + self.run(text, cid) + '</hp:p>' for text, cid, pid, _ in c['paras'])
                o.append('<hp:tc name="" header="%d" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
                         '%s%s</hp:subList><hp:cellAddr colAddr="%d" rowAddr="%d"/><hp:cellSpan colSpan="%d" rowSpan="%d"/>'
                         '<hp:cellSz width="%d" height="%d"/><hp:cellMargin left="%d" right="%d" top="%d" bottom="%d"/></hp:tc>' % (
                             c['header'], fid, SUBLIST % c['valign'], paras, col, r, c['span'], c['rspan'], w,
                             sum(heights[i] for i in R), *PAD))
            o.append('</hp:tr>')
        o.append('</hp:tbl>')
        plain = ' / '.join(' '.join(t for t, _, _, _ in c['paras']) for c in rows[0]) if rows else ''
        return ''.join(o), plain, inline

    def fit_object(self, n, room):
        """차트·그림 n 이 놓일 자리의 너비(HWPUNIT)를 적어 두고, 그때의 높이를 낸다."""
        ob = self.objects[n]
        ob['limit'] = min(ob.get('limit') or room, room)
        if 'kind' in ob:
            return O.chart_element('', ob, 0, ob['limit'])[1]
        ob['tall'] = int(self.body_h * 0.9)
        return O.picture('', ob['px'], ob['width'], 0, ob['limit'], ob['tall'])[1]

    def token(self, ob):
        """차트나 그림을 맡아 두고, 글 속에 놓을 자리 표시를 낸다 (O.embed 가 실제 개체로 바꾼다)."""
        self.objects.append(ob)
        return '\u27e6%s:%d\u27e7' % ('chart' if 'kind' in ob else 'image', len(self.objects) - 1)

    def put_table(self, rows, widths, style, inline, prev=0, next=0, repeat=0, grow=None):
        xml, plain, inline = self.tbl(rows, widths, style, inline, repeat, grow)
        # 문단에 매단 긴 표는 그 문단의 빈 줄이 표 아래에 남는다. 그 줄을 작게 둔다.
        cid = 0 if inline else self.book.char(size=5)
        pid = self.book.para('CENTER', prev=prev, next=next, line=100, keep=self.hold)
        self.add('<hp:run charPrIDRef="%d">%s<hp:t/></hp:run>' % (cid, xml), pid, plain)

    def fit_words(self, t, ratios, size, nhead):
        """좁은 열에서 낱말이 쪼개지지 않게(3-1 → 3- / 1) 열 너비를 고친다. (열 폭들, 칸 여백, 글자 크기 비율).
        모자란 열을 먼저 넓히고, 그래도 모자라면 칸 여백과 글자 크기를 조금 줄인다. 길이가 6자를 넘는 낱말은 나뉘어도 된다."""
        total = (self.width - 282) / 100.0
        s = float(sum(ratios))
        now = [total * x / s for x in ratios]
        words = [[] for _ in ratios]
        for r, row in enumerate(t['grid']):
            for k, c in row:
                if c['cols'] == 1 and c['text'] and not c.get('object'):
                    words[k] += [(min(em(w), 6.0) * 1.04, c.get('size', size)) for w in c['text'].split()]
        for side, shrink in ((510, 1), (283, 1), (142, 1), (142, 0.9), (142, 0.8)):
            least = [max([w * max(min(pt, 8), pt * shrink) for w, pt in ws] or [0]) + side / 50.0 + 0.5 for ws in words]
            if sum(least) <= total:
                break
        else:
            cut = re.compile(r'^(\d+)(교시|학년|월|반|명|회|일)$')     # 그래도 모자라면 '1교시' 를 1 / 교시 두 줄로 나눠 한 번 더
            hit = [c for row in t['grid'] for _, c in row if c['cols'] == 1 and cut.match(c['text'])]
            for c in hit:
                c['text'] = cut.sub(r'\1\n\2', c['text'])
            return self.fit_words(t, ratios, size, nhead) if hit else (self.split(ratios), None, 1)
        wide, tight = list(now), set()
        while True:
            short = [k for k in range(len(now)) if k not in tight and wide[k] < least[k] - 0.01]
            if not short:
                break
            tight.update(short)
            rest, free = total - sum(least[k] for k in tight), sum(now[k] for k in range(len(now)) if k not in tight)
            wide = [least[k] if k in tight else now[k] * rest / free for k in range(len(now))]
        return self.split(wide), None if side == 510 else (side, side) + CELL_PAD[2:], shrink

    def cards(self, c):
        """잘라 쓰는 카드(이름표, 쿠폰). 한 쪽에 cols × rows 장. 글자는 카드 폭과 높이를 넘지 않게 줄인다."""
        b, cols, per = self.book, c['cols'], c['cols'] * c['rows']
        widths = self.split([1] * cols)
        high = mm(c['height']) if c.get('height') else (self.body_h - 900) / c['rows']
        high = min(high, (self.body_h - 900) / c['rows'])
        inner = widths[0] / 100.0 - 12
        n = max(len(x) for x in c['items'])
        size = [c['size'][min(i, len(c['size']) - 1)] for i in range(n)]
        for i in range(n):                                        # 줄마다 모든 카드가 같은 크기
            longest = max([em(x[i]) for x in c['items'] if i < len(x)] or [1])
            size[i] = min(size[i], inner / max(longest * 1.08, 1))
        tall = sum(size) * 1.3 + 8
        k = min(1, high / 100.0 / tall)
        size = [max(5, int(x * k * 2) / 2.0) for x in size]
        big = max(size)
        pid = b.para('CENTER', line=130, word='KEEP_WORD')
        blank = (('', b.char('돋움', 10), pid, 10),)
        style = dict(self.grid, **(dict(outer=('DASH', '0.3'), inner=('DASH', '0.3')) if c['border'] == '점선' else BORDERS[c['border']]))
        for start in range(0, len(c['items']), per):
            part = c['items'][start:start + per]
            part = part + [None] * (-len(part) % cols)
            rows = []
            for i in range(0, len(part), cols):
                rows.append([cell([(x, b.char('돋움', size[j], size[j] == big), pid, size[j]) for j, x in enumerate(v)] if v else list(blank),
                                  min_h=int(high / 1.06)) for v in part[i:i + cols]])
            self.put_table(rows, widths, style, True)

    def split(self, ratios):
        """글 폭을 비율대로 나눈 열 폭. 합이 글 폭에 꼭 맞게 마지막 열에서 맞춘다."""
        total = self.width - 282                                  # 표 바깥 여백(좌우 141)만큼 뺀다
        s = float(sum(ratios))
        w = [int(total * r / s) for r in ratios]
        w[-1] += total - sum(w)
        return w

    # ── 제목과 머리
    def title(self, text, meta, approval=None):
        b, P = self.book, self.P
        if approval:
            return self.approval(text, meta, approval)
        kind, size = P['title']
        room = self.width / 100.0 - (8 if kind == 'plain' else 16)    # 제목이 놓일 폭(pt): 상자·줄 제목은 칸 여백만큼 좁다
        if kind == 'strips' and em(text) * 18 > room:             # 계획서의 긴 제목은 작게 줄이기보다 두 줄로
            text = '\n'.join(two_lines(text, 18, room))
        elif em(text) * 15 > room:                                # 가장 작은 글자로도 한 줄에 안 들면 낱말 사이에서 나눈다
            text = '\n'.join(two_lines(text, 15, room))
        lines = text.split('\n')
        long = max(em(x) for x in lines)
        if long * size > room:                                    # 긴 제목은 한 줄에 들도록 줄이되 15pt 아래로는 줄이지 않는다
            size = max(15, math.floor(room / long * 2) / 2.0)
        cid = b.char(P.get('title_font', '돋움'), size, True)
        if P['meta'] == 'letter':
            self.letter_head(meta)
        if kind == 'none':                                        # 공문 본문: 제목은 업무관리시스템에 적는다
            pass
        elif kind == 'plain':
            for i, x in enumerate(lines):
                self.text(x, cid, b.para('CENTER', prev=10 if P['meta'] == 'letter' and not i else 0, next=10 if x is lines[-1] else 0, line=130))
        elif kind == 'strips':
            tiny, one = b.char(size=1), b.para('CENTER', line=100)
            bar = lambda color, span: cell([('', tiny, one, 1)], span=span, shade=color, min_h=mm(1.1))
            center = b.para('CENTER', line=130, word='KEEP_WORD')
            rows = [[bar(STRIPS[0][0], 2), bar(STRIPS[0][1], 1)],
                    [cell([(x, cid, center, size) for x in lines], span=3, shade='#EFEFEF', min_h=int(len(lines) * size * 130) + mm(3))],
                    [bar(STRIPS[1][0], 1), bar(STRIPS[1][1], 2)]]
            self.put_table(rows, self.split([25, 50, 25]), dict(outer=None, inner=None, sides=False, pad=(0, 0, 0, 0)), True, next=4)
        else:
            thick = ('SOLID', '0.7')
            style = {'box': dict(outer=('SOLID', '0.5'), inner=('SOLID', '0.12'), sides=True),
                     'band': dict(outer=thick, inner=thick, sides=False),
                     'underline': dict(outer=thick, inner=thick, sides=False, top=False)}[kind]   # 아래에만 굵은 줄
            shade = '#F2F2F2' if kind == 'box' else None
            rows = [[cell([(x, cid, b.para('CENTER', line=130, word='KEEP_WORD'), size) for x in lines], shade=shade)]]
            self.put_table(rows, self.split([1]), style, True, next=4)
        if P['meta'] == 'line' and meta:
            parts = [v if k in META_BARE else '%s: %s' % (k, v) for k, v in meta.items()]
            self.text(' / '.join(parts), b.char('바탕', min(P['body'], 12)), b.para('RIGHT', prev=2, next=6, line=130))
        elif P['meta'] == 'table' and meta:
            self.meta_table(meta)

    def approval(self, text, meta, names):
        """왼쪽에 제목, 오른쪽에 결재란(이름 줄과 서명할 빈칸)."""
        b = self.book
        center = b.para('CENTER', line=130, word='KEEP_WORD')
        each = min(17.0, 78.0 / len(names))
        left = self.width / 283.465 - 1 - 8 - each * len(names)
        size, room = self.P['title'][1], left * 2.835 - 14
        while size > 14 and max(em(x) for x in two_lines(text, size, room)) * size > room:    # 제목은 두 줄까지
            size -= 1
        small, lab = b.char('돋움', 10), b.char('돋움', 10, True)
        head = [(x, b.char(self.P.get('title_font', '돋움'), size, True), center, size) for x in two_lines(text, size, room)]
        shade = self.grid['head']
        rows = [[cell(head, rspan=2, bare=True), cell([('결', lab, center, 10), ('재', lab, center, 10)], rspan=2, shade=shade)]
                + [cell([(n, small, center, 10)], shade=shade, min_h=mm(6)) for n in names],
                [cell([('', small, center, 10)], min_h=mm(14)) for _ in names]]
        self.put_table(rows, self.split([left, 8] + [each] * len(names)), dict(self.grid, frameless=True, sides=True), True, next=4)
        if meta:
            parts = [v if k in META_BARE else '%s: %s' % (k, v) for k, v in meta.items()]
            self.text(' / '.join(parts), b.char('바탕', min(self.P['body'], 12)), b.para('RIGHT', prev=2, next=6, line=130))

    def cover(self, text, c):
        """표지 한 쪽: 위에서부터 빈 자리, (작은 제목), 제목, 날짜, 학교 이름. 빈 자리가 쪽의 남은 높이를 나눠 가진다."""
        b = self.book
        center = b.para('CENTER', line=140, word='KEEP_WORD')
        self.gap('auto', 3)
        if c.get('sub'):
            self.text(c['sub'], b.char('돋움', 18), b.para('CENTER', next=10, line=140))
        size = 34
        room = self.width / 100.0 - 14
        while size > 22 and max(em(x) for x in two_lines(text, size, room)) * size > room:
            size -= 1
        thick = ('SOLID', '1.0')
        self.put_table([[cell([(x, b.char(self.P.get('title_font', '돋움'), size, True), center, size) for x in two_lines(text, size, room)], min_h=mm(38))]], self.split([1]),
                       dict(outer=thick, inner=thick, sides=False), True)
        self.gap('auto', 4)
        if c.get('date'):
            self.text(c['date'], b.char('바탕', 20), center)
        self.gap('auto', 2)
        if c.get('org'):
            self.text(c['org'], b.char(self.P.get('title_font', '돋움'), 28, True), center)
        self.gap('auto', 1)
        self.brk = True

    def contents(self, entries, pages):
        """목차 한 쪽: 제목과 쪽 번호를 점선으로 잇는다. entries 는 [(단계, 글)], pages 는 그 쪽 번호."""
        b = self.book
        self.text('목    차', b.char('돋움', 20, True), b.para('CENTER', prev=6, next=18, line=140))
        for i, (lv, text) in enumerate(entries):
            big = lv == 0
            cid = b.char('돋움' if big else '바탕', 13 if big else 12, big)
            pid = b.para('LEFT', left=0 if big else 16, prev=8 if big else 2, line=150, tab=self.width)
            num = str(pages[i]) if i < len(pages) else '0'
            self.add('<hp:run charPrIDRef="%d"><hp:t>%s<hp:tab width="1000" leader="3" type="2"/>%s</hp:t></hp:run>' % (cid, esc(text), num),
                     pid, text + ' ' + num)
        self.brk = True

    def letter_head(self, meta):
        """가정통신문의 머리 표: 로고나 학교명 | 통신명(위에 표어, 아래에 호수) | 담당·전화 등, 그 아래 주소 줄.
        로고·통신명·표어·주소는 적은 것만 들어간다. 실제 가정통신문(초등학교 네 곳 10부)의 머리 표를 따랐다."""
        b = self.book
        meta = dict(meta)
        center = b.para('CENTER', line=130, word='BREAK_WORD')
        small, lp = b.char('바탕', 10), b.para('LEFT', line=130, word='BREAK_WORD')
        line = lambda text: (text, small, center, 10)
        logo, name, motto = meta.pop('로고', None), meta.pop('통신명', '가정통신문'), meta.pop('표어', '')
        school, number, address = meta.pop('학교명', ''), meta.pop('호수', ''), meta.pop('주소', '')
        right = [('%s: %s' % (k, v), small, lp, 10) for k, v in meta.items()]
        if logo:
            left = [(self.token(dict(logo, pt=9)), small, b.para('CENTER', line=100), 10)]
            if school:
                right.insert(0, (school, b.char('돋움', 10, True), lp, 10))
        else:
            left = [(school, b.char('돋움', 13, True), center, 13)]
            if number:
                left.append(line(number))
        right = right or [('', small, lp, 10)]
        big = self.P.get('banner', 22)                            # 서식 묶음의 제목 글자는 이 머리 글자에 입힌다
        parts = [18, 47, 35] if logo else [29, 38, 33]
        room = self.width / 100.0 * parts[1] / 100 - 12           # 통신명이 한 줄에 들도록
        big = min(big, max(14, math.floor(room / em(name) * 2) / 2.0))
        middle = [line(motto)] if motto else []
        middle.append((name, b.char(self.P.get('title_font', '돋움'), big, True), center, big))
        if logo and number:
            middle.append(line(number))
        rows = [[cell(left), cell(middle), cell(right)]]
        if address:
            rows.append([cell([line(address)], span=3)])
        style = dict(outer=('SOLID', '0.5'), inner=('SOLID', '0.12'), sides=True)
        self.put_table(rows, self.split(parts), style, True, next=6)

    def meta_table(self, meta):
        """회의록의 머리 표: 짧은 항목은 한 줄에 둘씩, 긴 항목(참석자·안건 등)은 한 줄을 다 쓴다."""
        b, size = self.book, self.P['table']
        lab, val = b.char('돋움', size, True), b.char('바탕', size)
        cp, lp = b.para('CENTER', line=130, word='BREAK_WORD'), b.para('LEFT', line=130, word='BREAK_WORD')
        label = lambda k: cell([(k, lab, cp, size)], shade=self.grid['head'])
        value = lambda v, span=1: cell([(t, val, lp, size) for t in v.split('\n')], span=span)
        rows, wait = [], None
        for k, v in meta.items():
            wide = k in META_WIDE or '\n' in v or em(v) > 17
            if wide:
                if wait:
                    rows.append([label(wait[0]), value(wait[1], 3)])
                    wait = None
                rows.append([label(k), value(v, 3)])
            elif wait:
                rows.append([label(wait[0]), value(wait[1]), label(k), value(v)])
                wait = None
            else:
                wait = (k, v)
        if wait:
            rows.append([label(wait[0]), value(wait[1], 3)])
        self.put_table(rows, self.split([14, 36, 14, 36]), self.grid, True, prev=4, next=8)

    # ── 블록
    def level(self, i, bold=None):
        """i 단계의 번호를 하나 올리고 (기호, 글자 모양, 문단 모양)을 낸다. 더 깊은 단계의 번호는 처음으로 돌린다."""
        lv = self.P['levels'][i]
        if self.dots and not bold:                                # 점은 번호를 세지 않는다 (뒤에 오는 1. 이 이어 세지 않게)
            mark = DOTS[min(i - self.base, len(DOTS) - 1)]
        else:
            self.counts[i] += 1
            for j in range(i + 1, len(self.counts)):
                self.counts[j] = 0
            mark = NUMBERED[lv['mark']](self.counts[i]) if lv['mark'] in NUMBERED else lv['mark']
        mark += ' '
        heavy = lv['bold'] if bold is None else bold
        font = '돋움' if heavy else lv['font']
        cid = self.book.char(font, lv['size'], heavy)
        hang = em(mark) * lv['size']
        pid = self.book.para('JUSTIFY', left=lv['left'], indent=-hang, prev=lv['prev'] + (2 if bold else 0),
                             line=self.P['line'], keep=heavy)
        return mark, cid, pid

    def heading(self, text, which):
        i = 0 if which == 'h1' else 1
        mark, cid, pid = self.level(i, True)
        if i == 0 and self.chips:
            num, b = roman(self.counts[0]), self.book
            self.toc.append((i, num + '. ' + text, len(self.out)))
            size, one = self.P['levels'][0]['size'], b.para('CENTER', line=120, word='BREAK_WORD')
            row = [cell([(num, b.char('돋움', size, True, '#FFFFFF'), one, size)], shade=CHIP),
                   cell([(text, b.char('돋움', size, True), b.para('LEFT', left=4, line=120, word='KEEP_WORD'), size)])]
            rim = ('SOLID', '0.4', CHIP)
            self.hold = True
            self.put_table([row], self.split([11, 159]), dict(outer=rim, inner=None, sides=False, top=not self.P.get('chips')),
                           True, prev=self.P['levels'][0]['prev'] - 2 if self.P.get('chips') else 14, next=4)
            self.hold = False
        else:
            self.toc.append((i, mark + text, len(self.out)))      # 목차에 실을 제목과 문단 차례
            self.text(text, cid, pid, mark)
        self.base = self.P['base'][which]
        self.dots = which == 'h1' and bool(self.P.get('dots'))

    def snug(self, text, cid, pid, left, hang, size, font, bold):
        """마지막 줄에 한 낱말만 남을 문단은 자간을 조금(4%까지) 좁혀 윗줄에 담는다. 바꿀 것이 없으면 cid 그대로."""
        room = self.width / 100.0 - left - hang
        if O.TOKEN.search(text) or em(text) * size <= room:
            return cid
        line, n = 0.0, 1
        for w in text.split():                                    # 낱말 단위로 줄을 채워 본다
            wide = em(w) * size
            if line and line + size * 0.5 + wide > room:
                line, n = wide, n + 1
            else:
                line += (size * 0.5 if line else 0) + wide
        if n < 2 or line > size * 4:
            return cid
        need = (em(text) * size - room * (n - 1)) / (len(text) * size) * 100 + 1
        return self.book.char(font, size, bold, gap=-int(math.ceil(max(need, 1)))) if need <= 4 else cid

    def items(self, items, depth=0):
        last = len(self.P['levels']) - 1
        for it in items:
            text, kids = (it, []) if isinstance(it, str) else (it['text'], it.get('items', []))
            i = min(self.base + depth, last)
            mark, cid, pid = self.level(i)
            lv = self.P['levels'][i]
            cid = self.snug(text, cid, pid, lv['left'], em(mark) * lv['size'], lv['size'], '돋움' if lv['bold'] else lv['font'], lv['bold'])
            self.text(text, cid, pid, mark)
            self.items(kids, depth + 1)

    def gap(self, v, weight=1):
        """빈 자리. v 는 높이(mm)이거나 'auto' (쪽에 남은 높이를 'auto' 끼리 무게대로 나눠 가진다)."""
        if v == 'auto':
            h = self.flex_height(weight)
        else:                                                     # 쪽이 넘치면 share 가 정한 비율만큼 줄인다
            self.fixed.append((len(self.out), mm(v)))
            h = int(mm(v) * self.flex.get(('gap', len(self.fixed) - 1), 1))
        self.add('<hp:run charPrIDRef="%d"/>' % self.book.char(size=1), self.book.para('CENTER', next=h / 100.0, line=100))

    def flex_height(self, weight):
        self.flexes.append((len(self.out), weight))
        self.nflex += 1
        return self.flex.get(self.nflex - 1, 0)

    def chart(self, c):
        self.object(dict(c, pt=min(self.P['table'], 10)), prev=4)

    def object(self, ob, prev=4, keep=True):
        text = self.token(ob)
        self.fit_object(len(self.objects) - 1, self.width - 300)
        self.text(text, self.book.char(size=self.P['table']), self.book.para('CENTER', prev=prev, next=6, line=100, keep=keep))

    def image(self, v):
        self.object(v, keep=bool(v.get('caption')))
        if v.get('caption'):
            self.text(v['caption'], self.book.char('돋움', self.P['table']), self.book.para('CENTER', next=4, line=130))

    def paragraph(self, text, look=None):
        left, indent = self.P['p']
        look = look or {}
        size = look.get('size', self.P['body'])
        cid = self.book.char(look.get('font', '바탕'), size, look.get('bold', False), look.get('color', '#000000'))
        align = ALIGN[look['align']] if look.get('align') else 'JUSTIFY'
        if align != 'JUSTIFY':
            left = indent = 0
        pid = self.book.para(align, left=left, indent=indent, prev=3, line=self.P['line'] if size <= self.P['body'] * 1.3 else 140)
        for line in text.split('\n'):
            self.text(line, cid, pid)

    def note(self, text):
        left, size = self.P['note']
        mark = ''
        if text[:1] in '※*':
            mark, text = text[0] + ' ', text[1:].lstrip()
        else:
            mark = '※ '
        cid = self.book.char('돋움', size)
        pid = self.book.para('JUSTIFY', left=left, indent=-em(mark) * size, prev=3, line=self.P['line'])
        self.text(text, cid, pid, mark)

    def sign(self, text):
        b, P = self.book, self.P
        lines = text.split('\n')
        for i, line in enumerate(lines):
            big = i == len(lines) - 1
            # 가정통신문의 학교장 이름은 띄어 쓴다 (실물 10부 가운데 8부). 글자는 그대로 두고 자간으로 벌린다
            gap = 35 if big and P['meta'] == 'letter' and em(line) * P['sign'] * 1.35 < self.width / 100.0 else 0
            cid = b.char('돋움', P['sign'], True, gap=gap) if big else b.char('바탕', P['body'])
            self.text(line, cid, b.para('CENTER', prev=24 if i == 0 else 8, line=130))

    def reply(self, r):
        """절취선 아래 회신서: 절취선, 제목, 적을 칸, 회신 글, 날짜·보호자 서명, 받는 사람.
        모두를 테두리 없는 표 하나에 글자처럼 놓아, 회신서가 쪽 경계에서 갈라지지 않고 통째로 움직이게 한다."""
        b, P = self.book, self.P
        body, size = P['body'], P['table']
        room = self.width / 1000.0 - em(' 절 취 선 ') - 2          # 10pt 글자로 한 줄에 들어갈 폭(글자 수)
        n = max(int(room * 0.8 / 2), 4)                           # '- ' 하나는 글자 하나쯤 차지한다
        line = '✂ ' + '- ' * n + '절 취 선' + ' -' * n
        center = lambda prev=0, nxt=0: b.para('CENTER', prev=prev, next=nxt, line=130, word='BREAK_WORD')
        right = b.para('RIGHT', prev=6, line=130, word='BREAK_WORD')
        self.reply_at = len(self.out)
        self.brk = self.brk or r['page']                          # 새 쪽에 둔 회신서는 절취선이 필요 없다
        rows = [] if r['page'] else [[cell([(line, b.char('바탕', 10), center(), 10)], span=2, bare=True)]]
        rows += [[cell([(r['title'], b.char('돋움', 15, True), center(), 15)], span=2, bare=True, min_h=mm(13))]]
        lab, val = b.char('돋움', size, True), b.char('바탕', size)
        lp = b.para('LEFT', line=130, word='BREAK_WORD')
        for k, v in r['rows']:
            rows.append([cell([(k, lab, center(), size)], shade=self.grid['head'], min_h=mm(REPLY_ROW_MM)),
                         cell([(v, val, lp, size)], min_h=mm(REPLY_ROW_MM))])
        if r['tables']:                                           # 시간표처럼 고르는 표: 앞뒤 묶음과 함께 움직인다
            self.hold = True
            self.put_table(rows, self.split([24, 76]), dict(self.grid, frameless=True), True, prev=0 if r['page'] else 14, next=2)
            for t in r['tables']:
                self.table(t)
            self.hold, rows = False, []
        tail = []
        if r['text']:
            tail.append((r['text'], b.char('바탕', body), center(6), body))
        tail.append(('%s        %s:                (서명)' % (r['date'], r['from']), b.char('바탕', body), right, body))
        if r['to']:
            tail.append((r['to'], b.char('돋움', P['sign'] - 4, True), center(8), P['sign'] - 4))
        rows.append([cell(tail, span=2, bare=True, valign='TOP')])
        self.put_table(rows, self.split([24, 76]), dict(self.grid, frameless=True), True, prev=0 if r['page'] or r['tables'] else 14)

    def attach(self, a):
        """공문의 붙임: '붙임' 다음 두 칸 띄우고 첨부물 이름. 둘 이상이면 번호를 매기고, 다음 줄은 빈칸(타)으로
        '붙임  ' 폭(반각 6칸)만큼 띄워 번호를 맞춘다 (시행규칙 제4조제4항). 업무관리시스템에 붙여 넣어도 줄이 그대로다."""
        b, size = self.book, self.P['body']
        cid = b.char('바탕', size)
        many = len(a) > 1
        for i, text in enumerate(a):
            num = '%d. ' % (i + 1) if many else ''
            lead = '붙임  ' if i == 0 else ' ' * max(1, 7 - len(str(i + 1)))
            pid = b.para('JUSTIFY', prev=8 if i == 0 else 1, line=self.P['line'])
            self.text(text, cid, pid, lead + num)

    def consent(self, boxes):
        for what, rows in boxes:
            self.consent_box(what, rows)

    def consent_box(self, what, rows):
        """개인정보(민감정보) 수집·이용 동의 칸: 제목 줄, 알릴 것 네 가지, 동의 여부."""
        b, size = self.book, self.P['table']
        lab, val = b.char('돋움', size, True), b.char('바탕', size)
        mid, left = b.para('CENTER', line=130, word='BREAK_WORD'), b.para('LEFT', line=130, word='KEEP_WORD')
        out = [[cell([('%s 수집·이용 동의' % what, lab, mid, size)], span=2, shade=self.grid['head'])]]
        out += [[cell([(k, lab, mid, size)], shade=self.grid['head']), cell([(x, val, left, size) for x in v.split('\n')])] for k, v in rows]
        out.append([cell([('위와 같이 %s를 수집·이용하는 데 동의합니까?      □ 동의함      □ 동의하지 않음' % what, val, mid, size)], span=2, min_h=mm(8))])
        self.put_table(out, self.split([24, 76]), dict(self.grid, sides=True), True, prev=8, next=4)

    def confirm(self, c):
        """신청서·동의서의 끝: 확인 글, 날짜, 신청인 서명, 받는 사람. 테두리 없는 표 하나에 묶어 쪽 경계에서 갈라지지 않게 한다."""
        b, P = self.book, self.P
        body = P['body']
        center = lambda prev=0: b.para('CENTER', prev=prev, line=130, word='BREAK_WORD')
        right = b.para('RIGHT', prev=6, line=130, word='BREAK_WORD')
        left = b.para('LEFT', prev=8, line=130, word='BREAK_WORD')
        paras = []
        if c['text']:
            paras.append((c['text'], b.char('바탕', body), center(), body))
        paras.append((c['date'], b.char('바탕', body), center(6), body))
        for who in c['from']:
            paras.append(('%s:                    (서명)' % who, b.char('바탕', body), right, body))
        if c['to']:
            paras.append((c['to'], b.char('돋움', P['sign'], True), left, P['sign']))
        self.put_table([[cell(paras, bare=True, valign='TOP')]], self.split([1]), dict(self.grid, frameless=True), True, prev=8)

    def table(self, t):
        """t['grid'] 는 행마다 [(열, 칸)] (check_table 이 자리를 셈해 둔 것). 앞의 t['nhead'] 행이 제목 행."""
        b, size = self.book, t.get('size', self.P['table'])
        grid, nhead, ncols = t['grid'], t['nhead'], t['ncols']
        single = [[(r, c) for r, row in enumerate(grid) for col, c in row if col == k and c['cols'] == 1] for k in range(ncols)]
        aligns = t.get('align')
        if aligns:
            aligns = [ALIGN[a] for a in aligns]
        else:                                                     # 긴 글은 왼쪽, 금액·수량은 오른쪽, 나머지는 가운데
            aligns = []
            for k in range(ncols):
                col = [c['text'] for r, c in single[k] if r >= nhead and c['text'] and not c.get('bold')]
                if col and max(em(line) for v in col for line in v.split('\n')) > 13:
                    aligns.append('LEFT')
                elif col and all(looks_amount(v) for v in col):
                    aligns.append('RIGHT')
                else:
                    aligns.append('CENTER')
            side = [k for k in range(ncols) if aligns[k] != 'RIGHT' and k]
            if ncols >= 3 and (t.get('headcol') or nhead and any(k == 0 and not c['text'] for k, c in grid[0])):
                said = [line for k in side for r, c in single[k] if r >= nhead for line in c['text'].split('\n')]
                if said and max(em(x) for x in said) <= 20 and not any(re.match(r'\s*[-·•○]\s', x) for x in said):
                    for k in side:                                # 견주어 보는 표: 열마다 왼쪽·가운데가 섞이지 않게
                        aligns[k] = 'CENTER'
        widths = t.get('widths')
        if not widths:                                            # 열마다 가장 긴 글에 맞추되 너무 좁거나 넓지 않게
            widths = []
            for k in range(ncols):
                longest = max([em(line) for _, c in single[k] for line in c['text'].split('\n')] or [4])
                widths.append(min(max(longest, 4), 24) + 2)
        spread, pad, shrink = self.fit_words(t, widths, size, nhead)
        minh, out = t.get('minh'), []
        for r, row in enumerate(grid):
            line = []
            for k, c in row:
                top = r < nhead
                label = top or (t.get('headcol') and k == 0)
                wide = c['cols'] > 1 and not looks_amount(c['text'])
                align = ALIGN[c['align']] if c.get('align') else 'CENTER' if label or wide else aligns[k]
                pid = b.para(align, line=130, word='BREAK_WORD')
                pt = c.get('size', size)
                if shrink < 1:
                    pt = max(min(pt, 8), int(pt * shrink * 2) / 2.0)
                cid = b.char(t.get('font') or ('돋움' if label or c.get('bold') else '바탕'), pt, label or c.get('bold', False), c.get('color', '#000000'))
                paras = [(x, cid, pid, pt) for x in c['text'].split('\n')] if c['text'] or not c.get('object') else []
                if c.get('object'):
                    paras.insert(0, (self.token(dict(c['object'], pt=min(size, 9))), cid, b.para('CENTER', line=100), pt))
                h = 0 if top or not minh else mm(minh[r - nhead] if isinstance(minh, list) else minh)
                line.append(cell(paras, span=c['cols'], rspan=c['rows'], shade=c.get('shade') or (self.grid['head'] if label else None),
                                 valign=VALIGN[c.get('valign', '가운데')], header=1 if top else 0, min_h=h if c['rows'] == 1 else 0))
            out.append(line)
        grow = None
        if t.get('fill'):
            parts = [0.3 if len(row) == 1 and row[0][1]['cols'] == ncols else 1.0 for row in grid[nhead:]]   # 한 줄을 통째로 합친 행은 덜 늘린다
            room = self.flex_height(1)
            grow = [int(room * x / sum(parts)) for x in parts]
        style = dict(self.grid, **BORDERS[t.get('border', '기본')])
        if pad:
            style['pad'] = pad
        self.put_table(out, spread, style, None, prev=4, next=4, repeat=nhead, grow=grow)

    def section(self):
        if not self.out:
            self.text('', 0, 0)
        return '%s<hs:sec %s>%s</hs:sec>' % (XML, NS, ''.join(self.out))


def looks_amount(v):
    s = v.replace(',', '').replace(' ', '')
    for tail in ('원', '명', '개', '권', '회', '%'):
        if s.endswith(tail):
            s = s[:-len(tail)]
    return bool(s) and s.replace('.', '', 1).lstrip('-').isdigit() and (',' in v or len(s) >= 4)


# ───────────────────────── 원고 검사 ─────────────────────────

def as_text(v, where):
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        raise SpecError('%s: 글자가 와야 하는데 %s 이(가) 왔습니다.' % (where, kind_name(v)))
    return v if isinstance(v, str) else ('%d' % v if float(v).is_integer() else str(v))


def kind_name(v):
    return {dict: '묶음({})', list: '목록([])', bool: '참/거짓', type(None): '빈 값(null)'}.get(type(v), type(v).__name__)


def check_items(items, where):
    if not isinstance(items, list) or not items:
        raise SpecError('%s: items 는 하나 이상의 항목이 든 목록이어야 합니다.' % where)
    out = []
    for i, it in enumerate(items):
        at = '%s의 %d번째 항목' % (where, i + 1)
        if isinstance(it, dict):
            extra = set(it) - {'text', 'items'}
            if extra or 'text' not in it:
                raise SpecError('%s: 항목은 글자이거나 {"text": …, "items": […]} 꼴이어야 합니다.' % at)
            node = {'text': as_text(it['text'], at)}
            if 'items' in it:
                node['items'] = check_items(it['items'], at)
            out.append(node)
        else:
            out.append(as_text(it, at))
    return out


CELL_KEYS = {'text', 'cols', 'rows', 'bold', 'align', 'valign', 'shade', 'size', 'color', 'image', 'width', 'chart'}


def number(v, lo, hi, where, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise SpecError('%s: %s 은(는) %s에서 %s 사이의 수여야 합니다.' % (where, what, lo, hi))
    return v


def color(v, where, what):
    if not isinstance(v, str) or not re.match(r'#[0-9A-Fa-f]{6}$', v):
        raise SpecError('%s: %s 은(는) #F2F2F2 같은 꼴이어야 합니다.' % (where, what))
    return v.upper()


def check_image(v, where, base, width=None, caption=None):
    path = v if isinstance(v, str) else ''
    if not path:
        raise SpecError('%s: image 는 그림 파일의 경로여야 합니다.' % where)
    path = path if os.path.isabs(path) else os.path.join(base or os.getcwd(), path)
    _, _, w, h = O.read_picture(path)
    return {'file': path, 'px': (w, h), 'width': number(width, 5, 260, where, '그림의 width(mm)') if width is not None else min(100, w / 4.0 if w >= 80 else 20),
            'caption': as_text(caption, where) if caption is not None else ''}


def check_cell(v, where, base):
    """표의 칸: 글자이거나 {"text": …, "cols": 가로로 합칠 열 수, "rows": 세로로 합칠 행 수, …}."""
    if not isinstance(v, dict):
        return {'text': as_text(v, where), 'cols': 1, 'rows': 1}
    extra = set(v) - CELL_KEYS
    if extra:
        raise SpecError('%s: 칸에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 text, cols, rows, bold, align, valign, shade, size, color, image, width, chart 입니다.' % (
            where, ', '.join(sorted(extra))))
    out = {'text': as_text(v.get('text', ''), where)}
    for k, name in (('cols', '가로로 합칠 열 수'), ('rows', '세로로 합칠 행 수')):
        n = v.get(k, 1)
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise SpecError('%s: %s(%s)는 1 이상의 정수여야 합니다.' % (where, k, name))
        out[k] = n
    if v.get('align') is not None and v['align'] not in ALIGN or v.get('valign') is not None and v['valign'] not in VALIGN:
        raise SpecError('%s: align 은 left, center, right, valign 은 top, center, bottom 가운데 하나입니다.' % where)
    for k in ('align', 'valign', 'bold'):
        if v.get(k) is not None:
            out[k] = v[k]
    if v.get('size') is not None:
        out['size'] = number(v['size'], 5, 120, where, '칸의 size(pt)')
    for k in ('shade', 'color'):
        if v.get(k):
            out[k] = color(v[k], where, '칸의 ' + k)
    if v.get('image'):
        out['object'] = check_image(v['image'], where, base, v.get('width'))
    elif v.get('chart'):
        out['object'] = O.check_chart(v['chart'], where)
    return out


def lay_cells(rows, ncols, where, base):
    """칸들의 자리를 셈한다: 행마다 [(열, 칸)]. 합쳐져 가려진 자리는 적지 않거나 null 로 적는다."""
    taken, out = {}, []
    for r, row in enumerate(rows):
        at = '%s의 %d번째 행' % (where, r + 1)
        cells = [None if v is None else check_cell(v, at, base) for v in row]
        aligned, line, col = None in cells, [], 0                 # null 을 적은 행은 자리마다 하나씩 적은 것으로 본다
        for i, c in enumerate(cells):
            if aligned:
                col = i
                if c is None:
                    if (r, col) not in taken:
                        raise SpecError('%s %d번째 칸: null 은 합친 칸에 가려진 자리에만 적습니다. 빈칸은 "" 로 적습니다.' % (at, i + 1))
                    continue
            while (r, col) in taken and not aligned:
                col += 1
            spots = [(r + a, col + b) for a in range(c['rows']) for b in range(c['cols'])]
            clash = next((x for x in spots if x in taken), None)
            if clash or col + c['cols'] > ncols or r + c['rows'] > len(rows):
                why = ('이미 합친 칸이 차지한 자리입니다' if clash else '표의 %d열을 넘습니다' % ncols if col + c['cols'] > ncols
                       else '아래로 합칠 행이 모자랍니다 (%d행 표)' % len(rows))
                raise SpecError('%s: "%s" 칸이 놓일 %d번째 열부터 %d칸×%d행은 %s. 합친 칸에 가려진 자리는 행에 적지 않습니다.' % (
                    at, c['text'][:12], col + 1, c['cols'], c['rows'], why))
            taken.update((x, c) for x in spots)
            line.append((col, c))
            col += c['cols']
        lack = [k + 1 for k in range(ncols) if (r, k) not in taken]
        if lack:
            raise SpecError('%s: 칸이 모자랍니다. 표는 %d칸인데 %s번째 열이 비었습니다 (위에서 합쳐 내려온 칸은 빼고 나머지를 모두 적습니다).' % (
                at, ncols, ', '.join(map(str, lack))))
        out.append(line)
    return out


def check_table(t, where, base=None):
    if not isinstance(t, dict):
        raise SpecError('%s: table 은 {"head": […], "rows": [[…]]} 꼴이어야 합니다.' % where)
    known = ('head', 'rows', 'widths', 'align', 'headcol', 'minh', 'size', 'border', 'fill', 'font')
    extra = set(t) - set(known)
    if extra:
        raise SpecError('%s: 표에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (where, ', '.join(sorted(extra)), ', '.join(known)))
    head, rows = t.get('head'), t.get('rows', [])
    if head is not None and (not isinstance(head, list) or not head):
        raise SpecError('%s: head 는 제목 칸들의 목록이어야 합니다 (제목이 두 줄이면 목록의 목록).' % where)
    if not isinstance(rows, list) or any(not isinstance(r, list) for r in rows):
        raise SpecError('%s: rows 는 행들의 목록이고, 행은 칸들의 목록이어야 합니다.' % where)
    if not head and not rows:
        raise SpecError('%s: 표에 head 도 rows 도 없습니다.' % where)
    heads = [] if not head else head if all(isinstance(h, list) for h in head) else [head]
    size_of = lambda row: sum(v.get('cols', 1) if isinstance(v, dict) and isinstance(v.get('cols', 1), int) else 1 for v in row if v is not None or None in row)
    first = (heads + rows)[0]
    ncols = len(first) if None in first else size_of(first)
    if ncols == 0:
        raise SpecError('%s: 표의 첫 행에 칸이 없습니다.' % where)
    merged = any(isinstance(v, dict) and (v.get('cols', 1) != 1 or v.get('rows', 1) != 1) for r in heads + rows for v in r)
    for i, r in enumerate(rows):
        if not merged and len(r) != ncols:
            raise SpecError('%s: %d번째 행의 칸이 %d개인데, 표는 %d칸입니다.' % (where, i + 1, len(r), ncols))
    for v in (c for r in heads + rows for c in r):
        said = v.get('text') if isinstance(v, dict) else v
        if isinstance(said, str) and re.match(r'\s*=\s*([A-Za-z]+\(|[A-Za-z]+\d)', said):
            raise SpecError('%s: 표에 계산식(%s)을 적으면 글자 그대로 찍힙니다. 셈한 값을 적으세요.' % (where, said.strip()))
    out = {'grid': lay_cells(heads, ncols, where + '의 head', base) + lay_cells(rows, ncols, where, base), 'nhead': len(heads), 'ncols': ncols}
    if t.get('widths') is not None:
        w = t['widths']
        if not isinstance(w, list) or len(w) != ncols or any(isinstance(x, bool) or not isinstance(x, (int, float)) or x <= 0 for x in w):
            raise SpecError('%s: widths 는 0보다 큰 수 %d개여야 합니다 (열 폭의 비율).' % (where, ncols))
        out['widths'] = w
    if t.get('align') is not None:
        a = t['align']
        if not isinstance(a, list) or len(a) != ncols or any(not isinstance(x, str) or x not in ALIGN for x in a):
            raise SpecError('%s: align 은 left, center, right 가운데 하나씩 %d개여야 합니다.' % (where, ncols))
        out['align'] = a
    out['headcol'], out['fill'] = bool(t.get('headcol')), bool(t.get('fill'))
    if t.get('minh') is not None:
        h = t['minh']
        hs = h if isinstance(h, list) else [h]
        if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not 0 < x <= 250 for x in hs) or isinstance(h, list) and len(h) != len(rows):
            raise SpecError('%s: minh 는 칸의 가장 작은 높이(mm)로 0보다 크고 250 이하인 수여야 합니다. 행마다 다르면 rows 와 같은 개수(%d개)의 목록으로 적습니다.' % (where, len(rows)))
        out['minh'] = h
    if t.get('font') is not None:
        if not isinstance(t['font'], str) or not t['font'].strip():
            raise SpecError('%s: 표의 font 는 글꼴 이름(돋움, 바탕 등)이어야 합니다.' % where)
        out['font'] = t['font'].strip()
    if t.get('size') is not None:
        out['size'] = number(t['size'], 5, 60, where, '표의 size(pt)')
    if t.get('border') is not None:
        if t['border'] not in BORDERS:
            raise SpecError('%s: border 는 %s 가운데 하나입니다.' % (where, ', '.join(BORDERS)))
        out['border'] = t['border']
    return out


def check_cards(c, where):
    if not isinstance(c, dict) or not isinstance(c.get('items'), list) or not c['items']:
        raise SpecError('%s: cards 는 {"items": [["작은 줄", "큰 줄"], …], "size": [10, 40], "cols": 2, "rows": 5} 꼴입니다.' % where)
    extra = set(c) - {'items', 'cols', 'rows', 'size', 'height', 'border'}
    if extra:
        raise SpecError('%s: 카드에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 items, cols, rows, size, height, border 입니다.' % (where, ', '.join(sorted(extra))))
    out = {'items': [[as_text(x, '%s의 %d번째 카드' % (where, i + 1)) for x in (v if isinstance(v, list) else str(v).split('\n'))] for i, v in enumerate(c['items'])]}
    if any(not v for v in out['items']):
        raise SpecError('%s: 글자가 없는 카드가 있습니다.' % where)
    out['cols'], out['rows'] = c.get('cols', 2), c.get('rows', 5)
    for k in ('cols', 'rows'):
        if isinstance(out[k], bool) or not isinstance(out[k], int) or not 1 <= out[k] <= 20:
            raise SpecError('%s: %s 는 한 쪽에 놓을 카드의 가로·세로 장수(1~20)입니다.' % (where, k))
    size = c.get('size', [12, 36])
    size = size if isinstance(size, list) and size else [size]
    out['size'] = [number(x, 5, 200, where, '카드의 size(줄마다 글자 크기 pt)') for x in size]
    if c.get('height') is not None:
        out['height'] = number(c['height'], 5, 280, where, '카드의 height(mm)')
    out['border'] = c.get('border', '점선')
    if out['border'] not in BORDERS:
        raise SpecError('%s: border 는 %s 가운데 하나입니다.' % (where, ', '.join(BORDERS)))
    return out


def check_attach(a, where):
    if isinstance(a, str):
        a = [a]
    if not isinstance(a, list) or not a:
        raise SpecError('%s: attach 는 첨부물 이름 하나 이상의 목록이어야 합니다.' % where)
    return [as_text(x, '%s의 %d번째 첨부물' % (where, i + 1)) for i, x in enumerate(a)]


CONSENT = (('목적', '수집·이용 목적'), ('항목', '수집 항목'), ('기간', '보유·이용 기간'), ('거부', '동의를 거부할 권리'))


def check_consent(c, where):
    """개인정보 수집·이용 동의: 개인정보 보호법 제15조 제2항이 알리라고 한 네 가지. 모르는 것은 ○○ 로 남긴다."""
    c = {} if c is True else c
    names = {k for k, _ in CONSENT}
    more = c.get('민감') if isinstance(c, dict) else None
    if not isinstance(c, dict) or set(c) - names - {'민감'} or more is not None and (not isinstance(more, dict) or set(more) - names):
        raise SpecError('%s: consent 는 {"목적": "…", "항목": "…", "기간": "…", "거부": "…", "민감": {"항목": "…"}} 꼴입니다.' % where)
    blank = {'거부': '동의를 거부할 권리가 있습니다. (거부할 때의 불이익: ○○)'}
    rows = lambda d: [(name, as_text(d[k], '%s의 %s' % (where, k)) if d.get(k) else blank.get(k, '○○')) for k, name in CONSENT]
    out = [('개인정보', rows(c))]
    if more is not None:                                          # 건강 정보 같은 민감정보는 다른 개인정보와 따로 동의를 받는다 (같은 법 제23조)
        out.append(('민감정보', rows(dict({k: v for k, v in c.items() if k in ('목적', '기간', '거부')}, **more))))
    return out


def signer(name):
    """서명하는 사람의 이름표. (서명)과 쌍점은 도구가 찍으므로 원고에 적혀 있으면 뺀다."""
    return re.sub(r'(\s*[(（]\s*(서명|인|서명\s*또는\s*인)\s*[)）]|\s*[:：]|\s)+$', '', name) or name


def check_confirm(c, where):
    if c is True:
        c = {}
    if not isinstance(c, dict):
        raise SpecError('%s: confirm 은 {"text": …, "date": …, "from": …, "to": …} 꼴이거나 true 여야 합니다.' % where)
    extra = set(c) - {'text', 'date', 'from', 'to'}
    if extra:
        raise SpecError('%s: 확인란에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 text, date, from, to 입니다.' % (
            where, ', '.join(sorted(extra))))
    out = {}
    for key, default in (('text', '위 내용을 확인하고 신청합니다.'), ('date', '20    .     .     .'), ('to', '')):
        out[key] = as_text(c[key], '%s의 %s' % (where, key)) if c.get(key) is not None else default
    who = c.get('from', '신청인')
    who = who if isinstance(who, list) else [who]
    out['from'] = [signer(as_text(x, '%s의 from' % where)) for x in who if str(x).strip()]
    if not out['from']:
        raise SpecError('%s: 확인란의 from(서명하는 사람)은 비울 수 없습니다.' % where)
    return out


def check_reply(r, where, base=None):
    if r is True:
        r = {}
    if not isinstance(r, dict):
        raise SpecError('%s: reply 는 {"title": …, "rows": [[…]], "to": …} 꼴이거나 true 여야 합니다.' % where)
    extra = set(r) - {'title', 'rows', 'tables', 'text', 'date', 'from', 'to', 'page'}
    if extra:
        raise SpecError('%s: 회신서에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 title, rows, tables, text, date, from, to, page 입니다.' % (
            where, ', '.join(sorted(extra))))
    rows = r.get('rows', REPLY_ROWS)
    if not isinstance(rows, list) or not rows or any(not isinstance(x, list) or len(x) != 2 for x in rows):
        raise SpecError('%s: 회신서 rows 는 [이름, 적을 칸] 두 칸짜리 행들의 목록이어야 합니다.' % where)
    out = {'rows': [[as_text(a, '%s의 rows' % where), as_text(b, '%s의 rows' % where)] for a, b in rows]}
    for key, default in (('title', '회 신 서'), ('text', '위 내용을 확인하고 회신합니다.'),
                         ('date', '20    .     .     .'), ('from', '보호자'), ('to', '')):
        out[key] = as_text(r[key], '%s의 %s' % (where, key)) if r.get(key) is not None else default
    if not isinstance(r.get('page', False), bool):
        raise SpecError('%s: 회신서의 page 는 true 나 false 입니다 (true 면 새 쪽에 놓고 절취선을 긋지 않습니다).' % where)
    out['page'] = r.get('page', False)
    tables = r.get('tables', [])
    if not isinstance(tables, list):
        raise SpecError('%s: 회신서의 tables 는 표들의 목록입니다.' % where)
    out['tables'] = [check_table(t, '%s의 %d번째 표' % (where, i + 1), base) for i, t in enumerate(tables)]
    out['from'] = signer(out['from']) if out['from'].strip() else ''
    if not out['title'].strip() or not out['from'].strip():
        raise SpecError('%s: 회신서의 title 과 from 은 비울 수 없습니다.' % where)
    return out


def check_whole(spec, meta, preset):
    """문서 전체에 걸리는 것: 용지 방향, 쪽 테두리, 결재란, 표지, 목차, 장마다 새 쪽, 맞출 쪽 수."""
    out = {}
    paper = spec.get('용지', '세로')
    if paper not in ('세로', '가로'):
        raise SpecError('용지는 "세로" 나 "가로" 입니다 (A4).')
    out['wide'] = paper == '가로'
    if spec.get('장제목') not in (None, '기본', '상자'):
        raise SpecError('장제목은 "상자"(번호를 남색 상자에) 나 "기본" 입니다.')
    out['chips'] = None if spec.get('장제목') is None else spec['장제목'] == '상자'
    out['mark'] = spec.get('항목기호')
    if out['mark'] is not None and (preset != '계획서' or out['mark'] not in MARKS):
        raise SpecError('항목기호는 계획서에서만 쓰며 "○", "1.", "가." 가운데 하나입니다.')
    out['band'] = spec.get('제목띠')
    if out['band'] is not None and (preset != '계획서' or out['band'] not in BANDS):
        raise SpecError('제목띠는 계획서에서만 쓰며 "색", "검정", "없음" 가운데 하나입니다.')
    frame = spec.get('테두리')
    line, color = (frame.get('선', '두줄'), frame.get('색', '#000000')) if isinstance(frame, dict) else (frame, '#000000')
    if frame is not None and (line not in FRAMES or not re.match(r'#[0-9A-Fa-f]{6}$', str(color))):
        raise SpecError('테두리(쪽 둘레)는 %s 가운데 하나이거나 {"선": "두줄", "색": "#A8873A"} 입니다.' % ', '.join(FRAMES))
    out['frame'] = FRAMES[line] + (color,) if frame is not None else None
    names = spec.get('결재')
    if names is True:
        names = ['담당', '부장', '교감', '교장']
    if names is not None and (not isinstance(names, list) or not 1 <= len(names) <= 7):
        raise SpecError('결재는 칸 이름의 목록입니다 (예: ["담당", "부장", "교감", "교장"], 7개까지).')
    out['approval'] = [as_text(n, '결재') for n in names] if names else None
    cover = spec.get('표지')
    if cover is not None and cover is not False:
        cover = {} if cover is True else cover
        if not isinstance(cover, dict) or set(cover) - {'sub', 'date', 'org'}:
            raise SpecError('표지는 true 이거나 {"sub": "작은 제목", "date": "2027. 3.", "org": "○○초등학교"} 꼴입니다.')
        cover = {k: as_text(v, '표지의 %s' % k) for k, v in cover.items()}
        cover.setdefault('date', meta.get('날짜') or meta.get('작성일') or '')
        cover.setdefault('org', meta.get('학교명') or meta.get('기관') or '')
        if out['approval']:
            raise SpecError('표지와 결재는 함께 쓸 수 없습니다. 표지가 있으면 결재란은 본문 첫 표로 넣습니다.')
    out['cover'] = cover or ({} if cover == {} else None)
    toc = spec.get('목차')
    if toc not in (None, True, False, 1, 2):
        raise SpecError('목차는 true(장과 절) 나 1(장만) 입니다.')
    out['toc'] = 0 if not toc else 1 if toc is not True and toc == 1 else 2
    out['chapters'] = bool(spec.get('장새쪽'))
    if spec.get('쪽수') is not None:
        n = spec['쪽수']
        if isinstance(n, bool) or not isinstance(n, int) or n < 1:
            raise SpecError('쪽수는 맞출 쪽 수(1 이상의 정수)입니다.')
        out['pages'] = n
    return out


def check(spec, preset=None, style=None, base=None):
    """원고를 검사해 쓰기 좋은 꼴로 돌려준다. 잘못된 곳이 있으면 SpecError."""
    if not isinstance(spec, dict):
        raise SpecError('원고는 {"preset": …, "title": …, "body": […]} 꼴이어야 합니다.')
    known = ('preset', 'title', 'meta', 'body', '여백', '쪽번호', 'style', '용지', '테두리', '결재', '표지', '목차', '장새쪽', '장제목', '항목기호', '제목띠', '쪽수')
    extra = set(spec) - set(known)
    if extra:
        raise SpecError('원고에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (', '.join(sorted(extra)), ', '.join(known)))
    name = preset or spec.get('preset')
    if not name:
        raise SpecError('문서 종류(preset)가 없습니다. %s 가운데 하나를 적어 주세요.' % ', '.join(PRESETS))
    if name not in PRESETS:
        raise SpecError('모르는 문서 종류입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (name, ', '.join(PRESETS)))
    title = spec.get('title')
    if not isinstance(title, str) or not title.strip():
        raise SpecError('제목(title)이 없습니다.')
    meta = spec.get('meta') or {}
    if not isinstance(meta, dict):
        raise SpecError('meta 는 {"날짜": "…", "부서": "…"} 꼴이어야 합니다.')
    clean = {}
    for k, v in meta.items():
        if k == '로고' and PRESETS[name]['meta'] == 'letter':
            clean[k] = check_image(v, 'meta 의 로고', base, 18)
            continue
        if isinstance(v, list):
            v = ', '.join(as_text(x, 'meta 의 %s' % k) for x in v)
        clean[k] = as_text(v, 'meta 의 %s' % k)
    base_mm = dict(MARGIN_MM, **(LETTER_MM if PRESETS[name]['meta'] == 'letter' else {}))
    margins = dict(base_mm, **((style or {}).get('용지', {}).get('여백', {})))   # 기본값 ← 서식 묶음 ← 원고
    given = spec.get('여백') or {}
    if not isinstance(given, dict):
        raise SpecError('여백은 {"위": 20, "왼쪽": 20} 꼴이어야 합니다 (mm).')
    for k, v in given.items():
        if k not in margins:
            raise SpecError('모르는 여백 이름입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (k, ', '.join(margins)))
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 60:
            raise SpecError('여백 %s 은(는) 0에서 60 사이의 수(mm)여야 합니다.' % k)
        margins[k] = v
    pagenum = spec.get('쪽번호', PRESETS[name]['pagenum'])
    if not isinstance(pagenum, bool):
        raise SpecError('쪽번호는 true 나 false 여야 합니다.')
    whole = check_whole(spec, clean, name)
    body = spec.get('body', [])
    if not isinstance(body, list):
        raise SpecError('body 는 블록들의 목록이어야 합니다.')
    blocks = []
    for i, blk in enumerate(body):
        where = 'body 의 %d번째 블록' % (i + 1)
        if not isinstance(blk, dict):
            raise SpecError('%s: 블록은 {"p": "…"} 같은 꼴이어야 합니다.' % where)
        kinds = [k for k in blk if k in BLOCKS]
        extra = [k for k in blk if k not in BLOCKS and not any(k in names and kind in blk for kind, names in BESIDE.items())]
        if extra:
            raise SpecError('%s: 모르는 블록입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (where, ', '.join(extra), ', '.join(BLOCKS)))
        if len(kinds) != 1:
            raise SpecError('%s: 블록 하나에는 %s 가운데 하나만 적습니다.' % (where, ', '.join(BLOCKS)))
        kind = kinds[0]
        v = blk[kind]
        if kind == 'items':
            blocks.append((kind, check_items(v, where), bool(blk.get('restart'))))
        elif kind == 'table':
            blocks.append((kind, check_table(v, where, base)))
        elif kind == 'chart':
            blocks.append((kind, O.check_chart(v, where)))
        elif kind == 'image':
            blocks.append((kind, check_image(v, where, base, blk.get('width'), blk.get('caption'))))
        elif kind == 'gap':
            blocks.append((kind, v if v == 'auto' else number(v, 0, 250, where, 'gap(mm, 또는 "auto")')))
        elif kind == 'reply':
            blocks.append((kind, check_reply(v, where, base)))
        elif kind == 'attach':
            blocks.append((kind, check_attach(v, where)))
        elif kind == 'consent':
            if blocks and blocks[-1][0] in ('h1', 'h2', 'p') and isinstance(blocks[-1][1], str) and re.match(r'^(개인|민감)정보.{0,14}동의(서|란)?$', re.sub(r'[\s■□*_]', '', blocks[-1][1])):
                blocks.pop()                                      # 동의 칸에 제목 줄이 있어 같은 제목을 두 번 찍지 않는다
            blocks.append((kind, check_consent(v, where)))
        elif kind == 'confirm':
            blocks.append((kind, check_confirm(v, where)))
        elif kind == 'cards':
            blocks.append((kind, check_cards(v, where)))
        elif kind == 'pagebreak':
            if v is not True:
                raise SpecError('%s: 쪽 나눔은 {"pagebreak": true} 로 적습니다.' % where)
            blocks.append((kind, True))
        else:
            v = as_text(v, where)
            if kind in ('h1', 'h2') and not v.strip():
                raise SpecError('%s: %s 의 글자가 비어 있습니다.' % (where, kind))
            look = {k: blk[k] for k in BESIDE['p'] if kind == 'p' and blk.get(k) is not None}
            if 'size' in look:
                number(look['size'], 5, 120, where, 'size(pt)')
            if 'align' in look and look['align'] not in ALIGN:
                raise SpecError('%s: align 은 left, center, right 가운데 하나입니다.' % where)
            if 'color' in look:
                look['color'] = color(look['color'], where, 'color')
            blocks.append((kind, v, look))
    return dict(whole, preset=name, title='\n'.join(x.strip() for x in title.strip().split('\n') if x.strip()), meta=clean, margins=margins, pagenum=pagenum, blocks=blocks)


# ───────────────────────── 우리 학교 서식 묶음 ─────────────────────────

def load_style(style, base=None):
    """서식 묶음(stylepack.py 가 만든 JSON 의 경로나 dict)을 읽어 검사한다. 잘못되면 SpecError."""
    if isinstance(style, str):
        path = style if os.path.isabs(style) or not base else os.path.join(base, style)
        try:
            with open(path, encoding='utf-8-sig') as f:
                style = json.load(f)
        except OSError:
            raise SpecError('서식 묶음 파일을 열 수 없습니다: %s' % path)
        except ValueError:
            raise SpecError('서식 묶음 파일이 JSON 형식에 맞지 않습니다: %s' % path)
    if not isinstance(style, dict):
        raise SpecError('서식 묶음은 stylepack.py 가 만든 파일이어야 합니다.')
    num = lambda v, lo, hi: not isinstance(v, bool) and isinstance(v, (int, float)) and lo <= v <= hi
    part = lambda k: style[k] if isinstance(style.get(k), dict) else {}
    out = {}
    margins = part('용지').get('여백')
    if margins is not None:
        if not isinstance(margins, dict) or any(k not in MARGIN_MM or not num(v, 0, 60) for k, v in margins.items()):
            raise SpecError('서식 묶음의 여백은 %s 가운데 이름에 0에서 60 사이의 수(mm)여야 합니다.' % ', '.join(MARGIN_MM))
        out['용지'] = {'여백': margins}
    for name, lo, hi in (('본문', 6, 30), ('제목', 8, 48)):
        d = part(name)
        font, size = d.get('글꼴'), d.get('크기')
        if font is not None and (not isinstance(font, str) or not font.strip()):
            raise SpecError('서식 묶음의 %s 글꼴은 글꼴 이름이어야 합니다.' % name)
        if size is not None and not num(size, lo, hi):
            raise SpecError('서식 묶음의 %s 크기는 %d에서 %d 사이의 수(pt)여야 합니다.' % (name, lo, hi))
        if font or size:
            out[name] = {'글꼴': font.strip() if font else None, '크기': size}
    line = part('줄간격').get('값')
    if line is not None:
        if not num(line, 100, 300):
            raise SpecError('서식 묶음의 줄 간격은 100에서 300 사이의 수(%)여야 합니다.')
        out['줄간격'] = int(line)
    color = part('표제목행').get('바탕색')
    if color is not None:
        if not isinstance(color, str) or not re.match(r'#[0-9A-Fa-f]{6}$', color):
            raise SpecError('서식 묶음의 표 제목 행 바탕색은 #D9D9D9 같은 꼴이어야 합니다.')
        out['바탕색'] = color.upper()
    marks = part('항목기호').get('순서')
    if marks is not None:
        ok = isinstance(marks, list) and marks and all(
            isinstance(m, str) and (m in NUMBERED or (len(m) == 1 and not m.isalnum() and not m.isspace())) for m in marks)
        if not ok:
            raise SpecError('서식 묶음의 항목 기호 순서는 □, ○, - 같은 기호 한 글자나 %s 가운데 것들의 목록이어야 합니다.' % ', '.join(NUMBERED))
        out['기호'] = marks
    return out


def styled(preset, style):
    """문서 종류의 기본 모양 위에 서식 묶음의 값을 덮어쓴 모양을 낸다. 서식 묶음에 없는 값은 기본값 그대로다."""
    if not style:
        return preset
    P = copy.deepcopy(preset)
    if P.get('dots'):                                             # 학교 서식이 있으면 교육청 모양(색 띠, 번호 상자, ○)을 섞지 않는다
        P.update(title=('band', 22), chips=False, dots=False)
    body = style.get('본문', {})
    if body.get('글꼴'):
        P['roles'] = {'바탕': body['글꼴']}
    if body.get('크기'):                                           # 본문 크기에 맞춰 항목·표·참고 글도 같은 비율로
        f = body['크기'] / float(P['body'])
        fit = lambda v: round(v * f * 2) / 2.0
        for lv in P['levels']:
            lv['size'], lv['left'] = fit(lv['size']), fit(lv['left'])
        P['p'] = (fit(P['p'][0]), fit(P['p'][1]))
        P['note'] = (fit(P['note'][0]), fit(P['note'][1]))
        P['table'], P['sign'], P['body'] = fit(P['table']), fit(P['sign']), body['크기']
    title = style.get('제목', {})
    if title.get('글꼴'):
        P['title_font'] = title['글꼴']
    if title.get('크기'):
        if P['meta'] == 'letter':                                 # 가정통신문에서 가장 큰 글자는 머리 표의 "가정통신문"
            P['banner'] = min(title['크기'], 30)
        else:
            P['title'] = (P['title'][0], title['크기'])
    if style.get('줄간격'):
        P['line'] = style['줄간격']
    if style.get('바탕색'):
        P['head'] = style['바탕색']
    if style.get('기호'):                                          # 앞 단계부터 견본의 기호로, 남는 단계는 겹치지 않게
        marks = style['기호'][:len(P['levels'])]
        spare = [m for m in ['-', '·', '▪', '◦', '▫'] + [lv['mark'] for lv in P['levels']] if m not in marks]
        for i, lv in enumerate(P['levels']):
            if i < len(marks):
                lv['mark'] = marks[i]
            elif lv['mark'] in marks or lv['mark'] in [x['mark'] for x in P['levels'][:i]]:
                lv['mark'] = next(m for m in spare if m not in [x['mark'] for x in P['levels'][:i]])
    return P


# ───────────────────────── 꾸러미 ─────────────────────────

def package(title, header, section, plain):
    hpf = ('%s<opf:package %s version="" unique-identifier="" id=""><opf:metadata><opf:title>%s</opf:title>'
           '<opf:language>ko</opf:language><opf:meta name="creator" content="text"/><opf:meta name="subject" content="text"/>'
           '<opf:meta name="description" content="text"/><opf:meta name="lastsaveby" content="text"/>'
           '<opf:meta name="keyword" content="text"/></opf:metadata><opf:manifest>'
           '<opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>'
           '<opf:item id="section0" href="Contents/section0.xml" media-type="application/xml"/>'
           '<opf:item id="settings" href="settings.xml" media-type="application/xml"/></opf:manifest><opf:spine>'
           '<opf:itemref idref="header" linear="yes"/><opf:itemref idref="section0" linear="yes"/></opf:spine>'
           '</opf:package>' % (XML, NS, esc(title.replace('\n', ' ')[:80])))
    pkg = 'http://www.hancom.co.kr/hwpml/2016/meta/pkg#'
    rdf = ('%s<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="">'
           '<ns0:hasPart xmlns:ns0="%s" rdf:resource="Contents/header.xml"/></rdf:Description>'
           '<rdf:Description rdf:about="Contents/header.xml"><rdf:type rdf:resource="%sHeaderFile"/></rdf:Description>'
           '<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="%s" rdf:resource="Contents/section0.xml"/></rdf:Description>'
           '<rdf:Description rdf:about="Contents/section0.xml"><rdf:type rdf:resource="%sSectionFile"/></rdf:Description>'
           '<rdf:Description rdf:about=""><rdf:type rdf:resource="%sDocument"/></rdf:Description></rdf:RDF>' % (
               XML, pkg, pkg, pkg, pkg, pkg))
    return [('mimetype', 'application/hwp+zip'),
            ('version.xml', '%s<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" '
                            'tagetApplication="WORDPROCESSOR" major="5" minor="1" micro="1" buildNumber="0" os="1" '
                            'xmlVersion="1.5" application="hwpxin" appVersion="1, 0, 0, 0"/>' % XML),
            ('Contents/header.xml', header),
            ('Contents/section0.xml', section),
            ('Preview/PrvText.txt', '\r\n'.join(plain)[:1000]),
            ('settings.xml', '%s<ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                             'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"><ha:CaretPosition listIDRef="0" '
                             'paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>' % XML),
            ('META-INF/container.rdf', rdf),
            ('Contents/content.hpf', hpf),
            ('META-INF/container.xml', '%s<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" '
                                       'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"><ocf:rootfiles>'
                                       '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>'
                                       '<ocf:rootfile full-path="Preview/PrvText.txt" media-type="text/plain"/>'
                                       '<ocf:rootfile full-path="META-INF/container.rdf" media-type="application/rdf+xml"/>'
                                       '</ocf:rootfiles></ocf:container>' % XML),
            ('META-INF/manifest.xml', '%s<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>' % XML)]


def build(spec, out_path, preset=None, style=None, base=None):
    """원고(dict)로 out_path 에 .hwpx 를 만든다. 같은 원고는 언제나 같은 파일이 된다.
    style 은 우리 학교 서식 묶음(경로나 dict). 주지 않으면 원고의 "style" 을 쓰고, 상대 경로는 base 폴더에서 찾는다.
    원고가 잘못되면 SpecError. 돌려주는 값은 {'preset', 'paras', 'tables'}."""
    if style is None and isinstance(spec, dict):
        style = spec.get('style')
        if style is not None and not isinstance(style, (str, dict)):
            raise SpecError('style 은 서식 묶음 파일의 경로여야 합니다.')
    style = load_style(style, base) if style is not None else None
    try:
        s = check(spec, preset, style, base)
        look = styled(PRESETS[s['preset']], style)
        if s['chips'] is None:
            s['chips'] = bool(look.get('chips'))
        if s['band']:
            look = dict(look, title=(BANDS[s['band']], look['title'][1]))
        if s['mark']:
            dots, at = MARKS[s['mark']]
            look = dict(look, dots=dots, base=dict(look['base'], h1=at))
        mk = compose(s, look)
        over, shaky = [], []
        write(s, mk, out_path)
        if s['toc']:
            mk, over, shaky = with_contents(s, look, out_path, bool((style or {}).get('줄간격')))
        elif mk.flexes:                                              # 다 놓아 본 뒤에 남는 높이를 셈해 다시 만든다
            import hwpxlib
            import layout
            flex = share(mk, hwpxlib.Document(out_path), layout)
            over = getattr(mk, 'over', [])
            if flex:
                mk = compose(s, look, flex)
                write(s, mk, out_path)
    except O.ObjectError as e:
        raise SpecError(str(e))
    flat = re.sub(r'<[^>]+>|\s', '', ''.join(mk.out))
    asks = sorted(set(re.findall(r'연락처|휴대전화|휴대폰|전화번호|생년월일|주소|주민등록번호', flat))) if s['preset'] == '신청서' and '개인정보' not in flat else []
    sick = sorted(set(re.findall(r'알레르기|지병|질병|질환|병력|복용|건강상태', flat))) if s['preset'] == '신청서' and '민감정보' not in flat else []
    info = dict(private=', '.join(asks), sick=', '.join(sick), shaky=shaky, merged=merged_texts(spec), over=over, wide=mk.wide, lost=s['title'] if s['preset'] == '자유' and not s.get('cover') and not any(isinstance(b, dict) and (b.get('size') or 0) >= 16 for b in spec.get('body') or []) and re.sub(r'\s', '', esc(s['title'])) not in flat else '', preset=s['preset'], paras=len(mk.out), tables=mk.ntables, objects=len(mk.objects))
    if s.get('pages'):
        info.update(fit_pages(out_path, s['pages']))
    elif (look['meta'] == 'letter' or s['preset'] == '신청서') and not any(k == 'pagebreak' or k == 'reply' and v['page'] for k, v in (blk[:2] for blk in s['blocks'])):
        fixed = bool(spec.get('여백') or (style or {}).get('용지', {}).get('여백'))
        info.update(one_sheet(s, look, mk, out_path, None if fixed else dict(s['margins'], **LETTER_TIGHT)))
    elif look['meta'] == 'line' and not (s['cover'] is not None or s['toc'] or s['chapters'] or mk.flexes or style or spec.get('여백') or any(b[0] == 'pagebreak' for b in s['blocks'])):
        info.update(pull_tail(s, look, out_path))
    return info


def merged_texts(spec):
    """원고의 표에서 합친 칸마다 든 글. 합치면서 내용을 빠뜨렸는지 보라고 출력에 적는다."""
    out = []
    for b in spec.get('body') or []:
        t = b.get('table') if isinstance(b, dict) else None
        for row in (t.get('rows') or []) if isinstance(t, dict) else []:
            for c in row if isinstance(row, list) else []:
                if isinstance(c, dict) and max(c.get('rows') or 1, c.get('cols') or 1) > 1 and str(c.get('text') or '').strip():
                    out.append(' / '.join(str(c['text']).split('\n')))
    return out


def compose(s, look, flex=None, toc_pages=()):
    """검사를 거친 원고 s 를 본문으로 놓는다. flex 는 남는 높이를 나눈 값, toc_pages 는 목차에 적을 쪽 번호."""
    front = s['cover'] is not None or s['toc']
    mk = Maker(look, s['margins'], s['pagenum'] and not front, s['wide'], s['frame'], flex)
    mk.chips = s['chips']
    if s['cover'] is not None:
        mk.cover(s['title'], s['cover'])
    else:
        mk.title(s['title'], s['meta'], s['approval'])
    if s['toc']:
        shown = Maker(look, s['margins'], False)                  # 제목에 붙을 번호를 미리 매겨 본다
        shown.chips = s['chips']
        for blk in s['blocks']:
            if blk[0] in ('h1', 'h2'):
                shown.heading(blk[1], blk[0])
            elif blk[0] == 'items' and shown.base < 2:
                shown.items(blk[1])
        mk.contents([(lv, t) for lv, t, _ in shown.toc if lv < s['toc']], toc_pages)
    if front:
        mk.ctrl = NUM_FROM_1 + (NUM_HERE if s['pagenum'] else '') # 표지와 목차에는 쪽 번호가 없고 본문이 1쪽이다
    mk.first = len(mk.out)
    for blk in s['blocks']:
        kind, v = blk[0], blk[1]
        if kind in ('h1', 'h2'):
            if kind == 'h1' and s['chapters'] and len(mk.out) > mk.first and mk.counts[0]:
                mk.brk = True
            mk.heading(v, kind)
        elif kind == 'p':
            mk.paragraph(v, blk[2])
        elif kind == 'items':
            if blk[2]:                                            # 번호를 처음부터 다시
                for j in range(mk.base, len(mk.counts)):
                    mk.counts[j] = 0
            mk.items(v)
        elif kind == 'pagebreak':
            mk.brk = True
        else:                                                     # table, chart, image, gap, note, sign, reply, attach, confirm
            getattr(mk, kind)(v)
    if mk.brk:                                                    # 쪽 나눔으로 끝나면 빈 문단을 새 쪽에 둔다
        mk.text('', 0, 0)
    return mk


def share(mk, doc, layout):
    """쪽 나눔 사이마다 남는 높이를 재어 'auto' 빈 자리와 쪽을 채울 표에 무게대로 나눈다. {차례: 높이(HWPUNIT)}"""
    st = layout._Styles(doc)
    tops, used, page, last = [p for p in doc.sections[0].paras], {}, 0, {}
    where = []
    for i, p in enumerate(tops):
        if i and layout.H.attr(p.open, 'pageBreak') == '1':
            page += 1
        h, tail = layout._para_metrics(p, mk.width, st)
        used[page] = used.get(page, 0) + h
        last[page] = tail
        where.append(page)
    out = {}
    mk.over = []
    for pg in sorted(set(where[i] for i, _ in mk.flexes)):        # 'auto' 가 있는 쪽은 한 쪽에 담으려는 쪽이다. 넘치면 적어 둔 빈 자리를 줄인다
        over = used[pg] - last[pg] - mk.body_h * 0.97
        mine = [(n, h) for n, (i, h) in enumerate(mk.fixed) if where[i] == pg]
        room = sum(h for _, h in mine)
        if over > 0:
            keep = max(0.2, 1 - over / float(room)) if room else 1
            for n, _ in mine:
                out[('gap', n)] = keep
            mk.over.append((pg + 1, over, over - room * (1 - keep)))
    for n, (i, weight) in enumerate(mk.flexes):
        pg = where[i]
        total = sum(w for k, w in mk.flexes if where[k] == pg)
        room = mk.body_h * 0.97 - used[pg] + last[pg]             # 어림이 조금 틀려도 넘치지 않게 3% 남긴다
        out[n] = int(max(room, 0) * weight / total)
    return out


def with_contents(s, look, path, fixed):
    """목차가 있는 문서. 목차의 쪽 번호는 한글이 다시 세지 않으므로, 글자 너비가 조금 달라도 번호가 바뀌지 않는 줄 간격을 고른다.
    fixed 면 줄 간격을 정해 준 문서라 그대로 둔다. (본문, 넘친 쪽, 그래도 흔들리는 제목들)"""
    import hwpxlib
    import layout
    best = None
    for less in (0,) if fixed else (0, 3, 6, 10, 15, 20, -4, -8):
        now = dict(look, line=look['line'] - less)
        mk = compose(s, now)
        write(s, mk, path)
        flex = share(mk, hwpxlib.Document(path), layout)
        over = getattr(mk, 'over', [])
        if flex:
            mk = compose(s, now, flex)
            write(s, mk, path)
        doc = hwpxlib.Document(path)
        pages, thin, thick = (chapter_pages(mk, doc, layout, *k) for k in ((1.0, 1.0), (0.98, 1.01), (1.03, 0.97)))
        shaky = [mk.toc[i][1] for i in range(len(pages)) if mk.toc[i][0] < s['toc'] and not thin[i] == pages[i] == thick[i]]
        if best is None or len(shaky) < len(best[3]):
            best = (now, flex, pages, shaky, over)
        if not shaky:
            break
    now, flex, pages, shaky, over = best
    mk = compose(s, now, flex, pages)
    write(s, mk, path)
    return mk, over, shaky


def chapter_pages(mk, doc, layout, width_k=1.0, body_k=1.0):
    """제목마다 본문에서 몇 쪽째인지 (본문 첫 쪽이 1)."""
    starts = [int(re.match(r'p(\d+)', a).group(1)) for a in layout.estimate(doc, width_k=width_k, body_k=body_k)[0]['starts'] if re.match(r'p\d+', a)]
    page = lambda i: sum(1 for x in starts if x <= i)
    return [page(i) - page(mk.first) + 1 for lv, _, i in mk.toc]


def write(s, mk, out_path):
    section = mk.section()
    files = package(s['title'], mk.book.xml(), section, mk.plain)
    tmp = out_path + '.tmp-hwpxin'
    try:
        with zipfile.ZipFile(tmp, 'w') as z:
            for name, data in files:
                zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                stored = name == 'mimetype'
                zi.compress_type = zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, data.encode('utf-8'), compresslevel=None if stored else zlib.Z_DEFAULT_COMPRESSION)
        if mk.objects or any(x in section for x in ('$', '**', '__')):
            O.embed(tmp, mk.objects)
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def one_sheet(s, look, mk, path, tight):
    """가정통신문은 절취선과 회신서까지 한 장이 보통이다. 여백을 먼저 줄이고, 모자라면 간격과 글자를 줄인다.
    내용이 많아 한 장이 안 되면 두 장, 그것도 안 되면 세 장처럼, 들어가는 가장 적은 장수로 둔다."""
    import hwpxlib
    import layout
    est = lambda: layout.estimate(hwpxlib.Document(path))[0]
    safe = lambda: layout.estimate(hwpxlib.Document(path), width_k=1.02, body_k=0.97)[0]['pages']      # 한글에서 조금 더 길게 나와도 들어가는가
    natural = max(est()['pages'], safe())
    if natural <= 1:
        return {}
    with open(path, 'rb') as f:
        plain = f.read()
    did, close, goal = [], None, natural
    for goal in range(1, natural):
        did, close = [], None
        if tight:
            write(s, compose(dict(s, margins=tight), look), path)
            did.append('위아래 여백을 10mm 로 줄임')
        if est()['pages'] > goal:
            out = fit_pages(path, goal).get('fit', {})
            did += out.get('한 일', [])
            close = out.get('아슬아슬함')
        if est()['pages'] <= goal:
            break
        with open(path, 'wb') as f:                               # 억지로 줄인 것은 버린다
            f.write(plain)
        did, close, goal = [], None, natural
    last = s['blocks'][-1]
    now = est()
    if now['pages'] > 1 and last[0] == 'reply' and not last[1]['page'] and 'p%d' % mk.reply_at in now['starts']:
        s = dict(s, blocks=s['blocks'][:-1] + [(last[0], dict(last[1], page=True)) + tuple(last[2:])])
        mk = compose(s, look)                                     # 회신서가 새 쪽 맨 위에 오면 절취선이 필요 없다
        write(s, mk, path)
        return one_sheet(s, look, mk, path, tight)
    return {'sheet': did, 'close': close}


def pull_tail(s, look, path):
    """마지막 쪽에 조금만 넘친 보고서·계획서는 간격을 살짝 좁혀 그 쪽을 없앤다.
    읽기 나빠질 만큼은 줄이지 않는다: 줄 간격은 15까지, 글자는 1pt 까지. 그래도 안 되면 처음 모양 그대로 둔다."""
    import hwpxlib
    import layout
    first = layout.estimate(hwpxlib.Document(path))[0]
    jumped = first['gaps'][-1][1] if s['preset'] == '계획서' and first['gaps'] else 0     # 표가 통째로 넘어가며 앞쪽에 남긴 빈 자리는 넘친 양이 아니다
    if first['pages'] < 2 or first['last_fill'] - jumped > 0.4:
        return {}
    with open(path, 'rb') as f:
        plain = f.read()
    goal, m = first['pages'] - 1, s['margins']
    near = dict(m, **{k: min(m[k], v) for k, v in (('위', 15), ('아래', 12), ('머리말', 8), ('꼬리말', 8)) if k in m})
    for what, margins, line, gap, small in (('문단 사이를 조금 좁힘', m, 5, 0.7, 0), ('위아래 여백과 문단 사이를 조금 좁힘', near, 10, 0.6, 0),
                                            ('위아래 여백과 줄 사이를 좁히고 글자를 1pt 줄임', near, 15, 0.5, 1)):
        levels = [dict(lv, prev=round(lv['prev'] * gap, 1), size=lv['size'] - small) for lv in look['levels']]
        write(s, compose(dict(s, margins=margins), dict(look, line=look['line'] - line, levels=levels, body=look['body'] - small)), path)
        if layout.estimate(hwpxlib.Document(path), width_k=1.02, body_k=0.97)[0]['pages'] <= goal:      # 한글에서 조금 더 길게 나와도 들어가는가
            return {'tail': what}
    with open(path, 'wb') as f:
        f.write(plain)
    return {}


def fit_pages(path, pages):
    """만든 문서가 어림으로 pages 쪽을 넘으면 edit_hwpx 의 fit 으로 줄인다."""
    import edit_hwpx
    import hwpxlib
    import layout
    count = lambda: sum(r['pages'] for r in layout.estimate(hwpxlib.Document(path)))
    before = count()
    if before <= pages:
        return {'pages': before}
    doc, ed = edit_hwpx.apply_ops(path, [{'op': 'fit', 'pages': pages, 'best': True}], edit_hwpx.Facts({}, {}))
    doc.save(path)
    return {'pages': count(), 'fit': ed.fit_report}


def main():
    try:
        import hwpxlib
        hwpxlib.setup_io()
    except ImportError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('spec', help="원고 파일 (.json). '-' 이면 표준 입력에서 읽는다")
    ap.add_argument('-o', '--out', required=True, help='만들 파일 (.hwpx)')
    ap.add_argument('--preset', help='문서 종류: %s (원고에 적은 것보다 앞선다)' % ', '.join(PRESETS))
    ap.add_argument('--style', help='우리 학교 서식 묶음 (stylepack.py 가 만든 .json, 원고에 적은 것보다 앞선다)')
    a = ap.parse_args()
    try:
        if a.spec == '-':
            spec = O.load_json(sys.stdin.buffer.read().decode('utf-8-sig'))
        else:
            with open(a.spec, encoding='utf-8-sig') as f:
                spec = O.load_json(f.read())
    except OSError:
        sys.exit('원고 파일을 열 수 없습니다: %s' % a.spec)
    except UnicodeDecodeError:
        sys.exit('원고 파일이 UTF-8 글자가 아닙니다: %s' % a.spec)
    except ValueError as e:
        at = ' (%d번째 줄 %d번째 글자 근처)' % (e.lineno, e.colno) if isinstance(e, json.JSONDecodeError) else ''
        sys.exit('원고 파일이 JSON 형식에 맞지 않습니다%s.' % at)
    if not a.out.lower().endswith('.hwpx'):
        sys.exit('만들 파일 이름은 .hwpx 로 끝나야 합니다: %s' % a.out)
    try:
        info = build(spec, a.out, a.preset, os.path.abspath(a.style) if a.style else None,
                     os.getcwd() if a.spec == '-' else os.path.dirname(os.path.abspath(a.spec)))
    except SpecError as e:
        sys.exit('원고를 쓸 수 없습니다. %s' % e)
    except OSError as e:
        sys.exit('파일을 쓸 수 없습니다: %s (%s)' % (a.out, e.strerror or e))
    print('만듦: %s (%s, 문단 %d개, 표 %d개%s)' % (a.out, info['preset'], info['paras'], info['tables'],
                                          ', 차트·그림 %d개' % info['objects'] if info['objects'] else ''))
    try:
        import hwpxlib
        import layout
        est = layout.estimate(hwpxlib.Document(a.out))[0]
        print('쪽 수(어림): %d쪽, 마지막 쪽이 %d%% 참' % (est['pages'], round(est['last_fill'] * 100)))
    except Exception:                                             # 어림은 덤이라 실패해도 문서는 그대로 낸다
        pass
    import hwpxlib
    hwpxlib.tell_private_spec(a.spec, a.out)
    if info['wide']:
        print('용지: A4 가로 (파일 안에는 너비 59528, 높이 84188 로 적히는 것이 맞습니다)')
    for pg, mm_over, left in info['over']:
        print('%d번째 장이 한 쪽을 %dmm 넘쳐 빈 자리(gap)를 줄였습니다.%s' % (pg, round(mm_over / 283.465), ' 그래도 %dmm 넘칩니다. 글자 크기를 줄이세요.' % round(left / 283.465) if left > 283 else ''))
    if info['private']:
        print('확인: 이 신청서는 개인정보(%s)를 받는데 개인정보 수집·이용 동의 칸이 없습니다. 필요하면 {"consent": …} 를 confirm 앞에 넣고, 보유 기간은 사용자에게 물어보세요.' % info['private'])
    if info['sick']:
        print('확인: 건강에 관한 것(%s)을 받습니다. 건강 정보는 민감정보라 따로 동의를 받아야 하니 consent 에 "민감": {"항목": "…"} 을 넣으세요.' % info['sick'])
    if info['merged']:
        print('합친 칸에 든 글 (부탁받은 내용이 다 있는지 보세요): %s%s' % (', '.join('"%s"' % x for x in info['merged'][:24]), ' …' if len(info['merged']) > 24 else ''))
    if info['shaky']:
        print('확인: 목차의 쪽 번호가 한글에서 한 쪽 다를 수 있는 곳: %s. 한글에서 열어 맞는지 봐 달라고 사용자에게 알리세요.' % ', '.join(info['shaky']))
    if info['lost']:
        print('제목 "%s" 은 문서에 찍히지 않았습니다 (자유 문서는 본문에 적은 것만 찍습니다). 보여야 하면 본문 맨 위에 {"p": …} 로 적으세요.' % info['lost'])
    if spec.get('결재'):
        print('제목 옆에 결재란을 넣었습니다. 요즘은 업무관리시스템으로 결재해 잘 쓰지 않습니다. 사용자가 부탁한 것이 아니면 원고에서 "결재" 를 빼고 다시 만드세요.')
    if info.get('tail'):
        print('마지막 쪽에 조금만 남아 %s. 사용자에게 알리세요.' % info['tail'].replace('좁힘', '좁혔습니다').replace('줄임', '줄였습니다'))
    if info.get('sheet'):
        print('장수를 줄이려고 한 일:', '; '.join(info['sheet']))
        if info.get('close'):
            print(info['close'])
    if info.get('fit'):
        print('쪽 수에 맞추려고 한 일:', '; '.join(info['fit']['한 일']))
        for k in ('아슬아슬함', '못 맞춤'):
            if info['fit'].get(k):
                print(info['fit'][k])


if __name__ == '__main__':
    main()

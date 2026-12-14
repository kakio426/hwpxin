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
CELL_PAD = (510, 510, 141, 141)                                   # 칸 안 여백: 왼쪽, 오른쪽, 위, 아래

BLOCKS = ('h1', 'h2', 'p', 'items', 'table', 'note', 'pagebreak', 'sign', 'reply', 'attach', 'confirm')
REPLY_ROWS = [['학년 반 번호', '      학년      반      번'], ['학생 이름', ''], ['보호자 이름', ''], ['보호자 연락처', '']]
REPLY_ROW_MM = 7                                                   # 회신서 칸 높이: 손으로 적을 수 있게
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
    for ch in text:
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


GRID = dict(outer=('SOLID', '0.4'), inner=('SOLID', '0.12'), sides=True, head='#E6E6E6')

# 문서 종류별 모양. 크기는 pt, 여백은 mm. 법이나 규정으로 정해진 값이 아니라 흔히 쓰는 기본값이다.
PRESETS = {
    '보고서': dict(
        line=160, body=14, title=('box', 20), meta='line', pagenum=False,
        levels=[L('□', '돋움', 15, True, 0, 12), L('○', '바탕', 14, False, 8, 4), L('-', '바탕', 13, False, 22, 2),
                L('·', '바탕', 12, False, 34, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(8, 0), note=(22, 12), table=11, sign=16),
    '개조식': dict(
        line=150, body=12, title=('underline', 16), meta='line', pagenum=False,
        levels=[L('□', '돋움', 13, True, 0, 10), L('○', '바탕', 12, False, 7, 3), L('-', '바탕', 12, False, 19, 1),
                L('·', '바탕', 11, False, 31, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(7, 0), note=(19, 11), table=10.5, sign=14),
    '계획서': dict(
        line=160, body=12, title=('band', 22), meta='line', pagenum=True,
        levels=[L('Ⅰ.', '돋움', 15, True, 0, 16), L('1.', '바탕', 13, False, 2, 6), L('가.', '바탕', 12, False, 14, 2),
                L('1)', '바탕', 12, False, 28, 1), L('가)', '바탕', 12, False, 40, 1), L('(1)', '바탕', 12, False, 52, 1),
                L('(가)', '바탕', 12, False, 64, 1), L('①', '바탕', 12, False, 76, 1), L('㉮', '바탕', 12, False, 88, 1)],
        base={None: 1, 'h1': 1, 'h2': 2}, p=(2, 12), note=(14, 11), table=11, sign=16),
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
}
META_BARE = ('날짜', '작성일', '부서', '학교명', '기관', '소속')           # 이름표 없이 값만 적는 항목
META_WIDE = ('참석자', '불참자', '안건', '회의명', '배부처')               # 회의록 표에서 한 줄을 다 쓰는 항목


# ───────────────────────── header.xml 에 실을 모양 ─────────────────────────

class Book:
    """글자 모양·문단 모양·테두리를 처음 쓸 때 등록하고 번호를 돌려준다. 같은 모양은 같은 번호다."""

    def __init__(self, roles=None):
        self.chars, self.paras, self.fills = {}, {}, {}
        self.fonts = list(FONTS)
        self.roles = dict(ROLES, **(roles or {}))
        self.fill()                                               # 1: 선 없음
        self.fill(brush='none')                                   # 2: 선 없음 (글자·문단의 기본 테두리)
        self.char()                                               # 0: 바탕글
        self.para()

    def char(self, font='바탕', size=10, bold=False, color='#000000'):
        name = self.roles.get(font, font)                         # 쓰임새 이름이 아니면 글꼴 이름 그대로
        if name not in self.fonts:
            self.fonts.append(name)
        key = (self.fonts.index(name), int(round(size * 100)), bool(bold), color)
        return self.chars.setdefault(key, len(self.chars))

    def para(self, align='JUSTIFY', left=0, indent=0, prev=0, next=0, line=160, keep=False, word='KEEP_WORD'):
        """여백과 간격은 pt. indent 가 음수면 내어쓰기."""
        key = (align, int(round(left * 100)), int(round(indent * 100)), int(round(prev * 100)), int(round(next * 100)),
               int(line), bool(keep), word)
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
                kind, width = side or ('NONE', '0.1')
                o.append('<hh:%sBorder type="%s" width="%s mm" color="#000000"/>' % (name, kind, width))
            o.append('<hh:diagonal type="SOLID" width="0.1 mm" color="#000000"/>')
            if brush:
                o.append('<hc:fillBrush><hc:winBrush faceColor="%s" hatchColor="#000000" alpha="0"/></hc:fillBrush>' % brush)
            o.append('</hh:borderFill>')
        o.append('</hh:borderFills><hh:charProperties itemCnt="%d">' % len(self.chars))
        seven = lambda tag, v: '<hh:%s %s/>' % (tag, ' '.join('%s="%d"' % (k, v) for k in LKEY))
        for (font, height, bold, color), i in sorted(self.chars.items(), key=lambda kv: kv[1]):
            o.append('<hh:charPr id="%d" height="%d" textColor="%s" shadeColor="none" useFontSpace="0" useKerning="0" '
                     'symMark="NONE" borderFillIDRef="2">' % (i, height, color))
            o.append(seven('fontRef', font) + seven('ratio', 100) + seven('spacing', 0) + seven('relSz', 100) + seven('offset', 0))
            if bold:
                o.append('<hh:bold/>')
            o.append('<hh:underline type="NONE" shape="SOLID" color="#000000"/><hh:strikeout shape="NONE" color="#000000"/>'
                     '<hh:outline type="NONE"/><hh:shadow type="NONE" color="#C0C0C0" offsetX="10" offsetY="10"/></hh:charPr>')
        o.append('</hh:charProperties><hh:tabProperties itemCnt="3"><hh:tabPr id="0" autoTabLeft="0" autoTabRight="0"/>'
                 '<hh:tabPr id="1" autoTabLeft="1" autoTabRight="0"/><hh:tabPr id="2" autoTabLeft="0" autoTabRight="1"/>'
                 '</hh:tabProperties><hh:numberings itemCnt="1"><hh:numbering id="1" start="0">')
        heads = [('DIGIT', '^1.'), ('HANGUL_SYLLABLE', '^2.'), ('DIGIT', '^3)'), ('HANGUL_SYLLABLE', '^4)'), ('DIGIT', '(^5)'),
                 ('HANGUL_SYLLABLE', '(^6)'), ('CIRCLED_DIGIT', '^7'), ('CIRCLED_HANGUL_SYLLABLE', '^8'), ('HANGUL_JAMO', ''),
                 ('ROMAN_SMALL', '')]
        for lv, (fmt, body) in enumerate(heads):
            o.append('<hh:paraHead start="1" level="%d" align="LEFT" useInstWidth="1" autoIndent="1" widthAdjust="0" '
                     'textOffsetType="PERCENT" textOffset="50" numFormat="%s" charPrIDRef="4294967295" checkable="0"%s' % (
                         lv + 1, fmt, '>%s</hh:paraHead>' % body if body else '/>'))
        o.append('</hh:numbering></hh:numberings><hh:paraProperties itemCnt="%d">' % len(self.paras))
        for (align, left, indent, prev, nxt, line, keep, word), i in sorted(self.paras.items(), key=lambda kv: kv[1]):
            o.append('<hh:paraPr id="%d" tabPrIDRef="0" condense="0" fontLineHeight="0" snapToGrid="1" '
                     'suppressLineNumbers="0" checked="0"><hh:align horizontal="%s" vertical="BASELINE"/>'
                     '<hh:heading type="NONE" idRef="0" level="0"/><hh:breakSetting breakLatinWord="KEEP_WORD" '
                     'breakNonLatinWord="%s" widowOrphan="0" keepWithNext="%d" keepLines="0" pageBreakBefore="0" '
                     'lineWrap="BREAK"/><hh:autoSpacing eAsianEng="0" eAsianNum="0"/>' % (i, align, word, keep))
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
P_OPEN = '<hp:p id="0" paraPrIDRef="%d" styleIDRef="0" pageBreak="%d" columnBreak="0" merged="0">'


def cell(paras, span=1, shade=None, valign='CENTER', header=0, min_h=0, bare=False):
    """표의 칸 하나. paras 는 [(글자, 글자 모양 번호, 문단 모양 번호, 글자 크기 pt)].
    min_h 는 칸의 가장 작은 높이(HWPUNIT), bare 면 테두리 없는 칸."""
    return dict(paras=paras, span=span, shade=shade, valign=valign, header=header, min_h=min_h, bare=bare)


class Maker:
    def __init__(self, preset, margins, pagenum):
        self.P = preset
        self.book = Book(preset.get('roles'))
        self.grid = dict(GRID, head=preset.get('head', GRID['head']))
        self.m = {k: mm(v) for k, v in margins.items()}
        self.width = PAPER[0] - self.m['왼쪽'] - self.m['오른쪽']        # 글이 놓이는 폭
        self.pagenum = pagenum
        self.out, self.plain = [], []
        self.ids = 0
        self.brk = False                                          # 다음 문단을 새 쪽에서 시작
        self.counts = [0] * len(preset['levels'])
        self.base = preset['base'][None]
        self.ntables = 0

    # ── 문단
    def run(self, text, cid):
        return '<hp:run charPrIDRef="%d"><hp:t>%s</hp:t></hp:run>' % (cid, esc(text)) if text else '<hp:run charPrIDRef="%d"/>' % cid

    def add(self, inner, pid, plain=''):
        """최상위 문단 하나를 본문에 붙인다. 첫 문단에는 구역 설정(쪽 크기와 여백)을 싣는다."""
        head = ''
        if not self.out:
            head = '<hp:run charPrIDRef="0">%s</hp:run>' % self.secpr()
            if self.pagenum:
                head += ('<hp:run charPrIDRef="0"><hp:ctrl><hp:pageNum pos="BOTTOM_CENTER" formatType="DIGIT" '
                         'sideChar="-"/></hp:ctrl></hp:run>')
        self.out.append(P_OPEN % (pid, 1 if self.brk and self.out else 0) + head + inner + '</hp:p>')
        self.brk = False
        self.plain.append(plain)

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
             '<hp:pagePr landscape="WIDELY" width="%d" height="%d" gutterType="LEFT_ONLY">'
             '<hp:margin header="%d" footer="%d" gutter="0" left="%d" right="%d" top="%d" bottom="%d"/></hp:pagePr>%s' % (
                 PAPER[0], PAPER[1], m['머리말'], m['꼬리말'], m['왼쪽'], m['오른쪽'], m['위'], m['아래'], NOTE_PR)]
        for kind in ('BOTH', 'EVEN', 'ODD'):
            o.append('<hp:pageBorderFill type="%s" borderFillIDRef="1" textBorder="PAPER" headerInside="0" footerInside="0" '
                     'fillArea="PAPER"><hp:offset left="1417" right="1417" top="1417" bottom="1417"/></hp:pageBorderFill>' % kind)
        o.append('</hp:secPr><hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>')
        return ''.join(o)

    # ── 표
    def tbl(self, rows, widths, style, inline, repeat=0):
        """rows 는 cell() 들의 목록의 목록. widths 는 열 폭(HWPUNIT). (표 XML, 미리보기 글자, 글자처럼 놓았는지)를 낸다.
        inline 이 참이면 표만 든 문단 안에 글자처럼 놓는다 (아래 글과 겹치지 않지만 쪽을 넘지 못한다).
        None 이면 예상 높이로 정한다: 본문 높이의 60% 이하면 글자처럼, 더 길면 문단에 매달아 쪽을 넘길 수 있게."""
        ncols = len(widths)
        heights, placed = [], []
        for row in rows:
            col, h, line = 0, 0, []
            for c in row:
                w = sum(widths[col:col + c['span']])
                inner = max(w - CELL_PAD[0] - CELL_PAD[1], 1000)
                need = CELL_PAD[2] + CELL_PAD[3]
                for text, _, _, size in c['paras']:
                    lines = max(1, int(math.ceil(em(text) * size * 100 / inner)))
                    need += int(lines * size * 100 * 1.3)
                h = max(h, need, c['min_h'])
                line.append((col, w, c))
                col += c['span']
            heights.append(int(h * 1.05))                         # 한글이 잡는 높이보다 작지 않게 5% 더
            placed.append(line)
        split = inline is None                                    # 본문 표: 쪽 경계에서 칸 단위로 나뉠 수 있게 적는다
        if inline is None:
            body = PAPER[1] - self.m['위'] - self.m['아래'] - self.m['머리말'] - self.m['꼬리말']
            inline = sum(heights) <= body * 0.6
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
                 1000000000 + self.ids, 'CELL' if split else 'NONE', repeat, len(rows), ncols,
                 1 if style.get('frameless') else self.book.fill(side, side, top, outer), total, sum(heights), 1 if inline else 0, *CELL_PAD)]
        for r, line in enumerate(placed):
            o.append('<hp:tr>')
            for col, w, c in line:
                if c['bare']:
                    fid = self.book.fill(brush=c['shade'])
                elif style.get('frameless'):                      # 테두리 없는 표 안의 칸: 칸들의 바깥은 굵게
                    up = r == 0 or rows[r - 1][0]['bare']
                    down = r == len(rows) - 1 or rows[r + 1][0]['bare']
                    fid = self.book.fill(outer if col == 0 else inner_line, outer if col + c['span'] == ncols else inner_line,
                                         outer if up else inner_line, outer if down else inner_line, c['shade'])
                else:
                    fid = self.book.fill(side if col == 0 else inner_line, side if col + c['span'] == ncols else inner_line,
                                         top if r == 0 else inner_line, outer if r == len(rows) - 1 else inner_line, c['shade'])
                paras = ''.join(P_OPEN % (pid, 0) + self.run(text, cid) + '</hp:p>' for text, cid, pid, _ in c['paras'])
                o.append('<hp:tc name="" header="%d" hasMargin="0" protect="0" editable="0" dirty="0" borderFillIDRef="%d">'
                         '%s%s</hp:subList><hp:cellAddr colAddr="%d" rowAddr="%d"/><hp:cellSpan colSpan="%d" rowSpan="1"/>'
                         '<hp:cellSz width="%d" height="%d"/><hp:cellMargin left="%d" right="%d" top="%d" bottom="%d"/></hp:tc>' % (
                             c['header'], fid, SUBLIST % c['valign'], paras, col, r, c['span'], w, heights[r], *CELL_PAD))
            o.append('</hp:tr>')
        o.append('</hp:tbl>')
        plain = ' / '.join(' '.join(t for t, _, _, _ in c['paras']) for c in rows[0]) if rows else ''
        return ''.join(o), plain, inline

    def put_table(self, rows, widths, style, inline, prev=0, next=0, repeat=0):
        xml, plain, inline = self.tbl(rows, widths, style, inline, repeat)
        # 문단에 매단 긴 표는 그 문단의 빈 줄이 표 아래에 남는다. 그 줄을 작게 둔다.
        cid = 0 if inline else self.book.char(size=5)
        pid = self.book.para('CENTER', prev=prev, next=next, line=100)
        self.add('<hp:run charPrIDRef="%d">%s<hp:t/></hp:run>' % (cid, xml), pid, plain)

    def split(self, ratios):
        """글 폭을 비율대로 나눈 열 폭. 합이 글 폭에 꼭 맞게 마지막 열에서 맞춘다."""
        total = self.width - 282                                  # 표 바깥 여백(좌우 141)만큼 뺀다
        s = float(sum(ratios))
        w = [int(total * r / s) for r in ratios]
        w[-1] += total - sum(w)
        return w

    # ── 제목과 머리
    def title(self, text, meta):
        b, P = self.book, self.P
        kind, size = P['title']
        room = self.width / 100.0 - (8 if kind == 'plain' else 16)    # 제목이 놓일 폭(pt): 상자·줄 제목은 칸 여백만큼 좁다
        if em(text) * size > room:                                # 긴 제목은 한 줄에 들도록 줄이되 15pt 아래로는 줄이지 않는다
            size = max(15, math.floor(room / em(text) * 2) / 2.0)
        cid = b.char(P.get('title_font', '돋움'), size, True)
        if P['meta'] == 'letter':
            self.letter_head(meta)
        if kind == 'none':                                        # 공문 본문: 제목은 업무관리시스템에 적는다
            pass
        elif kind == 'plain':
            self.text(text, cid, b.para('CENTER', prev=10 if P['meta'] == 'letter' else 0, next=10, line=130))
        else:
            thick = ('SOLID', '0.7')
            style = {'box': dict(outer=('SOLID', '0.5'), inner=('SOLID', '0.12'), sides=True),
                     'band': dict(outer=thick, inner=thick, sides=False),
                     'underline': dict(outer=thick, inner=thick, sides=False, top=False)}[kind]   # 아래에만 굵은 줄
            shade = '#F2F2F2' if kind == 'box' else None
            rows = [[cell([(text, cid, b.para('CENTER', line=130, word='KEEP_WORD'), size)], shade=shade)]]
            self.put_table(rows, self.split([1]), style, True, next=4)
        if P['meta'] == 'line' and meta:
            parts = [v if k in META_BARE else '%s: %s' % (k, v) for k, v in meta.items()]
            self.text(' / '.join(parts), b.char('바탕', min(P['body'], 12)), b.para('RIGHT', prev=2, next=6, line=130))
        elif P['meta'] == 'table' and meta:
            self.meta_table(meta)

    def letter_head(self, meta):
        """가정통신문의 머리 표: 학교명(과 호수) | 가정통신문 | 담당·전화 등."""
        b = self.book
        meta = dict(meta)
        center = b.para('CENTER', line=130, word='BREAK_WORD')
        left = [(meta.pop('학교명', ''), b.char('돋움', 13, True), center, 13)]
        if '호수' in meta:
            left.append((meta.pop('호수'), b.char('바탕', 10), center, 10))
        small, lp = b.char('바탕', 10), b.para('LEFT', line=130, word='BREAK_WORD')
        right = [('%s: %s' % (k, v), small, lp, 10) for k, v in meta.items()] or [('', small, lp, 10)]
        big = self.P.get('banner', 22)                            # 서식 묶음의 제목 글자는 이 머리 글자에 입힌다
        rows = [[cell(left), cell([('가정통신문', b.char(self.P.get('title_font', '돋움'), big, True), center, big)]), cell(right)]]
        style = dict(outer=('SOLID', '0.7'), inner=('SOLID', '0.12'), sides=False)
        self.put_table(rows, self.split([29, 38, 33]), style, True, next=6)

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
        self.text(text, cid, pid, mark)
        self.base = self.P['base'][which]

    def items(self, items, depth=0):
        last = len(self.P['levels']) - 1
        for it in items:
            text, kids = (it, []) if isinstance(it, str) else (it['text'], it.get('items', []))
            mark, cid, pid = self.level(min(self.base + depth, last))
            self.text(text, cid, pid, mark)
            self.items(kids, depth + 1)

    def paragraph(self, text):
        left, indent = self.P['p']
        cid = self.book.char('바탕', self.P['body'])
        pid = self.book.para('JUSTIFY', left=left, indent=indent, prev=3, line=self.P['line'])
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
            cid = b.char('돋움', P['sign'], True) if big else b.char('바탕', P['body'])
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
        rows = [[cell([(line, b.char('바탕', 10), center(), 10)], span=2, bare=True)],
                [cell([(r['title'], b.char('돋움', 15, True), center(6, 4), 15)], span=2, bare=True)]]
        lab, val = b.char('돋움', size, True), b.char('바탕', size)
        lp = b.para('LEFT', line=130, word='BREAK_WORD')
        for k, v in r['rows']:
            rows.append([cell([(k, lab, center(), size)], shade=self.grid['head'], min_h=mm(REPLY_ROW_MM)),
                         cell([(v, val, lp, size)], min_h=mm(REPLY_ROW_MM))])
        tail = []
        if r['text']:
            tail.append((r['text'], b.char('바탕', body), center(6), body))
        tail.append(('%s        %s:                (서명)' % (r['date'], r['from']), b.char('바탕', body), right, body))
        if r['to']:
            tail.append((r['to'], b.char('돋움', P['sign'] - 4, True), center(8), P['sign'] - 4))
        rows.append([cell(tail, span=2, bare=True, valign='TOP')])
        self.put_table(rows, self.split([24, 76]), dict(self.grid, frameless=True), True, prev=14)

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
        b, size = self.book, self.P['table']
        head, rows = t.get('head'), t.get('rows', [])
        ncols = len(head) if head else len(rows[0])
        aligns = t.get('align')
        if aligns:
            aligns = [ALIGN[a] for a in aligns]
        else:                                                     # 긴 글은 왼쪽, 금액·수량은 오른쪽, 나머지는 가운데
            aligns = []
            for c in range(ncols):
                col = [r[c] for r in rows if r[c]]
                if col and max(em(line) for v in col for line in v.split('\n')) > 13:
                    aligns.append('LEFT')
                elif col and all(looks_amount(v) for v in col):
                    aligns.append('RIGHT')
                else:
                    aligns.append('CENTER')
        widths = t.get('widths')
        if not widths:                                            # 열마다 가장 긴 글에 맞추되 너무 좁거나 넓지 않게
            widths = []
            for c in range(ncols):
                texts = [r[c] for r in rows] + ([head[c]] if head else [])
                longest = max([em(line) for v in texts for line in v.split('\n')] or [0])
                widths.append(min(max(longest, 4), 24) + 2)
        hc, bc = b.char('돋움', size, True), b.char('바탕', size)
        out = []
        if head:
            pid = b.para('CENTER', line=130, word='BREAK_WORD')
            out.append([cell([(line, hc, pid, size) for line in v.split('\n')], shade=self.grid['head'], header=1) for v in head])
        for r in rows:
            line = []
            for c, v in enumerate(r):
                label = t.get('headcol') and c == 0
                pid = b.para('CENTER' if label else aligns[c], line=130, word='BREAK_WORD')
                line.append(cell([(x, hc if label else bc, pid, size) for x in v.split('\n')],
                                 shade=self.grid['head'] if label else None))
            out.append(line)
        if t.get('minh'):                                         # 손으로 적을 칸은 줄 높이를 넉넉히
            for line in out[1 if head else 0:]:
                for c in line:
                    c['min_h'] = mm(t['minh'])
        self.put_table(out, self.split(widths), self.grid, None, prev=4, next=4, repeat=1 if head else 0)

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


def check_table(t, where):
    if not isinstance(t, dict):
        raise SpecError('%s: table 은 {"head": […], "rows": [[…]]} 꼴이어야 합니다.' % where)
    extra = set(t) - {'head', 'rows', 'widths', 'align', 'headcol', 'minh'}
    if extra:
        raise SpecError('%s: 표에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 head, rows, widths, align, headcol, minh 입니다.' % (
            where, ', '.join(sorted(extra))))
    head, rows = t.get('head'), t.get('rows', [])
    if head is not None and (not isinstance(head, list) or not head):
        raise SpecError('%s: head 는 제목 칸들의 목록이어야 합니다.' % where)
    if not isinstance(rows, list) or any(not isinstance(r, list) for r in rows):
        raise SpecError('%s: rows 는 행들의 목록이고, 행은 칸들의 목록이어야 합니다.' % where)
    if not head and not rows:
        raise SpecError('%s: 표에 head 도 rows 도 없습니다.' % where)
    ncols = len(head) if head else len(rows[0])
    if ncols == 0:
        raise SpecError('%s: 표의 첫 행에 칸이 없습니다.' % where)
    out = {'rows': []}
    if head:
        out['head'] = [as_text(v, '%s의 head' % where) for v in head]
    for i, r in enumerate(rows):
        if len(r) != ncols:
            raise SpecError('%s: %d번째 행의 칸이 %d개인데, 표는 %d칸입니다.' % (where, i + 1, len(r), ncols))
        out['rows'].append([as_text(v, '%s의 %d번째 행' % (where, i + 1)) for v in r])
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
    out['headcol'] = bool(t.get('headcol'))
    if t.get('minh') is not None:
        h = t['minh']
        if isinstance(h, bool) or not isinstance(h, (int, float)) or not 0 < h <= 40:
            raise SpecError('%s: minh 는 칸의 가장 작은 높이(mm)로 0보다 크고 40 이하인 수여야 합니다.' % where)
        out['minh'] = h
    return out


def check_attach(a, where):
    if isinstance(a, str):
        a = [a]
    if not isinstance(a, list) or not a:
        raise SpecError('%s: attach 는 첨부물 이름 하나 이상의 목록이어야 합니다.' % where)
    return [as_text(x, '%s의 %d번째 첨부물' % (where, i + 1)) for i, x in enumerate(a)]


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
    out['from'] = [as_text(x, '%s의 from' % where) for x in who if str(x).strip()]
    if not out['from']:
        raise SpecError('%s: 확인란의 from(서명하는 사람)은 비울 수 없습니다.' % where)
    return out


def check_reply(r, where):
    if r is True:
        r = {}
    if not isinstance(r, dict):
        raise SpecError('%s: reply 는 {"title": …, "rows": [[…]], "to": …} 꼴이거나 true 여야 합니다.' % where)
    extra = set(r) - {'title', 'rows', 'text', 'date', 'from', 'to'}
    if extra:
        raise SpecError('%s: 회신서에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 title, rows, text, date, from, to 입니다.' % (
            where, ', '.join(sorted(extra))))
    rows = r.get('rows', REPLY_ROWS)
    if not isinstance(rows, list) or not rows or any(not isinstance(x, list) or len(x) != 2 for x in rows):
        raise SpecError('%s: 회신서 rows 는 [이름, 적을 칸] 두 칸짜리 행들의 목록이어야 합니다.' % where)
    out = {'rows': [[as_text(a, '%s의 rows' % where), as_text(b, '%s의 rows' % where)] for a, b in rows]}
    for key, default in (('title', '회 신 서'), ('text', '위 내용을 확인하고 회신합니다.'),
                         ('date', '20    .     .     .'), ('from', '보호자'), ('to', '')):
        out[key] = as_text(r[key], '%s의 %s' % (where, key)) if r.get(key) is not None else default
    if not out['title'].strip() or not out['from'].strip():
        raise SpecError('%s: 회신서의 title 과 from 은 비울 수 없습니다.' % where)
    return out


def check(spec, preset=None, style=None):
    """원고를 검사해 쓰기 좋은 꼴로 돌려준다. 잘못된 곳이 있으면 SpecError."""
    if not isinstance(spec, dict):
        raise SpecError('원고는 {"preset": …, "title": …, "body": […]} 꼴이어야 합니다.')
    extra = set(spec) - {'preset', 'title', 'meta', 'body', '여백', '쪽번호', 'style'}
    if extra:
        raise SpecError('원고에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 preset, title, meta, body, 여백, 쪽번호, style 입니다.' % ', '.join(sorted(extra)))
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
        if isinstance(v, list):
            v = ', '.join(as_text(x, 'meta 의 %s' % k) for x in v)
        clean[k] = as_text(v, 'meta 의 %s' % k)
    margins = dict(MARGIN_MM, **((style or {}).get('용지', {}).get('여백', {})))   # 기본값 ← 서식 묶음 ← 원고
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
    body = spec.get('body', [])
    if not isinstance(body, list):
        raise SpecError('body 는 블록들의 목록이어야 합니다.')
    blocks = []
    for i, blk in enumerate(body):
        where = 'body 의 %d번째 블록' % (i + 1)
        if not isinstance(blk, dict):
            raise SpecError('%s: 블록은 {"p": "…"} 같은 꼴이어야 합니다.' % where)
        kinds = [k for k in blk if k in BLOCKS]
        extra = [k for k in blk if k not in BLOCKS and not (k == 'restart' and 'items' in blk)]
        if extra:
            raise SpecError('%s: 모르는 블록입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (where, ', '.join(extra), ', '.join(BLOCKS)))
        if len(kinds) != 1:
            raise SpecError('%s: 블록 하나에는 %s 가운데 하나만 적습니다.' % (where, ', '.join(BLOCKS)))
        kind = kinds[0]
        v = blk[kind]
        if kind == 'items':
            blocks.append((kind, check_items(v, where), bool(blk.get('restart'))))
        elif kind == 'table':
            blocks.append((kind, check_table(v, where)))
        elif kind == 'reply':
            blocks.append((kind, check_reply(v, where)))
        elif kind == 'attach':
            blocks.append((kind, check_attach(v, where)))
        elif kind == 'confirm':
            blocks.append((kind, check_confirm(v, where)))
        elif kind == 'pagebreak':
            if v is not True:
                raise SpecError('%s: 쪽 나눔은 {"pagebreak": true} 로 적습니다.' % where)
            blocks.append((kind, True))
        else:
            v = as_text(v, where)
            if kind in ('h1', 'h2') and not v.strip():
                raise SpecError('%s: %s 의 글자가 비어 있습니다.' % (where, kind))
            blocks.append((kind, v))
    return dict(preset=name, title=title.strip(), meta=clean, margins=margins, pagenum=pagenum, blocks=blocks)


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
           '</opf:package>' % (XML, NS, esc(title[:80])))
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
    s = check(spec, preset, style)
    mk = Maker(styled(PRESETS[s['preset']], style), s['margins'], s['pagenum'])
    mk.title(s['title'], s['meta'])
    for blk in s['blocks']:
        kind, v = blk[0], blk[1]
        if kind in ('h1', 'h2'):
            mk.heading(v, kind)
        elif kind == 'p':
            mk.paragraph(v)
        elif kind == 'items':
            if blk[2]:                                            # 번호를 처음부터 다시
                for j in range(mk.base, len(mk.counts)):
                    mk.counts[j] = 0
            mk.items(v)
        elif kind == 'table':
            mk.table(v)
        elif kind == 'note':
            mk.note(v)
        elif kind == 'sign':
            mk.sign(v)
        elif kind == 'reply':
            mk.reply(v)
        elif kind == 'attach':
            mk.attach(v)
        elif kind == 'confirm':
            mk.confirm(v)
        elif kind == 'pagebreak':
            mk.brk = True
    if mk.brk:                                                    # 쪽 나눔으로 끝나면 빈 문단을 새 쪽에 둔다
        mk.text('', 0, 0)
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
        os.replace(tmp, out_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dict(preset=s['preset'], paras=len(mk.out), tables=mk.ntables)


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
            spec = json.loads(sys.stdin.buffer.read().decode('utf-8-sig'))
        else:
            with open(a.spec, encoding='utf-8-sig') as f:
                spec = json.load(f)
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
    print('만듦: %s (%s, 문단 %d개, 표 %d개)' % (a.out, info['preset'], info['paras'], info['tables']))


if __name__ == '__main__':
    main()

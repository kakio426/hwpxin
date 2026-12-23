#!/usr/bin/env python3
"""예전 한글 문서(.hwp)를 .hwpx 로 바꾼다.

  python3 hwp2hwpx.py 문서.hwp                 # 같은 폴더에 문서.hwpx 를 만든다 (있으면 문서_변환.hwpx)
  python3 hwp2hwpx.py 문서.hwp -o 결과.hwpx

옮기는 것: 글자, 글자 모양, 문단 모양, 스타일, 표(병합·테두리·바탕색), 쪽 크기와 여백, 다단, 머리말·꼬리말,
각주·미주, 쪽 번호, 문단 번호·글머리표, 그림, 표와 그림에 달린 제목(캡션).
옮기지 못하는 것은 끝에 알려 준다 (도형, 수식, 차트, 누름틀의 틀 등). 원본 .hwp 는 건드리지 않는다.
한글에서 열면 줄 나눔은 한글이 다시 계산한다.

본 제품은 한글과컴퓨터의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""
import argparse
import os
import struct
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwp5
from docmerge import image_size
from hwp5 import Reader, color, ctrl_id, para_lists, parse_para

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

LINE = ['NONE', 'SOLID', 'DASH', 'DOT', 'DASH_DOT', 'DASH_DOT_DOT', 'LONG_DASH', 'CIRCLE', 'DOUBLE_SLIM', 'SLIM_THICK',
        'THICK_SLIM', 'SLIM_THICK_SLIM', 'WAVE', 'DOUBLEWAVE', 'THICK3D', 'THICK3DREV', '3D', '3DREV']
WIDTH = ['0.1', '0.12', '0.15', '0.2', '0.25', '0.3', '0.4', '0.5', '0.6', '0.7', '1.0', '1.5', '2.0', '3.0', '4.0', '5.0']
LANGS = ['HANGUL', 'LATIN', 'HANJA', 'JAPANESE', 'OTHER', 'SYMBOL', 'USER']
LKEY = ['hangul', 'latin', 'hanja', 'japanese', 'other', 'symbol', 'user']
FAMILY = ['FCAT_UNKNOWN', 'FCAT_MYUNGJO', 'FCAT_GOTHIC', 'FCAT_SSERIF', 'FCAT_BRUSHSCRIPT', 'FCAT_DECORATIVE',
          'FCAT_NONRECTMJ', 'FCAT_NONRECTGT']
NUMFMT = ['DIGIT', 'CIRCLED_DIGIT', 'ROMAN_CAPITAL', 'ROMAN_SMALL', 'LATIN_CAPITAL', 'LATIN_SMALL', 'CIRCLED_LATIN_CAPITAL',
          'CIRCLED_LATIN_SMALL', 'HANGUL_SYLLABLE', 'CIRCLED_HANGUL_SYLLABLE', 'HANGUL_JAMO', 'CIRCLED_HANGUL_JAMO',
          'HANGUL_PHONETIC', 'IDEOGRAPH', 'CIRCLED_IDEOGRAPH']
SYM = ['NONE', 'DOT_ABOVE', 'RING_ABOVE', 'TILDE', 'CARON', 'SIDE', 'COLON', 'GRAVE_ACCENT', 'ACUTE_ACCENT', 'CIRCUMFLEX',
       'MACRON', 'HOOK_ABOVE', 'DOT_BELOW']
MEDIA = {'png': 'image/png', 'jpg': 'image/jpg', 'jpeg': 'image/jpg', 'bmp': 'image/bmp', 'gif': 'image/gif',
         'tif': 'image/tif', 'tiff': 'image/tif', 'wmf': 'image/wmf', 'emf': 'image/emf'}


def pick(names, i, default=0):
    return names[i] if 0 <= i < len(names) else names[default]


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
        elif o < 32 or 0xD800 <= o <= 0xDFFF or o in (0xFFFE, 0xFFFF):
            continue                                              # XML 에 담을 수 없는 글자
        else:
            out.append(ch)
    return ''.join(out)


def seven(tag, vals):
    return '<hh:%s %s/>' % (tag, ' '.join('%s="%d"' % (k, v) for k, v in zip(LKEY, vals)))


# ───────────────────────── header.xml ─────────────────────────

def build_header(doc, nsec):
    info = doc.info
    o = [XML, '<hh:head %s version="1.5" secCnt="%d">' % (NS, nsec)]
    st = info['start']
    o.append('<hh:beginNum page="%d" footnote="%d" endnote="%d" pic="%d" tbl="%d" equation="%d"/><hh:refList>' % (
        st['page'], st['footnote'], st['endnote'], st['pic'], st['tbl'], st['equation']))
    # 글꼴
    counts = []
    o.append('<hh:fontfaces itemCnt="7">')
    for li, lang in enumerate(LANGS):
        faces = info['faces'][li] or [dict(name='함초롬바탕', alt=None, alt_type=0, panose=None)]
        counts.append(len(faces))
        o.append('<hh:fontface lang="%s" fontCnt="%d">' % (lang, len(faces)))
        for i, f in enumerate(faces):
            o.append('<hh:font id="%d" face="%s" type="%s" isEmbedded="0">' % (
                i, esc(f['name']), 'HFT' if f.get('hft') else 'TTF'))
            if f['alt']:
                o.append('<hh:substFont face="%s" type="%s" isEmbedded="0" binaryItemIDRef=""/>' % (
                    esc(f['alt']), 'HFT' if f['alt_type'] == 2 else 'TTF'))
            p = f['panose']
            if p:
                o.append('<hh:typeInfo familyType="%s" weight="%d" proportion="%d" contrast="%d" strokeVariation="%d" '
                         'armStyle="%d" letterform="%d" midline="%d" xHeight="%d"/>' % (
                             pick(FAMILY, p[0]), p[2], p[3], p[4], p[5], p[6], p[7], p[8], p[9]))
            o.append('</hh:font>')
        o.append('</hh:fontface>')
    o.append('</hh:fontfaces>')
    # 테두리와 바탕
    fills = info['border_fills'] or [dict(attr=0, sides=[(0, 0, 0)] * 4, diagonal=(1, 0, 0), fill=None)]
    o.append('<hh:borderFills itemCnt="%d">' % len(fills))
    for i, b in enumerate(fills):
        a = b['attr']
        o.append('<hh:borderFill id="%d" threeD="%d" shadow="%d" centerLine="NONE" breakCellSeparateLine="0">' % (
            i + 1, a & 1, (a >> 1) & 1))
        o.append('<hh:slash type="%s" Crooked="0" isCounter="0"/><hh:backSlash type="%s" Crooked="0" isCounter="0"/>' % (
            'CENTER' if (a >> 2) & 7 else 'NONE', 'CENTER' if (a >> 5) & 7 else 'NONE'))
        for name, (t, w, c) in zip(('left', 'right', 'top', 'bottom'), b['sides']):
            o.append('<hh:%sBorder type="%s" width="%s mm" color="%s"/>' % (
                name, pick(LINE, t), pick(WIDTH, w), color(c) if color(c) != 'none' else '#000000'))
        t, w, c = b['diagonal']
        o.append('<hh:diagonal type="%s" width="%s mm" color="%s"/>' % (
            pick(LINE, t, 1) if t else 'SOLID', pick(WIDTH, w), color(c) if color(c) != 'none' else '#000000'))
        if b['fill']:
            face, hatch, pattern = b['fill']
            hs = ['HORIZONTAL', 'VERTICAL', 'BACK_SLASH', 'SLASH', 'CROSS', 'CROSS_DIAGONAL']
            extra = ' hatchStyle="%s"' % hs[pattern - 1] if 1 <= pattern <= 6 else ''
            o.append('<hc:fillBrush><hc:winBrush faceColor="%s" hatchColor="%s"%s alpha="0"/></hc:fillBrush>' % (
                color(face), color(hatch) if color(hatch) != 'none' else '#000000', extra))
        o.append('</hh:borderFill>')
    o.append('</hh:borderFills>')
    nfill = len(fills)
    # 글자 모양
    chars = info['char_shapes'] or [dict(face=(0,) * 7, ratio=(100,) * 7, spacing=(0,) * 7, rel=(100,) * 7, offset=(0,) * 7,
                                         size=1000, attr=0, shadow_gap=(10, 10), color=0, underline_color=0,
                                         shade=0xFFFFFFFF, shadow_color=0xC0C0C0, border_fill=0, strike_color=0)]
    o.append('<hh:charProperties itemCnt="%d">' % len(chars))
    for i, c in enumerate(chars):
        a = c['attr']
        bf = c['border_fill'] if 1 <= c['border_fill'] <= nfill else 1
        o.append('<hh:charPr id="%d" height="%d" textColor="%s" shadeColor="%s" useFontSpace="%d" useKerning="%d" '
                 'symMark="%s" borderFillIDRef="%d">' % (
                     i, max(100, c['size']), color(c['color']) if color(c['color']) != 'none' else '#000000',
                     color(c['shade']), (a >> 25) & 1, (a >> 30) & 1, pick(SYM, (a >> 21) & 15), bf))
        o.append(seven('fontRef', [min(v, counts[k] - 1) for k, v in enumerate(c['face'])]))
        o.append(seven('ratio', [v or 100 for v in c['ratio']]))
        o.append(seven('spacing', c['spacing']))
        o.append(seven('relSz', [v or 100 for v in c['rel']]))
        o.append(seven('offset', c['offset']))
        if a & 1:
            o.append('<hh:italic/>')
        if a & 2:
            o.append('<hh:bold/>')
        ut = (a >> 2) & 3
        o.append('<hh:underline type="%s" shape="%s" color="%s"/>' % (
            {0: 'NONE', 1: 'BOTTOM', 3: 'TOP'}.get(ut, 'BOTTOM'), pick(LINE, ((a >> 4) & 15) + 1, 1),
            color(c['underline_color']) if color(c['underline_color']) != 'none' else '#000000'))
        strike = (a >> 18) & 7
        o.append('<hh:strikeout shape="%s" color="%s"/>' % (
            pick(LINE, ((a >> 26) & 15) + 1, 1) if strike else 'NONE',
            color(c['strike_color']) if color(c['strike_color']) != 'none' else '#000000'))
        o.append('<hh:outline type="%s"/>' % pick(['NONE', 'SOLID', 'DOT', 'THICK', 'DASH', 'DASH_DOT', 'DASH_DOT_DOT'], (a >> 8) & 7))
        o.append('<hh:shadow type="%s" color="%s" offsetX="%d" offsetY="%d"/>' % (
            pick(['NONE', 'DROP', 'CONTINUOUS'], (a >> 11) & 3),
            color(c['shadow_color']) if color(c['shadow_color']) != 'none' else '#C0C0C0', c['shadow_gap'][0], c['shadow_gap'][1]))
        for bit, tag in ((13, 'emboss'), (14, 'engrave'), (15, 'supscript'), (16, 'subscript')):
            if (a >> bit) & 1:
                o.append('<hh:%s/>' % tag)
        o.append('</hh:charPr>')
    o.append('</hh:charProperties>')
    # 탭
    tabs = info['tab_defs'] or [dict(attr=0, items=[])]
    o.append('<hh:tabProperties itemCnt="%d">' % len(tabs))
    for i, t in enumerate(tabs):
        head = '<hh:tabPr id="%d" autoTabLeft="%d" autoTabRight="%d"' % (i, t['attr'] & 1, (t['attr'] >> 1) & 1)
        if not t['items']:
            o.append(head + '/>')
            continue
        item = lambda pos, typ, fill, unit: '<hh:tabItem pos="%d" type="%s" leader="%s"%s/>' % (
            pos, pick(['LEFT', 'RIGHT', 'CENTER', 'DECIMAL'], typ), pick(LINE, fill), unit)
        o.append(head + '><hp:switch><hp:case hp:required-namespace="%s">' % UNITCHAR)
        o += [item(p // 2, ty, f, ' unit="HWPUNIT"') for p, ty, f in t['items']]
        o.append('</hp:case><hp:default>')
        o += [item(p, ty, f, '') for p, ty, f in t['items']]
        o.append('</hp:default></hp:switch></hh:tabPr>')
    o.append('</hh:tabProperties>')
    # 문단 번호와 글머리표
    nchar = len(chars)

    def head(level, h, body, start=None):
        a = h['attr']
        cs = h['char_shape'] if h['char_shape'] < nchar else 4294967295
        return ('<hh:paraHead %slevel="%d" align="%s" useInstWidth="%d" autoIndent="%d" widthAdjust="%d" '
                'textOffsetType="%s" textOffset="%d" numFormat="%s" charPrIDRef="%d" checkable="0"%s' % (
                    'start="%d" ' % start if start is not None else '', level, pick(['LEFT', 'CENTER', 'RIGHT'], a & 3),
                    (a >> 2) & 1, (a >> 3) & 1, h['width'], 'HWPUNIT' if (a >> 4) & 1 else 'PERCENT', h['dist'],
                    pick(NUMFMT, (a >> 5) & 15), cs, ('>%s</hh:paraHead>' % esc(body)) if body else '/>'))
    if info['numberings']:
        o.append('<hh:numberings itemCnt="%d">' % len(info['numberings']))
        for i, n in enumerate(info['numberings']):
            o.append('<hh:numbering id="%d" start="%d">' % (i + 1, n['start']))
            for lv, h in enumerate(n['levels']):
                o.append(head(lv + 1, h, h['fmt'], n['starts'][lv] if lv < len(n['starts']) else 1))
            o.append('</hh:numbering>')
        o.append('</hh:numberings>')
    if info['bullets']:
        o.append('<hh:bullets itemCnt="%d">' % len(info['bullets']))
        for i, b in enumerate(info['bullets']):
            o.append('<hh:bullet id="%d" char="%s" useImage="0">%s</hh:bullet>' % (i + 1, esc(b['char'] or '●'), head(0, b, '')))
        o.append('</hh:bullets>')
    # 문단 모양
    paras = info['para_shapes'] or [dict(attr=0, left=0, right=0, indent=0, prev=0, next=0, spacing=160, tab=0, numbering=0,
                                         border_fill=1, border_offset=(0, 0, 0, 0), attr2=0, attr3=0, spacing_type=0)]
    o.append('<hh:paraProperties itemCnt="%d">' % len(paras))
    for i, p in enumerate(paras):
        a, a2 = p['attr'], p['attr2']
        o.append('<hh:paraPr id="%d" tabPrIDRef="%d" condense="%d" fontLineHeight="%d" snapToGrid="%d" '
                 'suppressLineNumbers="0" checked="0">' % (
                     i, p['tab'] if p['tab'] < len(tabs) else 0, (a >> 9) & 127, (a >> 22) & 1, (a >> 8) & 1))
        o.append('<hh:align horizontal="%s" vertical="%s"/>' % (
            pick(['JUSTIFY', 'LEFT', 'RIGHT', 'CENTER', 'DISTRIBUTE', 'DISTRIBUTE_SPACE'], (a >> 2) & 7),
            pick(['BASELINE', 'TOP', 'CENTER', 'BOTTOM'], (a >> 20) & 3)))
        o.append('<hh:heading type="%s" idRef="%d" level="%d"/>' % (
            pick(['NONE', 'OUTLINE', 'NUMBER', 'BULLET'], (a >> 23) & 3), p['numbering'], (a >> 25) & 7))
        o.append('<hh:breakSetting breakLatinWord="%s" breakNonLatinWord="%s" widowOrphan="%d" keepWithNext="%d" '
                 'keepLines="%d" pageBreakBefore="%d" lineWrap="%s"/>' % (
                     pick(['KEEP_WORD', 'HYPHENATION', 'BREAK_WORD'], (a >> 5) & 3), 'BREAK_WORD' if (a >> 7) & 1 else 'KEEP_WORD',
                     (a >> 16) & 1, (a >> 17) & 1, (a >> 18) & 1, (a >> 19) & 1, pick(['BREAK', 'SQUEEZE', 'KEEP'], a2 & 3)))
        o.append('<hh:autoSpacing eAsianEng="%d" eAsianNum="%d"/>' % ((a2 >> 4) & 1, (a2 >> 5) & 1))
        stype = pick(['PERCENT', 'FIXED', 'BETWEEN_LINES', 'AT_LEAST'], p['spacing_type'])

        # 고정 줄 간격의 값이 홀수면 pt 가 아니라 "글자" 단위다 (비율일 때는 그냥 숫자다)
        def block(div):
            sp = p['spacing'] if stype == 'PERCENT' else p['spacing'] // div
            su = 'CHAR' if div == 2 and stype != 'PERCENT' and p['spacing'] & 1 else 'HWPUNIT'
            return ('<hh:margin><hc:intent value="%d" unit="HWPUNIT"/><hc:left value="%d" unit="HWPUNIT"/>'
                    '<hc:right value="%d" unit="HWPUNIT"/><hc:prev value="%d" unit="HWPUNIT"/><hc:next value="%d" unit="HWPUNIT"/>'
                    '</hh:margin><hh:lineSpacing type="%s" value="%d" unit="%s"/>' % (
                        int(p['indent'] / div), int(p['left'] / div), int(p['right'] / div), int(p['prev'] / div),
                        int(p['next'] / div), stype, sp, su))
        o.append('<hp:switch><hp:case hp:required-namespace="%s">%s</hp:case><hp:default>%s</hp:default></hp:switch>' % (
            UNITCHAR, block(2), block(1)))
        bo = p['border_offset']
        o.append('<hh:border borderFillIDRef="%d" offsetLeft="%d" offsetRight="%d" offsetTop="%d" offsetBottom="%d" '
                 'connect="%d" ignoreMargin="%d"/></hh:paraPr>' % (
                     p['border_fill'] if 1 <= p['border_fill'] <= nfill else 1, bo[0], bo[1], bo[2], bo[3], (a >> 28) & 1, (a >> 29) & 1))
    o.append('</hh:paraProperties>')
    # 스타일
    styles = info['styles'] or [dict(name='바탕글', eng='Normal', next=0, lang=1042, para_shape=0, char_shape=0, kind=0)]
    o.append('<hh:styles itemCnt="%d">' % len(styles))
    for i, s in enumerate(styles):
        o.append('<hh:style id="%d" type="%s" name="%s" engName="%s" paraPrIDRef="%d" charPrIDRef="%d" nextStyleIDRef="%d" '
                 'langID="%d" lockForm="0"/>' % (
                     i, 'CHAR' if s['kind'] == 1 else 'PARA', esc(s['name']), esc(s['eng']),
                     s['para_shape'] if s['para_shape'] < len(paras) else 0, s['char_shape'] if s['char_shape'] < nchar else 0,
                     s['next'] if s['next'] < len(styles) else i, s['lang'] if s['lang'] > 0 else 1042))
    o.append('</hh:styles></hh:refList><hh:compatibleDocument targetProgram="HWP201X"><hh:layoutCompatibility/>'
             '</hh:compatibleDocument><hh:docOption><hh:linkinfo path="" pageInherit="0" footnoteInherit="0"/></hh:docOption>'
             '<hh:trackchageConfig flags="56"/></hh:head>')
    return ''.join(o), dict(chars=nchar, paras=len(paras), styles=len(styles), fills=nfill)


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
           'linkListNextIDRef="0" textWidth="%d" textHeight="%d" hasTextRef="0" hasNumRef="0">')


class Converter:
    def __init__(self, doc, limits):
        self.doc, self.lim = doc, limits
        self.notes = {}                                           # 옮기지 못한 것: 이름 → 개수
        self.images = {}                                          # 묶음 자료 번호 → (이름, 확장자, 바이트)
        self.ids = 0
        self.note_no = 0
        self.plain = []
        self.first_cold = None
        self.text_width = 42520

    def miss(self, what):
        self.notes[what] = self.notes.get(what, 0) + 1

    def nid(self):
        self.ids += 1
        return 1000000000 + self.ids

    # ── 공통 개체 머리 (표·그림·도형)
    def common(self, rd):
        attr, voff, hoff, width, height, z = rd.take('IiiIIi')
        margin = rd.take('4H')
        inst = rd.take('I') if rd.left() >= 4 else 0
        return dict(attr=attr, voff=voff, hoff=hoff, width=width, height=height, z=z, margin=margin, inst=inst)

    def sz_pos(self, c):
        a = c['attr']
        return ('<hp:sz width="%d" widthRelTo="%s" height="%d" heightRelTo="%s" protect="%d"/>'
                '<hp:pos treatAsChar="%d" affectLSpacing="%d" flowWithText="%d" allowOverlap="%d" holdAnchorAndSO="0" '
                'vertRelTo="%s" horzRelTo="%s" vertAlign="%s" horzAlign="%s" vertOffset="%d" horzOffset="%d"/>'
                '<hp:outMargin left="%d" right="%d" top="%d" bottom="%d"/>%s' % (
                    c['width'], pick(['PAPER', 'PAGE', 'COLUMN', 'PARA', 'ABSOLUTE'], (a >> 15) & 7, 4), c['height'],
                    pick(['PAPER', 'PAGE', 'ABSOLUTE'], (a >> 18) & 3, 2), (a >> 20) & 1,
                    a & 1, (a >> 2) & 1, (a >> 13) & 1, (a >> 14) & 1,
                    pick(['PAPER', 'PAGE', 'PARA'], (a >> 3) & 3, 2), pick(['PAPER', 'PAGE', 'COLUMN', 'PARA'], (a >> 8) & 3, 2),
                    pick(['TOP', 'CENTER', 'BOTTOM', 'INSIDE', 'OUTSIDE'], (a >> 5) & 7),
                    pick(['LEFT', 'CENTER', 'RIGHT', 'INSIDE', 'OUTSIDE'], (a >> 10) & 7),
                    c['voff'], c['hoff'], c['margin'][0], c['margin'][1], c['margin'][2], c['margin'][3], c.get('caption', '')))

    def caption(self, kids, depth):
        """표·그림·도형·수식에 달린 제목(캡션)."""
        for lh, paras in para_lists(None, kids):
            rd = Reader(lh.data, 8)
            if not paras or rd.left() < 14:
                continue
            a, width, gap, last = rd.take('IIHI')
            return ('<hp:caption side="%s" fullSz="%d" width="%d" gap="%d" lastWidth="%d">%s%s</hp:subList></hp:caption>' % (
                pick(['LEFT', 'RIGHT', 'TOP', 'BOTTOM'], a & 3), (a >> 2) & 1, width, gap, last, SUBLIST % ('TOP', 0, 0),
                self.paras(paras, depth + 1)))
        return ''

    def wrap_attrs(self, c, numbering):
        a = c['attr']
        return 'id="%d" zOrder="%d" numberingType="%s" textWrap="%s" textFlow="%s" lock="0" dropcapstyle="None"' % (
            c['inst'] or self.nid(), c['z'], numbering,
            pick(['SQUARE', 'TOP_AND_BOTTOM', 'BEHIND_TEXT', 'IN_FRONT_OF_TEXT'], (a >> 21) & 7, 1),
            pick(['BOTH_SIDES', 'LEFT_ONLY', 'RIGHT_ONLY', 'LARGEST_ONLY'], (a >> 24) & 3))

    # ── 문단들
    def paras(self, recs, depth=0):
        out = [self.para(r, depth) for r in recs if r.tag == hwp5.PARA_HEADER]
        if not out:
            out = ['<hp:p id="0" paraPrIDRef="0" styleIDRef="0" pageBreak="0" columnBreak="0" merged="0">'
                   '<hp:run charPrIDRef="0"/></hp:p>']
        return ''.join(out)

    def para(self, rec, depth, first=None):
        p = parse_para(rec)
        shapes = sorted(p.shapes) or [(0, 0)]

        def shape_at(pos):
            cur = shapes[0][1]
            for at, sid in shapes:
                if at <= pos:
                    cur = sid
                else:
                    break
            return cur if cur < self.lim['chars'] else 0
        runs = []                                                 # [(글자 모양, [('t', xml) | ('c', xml)])]

        def put(sid, kind, xml):
            if not runs or runs[-1][0] != sid:
                runs.append((sid, []))
            runs[-1][1].append((kind, xml))
        line, fields = [], []
        for pos, it in p.items:
            k = it[0]
            if k == 't':
                units = it[1].encode('utf-16-le')
                cuts = [at for at, _ in shapes if pos < at < pos + len(units) // 2]
                start = pos
                for cut in cuts + [pos + len(units) // 2]:
                    piece = units[(start - pos) * 2:(cut - pos) * 2].decode('utf-16-le', 'replace')
                    if piece:
                        put(shape_at(start), 't', esc(piece))
                        line.append(piece)
                    start = cut
            elif k == 'tab':
                put(shape_at(pos), 't', '<hp:tab width="4000" leader="0" type="1"/>')
                line.append(' ')
            elif k == 'br':
                put(shape_at(pos), 't', '<hp:lineBreak/>')
                line.append(' ')
            elif k == 'nbsp':
                put(shape_at(pos), 't', '<hp:nbSpace/>')
            elif k == 'fwsp':
                put(shape_at(pos), 't', '<hp:fwSpace/>')
            elif k == 'hyphen':
                put(shape_at(pos), 't', '<hp:hyphen/>')
            elif k == 'fend':
                if fields:
                    fid = fields.pop()
                    if fid:
                        put(shape_at(pos), 'c', '<hp:ctrl><hp:fieldEnd beginIDRef="%d" fieldid="%d"/></hp:ctrl>' % fid)
            elif k == 'c':
                if ctrl_id(it[1]).startswith('%'):
                    xml, fid = self.field(it[1])
                    fields.append(fid)
                else:
                    xml = self.ctrl(it[1], depth)
                if xml:
                    put(shape_at(pos), 'c', xml)
        for fid in reversed(fields):                              # 문단 안에서 닫히지 않은 누름틀은 문단 끝에서 닫는다
            if fid:
                put(shape_at(p.nchars), 'c', '<hp:ctrl><hp:fieldEnd beginIDRef="%d" fieldid="%d"/></hp:ctrl>' % fid)
        if depth == 0:
            self.plain.append(''.join(line))
        body = []
        if first:                                                 # 구역 첫 문단: 구역 설정을 맨 앞 런에 둔다
            sid = runs[0][0] if runs else shape_at(0)
            body.append('<hp:run charPrIDRef="%d">%s</hp:run>' % (sid, first))
        for sid, parts in runs:
            x, text = [], []
            for kind, xml in parts:
                if kind == 't':
                    text.append(xml)
                else:
                    if text:
                        x.append('<hp:t>%s</hp:t>' % ''.join(text))
                        text = []
                    x.append(xml)
            if text:
                x.append('<hp:t>%s</hp:t>' % ''.join(text))
            body.append('<hp:run charPrIDRef="%d">%s</hp:run>' % (sid, ''.join(x)))
        if not body:
            body.append('<hp:run charPrIDRef="%d"/>' % shape_at(0))
        ls = rec.first(hwp5.PARA_LINE_SEG)                            # 원본의 줄 배치 기록. 한글이 열 때 이 줄 나눔을 그대로 쓴다
        if ls is not None and len(ls.data) >= 36:
            segs = [struct.unpack_from('<8iI', ls.data, i * 36) for i in range(len(ls.data) // 36)]
            body.append('<hp:linesegarray>%s</hp:linesegarray>' % ''.join(
                '<hp:lineseg textpos="%d" vertpos="%d" vertsize="%d" textheight="%d" baseline="%d" spacing="%d" '
                'horzpos="%d" horzsize="%d" flags="%d"/>' % v for v in segs))
        return ('<hp:p id="0" paraPrIDRef="%d" styleIDRef="%d" pageBreak="%d" columnBreak="%d" merged="0">%s</hp:p>' % (
            p.para_shape if p.para_shape < self.lim['paras'] else 0, p.style if p.style < self.lim['styles'] else 0,
            (p.brk >> 2) & 1, (p.brk >> 3) & 1, ''.join(body)))

    # ── 제어
    def ctrl(self, rec, depth):
        cid = ctrl_id(rec)
        rd = Reader(rec.data, 4)
        if cid == 'secd':
            return ''
        if cid == 'cold':
            if rec is self.first_cold:                                # 구역 첫머리 것은 section() 이 따로 쓴다
                return ''
            return self.cold(rd)
        if cid == 'tbl ':
            return self.table(rec, rd, depth)
        if cid in ('head', 'foot'):
            tag = 'header' if cid == 'head' else 'footer'
            apply = pick(['BOTH', 'EVEN', 'ODD'], rd.take('I') & 3)
            lists = para_lists(rec)
            w = h = 0
            if lists and len(lists[0][0].data) >= 16:
                w, h = struct.unpack_from('<II', lists[0][0].data, 8)
            inner = self.paras(lists[0][1] if lists else [], depth + 1)
            return '<hp:ctrl><hp:%s id="%d" applyPageType="%s">%s%s</hp:subList></hp:%s></hp:ctrl>' % (
                tag, self.nid() % 100000, apply, SUBLIST % ('TOP', w, h), inner, tag)
        if cid in ('fn  ', 'en  '):
            tag = 'footNote' if cid == 'fn  ' else 'endNote'
            self.note_no += 1
            lists = para_lists(rec)
            inner = self.paras(lists[0][1] if lists else [], depth + 1)
            return '<hp:ctrl><hp:%s number="%d" suffixChar="41" instId="%d">%s%s</hp:subList></hp:%s></hp:ctrl>' % (
                tag, self.note_no, self.nid(), SUBLIST % ('TOP', 0, 0), inner, tag)
        if cid == 'atno':
            attr, num = rd.take('IH')
            return ('<hp:ctrl><hp:autoNum num="%d" numType="%s"><hp:autoNumFormat type="%s" userChar="" prefixChar="" '
                    'suffixChar="" supscript="0"/></hp:autoNum></hp:ctrl>' % (
                        num or 1, pick(['PAGE', 'FOOTNOTE', 'ENDNOTE', 'PICTURE', 'TABLE', 'EQUATION'], attr & 15),
                        pick(NUMFMT, (attr >> 4) & 255)))
        if cid == 'pgnp':
            attr = rd.take('I')
            rd.take('HH')
            side = rd.take('H') if rd.left() >= 2 else 0
            pos = pick(['NONE', 'TOP_LEFT', 'TOP_CENTER', 'TOP_RIGHT', 'BOTTOM_LEFT', 'BOTTOM_CENTER', 'BOTTOM_RIGHT',
                        'OUTSIDE_TOP', 'OUTSIDE_BOTTOM', 'INSIDE_TOP', 'INSIDE_BOTTOM'], (attr >> 8) & 15)
            return '<hp:ctrl><hp:pageNum pos="%s" formatType="%s" sideChar="%s"/></hp:ctrl>' % (
                pos, pick(NUMFMT, attr & 255), esc(chr(side)) if side >= 32 else '')
        if cid == 'gso ':
            return self.drawing(rec, rd, depth)
        if cid == 'eqed':
            eq = rec.first(hwp5.EQEDIT)
            script = ''
            if eq is not None and len(eq.data) >= 6:
                script = Reader(eq.data, 4).wstr()
            c = self.common(rd)
            c['caption'] = self.caption(hwp5.split_caption(rec, hwp5.EQEDIT)[0], depth)
            return ('<hp:equation %s version="Equation Version 60" baseLine="85" textColor="#000000" baseUnit="1000" '
                    'lineMode="CHAR" font="HancomEQN">%s<hp:shapeComment>수식입니다.</hp:shapeComment><hp:script>%s</hp:script>'
                    '</hp:equation>' % (self.wrap_attrs(c, 'EQUATION'), self.sz_pos(c), esc(script)))
        if cid.startswith('%'):
            return ''
        if cid == 'nwno':                                             # 새 번호로 시작 (쪽·각주·그림·표·수식)
            attr, num = rd.take('IH') if rd.left() >= 6 else (0, 1)
            return '<hp:ctrl><hp:newNum num="%d" numType="%s"/></hp:ctrl>' % (
                num, pick(['PAGE', 'FOOTNOTE', 'ENDNOTE', 'PICTURE', 'TABLE', 'EQUATION'], attr & 15))
        if cid == 'pghd':                                             # 감추기 (머리말·꼬리말·바탕쪽·테두리·배경·쪽 번호)
            a = rd.take('I') if rd.left() >= 4 else 0
            return ('<hp:ctrl><hp:pageHiding hideHeader="%d" hideFooter="%d" hideMasterPage="%d" hideBorder="%d" '
                    'hideFill="%d" hidePageNum="%d"/></hp:ctrl>' % tuple((a >> b) & 1 for b in range(6)))
        if cid in ('bokm', 'pgct', 'idxm', 'tcps', 'tdut', 'form'):
            return ''
        if cid == 'tcmt':
            self.miss('숨은 설명')
            return ''
        lists = para_lists(rec)
        if lists:
            self.miss('알 수 없는 개체 (안의 글자만 옮김)')
            return ''.join(self.box(paras, depth) for _, paras in lists)
        return ''

    def cold(self, rd):
        attr = rd.take('H')
        n = max(1, (attr >> 2) & 255)
        head = '<hp:ctrl><hp:colPr id="" type="%s" layout="%s" colCount="%d"' % (
            pick(['NEWSPAPER', 'BALANCED_NEWSPAPER', 'PARALLEL'], attr & 3), pick(['LEFT', 'RIGHT', 'MIRROR'], (attr >> 10) & 3), n)
        if n < 2 or (attr >> 12) & 1:
            gap = rd.take('H')
            return head + ' sameSz="1" sameGap="%d"/></hp:ctrl>' % (gap if n > 1 else 0)
        rd.take('H')
        cols = [rd.take('HH') for _ in range(n)]
        total = sum(w + g for w, g in cols) or 1
        return head + ' sameSz="0" sameGap="0">%s</hp:colPr></hp:ctrl>' % ''.join(
            '<hp:colSz width="%d" gap="%d"/>' % (w * self.text_width // total, g * self.text_width // total) for w, g in cols)

    def box(self, para_recs, depth, width=0, height=0, treat_as_char=1, fill=1):
        """글자가 든 도형을 한 칸짜리 표로 옮긴다."""
        w = width or 20000
        return ('<hp:tbl id="%d" zOrder="0" numberingType="TABLE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
                'dropcapstyle="None" pageBreak="CELL" repeatHeader="0" rowCnt="1" colCnt="1" cellSpacing="0" '
                'borderFillIDRef="%d" noAdjust="0"><hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" '
                'protect="0"/><hp:pos treatAsChar="%d" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" '
                'vertRelTo="PARA" horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
                '<hp:outMargin left="141" right="141" top="141" bottom="141"/><hp:inMargin left="510" right="510" top="141" '
                'bottom="141"/><hp:tr><hp:tc name="" header="0" hasMargin="0" protect="0" editable="0" dirty="0" '
                'borderFillIDRef="%d">%s%s</hp:subList><hp:cellAddr colAddr="0" rowAddr="0"/><hp:cellSpan colSpan="1" '
                'rowSpan="1"/><hp:cellSz width="%d" height="%d"/><hp:cellMargin left="510" right="510" top="141" bottom="141"/>'
                '</hp:tc></hp:tr></hp:tbl>' % (self.nid(), fill, w, height or 1000, treat_as_char, fill,
                                               SUBLIST % ('CENTER', 0, 0), self.paras(para_recs, depth + 1), w, height or 1000))

    def table(self, rec, rd, depth):
        c = self.common(rd)
        t = rec.first(hwp5.TABLE)
        if t is None:
            return ''
        above, own_kids = hwp5.split_caption(rec, hwp5.TABLE)
        c['caption'] = self.caption(above, depth)
        tr = Reader(t.data)
        tattr, rows, cols, spacing = tr.take('IHHH')
        inm = tr.take('4H')
        tr.take('%dH' % rows) if rows else None
        bf = tr.take('H') if tr.left() >= 2 else 1
        cells = []
        for lh, paras in para_lists(rec, own_kids):
            lr = Reader(lh.data)
            lr.take('i')
            lattr = lr.take('I')
            col, row, cs, rs, w, h = lr.take('HHHHII')
            m = lr.take('4H')
            cbf = lr.take('H')
            if cs < 1 or rs < 1:
                cs, rs = max(cs, 1), max(rs, 1)
            cells.append((row, col, cs, rs, w, h, m, cbf, (lattr >> 5) & 3, paras, (lattr >> 16) & 1))
        if not cells:
            return ''
        rows = max(rows, max(r + rs for r, _, _, rs, *_ in cells))
        cols = max(cols, max(cl + cs for _, cl, cs, *_ in cells))
        # 쪽 나눔 값은 공개 문서의 순서와 반대다 (2 → CELL, 1 → TABLE). 실제 문서를 한글에서 열어 쪽수로 확인했다
        o = ['<hp:tbl %s pageBreak="%s" repeatHeader="%d" rowCnt="%d" colCnt="%d" cellSpacing="%d" borderFillIDRef="%d" '
             'noAdjust="0">%s<hp:inMargin left="%d" right="%d" top="%d" bottom="%d"/>' % (
                 self.wrap_attrs(c, 'TABLE'), pick(['NONE', 'TABLE', 'CELL'], tattr & 3), (tattr >> 2) & 1, rows, cols, spacing,
                 bf if 1 <= bf <= self.lim['fills'] else 1, self.sz_pos(c), inm[0], inm[1], inm[2], inm[3])]
        by_row = {}
        for cell in cells:
            by_row.setdefault(cell[0], []).append(cell)
        for r in sorted(by_row):
            o.append('<hp:tr>')
            for row, col, cs, rs, w, h, m, cbf, va, paras, own in sorted(by_row[r], key=lambda x: x[1]):
                o.append('<hp:tc name="" header="0" hasMargin="%d" protect="0" editable="0" dirty="0" borderFillIDRef="%d">%s%s'
                         '</hp:subList><hp:cellAddr colAddr="%d" rowAddr="%d"/><hp:cellSpan colSpan="%d" rowSpan="%d"/>'
                         '<hp:cellSz width="%d" height="%d"/><hp:cellMargin left="%d" right="%d" top="%d" bottom="%d"/></hp:tc>' % (
                             own, cbf if 1 <= cbf <= self.lim['fills'] else 1, SUBLIST % (pick(['TOP', 'CENTER', 'BOTTOM'], va), 0, 0),
                             self.paras(paras, depth + 1), col, row, cs, rs, w, h, m[0], m[1], m[2], m[3]))
            o.append('</hp:tr>')
        o.append('</hp:tbl>')
        return ''.join(o)

    def drawing(self, rec, rd, depth):
        c = self.common(rd)
        comp = rec.first(hwp5.SHAPE_COMPONENT)
        if comp is None:
            return ''
        above, own_kids = hwp5.split_caption(rec, hwp5.SHAPE_COMPONENT)
        titles = [paras for _, paras in para_lists(rec, above) if paras]
        c['caption'] = self.caption(above, depth)
        pic = comp.first(hwp5.SHAPE_PICTURE)
        if pic is not None:
            xml = self.picture(c, comp, pic)
            if xml:
                return xml
            self.miss('그림')
            return ''.join(self.box(p, depth, c['width'], 0, c['attr'] & 1) for p in titles)      # 제목 글은 잃지 않는다
        texts = []

        def gather(node):
            for _, paras in para_lists(node, own_kids if node is rec else None):
                if paras:
                    texts.append(paras)
            for k in node.kids:
                if k.tag not in (hwp5.LIST_HEADER, hwp5.PARA_HEADER, hwp5.CTRL_HEADER):
                    gather(k)
        gather(rec)
        if not texts:
            gather(comp)
        if not texts or len(texts) == 1:
            xml = self.shape(c, comp, texts[0] if texts else None, depth)
            if xml:
                return xml
        texts = titles + texts
        if texts:
            self.miss('묶은 글상자·글자가 든 도형 (한 칸짜리 표로 옮김)')
            return ''.join(self.box(p, depth, c['width'], c['height'], c['attr'] & 1) for p in texts)
        kind = '묶은 개체' if comp.first(hwp5.SHAPE_CONTAINER) is not None else \
               'OLE 개체·차트' if comp.first(hwp5.SHAPE_OLE) is not None else '도형 (선·사각형·원 등)'
        self.miss(kind)
        return ''

    def field(self, rec):
        """누름틀의 시작 표시. (XML, (id, fieldid)) 를 낸다. 누름틀이 아닌 필드는 표시 없이 글자만 남긴다."""
        if ctrl_id(rec) != '%clk':
            return '', None
        rd = Reader(rec.data, 4)
        rd.take('IB')
        cmd = rd.wstr()
        fid = rd.take('I') if rd.left() >= 4 else 0
        def part(key):
            i = cmd.find(key + ':wstring:')
            if i < 0:
                return ''
            j = cmd.find(':', i + len(key) + 9)
            try:
                n = int(cmd[i + len(key) + 9:j])
            except ValueError:
                return ''
            return cmd[j + 1:j + 1 + n]
        ident = (self.nid(), fid or self.nid())
        return ('<hp:ctrl><hp:fieldBegin id="%d" type="CLICK_HERE" name="" editable="1" dirty="0" zorder="-1" fieldid="%d">'
                '<hp:parameters cnt="4" name=""><hp:integerParam name="Prop">9</hp:integerParam>'
                '<hp:stringParam name="Command" xml:space="preserve">%s</hp:stringParam><hp:stringParam name="Direction">%s'
                '</hp:stringParam><hp:stringParam name="HelpState">%s</hp:stringParam></hp:parameters></hp:fieldBegin></hp:ctrl>' % (
                    ident[0], ident[1], esc(cmd), esc(part('Direction')), esc(part('HelpState')))), ident

    def shape(self, c, comp, text_paras, depth):
        """선·사각형(글상자)·타원을 옮긴다. 그 밖의 도형은 빈 글자를 낸다."""
        d = comp.data
        kind = d[3::-1].decode('latin-1') if len(d) >= 4 else ''
        tag = {'$rec': 'rect', '$lin': 'line', '$ell': 'ellipse'}.get(kind)
        off = 8 if d[:4] == d[4:8] else 4
        if tag is None or len(d) < off + 44 + 48:
            return ''
        x, y, _, _, iw, ih, cw, ch, flip, angle, cx, cy = struct.unpack_from('<iiHHIIIIIhii', d, off)
        nmat = struct.unpack_from('<H', d, off + 42)[0]
        rd = Reader(d, off + 44 + 48 + nmat * 96)
        lcolor, lwidth, lattr = rd.take('IiI') if rd.left() >= 12 else (0, 33, 1)
        rd.take('B')
        fill = ''
        if rd.left() >= 4:
            ftype = rd.take('I')
            if ftype & 1 and rd.left() >= 12:
                face, hatch, _ = rd.take('IIi')
                fill = '<hc:fillBrush><hc:winBrush faceColor="%s" hatchColor="%s" alpha="0"/></hc:fillBrush>' % (
                    color(face), color(hatch) if color(hatch) != 'none' else '#000000')
        iw, ih = iw or cw or c['width'] or 1, ih or ch or c['height'] or 1
        cw, ch = cw or c['width'] or iw, ch or c['height'] or ih
        head = ('<hp:offset x="%d" y="%d"/><hp:orgSz width="%d" height="%d"/><hp:curSz width="%d" height="%d"/>'
                '<hp:flip horizontal="%d" vertical="%d"/><hp:rotationInfo angle="%d" centerX="%d" centerY="%d" rotateimage="1"/>'
                '<hp:renderingInfo><hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
                '<hc:scaMatrix e1="%.6f" e2="0" e3="0" e4="0" e5="%.6f" e6="0"/><hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
                '</hp:renderingInfo><hp:lineShape color="%s" width="%d" style="%s" endCap="FLAT" headStyle="NORMAL" '
                'tailStyle="NORMAL" headfill="1" tailfill="1" headSz="MEDIUM_MEDIUM" tailSz="MEDIUM_MEDIUM" outlineStyle="NORMAL" '
                'alpha="0"/>%s<hp:shadow type="NONE" color="#B2B2B2" offsetX="0" offsetY="0" alpha="0"/>' % (
                    x & 0xFFFFFFFF, y & 0xFFFFFFFF, iw, ih, cw, ch, flip & 1, (flip >> 1) & 1, angle, cx, cy, cw / iw, ch / ih,
                    color(lcolor) if color(lcolor) != 'none' else '#000000', max(0, lwidth), pick(LINE[:12], lattr & 0x3F, 1),
                    fill if tag != 'line' else ''))
        attrs = '%s href="" groupLevel="0" instid="%d"' % (self.wrap_attrs(c, 'PICTURE'), self.nid())
        if tag == 'line':
            rec = comp.first(hwp5.SHAPE_LINE)
            sx, sy, ex, ey = struct.unpack_from('<4i', rec.data) if rec is not None and len(rec.data) >= 16 else (0, 0, iw, 0)
            return '<hp:line %s isReverseHV="0">%s<hc:startPt x="%d" y="%d"/><hc:endPt x="%d" y="%d"/>%s</hp:line>' % (
                attrs, head, sx, sy, ex, ey, self.sz_pos(c))
        if tag == 'ellipse':
            rec = comp.first(hwp5.SHAPE_ELLIPSE)
            v = struct.unpack_from('<14i', rec.data, 4) if rec is not None and len(rec.data) >= 60 else \
                (iw // 2, ih // 2, iw, ih // 2, iw // 2, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            names = ('center', 'ax1', 'ax2', 'start1', 'end1', 'start2', 'end2')
            pts = ''.join('<hc:%s x="%d" y="%d"/>' % (n, v[i * 2], v[i * 2 + 1]) for i, n in enumerate(names))
            return '<hp:ellipse %s intervalDirty="0" hasArcPr="0" arcType="NORMAL">%s%s%s</hp:ellipse>' % (
                attrs, head, pts, self.sz_pos(c))
        rec = comp.first(hwp5.SHAPE_RECT)
        pts = struct.unpack_from('<8i', rec.data, 1) if rec is not None and len(rec.data) >= 33 else (0, 0, iw, 0, iw, ih, 0, ih)
        ratio = rec.data[0] if rec is not None and rec.data else 0
        draw = ''
        if text_paras:
            lh = next((k for k in comp.kids if k.tag == hwp5.LIST_HEADER), None)
            va, m, last = 0, (283, 283, 283, 283), iw
            if lh is not None and len(lh.data) >= 20:
                va = (struct.unpack_from('<I', lh.data, 4)[0] >> 5) & 3
                m = struct.unpack_from('<4H', lh.data, 8)
                last = struct.unpack_from('<I', lh.data, 16)[0] or iw
            draw = ('<hp:drawText lastWidth="%d" name="" editable="0">%s%s</hp:subList><hp:textMargin left="%d" right="%d" '
                    'top="%d" bottom="%d"/></hp:drawText>' % (last, SUBLIST % (pick(['TOP', 'CENTER', 'BOTTOM'], va), 0, 0),
                                                              self.paras(text_paras, depth + 1), m[0], m[1], m[2], m[3]))
        return ('<hp:rect %s ratio="%d">%s%s<hc:pt0 x="%d" y="%d"/><hc:pt1 x="%d" y="%d"/><hc:pt2 x="%d" y="%d"/>'
                '<hc:pt3 x="%d" y="%d"/>%s</hp:rect>' % ((attrs, ratio, head, draw) + tuple(pts) + (self.sz_pos(c),)))

    def picture(self, c, comp, pic):
        d = pic.data
        if len(d) < 73:
            return ''
        # 테두리 색·굵기·속성(12) + 네 꼭짓점(32) + 자르기(16) + 안쪽 여백(8) + 밝기·명암·효과(3) + 묶음 자료 번호(2)
        crop = struct.unpack_from('<4i', d, 44)
        bin_id = struct.unpack_from('<H', d, 71)[0]
        items = [b for b in self.doc.info['bin_data'] if b['kind'] in (1, 2)]
        item = next((b for b in self.doc.info['bin_data'] if b['id'] == bin_id and b['kind'] in (1, 2)), None)
        if item is None and 1 <= bin_id <= len(self.doc.info['bin_data']):
            item = self.doc.info['bin_data'][bin_id - 1]
        if item is None or item not in items:
            return ''
        if item['id'] not in self.images:
            raw = self.doc.bin(item)
            ext = (item['ext'] or 'png').lower()
            if raw is None or ext not in MEDIA:
                return ''
            self.images[item['id']] = ('image%d' % (len(self.images) + 1), ext, raw)
        name = self.images[item['id']][0]
        w, h = c['width'] or 1, c['height'] or 1
        cr = Reader(comp.data, 8 if len(comp.data) >= 8 and comp.data[:4] == comp.data[4:8] else 4)
        cr.take('ii')
        cr.take('HH')
        ow, oh = cr.take('II') if cr.left() >= 8 else (w, h)
        ow, oh = ow or w, oh or h
        cl, ct, crr, cb = crop
        if crr <= cl or cb <= ct:
            cl, ct, crr, cb = 0, 0, ow, oh
        # 그림 원본의 크기. 자르기 자리와 같은 자로 적는다 (orgSz 를 적으면 자른 범위보다 작아져 그림이 줄어 보인다)
        dw, dh = crr, cb
        px = image_size(self.images[item['id']][2])
        if px and px[0] and px[1]:
            pw, ph = px[0] * 75, px[1] * 75
            whole = cl <= 0 and ct <= 0 and abs(crr / cb - pw / ph) < 0.02 * pw / ph
            if not whole and pw >= crr and ph >= cb:
                dw, dh = pw, ph                      # 일부만 잘라 쓴 그림
        return ('<hp:pic %s href="" groupLevel="0" instid="%d" reverse="0"><hp:offset x="0" y="0"/>'
                '<hp:orgSz width="%d" height="%d"/><hp:curSz width="%d" height="%d"/><hp:flip horizontal="0" vertical="0"/>'
                '<hp:rotationInfo angle="0" centerX="%d" centerY="%d" rotateimage="1"/><hp:renderingInfo>'
                '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/><hc:scaMatrix e1="%.6f" e2="0" e3="0" e4="0" e5="%.6f" e6="0"/>'
                '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
                '<hc:img binaryItemIDRef="%s" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
                '<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="%d" y="0"/><hc:pt2 x="%d" y="%d"/><hc:pt3 x="0" y="%d"/></hp:imgRect>'
                '<hp:imgClip left="%d" right="%d" top="%d" bottom="%d"/><hp:inMargin left="0" right="0" top="0" bottom="0"/>'
                '<hp:imgDim dimwidth="%d" dimheight="%d"/><hp:effects/>%s</hp:pic>' % (
                    self.wrap_attrs(c, 'PICTURE'), self.nid(), ow, oh, w, h, w // 2, h // 2, w / ow, h / oh, name,
                    ow, ow, oh, oh, cl, crr, ct, cb, dw, dh, self.sz_pos(c)))

    # ── 구역
    def section(self, top):
        paras = [r for r in top if r.tag == hwp5.PARA_HEADER]
        first = ''
        if paras:
            p0 = parse_para(paras[0])
            secd = next((k for k in p0.ctrls if ctrl_id(k) == 'secd'), None)
            cold = next((k for k in p0.ctrls if ctrl_id(k) == 'cold'), None)
            self.first_cold = cold
            first = self.secpr(secd) + (self.cold(Reader(cold.data, 4)) if cold is not None else
                                        '<hp:ctrl><hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" sameSz="1" sameGap="0"/></hp:ctrl>')
        out = ['%s<hs:sec %s>' % (XML, NS)]
        for i, r in enumerate(paras):
            out.append(self.para(r, 0, first if i == 0 else None))
        if not paras:
            out.append(self.paras([]))
        out.append('</hs:sec>')
        return ''.join(out)

    def secpr(self, secd):
        gap, tab, outline, start = 1134, 8000, 1, (0, 0, 0, 0)
        page = (59528, 84188, 8504, 8504, 5668, 4252, 4252, 4252, 0, 0)
        fills = []
        if secd is not None:
            rd = Reader(secd.data, 4)
            rd.take('I')
            gap = rd.take('H')
            rd.take('HH')
            tab = rd.take('I')
            outline = rd.take('H')
            start = rd.take('4H')
            pd = secd.first(hwp5.PAGE_DEF)
            if pd is not None and len(pd.data) >= 40:
                page = struct.unpack_from('<10I', pd.data)
            for k in secd.kids:
                if k.tag == hwp5.PAGE_BORDER_FILL and len(k.data) >= 14:
                    fills.append(struct.unpack_from('<I5H', k.data))
        w, h, left, right, top, bottom, header, footer, gutter, pattr = page
        self.text_width = max(1000, (h if pattr & 1 else w) - left - right - gutter)
        o = ['<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="%d" tabStop="%d" tabStopVal="%d" tabStopUnit="HWPUNIT" '
             'outlineShapeIDRef="%d" memoShapeIDRef="0" textVerticalWidthHead="0" masterPageCnt="0">'
             '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
             '<hp:startNum pageStartsOn="BOTH" page="%d" pic="%d" tbl="%d" equation="%d"/>'
             '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" hideFirstMasterPage="0" border="SHOW_ALL" fill="SHOW_ALL" '
             'hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
             '<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
             '<hp:pagePr landscape="%s" width="%d" height="%d" gutterType="%s">'
             '<hp:margin header="%d" footer="%d" gutter="%d" left="%d" right="%d" top="%d" bottom="%d"/></hp:pagePr>%s' % (
                 gap, tab or 8000, (tab or 8000) // 2, outline if outline <= len(self.doc.info['numberings']) else 0,
                 start[0], start[1], start[2], start[3], 'NARROWLY' if pattr & 1 else 'WIDELY', w, h,
                 pick(['LEFT_ONLY', 'LEFT_RIGHT', 'TOP_BOTTOM'], (pattr >> 1) & 3), header, footer, gutter, left, right, top, bottom,
                 NOTE_PR)]
        for i, kind in enumerate(('BOTH', 'EVEN', 'ODD')):
            attr, l, r, t, b, bf = fills[i] if i < len(fills) else (0, 1417, 1417, 1417, 1417, 1)
            o.append('<hp:pageBorderFill type="%s" borderFillIDRef="%d" textBorder="%s" headerInside="%d" footerInside="%d" '
                     'fillArea="PAPER"><hp:offset left="%d" right="%d" top="%d" bottom="%d"/></hp:pageBorderFill>' % (
                         kind, bf if 1 <= bf <= self.lim['fills'] else 1, 'CONTENT' if attr & 1 else 'PAPER',
                         (attr >> 1) & 1, (attr >> 2) & 1, l, r, t, b))
        o.append('</hp:secPr>')
        return ''.join(o)


# ───────────────────────── 꾸러미 ─────────────────────────

def convert(src, dst):
    """src(.hwp) 를 dst(.hwpx) 로 바꾼다. 옮기지 못한 것의 목록(문장들)을 낸다."""
    doc = hwp5.Hwp(src)
    header, limits = build_header(doc, len(doc.sections))
    cv = Converter(doc, limits)
    sections = [cv.section(top) for top in doc.sections]
    title = next((t.strip() for t in cv.plain if t.strip()), os.path.splitext(os.path.basename(src))[0])[:80]
    items = ['<opf:item id="header" href="Contents/header.xml" media-type="application/xml"/>']
    for name, ext, _ in cv.images.values():
        items.append('<opf:item id="%s" href="BinData/%s.%s" media-type="%s" isEmbeded="1"/>' % (name, name, ext, MEDIA[ext]))
    items += ['<opf:item id="section%d" href="Contents/section%d.xml" media-type="application/xml"/>' % (i, i)
              for i in range(len(sections))]
    items.append('<opf:item id="settings" href="settings.xml" media-type="application/xml"/>')
    spine = ['<opf:itemref idref="header" linear="yes"/>'] + ['<opf:itemref idref="section%d" linear="yes"/>' % i
                                                              for i in range(len(sections))]
    hpf = ('%s<opf:package %s version="" unique-identifier="" id=""><opf:metadata><opf:title>%s</opf:title>'
           '<opf:language>ko</opf:language><opf:meta name="creator" content="text"/><opf:meta name="subject" content="text"/>'
           '<opf:meta name="description" content="text"/><opf:meta name="lastsaveby" content="text"/>'
           '<opf:meta name="keyword" content="text"/></opf:metadata><opf:manifest>%s</opf:manifest><opf:spine>%s</opf:spine>'
           '</opf:package>' % (XML, NS, esc(title), ''.join(items), ''.join(spine)))
    rdf = ['%s<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="">'
           '<ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" rdf:resource="Contents/header.xml"/>'
           '</rdf:Description><rdf:Description rdf:about="Contents/header.xml"><rdf:type '
           'rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#HeaderFile"/></rdf:Description>' % XML]
    for i in range(len(sections)):
        n = 'Contents/section%d.xml' % i
        rdf.append('<rdf:Description rdf:about=""><ns0:hasPart xmlns:ns0="http://www.hancom.co.kr/hwpml/2016/meta/pkg#" '
                   'rdf:resource="%s"/></rdf:Description><rdf:Description rdf:about="%s"><rdf:type '
                   'rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#SectionFile"/></rdf:Description>' % (n, n))
    rdf.append('<rdf:Description rdf:about=""><rdf:type rdf:resource="http://www.hancom.co.kr/hwpml/2016/meta/pkg#Document"/>'
               '</rdf:Description></rdf:RDF>')
    files = [('mimetype', b'application/hwp+zip'),
             ('version.xml', ('%s<hv:HCFVersion xmlns:hv="http://www.hancom.co.kr/hwpml/2011/version" '
                              'tagetApplication="WORDPROCESSOR" major="5" minor="1" micro="1" buildNumber="0" os="1" '
                              'xmlVersion="1.5" application="hwpxin" appVersion="1, 0, 0, 0"/>' % XML).encode('utf-8')),
             ('Contents/header.xml', header.encode('utf-8'))]
    files += [('BinData/%s.%s' % (name, ext), raw) for name, ext, raw in cv.images.values()]
    files += [('Contents/section%d.xml' % i, s.encode('utf-8')) for i, s in enumerate(sections)]
    files += [('Preview/PrvText.txt', '\r\n'.join(cv.plain)[:1000].encode('utf-8')),
              ('settings.xml', ('%s<ha:HWPApplicationSetting xmlns:ha="http://www.hancom.co.kr/hwpml/2011/app" '
                                'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0"><ha:CaretPosition listIDRef="0" '
                                'paraIDRef="0" pos="0"/></ha:HWPApplicationSetting>' % XML).encode('utf-8')),
              ('META-INF/container.rdf', ''.join(rdf).encode('utf-8')),
              ('Contents/content.hpf', hpf.encode('utf-8')),
              ('META-INF/container.xml', ('%s<ocf:container xmlns:ocf="urn:oasis:names:tc:opendocument:xmlns:container" '
                                          'xmlns:hpf="http://www.hancom.co.kr/schema/2011/hpf"><ocf:rootfiles>'
                                          '<ocf:rootfile full-path="Contents/content.hpf" media-type="application/hwpml-package+xml"/>'
                                          '<ocf:rootfile full-path="Preview/PrvText.txt" media-type="text/plain"/>'
                                          '<ocf:rootfile full-path="META-INF/container.rdf" media-type="application/rdf+xml"/>'
                                          '</ocf:rootfiles></ocf:container>' % XML).encode('utf-8')),
              ('META-INF/manifest.xml', ('%s<odf:manifest xmlns:odf="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>' % XML).encode('utf-8'))]
    tmp = dst + '.tmp-hwpxin'
    with zipfile.ZipFile(tmp, 'w') as z:
        for name, data in files:
            zi = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_STORED if name == 'mimetype' else zipfile.ZIP_DEFLATED
            z.writestr(zi, data)
    os.replace(tmp, dst)
    notes = ['%s %d개' % (k, v) for k, v in cv.notes.items()]
    if doc.distributed:
        notes.append('배포용 문서였습니다. 변환한 파일은 고칠 수 있습니다.')
    return notes


def target_for(src):
    base = os.path.splitext(src)[0]
    return base + '.hwpx' if not os.path.exists(base + '.hwpx') else base + '_변환.hwpx'


def is_hwp(path):
    try:
        with open(path, 'rb') as f:
            return f.read(8) == b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' and not path.lower().endswith(('.xls', '.doc', '.ppt'))
    except OSError:
        return False


def ensure_hwpx(path, say=print, into=None):
    """.hwp 면 같은 이름의 .hwpx 로 바꿔 두고 그 경로를 낸다 (into 폴더를 주면 그 안에, 없으면 원본 옆에).
    같은 이름의 .hwpx 가 이미 있으면 그것을 쓴다. .hwp 가 아니면 받은 경로를 그대로 낸다."""
    if not is_hwp(path):
        return path
    dst = os.path.splitext(path)[0] + '.hwpx'
    if into:
        os.makedirs(into, exist_ok=True)
        dst = os.path.join(into, os.path.basename(dst))
    if os.path.exists(dst):
        say('같은 이름의 .hwpx 가 이미 있어 그 파일을 씁니다: %s' % dst)
        return dst
    notes = convert(path, dst)
    say('예전 형식(.hwp)이라 .hwpx 로 바꿨습니다: %s' % dst)
    for n in notes:
        say('  옮기지 못했거나 다르게 옮긴 것: ' + n)
    return dst


def main():
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding='utf-8')
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('hwp')
    ap.add_argument('-o', '--out')
    a = ap.parse_args()
    dst = a.out or target_for(a.hwp)
    try:
        notes = convert(a.hwp, dst)
    except hwp5.HwpError as e:
        raise SystemExit('%s: %s' % (os.path.basename(a.hwp), e))
    except OSError as e:
        raise SystemExit('%s: 파일을 읽거나 쓰지 못했습니다 (%s).' % (os.path.basename(a.hwp), e))
    print('바꿨습니다: %s' % dst)
    if notes:
        print('옮기지 못했거나 다르게 옮긴 것:')
        for n in notes:
            print('  - ' + n)
    print('한글에서 열어 모양을 확인해 주세요. 줄 나눔과 쪽 나눔은 한글이 다시 계산합니다.')


if __name__ == '__main__':
    main()

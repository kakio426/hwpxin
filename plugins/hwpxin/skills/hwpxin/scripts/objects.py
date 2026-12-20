#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""한글 개체 만들기: 수식, 차트, 그림. 글 속 표시를 실제 개체로 바꾼다.

글 속 표시 (newdoc.py 원고, exam.py 문항, edit_hwpx.py 의 새 글자에서 같이 쓴다)
  $\\frac{3}{4}+\\frac{1}{6}$   한글 수식. 3/4 처럼 빗금으로 적어도 위아래 분수가 된다 ($3/4$, 대분수는 $1\\frac{2}{3}$)
  **글자**                    굵게
  __글자__                    밑줄

다른 스크립트에서 쓰는 것: equation(), chart_part(), chart_element(), picture(), parts(), embed().
"""
import math
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

MM = 283.465


class ObjectError(Exception):
    """수식·차트·그림을 만들 수 없을 때. 이유를 한 문장으로 담는다."""


def esc(s):
    return s.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;')


# ───────────────────────── 수식 ─────────────────────────
# 흔히 쓰는 LaTeX 를 한글 수식 편집기의 말로 바꾸고, 놓일 자리의 크기를 함께 셈한다.

SYMBOL = {                                   # 명령: (한글 수식 말, 글자 폭)
    'times': ('TIMES', 1), 'div': ('DIVIDE', 1), 'pm': ('+-', 1), 'mp': ('-+', 1), 'cdot': ('cdot', .4), 'ast': ('AST', .6),
    'le': ('LEQ', 1), 'leq': ('LEQ', 1), 'ge': ('GEQ', 1), 'geq': ('GEQ', 1), 'ne': ('!=', 1), 'neq': ('!=', 1), 'lt': ('<', 1), 'gt': ('>', 1),
    'approx': ('APPROX', 1), 'fallingdotseq': ('≒', 1), 'doteqdot': ('≒', 1), 'equiv': ('==', 1), 'sim': ('SIM', 1), 'cong': ('CONG', 1), 'propto': ('PROPTO', 1),
    'pi': ('pi', .6), 'alpha': ('alpha', .6), 'beta': ('beta', .6), 'gamma': ('gamma', .6), 'delta': ('delta', .6), 'theta': ('theta', .6),
    'lambda': ('lambda', .6), 'mu': ('mu', .6), 'sigma': ('sigma', .6), 'omega': ('omega', .7), 'phi': ('phi', .6), 'rho': ('rho', .6),
    'Delta': ('DELTA', .8), 'Sigma': ('SIGMA', .8), 'Omega': ('OMEGA', .8),
    'triangle': ('△', 1), 'square': ('□', 1), 'Box': ('□', 1), 'bigcirc': ('○', 1), 'angle': ('ANGLE', .9), 'perp': ('BOT', .9), 'parallel': ('∥', .7),
    'circ': ('CIRC', .4), 'degree': ('DEG', .4), 'infty': ('INF', 1), 'therefore': ('THEREFORE', 1), 'because': ('BECAUSE', 1),
    'in': ('IN', .9), 'notin': ('NOTIN', .9), 'subset': ('SUBSET', 1), 'cup': ('CUP', .9), 'cap': ('SMALLINTER', .9), 'emptyset': ('EMPTYSET', .8),
    'to': ('->', 1), 'rightarrow': ('->', 1), 'leftarrow': ('larrow', 1), 'Rightarrow': ('RARROW', 1), 'leftrightarrow': ('<->', 1),
    'cdots': ('CDOTS', 1), 'dots': ('LDOTS', 1), 'ldots': ('LDOTS', 1), 'prime': ('prime', .3), 'ell': ('ℓ', .5), 'quad': ('~~~~', 1), 'qquad': ('~~~~~~~~', 2),
    'sum': ('sum', 1.2), 'prod': ('prod', 1.2), 'int': ('int', .7), 'lim': ('lim', 1.4),
}
ROMAN = ('sin', 'cos', 'tan', 'log', 'ln', 'max', 'min')
ACCENT = {'overline': 'bar', 'bar': 'bar', 'vec': 'vec', 'hat': 'hat', 'overrightarrow': 'vec', 'boxed': 'BOX', 'underline': 'under', 'dot': 'dot'}
CHARS = {'×': ('TIMES', 1), '÷': ('DIVIDE', 1), '≤': ('LEQ', 1), '≥': ('GEQ', 1), '≠': ('!=', 1), '≒': ('≒', 1), 'π': ('pi', .6), '−': ('-', 1),
         '·': ('cdot', .4), '°': ('DEG', .4), '²': None, '³': None}
FRAC_GAP = 0.15                              # 분수 막대와 위아래 글자 사이 (글자 크기 1 기준)
AXIS = 0.37                                  # 글줄 밑에서 분수 막대까지의 높이


class Box:
    """수식 조각: 한글 수식 말, 폭, 글줄 위 높이, 글줄 아래 깊이 (글자 크기 1 기준)."""

    def __init__(self, script, w, up=0.85, down=0.15):
        self.script, self.w, self.up, self.down = script, w, up, down


def row(boxes):
    if not boxes:
        return Box('', 0)
    return Box(' '.join(b.script for b in boxes if b.script), sum(b.w for b in boxes), max(b.up for b in boxes), max(b.down for b in boxes))


def frac(a, b):
    ha, hb = a.up + a.down, b.up + b.down
    return Box('{{%s} over {%s}}' % (a.script, b.script), max(a.w, b.w) + 0.5, AXIS + FRAC_GAP + ha, hb + FRAC_GAP - AXIS)


class Math:
    def __init__(self, src):
        self.s, self.i = src, 0

    def fail(self, why):
        raise ObjectError('수식을 읽지 못했습니다: $%s$ (%s)' % (self.s, why))

    def peek(self):
        return self.s[self.i] if self.i < len(self.s) else ''

    def group(self):
        """다음 { } 묶음 또는 글자 하나."""
        while self.peek() == ' ':
            self.i += 1
        if self.peek() == '{':
            self.i += 1
            b = self.seq('}')
            if self.peek() != '}':
                self.fail('닫는 } 가 없습니다')
            self.i += 1
            return b
        if not self.peek():
            self.fail('뒤에 올 것이 없습니다')
        return self.atom(single=True)

    def raw(self):
        """{ } 안의 글자 그대로 (\\text 용)."""
        m = re.match(r'\s*\{([^{}]*)\}', self.s[self.i:])
        if not m:
            self.fail('\\text 뒤에 { } 가 없습니다')
        self.i += m.end()
        return m.group(1)

    def seq(self, stop=''):
        out = []
        while self.i < len(self.s):
            c = self.peek()
            if c == stop or (stop == '\\right' and self.s.startswith('\\right', self.i)):
                break
            if c == '}':
                self.fail('짝이 없는 } 가 있습니다')
            if c == ' ':
                self.i += 1
                continue
            if c in '^_':
                self.i += 1
                sub = self.group()
                base = out.pop() if out else Box('{}', 0)
                big = base.script in ('sum', 'prod', 'lim')
                k = 0.62
                if c == '^':
                    out.append(Box('%s^{%s}' % (base.script, sub.script), base.w + (0 if big else sub.w * k), base.up + (0.7 if big else 0.3), base.down))
                else:
                    out.append(Box('%s_{%s}' % (base.script, sub.script), max(base.w, sub.w * k) if big else base.w + sub.w * k, base.up, base.down + (0.7 if big else 0.2)))
                continue
            out.append(self.atom())
            # 빗금 분수: 3/4, {a+b}/{c}
            if self.peek() == '/' and re.match(r'/\s*[\w{□△○]', self.s[self.i:]):
                self.i += 1
                top = out.pop()
                out.append(frac(top, self.group() if self.peek() == '{' else self.atom()))
        return row(out)

    def atom(self, single=False):
        c = self.peek()
        if c == '{':
            return self.group()
        if c == '\\':
            return self.command()
        num = re.match(r'\d' if single else r'\d+(?:,\d{3})*(?:\.\d+)?', self.s[self.i:])
        if num:
            t = num.group(0)
            self.i += len(t)
            return Box(t, sum(0.25 if x in ',.' else 0.5 for x in t))
        self.i += 1
        if c in '²³':
            self.fail('제곱은 ^2 로 적습니다')
        if c in CHARS:
            return Box(*CHARS[c])
        if unicodedata.east_asian_width(c) in 'WF' and c not in '□△○':
            m = re.match(r'[가-힣]*', self.s[self.i:])         # 이어진 한글은 한 묶음
            t = c + m.group(0)
            self.i += m.end()
            return Box('"%s"' % t, len(t))
        if c in '+-=<>':
            return Box(c, 1.0)
        if c in '"#&~`%$':
            return Box('"%s"' % c if c != '"' else '', 0.6)
        return Box(c, 0.35 if c in '()[].,:;|!\'' else 1.0 if c in '□△○' else 0.55)

    def command(self):
        m = re.match(r'\\([A-Za-z]+|.)', self.s[self.i:])
        if not m:
            self.fail('\\ 뒤에 명령이 없습니다')
        name = m.group(1)
        self.i += m.end()
        if name in ('frac', 'dfrac', 'tfrac'):
            a = self.group()
            return frac(a, self.group())
        if name == 'sqrt':
            n = re.match(r'\s*\[([^\]]*)\]', self.s[self.i:])
            if n:
                self.i += n.end()
            b = self.group()
            return Box(('root {%s} of {%s}' % (n.group(1), b.script)) if n else 'sqrt {%s}' % b.script, b.w + 0.75, b.up + 0.15, b.down)
        if name in ('text', 'mathrm', 'textbf', 'mathbf', 'operatorname'):
            t = self.raw()
            return Box('"%s"' % t.replace('"', ''), sum(1.0 if unicodedata.east_asian_width(x) in 'WF' else 0.55 for x in t))
        if name in ACCENT:
            b = self.group()
            pad = 0.4 if name == 'boxed' else 0
            return Box('%s {%s}' % (ACCENT[name], b.script), b.w + pad, b.up + 0.2, b.down + pad / 2)
        if name == 'left':
            return self.fence()
        if name == 'begin':
            return self.grid()
        if name in SYMBOL:
            return Box(*SYMBOL[name])
        if name in ROMAN:
            return Box(name, len(name) * 0.5 + 0.2)
        if name in (',', ':', ';', ' ', '!'):
            return Box('' if name == '!' else '`' if name == ',' else '~', 0 if name == '!' else 0.25)
        if name in '{}':
            return Box('LBRACE' if name == '{' else 'RBRACE', 0.5)
        if name in '%$#&_':
            return Box('"%s"' % name, 0.6)
        self.fail('\\%s 은(는) 쓸 수 없는 명령입니다' % name)

    def delim(self):
        m = re.match(r'\s*(\\[{}|]|[()\[\]|.<>])', self.s[self.i:])
        if not m:
            self.fail('\\left, \\right 뒤에 괄호가 없습니다')
        self.i += m.end()
        return m.group(1).replace('\\', '')

    def fence(self):
        a = self.delim()
        b = self.seq('\\right')
        if not self.s.startswith('\\right', self.i):
            self.fail('\\left 의 짝 \\right 가 없습니다')
        self.i += len('\\right')
        z = self.delim()
        return Box('LEFT %s %s RIGHT %s' % (a, b.script, z), b.w + 0.9, b.up + 0.05, b.down + 0.05)

    def grid(self):
        env = self.raw()
        kind = {'cases': 'cases', 'matrix': 'matrix', 'pmatrix': 'pmatrix', 'bmatrix': 'bmatrix', 'vmatrix': 'dmatrix', 'aligned': 'eqalign', 'align': 'eqalign'}.get(env)
        end = self.s.find('\\end{%s}' % env, self.i)
        if not kind or end < 0:
            self.fail('\\begin{%s} 은(는) 쓸 수 없거나 \\end 가 없습니다' % env)
        body, self.i = self.s[self.i:end], end + len('\\end{%s}' % env)
        lines = [[Math(c).seq() for c in re.split(r'(?<!\\)&', ln)] for ln in re.split(r'\\\\', body) if ln.strip()]
        cols = max(len(x) for x in lines)
        w = sum(max([x[k].w for x in lines if k < len(x)] or [0]) for k in range(cols)) + 0.6 * cols + 0.6
        h = sum(max(b.up + b.down for b in x) + 0.3 for x in lines)
        return Box('{%s{%s}}' % (kind, ' # '.join(' & '.join(b.script for b in x) for x in lines)), w, h / 2 + AXIS, h / 2 - AXIS)


def math_box(src):
    p = Math(src.strip())
    b = p.seq()
    if not b.script:
        raise ObjectError('빈 수식입니다.')
    return b


def equation(src, size=10.0, oid=1, color='#000000'):
    """수식 개체 XML 과 높이(글자 크기의 배수). size 는 둘레 글자의 크기(pt)."""
    b = math_box(src)
    unit = int(round(size * 100))
    h = b.up + b.down
    xml = ('<hp:equation id="%d" zOrder="0" numberingType="EQUATION" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" '
           'dropcapstyle="None" version="Equation Version 60" baseLine="%d" textColor="%s" baseUnit="%d" lineMode="CHAR" font="HYhwpEQ">'
           '<hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" protect="0"/>'
           '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" '
           'horzRelTo="PARA" vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/>'
           '<hp:outMargin left="56" right="56" top="0" bottom="0"/><hp:shapeComment>수식입니다.</hp:shapeComment>'
           '<hp:script>%s</hp:script></hp:equation>' % (oid, round(100 * b.up / h), color, unit, math.ceil(b.w * unit), math.ceil(h * unit), esc(b.script)))
    return xml, h


# ───────────────────────── 글 속 표시 ─────────────────────────
# 달러 기호가 돈으로 쓰인 글("$5 and $10")을 건드리지 않게, 안쪽이 빈칸으로 시작하거나 끝나면 수식으로 보지 않는다.

MATH = r'\$\$?(?![\s$])(?:\\.|[^$\\\n])+?(?<![\s\\])\$\$?(?!\d)'
MARKUP = re.compile(r'(%s)|\*\*(?![\s*])(.+?)(?<![\s*])\*\*|(?<!_)__(?![\s_])(.+?)(?<![\s_])__(?!_)' % MATH)


def parts(text):
    """글을 조각으로 나눈다: [(종류, 글자, 굵게, 밑줄)]. 종류는 'text' 또는 'math'."""
    out = []

    def walk(t, bold, under):
        at = 0
        for m in MARKUP.finditer(t):
            if m.start() > at:
                out.append(('text', t[at:m.start()], bold, under))
            if m.group(1):
                out.append(('math', m.group(1).strip('$'), bold, under))
            elif m.group(2):
                walk(m.group(2), True, under)
            else:
                walk(m.group(3), bold, True)
            at = m.end()
        if at < len(t):
            out.append(('text', t[at:], bold, under))
    walk(text, False, False)
    return out


def plain(text):
    """표시를 뺀 글 (폭 어림과 미리보기에)."""
    out = []
    for kind, t, _, _ in parts(text):
        out.append(re.sub(r'\\d?frac\{([^{}]*)\}\{([^{}]*)\}', r'\1/\2', t) if kind == 'math' else t)
    return ''.join(out)


SLASH = re.compile(r'(?<![\d/.,$\\{}])(?:(\d+) )?(\d{1,3})\s?/\s?(\d{1,3})(?![\d/}]|[.,]\d)')


def slash_to_math(text):
    """수학 글의 3/4, 1 2/3 을 수식 표시로. 이미 수식인 곳은 그대로 둔다. (바뀐 글, 바꾼 수)."""
    n = [0]

    def sub(t):
        def one(m):
            n[0] += 1
            return '$%s\\frac{%s}{%s}$' % (m.group(1) or '', m.group(2), m.group(3))
        return SLASH.sub(one, t)
    out, at = [], 0
    for m in re.finditer(MATH, text):
        out += [sub(text[at:m.start()]), m.group(0)]
        at = m.end()
    out.append(sub(text[at:]))
    return ''.join(out), n[0]


# ───────────────────────── 차트 ─────────────────────────

CHART_NS = ('xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"')
CHART_KIND = {'막대': 'col', '세로막대': 'col', '가로막대': 'bar', '누적막대': 'stack', '꺾은선': 'line', '선': 'line', '원': 'pie', '도넛': 'ring', '띠': 'band'}
PALETTE = ['#3B6FB6', '#F2A541', '#6BAF6B', '#C75D5D', '#8E7CC3', '#7F8C8D', '#4FB0C6', '#D98CB3']


def load_json(text):
    """원고 읽기. JSON 안에서 \\frac 을 \\\\frac 으로 적지 않아 깨지는 일이 잦아, 수식 명령 앞의 \\ 는 하나여도 받는다."""
    import json
    names = sorted(set(SYMBOL) | set(ACCENT) | {'frac', 'dfrac', 'tfrac', 'sqrt', 'left', 'right', 'text', 'mathrm', 'overline', 'cdots', 'ldots', 'quad'}, key=len, reverse=True)
    names = [x for x in names if re.match(r'[A-Za-z]{2,}$', x)]
    return json.loads(re.sub(r'(?<!\\)\\(?=(?:%s)(?![A-Za-z]))' % '|'.join(names), lambda m: '\\\\', text))


def check_chart(c, where='chart'):
    """{"type": "막대", "cat": […], "series": {"이름": [수…]}, "title": …, "unit": …, "size": [너비mm, 높이mm], "min": …, "max": …}"""
    if not isinstance(c, dict):
        raise ObjectError('%s: 차트는 {"type": "막대", "cat": […], "series": {"이름": [수…]}} 꼴이어야 합니다.' % where)
    extra = set(c) - {'type', 'cat', 'series', 'title', 'unit', 'size', 'min', 'max', 'step', 'labels', 'colors'}
    if extra:
        raise ObjectError('%s: 차트에 쓸 수 없는 이름입니다 (%s). 쓸 수 있는 것은 type, cat, series, title, unit, size, min, max, step, labels, colors 입니다.' % (where, ', '.join(sorted(extra))))
    kind = CHART_KIND.get(str(c.get('type', '막대')).replace(' ', '').replace('그래프', '').replace('차트', ''))
    if not kind:
        raise ObjectError('%s: 모르는 차트입니다 (%s). 쓸 수 있는 것은 %s 입니다.' % (where, c.get('type'), ', '.join(CHART_KIND)))
    cat, series = c.get('cat'), c.get('series')
    if isinstance(series, list) and series and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in series):
        series = {c.get('title') or '값': series}
    if not isinstance(cat, list) or not cat or not isinstance(series, dict) or not series:
        raise ObjectError('%s: 차트에는 cat(항목 이름들)과 series({"이름": [수…]})가 있어야 합니다.' % where)
    for name, vals in series.items():
        if not isinstance(vals, list) or len(vals) != len(cat):
            raise ObjectError('%s: "%s" 의 값이 %s개인데 항목은 %d개입니다.' % (where, name, len(vals) if isinstance(vals, list) else '?', len(cat)))
        for v in vals:
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
                raise ObjectError('%s: "%s" 의 값은 수여야 합니다 (%r). 단위는 unit 에 적습니다.' % (where, name, v))
    if kind in ('pie', 'ring') and len(series) > 1:
        raise ObjectError('%s: 원 차트에는 값 묶음이 하나만 들어갑니다. 여럿을 견주려면 막대나 띠로 합니다.' % where)
    if c.get('title') and c.get('unit') and '(%s)' % str(c['unit']).strip('() ') in str(c['title']):
        c = dict(c, unit=None)                           # 제목에 단위가 있으면 축에 또 적지 않는다
    if not c.get('title') and len(series) == 1 and kind not in ('pie', 'ring'):
        # 값 묶음이 하나면 범례를 넣지 않으므로, 무엇의 그래프인지 제목으로 적는다 (단위도 제목에 붙여 한 번만 나오게)
        name = str(next(iter(series))).strip()
        if name and name != '값':
            unit = str(c.get('unit') or '').strip('() ')
            c = dict(c, title=name + ('(%s)' % unit if unit and '(%s)' % unit not in name else ''), unit=None)
    size = c.get('size') or ([110, 65] if kind not in ('pie', 'ring') else [100, 60])
    if not isinstance(size, list) or len(size) != 2 or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not 15 <= v <= 260 for v in size):
        raise ObjectError('%s: size 는 [너비, 높이] (mm, 15~260) 입니다.' % where)
    return dict(c, kind=kind, cat=[str(x) for x in cat], series=series, size=size)


def nice(v, up=True):
    """눈금에 쓰기 좋은 수로 올림."""
    if v <= 0:
        return 1
    e = 10 ** math.floor(math.log10(v))
    for k in (1, 2, 2.5, 5, 10):
        if v <= k * e * 1.0000001:
            return k * e
    return 10 * e


def chart_part(c, pt=10):
    """차트 파일(Chart/chartN.xml)의 내용. c 는 check_chart 를 거친 것."""
    kind, cat, series = c['kind'], c['cat'], c['series']
    colors = c.get('colors') or PALETTE
    n = len(cat)
    num = lambda v: ('%d' % v) if float(v).is_integer() else repr(v)
    font = lambda size, bold=0: ('<c:txPr><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="%d" b="%d"><a:solidFill><a:srgbClr val="333333"/></a:solidFill>'
                                 '<a:latin typeface="함초롬돋움"/><a:ea typeface="함초롬돋움"/></a:defRPr></a:pPr><a:endParaRPr lang="ko-KR"/></a:p></c:txPr>' % (size * 100, bold))
    fill = lambda col: '<a:solidFill><a:srgbClr val="%s"/></a:solidFill>' % col.lstrip('#').upper()
    flags = lambda val, pct, name: ('<c:showLegendKey val="0"/><c:showVal val="%d"/><c:showCatName val="%d"/><c:showSerName val="0"/><c:showPercent val="%d"/><c:showBubbleSize val="0"/>' % (val, name, pct))
    show = c.get('labels', not (kind == 'line' and len(series) > 1))       # 선이 둘 이상이면 숫자가 겹친다
    sers = []
    for i, (name, vals) in enumerate(series.items()):
        L = chr(66 + i)
        o = ['<c:ser><c:idx val="%d"/><c:order val="%d"/><c:tx><c:strRef><c:f>Sheet1!$%s$1</c:f><c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>%s</c:v></c:pt></c:strCache></c:strRef></c:tx>' % (i, i, L, esc(str(name)))]
        col = colors[i % len(colors)]
        if kind == 'line':
            o.append('<c:spPr><a:ln w="25400">%s</a:ln></c:spPr><c:marker><c:symbol val="circle"/><c:size val="6"/><c:spPr>%s<a:ln>%s</a:ln></c:spPr></c:marker>' % (fill(col), fill(col), fill(col)))
        elif kind in ('pie', 'ring'):
            o += ['<c:dPt><c:idx val="%d"/><c:bubble3D val="0"/><c:spPr>%s<a:ln w="9525">%s</a:ln></c:spPr></c:dPt>' % (k, fill(colors[k % len(colors)]), fill('#FFFFFF')) for k in range(n)]
        else:
            o.append('<c:spPr>%s</c:spPr><c:invertIfNegative val="0"/>' % fill(col))
        if show:
            pos = {'col': 'outEnd', 'bar': 'outEnd', 'line': 't', 'pie': 'bestFit'}.get(kind)
            o.append('<c:dLbls>%s%s%s</c:dLbls>' % (font(pt - 1), '<c:dLblPos val="%s"/>' % pos if pos else '', flags(kind not in ('pie', 'ring'), kind in ('pie', 'ring'), 0)))
        o.append('<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$%d</c:f><c:strCache><c:ptCount val="%d"/>%s</c:strCache></c:strRef></c:cat>' % (
            n + 1, n, ''.join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (k, esc(v)) for k, v in enumerate(cat))))
        o.append('<c:val><c:numRef><c:f>Sheet1!$%s$2:$%s$%d</c:f><c:numCache><c:formatCode>General</c:formatCode><c:ptCount val="%d"/>%s</c:numCache></c:numRef></c:val>' % (
            L, L, n + 1, n, ''.join('<c:pt idx="%d"><c:v>%s</c:v></c:pt>' % (k, num(v)) for k, v in enumerate(vals) if v is not None)))
        if kind == 'line':
            o.append('<c:smooth val="0"/>')
        sers.append(''.join(o) + '</c:ser>')
    body = ''.join(sers)
    if kind in ('pie', 'ring'):
        tag = 'pieChart' if kind == 'pie' else 'doughnutChart'
        plot = '<c:%s><c:varyColors val="1"/>%s<c:firstSliceAng val="0"/>%s</c:%s>' % (tag, body, '<c:holeSize val="50"/>' if kind == 'ring' else '', tag)
    else:
        if kind == 'line':
            plot = '<c:lineChart><c:grouping val="standard"/><c:varyColors val="0"/>%s<c:marker val="1"/><c:axId val="111"/><c:axId val="222"/></c:lineChart>' % body
        else:
            group = {'stack': 'stacked', 'band': 'percentStacked'}.get(kind, 'clustered')
            plot = ('<c:barChart><c:barDir val="%s"/><c:grouping val="%s"/><c:varyColors val="0"/>%s<c:gapWidth val="%d"/>%s<c:axId val="111"/><c:axId val="222"/></c:barChart>' % (
                'bar' if kind in ('bar', 'band') else 'col', group, body, 80, '<c:overlap val="100"/>' if group != 'clustered' else ''))
        flat = kind in ('bar', 'band')
        vals = [v for s in series.values() for v in s if v is not None]
        scale = ''
        if kind != 'band':                   # 눈금을 0부터 (막대 길이가 값과 맞게). 꺾은선도 min 을 적었을 때만 다르다
            tops = [sum(v or 0 for v in x) for x in zip(*series.values())] if kind == 'stack' else vals
            lo = c['min'] if c.get('min') is not None else 0 if min(vals) >= 0 else None
            step = c.get('step') or nice((max(tops) - (lo or 0)) / 5.0)
            hi = c['max'] if c.get('max') is not None else (math.ceil((max(tops) - (lo or 0)) / step + (0.25 if show else 0)) * step + (lo or 0))
            if lo is not None and hi > lo:
                scale = '<c:max val="%s"/><c:min val="%s"/>' % (num(round(hi, 6)), num(round(lo, 6)))
            unit = '<c:majorUnit val="%s"/>' % num(round(step, 6))
        else:
            unit = ''
        line = '<c:spPr><a:ln w="9525">%s</a:ln></c:spPr>' % fill('#808080')
        unit_title = ''
        if c.get('unit'):
            unit_title = ('<c:title><c:tx><c:rich><a:bodyPr rot="0" vert="horz"/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="%d" b="0"/></a:pPr><a:r><a:rPr lang="ko-KR" sz="%d" b="0"/>'
                          '<a:t>(%s)</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>' % (pt * 100 - 100, pt * 100 - 100, esc(str(c['unit']).strip('()'))))
        plot += ('<c:catAx><c:axId val="111"/><c:scaling><c:orientation val="%s"/></c:scaling><c:delete val="0"/><c:axPos val="%s"/><c:numFmt formatCode="General" sourceLinked="0"/>'
                 '<c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="low"/>%s%s<c:crossAx val="222"/><c:crosses val="autoZero"/><c:auto val="0"/><c:lblAlgn val="ctr"/><c:lblOffset val="100"/><c:noMultiLvlLbl val="1"/></c:catAx>' % (
                     'maxMin' if flat else 'minMax', 'l' if flat else 'b', line, font(pt)))
        plot += ('<c:valAx><c:axId val="222"/><c:scaling><c:orientation val="minMax"/>%s</c:scaling><c:delete val="0"/><c:axPos val="%s"/><c:majorGridlines><c:spPr><a:ln w="6350">%s</a:ln></c:spPr></c:majorGridlines>%s'
                 '<c:numFmt formatCode="%s" sourceLinked="0"/><c:majorTickMark val="out"/><c:minorTickMark val="none"/><c:tickLblPos val="nextTo"/>%s%s<c:crossAx val="111"/><c:crosses val="%s"/><c:crossBetween val="between"/>%s</c:valAx>' % (
                     scale, 'b' if flat else 'l', fill('#D9D9D9'), unit_title, '0%' if kind == 'band' else 'General', line, font(pt), 'max' if flat else 'autoZero', unit))
    title = '<c:autoTitleDeleted val="1"/>'
    if c.get('title'):
        title = ('<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/><a:p><a:pPr><a:defRPr sz="%d" b="1"/></a:pPr><a:r><a:rPr lang="ko-KR" sz="%d" b="1"><a:latin typeface="함초롬돋움"/><a:ea typeface="함초롬돋움"/></a:rPr>'
                 '<a:t>%s</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title><c:autoTitleDeleted val="0"/>' % ((pt + 2) * 100, (pt + 2) * 100, esc(str(c['title']))))
    legend = '' if len(series) == 1 and kind not in ('pie', 'ring') else '<c:legend><c:legendPos val="%s"/><c:overlay val="0"/>%s</c:legend>' % ('r' if kind in ('pie', 'ring') else 'b', font(pt))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes" ?><c:chartSpace %s><c:date1904 val="0"/><c:roundedCorners val="0"/><c:chart>%s<c:plotArea><c:layout/>%s</c:plotArea>%s'
            '<c:plotVisOnly val="1"/><c:dispBlanksAs val="gap"/></c:chart><c:spPr>%s<a:ln w="9525">%s</a:ln></c:spPr></c:chartSpace>' % (CHART_NS, title, plot, legend, fill('#FFFFFF'), fill('#BFBFBF')))


def chart_element(part, c, oid, limit=None):
    """본문에 놓는 차트. limit(HWPUNIT)보다 넓으면 비율대로 줄인다. (XML, 높이 HWPUNIT)"""
    w, h = c['size'][0] * MM, c['size'][1] * MM
    if limit and w > limit:
        w, h = limit, h * limit / w
    return ('<hp:chart id="%d" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" chartIDRef="%s">'
            '<hp:sz width="%d" widthRelTo="ABSOLUTE" height="%d" heightRelTo="ABSOLUTE" protect="0"/>'
            '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" '
            'vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/><hp:outMargin left="0" right="0" top="0" bottom="0"/></hp:chart>' % (oid, part, w, h)), int(h)


# ───────────────────────── 그림 ─────────────────────────

PIC = ('<hp:pic id="%(id)d" zOrder="0" numberingType="PICTURE" textWrap="TOP_AND_BOTTOM" textFlow="BOTH_SIDES" lock="0" dropcapstyle="None" href="" '
       'groupLevel="0" instid="%(inst)d" reverse="0"><hp:offset x="0" y="0"/><hp:orgSz width="%(w)d" height="%(h)d"/><hp:curSz width="0" height="0"/>'
       '<hp:flip horizontal="0" vertical="0"/><hp:rotationInfo angle="0" centerX="%(cx)d" centerY="%(cy)d" rotateimage="1"/><hp:renderingInfo>'
       '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/><hc:scaMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/>'
       '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
       '<hc:img binaryItemIDRef="%(item)s" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
       '<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="%(w)d" y="0"/><hc:pt2 x="%(w)d" y="%(h)d"/><hc:pt3 x="0" y="%(h)d"/></hp:imgRect>'
       '<hp:imgClip left="0" right="%(dw)d" top="0" bottom="%(dh)d"/><hp:inMargin left="0" right="0" top="0" bottom="0"/>'
       '<hp:imgDim dimwidth="%(dw)d" dimheight="%(dh)d"/><hp:effects/>'
       '<hp:sz width="%(w)d" widthRelTo="ABSOLUTE" height="%(h)d" heightRelTo="ABSOLUTE" protect="0"/>'
       '<hp:pos treatAsChar="1" affectLSpacing="0" flowWithText="1" allowOverlap="0" holdAnchorAndSO="0" vertRelTo="PARA" horzRelTo="PARA" '
       'vertAlign="TOP" horzAlign="LEFT" vertOffset="0" horzOffset="0"/><hp:outMargin left="0" right="0" top="0" bottom="0"/></hp:pic>')


def read_picture(path):
    """그림 파일 → (자료, 확장자, 가로 화소, 세로 화소)."""
    import docmerge
    import hwpxlib as H
    try:
        with open(path, 'rb') as f:
            data = f.read()
    except OSError:
        raise ObjectError('그림 파일을 열 수 없습니다: %s' % path)
    try:
        w, h = docmerge.image_size(data)
    except H.EditError as e:
        raise ObjectError('%s: %s' % (path, e))
    ext = {b'\x89P': 'png', b'GI': 'gif', b'BM': 'bmp', b'\xff\xd8': 'jpg'}[data[:2]]
    return data, ext, w, h


def picture(item, px, width_mm, oid, limit=None, tall=None):
    """글자처럼 놓는 그림. (XML, 높이 HWPUNIT). limit 너비와 tall 높이(HWPUNIT)를 넘지 않게 비율대로 줄인다."""
    pw, ph = px
    w = width_mm * MM
    if limit:
        w = min(w, limit)
    if tall and w * ph / pw > tall:
        w = tall * pw / ph
    w, h = int(w), max(int(w * ph / pw), 1)
    return PIC % dict(id=oid, inst=oid + 500000000, w=w, h=h, cx=w // 2, cy=h // 2, item=item, dw=pw * 75, dh=ph * 75), h


# ───────────────────────── 만든 문서에 넣기 ─────────────────────────

RUN = re.compile(r'<hp:run\b([^>]*?)charPrIDRef="(\d+)"([^>]*)>((?:(?!</?hp:run\b).)*?)</hp:run>', re.S)
TOKEN = re.compile(r'\u27e6(chart|image):(\d+)\u27e7')


def embed(path, objects=(), only=None, marks=True):
    """한글 문서 안의 글 속 표시를 개체로 바꿔 같은 파일에 다시 쓴다.
    objects 는 ⟦chart:0⟧ ⟦image:1⟧ 자리에 넣을 것들의 목록 (check_chart 를 거친 차트 또는 {"file", "width"}).
    only 를 주면 그 수식 표시(글자 그대로)만 바꾼다. 돌려주는 값은 바꾼 수식 수."""
    import zipfile
    import hwpxlib as H
    with zipfile.ZipFile(path) as z:
        infos = z.infolist()
        files = dict((i.filename, z.read(i.filename)) for i in infos)
    order = [i.filename for i in infos]
    head = files['Contents/header.xml'].decode('utf-8')
    hpf = files['Contents/content.hpf'].decode('utf-8')
    size = dict((i, int(h) / 100.0) for h, i in ((H.attr(t, 'height', '1000'), H.attr(t, 'id')) for t in re.findall(r'<hh:charPr\b[^>]*>', head)))
    made, count, oid = {}, [0], [1900000000]
    items, added = {}, []

    def look(cid, bold, under):
        """글자 모양 cid 에 굵게·밑줄을 더한 모양의 번호."""
        nonlocal head
        if not bold and not under:
            return cid
        key = (cid, bold, under)
        if key not in made:
            m = re.search(r'<hh:charPr\b[^>]*\bid="%s"[^>]*>.*?</hh:charPr>' % cid, head, re.S)
            if not m:
                return cid
            new = str(max(int(x) for x in re.findall(r'<hh:charPr\b[^>]*\bid="(\d+)"', head)) + 1)
            x = re.sub(r'\bid="\d+"', 'id="%s"' % new, m.group(0), count=1)
            if bold and '<hh:bold' not in x:
                x = re.sub(r'(<hh:offset\b[^>]*/>(?:<hh:italic/>)?)', r'\1<hh:bold/>', x, count=1)
            if under:
                x = re.sub(r'<hh:underline\b[^>]*/>', '<hh:underline type="BOTTOM" shape="SOLID" color="#000000"/>', x, count=1)
            head = head.replace('</hh:charProperties>', x + '</hh:charProperties>', 1)
            head = re.sub(r'(<hh:charProperties\b[^>]*itemCnt=")(\d+)', lambda k: k.group(1) + str(int(k.group(2)) + 1), head, count=1)
            size[new] = size.get(cid, 10.0)
            made[key] = new
        return made[key]

    def thing(kind, n):
        nonlocal hpf
        oid[0] += 1
        ob = objects[n]
        if kind == 'chart':
            if n not in items:
                k = 1
                while 'Chart/chart%d.xml' % k in files:
                    k += 1
                name = 'Chart/chart%d.xml' % k
                files[name] = chart_part(ob, ob.get('pt', 10)).encode('utf-8')
                order.append(name)
                hpf = hpf.replace('</opf:manifest>', '<opf:item id="chart%d" href="%s" media-type="application/xml"/></opf:manifest>' % (k, name), 1)
                items[n] = name
            return chart_element(items[n], ob, oid[0], ob.get('limit'))[0]
        data, ext, w, h = read_picture(ob['file'])
        if n not in items:
            k = 1
            while re.search(r'\bid="image%d"' % k, hpf):
                k += 1
            name = 'BinData/image%d.%s' % (k, ext)
            files[name] = data
            order.append(name)
            hpf = hpf.replace('</opf:manifest>', '<opf:item id="image%d" href="%s" media-type="image/%s" isEmbeded="1"/></opf:manifest>' % (k, name, ext), 1)
            items[n] = 'image%d' % k
        return picture(items[n], (w, h), ob.get('width', 60), oid[0], ob.get('limit'), ob.get('tall'))[0]

    def split(m):
        before, cid, after, inner = m.groups()
        if not any(x in inner for x in ('$', '**', '__', '\u27e6')):
            return m.group(0)
        runs = []
        put = lambda c, body: runs.append('<hp:run%scharPrIDRef="%s"%s>%s</hp:run>' % (before, c, after, body))
        for piece in re.split(r'(<hp:t\b[^>]*>.*?</hp:t>)', inner, flags=re.S):
            tm = re.match(r'(<hp:t\b[^>]*>)(.*)</hp:t>$', piece, re.S)
            if not tm or not any(x in tm.group(2) for x in ('$', '**', '__', '\u27e6')):
                if piece:
                    put(cid, piece)
                continue
            for k, chunk in enumerate(TOKEN.split(tm.group(2))):
                if k % 3 == 1:
                    kind = chunk
                    continue
                if k % 3 == 2:
                    if int(chunk) >= len(objects):             # 나중에 넣을 자리 (시험지 도구가 두 번에 나눠 넣는다)
                        put(cid, tm.group(1) + '\u27e6%s:%s\u27e7</hp:t>' % (kind, chunk))
                        continue
                    put(cid, thing(kind, int(chunk)))
                    continue
                for what, t, bold, under in (parts(chunk) if marks else only_math(chunk, only)):
                    if what == 'math' and (only is None or t in only):
                        oid[0] += 1
                        count[0] += 1
                        put(cid, equation(H.unesc(t) if hasattr(H, 'unesc') else unescape(t), size.get(cid, 10.0), oid[0])[0])
                    else:
                        put(look(cid, bold, under), tm.group(1) + (t if what == 'text' else '$' + t + '$') + '</hp:t>')
        return ''.join(runs)

    para = re.compile(r'<hp:linesegarray>.*?</hp:linesegarray>', re.S)
    for name in [n for n in files if re.match(r'Contents/section\d+\.xml$', n)]:
        xml = files[name].decode('utf-8')
        new = RUN.sub(split, xml)
        if new != xml:
            files[name] = (para.sub('', new) if '<hp:linesegarray' in new else new).encode('utf-8')
    files['Contents/header.xml'] = head.encode('utf-8')
    files['Contents/content.hpf'] = hpf.encode('utf-8')
    tmp = path + '.tmp-hwpxin'
    try:
        with zipfile.ZipFile(tmp, 'w') as z:
            for n in order:
                zi = zipfile.ZipInfo(n, (2026, 1, 1, 0, 0, 0))
                zi.compress_type = zipfile.ZIP_STORED if n == 'mimetype' else zipfile.ZIP_DEFLATED
                zi.external_attr = 0o644 << 16
                z.writestr(zi, files[n])
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return count[0]


def unescape(t):
    return t.replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&amp;', '&')


def only_math(text, only):
    """수식만 나눈다 (굵게·밑줄 표시는 글자로 둔다)."""
    out, at = [], 0
    for m in re.finditer(MATH, text):
        t = m.group(0).strip('$')
        if only is not None and unescape(t) not in only:
            continue
        if m.start() > at:
            out.append(('text', text[at:m.start()], False, False))
        out.append(('math', t, False, False))
        at = m.end()
    if at < len(text):
        out.append(('text', text[at:], False, False))
    return out

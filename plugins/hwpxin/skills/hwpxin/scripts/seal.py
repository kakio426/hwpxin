#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""도장·서명 그림을 글자 위에 겹쳐 넣는다 ("(인)", "학교장" 같은 글자를 찾아 그 자리에 놓는다).

사용법:
  python3 seal.py 문서.hwpx --image 도장.png --anchor "(인)" -o 결과.hwpx
  python3 seal.py 문서.hwpx --image 직인.png --anchor "가람초등학교장" --at end --size 20 -o 결과.hwpx
  python3 seal.py 문서.hwpx --image 서명.png --anchor "(서명)" --nth 2 --dx 1.5 --dy -1 --behind -o 결과.hwpx

  --anchor  도장을 겹칠 글자. 띄어쓰기는 달라도 찾는다 ("가람초등학교장" 으로 "가 람 초 등 학 교 장" 을 찾음). 표의 칸 안도 찾는다
  --nth     같은 글자가 여러 곳이면 몇 번째에 넣을지 (1부터)
  --at      center: 찾은 글자의 가운데에 겹친다 (기본). end: 마지막 글자에 겹친다 (직인을 기관장 이름 끝 글자에 걸칠 때)
  --size    그림의 가로 길이(mm). 세로는 그림의 비율대로 정한다 (기본 18)
  --dx/--dy 어림한 자리에서 오른쪽/아래로 옮길 길이(mm). 왼쪽·위는 음수
  --behind  글 뒤에 놓는다 (기본은 글 앞)

그림은 글자처럼 취급하지 않는 떠 있는 개체로 들어가 글의 줄을 밀지 않는다.
가로 자리는 어림이다: 한글이 저장해 둔 줄 정보와 문단 정렬이 있으면 그것으로, 없으면 글자 수와 글자 크기로 셈한다.
한글에서 열어 겹친 자리를 꼭 확인하고, 어긋나면 --dx --dy 로 옮겨 다시 만든다. 원본은 고치지 않는다.
"""
import argparse
import os
import random
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H

HEADER = 'Contents/header.xml'
MM = 7200 / 25.4            # 1mm 의 HWPUNIT
OBJECT = re.compile(r'<hp:(?:ctrl|secPr|pic|rect|ellipse|line|arc|polygon|curve|container|equation|ole|textart|connectLine)\b')
SEG = re.compile(r'<hp:lineseg\b[^>]*/>')

PIC = ('<hp:pic id="%(id)d" zOrder="%(z)d" numberingType="PICTURE" textWrap="%(wrap)s" textFlow="BOTH_SIDES" lock="0" '
       'dropcapstyle="None" href="" groupLevel="0" instid="%(inst)d" reverse="0"><hp:offset x="0" y="0"/>'
       '<hp:orgSz width="%(ow)d" height="%(oh)d"/><hp:curSz width="%(w)d" height="%(h)d"/><hp:flip horizontal="0" vertical="0"/>'
       '<hp:rotationInfo angle="0" centerX="%(cx)d" centerY="%(cy)d" rotateimage="1"/><hp:renderingInfo>'
       '<hc:transMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/><hc:scaMatrix e1="%(sx).6f" e2="0" e3="0" e4="0" e5="%(sy).6f" e6="0"/>'
       '<hc:rotMatrix e1="1" e2="0" e3="0" e4="0" e5="1" e6="0"/></hp:renderingInfo>'
       '<hc:img binaryItemIDRef="%(item)s" bright="0" contrast="0" effect="REAL_PIC" alpha="0"/>'
       '<hp:imgRect><hc:pt0 x="0" y="0"/><hc:pt1 x="%(ow)d" y="0"/><hc:pt2 x="%(ow)d" y="%(oh)d"/><hc:pt3 x="0" y="%(oh)d"/></hp:imgRect>'
       '<hp:imgClip left="0" right="%(ow)d" top="0" bottom="%(oh)d"/><hp:inMargin left="0" right="0" top="0" bottom="0"/>'
       '<hp:imgDim dimwidth="%(ow)d" dimheight="%(oh)d"/><hp:effects/>'
       '<hp:sz width="%(w)d" widthRelTo="ABSOLUTE" height="%(h)d" heightRelTo="ABSOLUTE" protect="0"/>'
       '<hp:pos treatAsChar="0" affectLSpacing="0" flowWithText="0" allowOverlap="1" holdAnchorAndSO="0" vertRelTo="PARA" '
       'horzRelTo="COLUMN" vertAlign="TOP" horzAlign="LEFT" vertOffset="%(vo)d" horzOffset="%(ho)d"/>'
       '<hp:outMargin left="0" right="0" top="0" bottom="0"/><hp:shapeComment>도장 그림입니다.</hp:shapeComment></hp:pic>')


# ---------------------------------------------------------------- 글자 찾기

def occurrences(doc, anchor):
    """anchor 글자가 든 곳을 문서 순서대로 [(문단, 시작, 끝)]. 띄어쓰기는 무시하고 견준다."""
    from edit_hwpx import all_paras
    key = H.squash(anchor)
    if not key:
        raise H.EditError('--anchor 에 찾을 글자가 없습니다.')
    rx = re.compile(r'\s*'.join(re.escape(c) for c in key))
    out = []
    for p in all_paras(doc):
        for m in rx.finditer(p.text()):
            out.append((p, m.start(), m.end()))
    return out


# ---------------------------------------------------------------- 글자 너비 어림

class Shapes:
    """header.xml 에서 글자 크기와 문단 정렬을 읽는다."""

    def __init__(self, doc):
        self.header = doc.files.get(HEADER, b'').decode('utf-8', 'replace')
        self.cache = {}

    def char(self, cp):
        """(글자 크기, 장평 %, 자간 %)."""
        if cp not in self.cache:
            m = re.search(r'<hh:charPr id="%s"[^>]*>.*?</hh:charPr>' % re.escape(str(cp)), self.header, re.S)
            size, ratio, spacing = 1000, 100, 0
            if m:
                size = int(H.attr(m.group(0), 'height', '1000') or 1000)
                r = re.search(r'<hh:ratio\b[^>]*\bhangul="(\d+)"', m.group(0))
                s = re.search(r'<hh:spacing\b[^>]*\bhangul="(-?\d+)"', m.group(0))
                ratio = int(r.group(1)) if r else 100
                spacing = int(s.group(1)) if s else 0
            self.cache[cp] = (size, ratio, spacing)
        return self.cache[cp]

    def para(self, pp):
        """(가로 정렬, 왼쪽 여백, 오른쪽 여백, 첫 줄 들여쓰기, 줄 간격 %)."""
        m = re.search(r'<hh:paraPr id="%s"[^>]*>.*?</hh:paraPr>' % re.escape(str(pp)), self.header, re.S)
        if not m:
            return 'LEFT', 0, 0, 0, 160
        x = m.group(0)
        a = re.search(r'<hh:align\b[^>]*\bhorizontal="([A-Z_]+)"', x)

        def val(name):
            v = re.search(r'<hc:%s\b[^>]*\bvalue="(-?\d+)"' % name, x)
            return int(v.group(1)) if v else 0
        ls = re.search(r'<hh:lineSpacing\b[^>]*\btype="PERCENT"[^>]*\bvalue="(\d+)"', x)
        return (a.group(1) if a else 'LEFT'), val('left'), val('right'), val('intent'), int(ls.group(1)) if ls else 160

    def width(self, ch, cp):
        size, ratio, spacing = self.char(cp)
        if ch == '\t':
            return size * 2.0
        wide = ord(ch) >= 0x1100 and not 0x2000 <= ord(ch) <= 0x206F
        return size * ((1.0 if wide else 0.5) * ratio / 100.0 + spacing / 100.0)


def positions(p):
    """문단의 글자마다 (글자, 글자모양 번호, 한글이 세는 글자 위치). 표·그림 같은 개체와 탭은 8칸으로 센다."""
    out, pos = [], 0
    cp = '0'
    for part in p.parts:
        if not isinstance(part, str):
            pos += 8 if isinstance(part, H.Table) else 0     # 글상자·머리말은 앞 조각의 여는 요소에서 이미 셌다
            continue
        part = H.LINESEG_RE.sub('', part)
        for m in re.finditer(r'<hp:run charPrIDRef="(\d+)"|<hp:t>(.*?)</hp:t>|%s' % OBJECT.pattern, part, re.S):
            if m.group(1) is not None:
                cp = m.group(1)
            elif m.group(2) is not None:
                for ch in H.unesc(m.group(2)):
                    out.append((ch, cp, pos))
                    pos += 8 if ch == '\t' else (2 if ord(ch) > 0xFFFF else 1)
            elif not m.group(0).startswith('<hp:run'):
                pos += 8
    return out


def container_width(doc, p):
    """문단이 놓인 자리(본문 한 단 또는 표의 칸)의 너비."""
    for t, r, c in doc.cells():
        if any(q is p for q in H.flatten(c.paras)):
            m = re.search(r'<hp:cellMargin\b[^>]*>', c.suffix)
            side = (int(H.attr(m.group(0), 'left', '0')) + int(H.attr(m.group(0), 'right', '0'))) if m else 1020
            return max(c.width - side, 1000)
    import tablelib
    return tablelib.column_width(doc)


def estimate(doc, p, a, b, where):
    """찾은 글자(a~b)의 가운데 또는 끝 글자가 놓인 곳을 어림한다. (가로 중심, 줄의 위, 줄의 글자 높이, 어림한 방법)."""
    sh = Shapes(doc)
    chars = positions(p)
    if len(chars) < b:                              # 글자를 세는 방법이 어긋나면 글자 수만으로 셈한다
        flat = [(ch, cp) for cp, t in p.slots() for ch in t]
        chars = [(ch, cp, i) for i, (ch, cp) in enumerate(flat)]
    align, left, right, indent, spacing = sh.para(H.attr(p.open, 'paraPrIDRef', '0'))
    segs = []
    for m in SEG.finditer(p.own()):
        tag = m.group(0)
        segs.append(dict((k, int(H.attr(tag, k, '0') or 0)) for k in ('textpos', 'vertpos', 'textheight', 'horzpos', 'horzsize')))
    first, last = (b - 1, b) if where == 'end' else (a, b)
    while last - first > 1 and chars[last - 1][0].isspace():
        last -= 1
    if segs and all(s['horzsize'] > 0 for s in segs):
        how = '한글이 저장한 줄 정보와 문단 정렬(%s)' % align
        at = chars[first][2]
        k = max((i for i, s in enumerate(segs) if s['textpos'] <= at), default=0)
        lo = segs[k]['textpos']
        hi = segs[k + 1]['textpos'] if k + 1 < len(segs) else 10 ** 9
        idx = [i for i, c in enumerate(chars) if lo <= c[2] < hi]
        x0, avail = segs[k]['horzpos'], segs[k]['horzsize']
        top, height = segs[k]['vertpos'] - segs[0]['vertpos'], segs[k]['textheight']
        is_last = k == len(segs) - 1
    else:
        how = '글자 수와 글자 크기'
        total = container_width(doc, p)
        lines, cur, used = [], [], 0.0
        for i, (ch, cp, _) in enumerate(chars):
            w = sh.width(ch, cp)
            room = total - left - right - (indent if not lines and indent > 0 else 0)
            if ch == '\n' or (cur and used + w > room and not ch.isspace()):
                lines.append(cur)
                cur, used = [], 0.0
                if ch == '\n':
                    continue
            cur.append(i)
            used += w
        lines.append(cur)
        k = next((n for n, ln in enumerate(lines) if first in ln), len(lines) - 1)
        idx = lines[k]
        sizes = [sh.char(chars[i][1])[0] for i in idx] or [1000]
        height = max(sizes)
        line_h = height * spacing / 100.0
        top = int(k * line_h)
        x0 = left + (indent if k == 0 and indent > 0 else 0)
        avail = total - left - right - (indent if k == 0 and indent > 0 else 0)
        is_last = k == len(lines) - 1
    while idx and chars[idx[-1]][0].isspace():       # 줄 끝의 빈칸은 정렬에서 빠진다
        idx.pop()
    widths = dict((i, sh.width(chars[i][0], chars[i][1])) for i in idx)
    line_w = sum(widths.values())
    before = sum(w for i, w in widths.items() if i < first)
    mine = sum(w for i, w in widths.items() if first <= i < last)
    if align == 'CENTER':
        start = x0 + (avail - line_w) / 2.0
    elif align == 'RIGHT':
        start = x0 + avail - line_w
    elif align in ('DISTRIBUTE', 'DISTRIBUTE_SPACE') or (align == 'JUSTIFY' and not is_last and line_w > 0):
        # 줄 너비에 맞춰 글자가 벌어진다: 줄 안에서의 비율로 셈한다
        scale = avail / line_w if line_w else 1.0
        return x0 + (before + mine / 2.0) * scale, top, height, how
    else:
        start = x0
    return start + before + mine / 2.0, top, height, how


# ---------------------------------------------------------------- 넣기

def seal(path, image, anchor, out, size=18.0, dx=0.0, dy=0.0, nth=1, behind=False, at='center'):
    """문서의 anchor 글자 자리에 그림을 겹쳐 넣고 out 에 쓴다. 넣은 자리와 어림한 방법을 사전으로 돌려준다."""
    import docmerge
    import tablelib
    if os.path.exists(out) and os.path.samefile(path, out):
        raise H.EditError('결과 파일이 원본과 같은 파일입니다. 원본은 덮어쓰지 않으니 다른 이름을 주세요.')
    if not os.path.isfile(image):
        raise H.EditError('그림 파일이 없습니다: %s' % image)
    ext = os.path.splitext(image)[1].lower()
    if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.bmp'):
        raise H.EditError('도장 그림은 PNG, JPEG, GIF, BMP 파일이어야 합니다: %s' % os.path.basename(image))
    if not 3 <= size <= 150:
        raise H.EditError('--size 는 3~150 (mm) 사이로 주세요.')
    with open(image, 'rb') as f:
        data = f.read()
    pw, ph = docmerge.image_size(data)
    if pw <= 0 or ph <= 0:
        raise H.EditError('그림 크기를 읽지 못했습니다: %s' % os.path.basename(image))
    doc = H.Document(path)
    found = occurrences(doc, anchor)
    if not found:
        raise H.EditError('"%s" 글자를 문서에서 찾지 못했습니다. read_hwpx.py --find 로 실제 글자를 확인하세요.' % anchor)
    if not 1 <= nth <= len(found):
        raise H.EditError('"%s" 은 %d곳에 있습니다 (%s). --nth 는 1~%d 로 주세요.'
                          % (anchor, len(found), ', '.join(p.addr for p, _, _ in found[:6]), len(found)))
    p, a, b = found[nth - 1]
    sec = next((s for s in doc.sections if any(q is p for top in s.paras for q in H.walk_paras(top))), doc.sections[0])
    if 'xmlns:hc=' not in sec.head:
        raise H.EditError('이 문서의 본문에는 그림을 넣을 수 없습니다 (그림에 필요한 이름공간 선언이 없음). 한글에서 다시 저장한 뒤 해 주세요.')
    cx, top, height, how = estimate(doc, p, a, b, at)
    w = int(round(size * MM))
    h = max(int(round(w * ph / float(pw))), 1)
    ho = int(round(cx - w / 2.0 + dx * MM))
    vo = int(round(top + height / 2.0 - h / 2.0 + dy * MM))
    # 글자 칸의 순번으로 찾은 글자가 시작하는 <hp:t> 를 찾고, 그 바로 앞(같은 런 안)에 그림을 둔다. 한글이 쓰는 모양과 같다.
    slots, pos, target = p._slots(), 0, None
    for pi, s, e, inner in slots:
        n = len(H.unesc(inner))
        if pos <= a < pos + n:
            target = (pi, s)
            break
        pos += n
    if target is None:
        raise H.EditError('%s: 그림을 넣을 글자 자리를 찾지 못했습니다.' % p.addr)
    item = docmerge.add_binary(doc, data, ext)
    ow, oh = pw * 75, ph * 75                       # 96dpi 기준 화소 → HWPUNIT
    xml = PIC % {'id': random.randint(1000000000, 2100000000), 'inst': random.randint(1000000000, 2100000000),
                 'z': tablelib._zorder(doc), 'wrap': 'BEHIND_TEXT' if behind else 'IN_FRONT_OF_TEXT',
                 'ow': ow, 'oh': oh, 'w': w, 'h': h, 'cx': w // 2, 'cy': h // 2, 'sx': w / float(ow), 'sy': h / float(oh),
                 'item': item, 'vo': vo & 0xFFFFFFFF, 'ho': ho & 0xFFFFFFFF}
    pi, s = target
    p.parts[pi] = p.parts[pi][:s] + xml + p.parts[pi][s:]
    p._changed()
    doc.save(out, clean_meta=False)
    return {'out': os.path.abspath(out), 'at': p.addr, 'text': p.text()[a:b], 'count': len(found), 'nth': nth,
            'others': [q.addr for q, _, _ in found], 'width_mm': w / MM, 'height_mm': h / MM,
            'x_mm': ho / MM, 'y_mm': vo / MM, 'how': how, 'behind': behind}


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('hwpx', metavar='문서.hwpx')
    ap.add_argument('--image', required=True, metavar='도장.png', help='도장·서명 그림 (PNG, JPEG. 바탕이 투명한 PNG 가 좋다)')
    ap.add_argument('--anchor', required=True, metavar='글자', help='도장을 겹칠 글자 ("(인)", "학교장" 등)')
    ap.add_argument('-o', '--out', required=True, metavar='결과.hwpx')
    ap.add_argument('--size', type=float, default=18.0, help='그림의 가로 길이 mm (기본 18)')
    ap.add_argument('--dx', type=float, default=0.0, help='오른쪽으로 옮길 길이 mm (왼쪽은 음수)')
    ap.add_argument('--dy', type=float, default=0.0, help='아래로 옮길 길이 mm (위는 음수)')
    ap.add_argument('--nth', type=int, default=1, help='같은 글자가 여러 곳일 때 몇 번째인지 (1부터)')
    ap.add_argument('--at', choices=('center', 'end'), default='center', help='찾은 글자의 가운데(center) 또는 마지막 글자(end)에 겹친다')
    ap.add_argument('--behind', action='store_true', help='글 뒤에 놓는다 (기본은 글 앞)')
    a = ap.parse_args()
    try:
        r = seal(a.hwpx, a.image, a.anchor, a.out, a.size, a.dx, a.dy, a.nth, a.behind, a.at)
    except H.EditError as e:
        raise SystemExit(str(e))
    except OSError as e:
        raise SystemExit('파일을 읽거나 쓰지 못했습니다: %s' % e)
    print('도장 그림을 넣었습니다: %s' % r['out'])
    print('  자리: %s 의 "%s" (같은 글자 %d곳 가운데 %d번째)' % (r['at'], r['text'], r['count'], r['nth']))
    if r['count'] > 1:
        print('        같은 글자가 있는 곳: %s. 다른 곳에 넣으려면 --nth 를 바꾸세요.' % ', '.join(r['others'][:8]))
    print('  크기: 가로 %.1fmm × 세로 %.1fmm, 글 %s에 놓음' % (r['width_mm'], r['height_mm'], '뒤' if r['behind'] else '앞'))
    print('  위치: 문단이 놓인 단(칸)의 왼쪽에서 %.1fmm, 문단 위에서 %.1fmm (%s으로 어림)' % (r['x_mm'], r['y_mm'], r['how']))
    print('위치는 어림한 값입니다. 한글에서 열어 도장이 글자에 제대로 겹치는지 꼭 확인하고, '
          '어긋나면 --dx 2 --dy -1 처럼 mm 로 옮겨 다시 만드세요 (오른쪽·아래가 +).')


if __name__ == '__main__':
    main()

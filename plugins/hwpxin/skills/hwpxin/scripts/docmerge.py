# -*- coding: utf-8 -*-
"""다른 한글 문서의 문단을 가져와 붙인다 (문제 모으기, 문서 합치기).

두 문서는 글자 모양·문단 모양·테두리·글꼴·그림의 번호가 서로 다르다. 가져올 문단이 쓰는 것만
받는 문서에 옮겨 적고(같은 것이 이미 있으면 그것을 쓴다) 번호를 바꿔 단다.
"""
import os
import re

import hwpxlib as H

HEADER = 'Contents/header.xml'
HPF = 'Contents/content.hpf'
LANGS = ('hangul', 'latin', 'hanja', 'japanese', 'other', 'symbol', 'user')
CONTAINER = {'borderFill': 'borderFills', 'charPr': 'charProperties', 'tabPr': 'tabProperties',
             'numbering': 'numberings', 'bullet': 'bullets', 'paraPr': 'paraProperties', 'style': 'styles'}


def items(header, tag, i=r'\d+'):
    """정의(<hh:paraPr id=…> 등)를 차례로. id 가 첫 속성이 아닌 문서(한글 밖의 프로그램이 쓴 것)도 읽는다."""
    rx = r'<hh:%s\b[^>]*?\sid="(%s)"[^>]*?/>|<hh:%s\b[^>]*?\sid="(%s)"[^>]*>.*?</hh:%s>' % (tag, i, tag, i, tag)
    for m in re.finditer(rx, header, re.S):
        yield m.group(1) or m.group(2), m.group(0)


def item(header, tag, i):
    for _, x in items(header, tag, re.escape(str(i))):
        return x
    return None


def set_id(xml, new):
    """여는 태그의 id 를 바꾼다 (어디에 있든). 맨 앞으로 옮겨 적는다."""
    m = re.match(r'(<hh:\w+)([^>]*)', xml)
    rest = re.sub(r'\sid="[^"]*"', '', m.group(2), count=1)
    return '%s id="%s"%s%s' % (m.group(1), new, rest, xml[m.end():])


def strip_id(xml):
    return set_id(xml, '')


class Merger:
    def __init__(self, dst, src):
        self.dst, self.src = dst, src
        if HEADER not in dst.files or HEADER not in src.files:
            raise H.EditError('header.xml 이 없는 문서는 합칠 수 없습니다.')
        self.hs = src.files[HEADER].decode('utf-8')
        self.maps = {}

    # ---------------------------------------------------------------- 받는 쪽 header
    @property
    def hd(self):
        return self.dst.files[HEADER].decode('utf-8')

    def put_hd(self, text):
        self.dst.files[HEADER] = text.encode('utf-8')

    def add(self, tag, xml):
        """받는 문서에 정의를 더한다. 같은 것이 있으면 그 번호."""
        hd = self.hd
        key = strip_id(xml)
        for k, x in items(hd, tag):
            if strip_id(x) == key:
                return k
        cont = CONTAINER[tag]
        if '<hh:%s ' % cont not in hd and '<hh:%s>' % cont not in hd:
            hd = self.make_container(hd, cont)
        hd = re.sub(r'<hh:%s\b([^>]*)/>' % cont, lambda m: '<hh:%s%s></hh:%s>' % (cont, m.group(1).rstrip(), cont), hd, count=1)
        if not re.search(r'<hh:%s itemCnt="\d+">' % cont, hd):
            hd = re.sub(r'<hh:%s>' % cont, '<hh:%s itemCnt="0">' % cont, hd, count=1)
        cnt = re.search(r'<hh:%s itemCnt="(\d+)">' % cont, hd)
        if not cnt or '</hh:%s>' % cont not in hd:
            raise H.EditError('받는 문서에 %s 목록이 없어 가져올 수 없습니다.' % cont)
        ids = [int(k) for k, _ in items(hd, tag)]
        new = str(max(ids) + 1 if ids else 0)
        xml = set_id(xml, new)
        hd = hd.replace('</hh:%s>' % cont, xml + '</hh:%s>' % cont, 1)
        hd = hd.replace(cnt.group(0), '<hh:%s itemCnt="%d">' % (cont, int(cnt.group(1)) + 1), 1)
        self.put_hd(hd)
        return new

    ORDER = ('fontfaces', 'borderFills', 'charProperties', 'tabProperties', 'numberings', 'bullets', 'paraProperties', 'styles')

    def make_container(self, hd, cont):
        """받는 문서에 없는 목록(글머리표 등)을 규격의 순서 자리에 빈 목록으로 만든다."""
        later = self.ORDER[self.ORDER.index(cont) + 1:]
        empty = '<hh:%s itemCnt="0"></hh:%s>' % (cont, cont)
        for nxt in later:
            m = re.search(r'<hh:%s[ >]' % nxt, hd)
            if m:
                return hd[:m.start()] + empty + hd[m.start():]
        m = re.search(r'</hh:refList>', hd)
        if not m:
            raise H.EditError('받는 문서의 모양 목록(refList)을 찾지 못했습니다.')
        return hd[:m.start()] + empty + hd[m.start():]

    def cached(self, kind, i, fn):
        key = (kind, str(i))
        if key not in self.maps:
            self.maps[key] = fn(str(i))
        return self.maps[key]

    # ---------------------------------------------------------------- 정의마다
    def font(self, lang, i):
        def make(i):
            hs = self.hs
            face = re.search(r'<hh:fontface lang="%s"[^>]*>(.*?)</hh:fontface>' % lang.upper(), hs, re.S)
            src = item(face.group(1), 'font', i) if face else None
            if src is None:
                return i
            hd = self.hd
            dface = re.search(r'(<hh:fontface lang="%s" fontCnt="(\d+)">)(.*?)(</hh:fontface>)' % lang.upper(), hd, re.S)
            if not dface:
                return i
            want = (H.attr(src, 'face'), H.attr(src, 'type'))
            for f in re.finditer(r'<hh:font id="(\d+)"[^>]*>', dface.group(3)):
                if (H.attr(f.group(0), 'face'), H.attr(f.group(0), 'type')) == want:
                    return f.group(1)
            n = int(dface.group(2))
            new = re.sub(r'^<hh:font id="\d+"', '<hh:font id="%d"' % n, src)
            block = dface.group(1).replace('fontCnt="%d"' % n, 'fontCnt="%d"' % (n + 1)) + dface.group(3) + new + dface.group(4)
            self.put_hd(hd[:dface.start()] + block + hd[dface.end():])
            return str(n)
        return self.cached('font' + lang, i, make)

    def border(self, i):
        def make(i):
            src = item(self.hs, 'borderFill', i)
            if src is None:
                return i
            src = re.sub(r'binaryItemIDRef="([^"]+)"', lambda m: 'binaryItemIDRef="%s"' % self.binary(m.group(1)), src)
            return self.add('borderFill', src)
        return self.cached('bf', i, make)

    def charpr(self, i):
        def make(i):
            src = item(self.hs, 'charPr', i)
            if src is None:
                return i
            def fontref(m):
                tag = m.group(0)
                for lang in LANGS:
                    v = H.attr(tag, lang)
                    if v is not None:
                        tag = re.sub(r'\b%s="[^"]*"' % lang, '%s="%s"' % (lang, self.font(lang, v)), tag, count=1)
                return tag
            src = re.sub(r'<hh:fontRef\b[^>]*>', fontref, src)
            src = re.sub(r'borderFillIDRef="(\d+)"', lambda m: 'borderFillIDRef="%s"' % self.border(m.group(1)), src)
            return self.add('charPr', src)
        return self.cached('cp', i, make)

    def tab(self, i):
        def make(i):
            src = item(self.hs, 'tabPr', i)
            return self.add('tabPr', src) if src else i
        return self.cached('tab', i, make)

    def numbering(self, tag, i):
        def make(i):
            src = item(self.hs, tag, i)
            if src is None:
                return i
            src = re.sub(r'charPrIDRef="(\d+)"', lambda m: 'charPrIDRef="%s"' % self.charpr(m.group(1)), src)
            src = re.sub(r'binaryItemIDRef="([^"]+)"', lambda m: 'binaryItemIDRef="%s"' % self.binary(m.group(1)), src)
            return self.add(tag, src)
        return self.cached(tag, i, make)

    def parapr(self, i):
        def make(i):
            src = item(self.hs, 'paraPr', i)
            if src is None:
                return i
            src = re.sub(r'tabPrIDRef="(\d+)"', lambda m: 'tabPrIDRef="%s"' % self.tab(m.group(1)), src)
            src = re.sub(r'borderFillIDRef="(\d+)"', lambda m: 'borderFillIDRef="%s"' % self.border(m.group(1)), src)
            head = re.search(r'<hh:heading type="(\w+)" idRef="(\d+)"', src)
            if head and head.group(1) in ('NUMBER', 'BULLET') and head.group(2) != '0':
                tag = 'numbering' if head.group(1) == 'NUMBER' else 'bullet'
                src = src.replace(head.group(0), '<hh:heading type="%s" idRef="%s"' % (head.group(1), self.numbering(tag, head.group(2))), 1)
            return self.add('paraPr', src)
        return self.cached('pp', i, make)

    def style(self, i):
        def make(i):
            src = item(self.hs, 'style', i)
            if src is None:
                return '0'
            # 같은 이름의 스타일이 있으면 받는 문서의 것을 쓴다 (바탕글, 본문 등)
            for m in re.finditer(r'<hh:style\b[^>]*?\sid="(\d+)"[^>]*>', self.hd):
                if H.attr(m.group(0), 'name') == H.attr(src, 'name') and H.attr(m.group(0), 'type') == H.attr(src, 'type'):
                    return m.group(1)
            self.maps[('style', i)] = '0'       # 다음 스타일이 자기 자신을 가리킬 때 끝없이 돌지 않게
            new = re.sub(r'paraPrIDRef="(\d+)"', lambda m: 'paraPrIDRef="%s"' % self.parapr(m.group(1)), src)
            new = re.sub(r'charPrIDRef="(\d+)"', lambda m: 'charPrIDRef="%s"' % self.charpr(m.group(1)), new)
            new = re.sub(r'nextStyleIDRef="\d+"', 'nextStyleIDRef="0"', new)
            return self.add('style', new)
        return self.cached('style', i, make)

    def binary(self, ref):
        def make(ref):
            hpf = self.src.files.get(HPF, b'').decode('utf-8')
            m = re.search(r'<opf:item\b[^>]*\bid="%s"[^>]*/>' % re.escape(ref), hpf)
            if not m:
                return ref
            href = H.attr(m.group(0), 'href')
            data = self.src.files.get(href)
            if data is None:
                return ref
            ext = os.path.splitext(href)[1]
            dhpf = self.dst.files.get(HPF, b'').decode('utf-8')
            used = set(re.findall(r'\bid="([^"]+)"', dhpf)) | set(self.dst.files)
            n = 1
            while ('image%d' % n) in used or ('BinData/image%d%s' % (n, ext)) in used:
                n += 1
            nid, nhref = 'image%d' % n, 'BinData/image%d%s' % (n, ext)
            self.dst.files[nhref] = data
            self.dst.order.append(nhref)
            tag = re.sub(r'\bid="[^"]*"', 'id="%s"' % nid, m.group(0), count=1)
            tag = re.sub(r'\bhref="[^"]*"', 'href="%s"' % nhref, tag, count=1)
            if '</opf:manifest>' in dhpf:
                self.dst.files[HPF] = dhpf.replace('</opf:manifest>', tag + '</opf:manifest>', 1).encode('utf-8')
            return nid
        return self.cached('bin', ref, make)

    # ---------------------------------------------------------------- 본문
    def convert(self, xml):
        """보내는 문서의 본문 XML 조각을 받는 문서의 번호로."""
        xml = H.SETUP_RE.sub('', xml)
        xml = H.CARRY_RE.sub('', xml)
        xml = H.LINESEG_RE.sub('', xml)
        rules = (('paraPrIDRef', self.parapr), ('styleIDRef', self.style), ('charPrIDRef', self.charpr),
                 ('borderFillIDRef', self.border), ('binaryItemIDRef', self.binary))
        for name, fn in rules:
            xml = re.sub(r'\b%s="([^"]+)"' % name, lambda m, name=name, fn=fn: '%s="%s"' % (name, fn(m.group(1))), xml)
        return H.fresh_ids(xml)


def import_paras(dst, src, paras, anchor, before=False, page_break=False, column_break=False):
    """src 문서의 문단들(최상위)을 dst 의 anchor 문단 앞이나 뒤에 붙인다. 붙인 문단들을 돌려준다."""
    mg = getattr(dst, '_mergers', {}).get(id(src))
    if mg is None:
        mg = Merger(dst, src)
        dst._mergers = getattr(dst, '_mergers', {})
        dst._mergers[id(src)] = mg
    made = []
    for k, p in enumerate(paras):
        xml = mg.convert(p.xml())
        q = H.Para(xml)
        if k == 0 and page_break:
            q.open = H.set_attr(q.open, 'hp:p', 'pageBreak', 1)
        if k == 0 and column_break:
            q.open = H.set_attr(q.open, 'hp:p', 'columnBreak', 1)
        for x in H.walk_paras(q):
            x.touched = True
        H.label(q, anchor.addr + '+')
        made.append(q)
    (anchor.before if before else anchor.after).extend(made)
    return made


# ---------------------------------------------------------------- 그림 넣기

def add_binary(doc, data, ext, media=None):
    """그림 파일을 문서에 더하고 그 항목 번호(image7 등)를 돌려준다."""
    ext = ext.lower() if ext.startswith('.') else '.' + ext.lower()
    hpf = doc.files.get(HPF, b'').decode('utf-8')
    used = set(re.findall(r'\bid="([^"]+)"', hpf)) | set(doc.files)
    n = 1
    while ('image%d' % n) in used or ('BinData/image%d%s' % (n, ext)) in used:
        n += 1
    nid, href = 'image%d' % n, 'BinData/image%d%s' % (n, ext)
    doc.files[href] = data
    doc.order.append(href)
    media = media or {'.jpg': 'image/jpg', '.jpeg': 'image/jpg', '.png': 'image/png', '.gif': 'image/gif', '.bmp': 'image/bmp'}.get(ext, 'image/' + ext[1:])
    tag = '<opf:item id="%s" href="%s" media-type="%s" isEmbeded="1"/>' % (nid, href, media)
    if '</opf:manifest>' not in hpf:
        raise H.EditError('문서의 content.hpf 에 그림 목록이 없어 그림을 넣을 수 없습니다.')
    doc.files[HPF] = hpf.replace('</opf:manifest>', tag + '</opf:manifest>', 1).encode('utf-8')
    return nid


def image_size(data):
    """그림의 가로·세로 화소 수 (PNG, JPEG, GIF, BMP)."""
    import struct
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return struct.unpack('>II', data[16:24])
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return struct.unpack('<HH', data[6:10])
    if data[:2] == b'BM':
        w, h = struct.unpack('<ii', data[18:26])
        return w, abs(h)
    if data[:2] == b'\xff\xd8':
        i = 2
        while i < len(data) - 9:
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                h, w = struct.unpack('>HH', data[i + 5:i + 9])
                return w, h
            seg = struct.unpack('>H', data[i + 2:i + 4])[0]
            i += 2 + seg
    raise H.EditError('그림 크기를 읽지 못했습니다 (PNG, JPEG, GIF, BMP 만 됩니다).')


def swap_picture(pic, item, width, px):
    """그림 요소 하나의 그림을 바꾸고, 가로 width(HWPUNIT)에 맞춰 크기를 정한다 (가로세로 비율 유지)."""
    pw, ph = px
    w = int(width)
    h = max(int(w * ph / pw), 1)
    pic = re.sub(r'binaryItemIDRef="[^"]*"', 'binaryItemIDRef="%s"' % item, pic, count=1)
    for tag in ('hp:orgSz', 'hp:sz'):
        pic = H.set_attr(pic, tag, 'width', w)
        pic = H.set_attr(pic, tag, 'height', h)
    pic = H.set_attr(pic, 'hp:curSz', 'width', 0)
    pic = H.set_attr(pic, 'hp:curSz', 'height', 0)
    pic = H.set_attr(pic, 'hp:rotationInfo', 'centerX', w // 2)
    pic = H.set_attr(pic, 'hp:rotationInfo', 'centerY', h // 2)
    pts = {'hc:pt0': (0, 0), 'hc:pt1': (w, 0), 'hc:pt2': (w, h), 'hc:pt3': (0, h)}
    for tag, (x, y) in pts.items():
        pic = H.set_attr(pic, tag, 'x', x)
        pic = H.set_attr(pic, tag, 'y', y)
    dw, dh = pw * 75, ph * 75            # 96dpi 기준 화소 → HWPUNIT
    pic = H.set_attr(pic, 'hp:imgClip', 'left', 0)
    pic = H.set_attr(pic, 'hp:imgClip', 'top', 0)
    pic = H.set_attr(pic, 'hp:imgClip', 'right', dw)
    pic = H.set_attr(pic, 'hp:imgClip', 'bottom', dh)
    pic = H.set_attr(pic, 'hp:imgDim', 'dimwidth', dw)
    pic = H.set_attr(pic, 'hp:imgDim', 'dimheight', dh)
    return pic


PIC_RE = re.compile(r'<hp:pic\b.*?</hp:pic>', re.S)


def put_image(doc, para, path, width_mm=None):
    """문단 안(표·글상자 안 제외)의 첫 그림을 path 의 그림으로 바꾼다."""
    with open(path, 'rb') as f:
        data = f.read()
    px = image_size(data)
    for k, part in enumerate(para.parts):
        if isinstance(part, str):
            m = PIC_RE.search(part)
            if m:
                old_w = int(H.attr(re.search(r'<hp:sz\b[^>]*>', m.group(0)).group(0), 'width', '10000'))
                width = int(width_mm * 283.465) if width_mm else old_w
                item = add_binary(doc, data, os.path.splitext(path)[1])
                para.parts[k] = part[:m.start()] + swap_picture(m.group(0), item, width, px) + part[m.end():]
                para.parts = [H.LINESEG_RE.sub('', x) if isinstance(x, str) else x for x in para.parts]
                para.touched = True
                return item
    raise H.EditError('%s: 이 문단에 그림이 없습니다. 그림이 든 문단을 가리키거나 like 로 그림 문단을 복제하세요.' % para.addr)

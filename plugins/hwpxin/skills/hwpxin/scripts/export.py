#!/usr/bin/env python3
"""한글 문서(HWPX)를 마크다운이나 웹 문서(HTML)로 내보낸다. 원본 파일은 건드리지 않는다.

한글 프로그램 없이 문서 내용을 보거나, 다른 도구에 글과 표를 넘길 때 쓴다.

사용법:
  python3 export.py 문서.hwpx                    # 마크다운을 화면에 낸다
  python3 export.py 문서.hwpx -o 문서.md          # 마크다운 파일
  python3 export.py 문서.hwpx -o 문서.html        # 웹 문서 (브라우저에서 열면 표와 병합이 보인다)
  python3 export.py 문서.hwpx --format html      # 형식을 직접 정한다 (-o 가 없으면 화면에 낸다)

옮기는 것: 문단의 글자, 표(병합·표 안의 표 포함), 글상자, 머리말·꼬리말, 각주·미주, 메모, 수식의 글자.
옮기지 않는 것: 그림(자리만 [그림] 으로 표시), 글자 모양(굵기·크기·색), 자동으로 매겨지는 번호·글머리표.
마크다운에서는 단순한 표만 | 표로 쓰고, 병합이 있거나 표 안에 표가 있으면 <table> 로 쓴다.
"""
import argparse
import html
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H


class ExportError(Exception):
    pass


BOX_NAMES = {'header': '머리말', 'footer': '꼬리말', 'footNote': '각주', 'endNote': '미주', 'caption': '캡션',
             'hiddenComment': '숨은 설명', 'fieldBegin': '메모'}
HEADING = re.compile(r'(제목|title)$|(?:개요|outline|heading)\s*(\d)$', re.I)


# ───────────────────────── 문서 → 덩어리 ─────────────────────────
# 덩어리: ('p', 글자, {'level': 제목 단계 또는 0, 'align': 'center'|'right'|''})
#         ('table', Table)
#         ('box', 이름표, [덩어리])        이름표: '' (글상자) 또는 머리말·꼬리말·각주…
#         ('break', 'page'|'section')

class Styles:
    """header.xml 에서 문단의 스타일 이름과 정렬만 읽는다."""

    def __init__(self, doc):
        xml = doc.files.get('Contents/header.xml', b'').decode('utf-8', 'replace')
        self.level, self.align = {}, {}
        for tag in re.findall(r'<hh:style\b[^>]*>', xml):
            name = html.unescape(H.attr(tag, 'name', '') or '').strip()
            m = HEADING.match(name) or HEADING.match((H.attr(tag, 'engName', '') or '').strip())
            if m:
                self.level[H.attr(tag, 'id')] = 1 if m.group(1) else min(int(m.group(2)) + 1, 6)
        for m in re.finditer(r'<hh:paraPr\b([^>]*)>(.*?)</hh:paraPr>', xml, re.S):
            a = re.search(r'<hh:align\b[^>]*\bhorizontal="(\w+)"', m.group(2))
            if a and a.group(1) in ('CENTER', 'RIGHT'):
                self.align[H.attr(m.group(1), 'id')] = a.group(1).lower()


def _part_text(xml):
    """문단에 직접 든 글자. 그림과 수식은 자리 표시로 바꾼다."""
    out, pos = [], 0
    for m in re.finditer(r'<hp:t>(.*?)</hp:t>|<hp:t/>|<hp:pic\b|<hp:equation\b.*?</hp:equation>|<hp:(?:checkBtn|radioBtn)\b[^>]*>', xml, re.S):
        tok = m.group(0)
        if tok.startswith('<hp:checkBtn') or tok.startswith('<hp:radioBtn'):      # 양식의 체크 상자
            out.append(' %s %s ' % ('☑' if H.attr(tok, 'value', '') == 'CHECKED' else '☐', H.unesc(H.attr(tok, 'caption', ''))))
        elif tok.startswith('<hp:pic'):
            out.append('[그림]')
        elif tok.startswith('<hp:equation'):
            s = re.search(r'<hp:script>(.*?)</hp:script>', tok, re.S)
            out.append('[수식: %s]' % H.unesc(s.group(1)).strip() if s and s.group(1).strip() else '[수식]')
        else:
            out.append(H.unesc(m.group(1) or ''))
    return ''.join(out)


def blocks(paras, styles, top=False):
    """문단 목록을 덩어리 목록으로. 문단 안의 표와 글상자는 글자 사이의 제자리에 둔다."""
    out = []
    for p in H.flatten(paras):
        if top and H.attr(p.open, 'pageBreak') == '1' and out:
            out.append(('break', 'page'))
        info = {'level': 0, 'align': styles.align.get(H.attr(p.open, 'paraPrIDRef'), '')}
        level = styles.level.get(H.attr(p.open, 'styleIDRef'), 0)
        plain = len(p.parts) == 1
        buf = ''
        made = False
        later = []

        def flush():
            nonlocal buf, made
            if buf.strip() or not made and plain:
                t = buf.strip('\n')
                ok = top and plain and level and t.strip() and '\n' not in t and len(t.strip()) <= 60
                out.append(('p', t, dict(info, level=level if ok else 0)))
                made = True
            buf = ''
        for i, (part, gone) in enumerate(p.live_parts()):          # 수정 기록으로 지운 글자와 표는 빼고 낸다
            if isinstance(part, str):
                buf += _part_text(part)
                continue
            if gone or getattr(part, 'deleted', False):
                continue
            if isinstance(part, H.Table):
                flush()
                made = True
                title = blocks(part.caption.paras, styles) if part.caption is not None else []
                below = '<hp:caption side="BOTTOM"' in part.prefix
                out += ([] if below else title) + [('table', part)] + (title if below else [])
                continue
            nxt = p.parts[i + 1] if i + 1 < len(p.parts) and isinstance(p.parts[i + 1], str) else ''
            m = re.match(r'\s*</hp:(\w+)>', nxt)
            name = BOX_NAMES.get(m.group(1), '') if m else ''
            box = ('box', name, blocks(part.paras, styles))
            if name in ('각주', '미주', '메모'):              # 문장 중간에 달린 것은 문장을 끊지 않고 문단 뒤에 둔다
                later.append(box)
            else:
                flush()
                made = True
                out.append(box)
        plain = plain or bool(later) and not made
        flush()
        out += later
    return out


def document_blocks(doc, styles=None):
    styles = styles or Styles(doc)
    out = []
    for sec in doc.sections:
        if sec.deleted:
            continue
        if out:
            out.append(('break', 'section'))
        out += blocks(sec.paras, styles, top=True)
    return out


def _rows(table):
    return [[c for c in H.flatten(r.cells)] for r in H.flatten(table.rows)]


def _cell_blocks(cell, styles):
    return blocks(cell.paras, styles)


def _lines(bl):
    """덩어리를 줄 글자로 편다 (단순한 표의 칸에 쓴다). 표가 들어 있으면 None."""
    out = []
    for b in bl:
        if b[0] == 'p':
            out.append(b[1])
        elif b[0] == 'box':
            inner = _lines(b[2])
            if inner is None:
                return None
            out += ['(%s) %s' % (b[1], t) if b[1] and i == 0 else t for i, t in enumerate(inner)]
        elif b[0] == 'table':
            return None
    while out and not out[-1].strip():
        out.pop()
    while out and not out[0].strip():
        out.pop(0)
    return out


# ───────────────────────── 마크다운 ─────────────────────────

def md_esc(s, cell=False, plain=False):
    """마크다운에서 글자가 꾸밈 기호로 읽히지 않게 한다. plain 이면 글자를 그대로 두고 표 칸의 | 만 막는다."""
    if plain:
        s = s.replace('\t', ' ')
        if cell:
            return s.replace('|', '\\|')
        return '\n'.join(l.strip() for l in s.split('\n') if l.strip())
    s = s.replace('\t', '    ').replace('\\', '\\\\').replace('&', '&amp;').replace('<', '&lt;')
    s = re.sub(r'([`*_\[\]~])', r'\\\1', s)
    if cell:
        return s.replace('|', '\\|')
    lines = []
    for line in s.split('\n'):
        line = line.strip()
        line = re.sub(r'^(#{1,6}(?=\s|$)|[-+>=])', r'\\\1', line)
        line = re.sub(r'^(\d{1,9})([.)])(?=\s|$)', r'\1\\\2', line)
        lines.append(line)
    return '  \n'.join(l for l in lines if l) if any(lines) else ''


def _md_table(table, styles, plain=False):
    """단순한 표면 | 표를, 아니면 None."""
    rows = _rows(table)
    if not rows or table.merged() or len({len(r) for r in rows}) != 1:
        return None
    grid = []
    for r in rows:
        line = []
        for c in r:
            ls = _lines(_cell_blocks(c, styles))
            if ls is None:
                return None
            line.append('<br>'.join(md_esc(t, cell=True, plain=plain).replace('\n', '<br>').strip() for t in ls))
        grid.append(line)
    out = ['| ' + ' | '.join(x or ' ' for x in grid[0]) + ' |', '|' + ' --- |' * len(grid[0])]
    out += ['| ' + ' | '.join(x or ' ' for x in r) + ' |' for r in grid[1:]]
    return '\n'.join(out)


def _md(bl, styles, plain=False):
    out = []
    for b in bl:
        if b[0] == 'p':
            t = md_esc(b[1], plain=plain)
            if t:
                out.append('#' * b[2]['level'] + ' ' + t if b[2]['level'] and not plain else t)
        elif b[0] == 'table':
            out.append(_md_table(b[1], styles, plain) or _html_table(b[1], styles, compact=True))
        elif b[0] == 'box':
            if plain and b[1] in ('머리말', '꼬리말', '숨은 설명', '메모'):
                continue
            inner = _md(b[2], styles, plain)
            if inner and plain:
                out.append(inner)
            elif inner:
                if b[1]:
                    inner = '**(%s)**\n\n%s' % (b[1], inner) if '\n' in inner or inner.startswith(('|', '<', '#')) else '**(%s)** %s' % (b[1], inner)
                out.append('\n'.join(('> ' + l).rstrip() for l in inner.split('\n')))
        elif b[0] == 'break' and b[1] == 'section':
            out.append('---')
    return '\n\n'.join(out)


def to_markdown(doc):
    """문서 전체를 마크다운 글자로."""
    styles = Styles(doc)
    return _md(document_blocks(doc, styles), styles).strip() + '\n'


def to_text(doc):
    """다른 프로그램이 읽을 글: 문단은 글자 그대로(꾸밈 기호를 막지 않는다), 단순한 표는 | 표, 병합이 있으면 <table>.
    머리말·꼬리말·메모는 뺀다. 글상자와 각주는 제자리에 그냥 글로 둔다."""
    styles = Styles(doc)
    return _md(document_blocks(doc, styles), styles, plain=True).strip() + '\n'


# ───────────────────────── HTML ─────────────────────────

def _esc(s):
    return html.escape(s, quote=False)


def _html_table(table, styles, compact=False):
    """표를 <table> 로. compact 면 마크다운 안에 넣을 수 있게 빈 줄 없이 한 줄에 한 행씩 쓴다."""
    out = ['<table>']
    for r in _rows(table):
        cells = []
        for c in r:
            span = (' colspan="%d"' % c.colspan if c.colspan > 1 else '') + (' rowspan="%d"' % c.rowspan if c.rowspan > 1 else '')
            bl = _cell_blocks(c, styles)
            ls = _lines(bl)
            if ls is not None:
                body = '<br>'.join(_esc(t).replace('\n', '<br>') for t in ls)
            else:
                body = _html(bl, styles, compact=True)
            cells.append('<td%s>%s</td>' % (span, body))
        out.append('<tr>' + ''.join(cells) + '</tr>')
    out.append('</table>')
    return '\n'.join(out) if not compact else '\n'.join(l for l in out if l.strip())


def _html(bl, styles, compact=False):
    out, blank = [], True
    for b in bl:
        if b[0] == 'p':
            if not b[1].strip():
                if not blank and not compact:
                    out.append('<p class="blank"></p>')
                blank = True
                continue
            blank = False
            if compact:
                out.append('<div>%s</div>' % _esc(b[1]).replace('\n', '<br>'))
                continue
            cls = ' class="%s"' % b[2]['align'] if b[2]['align'] else ''
            tag = 'h%d' % b[2]['level'] if b[2]['level'] else 'p'
            out.append('<%s%s>%s</%s>' % (tag, cls, _esc(b[1]), tag))
            continue
        blank = False
        if b[0] == 'table':
            out.append(_html_table(b[1], styles, compact))
        elif b[0] == 'box':
            inner = _html(b[2], styles, compact)
            if inner.strip():
                label = '<span class="tag">%s</span>' % b[1] if b[1] else ''
                out.append('<div class="box%s">%s%s</div>' % (' note' if b[1] else '', label, inner))
        elif b[0] == 'break' and not compact:
            out.append('<hr class="%s">' % b[1])
    return ('' if compact else '\n').join(out)


CSS = """
body { margin: 0; background: #f3f3f3; color: #111; font-family: "Malgun Gothic", "맑은 고딕", "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; font-size: 11pt; line-height: 1.6; }
main { max-width: 800px; margin: 24px auto; padding: 48px 56px; background: #fff; box-shadow: 0 1px 4px rgba(0,0,0,.15); }
p, h1, h2, h3, h4, h5, h6 { margin: 0; white-space: pre-wrap; word-break: keep-all; overflow-wrap: anywhere; }
h1 { font-size: 1.5em; margin: .4em 0; } h2 { font-size: 1.3em; margin: .3em 0; } h3 { font-size: 1.15em; } h4, h5, h6 { font-size: 1em; }
p.blank { height: .8em; }
.center { text-align: center; } .right { text-align: right; }
table { border-collapse: collapse; margin: 6px 0; max-width: 100%; }
td { border: 1px solid #333; padding: 3px 7px; vertical-align: middle; white-space: pre-wrap; word-break: keep-all; overflow-wrap: anywhere; }
td table { margin: 2px 0; }
.box { border: 1px solid #999; padding: 4px 8px; margin: 6px 0; }
.box.note { border: 1px dashed #aaa; color: #444; font-size: .92em; }
.tag { display: inline-block; margin-right: 6px; padding: 0 5px; background: #eee; border-radius: 3px; font-size: .85em; color: #555; }
hr.page { border: 0; border-top: 1px dashed #bbb; margin: 18px 0; } hr.section { border: 0; border-top: 2px solid #bbb; margin: 24px 0; }
@media print { body { background: #fff; } main { box-shadow: none; margin: 0; padding: 0; max-width: none; } }
""".strip()


def to_html(doc, title=''):
    """문서 전체를 혼자서 열리는 웹 문서(UTF-8)로."""
    styles = Styles(doc)
    body = _html(document_blocks(doc, styles), styles)
    return ('<!DOCTYPE html>\n<html lang="ko">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            '<title>%s</title>\n<style>\n%s\n</style>\n</head>\n<body>\n<main>\n%s\n</main>\n</body>\n</html>\n'
            % (_esc(title or '한글 문서'), CSS, body))


# ───────────────────────── 실행 ─────────────────────────

def export(path, fmt='md'):
    """HWPX 파일을 읽어 마크다운('md'), 웹 문서('html'), 프로그램이 읽을 글('text', to_text) 로 돌려준다."""
    if fmt not in ('md', 'html', 'text'):
        raise ExportError('형식은 md, html, text 가운데 하나입니다.')
    try:
        doc = H.Document(path)
    except H.EditError as e:
        raise ExportError(str(e))
    try:
        if fmt == 'html':
            return to_html(doc, os.path.splitext(os.path.basename(path))[0])
        return to_text(doc) if fmt == 'text' else to_markdown(doc)
    except (H.EditError, RecursionError, ValueError, IndexError, KeyError, AttributeError) as e:
        raise ExportError('%s: 문서를 옮기다가 멈췄습니다 (%s). 한글에서 다시 저장한 뒤 주세요.'
                          % (os.path.basename(path), e if isinstance(e, H.EditError) else type(e).__name__))


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('hwpx', help='내보낼 한글 문서 (.hwpx, .hwp 는 옆에 .hwpx 로 바꾼 뒤 읽는다)')
    ap.add_argument('-o', '--out', metavar='파일', help='결과 파일 (.md 또는 .html). 없으면 화면에 낸다')
    ap.add_argument('--format', choices=('md', 'html'), help='형식. 없으면 -o 의 확장자로 정하고, 그것도 없으면 md')
    a = ap.parse_args()
    fmt = a.format
    if not fmt:
        ext = os.path.splitext(a.out or '')[1].lower()
        fmt = 'html' if ext in ('.html', '.htm') else 'md'
    src = a.hwpx
    try:
        if src.lower().endswith('.hwp'):
            import hwp2hwpx
            import hwp5
            try:
                src = hwp2hwpx.ensure_hwpx(src)
            except hwp5.HwpError as e:
                raise ExportError(str(e))
        if a.out and os.path.exists(a.out) and os.path.exists(src) and os.path.samefile(a.out, src):
            raise ExportError('결과 파일이 원본과 같습니다. 원본은 바꾸지 않으니 다른 이름을 주세요.')
        if a.out and os.path.splitext(a.out)[1].lower() in ('.hwpx', '.hwp'):
            raise ExportError('결과 파일 이름은 .md 나 .html 로 끝나야 합니다.')
        text = export(src, fmt)
        if not a.out:
            sys.stdout.write(text)
            return
        try:
            with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
        except OSError:
            raise ExportError('%s: 결과 파일을 쓰지 못했습니다. 폴더가 있는지, 파일이 다른 프로그램에서 열려 있지 않은지 확인해 주세요.' % a.out)
        print('%s 내보냈습니다: %s' % ('웹 문서로' if fmt == 'html' else '마크다운으로', a.out))
    except ExportError as e:
        raise SystemExit(str(e))


if __name__ == '__main__':
    main()

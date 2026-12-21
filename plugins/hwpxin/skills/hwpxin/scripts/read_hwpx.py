#!/usr/bin/env python3
"""문서를 주소가 붙은 개요로 보여준다. 편집 명령과 사실의 출처는 이 주소를 가리킨다.
HWPX 는 문단·표 구조까지, 본문(.odt)과 엑셀(.xlsx)은 글자와 주소만 보여 준다.

사용법:
  python3 read_hwpx.py 문서.hwpx                # 문단 개요 (표는 크기만)
  python3 read_hwpx.py 문서.hwpx --full         # 표의 모든 칸과 글상자까지
  python3 read_hwpx.py 문서.hwpx --at p36 p31   # 그 주소 아래만 자세히 (글자 칸 번호 포함)
  python3 read_hwpx.py 문서.hwpx --section 1    # 한 구역만
  python3 read_hwpx.py 문서.hwpx --find 기관장 마감   # 글자가 든 곳의 주소와 옆 칸
  python3 read_hwpx.py 문서.hwpx --find 기한 --facts   # 찾은 곳을 facts.json 출처 뼈대로
  python3 read_hwpx.py 본문.odt                 # 공문 본문 (p0, p1, …)
  python3 read_hwpx.py 서식.xlsx                # 엑셀 서식의 칸 (B3, 시트!B3)
  python3 read_hwpx.py 안내.pdf                 # PDF 의 글자 (p0, p1, …). 읽기만 된다
  python3 read_hwpx.py --task 업무폴더 --doc 1 --find 기한 --facts   # 업무 폴더의 받은 공문 1번에서 찾아 출처 뼈대로

줄의 모양:
  p31   ¶49/36   "  ❍ 표창 훈격: 경기도교육감"
  주소   서식     글자
서식(¶문단모양/글자모양)이 같은 문단은 같은 모양이다. 같은 모양의 문단을 더 만들려면 그 문단을 복제한다.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H


def show(s, width):
    s = s.replace('\n', '⏎').replace('\t', '→')
    s = ''.join(c if c.isprintable() and not 0xE000 <= ord(c) <= 0xF8FF else '•' for c in s)
    if width and len(s) > width:
        s = s[:width] + '…'
    return '"' + s + '"'


def marks(p):
    own = p.own()
    out = []
    for tag, name in (('<hp:secPr', '구역설정'), ('<hp:pic', '그림'), ('<hp:header', '머리말'), ('<hp:footer', '꼬리말'),
                      ('<hp:fieldBegin', '누름틀'), ('<hp:container', '도형'), ('<hp:equation', '수식')):
        if tag in own:
            if name == '수식':                       # 한글 수식 말 그대로 (1 over 2 는 2분의 1)
                name += ': ' + ' | '.join(H.unesc(x) for x in re.findall(r'<hp:script>(.*?)</hp:script>', own, re.S))
            out.append(name)
    if attr_break(p):
        out.append('쪽나눔')
    return out


def attr_break(p):
    return H.attr(p.open, 'pageBreak') == '1'


def para_line(p, width, indent=''):
    extra = ' '.join('[%s]' % m for m in marks(p))
    for t in p.tables:
        extra += ' [표 %s: %d행 x %d열%s]' % (t.addr.rsplit('.', 1)[-1], len(t.rows), t.ncols, ', 병합 있음' if t.merged() else '')
    for b in p.boxes:
        extra += ' [글상자 %s]' % b.addr.rsplit('.', 1)[-1]
    print('%s%-14s ¶%-9s %s%s' % (indent, p.addr, p.signature(), show(p.shown(), width), (' ' + extra.strip()) if extra.strip() else ''))


def para_detail(p):
    para_line(p, 0)
    sl = p.slots()
    if not sl:
        print('    글자 칸 없음 (글자를 넣으면 첫 런에 들어간다)')
    for i, (cp, t) in enumerate(sl):
        print('    칸%-2d 글자모양%-4s %s%s' % (i, cp, show(t, 0), '   <- text 로 통째로 바꾸면 여기에 들어감' if i == p.dominant() else ''))


def table_lines(t, width, indent='  ', rows=None):
    if rows is None and t.caption is not None and t.caption.shown().strip():
        for p in H.flatten(t.caption.paras):
            print('%s표 제목 %-15s %s' % (indent, p.addr, show(p.shown(), width)))
    for r in (rows if rows is not None else t.rows):
        for c in r.cells:
            span = ''
            if c.colspan > 1:
                span += ' 가로병합%d' % c.colspan
            if c.rowspan > 1:
                span += ' 세로병합%d' % c.rowspan
            nested = sum(len(p.tables) for p in c.paras)
            note = ' [문단 %d개]' % len(c.paras) if len(c.paras) > 1 else ''
            note += ' [안에 표 %d개]' % nested if nested else ''
            if any('<hp:fieldBegin' in p.own() for p in c.paras):
                note += ' [누름틀]'
            print('%s%-22s 열%d%s  %s%s' % (indent, c.addr, c.col, span, show(c.shown(), width), note))
            for p in c.paras:
                for inner in p.tables:
                    table_lines(inner, width, indent + '  ')
                for b in p.boxes:            # 칸 안의 글상자 (서식의 작성 안내가 여기에 들어 있는 경우가 많다)
                    for bp in b.paras:
                        print('%s  글상자 %-18s %s' % (indent, bp.addr, show(bp.shown(), width)))
                        for inner in bp.tables:
                            table_lines(inner, width, indent + '    ')


def box_lines(b, width, indent='  '):
    for p in b.paras:
        para_line(p, width, indent)
        for t in p.tables:
            table_lines(t, width, indent + '  ')


def detail(node, width):
    if isinstance(node, H.Section):
        for p in node.paras:
            para_line(p, width)
    elif isinstance(node, H.Para):
        para_detail(node)
        for t in node.tables:
            table_lines(t, width)
        for b in node.boxes:
            box_lines(b, width)
    elif isinstance(node, H.Table):
        table_lines(node, width)
    elif isinstance(node, H.Row):
        table_lines(None, width, rows=[node])
    elif isinstance(node, H.ParaHolder):
        for p in node.paras:
            para_detail(p)
            for t in p.tables:
                table_lines(t, width, '    ')


def find(doc, word, width):
    key = H.squash(word)
    print('== "%s"' % word)
    n = 0
    cell_paras = set()
    for t, r, c in doc.cells():
        if key in H.squash(c.shown()):
            n += 1
            print('  칸   %-24s %s' % (c.addr, show(c.shown(), width)))
            for side, name in (('right', '오른쪽'), ('below', '아래')):
                nb = doc.neighbor(t, r, c, side)
                if nb is not None:
                    print('         %s %-22s %s' % (name, nb.addr, show(nb.shown(), width)))
        for p in c.paras:
            cell_paras.add(id(p))
    for sec in doc.sections:
        for top in sec.paras:
            for p in H.walk_paras(top):
                if id(p) not in cell_paras and key in H.squash(p.shown()):
                    n += 1
                    print('  문단 %-24s ¶%-9s %s' % (p.addr, p.signature(), show(p.shown(), width)))
    if not n:
        print('  없음')


PRIVATE = (('휴대전화', re.compile(r'(?<!\d)01[016789]\s*-\s*\d{3,4}\s*-\s*\d{4}(?!\d)')),
           ('주민등록번호', re.compile(r'(?<!\d)\d{6}\s*-\s*[1-8]\d{6}(?!\d)')))


def warn_dates(texts):
    """받은 문서 안의 틀린 요일·금액 한글 표기와 개인 번호를 맨 위에 알린다. 업무 폴더 없이 읽기만 해도 놓치지 않게."""
    from facts import verify_text
    texts = list(texts)
    found = []
    for kind, rx in PRIVATE:
        n = sum(len(rx.findall(t or '')) for t in texts)
        if n:
            found.append('%s %d건' % (kind, n))
    if found:
        print('!! 개인 번호가 든 문서입니다 (%s): 사용자에게 답할 때 이 번호들을 옮겨 적지 않는다 (요약·표·예시에도). '
              '가릴 때는 redact.py 를 쓴다.\n' % ', '.join(found))
    out = []
    for t in texts:
        for w in verify_text(t or ''):
            if w not in out:
                out.append(w)
    if out:
        print('!! 사용자에게 꼭 알릴 것: 이 문서에 틀린 날짜 표기가 있습니다')
        for w in out:
            print('   - ' + w)
        print('   → 답에 그대로 전한다 (어느 쪽이 맞는지 문서를 낸 곳에 확인하라고). 받은 문서는 고치지 않는다.\n')


def show_periods(texts):
    """공문의 운영 기간. 사용자가 말한 날짜와 견주라고 읽을 때 한 줄로 알린다."""
    from facts import held_periods, f_dateday
    got = held_periods('\n'.join(t or '' for t in texts))
    if got:
        print('!! 이 문서의 기간: %s. 사용자가 말한 날짜(희망일 등)가 이 밖이면 답에 꼭 알리고 맞는지 묻는다.\n' % ', '.join(
            '%s %s ~ %s' % (n, f_dateday(x.isoformat()), f_dateday(y.isoformat())) for n, x, y in got[:4]))


def other_format(a):
    """본문(.odt), 엑셀(.xlsx), PDF 는 글자와 주소만 보여 준다."""
    import json
    low = a.hwpx.lower()
    if low.endswith('.odt'):
        from odt import OdtDoc
        items = [(p.addr, p.plain, '  [%s]' % p.cell if p.cell else '') for p in OdtDoc(a.hwpx).paras]
        kind = '본문(ODT) 문단 %d개. 주소는 p0, p1, …' % len(items)
    elif low.endswith(('.docx', '.pptx')):
        from office import OfficeDoc
        d = OfficeDoc(a.hwpx)
        items = [(p.addr, p.plain, '  [%s]' % p.cell if p.cell else '') for p in d.paras]
        kind = '%s 문서, 문단 %d개. 주소는 p0, p1, … (읽기만 됩니다)' % (d.kind, len(items))
    elif low.endswith('.pdf'):
        from pdf import PdfDoc
        d = PdfDoc(a.hwpx)
        items = [(p.addr, p.plain, '') for p in d.paras]
        kind = 'PDF %d쪽, 문단 %d개. 주소는 p0, p1, … (읽기만 됩니다)\n%s' % (
            d.pages, len(items), '\n'.join('※ ' + n for n in d.notes))
    else:
        if low.endswith('.xls'):
            from xls import Xls as Xlsx
        else:
            from xlsx import Xlsx
        x = Xlsx(a.hwpx)
        items = []
        for i, (name, _) in enumerate(x.sheets):
            for addr, val, formula in x.cells(name):
                items.append((addr if i == 0 else '%s!%s' % (name, addr), val, ' [수식]' if formula else ''))
        kind = '엑셀 시트 %s. 주소는 B3 (첫 시트) 또는 시트이름!B3' % ', '.join(s[0] for s in x.sheets)
        rules = []
        if hasattr(x, 'validations'):
            for i, (name, _) in enumerate(x.sheets):
                for rule in x.validations(name):
                    rules.append('  %s%s  %s' % ('' if i == 0 else name + '!', rule['sqref'], x.describe(rule)))
        if rules:
            kind += '\n== 양식의 입력 규칙 %d개 (이 칸에는 규칙에 맞는 값만 넣는다. build 가 검사한다)\n%s' % (len(rules), '\n'.join(rules))
    width = a.width
    all_items = list(items)
    if a.at:
        want, width = set(a.at), 0
        items = [it for it in items if it[0] in want]
    if a.find:
        keys = [H.squash(w) for w in a.find]
        items = [it for it in items if any(k in H.squash(it[1]) for k in keys)]
    if a.facts:
        print(json.dumps({'이름%d' % i: {'value': None, 'source': {'doc': a.doc, 'at': ad, 'quote': t.strip()}}
                          for i, (ad, t, _) in enumerate(items, 1)}, ensure_ascii=False, indent=1))
        return
    warn_dates(t for _, t, _ in all_items)
    show_periods(t for _, t, _ in all_items)
    if not a.at and not a.find:
        print(kind)
    for ad, t, mark in items:
        print('%-10s %s%s' % (ad, show(t, width), mark))
    if not items:
        print('없음')


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('hwpx', nargs='?')
    ap.add_argument('--task', metavar='업무폴더', help='업무 폴더의 받은 공문을 읽는다 (--doc 번호와 함께)')
    ap.add_argument('--doc', type=int, default=0, help='--task 의 받은 공문 번호 (0부터). --facts 가 내는 출처의 doc 번호도 이 값이 된다')
    ap.add_argument('--full', action='store_true', help='표의 칸과 글상자 안까지 모두 보인다')
    ap.add_argument('--at', nargs='+', help='이 주소 아래만 자세히 보인다')
    ap.add_argument('--section', type=int, help='한 구역만 보인다')
    ap.add_argument('--facts', action='store_true', help='--find 나 --at 의 결과를 facts.json 에 붙여 넣을 출처 뼈대(JSON)로 낸다')
    ap.add_argument('--diff', metavar='다른문서.hwpx', help='두 문서의 글자를 견주어 바뀐 곳만 보인다 (앞 문서 → 뒤 문서)')
    ap.add_argument('--form', action='store_true', help='서식의 채울 칸, 체크 표시, 누름틀을 주소와 함께 나열하고 합계를 검산한다')
    ap.add_argument('--find', nargs='+', metavar='글자', help='이 글자가 든 문단과 칸의 주소를 찾는다 (빈칸은 무시)')
    ap.add_argument('--width', type=int, default=60, help='글자를 자르는 길이 (0 이면 자르지 않음)')
    a = ap.parse_args()
    if a.task:
        import json
        tj = os.path.join(a.task, 'task.json')
        if not os.path.exists(tj):
            raise SystemExit('업무 폴더가 아닙니다 (task.json 없음): %s' % a.task)
        with open(tj, encoding='utf-8') as f:
            paths = json.load(f).get('inbound') or []
        if not 0 <= a.doc < len(paths):
            raise SystemExit('받은 공문은 %d개입니다 (--doc 0~%d).' % (len(paths), len(paths) - 1))
        a.hwpx = paths[a.doc] if os.path.isabs(paths[a.doc]) else os.path.join(a.task, paths[a.doc])
    if not a.hwpx:
        ap.error('읽을 파일을 주거나 --task 업무폴더 를 주세요.')
    if a.full and a.width == 60:
        a.width = 0                        # 전부 보라고 했으면 긴 문단도 자르지 않는다
    if a.hwpx.lower().endswith('.hwp') or (a.diff or '').lower().endswith('.hwp'):
        import hwp2hwpx, hwp5
        try:
            import tempfile
            tmp = tempfile.mkdtemp(prefix='hwpxin-read-')       # 읽기만 하므로 받은 파일 옆에 아무것도 남기지 않는다
            quiet = lambda *_: None
            a.hwpx = hwp2hwpx.ensure_hwpx(a.hwpx, say=quiet, into=tmp)
            if a.diff:
                a.diff = hwp2hwpx.ensure_hwpx(a.diff, say=quiet, into=tmp)
        except hwp5.HwpError as e:
            raise SystemExit('%s' % e)
    if a.hwpx.lower().endswith(('.odt', '.xlsx', '.xls', '.pdf', '.docx', '.pptx')):
        try:
            return other_format(a)
        except Exception as e:
            raise SystemExit('%s 을 읽지 못했습니다: %s' % (os.path.basename(a.hwpx), e))
    try:
        doc = H.Document(a.hwpx)
        if a.diff:
            import difflib
            from edit_hwpx import all_paras
            other = H.Document(a.diff)
            A = [(p.addr, ' '.join(p.shown().split())) for p in all_paras(doc)]
            B = [(p.addr, ' '.join(p.shown().split())) for p in all_paras(other)]
            A, B = [x for x in A if x[1]], [x for x in B if x[1]]
            cut = lambda t: t if not a.width or len(t) <= a.width * 2 else t[:a.width * 2 - 1] + '…'
            n = 0
            for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [t for _, t in A], [t for _, t in B], autojunk=False).get_opcodes():
                if tag == 'equal':
                    continue
                olds, news = A[i1:i2], B[j1:j2]
                for k in range(max(len(olds), len(news))):
                    o = olds[k] if k < len(olds) else None
                    w = news[k] if k < len(news) else None
                    n += 1
                    if o and w:
                        print('바뀜  %s\n      전: "%s"\n      후: "%s"' % (w[0], cut(o[1]), cut(w[1])))
                    elif o:
                        print('없어짐  %s (앞 문서 주소)\n      "%s"' % (o[0], cut(o[1])))
                    else:
                        print('생김  %s\n      "%s"' % (w[0], cut(w[1])))
            print('\n글자가 다른 곳 %d개 (글자만 견줌. 글자 모양과 표의 짜임은 보지 않음)' % n if n else '두 문서의 글자가 같습니다 (글자 모양과 표의 짜임은 보지 않음).')
            return
        if not (a.find and a.facts):
            from edit_hwpx import all_paras
            warn_dates(p.shown() for p in all_paras(doc))
            show_periods(p.shown() for p in all_paras(doc))
        if a.form:
            import form
            print('\n'.join(form.report(doc, a.width)[0]))
            return
        if a.find:
            if a.facts:
                import json
                keys = [H.squash(w) for w in a.find]
                hits, seen = {}, set()
                for t, r, c in doc.cells():
                    if any(k in H.squash(c.shown()) for k in keys):
                        hits['이름%d' % (len(hits) + 1)] = {'value': None, 'source': {'doc': a.doc, 'at': c.addr, 'quote': c.text().replace('\n', ' ').strip()}}
                    for p in c.paras:
                        seen.add(id(p))
                for sec in doc.sections:
                    for top in sec.paras:
                        for p in H.walk_paras(top):
                            if id(p) not in seen and any(k in H.squash(p.shown()) for k in keys):
                                hits['이름%d' % (len(hits) + 1)] = {'value': None, 'source': {'doc': a.doc, 'at': p.addr, 'quote': p.text().strip()}}
                print(json.dumps(hits, ensure_ascii=False, indent=1))
                return
            for word in a.find:
                find(doc, word, a.width)
            return
        if a.at:
            for addr in a.at:
                detail(doc.find(addr), 0 if a.width == 60 else a.width)
            return
        pics = sum(n.startswith('BinData/') for n in doc.files)
        print('구역 %d개, 그림 %d개' % (len(doc.sections), pics))
        forms = [(f[0], f[1]) for f in H.form_heads(doc)]
        if len(forms) >= 2:
            print('이 파일에 든 서식 %d개: %s' % (len(forms), ', '.join('%s(%s)' % f for f in forms)))
            print('  → 사용자 말에 어느 서식인지 없으면, 짐작하지 말고 먼저 묻는다 (keep 으로 그 서식만 남긴다).')
        if getattr(doc, 'tracked', False):
            print('수정 기록(변경 추적)이 남은 문서입니다. 지운 글자는 빼고, 넣은 글자는 넣어서 읽었습니다 (한글 화면의 최종본 기준). '
                  '이 문서를 고치려면 한글에서 변경 내용을 모두 적용하거나 취소한 뒤 저장한 파일이 필요합니다.')
        for sec in doc.sections:
            if a.section is not None and sec.index != a.section:
                continue
            print('\n== 구역 s%d (최상위 문단 %d개)' % (sec.index, len(sec.paras)))
            for p in sec.paras:
                para_line(p, a.width)
                if a.full:
                    for t in p.tables:
                        table_lines(t, a.width)
                    for b in p.boxes:
                        box_lines(b, a.width)
    except H.EditError as e:
        raise SystemExit(str(e))


if __name__ == '__main__':
    main()

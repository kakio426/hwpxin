#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""한글 문서를 밖으로 내보내기 전에 개인정보를 ● 로 가린다 (사람의 확인을 돕는 보조 도구).

사용법:
  python3 redact.py 문서.hwpx --check                       # 무엇이 있는지만 본다 (파일을 만들지 않음)
  python3 redact.py 문서.hwpx -o 가린문서.hwpx
  python3 redact.py 문서.hwpx -o 가린문서.hwpx --names 홍길동 김가람     # 이름은 알려 준 것만 가린다
  python3 redact.py 문서.hwpx -o 가린문서.hwpx --keep-last4            # 전화·계좌·카드 번호의 끝 네 자리는 남긴다
  python3 redact.py 문서.hwpx -o 가린문서.hwpx --skip 일반전화 --keep 031-000-0000   # 종류나 값을 골라 그대로 둔다
  python3 redact.py 문서.hwpx -o 가린문서.hwpx --strip-meta            # 지은이·마지막 저장한 사람·메모 작성자도 지운다

찾는 것 (모양으로 찾는다)
  주민등록번호·외국인등록번호(날짜와 성별 자리 확인), 휴대전화, 일반전화, 계좌번호(은행·계좌 같은 말 가까이의 숫자),
  전자우편, 여권번호, 운전면허번호, 생년월일(이름표 가까이의 날짜), 카드번호(검증 숫자 확인)
찾지 못하는 것
  이름과 주소는 모양으로 알 수 없다. 이름은 --names 로 알려 준 것만 가린다. 그림 속 글자는 보지 않는다.
가리는 법
  글자 수를 그대로 두고 ● 로 바꾼다 (900101-1●●●●●●). 글자 모양과 문단의 짜임은 그대로다.
  미리보기 글자를 새로 쓰고, 가리기 전 쪽이 찍힌 미리보기 그림은 뺀다. 원본은 고치지 않는다.
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hwpxlib as H

DOT = '●'
HPF = 'Contents/content.hpf'
HEADER = 'Contents/header.xml'
KINDS = ('주민등록번호', '외국인등록번호', '카드번호', '운전면허번호', '휴대전화', '일반전화', '계좌번호', '생년월일',
         '여권번호', '전자우편', '이름')

# 전각 숫자와 여러 가지 줄표를 보통 글자로 바꿔 놓고 찾는다 (글자 수는 그대로)
NORM = {ord(a): b for a, b in zip('０１２３４５６７８９', '0123456789')}
NORM.update({ord(c): '-' for c in '－–—‐‑−﹣'})
NORM.update({ord('＠'): '@', ord(' '): ' ', ord('　'): ' '})

RRN = re.compile(r'(?<!\d)(\d{2})(\d{2})(\d{2})\s*-?\s*([1-8])(\d{6})(?!\d)')
CARD = re.compile(r'(?<![\d-])(?:\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}|3[47]\d{2}[- ]?\d{6}[- ]?\d{5})(?![\d-])')
LICENSE = re.compile(r'(?<![\d-])(?:1[1-9]|2[0-8]|서울|부산|경기|강원|충북|충남|전북|전남|경북|경남|제주|대구|인천|광주|대전|울산)'
                     r'[- ]\d{2}[- ]\d{6}[- ]\d{2}(?![\d-])')
MOBILE = re.compile(r'(?<![\d-])01[016789](?:[-. ]\d{3,4}[-. ]\d{4}|\d{7,8})(?![\d-])')
LAND = re.compile(r'(?<![\d-])\(?0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50[2-8]|80)\)?[-. ] ?\d{3,4}[-.]\d{4}(?![\d-])')
ACCOUNT = re.compile(r'(?<![\d-])(?:\d{2,6}(?:-\d{1,7}){1,4}|\d{10,14})(?![\d-])')
ACCOUNT_WORD = re.compile(r'은행|농협|새마을금고|우체국|뱅크|수협|신협|계좌|입금|예금주|통장|스쿨뱅킹|(?<![A-Za-z])(?:NH|KB|IBK|CMS)(?![A-Za-z])')
# '우리'·'하나'처럼 흔한 말과 겹치는 은행 이름은 숫자 바로 앞에 붙어 있을 때만 은행으로 본다
BANK_SHORT = re.compile(r'(?:국민|신한|우리|하나|기업|카카오|토스|부산|대구|경남|광주|전북|제주|산업|씨티)\s*[:(]?\s*$')
BIRTH_WORD = re.compile(r'생\s*년\s*월\s*일|(?<![가-힣])생\s?일|출생')
BIRTH = re.compile(r'(?<!\d)(?:(?:19|20)\d{2}\s*[.\-/년]\s*\d{1,2}\s*[.\-/월]\s*\d{1,2}\s*[.일]?'
                   r'|\d{2}[.\-/]\d{1,2}[.\-/]\d{1,2}|(?:19|20)\d{6}|\d{6})(?!\d)')
PASSPORT = re.compile(r'(?<![A-Za-z0-9])([MSRODG])(?:\d{8}|\d{3}[A-Z]\d{4})(?![A-Za-z0-9])')
EMAIL = re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+')


def valid_date(yy, mm, dd):
    return 1 <= mm <= 12 and 1 <= dd <= (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[mm - 1]


def luhn(digits):
    total = 0
    for i, ch in enumerate(reversed(digits)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def bare(s):
    return re.sub(r'[\s\-.()/]', '', s.translate(NORM)).lower()


class Options:
    def __init__(self, names=(), keep_last4=False, skip=(), keep=()):
        self.names = [n.strip() for n in names if len(n.strip()) >= 2]
        self.keep_last4 = keep_last4
        self.skip = set(skip)
        self.keep = set(bare(k) for k in keep)
        self.name_res = [re.compile(r'\s*'.join(re.escape(c) for c in n)) for n in self.names]


def _digits(text, a, b):
    return [k for k in range(a, b) if text[k].isdigit()]


def _tail(positions, opts):
    return positions[:-4] if opts.keep_last4 and len(positions) > 4 else positions


def detect(text, opts, label=''):
    """글에서 가릴 곳을 찾는다. [(시작, 끝, 종류, 가릴 글자 위치들)]. label 은 옆 칸·머리 칸의 이름표 글자."""
    t = text.translate(NORM)
    found = []

    def near(pattern, a, b, before=25, after=10):
        return bool(pattern.search(label) or pattern.search(t[max(a - before, 0):a]) or pattern.search(t[b:b + after]))

    for m in RRN.finditer(t):
        if valid_date(int(m.group(1)), int(m.group(2)), int(m.group(3))):
            kind = '주민등록번호' if m.group(4) in '1234' else '외국인등록번호'
            found.append((m.start(), m.end(), kind, list(range(m.start(5), m.end(5)))))
    for m in CARD.finditer(t):
        d = _digits(t, m.start(), m.end())
        if luhn(''.join(t[k] for k in d)):
            found.append((m.start(), m.end(), '카드번호', _tail(d[4:], opts)))
    for m in LICENSE.finditer(t):
        d = _digits(t, m.start(), m.end())
        found.append((m.start(), m.end(), '운전면허번호', d[-8:]))
    for m in MOBILE.finditer(t):
        found.append((m.start(), m.end(), '휴대전화', _tail(_digits(t, m.start(), m.end())[3:], opts)))
    for m in LAND.finditer(t):
        d = _digits(t, m.start(), m.end())
        area = 2 if t[m.start():m.end()].lstrip('(').startswith('02') else (4 if t[m.start():m.end()].lstrip('(').startswith('050') else 3)
        found.append((m.start(), m.end(), '일반전화', _tail(d[area:], opts)))
    for m in ACCOUNT.finditer(t):
        d = _digits(t, m.start(), m.end())
        if 9 <= len(d) <= 16 and (near(ACCOUNT_WORD, m.start(), m.end()) or BANK_SHORT.search(t[:m.start()])):
            found.append((m.start(), m.end(), '계좌번호', _tail(d, opts)))
    for m in BIRTH.finditer(t):
        if not near(BIRTH_WORD, m.start(), m.end(), before=20, after=0):
            continue
        d = ''.join(t[k] for k in _digits(t, m.start(), m.end()))
        if len(d) in (6, 8) and not re.search(r'\D', m.group(0)) and not valid_date(0, int(d[-4:-2]), int(d[-2:])):
            continue
        found.append((m.start(), m.end(), '생년월일', _digits(t, m.start(), m.end())))
    low = (t + ' ' + label).lower()
    for m in PASSPORT.finditer(t):
        if m.group(1) == 'M' or '여권' in low or 'passport' in low:
            found.append((m.start(), m.end(), '여권번호', list(range(m.start() + 1, m.end()))))
    for m in EMAIL.finditer(t):
        at = t.index('@', m.start())
        found.append((m.start(), m.end(), '전자우편', list(range(m.start() + (1 if at - m.start() > 1 else 0), at))))
    for rx in opts.name_res:
        for m in rx.finditer(text):
            found.append((m.start(), m.end(), '이름', [k for k in range(m.start() + 1, m.end()) if not text[k].isspace()]))
    out, taken = [], []
    found.sort(key=lambda f: (KINDS.index(f[2]), f[0]))
    for a, b, kind, pos in found:
        if kind in opts.skip or bare(text[a:b]) in opts.keep or not pos:
            continue
        if any(a < y and x < b for x, y in taken):
            continue
        taken.append((a, b))
        out.append((a, b, kind, pos))
    out.sort()
    return out


def masked(text, hits):
    chars = list(text)
    for _, _, _, pos in hits:
        for k in pos:
            chars[k] = DOT
    return ''.join(chars)


def mask_plain(text, opts, label=''):
    """꾸밈 없는 글자열을 가린다. (가린 글, 찾은 것들)."""
    hits = detect(text, opts, label)
    return (masked(text, hits) if hits else text), hits


# ---------------------------------------------------------------- 문단의 글자 (런이 나뉘어도 이어서 본다)

TOKEN = re.compile(r'<[^>]+>|&(?:lt|gt|amp|quot|apos|#\d+|#x[0-9A-Fa-f]+);|.', re.S)
ENTITY = {'&lt;': '<', '&gt;': '>', '&amp;': '&', '&quot;': '"', '&apos;': "'"}


def slot_chars(inner):
    """<hp:t> 안쪽을 [(글자, 원문 시작, 원문 끝)] 으로. 줄바꿈·탭·고정폭 빈칸 요소는 한 글자로 세고 다른 요소는 건너뛴다."""
    out = []
    for m in TOKEN.finditer(inner):
        s = m.group(0)
        if s[0] == '<' and len(s) > 1:
            if s.startswith('<hp:lineBreak'):
                out.append(('\n', m.start(), m.end()))
            elif s.startswith('<hp:tab'):
                out.append(('\t', m.start(), m.end()))
            elif s.startswith('<hp:fwSpace') or s.startswith('<hp:nbSpace'):
                out.append((' ', m.start(), m.end()))
        elif s[0] == '&' and len(s) > 1:
            out.append((ENTITY.get(s, '?'), m.start(), m.end()))
        else:
            out.append((s, m.start(), m.end()))
    return out


def rewrite(inner, chars, positions):
    """inner 에서 positions(글자 순번)의 글자만 ● 로 바꾼다. 요소와 나머지 글자는 그대로 둔다."""
    for k in sorted(positions, reverse=True):
        ch, s, e = chars[k]
        if ch in '\n\t':
            continue
        inner = inner[:s] + DOT + inner[e:]
    return inner


def redact_para(p, opts, label=''):
    """문단 하나를 가린다. 찾은 것을 [(종류, 가린 모양, 원래 글자)] 로 돌려준다."""
    slots = p._slots()
    if not slots:
        return []
    per = [slot_chars(inner) for _, _, _, inner in slots]
    text = ''.join(c for chars in per for c, _, _ in chars)
    hits = detect(text, opts, label)
    if not hits:
        return []
    shown = masked(text, hits)
    want = set(k for _, _, _, pos in hits for k in pos)
    base = [0]
    for chars in per:
        base.append(base[-1] + len(chars))
    for i in range(len(slots) - 1, -1, -1):
        local = [k - base[i] for k in want if base[i] <= k < base[i + 1]]
        if not local:
            continue
        pi, s, e, inner = slots[i]
        part = p.parts[pi]
        p.parts[pi] = part[:s] + '<hp:t>' + rewrite(inner, per[i], local) + '</hp:t>' + part[e:]
    p._changed()
    return [(kind, shown[a:b], text[a:b]) for a, b, kind, _ in hits]


SLOT_ANY = re.compile(r'<hp:t>(.*?)</hp:t>', re.S)
PARAM = re.compile(r'(<hp:stringParam\b[^>]*>)([^<]*)(</hp:stringParam>)')
COMMENT = re.compile(r'(<hp:shapeComment>)([^<]*)(</hp:shapeComment>)')


def sweep(xml, opts, strip_meta):
    """문단 단위로 훑은 뒤에도 남는 곳(표 설명글, 하이퍼링크 주소, 그림 설명, 메모 작성자)을 XML 글자열에서 가린다."""
    found = []

    def slot(m):
        chars = slot_chars(m.group(1))
        text = ''.join(c for c, _, _ in chars)
        hits = detect(text, opts)
        if not hits:
            return m.group(0)
        shown = masked(text, hits)
        found.extend((kind, shown[a:b], text[a:b]) for a, b, kind, _ in hits)
        return '<hp:t>' + rewrite(m.group(1), chars, [k for _, _, _, pos in hits for k in pos]) + '</hp:t>'

    def plain(m):
        tag = m.group(1)
        if strip_meta and 'name="Author"' in tag and m.group(2):
            found.append(('메모 작성자', DOT * 3, ''))
            return tag + m.group(3)
        body = m.group(2)
        if strip_meta and 'name="Command"' in tag and body.startswith('MEMO/'):
            bits = body.split('/')
            if len(bits) > 5 and bits[5]:
                bits[5] = ''
                body = '/'.join(bits)
        new, hits = mask_plain(body, opts)
        found.extend((kind, new[a:b], body[a:b]) for a, b, kind, _ in hits)
        return tag + new + m.group(3)

    xml = SLOT_ANY.sub(slot, xml)
    xml = PARAM.sub(plain, xml)
    xml = COMMENT.sub(plain, xml)
    return xml, found


# ---------------------------------------------------------------- 문서 전체

def labels(doc):
    """표의 칸 안 문단마다 왼쪽 칸·바로 위 칸·맨 위 칸의 글자 (계좌·생년월일 같은 이름표가 옆 칸에 있는 서식 대비)."""
    out = {}
    for t, r, c in doc.cells():
        i = r.cells.index(c)
        near = [r.cells[i - 1]] if i else []
        ri = t.rows.index(r)
        for row in ([t.rows[ri - 1]] if ri else []) + ([t.rows[0]] if ri > 1 else []):
            near += [x for x in row.cells if x.col <= c.col < x.col + x.colspan]
        lab = ' '.join(x.text()[:30] for x in near).strip()
        for p in H.flatten(c.paras):
            out[id(p)] = lab
    return out


def place(p):
    """보고에 쓸 주소. 칸 안의 문단은 칸의 주소로 적는다 (read_hwpx.py 가 보여 주는 모양)."""
    return re.sub(r'(\.c\d+)\.p\d+$', r'\1', p.addr)


def redact(path, out=None, names=(), keep_last4=False, strip_meta=False, skip=(), keep=()):
    """문서를 가려 out 에 쓴다 (out 이 None 이면 찾기만 하고 쓰지 않는다). 보고 내용을 사전으로 돌려준다.
    가리는 일은 읽어 들인 사본에만 하므로 원본 파일은 어느 경우에도 바뀌지 않는다."""
    from edit_hwpx import all_paras
    opts = Options(names, keep_last4, skip, keep)
    if out and os.path.exists(out) and os.path.samefile(path, out):
        raise H.EditError('결과 파일이 원본과 같은 파일입니다. 원본은 덮어쓰지 않으니 다른 이름을 주세요.')
    doc = H.Document(path)
    lab = labels(doc)
    hits = []                                   # (주소, 종류, 가린 모양)
    secret = set()                              # 가리기 전의 값 (다시 확인할 때만 쓰고 밖으로 내보내지 않는다)
    for p in all_paras(doc):
        for kind, shown, raw in redact_para(p, opts, lab.get(id(p), '')):
            hits.append((place(p), kind, shown))
            secret.add(raw)
    hidden = []                                 # 문단 밖에서 가린 것
    # 문단으로 잡히지 않는 글자 (표 설명글, 하이퍼링크 주소, 메모 작성자)
    for i, sec in enumerate(doc.sections):
        xml, found = sweep(sec.xml(), opts, strip_meta)
        for kind, shown, raw in found:
            hidden.append(('본문의 숨은 글자(설명글·연결 주소·메모)', kind, shown))
            secret.add(raw)
        if found:
            doc.sections[i] = H.Section(sec.index, sec.name, xml)
    # 바탕쪽 등 본문 밖의 XML
    for name in list(doc.files):
        if re.match(r'Contents/(?!header\.xml$|content\.hpf$|section\d+\.xml$)[^/]+\.xml$', name):
            try:
                xml, found = sweep(doc.files[name].decode('utf-8'), opts, strip_meta)
            except UnicodeDecodeError:
                continue
            for kind, shown, raw in found:
                hidden.append((name, kind, shown))
                secret.add(raw)
            if found:
                doc.files[name] = xml.encode('utf-8')
    # 문서 정보 (제목·지은이 등)
    meta_note = ''
    if HPF in doc.files:
        hpf = doc.files[HPF].decode('utf-8')

        def meta(m):
            new, found = mask_plain(m.group(2), opts)
            for a, b, kind, _ in found:
                hidden.append(('문서 정보', kind, new[a:b]))
                secret.add(m.group(2)[a:b])
            return m.group(1) + new + m.group(3)

        hpf = re.sub(r'(<opf:title>)([^<]*)(</opf:title>)', meta, hpf)
        hpf = re.sub(r'(<opf:meta\b[^>]*>)([^<]*)(</opf:meta>)', meta, hpf)
        hpf = re.sub(r'<opf:item\b[^>]*\bhref="Preview/PrvImage\.png"[^>]*/>', '', hpf)
        doc.files[HPF] = hpf.encode('utf-8')
    if strip_meta and HEADER in doc.files:
        head = doc.files[HEADER].decode('utf-8')
        new = re.sub(r'(<hh:trackChangeAuthor\b[^>]*\bname=")[^"]*(")', lambda m: m.group(1) + DOT * 3 + m.group(2), head)
        if new != head:
            hidden.append(('문서 정보', '변경 내용 추적 작성자', DOT * 3))
            doc.files[HEADER] = new.encode('utf-8')
    had_preview = 'Preview/PrvImage.png' in doc.files
    pictures = sum(1 for n in doc.files if n.startswith('BinData/'))
    history = [n for n in doc.files if re.search(r'histor', n, re.I)]
    left = None
    if out:
        doc.save(out, clean_meta=strip_meta)
        left = remaining(out, opts, secret)
    return {'out': os.path.abspath(out) if out else None, 'hits': hits, 'hidden': hidden, 'preview_image': had_preview,
            'pictures': pictures, 'history': history, 'left': left, 'names': opts.names, 'strip_meta': strip_meta}


def remaining(path, opts, secret=()):
    """가린 문서를 다시 열어 남은 것을 센다: 같은 방법으로 문단을 다시 찾고, 가리기 전의 값이 꾸러미의
    어느 항목(본문, 미리보기 글자, 문서 정보 등)에든 글자로 남아 있는지 본다."""
    from edit_hwpx import all_paras
    check = Options(opts.names, opts.keep_last4, opts.skip, ())
    check.keep = opts.keep
    doc = H.Document(path)
    lab = labels(doc)
    n = 0
    for p in all_paras(doc):
        slots = p._slots()
        text = ''.join(c for _, _, _, inner in slots for c, _, _ in slot_chars(inner))
        n += len(detect(text, check, lab.get(id(p), '')))
    secret = [x for x in secret if x]
    for name, data in doc.files.items():
        if name.startswith('BinData/') or not secret:
            continue
        for enc in ('utf-8', 'utf-16-le'):
            text = re.sub(r'<[^>]+>', '', data.decode(enc, 'ignore'))
            n += sum(1 for x in secret if x in text)
    if 'Preview/PrvImage.png' in doc.files:
        n += 1
    return n


def report(r, check):
    """사람이 읽을 보고 글 (가린 모양만 적고 원래 값은 적지 않는다)."""
    lines = []
    every = r['hits'] + r['hidden']
    verb = '가릴 곳' if check else '가린 곳'
    if r['out']:
        lines.append('가린 문서를 만들었습니다: %s' % r['out'])
    if not every:
        lines.append('모양으로 찾을 수 있는 개인정보(주민등록번호, 전화번호, 계좌번호, 전자우편 등)는 나오지 않았습니다.')
    else:
        count = {}
        for _, kind, _ in every:
            count[kind] = count.get(kind, 0) + 1
        order = [k for k in KINDS if k in count] + [k for k in count if k not in KINDS]
        lines.append('%s %d건: %s' % (verb, len(every), ', '.join('%s %d건' % (k, count[k]) for k in order)))
        for where, kind, shown in every:
            lines.append('  %-22s %-8s %s' % (where, kind, shown.replace('\n', ' ').replace('\t', ' ')))
    if any(kind == '일반전화' for _, kind, _ in every):
        lines.append('  학교 대표 전화처럼 공개된 번호는 --keep 번호 로 남기거나 --skip 일반전화 로 이 종류를 건너뛸 수 있습니다.')
    if not check:
        done = ['미리보기 글자를 가린 글로 새로 썼습니다']
        if r['preview_image']:
            done.append('가리기 전 쪽이 찍힌 미리보기 그림을 뺐습니다')
        if r['strip_meta']:
            done.append('문서 정보의 제목·지은이·마지막 저장한 사람·날짜를 지웠습니다')
        lines.append('숨은 곳: ' + ', '.join(done) + '.')
        if not r['strip_meta']:
            lines.append('  지은이·마지막 저장한 사람 같은 문서 정보는 그대로입니다. 지우려면 --strip-meta 를 붙이세요.')
        if r['left'] is not None:
            lines.append('다시 열어 같은 방법으로 찾아본 결과: ' + ('남은 것이 없습니다.' if not r['left'] else '%d건이 남았습니다. 한글에서 직접 확인하세요.' % r['left']))
    lines.append('확인하지 못한 것:')
    if r['names']:
        lines.append('  - 이름은 알려 준 %d명만 찾았습니다. 다른 이름과 주소는 모양으로 알 수 없어 확인하지 않았습니다.' % len(r['names']))
    else:
        lines.append('  - 이름과 주소는 모양으로 알 수 없어 확인하지 않았습니다. 가릴 이름은 --names 로 알려 주세요.')
    if r['pictures']:
        lines.append('  - 그림 %d개 안의 글자(도장, 서명, 찍어 넣은 신분증·통장 사본 등)는 보지 않았습니다.' % r['pictures'])
    else:
        lines.append('  - 그림 안의 글자는 볼 수 없습니다 (이 문서에는 그림이 없습니다).')
    lines.append('  - 수식·차트·글맵시 안의 글자와, 띄어쓰기나 글자로 풀어 쓴 번호(공일공 등)는 찾지 못합니다.')
    if r['history']:
        lines.append('  - 문서 이력으로 보이는 항목이 들어 있습니다 (%s). 한글에서 이력을 지우고 다시 저장하세요.' % ', '.join(r['history'][:3]))
    lines.append('이 도구는 확인을 돕는 보조 도구입니다. 밖으로 내보내기 전에 사람이 문서를 열어 끝까지 읽고 확인해야 합니다.')
    if not check:
        lines.append('사용자에게 답할 때 가린 원래 값(번호·이름)을 다시 적지 않는다. "보호자 휴대전화 3건을 가렸습니다" 처럼 종류와 건수만 말한다.')
    if r['names'] and not check:
        lines.insert(0, '!! 이름 %d명을 가렸습니다: 사용자가 이름을 가려 달라고 했을 때만 --names 를 쓴다. '
                        '사용자가 말하지 않은 이름(학생 이름 등)까지 가렸으면 그 이름은 빼고 다시 만든다.\n' % len(r['names']))
    return '\n'.join(lines)


def main():
    H.setup_io()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('hwpx', metavar='문서.hwpx')
    ap.add_argument('-o', '--out', metavar='가린문서.hwpx')
    ap.add_argument('--check', action='store_true', help='무엇이 있는지만 알려 주고 파일을 만들지 않는다')
    ap.add_argument('--names', nargs='+', default=[], metavar='이름', help='가릴 이름 (두 글자 이상). 띄어 쓴 이름(홍 길 동)도 찾는다')
    ap.add_argument('--keep-last4', action='store_true', help='전화·계좌·카드 번호의 끝 네 자리는 남긴다')
    ap.add_argument('--strip-meta', action='store_true', help='문서 정보(제목·지은이·마지막 저장한 사람·날짜)와 메모·변경 추적의 작성자 이름을 지운다')
    ap.add_argument('--skip', nargs='+', default=[], metavar='종류', help='가리지 않을 종류: ' + ', '.join(KINDS))
    ap.add_argument('--keep', nargs='+', default=[], metavar='값', help='그대로 둘 값 (학교 대표 전화처럼 공개된 번호)')
    a = ap.parse_args()
    if not a.check and not a.out:
        raise SystemExit('결과 파일 이름을 -o 로 주거나, 찾기만 하려면 --check 를 붙이세요.')
    bad = [k for k in a.skip if k not in KINDS]
    if bad:
        raise SystemExit('--skip 에 쓸 수 없는 종류입니다: %s (쓸 수 있는 것: %s)' % (', '.join(bad), ', '.join(KINDS)))
    short = [n for n in a.names if len(n.strip()) < 2]
    if short:
        raise SystemExit('--names 의 이름은 두 글자 이상이어야 합니다: %s' % ', '.join(short))
    if a.hwpx.lower().endswith('.hwp'):
        import hwp2hwpx
        import hwp5
        try:
            a.hwpx = hwp2hwpx.ensure_hwpx(a.hwpx)
        except hwp5.HwpError as e:
            raise SystemExit(str(e))
    try:
        r = redact(a.hwpx, None if a.check else a.out, a.names, a.keep_last4, a.strip_meta, a.skip, a.keep)
    except H.EditError as e:
        raise SystemExit(str(e))
    except OSError as e:
        raise SystemExit('파일을 읽거나 쓰지 못했습니다: %s' % e)
    print(report(r, a.check))


if __name__ == '__main__':
    main()

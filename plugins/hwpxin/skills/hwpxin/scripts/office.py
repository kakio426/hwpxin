"""워드(.docx)와 파워포인트(.pptx) 문서의 글자를 읽는다. 읽기 전용.

주소는 p0, p1, ... (글자가 있는 문단을 순서대로 센 것) 하나뿐이다. 표의 칸도 문단으로 차례대로 나오고, 몇째 행·칸인지 cell 에 적는다.
"""
import re
import zipfile

from odt import OdtDoc, OdtPara, table_places


class OfficeError(Exception):
    pass


def _unesc(s):
    for a, b in (('&lt;', '<'), ('&gt;', '>'), ('&quot;', '"'), ('&apos;', "'"), ('&amp;', '&')):
        s = s.replace(a, b)
    return re.sub(r'&#(x?)([0-9A-Fa-f]+);', lambda m: chr(int(m.group(2), 16 if m.group(1) else 10)), s)


def _paras(xml, ns):
    out = []
    if ns == 'w':
        place = table_places(xml, 'w:tbl', 'w:tr', ['w:tc'], re.compile(r'\s*<w:tcPr\b[^>]*>(?:(?!</w:tcPr>).)*?<w:gridSpan\b[^>]*?w:val="(\d+)"', re.S))
    else:
        place = table_places(xml, 'a:tbl', 'a:tr', ['a:tc'])      # 파워포인트는 합쳐진 칸도 a:tc 로 남는다
    for m in re.finditer(r'<%s:p\b[^>]*?(?:/>|>(.*?)</%s:p>)' % (ns, ns), xml, re.S):
        inner = m.group(1) or ''
        inner = re.sub(r'<%s:tab\b[^>]*/>' % ns, ' ', inner)
        inner = re.sub(r'<%s:(?:br|cr)\b[^>]*/>' % ns, '\n', inner)
        text = ''.join(_unesc(t) for t in re.findall(r'<%s:t\b[^>]*>(.*?)</%s:t>' % (ns, ns), inner, re.S))
        if text.strip():
            out.append((text, place(m.start())))
    return out


class OfficeDoc(OdtDoc):
    def __init__(self, path):
        try:
            z = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError):
            raise OfficeError('파일이 손상되었거나 예전 형식(.doc, .ppt)입니다. .docx 나 .pptx 로 다시 저장해 주세요.')
        with z:
            names = z.namelist()
            texts, self.kind = [], ''
            if 'word/document.xml' in names:
                self.kind = '워드'
                texts = _paras(z.read('word/document.xml').decode('utf-8', 'replace'), 'w')
            else:
                slides = sorted((n for n in names if re.fullmatch(r'ppt/slides/slide\d+\.xml', n)),
                                key=lambda n: int(re.search(r'(\d+)\.xml', n).group(1)))
                if not slides:
                    raise OfficeError('워드(.docx)나 파워포인트(.pptx) 문서가 아닙니다.')
                self.kind = '파워포인트 %d장' % len(slides)
                for n in slides:
                    texts += _paras(z.read(n).decode('utf-8', 'replace'), 'a')
        self.paras = [OdtPara('p%d' % i, t, c) for i, (t, c) in enumerate(texts)]

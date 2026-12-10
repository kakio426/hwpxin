"""ODT 문서(업무관리시스템에서 내려받은 공문 본문)의 글자를 읽는다. 읽기 전용.

주소는 p0, p1, ... (글자가 있는 문단을 순서대로 센 것) 하나뿐이다.
"""
import re
import zipfile


class OdtPara:
    def __init__(self, addr, text):
        self.addr, self.plain = addr, text

    def text(self):
        return self.plain


class OdtDoc:
    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            xml = z.read('content.xml').decode('utf-8')
        body = xml[xml.find('<office:body'):]
        self.paras = []
        for m in re.finditer(r'<text:(p|h)\b[^>]*?(?:/>|>(.*?)</text:\1>)', body, re.S):
            inner = m.group(2) or ''
            inner = re.sub(r'<text:s\b[^>]*text:c="(\d+)"[^>]*/>', lambda s: ' ' * int(s.group(1)), inner)
            inner = re.sub(r'<text:(s|tab)\b[^>]*/>', ' ', inner)
            inner = re.sub(r'<text:line-break\s*/>', '\n', inner)
            t = re.sub(r'<[^>]+>', '', inner)
            for a, b in (('&lt;', '<'), ('&gt;', '>'), ('&quot;', '"'), ('&apos;', "'"), ('&amp;', '&')):
                t = t.replace(a, b)
            if t.strip():
                self.paras.append(OdtPara('p%d' % len(self.paras), t))

    def find(self, addr):
        m = re.fullmatch(r'p(\d+)', str(addr))
        if not m or int(m.group(1)) >= len(self.paras):
            raise ValueError('%s: 본문의 문단은 p0~p%d 입니다.' % (addr, len(self.paras) - 1))
        return self.paras[int(m.group(1))]

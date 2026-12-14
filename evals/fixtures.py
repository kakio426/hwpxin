# -*- coding: utf-8 -*-
"""시험용 가짜 공문 파일을 만든다. 모든 학교·사람·전화번호는 지어낸 것이다 (가람초등학교, 가온교육지원청).

- odt(path, lines): 업무관리시스템에서 내려받은 공문 본문처럼 문단만 든 .odt
- xlsx(path, sheet, rows): 칸 값과 수식만 든 가장 작은 .xlsx. 칸 값이 '=' 로 시작하면 수식
- hwpx(path, manuscript): 스킬의 newdoc.py 로 원고(JSON)를 한글 문서로
"""
import json
import os
import subprocess
import sys
import tempfile
import zipfile
from xml.sax.saxutils import escape

SKILL = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plugins', 'hwpxin', 'skills', 'hwpxin'))


def odt(path, lines):
    body = ''.join('<text:p>%s</text:p>' % escape(t) for t in lines)
    content = ('<?xml version="1.0" encoding="UTF-8"?>'
               '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
               'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2">'
               '<office:body><office:text>%s</office:text></office:body></office:document-content>' % body)
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr(zipfile.ZipInfo('mimetype'), 'application/vnd.oasis.opendocument.text')
        z.writestr('META-INF/manifest.xml', '<?xml version="1.0" encoding="UTF-8"?>'
                   '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.2">'
                   '<manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                   '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>')
        z.writestr('content.xml', content)


def _col(n):
    s = ''
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def xlsx(path, sheet, rows, rules=()):
    """rules: (칸 범위, 종류, 비교, 식1, 식2) 묶음. 예 ('B3:B8', 'list', None, '"가,나"', None), ('C3:C8', 'whole', 'lessThanOrEqual', 'B3', None)"""
    out = []
    for i, row in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(row):
            ref = '%s%d' % (_col(j), i)
            if v is None or v == '':
                cells.append('<c r="%s" s="0"/>' % ref)
            elif isinstance(v, str) and v.startswith('='):
                cells.append('<c r="%s"><f>%s</f><v>0</v></c>' % (ref, escape(v[1:])))
            elif isinstance(v, (int, float)):
                cells.append('<c r="%s"><v>%s</v></c>' % (ref, v))
            else:
                cells.append('<c r="%s" t="inlineStr"><is><t>%s</t></is></c>' % (ref, escape(v)))
        out.append('<row r="%d">%s</row>' % (i, ''.join(cells)))
    ns = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="%s/officeDocument" Target="xl/workbook.xml"/></Relationships>' % rel)
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="%s" xmlns:r="%s"><sheets>'
                   '<sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>' % (ns, rel, escape(sheet)))
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="%s/worksheet" Target="worksheets/sheet1.xml"/></Relationships>' % rel)
        dv = ''
        if rules:
            items = []
            for sq, typ, op, f1, f2 in rules:
                a = ' type="%s"' % typ + (' operator="%s"' % op if op else '') + ' allowBlank="1" showErrorMessage="1" sqref="%s"' % sq
                items.append('<dataValidation%s><formula1>%s</formula1>%s</dataValidation>' % (a, escape(f1), '<formula2>%s</formula2>' % escape(f2) if f2 else ''))
            dv = '<dataValidations count="%d">%s</dataValidations>' % (len(items), ''.join(items))
        z.writestr('xl/worksheets/sheet1.xml', '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="%s"><sheetData>%s</sheetData>%s</worksheet>' % (ns, ''.join(out), dv))


def hwpx(path, manuscript):
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, 'm.json')
        with open(src, 'w', encoding='utf-8') as f:
            json.dump(manuscript, f, ensure_ascii=False)
        r = subprocess.run([sys.executable, os.path.join(SKILL, 'scripts', 'newdoc.py'), src, '-o', path], capture_output=True, text=True)
        if r.returncode or not os.path.isfile(path):
            raise SystemExit('시험 문서를 만들지 못함: %s\n%s%s' % (path, r.stdout, r.stderr))

# -*- coding: utf-8 -*-
"""cases_inputs.py 가 쓰는 받은 파일(.hwp, PDF, 스캔 PDF, 사진, 워드)을 files_inputs/ 에 만든다. 모두 지어낸 학교·사람이다.

    CHROME=chrome-headless-shell경로 RHWP_RUNTIME=엔진폴더 python3 evals/make_inputs.py

macOS 의 sips, Chromium, 한글 엔진(rhwp)이 있어야 한다. 만든 파일은 저장소에 두므로 시험을 돌릴 때는 필요 없다.
명부.xls 는 Kordoc 저장소(MIT)의 tests/fixtures/xls/roster.xls 다 (지어낸 이름).
"""
import os
import subprocess
import tempfile
import zipfile

from fixtures import hwpx

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'files_inputs')
CSS = '<meta charset="utf-8"><style>body{font:15px/1.75 "Apple SD Gothic Neo";margin:40px 50px}table{border-collapse:collapse;width:100%}td,th{border:1px solid #000;padding:6px;text-align:center}h1{font-size:22px;text-align:center}</style>'
TO_HWP = ("import fs from 'node:fs';const R=process.env.RHWP_RUNTIME;const m=await import(R+'/rhwp.js');m.initSync({module:fs.readFileSync(R+'/rhwp_bg.wasm')});"
          "const d=new m.HwpDocument(new Uint8Array(fs.readFileSync(process.argv[1])));fs.writeFileSync(process.argv[2],d.exportHwp());")


def run(*a):
    r = subprocess.run(a, capture_output=True)
    if r.returncode:
        raise SystemExit('%s\n%s' % (a, (r.stdout + r.stderr).decode('utf-8', 'replace')[-800:]))


def o(n):
    return os.path.join(OUT, n)


def html(tmp, body):
    p = os.path.join(tmp, 'a.html')
    open(p, 'w', encoding='utf-8').write(CSS + body)
    return p


def pdf(name, body):
    with tempfile.TemporaryDirectory() as t:
        run(os.environ['CHROME'], '--no-sandbox', '--no-pdf-header-footer', '--print-to-pdf=' + o(name), 'file://' + html(t, body))


def photo(name, body, turn, size='900,1200'):      # 살짝 기울고 회색 바탕인 사진·스캔본
    with tempfile.TemporaryDirectory() as t:
        png = os.path.join(t, 'a.png')
        run(os.environ['CHROME'], '--no-sandbox', '--force-device-scale-factor=1.6', '--window-size=' + size, '--screenshot=' + png,
            'file://' + html(t, '<style>body{background:#f4f2ec}</style>' + body))
        jpg = os.path.join(t, 'a.jpg')
        run('sips', '-r', str(turn), '--padColor', 'F4F2EC', '-s', 'format', 'jpeg', '-s', 'formatOptions', '60', png, '--out', jpg)
        run('sips', '-s', 'format', 'pdf' if name.endswith('.pdf') else 'jpeg', jpg, '--out', o(name))


def hwp(name, manuscript):
    with tempfile.TemporaryDirectory() as t:
        x = os.path.join(t, 'a.hwpx')
        hwpx(x, manuscript)
        run('node', '--input-type=module', '-e', TO_HWP, x, o(name))


def docx(name, body):                              # 글은 문단, 목록은 표 (행의 목록)
    p = lambda t: '<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % t
    xml = ''.join(p(x) if isinstance(x, str) else '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/></w:tblPr>%s</w:tbl>' % ''.join(
        '<w:tr>%s</w:tr>' % ''.join('<w:tc><w:tcPr><w:tcW w:w="4500" w:type="dxa"/></w:tcPr>%s</w:tc>' % p(c) for c in r) for r in x) for x in body)
    with zipfile.ZipFile(o(name), 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr('word/document.xml', '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>%s</w:body></w:document>' % xml)


def letter(title, lines):
    return '<p>가온교육지원청</p><p>수신&nbsp; 관내 초등학교장<br>(경유)<br>제목&nbsp; %s</p><hr>%s<h1>가온교육지원청교육장</h1>' % (title, ''.join('<p>%s</p>' % x for x in lines))


CONFIRM = {'text': '위와 같이 신청합니다.', 'date': '2027.   .   .', 'from': '학교장', 'to': '가온교육지원청교육장 귀하'}


def main():
    os.makedirs(OUT, exist_ok=True)
    hwp('독서캠프_신청서.hwp', {'preset': '신청서', 'title': '2027 겨울 독서 캠프 참가 신청서', 'body': [
        {'table': {'rows': [['학교명', ''], ['담당 교사', ''], ['연락처', ''], ['참가 학년', ''], ['참가 인원', '(      )명'], ['희망 날짜', '']]}}, {'confirm': CONFIRM}]})
    pdf('공문_찾아가는_천문대.pdf', letter('2027 찾아가는 천문대 운영 학교 모집', [
        '1. 우리 교육지원청에서는 이동식 천체투영관을 활용한 「찾아가는 천문대」를 운영합니다.',
        '2. 희망하는 학교는 붙임 신청서를 작성하여 기한 내에 제출하여 주시기 바랍니다.',
        '&nbsp;&nbsp;가. 운영 기간: 2027. 3. 8.(월) ~ 2027. 3. 19.(금)', '&nbsp;&nbsp;나. 신청 기한: 2027. 1. 20.(수) 17:00까지',
        '&nbsp;&nbsp;다. 제출 방법: 업무관리시스템 공문 회신',
        '&nbsp;&nbsp;라. 운영 시간표</p><table><tr><th>부</th><th>시간</th><th>최대 인원</th></tr><tr><td>1부</td><td>09:30~10:10</td><td>30명</td></tr><tr><td>2부</td><td>10:30~11:10</td><td>30명</td></tr><tr><td>3부</td><td>11:20~12:00</td><td>25명</td></tr></table><p>',
        '붙임&nbsp; 신청서 1부.&nbsp; 끝.']))
    hwp('붙임_천문대_신청서.hwp', {'preset': '신청서', 'title': '2027 찾아가는 천문대 신청서', 'body': [
        {'table': {'rows': [['학교명', ''], ['담당 교사', ''], ['학년·학급', ''], ['참가 인원', ''], ['희망 날짜', ''], ['희망 부', '□ 1부   □ 2부   □ 3부']]}}, {'confirm': CONFIRM}]})
    photo('스캔_공문.pdf', letter('2027 학교 텃밭 가꾸기 지원 신청 안내', [
        '1. 2027 학교 텃밭 가꾸기 지원 사업을 안내하오니 희망하는 학교는 신청하여 주시기 바랍니다.',
        '&nbsp;&nbsp;가. 신청 기한: 2027. 1. 27.(수)까지', '&nbsp;&nbsp;나. 지원 금액: 학교당 최대 450,000원',
        '&nbsp;&nbsp;다. 제출처: 교육과정지원과 담당 장학사', '&nbsp;&nbsp;라. 유의 사항: 텃밭 면적은 제곱미터(㎡)로 적을 것', '붙임&nbsp; 신청서 1부.&nbsp; 끝.']), 1)
    rows = [('1', '송다인', '5', '1', '플루트'), ('2', '한지우', '5', '3', '바이올린'), ('3', '문채원', '6', '2', '첼로'), ('4', '배준서', '6', '1', '클라리넷'), ('5', '윤하린', '4', '2', '바이올린')]
    photo('명단_사진.jpg', '<h1>오케스트라 단원 명단</h1><table><tr><th>번호</th><th>이름</th><th>학년</th><th>반</th><th>악기</th></tr>%s</table>' % ''.join(
        '<tr>%s</tr>' % ''.join('<td>%s</td>' % c for c in r) for r in rows), 2, '800,560')
    docx('행사_기획안.docx', ['봄 과학 한마당 기획안 (초안)', '때: 2027년 4월 16일 금요일 오전 9시 30분부터 12시까지', '곳: 가람초등학교 강당과 과학실',
                         '참여: 4~6학년 186명, 학부모 자원봉사 12명', [['부스', '맡은 사람', '도우미'], ['공기 대포', '정다운', ''], ['자석 낚시', '오세진', '학부모 4명'], ['무지개 탑', '이나래', '']],
                         '예산: 재료비 372,000원, 간식비 99,000원'])
    pdf('전담시간표.pdf', '<h1>2027학년도 1학기 과학실 사용 시간표</h1><table><tr><th rowspan=2>교시</th><th colspan=2>오전반 교사</th><th colspan=2>요일별 학급</th></tr><tr><th>담당</th><th>준비물</th><th>월</th><th>수</th></tr>'
        '<tr><td>1교시</td><td rowspan=2>강보라</td><td>현미경</td><td>5-1</td><td>6-2</td></tr><tr><td>2교시</td><td>전지</td><td>5-2</td><td></td></tr><tr><td>3교시</td><td rowspan=2>문태양</td><td></td><td>4-3</td><td>6-1</td></tr><tr><td>4교시</td><td>비커</td><td></td><td>4-1</td></tr></table>')
    hwp('2026_알뜰시장_계획서.hwp', {'preset': '계획서', 'title': '2026학년도 알뜰 시장 운영 계획', 'body': [
        {'h1': '운영 개요'}, {'h2': '일시: 2026. 5. 15.(금) 10:00~12:00'}, {'h2': '장소: 운동장'}, {'h2': '대상: 전교생 402명'},
        {'h1': '운영 방법'}, {'h2': '학년별로 물건을 모아 2026. 5. 13.(수)까지 강당에 낸다.'}, {'h2': '수익금은 모두 기부한다.'},
        {'h1': '예산'}, {'table': {'head': ['항목', '금액(원)'], 'rows': [['현수막', '60,000'], ['간식', '120,000'], ['합계', '180,000']]}}]})


if __name__ == '__main__':
    main()

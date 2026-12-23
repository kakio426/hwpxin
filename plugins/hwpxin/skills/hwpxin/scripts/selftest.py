#!/usr/bin/env python3
"""스킬이 이 컴퓨터에서 제대로 도는지 확인한다. 예시 견본으로 만들기 → 사람 수정 흉내 → 되받기 → 전파까지 돌려 본다.

사용법: python3 selftest.py        (임시 폴더에서 돌고 끝나면 지운다. 모두 통과하면 종료 코드 0)
"""
import json
import re
import struct
import zlib
import collections
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hwpxlib as H
import facts as F
from edit_hwpx import all_paras

SAMPLE = H.bundled(os.path.join(os.path.dirname(HERE), 'examples', 'sample.hwpx'))
fails = []


def run(*args, ok=(0,)):
    r = subprocess.run([sys.executable, '-B'] + list(args), capture_output=True, text=True, encoding='utf-8')
    if r.returncode not in ok:
        fails.append('명령 실패 (%d): %s\n%s' % (r.returncode, ' '.join(os.path.basename(a) for a in args[:3]), (r.stdout + r.stderr)[-600:]))
    return r.stdout + r.stderr


def expect(cond, what):
    print(('  통과  ' if cond else '  실패  ') + what)
    if not cond:
        fails.append(what)


def texts(path):
    return [p.text() for p in all_paras(H.Document(path))]


def dump(path, obj):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    H.setup_io()
    tmp = tempfile.mkdtemp(prefix='hwpxin-test-')
    try:
        print('1. 무변경 왕복')
        doc = H.Document(SAMPLE)
        expect(all(s.xml() == doc.files[s.name].decode('utf-8') for s in doc.sections), '읽었다가 그대로 쓰면 원본과 같다')

        print('2. 표기 변환과 역변환')
        expect(F.format_value('2027-04-21', 'dateday') == '2027. 4. 21.(수)', '날짜와 요일')
        expect(F.format_value(113560, 'money') == '금113,560원(금일십일만삼천오백육십원)', '금액 한글 표기')
        expect(F.unformat('2027. 4. 23.(금)', 'dateday', '2027-04-21')[0] == '2027-04-23', '날짜 되읽기')
        expect(F.unformat('2027. 4. 23.(목)', 'dateday', '2027-04-21')[1] is not None, '틀린 요일을 알아챈다')
        expect(F.format_value('2027-05-14', 'longdayfull') == '2027년 5월 14일(금요일)' and F.format_value('2027-05-14', 'kmd') == '5월 14일(금)', '긴 날짜 형식')
        expect(F.unformat('2027년 5월 21일(금요일)', 'longdayfull', '2027-05-14')[0] == '2027-05-21', '긴 날짜 되읽기')
        expect(F.Facts({'환불액': None}, {}).resolve('{{환불액|won}}') == '○○원' and F.format_value(2026, 'plain') == '2026', '빈 금액에 단위가 남고, 연도는 쉼표 없이')

        print('2-1. 이름표 주소와 개수 맞추기')
        dump(os.path.join(tmp, 'f.json'), {'ops': [
            {'op': 'fill', 'from': 'p3', 'to': 'p4', 'items': ['첫째', '둘째', '셋째', '넷째']},
            {'op': 'fill', 'from': 'p7', 'to': 'p10', 'items': [{'3': '일시', '4': ': 내일'}]},
            {'op': 'fill', 'from': 'p16.t0.r1', 'to': 'p16.t0.r3', 'rows': [[str(i), '가', '나', '다'] for i in range(1, 6)]},
            {'op': 'set', 'near': '기간', 'side': 'below', 'text': '이름표로 찾음'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'f.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'f.hwpx'))
        ft = texts(os.path.join(tmp, 'f.hwpx'))
        order = [t.strip()[-2:] for t in ft if t.strip().endswith(('첫째', '둘째', '셋째', '넷째'))]
        expect(order == ['첫째', '둘째', '셋째', '넷째'], '문단 네 개가 순서대로 들어간다')
        expect(sum('일시: 내일' in t for t in ft) == 1 and not any('예산' in t for t in ft), '남는 문단은 지워진다')
        fdoc = H.Document(os.path.join(tmp, 'f.hwpx'))
        grade = next(t for t, r, c in fdoc.cells() if c.text() == '학년')
        expect(len(grade.rows) == 6, '표의 행이 목록 개수에 맞춰진다')
        expect('이름표로 찾음' in ft, '이름표 아래 칸을 찾아 채운다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', os.path.join(tmp, 'f.hwpx')), '구조 검수 통과')

        print('2-2. 구역 설정과 쪽 번호 보존')
        dump(os.path.join(tmp, 'g.json'), {'ops': [{'op': 'delete', 'from': 'p0', 'to': 'p6'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'g.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'g.hwpx'))
        gx = H.Document(os.path.join(tmp, 'g.hwpx')).sections[0].paras[0].xml()
        expect('<hp:secPr' in gx and '<hp:pageNum' in gx, '첫 문단을 지워도 용지 설정과 쪽 번호가 남는다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', os.path.join(tmp, 'g.hwpx')), '구조 검수 통과')

        d3 = H.Document(SAMPLE)
        d3.sections[0].xml()                       # 고치기 전에 한 번 내보낸 적이 있어도
        d3.find('p0').deleted = True
        expect(d3.sections[0].xml().count('<hp:secPr') == 1, '먼저 내보낸 뒤에 첫 문단을 지워도 구역 설정이 하나 남는다')

        print('3. 업무 폴더 만들기와 결과물 생성')
        job = os.path.join(tmp, 'job')
        run(os.path.join(HERE, 'task.py'), 'init', '--inbound', SAMPLE, '--dir', job)
        dump(os.path.join(job, 'facts.json'), {'facts': {
            '행사명': {'value': '2027학년도 독서 주간', 'source': 'user'},
            '원래일시': {'value': '2027-04-21', 'source': {'at': 'p7', 'quote': '2027.4.21.(수)'}},      # 빈칸이 달라도 맞는 것으로 본다
            '기간': {'value': ['2027-09-13', '2027-09-17'], 'source': 'user'},
            '시작': {'value': '09:00', 'source': 'user'}, '예산': {'value': 850000, 'source': 'user'},
            '장소': {'value': None, 'source': 'user'}, '연락처': {'value': None, 'source': 'user'}}})
        dump(os.path.join(job, 'ops', '계획.json'), {'source': 'inbound:0', 'ops': [
            {'op': 'set', 'at': 'p0.t0.r1.c0', 'text': '{{행사명}} 운영 계획'},
            {'op': 'set', 'at': 'p7', 'runs': {'3': '기간', '4': ': {{기간|dateday}}'}},
            {'op': 'set', 'at': 'p8', 'runs': {'3': '장소', '4': ': {{장소}}'}},
            {'op': 'set', 'at': 'p9', 'runs': {'3': '문의', '4': ': {{연락처}}'}},
            {'op': 'set', 'at': 'p10', 'runs': {'3': '예산', '4': ': {{예산|money}}'}},
            {'op': 'clone', 'at': 'p16.t0.r2', 'cells': ['5', '독서 토론', '도서관', '토론 도서']}]})
        dump(os.path.join(job, 'ops', '안내.json'), {'source': 'inbound:0', 'ops': [
            {'op': 'delete', 'from': 'p2', 'to': 'p6'},
            {'op': 'set', 'at': 'p7', 'runs': {'3': '기간', '4': ': {{기간|dateday}} {{시작|time}}부터'}},
            {'op': 'set', 'at': 'p8', 'runs': {'3': '장소', '4': ': {{장소}}'}},
            {'op': 'delete', 'from': 'p9', 'to': 'p18'}]})
        with open(os.path.join(job, 'text', '메시지.txt'), 'w', encoding='utf-8') as f:
            f.write('{{행사명}}: {{기간|md}}, 장소 {{장소}}, 예산 {{예산|won}}\n')
        out = run(os.path.join(HERE, 'task.py'), 'check', job)
        expect('출처 대조 통과 1건, 문제 0건' in out, '출처 대조가 인용문을 확인한다')
        out = run(os.path.join(HERE, 'task.py'), 'build', job)
        plan, note = os.path.join(job, 'out', '계획.hwpx'), os.path.join(job, 'out', '안내.hwpx')
        expect(os.path.exists(plan) and os.path.exists(note), '한글 결과물 두 개가 생긴다')
        expect('fill_by_hand' not in out and '"연락처"' in out.split('"unfilled"')[1].split(']')[0], '연락처도 다른 값처럼 빈칸 목록에 나온다')
        expect(any('2027. 9. 13.(월) ~ 2027. 9. 17.(금)' in t for t in texts(plan)), '기간이 표기 규칙대로 들어간다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', plan), '결과 파일의 구조 검수 통과')
        doc = H.Document(plan)
        expect(len(doc.find('p16.t0').rows) == 5, '표의 행이 하나 늘었다')

        print('4. 한글에서 고친 것을 흉내 낸 뒤 되받기')
        dump(os.path.join(tmp, 'h.json'), {'ops': [
            {'op': 'set', 'at': 'p7', 'runs': {'4': ': 2027. 9. 14.(화) ~ 2027. 9. 18.(금)'}},
            {'op': 'set', 'at': 'p8', 'runs': {'4': ': 본교 도서관'}},
            {'op': 'set', 'at': 'p10', 'runs': {'4': ': 금900,000원(금팔십오만원)'}},
            {'op': 'set', 'at': 'p9', 'runs': {'4': ': 010-0000-0000'}},
            {'op': 'clone', 'at': 'p3', 'text': '손으로 추가한 항목'},
            {'op': 'delete', 'at': 'p12'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'h.json'), '--source', plan, '-o', os.path.join(tmp, 'e.hwpx'), '--keep-meta')
        shutil.copyfile(os.path.join(tmp, 'e.hwpx'), plan)
        out = run(os.path.join(HERE, 'task.py'), 'build', job, ok=(1,))
        expect('고쳐진 파일' in out, '고친 파일은 다시 만들기를 막는다')
        out = run(os.path.join(HERE, 'task.py'), 'sync', job)
        expect('기간:' in out and '장소:' in out and '예산:' in out, '바뀐 값 세 개를 찾는다')
        expect('토요일' in out, '사람이 틀리게 적은 요일을 알린다')
        expect('손으로 추가한 항목' in out, '손으로 추가한 문단을 알린다')
        with open(os.path.join(job, 'facts.json'), encoding='utf-8') as f:
            expect(json.load(f)['facts']['예산']['value'] == 850000, '미리보기는 아무것도 바꾸지 않는다')
        out = run(os.path.join(HERE, 'task.py'), 'sync', job, '--apply', ok=(1,))
        expect('어느 쪽이 맞는지' in out, '날짜와 요일이 안 맞으면 반영하지 않고 묻게 한다')
        run(os.path.join(HERE, 'task.py'), 'sync', job, '--apply', '--trust-date')
        out = run(os.path.join(HERE, 'task.py'), 'build', job, ok=(1,))
        expect('고친 내용이 들어 있는 파일' in out, '되받은 뒤에도 사람이 고친 파일은 다시 만들기를 막는다')
        with open(os.path.join(job, 'facts.json'), encoding='utf-8') as f:
            fx = json.load(f)['facts']
        expect(fx['예산']['value'] == 900000 and fx['기간']['value'] == ['2027-09-14', '2027-09-18'] and fx['장소']['value'] == '본교 도서관',
               '사실 파일에 되받는다')
        expect(fx['연락처'].get('value') == '010-0000-0000', '한글에서 채운 연락처도 사실 파일에 되받는다')

        print('5. 다른 결과물로 전파')
        t_note, t_plan = texts(note), texts(plan)
        expect(any('2027. 9. 14.(화) ~ 2027. 9. 18.(토) 09:00부터' in t for t in t_note), '다른 한글 결과물의 날짜가 바뀌고 빈칸이 유지된다')
        expect(any('본교 도서관' in t for t in t_note), '다른 한글 결과물의 빈칸이 채워진다')
        expect(any('금900,000원(금구십만원)' in t for t in t_plan), '고친 문서의 틀린 한글 금액이 바로잡힌다')
        expect(any('손으로 추가한 항목' in t for t in t_plan), '손으로 고친 내용은 남는다')
        expect(any('010-0000-0000' in t for t in t_plan), '직접 채운 연락처는 그대로 둔다')
        with open(os.path.join(job, 'out', '메시지.txt'), encoding='utf-8') as f:
            expect('9. 14.(화) ~ 9. 18.(토), 장소 본교 도서관, 예산 900,000원' in f.read(), '글 결과물이 다시 만들어진다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', plan), '전파 뒤에도 구조 검수 통과')
        out = run(os.path.join(HERE, 'task.py'), 'sync', job)
        expect('없음' in out.split('되받을 것)')[1][:20], '다시 점검하면 바뀐 것이 없다')

        print('6. 사실 파일만 고쳤을 때')
        with open(os.path.join(job, 'facts.json'), encoding='utf-8') as f:
            data = json.load(f)
        data['facts']['시작']['value'] = '10:30'
        dump(os.path.join(job, 'facts.json'), data)
        run(os.path.join(HERE, 'task.py'), 'sync', job, '--apply')
        expect(any('10:30부터' in t for t in texts(note)), '사실 파일의 값이 한글 결과물에 들어간다')
        expect(any('손으로 추가한 항목' in t for t in texts(plan)), '그때도 손으로 고친 내용은 남는다')

        print('7. 충돌')
        with open(os.path.join(job, 'facts.json'), encoding='utf-8') as f:
            data = json.load(f)
        data['facts']['예산']['value'] = 700000
        dump(os.path.join(job, 'facts.json'), data)
        dump(os.path.join(tmp, 'h2.json'), {'ops': [{'op': 'set', 'at': 'p11', 'runs': {'4': ': 금650,000원(금육십오만원)'}}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'h2.json'), '--source', plan, '-o', os.path.join(tmp, 'e2.hwpx'), '--keep-meta')
        shutil.copyfile(os.path.join(tmp, 'e2.hwpx'), plan)
        out = run(os.path.join(HERE, 'task.py'), 'sync', job, '--apply', ok=(1,))
        expect('충돌' in out, '문서와 사실 파일이 다르게 바뀌면 충돌로 멈춘다')
        run(os.path.join(HERE, 'task.py'), 'sync', job, '--apply', '--prefer', 'facts')
        expect(any('금700,000원(금칠십만원)' in t for t in texts(plan)), '--prefer facts 로 사실 파일 값을 따른다')
        print('8. 서식 살피기, 체크 표시, 합계')
        import form
        dump(os.path.join(tmp, 'g.json'), {'ops': [
            {'op': 'set', 'at': 'p16.t0.r0', 'cells': ['구분', '인원', '성별', '비고']},
            {'op': 'set', 'at': 'p16.t0.r1', 'cells': ['저학년', '120', '□남  □여', '']},
            {'op': 'set', 'at': 'p16.t0.r2', 'cells': ['고학년', '150', '', '년  월  일']},
            {'op': 'set', 'at': 'p16.t0.r3', 'cells': ['합계', '280', '', '']}]})
        g = os.path.join(tmp, 'g.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'g.json'), '--source', SAMPLE, '-o', g)
        gd = H.Document(g)
        found = form.scan(gd)
        expect(any(b['at'] == 'p16.t0.r2.c3' and b['kind'] == '틀만 있음' for b in found['blanks']), '틀만 있는 칸(년 월 일)을 채울 칸으로 본다')
        expect(any(b['at'] == 'p16.t0.r1.c3' and b['left'] and b['up'] == '비고' for b in found['blanks']), '빈 칸에 왼쪽·위의 이름표를 붙인다')
        expect([c['options'] for c in found['checks']] == [[('남', False), ('여', False)]], '체크 표시의 선택지를 읽는다')
        bad = form.sums(gd)
        expect(len(bad) == 1 and bad[0]['sum'] == '270' and bad[0]['written'] == '280', '틀린 합계를 알아챈다')
        dump(os.path.join(tmp, 'g2.json'), {'ops': [{'op': 'check', 'near': '성별', 'side': 'below', 'choose': '여'},
                                                   {'op': 'set', 'at': 'p16.t0.r3.c1', 'text': '270'}]})
        g2 = os.path.join(tmp, 'g2.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'g2.json'), '--source', g, '-o', g2)
        gd2 = H.Document(g2)
        expect(gd2.find('p16.t0.r1.c2').text().replace(' ', '') == '□남■여', 'check 명령이 고른 선택지에만 표시한다')
        expect(form.sums(gd2) == [], '맞는 합계는 지적하지 않는다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), g2, '--form')
        expect('✔여' in out and '채울 칸' in out, 'read_hwpx.py --form 이 목록을 낸다')
        dump(os.path.join(tmp, 'g3.json'), {'ops': [{'op': 'set', 'at': 'p16.t0.r3.c1', 'text': '제출 기한: 2027. 1. 8.(목)까지'}]})
        g3 = os.path.join(tmp, 'g3.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'g3.json'), '--source', g, '-o', g3)
        out = run(os.path.join(HERE, 'read_hwpx.py'), g3, '--full')
        expect(out.startswith('!! 사용자에게 꼭 알릴 것') and '이 날은 금요일' in out, 'read_hwpx.py 가 받은 문서의 틀린 요일을 맨 위에 알린다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), g2, '--form')
        expect('꼭 알릴 것' not in out, '요일이 맞거나 없으면 알리지 않는다')
        import newdoc
        def sum_case(name, head, rows):
            path = os.path.join(tmp, name + '.hwpx')
            newdoc.build({'preset': '계획서', 'title': name, 'body': [{'table': {'head': head, 'rows': rows}}]}, path)
            return [(p['written'], p['sum']) for p in form.sums(H.Document(path))]
        sub = [['가', '10'], ['나', '20'], ['소계', '30'], ['다', '5'], ['라', '7'], ['소계', '12']]
        expect(sum_case('sub_ok', ['구분', '금액'], sub + [['합계', '42']]) == [], '소계가 섞여도 맞는 합계는 지적하지 않는다')
        expect(sum_case('sub_bad', ['구분', '금액'], sub + [['합계', '84']]) == [('84', '42')], '소계를 두 번 더한 합계를 알아챈다')
        sub[5][1] = '13'
        expect(sum_case('sub_badsub', ['구분', '금액'], sub + [['합계', '42']]) == [('13', '12')], '두 번째 소계는 앞 소계 다음 줄부터 더한다')
        expect(sum_case('cum', ['월', '금액', '누계'], [['3월', '10', '10'], ['4월', '20', '30'], ['5월', '30', '60'], ['합계', '60', '60']]) == [],
               '누계 열의 합계는 더해 보지 않는다')

        print('9. 열지 못하는 파일의 안내')
        cases = {'old.hwpx': (b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'x' * 64, 'hwp2hwpx'),
                 'fake.hwpx': (b'not a document', 'HWPX 문서가 아닙니다'),
                 'empty.hwpx': (b'', '빈 파일'),
                 'photo.jpg': (b'\xff\xd8\xff\xe0' + b'x' * 64, '사진·그림 파일'),
                 'pdf.hwpx': (b'%PDF-1.7', 'PDF')}
        for name, (data, word) in cases.items():
            with open(os.path.join(tmp, name), 'wb') as f:
                f.write(data)
            out = run(os.path.join(HERE, 'read_hwpx.py'), os.path.join(tmp, name), ok=(1, 2))
            expect(word in out and 'Traceback' not in out, '%s → "%s" 안내' % (name, word))

        import zipfile
        from odt import OdtDoc
        from office import OfficeDoc
        wp = lambda t: '<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % t
        wc = lambda t, n=0: '<w:tc><w:tcPr>%s</w:tcPr>%s</w:tc>' % ('<w:gridSpan w:val="%d"/>' % n if n else '', wp(t))
        word_doc, odt_doc = os.path.join(tmp, '표.docx'), os.path.join(tmp, '표.odt')
        with zipfile.ZipFile(word_doc, 'w') as z:
            z.writestr('word/document.xml', '<w:body>%s<w:tbl><w:tblPr/><w:tr>%s%s</w:tr><w:tr>%s%s%s</w:tr></w:tbl>%s</w:body>' % (
                wp('앞'), wc('넓은', 2), wc('끝'), wc('가'), wc(''), wc('다'), wp('뒤')))
        expect([(p.addr, p.plain, p.cell) for p in OfficeDoc(word_doc).paras] == [
            ('p0', '앞', ''), ('p1', '넓은', '표1 1행 1칸'), ('p2', '끝', '표1 1행 3칸'), ('p3', '가', '표1 2행 1칸'), ('p4', '다', '표1 2행 3칸'), ('p5', '뒤', '')],
            '워드 표의 글에 몇째 행·칸인지 붙고 주소는 그대로다')
        oc = lambda t: '<table:table-cell><text:p>%s</text:p></table:table-cell>' % t
        with zipfile.ZipFile(odt_doc, 'w') as z:
            z.writestr('content.xml', '<office:body><text:p>앞</text:p><table:table table:name="a"><table:table-column/><table:table-row>%s<table:covered-table-cell/>%s</table:table-row>'
                       '</table:table><text:p>뒤</text:p></office:body>' % (oc('가'), oc('다')))
        expect([(p.plain, p.cell) for p in OdtDoc(odt_doc).paras] == [('앞', ''), ('가', '표1 1행 1칸'), ('다', '표1 1행 3칸'), ('뒤', '')], '공문 본문(.odt) 표도 같다')

        print('9-2. PDF 읽기와 예전 한글 파일(.hwp)')
        import zlib
        import pdf as P
        import hwp5
        words = '제출 기한: 2027. 4. 21.(수)까지'
        cmap = 'begincodespacerange <0000> <FFFF> endcodespacerange %d beginbfchar %s endbfchar' % (
            len(words), ' '.join('<%04X> <%04X>' % (i + 1, ord(c)) for i, c in enumerate(words)))
        content = zlib.compress(('BT /F1 12 Tf 72 700 Td <%s> Tj ET' % ''.join('%04X' % (i + 1) for i in range(len(words)))).encode())
        objs = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
                b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
                b'<< /Length %d /Filter /FlateDecode >>\nstream\n' % len(content) + content + b'\nendstream',
                b'<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /DescendantFonts [6 0 R] /ToUnicode 7 0 R >>',
                b'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /X /DW 1000 >>',
                b'<< /Length %d >>\nstream\n' % len(cmap.encode()) + cmap.encode() + b'\nendstream']
        body = b'%PDF-1.5\n' + b''.join(b'%d 0 obj\n' % (i + 1) + o + b'\nendobj\n' for i, o in enumerate(objs))
        body += b'trailer\n<< /Root 1 0 R /Size 8 >>\n%%EOF\n'
        pdf_path = os.path.join(tmp, '안내.pdf')
        with open(pdf_path, 'wb') as f:
            f.write(body)
        d = P.PdfDoc(pdf_path, engine='own')
        expect(len(d.paras) == 1 and d.paras[0].plain == words, '자체 해석기가 PDF 의 한글 글자를 읽는다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), pdf_path, '--find', '기한')
        expect('2027. 4. 21.(수)' in out, 'read_hwpx.py 가 PDF 에서 글자를 찾는다')
        # 선이 그려진 표: 3행 3열, 둘째 행의 둘째·셋째 칸은 병합 (그 사이 세로선이 없다)
        cells = [(80, 680, '구분'), (220, 680, '금액'), (380, 680, '비고'), (80, 650, '합계'), (220, 650, '300,000원'),
                 (80, 620, '간식'), (220, 620, '120,000원'), (380, 620, '1회')]
        chars = sorted(set(''.join(c[2] for c in cells) + '위아래글'))
        code = {c: i + 1 for i, c in enumerate(chars)}
        hexs = lambda t: ''.join('%04X' % code[c] for c in t)
        cmap2 = 'begincodespacerange <0000> <FFFF> endcodespacerange %d beginbfchar %s endbfchar' % (
            len(chars), ' '.join('<%04X> <%04X>' % (code[c], ord(c)) for c in chars))
        draw = ['72 %d m 520 %d l S' % (y, y) for y in (700, 670, 640, 610)]
        draw += ['%d 700 m %d 610 l S' % (x, x) for x in (72, 200, 520)] + ['360 700 m 360 670 l S', '360 640 m 360 610 l S']
        draw += ['BT /F1 10 Tf %d %d Td <%s> Tj ET' % (x, y, hexs(t)) for x, y, t in cells]
        draw += ['BT /F1 10 Tf 72 730 Td <%s> Tj ET' % hexs('위글'), 'BT /F1 10 Tf 72 580 Td <%s> Tj ET' % hexs('아래글')]
        content2 = '\n'.join(draw).encode()
        objs2 = list(objs)
        objs2[3] = b'<< /Length %d >>\nstream\n' % len(content2) + content2 + b'\nendstream'
        objs2[6] = b'<< /Length %d >>\nstream\n' % len(cmap2.encode()) + cmap2.encode() + b'\nendstream'
        table_pdf = os.path.join(tmp, '표.pdf')
        with open(table_pdf, 'wb') as f:
            f.write(b'%PDF-1.5\n' + b''.join(b'%d 0 obj\n' % (i + 1) + o + b'\nendobj\n' for i, o in enumerate(objs2))
                    + b'trailer\n<< /Root 1 0 R /Size 8 >>\n%%EOF\n')
        d = P.PdfDoc(table_pdf, engine='own')
        got = [x.plain for x in d.paras]
        expect(got == ['위글', '| 구분 | 금액 | 비고 |', '| 합계 | 300,000원 |  |', '| 간식 | 120,000원 | 1회 |', '아래글'],
               'PDF 의 선이 그려진 표를 칸으로 나눠 읽고, 병합된 칸과 표 앞뒤 글의 차례를 지킨다')
        expect(d.tables == 1 and any('표 1개' in n for n in d.notes), 'PDF 표를 몇 개 읽었는지 알린다')
        # 선이 없는 표(글자 간격으로 어림)와 쪽을 넘어 이어진 표(제목 행이 되풀이됨)
        def make_pdf(path, pages_text):
            chars = sorted(set(''.join(t for pg in pages_text for _, _, t in pg[1])))
            code = {c: i + 1 for i, c in enumerate(chars)}
            cm = 'begincodespacerange <0000> <FFFF> endcodespacerange %d beginbfchar %s endbfchar' % (
                len(chars), ' '.join('<%04X> <%04X>' % (code[c], ord(c)) for c in chars))
            n = len(pages_text)
            o = [b'<< /Type /Catalog /Pages 2 0 R >>',
                 ('<< /Type /Pages /Kids [%s] /Count %d >>' % (' '.join('%d 0 R' % (6 + 2 * i) for i in range(n)), n)).encode(),
                 b'<< /Type /Font /Subtype /Type0 /BaseFont /X /Encoding /Identity-H /DescendantFonts [4 0 R] /ToUnicode 5 0 R >>',
                 b'<< /Type /Font /Subtype /CIDFontType2 /BaseFont /X /DW 1000 >>',
                 b'<< /Length %d >>\nstream\n' % len(cm.encode()) + cm.encode() + b'\nendstream']
            for i, (lines, words) in enumerate(pages_text):
                body = '\n'.join(lines + ['BT /F1 10 Tf %d %d Td <%s> Tj ET' % (x, y, ''.join('%04X' % code[c] for c in t))
                                          for x, y, t in words]).encode()
                o.append(('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents %d 0 R '
                          '/Resources << /Font << /F1 3 0 R >> >> >>' % (7 + 2 * i)).encode())
                o.append(b'<< /Length %d >>\nstream\n' % len(body) + body + b'\nendstream')
            with open(path, 'wb') as f:
                f.write(b'%PDF-1.5\n' + b''.join(b'%d 0 obj\n' % (i + 1) + x + b'\nendobj\n' for i, x in enumerate(o))
                        + ('trailer\n<< /Root 1 0 R /Size %d >>\n%%%%EOF\n' % (len(o) + 1)).encode())
        loose_pdf = os.path.join(tmp, '선없는표.pdf')
        make_pdf(loose_pdf, [([], [(72, 740, '안내하는글한줄이여기에길게적혀있습니다'), (72, 700, '구분'), (200, 700, '인원'), (330, 700, '금액'),
                                   (72, 680, '1반'), (200, 680, '24명'), (330, 680, '120,000원'),
                                   (72, 660, '2반'), (200, 660, '26명'), (330, 660, '130,000원'),
                                   (72, 620, '•'), (90, 620, '글머리표가붙은보통문장은표가아닙니다'),
                                   (72, 604, '•'), (90, 604, '둘째문장도표가아닙니다그대로나옵니다'),
                                   (72, 588, '•'), (90, 588, '셋째문장도표가아닙니다그대로나옵니다')])])
        d = P.PdfDoc(loose_pdf, engine='own')
        got = [x.plain for x in d.paras]
        expect(got[1:4] == ['| 구분 | 인원 | 금액 |', '| 1반 | 24명 | 120,000원 |', '| 2반 | 26명 | 130,000원 |'] and d.loose == 1,
               'PDF 의 선 없는 표를 글자 간격으로 칸을 나눠 읽는다')
        expect(not any(t.startswith('|') for t in got[4:]) and len(got) == 7, '글머리표가 붙은 문장은 표로 읽지 않는다')
        expect(any('어림' in n for n in d.notes), '선 없는 표는 어림이라고 알린다')
        grid = lambda top, rows: (['72 %d m 400 %d l S' % (top - 30 * k, top - 30 * k) for k in range(rows + 1)]
                                  + ['%d %d m %d %d l S' % (x, top, x, top - 30 * rows) for x in (72, 220, 400)])
        cont_pdf = os.path.join(tmp, '이어진표.pdf')
        make_pdf(cont_pdf, [(grid(200, 3), [(80, 780, '첫쪽글'), (80, 180, '이름'), (230, 180, '역할'), (80, 150, '가람'), (230, 150, '진행'),
                                            (80, 120, '나래'), (230, 120, '기록'), (290, 40, '1')]),
                            (grid(800, 2), [(80, 780, '이름'), (230, 780, '역할'), (80, 750, '다온'), (230, 750, '안내'), (80, 600, '끝글')])])
        d = P.PdfDoc(cont_pdf, engine='own')
        got = [x.plain for x in d.paras]
        expect(got.count('| 이름 | 역할 |') == 1 and '| 다온 | 안내 |' in got and got[-1] == '끝글',
               '쪽을 넘어 이어진 표의 되풀이된 제목 행을 한 번만 적는다')
        scan = os.path.join(tmp, '스캔.pdf')
        with open(scan, 'wb') as f:
            f.write(body.replace(objs[3], b'<< /Length 0 >>\nstream\n\nendstream'))
        out = run(os.path.join(HERE, 'read_hwpx.py'), scan, ok=(1, 2))
        expect('글자가 없는 PDF' in out and 'Traceback' not in out, '글자 없는 PDF 는 이유를 알린다')
        expect(hwp5.aes128_ecb_decrypt(bytes(range(16)), bytes.fromhex('69c4e0d86a7b0430d8cdb78070b4c55a')).hex()
               == '00112233445566778899aabbccddeeff', '배포용 문서 복호(AES)가 표준 시험값과 맞는다')
        junk = os.path.join(tmp, '옛문서.hwp')
        with open(junk, 'wb') as f:
            f.write(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1' + b'\x00' * 600)
        out = run(os.path.join(HERE, 'hwp2hwpx.py'), junk, ok=(1, 2))
        expect('Traceback' not in out and ('한글' in out or '손상' in out), '깨진 .hwp 는 이유를 알린다')

        # 표에 달린 제목(캡션): 칸으로 섞이지 않고, 읽고 고칠 수 있다
        import struct
        import hwp2hwpx as HC
        u16 = lambda t: t.encode('utf-16-le')
        def rec(tag, data, *kids):
            r = hwp5.Rec(tag, 0, data)
            r.kids = list(kids)
            return r
        para = lambda t: rec(hwp5.PARA_HEADER, struct.pack('<IIHBB', len(t) + 1, 0, 0, 0, 0), rec(hwp5.PARA_TEXT, u16(t + '\r')),
                             rec(hwp5.PARA_CHAR_SHAPE, struct.pack('<II', 0, 0)))
        cell = lambda c, t: [rec(hwp5.LIST_HEADER, struct.pack('<iIHHHHII4HH', 1, 0, c, 0, 1, 1, 9000, 1000, 0, 0, 0, 0, 1)), para(t)]
        title = [rec(hwp5.LIST_HEADER, struct.pack('<iIIIHI', 1, 0, 3, 8504, 850, 18000)), para('* 서명은 자필')]
        common = lambda cid: cid[::-1].encode() + struct.pack('<IiiIIi4HI', 1, 0, 0, 18000, 1000, 0, 0, 0, 0, 0, 7)
        tbl = rec(hwp5.CTRL_HEADER, common('tbl '), *(title + [rec(hwp5.TABLE, struct.pack('<IHHH4HHH', 0, 1, 2, 0, 0, 0, 0, 0, 2, 1))]
                                                     + cell(0, '이름') + cell(1, '')))
        made = HC.Converter(None, dict(fills=1, chars=1, paras=1, styles=1)).ctrl(tbl, 0)
        t = H.Table(made)
        expect([[c.text() for c in r.cells] for r in t.rows] == [['이름', '']] and t.caption.text() == '* 서명은 자필' and 'side="BOTTOM" fullSz="0" width="8504" gap="850"' in made
               and t.xml() == made, '.hwp 표의 제목이 칸으로 섞이지 않고 제목으로 옮겨진다')
        # 줄 간격의 단위: 홀수면 "글자" 단위다. pt 로 적으면 줄이 한자리에 겹친다 (인수인계서 양식에서 나온 문제)
        import types
        import compare as CM_, layout as LY_u, tablelib as T_u
        shape_ = lambda kind, v: rec(hwp5.PARA_SHAPE, struct.pack('<I6i3H4hIII', 0, 0, 0, 0, 0, 0, 160, 0, 0, 1, 0, 0, 0, 0, 0, kind, v))
        info_ = hwp5.parse_docinfo([shape_(1, 401), shape_(1, 4000), shape_(0, 165), shape_(3, 401)], (5, 1, 1, 0))
        head_ = HC.build_header(types.SimpleNamespace(info=info_), 1)[0]
        got_ = re.findall(r'<hh:lineSpacing type="(\w+)" value="(\d+)" unit="(\w+)"/>', head_)
        expect(got_ == [('FIXED', '200', 'CHAR'), ('FIXED', '401', 'HWPUNIT'), ('FIXED', '2000', 'HWPUNIT'), ('FIXED', '4000', 'HWPUNIT'),
                        ('PERCENT', '165', 'HWPUNIT'), ('PERCENT', '165', 'HWPUNIT'), ('AT_LEAST', '200', 'CHAR'), ('AT_LEAST', '401', 'HWPUNIT')],
               '.hwp 의 고정 줄 간격을 단위(글자·pt)까지 옮긴다 (%s)' % got_)
        hdoc = types.SimpleNamespace(files={'Contents/header.xml': head_.encode('utf-8')}, header_touched=False)
        st_ = LY_u._Styles(hdoc)
        expect([st_.para[k]['lval'] for k in '012'] == [1000, 2000, 165], '글자 단위 줄 간격을 바탕글 크기로 어림한다 (%s)' % [st_.para[k]['lval'] for k in '012'])
        pp_ = re.search(r'<hh:paraPr id="0".*?</hh:paraPr>', head_, re.S).group(0)
        expect('CHAR' not in CM_.para_shape(pp_, 'LEFT'), '신구대조표: 줄 간격을 비율로 바꾸면 단위도 되돌린다')
        new_ = T_u.para_with_shape(hdoc, 0, line=T_u.shape_value('line', 160))
        made_ = re.search(r'<hh:paraPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:paraPr>' % new_, hdoc.files['Contents/header.xml'].decode('utf-8'), re.S).group(0)
        expect('type="PERCENT" value="160" unit="HWPUNIT"' in made_ and 'CHAR' not in made_, '줄 간격을 비율로 고치면 단위도 되돌린다')
        cap = os.path.join(tmp, '표제목.hwpx')
        d = H.Document(SAMPLE)
        host = next(x for x in d.sections[0].paras if x.tables)
        x = host.tables[0]
        x.prefix = re.sub(r'(<hp:outMargin\b[^>]*/>)', lambda m: m.group(1) + re.search(r'<hp:caption.*</hp:caption>', made, re.S).group(0), x.prefix, count=1)
        x.prefix = x.prefix if '<hp:caption' in x.prefix else x.prefix.replace('<hp:inMargin', re.search(r'<hp:caption.*</hp:caption>', made, re.S).group(0) + '<hp:inMargin', 1)
        at = x.addr + '.x0.p0'
        d.save(cap)
        out = run(os.path.join(HERE, 'read_hwpx.py'), cap, '--full')
        expect('표 제목 ' + at in out and '서명은 자필' in out, '읽을 때 표 제목과 주소가 나온다')
        with open(os.path.join(tmp, 'cap.json'), 'w', encoding='utf-8') as f:
            json.dump({'ops': [{'op': 'set', 'at': at, 'text': '* 서명은 도장'}, {'op': 'clone', 'at': host.addr}]}, f, ensure_ascii=False)
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'cap.json'), '--source', cap, '-o', os.path.join(tmp, '표제목2.hwpx'))
        caps = [x.caption.text() for s_ in H.Document(os.path.join(tmp, '표제목2.hwpx')).sections for p_ in s_.paras for x in p_.tables if x.caption]
        shown = run(os.path.join(HERE, 'export.py'), cap)
        differ = run(os.path.join(HERE, 'compare.py'), cap, os.path.join(tmp, '표제목2.hwpx'), '-o', os.path.join(tmp, '대조.hwpx'))
        both = '\n'.join(p_.text() for s_ in H.Document(os.path.join(tmp, '대조.hwpx')).sections for top_ in s_.paras for p_ in H.walk_paras(top_))
        expect('서명은 자필' in shown and '서명은 자필' in both and '서명은 도장' in both, '내보내기와 신구대조표에 표 제목이 들어간다')
        expect('* 서명은 도장' in caps and len(caps) == 2, '표 제목을 고치고, 표를 복제하면 제목도 따라온다')

        print('10. 작업 묶음 (채팅창에서 주고받기)')
        bundle = os.path.join(tmp, 'b.zip')
        run(os.path.join(HERE, 'task.py'), 'pack', job, '-o', bundle)
        edited = os.path.join(tmp, os.path.splitext(os.path.basename(plan))[0] + ' (1).hwpx')
        dump(os.path.join(tmp, 'h3.json'), {'ops': [{'op': 'set', 'at': 'p8', 'text': '  • 장소: 묶음으로 돌아온 강당'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'h3.json'), '--source', plan, '-o', edited, '--keep-meta')
        job2 = os.path.join(tmp, 'job2')
        out = run(os.path.join(HERE, 'task.py'), 'unpack', bundle, edited, '--dir', job2)
        expect(os.path.exists(os.path.join(job2, 'task.json')) and '고친 파일을 넣었습니다' in out, '묶음을 풀고 이름이 조금 달라진 고친 파일을 제자리에 넣는다')
        with open(os.path.join(job2, 'task.json'), encoding='utf-8') as f:
            tj = json.load(f)
        expect(all(not os.path.isabs(x) and os.path.exists(os.path.join(job2, x)) for x in tj['inbound']), '받은 공문이 묶음 안에 함께 들어 있다')
        out = run(os.path.join(HERE, 'task.py'), 'sync', job2, ok=(0, 1))
        expect('묶음으로 돌아온 강당' in out, '풀어 놓은 곳에서 되받기가 고친 내용을 알아본다')
        print('11. 표 짜임 바꾸기')
        import tablelib as TL
        from lint import lint_hwpx
        dump(os.path.join(tmp, 't.json'), {'ops': [
            {'op': 'clone', 'at': 'p16.t0.k2', 'as': '대상열', 'cells': ['대상']},
            {'op': 'set', 'at': '대상열.r1', 'text': '저학년'},
            {'op': 'delete', 'at': 'p16.t0.k3'},
            {'op': 'merge', 'from': 'p16.t0.r2.c2', 'to': 'p16.t0.r3.c2'},
            {'op': 'clone', 'at': 'p16.t0.r3', 'cells': ['7', '추가 활동', None]},
            {'op': 'clone', 'at': 'p16.t0.r1', 'to': 'p16.t0.r2', 'after': 'p16.t0.r3'},
            {'op': 'split', 'at': 'p0.t0.r1.c0'},
            {'op': 'split', 'at': 'p18.t0.r1.c1', 'cols': 2},
            {'op': 'table', 'after': 'p16', 'rows': 3, 'cols': 2, 'widths': [1, 3], 'as': '새표',
             'cells': [['구분', '내용'], ['가', '나'], ['다', '라']]},
            {'op': 'set', 'at': '새표.t0.r2.c1', 'text': '바꾼 칸'},
            {'op': 'table', 'after': 'p12', 'rows': 2, 'cols': 2, 'like': 'basic', 'cells': [['항목', '값'], ['예산', '100']]},
            {'op': 'set', 'at': 'p8', 'text': '  ◎ 준비물: 물병 / 모자 / 돗자리 / 우산'},
            {'op': 'pick', 'at': 'p8', 'choose': ['모자', '우산']}]})
        tt = os.path.join(tmp, 't.hwpx')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 't.json'), '--source', SAMPLE, '-o', tt, ok=(0, 1))
        expect(os.path.exists(tt) and not lint_hwpx(tt), '열·병합·분할·행 묶음·새 표를 한꺼번에 해도 구조 검수를 통과한다')
        if os.path.exists(tt):
            td = H.Document(tt)
            L = TL.Layout(td.find('p17.t0'))
            texts_ = [[L.grid[(i, j)].text() for j in range(L.ncols)] for i in range(L.nrows)]
            expect(L.ncols == 4 and texts_[0][3] == '대상' and texts_[1][3] == '저학년', '열을 복제해 이름으로 그 열의 칸을 채운다')
            expect(L.grid[(2, 2)] is L.grid[(3, 2)] is L.grid[(4, 2)], '병합한 칸 아래에 복제한 행이 병합 안으로 들어간다')
            expect(texts_[4][:2] == ['7', '추가 활동'] and texts_[5][1] == '과학 상상화 그리기' and L.nrows == 7, '행 묶음을 복제해 정한 자리에 넣는다')
            nt = TL.Layout(td.find('p18.t0'))
            expect(nt.nrows == 3 and nt.ncols == 2 and nt.grid[(2, 1)].text() == '바꾼 칸', '본 표를 빌려 새 표를 만들고 이름으로 칸을 고친다')
            w = [c.width for c in H.flatten(td.find('p18.t0').rows[0].cells)]
            expect(abs(w[1] - 3 * w[0]) < 50, '새 표의 열 너비 비율을 지킨다')
            expect(TL.Layout(td.find('p0.t0')).ncols == 2 and td.find('p0.t0.r1.c0').text().startswith('2027'), '병합을 풀어 낱칸으로 돌린다')
            hdr = td.files['Contents/header.xml'].decode('utf-8')
            expect(hdr.count('<hh:borderFill ') == int(re.search(r'<hh:borderFills itemCnt="(\d+)"', hdr).group(1)), '기본 표의 테두리 정의를 더하고 개수를 맞춘다')
            expect(any('준비물: 모자 / 우산' in p.text() and '물병' not in p.text() for p in all_paras(td)), '나열된 항목 가운데 고른 것만 남긴다')
        dump(os.path.join(tmp, 't2.json'), {'ops': [{'op': 'merge', 'from': 'p16.t0.r1.c0', 'to': 'p16.t0.r3.c0'},
                                                   {'op': 'delete', 'at': 'p16.t0.r1'}]})
        t2 = os.path.join(tmp, 't2.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 't2.json'), '--source', SAMPLE, '-o', t2)
        if os.path.exists(t2):
            L = TL.Layout(H.Document(t2).find('p16.t0'))
            expect(L.nrows == 3 and L.grid[(1, 0)].rowspan == 2 and L.grid[(1, 0)].text().startswith('1~2') and not lint_hwpx(t2),
                   '병합이 시작되는 행을 지우면 병합 칸이 아래로 내려간다')
        dump(os.path.join(tmp, 't3.json'), {'ops': [{'op': 'merge', 'from': 'p16.t0.r1.c0', 'to': 'p16.t0.r1.c3'}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 't3.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 't3.hwpx'), ok=(0, 1))
        expect(os.path.exists(os.path.join(tmp, 't3.hwpx')), '한 행을 가로로 모두 병합할 수 있다')
        dump(os.path.join(tmp, 't4.json'), {'ops': [{'op': 'merge', 'from': 'p16.t0.r1.c0', 'to': 'p16.t0.r3.c3'}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 't4.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 't4.hwpx'), ok=(1,))
        expect('칸이 하나도 남지 않는 행' in out, '행이 통째로 사라지는 병합은 이유를 대고 거부한다')
        bad = [{'at': 'x', 'msg': m} for m in []]
        import form
        dump(os.path.join(tmp, 't5.json'), {'ops': [
            {'op': 'set', 'at': 'p16.t0.r0', 'cells': ['항목', '배정액', '집행액', '잔액']},
            {'op': 'set', 'at': 'p16.t0.r1', 'cells': ['가', '500,000', '480,000', '20,000']},
            {'op': 'set', 'at': 'p16.t0.r2', 'cells': ['나', '300,000', '300,000', '10,000']},
            {'op': 'set', 'at': 'p16.t0.r3', 'cells': ['다', '200,000', '150,000', '50,000']}]})
        t5 = os.path.join(tmp, 't5.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 't5.json'), '--source', SAMPLE, '-o', t5)
        msgs = [b['msg'] for b in form.sums(H.Document(t5))] if os.path.exists(t5) else []
        expect(len(msgs) == 1 and '300,000 − 300,000' in msgs[0], '행 안의 계산(배정액 − 집행액 = 잔액)이 틀린 곳을 찾는다')

        print('12. 행 정렬')
        rows_ = [['3', '다솜', '2027. 12. 1.', '9,000원'], ['1', '나영', '2027. 5. 3.', '23,500원'], ['2', '가람', '2027. 4. 21.', '120,000원']]
        base = [{'op': 'set', 'at': 'p16.t0.r%d' % (k + 1), 'cells': r} for k, r in enumerate(rows_)]
        def sorted_by(extra):
            dump(os.path.join(tmp, 's.json'), {'ops': base + [dict({'op': 'sort', 'from': 'p16.t0.r1', 'to': 'p16.t0.r3'}, **extra)]})
            sp = os.path.join(tmp, 's.hwpx')
            out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 's.json'), '--source', SAMPLE, '-o', sp, ok=(0, 1))
            if not os.path.exists(sp):
                return out, None
            L = TL.Layout(H.Document(sp).find('p16.t0'))
            got = [[L.grid[(i, j)].text() for j in range(4)] for i in range(1, 4)]
            os.remove(sp)
            return out, got
        _, g = sorted_by({'by': 2})
        expect(g and [r[1] for r in g] == ['가람', '나영', '다솜'], '날짜는 글자가 아니라 날짜로 비교한다 (12월이 4월 뒤)')
        _, g = sorted_by({'by': 3, 'desc': True, 'renumber': 0})
        expect(g and [r[3] for r in g] == ['120,000원', '23,500원', '9,000원'] and [r[0] for r in g] == ['1', '2', '3'],
               '금액 내림차순으로 정렬하고 번호를 다시 매긴다')
        _, g = sorted_by({'by': 1})
        expect(g and [r[1] for r in g] == ['가람', '나영', '다솜'] and g[0][3] == '120,000원', '가나다순으로 정렬하면 같은 행의 다른 칸도 함께 옮겨진다')
        dump(os.path.join(tmp, 's2.json'), {'ops': [{'op': 'merge', 'from': 'p16.t0.r1.c0', 'to': 'p16.t0.r2.c0'},
                                                   {'op': 'sort', 'from': 'p16.t0.r1', 'to': 'p16.t0.r3', 'by': 1}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 's2.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 's2.hwpx'), ok=(1,))
        expect('세로로 병합된 칸' in out, '세로 병합이 든 범위는 이유를 대고 정렬하지 않는다')

        print('13. 글자 정렬')
        dump(os.path.join(tmp, 'a.json'), {'ops': [{'op': 'align', 'at': 'p16.t0.k3', 'align': '오른쪽', 'head': 1},
                                                  {'op': 'align', 'at': 'p16.t0.r0', 'valign': 'bottom'},
                                                  {'op': 'align', 'at': 'p12', 'align': 'center'},
                                                  {'op': 'align', 'at': 'p16.t0.r1.c0', 'align': 'center'}]})
        ap = os.path.join(tmp, 'a.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'a.json'), '--source', SAMPLE, '-o', ap)
        if os.path.exists(ap):
            ad = H.Document(ap)
            hdr = ad.files['Contents/header.xml'].decode('utf-8')
            def horiz(p):
                pp = H.attr(p.open, 'paraPrIDRef')
                return re.search(r'<hh:paraPr id="%s"[^>]*>.*?<hh:align\b[^>]*horizontal="(\w+)"' % pp, hdr, re.S).group(1)
            L = TL.Layout(ad.find('p16.t0'))
            col3 = [horiz(H.flatten(L.grid[(i, 3)].paras)[0]) for i in range(L.nrows)]
            expect(col3[1:] == ['RIGHT'] * (L.nrows - 1) and col3[0] != 'RIGHT', '열 하나를 머리 행만 빼고 오른쪽으로 맞춘다')
            expect(all('vertAlign="BOTTOM"' in c.prefix for c in H.flatten(ad.find('p16.t0.r0').cells)), '머리 행의 세로 정렬을 아래로 바꾼다')
            expect(horiz(ad.find('p12')) == 'CENTER' and not lint_hwpx(ap), '본문 문단을 가운데로 맞추고 구조 검수를 통과한다')
            expect(hdr.count('<hh:paraPr ') == int(re.search(r'<hh:paraProperties itemCnt="(\d+)"', hdr).group(1)), '문단 모양을 더하면 개수도 맞춘다')

        print('13-1. 글자 크기·자간·장평·줄 간격')
        dump(os.path.join(tmp, 'sh.json'), {'ops': [{'op': 'shape', 'at': 'p12', 'size': 11, 'spacing': -5, 'ratio': 95, 'line': 150},
                                                   {'op': 'shape', 'at': 'p16.t0', 'head': 1, 'size': '-1'},
                                                   {'op': 'shape', 'at': ['p13', 'p14'], 'line': '-10'}]})
        sp = os.path.join(tmp, 'sh.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh.json'), '--source', SAMPLE, '-o', sp)
        if os.path.exists(sp):
            def shape_of(doc, at):
                hdr = doc.files['Contents/header.xml'].decode('utf-8')
                p = doc.find(at)
                c = re.search(r'<hh:charPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:charPr>' % re.search(r'charPrIDRef="(\d+)"', p.own()).group(1), hdr, re.S).group(0)
                l = re.search(r'<hh:paraPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:paraPr>' % H.attr(p.open, 'paraPrIDRef'), hdr, re.S).group(0)
                return (int(re.search(r'height="(\d+)"', c).group(1)), set(re.findall(r'"(-?\d+)"', re.search(r'<hh:spacing\b[^>]*/>', c).group(0))),
                        set(re.findall(r'"(\d+)"', re.search(r'<hh:ratio\b[^>]*/>', c).group(0))), set(re.findall(r'<hh:lineSpacing type="(\w+)" value="(\d+)"', l)), c)
            s0, s1 = H.Document(SAMPLE), H.Document(sp)
            got = shape_of(s1, 'p12')
            expect(got[:4] == (1100, {'-5'}, {'95'}, {('PERCENT', '150')}), '문단의 글자 크기·자간·장평·줄 간격을 적은 값으로 바꾼다 (자간·장평은 모든 언어에)')
            strip = lambda c: re.sub(r'\bid="\d+"|\bheight="\d+"|<hh:(spacing|ratio)\b[^>]*/>', '', c)
            expect(strip(got[4]) == strip(shape_of(s0, 'p12')[4]), '글꼴·굵게·색 같은 다른 글자 모양은 그대로 둔다')
            expect(shape_of(s1, 'p16.t0.r1.c0.p0')[0] == shape_of(s0, 'p16.t0.r1.c0.p0')[0] - 100
                   and shape_of(s1, 'p16.t0.r0.c0.p0')[0] == shape_of(s0, 'p16.t0.r0.c0.p0')[0], '표의 글자를 머리 행만 빼고 한 단계 줄인다')
            before = int(list(shape_of(s0, 'p13')[3])[0][1])
            expect(shape_of(s1, 'p13')[3] == {('PERCENT', str(before - 10))}, '줄 간격을 지금 값에서 줄인다')
            hdr = s1.files['Contents/header.xml'].decode('utf-8')
            expect(hdr.count('<hh:charPr ') == int(re.search(r'<hh:charProperties itemCnt="(\d+)"', hdr).group(1)) and not lint_hwpx(sp),
                   '글자 모양을 더하면 개수도 맞추고 구조 검수를 통과한다')
        dump(os.path.join(tmp, 'sh2.json'), {'ops': [{'op': 'shape', 'at': 'p12', 'spacing': -80}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh2.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'sh2.hwpx'), ok=(1,))
        expect('-50~50' in out, '범위를 벗어난 자간은 이유를 대고 바꾸지 않는다')
        for bad, word in (({'spacing': -20}, '자간'), ({'ratio': 70}, '장평'), ({'size': 6}, '80%'), ({'line': 100}, '줄 간격')):
            dump(os.path.join(tmp, 'sh3.json'), {'ops': [dict({'op': 'shape', 'at': 'p12'}, **bad)]})
            out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh3.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'sh3.hwpx'), ok=(1,))
            expect(word in out and '너무 깁니다' in out and not os.path.exists(os.path.join(tmp, 'sh3.hwpx')), '지나치게 줄이는 값은 막고 글이 너무 길다고 알린다 (%s)' % word)
        dump(os.path.join(tmp, 'sh4.json'), {'ops': [{'op': 'shape', 'at': 'p12', 'spacing': -20, 'force': True},
                                                    {'op': 'shape', 'at': 'p16.t0', 'line': '+10', 'spacing': -10}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh4.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'sh4.hwpx'))
        expect(os.path.exists(os.path.join(tmp, 'sh4.hwpx')) and shape_of(H.Document(os.path.join(tmp, 'sh4.hwpx')), 'p12')[1] == {'-20'},
               '사용자가 그래도 줄이라고 하면(force) 줄이고, 한계 안의 값과 늘리는 값은 그냥 된다')
        dump(os.path.join(tmp, 'sh5.json'), {'ops': [{'op': 'shape', 'at': 'p12', 'size': 8, 'line': 100, 'force': True}]})
        s5 = os.path.join(tmp, 'sh5.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh5.json'), '--source', SAMPLE, '-o', s5)
        dump(os.path.join(tmp, 'sh6.json'), {'ops': [{'op': 'shape', 'at': ['p12', 'p13'], 'size': '-1', 'line': '-10'},
                                                    {'op': 'shape', 'at': 'p14', 'size': '90%', 'before': '50%'}]})
        s6 = os.path.join(tmp, 'sh6.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'sh6.json'), '--source', s5, '-o', s6)
        if os.path.exists(s6):
            d5, d6 = H.Document(s5), H.Document(s6)
            expect(shape_of(d6, 'p12')[0] == 800 and shape_of(d6, 'p12')[3] == {('PERCENT', '100')}
                   and shape_of(d6, 'p13')[0] == shape_of(d5, 'p13')[0] - 100
                   and int(list(shape_of(d6, 'p13')[3])[0][1]) == int(list(shape_of(d5, 'p13')[3])[0][1]) - 10,
                   '이미 8pt·100% 아래인 글은 더 줄이지 않고 그대로 두며, 그 때문에 다른 문단까지 막지 않는다')
            expect(shape_of(d6, 'p14')[0] == round(shape_of(d5, 'p14')[0] * 0.9), '"90%" 처럼 적으면 지금 값의 그 비율로 바꾼다')
        else:
            expect(False, '이미 작은 글이 섞인 문서도 한 단계 줄일 수 있다')

        print('13-3. 쪽 수에 맞추기')
        import edit_hwpx as EH, facts as FA, layout as LY, export as EX
        long_doc, _ = EH.apply_ops(SAMPLE, [{'op': 'clone', 'at': 'p1', 'text': '가나다라마바사아자차카타파하 ' * 3} for _ in range(3)], FA.Facts({}, {}))
        f0 = os.path.join(tmp, 'fit0.hwpx')
        long_doc.save(f0)
        base_pages = sum(r['pages'] for r in LY.estimate(H.Document(f0)))
        dump(os.path.join(tmp, 'fit.json'), {'ops': [{'op': 'fit', 'pages': base_pages - 1}]})
        f1 = os.path.join(tmp, 'fit1.hwpx')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'fit.json'), '--source', f0, '-o', f1)
        if os.path.exists(f1):
            d0, d1 = H.Document(f0), H.Document(f1)
            expect(sum(r['pages'] for r in LY.estimate(d1)) == base_pages - 1 and '한 일' in out and not lint_hwpx(f1),
                   '쪽 수에 맞추면 어림한 쪽 수가 목표가 되고, 무엇을 줄였는지 알리며, 구조 검수를 통과한다')
            expect(EX.export(f0, 'text') == EX.export(f1, 'text'), '쪽 수에 맞출 때 글자는 한 자도 바꾸지 않는다')
        else:
            expect(False, '조금 넘친 문서를 한 쪽 적게 맞춘다 (%s)' % out[-200:])
        dump(os.path.join(tmp, 'fit2.json'), {'ops': [{'op': 'fit', 'pages': 1}]})
        big_path = os.path.join(tmp, 'fitbig.hwpx')
        EH.apply_ops(SAMPLE, [{'op': 'clone', 'at': 'p1', 'text': '가나다라마바사아자차카타파하 ' * 12} for _ in range(40)], FA.Facts({}, {}))[0].save(big_path)
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'fit2.json'), '--source', big_path, '-o', os.path.join(tmp, 'fit2.hwpx'), ok=(1,))
        expect('들어가지 않습니다' in out and not os.path.exists(os.path.join(tmp, 'fit2.hwpx')), '한계까지 줄여도 안 되는 문서는 바꾸지 않고 글을 줄이자고 알린다')

        import types
        mk = lambda h, span: types.SimpleNamespace(height=h, rowspan=span, width=5000, paras=[], prefix='', suffix='', before=[], after=[], deleted=False)
        rw = lambda *cs: types.SimpleNamespace(cells=list(cs), before=[], after=[], deleted=False)
        span_t = types.SimpleNamespace(prefix='', rows=[rw(mk(5983, 3), mk(2290, 1), mk(3506, 2)), rw(mk(3480, 2)), rw(mk(2129, 1))])
        expect(sum(LY._row_heights(span_t, None)) == 5983, '여러 행에 걸친 칸이 겹쳐 있어도 표 높이를 두 번 더하지 않는다 (%s)' % LY._row_heights(span_t, None))
        two = os.path.join(tmp, 'two.hwpx')
        EH.apply_ops(SAMPLE, [{'op': 'columns', 'count': 2}], FA.Facts({}, {}))[0].save(two)
        dump(os.path.join(tmp, 'fit3.json'), {'ops': [{'op': 'fit', 'pages': 9}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'fit3.json'), '--source', two, '-o', os.path.join(tmp, 'two1.hwpx'))
        expect('단이 둘 이상' in out, '단이 둘 이상인 문서를 쪽 수에 맞추면 한글에서 쪽 수를 봐 달라고 알린다')

        import tablelib as TL
        tall, _ = EH.apply_ops(SAMPLE, [{'op': 'set', 'at': 'p16.t0.r1.c1', 'text': '첫째 줄\n둘째 줄\n셋째 줄\n넷째 줄'}], FA.Facts({}, {}))
        row = tall.find('p16.t0.r1')
        for c in H.flatten(row.cells):
            TL.set_height(c, 9000)
        tp = os.path.join(tmp, 'tall.hwpx')
        tall.save(tp)
        td = H.Document(tp)
        need0 = TL.cell_needs(td)
        other = td.find('p16.t0.r2.c0').height
        ed = EH.Editor(td, FA.Facts({}, {}))
        ed.run([{'op': 'set', 'at': 'p16.t0.r1.c1', 'text': '한 줄'}])
        kept = td.find('p16.t0.r1.c1').height
        n = TL.shrink_cells(td, need0)
        expect(kept == 9000 and n == 1 and td.find('p16.t0.r1.c1').height < 4000 and td.find('p16.t0.r1.c0').height == td.find('p16.t0.r1.c1').height
               and td.find('p16.t0.r2.c0').height == other,
               '글을 줄인 칸이 든 행만 글 높이까지 줄이고 (같은 행의 칸은 함께), 손대지 않은 행은 그대로 둔다')

        print('13-2. 문단 간격·칸 안 여백·쪽 여백')
        dump(os.path.join(tmp, 'pg.json'), {'ops': [{'op': 'shape', 'at': ['p3', 'p4'], 'before': 3, 'after': '+2'},
                                                   {'op': 'shape', 'at': 'p16.t0', 'pad': {'위': 0.3, '아래': 0.3}},
                                                   {'op': 'shape', 'at': 'p18.t0.r1', 'pad': 2},
                                                   {'op': 'page', 'margin': {'왼쪽': 30, '오른쪽': 30, '위': 15}}]})
        gp = os.path.join(tmp, 'pg.hwpx')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'pg.json'), '--source', SAMPLE, '-o', gp)
        if os.path.exists(gp):
            g0, g1 = H.Document(SAMPLE), H.Document(gp)
            def gaps(doc):
                hdr = doc.files['Contents/header.xml'].decode('utf-8')
                l = re.search(r'<hh:paraPr\b[^>]*?\bid="%s"[^>]*>.*?</hh:paraPr>' % H.attr(doc.find('p3').open, 'paraPrIDRef'), hdr, re.S).group(0)
                return re.findall(r'<hc:(prev|next) value="(\d+)"', l)
            expect(gaps(g1) == [('prev', '300'), ('next', '200'), ('prev', '600'), ('next', '400')] and 'p3 ' not in out.split('손대지')[0],
                   '문단 위·아래 간격을 pt 로 바꾼다 (두 벌의 단위에 맞춰)')
            expect(any('p3 ' in ln for ln in out.splitlines()), '모양만 바꾼 문단은 글자를 고친 것으로 치지 않는다 (손대지 않은 곳 목록에 남는다)')
            mg = lambda c: [int(H.attr(re.search(r'<hp:cellMargin\b[^>]*>', c.suffix).group(0), k)) for k in ('left', 'right', 'top', 'bottom')]
            c0, c1 = g0.find('p16.t0.r1.c0'), g1.find('p16.t0.r1.c0')
            expect(mg(c1) == [510, 510, 85, 85] and 'hasMargin="1"' in c1.prefix and c1.height == c0.height - 112,
                   '표의 칸 안 여백에서 위·아래만 줄이고 칸 높이도 그만큼 줄인다')
            expect(mg(g1.find('p18.t0.r1.c0')) == [567] * 4 and 'hasMargin="0"' in g1.find('p18.t0.r2.c0').prefix, '행 하나의 칸 안 여백만 바꾼다')
            tag = re.search(r'<hp:margin\b[^>]*>', g1.sections[0].paras[0].own()).group(0)
            tw = lambda d: int(H.attr(re.search(r'<hp:sz\b[^>]*>', d.find('p16.t0').prefix).group(0), 'width'))
            expect([H.attr(tag, k) for k in ('left', 'right', 'top', 'bottom')] == ['8504', '8504', '4252', '2834'], '쪽 여백을 적은 변만 바꾼다')
            expect(tw(g1) < tw(g0) and tw(g1) <= 59528 - 2 * 8504 and not lint_hwpx(gp), '글 너비가 줄어 넘치게 된 표는 비율대로 줄이고 구조 검수를 통과한다')
        for bad, word in (({'op': 'page', 'margin': {'왼쪽': 5}}, '10 mm'), ({'op': 'page', 'margin': {'위': 2}}, '10 mm'),
                          ({'op': 'shape', 'at': 'p16.t0', 'pad': {'왼쪽': 0.2}}, '선에 붙습니다'), ({'op': 'shape', 'at': 'p3', 'pad': 1}, '표, 행, 열, 칸')):
            dump(os.path.join(tmp, 'pg2.json'), {'ops': [bad]})
            out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'pg2.json'), '--source', SAMPLE, '-o', os.path.join(tmp, 'pg2.hwpx'), ok=(1,))
            expect(word in out and not os.path.exists(os.path.join(tmp, 'pg2.hwpx')), '지나치게 줄이는 여백과 잘못 쓴 곳은 막고 이유를 댄다 (%s)' % word)

        print('14. 다른 문서 가져오기')
        dump(os.path.join(tmp, 'm.json'), {'ops': [{'op': 'import', 'source': 't.hwpx', 'from': 'p16', 'to': 'p19', 'after': 'p18',
                                                   'page_break': True, 'ops': [{'op': 'set', 'at': 'p16.x0.p0', 'text': '가져온 제목'}]}]})
        mp = os.path.join(tmp, 'm.hwpx')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'm.json'), '--source', SAMPLE, '-o', mp, ok=(0, 1))
        if os.path.exists(mp):
            md = H.Document(mp)
            tx = [p.text() for p in all_paras(md)]
            expect(not lint_hwpx(mp) and any('가져온 제목' in t for t in tx) and any('바꾼 칸' in t for t in tx),
                   '다른 문서의 문단(표·글상자 포함)을 가져와 붙이고, 가져오기 전에 그 문서를 고친다')
            expect('pageBreak="1"' in md.find('p19').open, '가져온 첫 문단 앞에서 쪽을 넘긴다')
        else:
            expect(False, '다른 문서 가져오기: ' + out[-200:])

        print('15. 그림과 탭')
        import struct, zlib as _z
        def png(w, h):
            raw = b''.join(b'\x00' + b'\xff\x00\x00' * w for _ in range(h))
            chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', _z.crc32(t + d) & 0xffffffff)
            return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', _z.compress(raw)) + chunk(b'IEND', b'')
        with open(os.path.join(tmp, '빨강.png'), 'wb') as f:
            f.write(png(40, 20))
        dump(os.path.join(tmp, 'pic.json'), {'ops': [
            {'op': 'set', 'at': 'p10', 'text': '예산은 얼마입니까?\t(      )'}]})
        pp_ = os.path.join(tmp, 'pic.hwpx')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'pic.json'), '--source', SAMPLE, '-o', pp_, ok=(0, 1))
        expect(os.path.exists(pp_) and '<hp:tab' in H.Document(pp_).find('p10').own(), '글자 속 \\t 를 탭으로 넣는다')
        import docmerge
        expect(docmerge.image_size(png(40, 20)) == (40, 20), '그림 크기를 읽는다')

        print('16. 바뀐 것만 갈아 끼우는 저장')
        import zipfile as _zf
        d = H.Document(SAMPLE)
        d.find('p1').set_text('바꾼 글자')
        zp = os.path.join(tmp, 'zip.hwpx')
        d.save(zp)
        a_, b_ = _zf.ZipFile(SAMPLE), _zf.ZipFile(zp)
        raw1, raw2 = open(SAMPLE, 'rb').read(), open(zp, 'rb').read()
        kept = 0
        for i in b_.infolist():
            if i.filename in ('Contents/section0.xml', 'Contents/content.hpf', 'Preview/PrvText.txt') or i.filename not in a_.namelist():
                continue
            j = a_.getinfo(i.filename)
            n = 30 + len(j.filename.encode()) + len(j.extra) + j.compress_size
            kept += raw1[j.header_offset:j.header_offset + n] == raw2[i.header_offset:i.header_offset + n]
        expect(b_.testzip() is None and kept >= 3, '손대지 않은 항목은 원본 바이트 그대로 옮긴다 (%d개)' % kept)
        d.save(zp)
        expect(H.Document(zp).find('p1').text() == '바꾼 글자', '같은 파일에 다시 저장해도 열린다')

        print('17. 명단별 개인 문서')
        d = H.Document(SAMPLE)
        d.find('p1').set_text('{{이름}} 학생 / {{체험일|dateday}} / {{금액|money}}')
        tp = os.path.join(tmp, '서식.hwpx')
        d.save(tp)
        with open(os.path.join(tmp, '명단.csv'), 'w', encoding='utf-8') as f:
            f.write('번호,이름,체험일,금액\n1,가람,2027-05-14,23500\n2,나래,2027. 5. 21.,"1,000"\n3,가람,2027-05-14,0\n')
        od = os.path.join(tmp, '개인별')
        run(os.path.join(HERE, 'merge.py'), tp, os.path.join(tmp, '명단.csv'), '-o', od, '--name', '{{이름}}',
            '--combine', os.path.join(tmp, '합본.hwpx'))
        names = sorted(os.listdir(od)) if os.path.isdir(od) else []
        expect(names == ['가람.hwpx', '가람_2.hwpx', '나래.hwpx'], '사람마다 파일 하나, 같은 이름은 번호를 붙인다 (%s)' % names)
        if '나래.hwpx' in names:
            t = H.Document(os.path.join(od, '나래.hwpx')).find('p1').text()
            expect(t == '나래 학생 / 2027. 5. 21.(금) / 금1,000원(금일천원)', '값과 형식이 들어간다: %s' % t)
        hb = os.path.join(tmp, '합본.hwpx')
        expect(os.path.exists(hb) and sum('학생 /' in t for t in texts(hb)) == 3, '합본에 세 사람이 다 들어간다')

        print('18. 공문 작성 규칙')
        import gonmun
        p_, n_ = gonmun.check('제목  보고\n\n1. 관련\n  가. 일시: 2027. 5. 14.\n\n붙임  계획서 1부.  끝.')
        expect(not p_ and not n_, '맞게 쓴 글은 지적하지 않는다 %s %s' % (p_, n_))
        p_, n_ = gonmun.check('1. 관련\n    1) 일시: 오후 2시\n  경비 300,000원 입니다.끝.')
        expect(any('"가."' in x for x in p_), '건너뛴 항목 단계를 찾는다')
        expect(any('한 글자 띄웁니다' in x for x in p_), '끝 앞의 띄어쓰기를 찾는다')
        expect(any('24시각제' in x for x in n_) and any('한글로도' in x for x in n_), '시각과 금액 표기를 알린다')
        p_, n_ = gonmun.check('수신  가람교육지원청교육장(교육과장)\n제목  체험학습 계획 제출\n\n1. 관련: 교육과-1234(2027.4.1.)\n'
                              '2. 아래와 같이 제출합니다.\n  가. 일시: 2027. 4. 21.(수) 09:00~15:30\n  나. 경비: 금300,000원(금삼십만원)\n\n'
                              '붙임  1. 계획서 1부.\n      2. 명단 1부.  끝.\n\n가람초등학교장\n수신자  가람교육지원청교육장\n교사  김가람\n시행  가람초-123 (2027. 4. 2.)')
        expect(not p_ and not n_, '"끝." 뒤의 발신 명의와 결재란은 본문으로 보지 않는다 %s %s' % (p_, n_))
        p_, n_ = gonmun.check('1.관련: 2027년 4월 1일 공문\n2. 일시: 2027.04.21(수) 9:00, 14시까지 3시간, 1교시\n3. 경비는 삼십만 원이며 5월 3일까지\n붙임  계획서.  끝.')
        for word, what in (('글자 대신 온점', '연·월·일 글자로 쓴 날짜'), ('일 뒤에도', '일 뒤에 온점이 빠진 날짜'), ('14:00', '시만 적은 시각'),
                           ('아라비아', '한글로 적은 금액'), ('수량이 없습니다', '수량이 빠진 붙임'), ('0 을 붙이지', '0 을 붙인 날짜'),
                           ('두 자리', '한 자리 시각'), ('항목 기호 뒤', '붙여 쓴 항목 기호')):
            expect(any(word in x for x in n_), '공문 표기: %s 를 알린다' % what)
        expect(not any('3시간' in x or '1교시' in x for x in n_) and not p_, '시간(3시간)과 교시는 시각으로 보지 않는다')
        p_, n_ = gonmun.check('1. 행사일 2026-07-18, 참가비 1만5천원, 계약금 금 113,560원\n2. MOU(업무협약) 체결\n붙임: 계획서 1부. 끝.')
        for word, what in (('2026. 7. 18.', '붙임표로 쓴 날짜'), ('끝까지 적습니다', '숫자와 한글 단위를 섞은 금액'), ('붙여 적습니다', '"금" 뒤를 띄운 금액'),
                           ('업무협약(MOU)', '외국어를 앞에 둔 표기'), ('쌍점을 찍지', '"붙임:"'), ('한 글자(두 칸)', '"끝" 앞 한 칸')):
            expect(any(word in x for x in n_), '공문 표기: %s 를 알린다' % what)
        expect(sum('만5천원' in x for x in n_) == 1, '같은 금액을 두 번 지적하지 않는다')
        p_, n_ = gonmun.check('1. 관련: 가람초-12(2027. 4. 1.)\n2. 업무 협약(MOU)을 맺었습니다. (주)가람과 6. 22.(월)까지 협의합니다.\n'
                              '  가. 일정\n6. 22.(월) ~\n6. 30.(화)\n  나. 붙임 2(서식)를 참고\n붙 임  1. 계획서 1부.\n        2. 명단 1부.  끝.')
        expect(not p_ and not n_, '"(주)", 줄 머리의 날짜, 본문 안의 "붙임 2", "붙 임" 을 잘못 읽지 않는다 %s %s' % (p_, n_))
        p_, n_ = gonmun.check('1. 알림\n붙임  계획서 1부.  끝.\n2. 추가로 알립니다.')
        expect(any('뒤에 본문이 이어집니다' in x for x in p_), '"끝." 뒤에 본문이 이어지면 알린다')
        import words
        got = {g for _, g, _, _ in words.find('컨텐츠 워크샵을 금번에 열고 몇일 뒤 역활을 나눕니다. 장애자와 학부형께 송부. 지난 년도 자료. 할께요. 않됩니다.')}
        expect({'컨텐츠', '워크샵', '금번', '몇일', '역활', '장애자', '학부형', '송부', '년도', '할께요', '않됩'} <= got,
               '낱말 검사: 맞춤법, 외래어, 쉬운 말, 차별 표현을 찾는다')
        expect(not words.find('교장님과 부장님께 청소부터 부탁드립니다. 체온이 정상인 학생만 등교. 학부모님들께 알립니다. 접수순 15교. 지참·조퇴·외출. '
                              '1차년도 2026년도 몇 년간 10년간. 상기된 얼굴. 개소식. 제작년도. 타올랐다. 농아인협회. 스텝. 워크숍 콘텐츠 며칠 역할 예산 내역'),
               '낱말 검사: 글자가 겹치는 다른 낱말(교장님, 청소부터, 정상인 학생 등)은 지적하지 않는다')
        p_, n_ = gonmun.check('1. 금번 워크샵 일정을 알립니다.\n붙임  계획서 1부.  끝.')
        expect(not p_ and any('워크숍' in x for x in n_) and any('틀린 말은 아님' in x for x in n_), '공문 본문 검사가 낱말도 알린다')
        import facts as F_
        expect(any('금요일' in x for x in F_.verify_text('기간: 2026. 6. 1.(월) ~ 6. 5.(목)')) and not F_.verify_text('2026. 12. 29.(화)∼1. 2.(토)'),
               '연도를 줄여 적은 기간 끝 날짜의 요일도 검산한다')

        import notation as NT
        text_ = '2026년 4월 5일 14시까지 1만5천원, 2021. 01. 08. 컨텐츠 할께요 MOU(업무협약) 금300,000원(금삼십만오천원)'
        found = NT.findings(text_)
        pairs = {(f['match'], f['replacement']) for f in found}
        expect({('2026년 4월 5일', '2026. 4. 5.'), ('14시', '14:00'), ('1만5천원', '15,000원'), ('2021. 01. 08.', '2021. 1. 8.'), ('컨텐츠', '콘텐츠'),
                ('할께요', '할게요'), ('MOU(업무협약)', '업무협약(MOU)'), ('금300,000원(금삼십만오천원)', '금300,000원(금삼십만원)')} <= pairs,
               '표기 자료: 고칠 자리마다 바꿀 말을 돌려준다')
        expect(all(text_[f['start']:f['end']] == f['match'] for f in found), '표기 자료: 글자 위치가 맞다')
        expect(NT.apply(text_, found).startswith('2026. 4. 5. 14:00까지 15,000원, 2021. 1. 8. 콘텐츠 할게요 업무협약(MOU)'), '표기 자료: 바꿀 말을 모두 넣은 글을 만든다')
        expect(not NT.findings('1. 관련: 가람초-12(2027. 4. 1.) 3시간 1교시 교장님 청소부터 8,000천원 09:00~15:30 업무 협약(MOU)'), '표기 자료: 맞는 글은 지적하지 않는다')
        dump(os.path.join(tmp, 'lint.json'), {'items': [{'id': 'a', 'text': '2026-07-18 학부형 총회'}, {'id': 'b', 'text': '문제없는 문장입니다.'}]})
        got_ = json.loads(run(os.path.join(HERE, 'api.py'), 'lint_notation', os.path.join(tmp, 'lint.json')))
        expect(got_['success'] and [r['id'] for r in got_['results']] == ['a'] and
               {f['replacement'] for f in got_['results'][0]['findings']} == {'2026. 7. 18.', '학부모'}, 'api.py 가 표기 확인 결과를 JSON 으로 낸다')

        print('18-2. 수정 기록(변경 추적)이 남은 문서')
        d = H.Document(SAMPLE)
        tops = [x for x in all_paras(d) if re.fullmatch(r'p\d+', x.addr) and len(x.text()) > 6]
        a_, b_, c_ = tops[0], tops[1], tops[2]
        mk = lambda p_, body: p_.parts.__setitem__(0, re.sub(r'<hp:t>.*?</hp:t>', lambda m, done=[0]: m.group(0) if done[0] or done.append(1) else
                                                            done.__setitem__(0, 1) or '<hp:t>' + body + '</hp:t>', p_.parts[0], count=1, flags=re.S))
        mk(a_, '남는 글 <hp:deleteBegin Id="1" TcId="1"/>지운 글<hp:deleteEnd Id="1" TcId="1" paraend="0"/><hp:insertBegin Id="2" TcId="2"/>넣은 글<hp:insertEnd Id="2" TcId="2"/> 끝')
        mk(b_, '앞은 남고 <hp:deleteBegin Id="3" TcId="1"/>여기부터 지움')
        mk(c_, '다음 문단까지 지움<hp:deleteEnd Id="3" TcId="1" paraend="0"/> 뒤는 남음 <hp:deleteBegin Id="9" TcId="1"/>짝 없는 표시 뒤')
        tracked = os.path.join(tmp, '수정기록.hwpx')
        d.save(tracked, clean_meta=False)
        d2 = H.Document(tracked)
        t2 = {x.addr: x.text() for x in all_paras(d2)}
        expect(d2.tracked and '지운 글' not in t2[a_.addr] and '남는 글 넣은 글 끝' in t2[a_.addr], '수정 기록의 지운 글자는 빼고 넣은 글자는 넣어서 읽는다')
        expect('여기부터' not in t2[b_.addr] and '앞은 남고' in t2[b_.addr] and '다음 문단까지' not in t2[c_.addr] and '뒤는 남음' in t2[c_.addr],
               '문단을 넘어 이어진 지운 구간도 뺀다')
        expect('짝 없는 표시 뒤' in t2[c_.addr] and all('지움' not in v for v in t2.values()), '짝이 없는 시작 표시 때문에 뒤 본문을 버리지 않는다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), tracked)
        expect('수정 기록' in out and '남는 글 넣은 글 끝' in out and '여기부터 지움' not in out, 'read_hwpx.py 가 수정 기록이 남은 문서임을 알리고 최종본으로 보여 준다')
        dump(os.path.join(tmp, 'trk.json'), {'source': tracked, 'ops': [{'op': 'set', 'at': a_.addr, 'text': '바꿈'}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'trk.json'), '-o', os.path.join(tmp, 'trk.hwpx'), ok=(1, 2))
        expect('수정 기록' in out and 'Traceback' not in out, '수정 기록이 남은 문단은 고치지 않고 이유를 알린다')

        print('18-3. 양식 개체의 체크 상자')
        d = H.Document(SAMPLE)
        row = d.find('p16.t0.r1')
        box = lambda cap, val: ('<hp:run charPrIDRef="0"><hp:checkBtn caption="%s" value="%s" name="C" tabOrder="1"><hp:sz width="6000" widthRelTo="ABSOLUTE" '
                                'height="1700" heightRelTo="ABSOLUTE" protect="0"/></hp:checkBtn></hp:run>' % (cap, val))
        c0, c1 = H.flatten(row.cells)[0], H.flatten(row.cells)[1]
        p0_, p1_ = H.flatten(c0.paras)[0], H.flatten(c1.paras)[0]
        p0_.parts[0] = box('원천기술형', 'UNCHECKED') + p0_.parts[0]
        p1_.parts[0] = box('혁신제품형', 'CHECKED') + p1_.parts[0]
        boxed = os.path.join(tmp, '체크상자.hwpx')
        d.save(boxed, clean_meta=False)
        d2 = H.Document(boxed)
        expect('☐ 원천기술형' in d2.find(p0_.addr).shown() and '☑ 혁신제품형' in d2.find(p1_.addr).shown(), '양식 체크 상자의 글자와 표시 여부를 읽는다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), boxed, '--find', '원천기술형')
        expect('☐ 원천기술형' in out, 'read_hwpx.py 가 체크 상자의 글자를 찾는다')
        out = run(os.path.join(HERE, 'export.py'), boxed)
        expect('☐ 원천기술형' in out and '☑ 혁신제품형' in out, '내보낸 글에도 체크 상자가 나온다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), boxed, '--form')
        expect('원천기술형' in out, '서식 살피기가 체크 상자를 선택 칸으로 보여 준다')
        dump(os.path.join(tmp, 'box.json'), {'source': boxed, 'ops': [{'op': 'check', 'at': 'p16.t0.r1', 'choose': '원천기술형'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'box.json'), '-o', os.path.join(tmp, 'box.hwpx'))
        d3 = H.Document(os.path.join(tmp, 'box.hwpx'))
        expect('☑ 원천기술형' in d3.find(p0_.addr).shown() and '☐ 혁신제품형' in d3.find(p1_.addr).shown(),
               'check 명령이 체크 상자를 켜고, 고르지 않은 것은 끈다')

        print('19. 새 문서 만들기, 내보내기, 신구대조표, 개인정보 가리기, 도장')
        import struct, zlib as _z
        ex = os.path.join(os.path.dirname(HERE), 'examples', 'newdoc')
        made = {}
        for name in ('보고서', '계획서', '회의록', '개조식', '가정통신문', '신청서', '공문'):
            made[name] = os.path.join(tmp, 'new_%s.hwpx' % name)
            run(os.path.join(HERE, 'newdoc.py'), os.path.join(ex, name + '.json'), '-o', made[name])
        outs = [run(os.path.join(HERE, 'lint.py'), '--hwpx', p, ok=(0, 1)) for p in made.values()]
        expect(all('문제 0건' in o for o in outs), '틀 일곱 종류로 만든 문서가 구조 검사를 통과한다')
        expect(len(H.Document(made['가정통신문']).sections) == 1 and '가람통신' in ''.join(texts(made['가정통신문'])), '만든 문서를 다시 읽는다')
        letter = ''.join(texts(made['가정통신문']))
        expect(all(w in letter for w in ('절 취 선', '참가 회신서', '(서명)', '귀하')), '가정통신문 끝에 회신서를 붙인다')
        import layout as LY0
        pages = lambda p: sum(r['pages'] for r in LY0.estimate(H.Document(p)))
        expect(pages(made['가정통신문']) == 1, '가정통신문은 회신서까지 한 장에 담는다')
        gt = json.load(open(os.path.join(ex, '가정통신문.json'), encoding='utf-8'))
        gt['meta'] = {'학교명': '가람초등학교', '담당': '교무실'}
        gt['body'][-1]['reply']['page'] = True
        dump(os.path.join(tmp, '통신문2.json'), gt)
        run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '통신문2.json'), '-o', os.path.join(tmp, '통신문2.hwpx'))
        letter = ''.join(texts(os.path.join(tmp, '통신문2.hwpx')))
        expect('절 취 선' not in letter and pages(os.path.join(tmp, '통신문2.hwpx')) == 2 and '가정통신문' in letter and '가람초등학교장' in letter,
               '통신명을 모르면 "가정통신문" 으로 두고, 회신서를 새 쪽에 두라면 절취선을 긋지 않는다')
        gt['body'] = [{'p': '가나다라마바사 아자차카타파하 ' * 20}] * 12 + [{'reply': True}]
        dump(os.path.join(tmp, '통신문3.json'), gt)
        run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '통신문3.json'), '-o', os.path.join(tmp, '통신문3.hwpx'))
        expect(pages(os.path.join(tmp, '통신문3.hwpx')) == 2, '내용이 많은 가정통신문은 두 장으로 만든다')
        more = {}
        for name in ('동의서', '운영결과보고서', '상담주간안내'):
            more[name] = os.path.join(tmp, 'more_%s.hwpx' % name)
            run(os.path.join(HERE, 'newdoc.py'), os.path.join(ex, name + '.json'), '-o', more[name])
        expect(all('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', p, ok=(0, 1)) for p in more.values()), '동의서·결과 보고서·상담 안내가 구조 검사를 통과한다')
        expect(pages(more['상담주간안내']) == 1 and '15:00~15:20' in ''.join(texts(more['상담주간안내'])), '회신서 안의 시간표까지 한 장에 담는다')
        expect('개인정보 수집·이용 동의' in ''.join(texts(more['동의서'])) and 'Ⅰ' in texts(more['운영결과보고서']), '개인정보 동의 칸과 번호 상자 제목을 넣는다')
        dump(os.path.join(tmp, '신청2.json'), {'preset': '신청서', 'title': '참가 신청서', 'body': [{'table': {'rows': [['성명', ''], ['연락처', '']]}}, {'confirm': True}]})
        out = run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '신청2.json'), '-o', os.path.join(tmp, '신청2.hwpx'))
        expect('동의 칸이 없습니다' in out and '작업용입니다' in out, '개인정보를 받는데 동의 칸이 없으면 알리고, 원고는 작업용이라고 알린다')
        dump(os.path.join(tmp, '신청3.json'), {'preset': '신청서', 'title': '체험 동의서', 'body': [
            {'table': {'rows': [[{'text': '미술', 'rows': 2}, '연락처'], ['알레르기']]}}, {'h1': '개인정보 수집·이용 동의'}, {'consent': {'목적': '안전 관리', '민감': {'항목': '알레르기'}}}, {'confirm': {'from': '보호자 (서명):'}}]})
        out = run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '신청3.json'), '-o', os.path.join(tmp, '신청3.hwpx'))
        got = ''.join(texts(os.path.join(tmp, '신청3.hwpx')))
        expect(got.count('(서명)') == 1 and got.count('개인정보 수집·이용 동의') == 1 and '민감정보 수집·이용 동의' in got and '거부할 권리가 있습니다' in got and '"미술"' in out,
               '서명 글자와 동의 제목을 두 번 찍지 않고, 민감정보 동의를 따로 두고, 합친 칸의 글을 알린다')
        near = {'preset': '계획서', 'title': '안전 계획', '표지': {'org': '가람초등학교'}, '목차': 1, '장새쪽': True, 'body': [{'h1': '목적'}, {'items': ['가나다라 ' * 9] * 27}, {'h1': '방침'}, {'p': '글'}]}
        for n in range(20, 34):                                  # 쪽이 거의 꽉 차는 길이들: 흔들리지 않는 배치를 찾거나 알린다
            near['body'][1]['items'] = ['화재 대피 요령, 지진 시 행동 요령, 풍수해 대비, 재난 상황별 대피 훈련과 그 밖의'] * n
            dump(os.path.join(tmp, '목차.json'), near)
            out = run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '목차.json'), '-o', os.path.join(tmp, '목차.hwpx'))
            d = H.Document(os.path.join(tmp, '목차.hwpx'))
            same = len({LY0.estimate(d, width_k=k, body_k=b)[0]['pages'] for k, b in ((0.98, 1.01), (1.0, 1.0), (1.03, 0.97))}) == 1
            expect(same or '한 쪽 다를 수' in out, '글자 너비가 조금 달라도 목차의 쪽 번호가 그대로거나, 아니면 알린다 (%d줄)' % n)
        dump(os.path.join(tmp, '계산.json'), {'preset': '보고서', 'title': '정산', 'body': [{'table': {'rows': [['계', '=SUM(B1:B3)']]}}]})
        out = run(os.path.join(HERE, 'newdoc.py'), os.path.join(tmp, '계산.json'), '-o', os.path.join(tmp, '계산.hwpx'), ok=(1,))
        expect('셈한 값을 적으세요' in out, '표에 계산식을 적으면 멈추고 알린다')
        dump(os.path.join(tmp, '서술.json'), {'base': '공통', 'subject': '국어', 'unit': '4단원', 'questions': [
            {'q': '중심 문장을 쓰시오.', 'text': ['첫째 문단입니다.', '둘째 문단입니다.'], 'text_title': '글 제목', 'essay': True, 'lines': 4}, {'q': '간추려 쓰시오.', 'essay': True, 'lines': 4}]})
        run(os.path.join(HERE, 'exam.py'), os.path.join(tmp, '서술.json'), '-o', os.path.join(tmp, '서술.hwpx'))
        expect(pages(os.path.join(tmp, '서술.hwpx')) == 1 and '글 제목' in ''.join(texts(os.path.join(tmp, '서술.hwpx'))), '지운 지문 상자의 높이를 쪽 수에 세지 않고, 지문 제목을 넣는다')
        form = texts(made['신청서'])
        expect(any('(서명)' in t for t in form) and form[-1].endswith('귀하'), '신청서 끝에 확인 글·날짜·서명·받는 사람을 둔다')
        notice = [t for t in texts(made['공문']) if t.strip()]
        expect('학교폭력 예방교육 실적 제출' not in ''.join(notice), '공문 본문에는 제목을 적지 않는다 (업무관리시스템이 적는다)')
        expect(notice[-2].startswith('붙임  1.') and notice[-1].startswith('      2.') and notice[-1].endswith('1부.  끝.'),
               '공문 붙임은 두 칸 띄우고 다음 줄은 빈칸으로 번호를 맞춘다 %r' % notice[-2:])
        lines = gonmun.check('\n'.join(notice))
        expect(not lines[0], '만든 공문 본문이 공문 작성 규칙 검사를 통과한다 %s' % (lines[0],))
        html = os.path.join(tmp, 'out.html')
        run(os.path.join(HERE, 'export.py'), made['계획서'], '-o', html)
        with open(html, encoding='utf-8') as f:
            page = f.read()
        expect('<table' in page and '독서' in page, 'HTML 로 내보낸다')
        md = run(os.path.join(HERE, 'export.py'), made['보고서'])
        expect('공개수업' in md and '|' in md, 'Markdown 으로 내보낸다')
        dump(os.path.join(tmp, 'rev.json'), {'ops': [{'op': 'replace', 'at': 'p0', 'find': '2027', 'text': '2028'}]})
        first = next(p for p in all_paras(H.Document(SAMPLE)) if '2027' in p.text())
        dump(os.path.join(tmp, 'rev.json'), {'ops': [{'op': 'replace', 'at': first.addr, 'find': '2027', 'text': '2028'}]})
        rev = os.path.join(tmp, 'rev.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'rev.json'), '--source', SAMPLE, '-o', rev)
        table = os.path.join(tmp, '대조표.hwpx')
        out = run(os.path.join(HERE, 'compare.py'), SAMPLE, rev, '-o', table)
        tt = ''.join(texts(table))
        expect('바뀜 1곳' in out and '2028' in tt and '현' in tt, '신구대조표에 바뀐 곳이 실린다 (%s)' % out.strip().splitlines()[-1][:40])
        dump(os.path.join(tmp, 'pii.json'), {'ops': [{'op': 'set', 'at': first.addr, 'text': '담당 연락처 010-' + '1234-5678, 주민등록번호 900101-' + '1234567'}]})
        pii = os.path.join(tmp, 'pii.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'pii.json'), '--source', SAMPLE, '-o', pii)
        clean = os.path.join(tmp, 'clean.hwpx')
        out = run(os.path.join(HERE, 'redact.py'), pii, '-o', clean)
        ct = ''.join(texts(clean))
        expect('1234567' not in ct and '1234-5678' not in ct and '●' in ct and '1234567' not in out, '주민등록번호와 전화번호를 가리고 보고에도 값을 적지 않는다')
        expect('꼭' not in out.split('\n')[0] and '원래 값' in out, '이름을 안 가렸으면 이름 경고 없이, 원래 값을 되풀이하지 말라고 알린다')
        out = run(os.path.join(HERE, 'read_hwpx.py'), pii, '--full')
        expect(out.startswith('!! 개인 번호가 든 문서') and '휴대전화 1건' in out and '주민등록번호 1건' in out, 'read_hwpx.py 가 개인 번호가 든 문서임을 맨 위에 알린다')
        out = run(os.path.join(HERE, 'redact.py'), pii, '-o', clean, '--names', '홍길동')
        expect(out.startswith('!! 이름 1명을 가렸습니다'), '이름을 가리면 사용자가 그러라고 했는지 맨 위에서 되묻는다')
        dump(os.path.join(tmp, 'hand.json'), {'ops': [{'op': 'replace', 'at': first.addr, 'find': '010-' + '1234-5678', 'text': '010-****-5678'}]})
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'hand.json'), '--source', pii, '-o', os.path.join(tmp, 'hand.hwpx'))
        expect('손으로 가린' in out, '편집 명령으로 번호를 손으로 가리면 redact.py 를 쓰라고 알린다')
        out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'rev.json'), '--source', SAMPLE, '-o', rev)
        expect('손으로 가린' not in out, '보통 편집에는 가리기 경고가 나오지 않는다')
        raw = b''.join(b'\x00' + b'\xff\x00\x00\xff' * 8 for _ in range(8))
        chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', _z.crc32(t + d) & 0xffffffff)
        png = os.path.join(tmp, 'seal.png')
        with open(png, 'wb') as f:
            f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 8, 8, 6, 0, 0, 0)) + chunk(b'IDAT', _z.compress(raw)) + chunk(b'IEND', b''))
        word = first.text().strip()[:4]
        sealed = os.path.join(tmp, 'sealed.hwpx')
        out = run(os.path.join(HERE, 'seal.py'), SAMPLE, '--image', png, '--anchor', word, '-o', sealed)
        import zipfile as _zf
        with _zf.ZipFile(sealed) as z:
            names = z.namelist()
            body = z.read('Contents/section0.xml').decode('utf-8')
        expect(any(n.startswith('BinData/') and n.endswith('.png') for n in names) and '<hp:pic' in body, '도장 그림을 넣는다')
        H.Document(sealed)

        print('20. 시험지의 단 수')
        qs = {'선택': [{'kind': '선택형', 'q': '알맞은 것은 무엇입니까?', 'opts': ['가', '나', '다', '라', '마'], 'ans': '①'},
                       {'kind': '선택형', 'q': '옳지 않은 것은 무엇입니까?', 'opts': ['바', '사', '아', '자', '차'], 'ans': '②'},
                       {'kind': '서술형', 'q': '까닭을 쓰시오.', 'essay': True, 'ans': '(예시)'}],
              '서술': [{'kind': '서술형', 'q': '까닭을 쓰시오.', 'essay': True, 'ans': '(예시)'}]}
        cols = {}
        for name, q in qs.items():
            spec, out = os.path.join(tmp, 'exam_%s.json' % name), os.path.join(tmp, 'exam_%s.hwpx' % name)
            dump(spec, {'base': '공통', 'subject': '사회', 'unit': '1단원', 'grade': '3', 'questions': q})
            run(os.path.join(HERE, 'exam.py'), spec, '-o', out, '--key', os.path.join(tmp, 'exam_%s_key.hwpx' % name))
            first = H.Document(out).sections[0].paras[0]
            cols[name] = (H.attr(re.search(r'<hp:colPr\b[^>]*>', first.own()).group(0), 'colCount'),
                          H.attr(re.search(r'<hp:pos\b[^>]*>', first.tables[0].prefix).group(0), 'treatAsChar'),
                          run(os.path.join(HERE, 'lint.py'), '--hwpx', out, ok=(0, 1)))
        expect(cols['선택'][0] == '2' and cols['선택'][1] == '0' and '문제 0건' in cols['선택'][2], '선택형이 든 시험지는 2단, 머리 표는 두 단에 걸친다')
        expect(cols['서술'][0] == '1' and cols['서술'][1] == '1' and '문제 0건' in cols['서술'][2], '서술형만 있는 평가지는 1단')
        key = H.Document(os.path.join(tmp, 'exam_선택_key.hwpx')).sections[0].paras[0].own()
        expect('colCount="1"' in key, '정답표는 1단')
        opts = [c for t in texts(os.path.join(tmp, 'exam_선택.hwpx')) for c in t if c in '①②③④⑤⑥⑦⑧⑨⑩']
        expect(sum('①' in t and '⑤' in t for t in texts(os.path.join(tmp, 'exam_선택.hwpx'))) == 2, '짧은 보기는 한 줄에 모은다')
        expect(opts == list('①②③④⑤①②③④⑤'), '선택지 번호는 문항마다 ①부터 (앞 문항 번호에 이어 붙지 않음) %s' % ''.join(opts))
        print('21. 서식 복사')
        import restyle as RS
        styled = os.path.join(tmp, 'restyled.hwpx')
        say = run(os.path.join(HERE, 'restyle.py'), SAMPLE, made['계획서'], '-o', styled)
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', styled, ok=(0, 1)), '서식을 입힌 문서가 구조 검사를 통과한다')
        got = re.sub(r'\s+', '', ''.join(texts(styled)))
        lost = [t for t in texts(made['계획서']) if re.sub(r'\s+', '', RS.LEAD_MARK.sub('', t)) not in got]
        expect(not lost, '대상의 글이 하나도 빠지지 않는다 %r' % lost[:3])
        expect('꾸민 제목' in say, '견본의 꾸민 제목(번호 칸이 따로 있는 표)을 대상의 제목에 찍는다')
        out_doc = H.Document(styled)
        sw = RS.text_width(out_doc)
        widths = [int(H.attr(re.search(r'<hp:sz\b[^>]*>', t.prefix).group(0), 'width')) for p_ in out_doc.sections[0].paras for t in p_.tables]
        expect(widths and max(widths) <= sw + 150, '표가 견본의 여백 밖으로 나가지 않는다')
        expect(re.search(r'<hp:pagePr\b[^>]*>', out_doc.sections[0].raw).group(0) == re.search(r'<hp:pagePr\b[^>]*>', H.Document(SAMPLE).sections[0].raw).group(0),
               '용지 설정은 견본의 것을 쓴다')
        print('22. 형광펜')
        mk = os.path.join(tmp, 'mark.json')
        dump(mk, {'source': SAMPLE, 'ops': [{'op': 'mark', 'find': '목적'}, {'op': 'mark', 'at': 'p16.t0.r1', 'color': 'green'}]})
        marked = os.path.join(tmp, 'marked.hwpx')
        run(os.path.join(HERE, 'edit_hwpx.py'), mk, '-o', marked)
        md = H.Document(marked)
        hd = md.files['Contents/header.xml'].decode('utf-8')
        shade = lambda p_: {re.search(r'shadeColor="([^"]*)"', re.search(r'<hh:charPr id="%s"[^>]*>' % c, hd).group(0)).group(1)
                            for c in re.findall(r'charPrIDRef="(\d+)"', p_.own())}
        tops = [q_ for p_ in md.sections[0].paras for q_ in H.walk_paras(p_) if '목적' in q_.text() and re.search(r'<hp:t>[^<]*목', q_.own())]
        hit = lambda p_: {re.search(r'shadeColor="([^"]*)"', re.search(r'<hh:charPr id="%s"[^>]*>' % c, hd).group(0)).group(1)
                          for c, t in re.findall(r'charPrIDRef="(\d+)"[^>]*><hp:t>([^<]*)</hp:t>', p_.own()) if t == '목적'}
        expect(tops and all(hit(p_) == {'#FFFF00'} for p_ in tops), '찾은 글자를 노랗게 칠한다')
        expect(texts(marked) == texts(SAMPLE), '칠해도 글자는 그대로다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', marked, ok=(0, 1)), '칠한 문서가 구조 검사를 통과한다')
        print('23. 서식 바로잡기')
        bd = H.Document(styled)
        hd_ = bd.files['Contents/header.xml'].decode('utf-8')
        dfs = RS.Defs(bd)
        odd = next(i for i in re.findall(r'<hh:charPr id="(\d+)"', hd_) if dfs.char(i)['font'] not in ('', dfs.char(RS.dom_char(bd.sections[0].paras[-1]) or 0)['font']))
        rl = RS.plan_roles(bd)[0]
        grp = collections.defaultdict(list)
        for p_ in bd.sections[0].paras:
            if p_.text().strip() and not p_.tables:
                grp[rl.get(p_.addr)].append(p_)
        victim_role, group = max(grp.items(), key=lambda kv: len(kv[1]))
        victim = group[len(group) // 2]
        victim.parts = [re.sub(r'charPrIDRef="\d+"', 'charPrIDRef="%s"' % odd, x) if isinstance(x, str) else x for x in victim.parts]
        victim.touched = True
        broken = os.path.join(tmp, 'broken.hwpx'); bd.save(broken)
        fixed = os.path.join(tmp, 'fixed.hwpx')
        say = run(os.path.join(HERE, 'restyle.py'), broken, '--fix', '-o', fixed)
        expect(victim.addr in say, '혼자 다른 글꼴의 문단을 찾는다 %s' % victim.addr)
        again = run(os.path.join(HERE, 'restyle.py'), fixed, '--fix')
        expect(victim.addr not in again, '고친 뒤에는 다시 나오지 않는다')
        expect(texts(fixed) == texts(broken), '바로잡아도 글자는 그대로다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', fixed, ok=(0, 1)), '바로잡은 문서가 구조 검사를 통과한다')
        print('24. 여백 밖 그림 줄이기')
        png = os.path.join(tmp, 'pic.png')
        raw = b''.join(b'\x00' + b''.join(bytes([x * 255 // 300, y, 150]) for x in range(300)) for y in range(120))
        chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
        with open(png, 'wb') as f:
            f.write(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 300, 120, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))
        sealed = os.path.join(tmp, 'sealed.hwpx')
        run(os.path.join(HERE, 'seal.py'), SAMPLE, '--image', png, '--anchor', '목적', '--size', '120', '-o', sealed)
        sd = H.Document(sealed)
        for p_ in sd.sections[0].paras:
            for q_ in H.walk_paras(p_):
                for i, x in enumerate(q_.parts):
                    if isinstance(x, str) and '<hp:pic' in x and '<hp:sz' in x:
                        q_.parts[i] = RS.PIC_RE.sub(lambda m: RS.scale_pic(m.group(0), 1.8) if '<hp:sz' in m.group(0) else m.group(0), x)
                        q_.touched = True
        wide = os.path.join(tmp, 'widepic.hwpx'); sd.save(wide)
        fitted = os.path.join(tmp, 'fitpic.hwpx')
        say = run(os.path.join(HERE, 'restyle.py'), wide, '--fix', '-o', fitted)
        expect('넓은 그림 1개' in say, '여백 밖으로 나간 그림을 찾는다')
        fd = H.Document(fitted)
        expect(not RS.fit_pictures(fd, apply=False), '줄인 그림은 글 너비 안에 든다')
        pic = RS.PIC_RE.search(''.join(q_.xml() for p_ in fd.sections[0].paras for q_ in [p_] if '<hp:pic' in p_.xml())).group(0)
        sz = re.search(r'<hp:sz\b[^>]*>', pic).group(0)
        expect(abs(int(H.attr(sz, 'width')) / float(H.attr(sz, 'height')) - 300 / 120.0) < 0.05, '그림의 가로세로 비율은 그대로다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', fitted, ok=(0, 1)), '그림을 줄인 문서가 구조 검사를 통과한다')
        print('25. □ 로 묶은 보고서에 서식 복사')
        gj = os.path.join(tmp, 'gj.hwpx')
        run(os.path.join(HERE, 'newdoc.py'), os.path.join(HERE, '..', 'examples', 'newdoc', '개조식.json'), '-o', gj)
        gjo = os.path.join(tmp, 'gj_out.hwpx')
        say = run(os.path.join(HERE, 'restyle.py'), SAMPLE, gj, '-o', gjo)
        expect('꾸민 제목' in say, '아래에 ○ 가 딸린 짧은 □ 줄을 큰 제목으로 보고 견본의 꾸민 제목을 찍는다')
        got = re.sub(r'\s+', '', ''.join(texts(gjo)))
        lost = [t for t in texts(gj) if re.sub(r'\s+|^[□■]', '', RS.LEAD_MARK.sub('', t).strip()) not in got]   # □ 는 꾸민 제목의 번호가 된다
        expect(not lost, '□ 보고서의 글이 하나도 빠지지 않는다 %r' % lost[:3])
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', gjo, ok=(0, 1)), '□ 보고서에 입힌 문서가 구조 검사를 통과한다')
        print('26. 가로 쪽이 섞인 문서에 서식 복사')
        ld = H.Document(made['계획서'])
        s0 = ld.sections[0]
        s1 = H.Section(1, 'Contents/section1.xml', re.sub(r'(<hp:pagePr\b[^>]*\blandscape=")\w+', r'\1NARROWLY', s0.xml(), count=1))
        ld.sections.append(s1)
        land = os.path.join(tmp, 'land.hwpx'); ld.save(land)
        lo = os.path.join(tmp, 'land_out.hwpx')
        run(os.path.join(HERE, 'restyle.py'), SAMPLE, land, '-o', lo)
        lod = H.Document(lo)
        ors = [RS.orientation(x.xml()) for x in lod.sections]
        expect(ors == ['WIDELY', 'NARROWLY'], '대상의 가로 구역은 가로 구역으로 남는다 %r' % ors)
        lw = RS.section_width(lod.sections[1].xml())
        tw = [int(H.attr(re.search(r'<hp:sz\b[^>]*>', t.prefix).group(0), 'width')) for p_ in lod.sections[1].paras for t in p_.tables]
        sw1 = RS.section_width(H.Document(land).sections[1].xml())
        ow = [int(H.attr(re.search(r'<hp:sz\b[^>]*>', t.prefix).group(0), 'width')) for p_ in H.Document(land).sections[1].paras for t in p_.tables]
        expect(tw and max(tw) <= lw + 150 and abs(max(tw) / float(lw) - min(max(ow) / float(sw1), 1.0)) < 0.02,
               '가로 구역의 표는 가로 쪽의 글 너비에 대한 비율대로 맞춘다')
        expect('문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', lo, ok=(0, 1)), '가로 구역이 든 문서가 구조 검사를 통과한다')
        print('27. 쪽을 채운 표지 표에 서식 복사')
        cv = H.Document(made['계획서'])
        box = next(t for p_ in cv.sections[0].paras for t in p_.tables if len(t.rows) == 1) if any(
            len(t.rows) == 1 for p_ in cv.sections[0].paras for t in p_.tables) else None
        host = next(p_ for p_ in cv.sections[0].paras if p_.tables and len(p_.tables[0].rows) == 1) if box else None
        if host is None:
            host = next(p_ for p_ in cv.sections[0].paras if p_.tables)
        tall = RS.section_height(H.Document(SAMPLE).sections[0].xml()) + 3000      # 견본 쪽보다 높게
        t0 = host.tables[0]
        t0.prefix = re.sub(r'(<hp:sz\b[^>]*\bheight=")\d+', lambda m: m.group(1) + str(tall), t0.prefix, count=1)
        for c_ in t0.rows[0].cells:
            c_.suffix = re.sub(r'(<hp:cellSz\b[^>]*\bheight=")\d+', lambda m: m.group(1) + str(tall // len(t0.rows)), c_.suffix)
        host.touched = True
        cvp = os.path.join(tmp, 'cover.hwpx'); cv.save(cvp)
        cvo = os.path.join(tmp, 'cover_out.hwpx')
        run(os.path.join(HERE, 'restyle.py'), SAMPLE, cvp, '-o', cvo)
        od_ = H.Document(cvo)
        sh = RS.section_height(od_.sections[0].xml())
        hs = [int(H.attr(re.search(r'<hp:sz\b[^>]*>', t.prefix).group(0), 'height')) for p_ in od_.sections[0].paras for t in p_.tables if len(t.rows) == 1]
        expect(hs and max(hs) < sh, '쪽보다 높은 한 줄짜리 표는 견본 쪽의 글 높이에 맞춰 줄인다')
        objp = [p_ for p_ in od_.sections[0].paras if p_.tables and not p_.text().strip()]
        srcp = {p_.addr: p_ for p_ in H.Document(cvp).sections[0].paras}
        dfo, dfs_ = RS.Defs(od_), RS.Defs(H.Document(cvp))
        same = all(dfo.para(H.attr(p_.open, 'paraPrIDRef'))['line'] == dfs_.para(H.attr(srcp[p_.addr].open, 'paraPrIDRef'))['line']
                   for p_ in objp if p_.addr in srcp and not re.match(r'[Ⅰ-Ⅻ]$', srcp[p_.addr].tables[0].rows[0].cells[0].text().strip()))   # 번호 상자 제목은 견본의 꾸민 제목으로 바뀐다
        expect(objp and same, '글 없이 표만 든 문단의 줄 간격은 대상 것을 둔다 (표가 다음 쪽으로 밀리지 않게)')

        print('28. 서식 복사에서 번호·표 글꼴·망가진 표시 다루기')
        import docmerge as DM
        hd0 = H.Document(SAMPLE).files['Contents/header.xml'].decode('utf-8')
        one = re.search(r'<hh:paraPr id="(\d+)"([^>]*)>', hd0)
        moved = hd0.replace(one.group(0), '<hh:paraPr%s id="%s">' % (one.group(2), one.group(1)), 1)
        expect(DM.item(moved, 'paraPr', one.group(1)) is not None and DM.set_id(DM.item(moved, 'paraPr', one.group(1)), '7').startswith('<hh:paraPr id="7"'),
               'id 가 첫 속성이 아닌 모양 정의도 찾는다 (한글 밖 프로그램이 만든 문서)')
        expect(all(RS.OWN_NUMBER.match(t) for t in ('5. 개발 환경', 'Ⅲ. 소프트웨어', '가. 목적', '붙임 1. 명단', '(1) 일정'))
               and not any(RS.OWN_NUMBER.match(t) for t in ('2026년 계획', '차례', '연구 요약')),
               '글에 번호를 적은 제목을 알아본다 (자동 번호와 겹치지 않게)')
        expect(RS.outline_levels(H.Document(SAMPLE)) is not None, '개요 번호가 실제로 찍히는 단계를 읽는다')
        bad = H.Document(SAMPLE)
        bp = next(p_ for p_ in bad.sections[0].paras if p_.text().strip())
        bad.sections[0].paras[bad.sections[0].paras.index(bp)] = H.Para(bp.xml().replace('</hp:run>', '<hp:ctrl/></hp:run>', 1))
        bad.sections[0].touched = True
        bpath = os.path.join(tmp, 'emptyctrl.hwpx'); bad.save(bpath)
        import zipfile
        expect(b'<hp:ctrl/>' not in zipfile.ZipFile(bpath).read('Contents/section0.xml'),
               '속이 빈 <hp:ctrl/> 는 저장할 때 뺀다 (한글이 열다가 꺼지지 않게)')
        pt_ = RS.Painter.__new__(RS.Painter); pt_.profile = type('P', (), {'width': 48000})()
        wide = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>(장소 및 시간)</hp:t><hp:tbl><hp:sz width="44780"/><hp:pos treatAsChar="1"/><hp:tr><hp:tc><hp:subList><hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>a</hp:t></hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>')
        narrow = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>표</hp:t><hp:tbl><hp:sz width="9000"/><hp:pos treatAsChar="1"/><hp:tr><hp:tc><hp:subList><hp:p paraPrIDRef="0"><hp:run charPrIDRef="0"><hp:t>a</hp:t></hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>')
        expect(pt_.wide_inline(wide) and not pt_.wide_inline(narrow),
               '글 뒤에 글자처럼 놓인 넓은 표를 알아본다 (양쪽 맞춤으로 글자 사이가 벌어지지 않게 왼쪽 맞춤)')
        bp_ = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="1"><hp:t>- </hp:t></hp:run><hp:run charPrIDRef="2"><hp:t>00구입 0000원</hp:t></hp:run></hp:p>')
        bp_.set_text('- 코딩 교구 구입')
        expect(bp_.text().count('-') == 1, '양식에 남긴 글머리표와 같은 표로 시작하는 글은 표를 한 번만 찍는다 ("- - 구입" 이 되지 않게)')
        import edit_hwpx as EH, facts as FA, tablelib as T_
        gd = H.Document(SAMPLE)
        ghd = gd.files['Contents/header.xml'].decode('utf-8')
        gp = next(p_ for p_ in gd.sections[0].paras if len(p_.text().strip()) > 10 and not p_.tables)
        gid = re.search(r'charPrIDRef="(\d+)"', gp.own()).group(1)
        src_cp = re.search(r'<hh:charPr\b[^>]*?\sid="%s"[^>]*>.*?</hh:charPr>' % gid, ghd, re.S).group(0)
        nid = str(max(int(x) for x in re.findall(r'<hh:charPr\b[^>]*?\sid="(\d+)"', ghd)) + 1)
        blue = re.sub(r'\sid="\d+"', ' id="%s"' % nid, src_cp, 1)
        blue = re.sub(r'textColor="[^"]*"', 'textColor="#0000FF"', blue) if 'textColor=' in blue else blue.replace('<hh:charPr ', '<hh:charPr textColor="#0000FF" ', 1)
        ghd = ghd.replace(src_cp, src_cp + blue, 1)
        ghd = re.sub(r'(<hh:charProperties\b[^>]*itemCnt=")(\d+)', lambda m: m.group(1) + str(int(m.group(2)) + 1), ghd)
        gd.files['Contents/header.xml'] = ghd.encode('utf-8')
        gi = gd.sections[0].paras.index(gp)
        gd.sections[0].paras.insert(gi + 1, H.Para('<hp:p paraPrIDRef="%s" styleIDRef="0"><hp:run charPrIDRef="%s"><hp:t>※ 이곳에 성과를 작성</hp:t></hp:run></hp:p>' % (H.attr(gp.open, 'paraPrIDRef'), nid)))
        gd.sections[0].touched = True
        gpath = os.path.join(tmp, 'guide.hwpx'); gd.save(gpath)
        gaddr = 'p%d' % (gi + 1)
        gdoc, _ = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '○ 소양교육 6차시 운영'}], FA.Facts({}, {}))
        gq = gdoc.find(gaddr)
        expect(nid not in gq.own() and '소양교육' in gq.text(), '본문의 청색 안내 문구 줄에 쓴 글은 보통 글자 모양으로 넣는다 (채운 글이 파랗게 나오지 않게)')
        gdoc2, _ = EH.apply_ops(gpath, [{'op': 'clone', 'at': gaddr, 'runs': {'0': '○ 우수사항 한 줄'}}], FA.Facts({}, {}))
        expect(not any(nid in q.own() for q in gdoc2.sections[0].paras if '우수사항' in q.text()),
               '복제하며 runs 로 넣은 글도 청색 안내 문구 모양을 물려받지 않는다')
        gdoc6, _ = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '○ 첫째 성과\n○ 둘째 성과\n○ 셋째 성과'}], FA.Facts({}, {}))
        gl = [q for q in H.flatten(gdoc6.sections[0].paras) if '째 성과' in q.text()]
        expect([q.text().strip() for q in gl] == ['○ 첫째 성과', '○ 둘째 성과', '○ 셋째 성과'] and not any(nid in q.own() or 'lineBreak' in q.own() for q in gl),
               '본문 문단에 글머리표 줄을 여럿 넣으면 줄마다 문단이 된다 (둘째 줄부터 들여쓰기가 어긋나지 않게)')
        gdoc7, _ = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '주소는 가온시\n가람로 1'}], FA.Facts({}, {}))
        expect('lineBreak' in gdoc7.find(gaddr).own(), '글머리표가 없는 줄바꿈은 한 문단 안의 줄바꿈으로 둔다')
        # 안내 문구뿐인 빈 양식: 큰 제목 한 줄의 크기를 본문으로 보지 않는다
        ed7 = EH.Editor(H.Document(gpath), FA.Facts({}, {}))
        big = T_.char_with_shape(ed7.doc, gid, size=(False, 20), force=True)
        ed7._runs = [(big, 30, 30), (nid, 120, 120), (nid, 90, 90)]
        hd7 = ed7.doc.files['Contents/header.xml'].decode('utf-8')
        hgt = lambda h, i: re.search(r'height="(\d+)"', re.search(r'<hh:charPr\b[^>]*?\sid="%s"[^>]*>' % i, h).group(0)).group(1)
        got7 = ed7.body_style({nid})
        expect(got7 != nid and hgt(ed7.doc.files['Contents/header.xml'].decode('utf-8'), got7) == hgt(hd7, nid),
               '빈 양식에 채운 글은 안내 문구의 본문 크기를 따른다 (맨 위 제목의 20pt 가 아니라)')
        sdoc = H.Document(gpath)
        sdoc.find(gaddr).set_text('00구입 0000원×0회')
        spath = os.path.join(tmp, 'sample_value.hwpx'); sdoc.save(spath)
        one = lambda ops: EH.apply_ops(spath, ops, FA.Facts({}, {}))[0].find(gaddr).own()
        expect(nid not in one([{'op': 'replace', 'at': gaddr, 'find': '00구입 0000원×0회', 'text': '교구 구입 25,000원×50개'}])
               and nid in one([{'op': 'replace', 'at': gaddr, 'find': '00구입', 'text': '교구 구입'}]),
               '파란 보기 값을 replace 로 다 바꾸면 보통 글자 모양이 된다 (덜 바꾼 보기는 그대로)')
        bn = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="1"><hp:t> ※ </hp:t></hp:run><hp:run charPrIDRef="2"><hp:t>우수사항을 작성</hp:t></hp:run></hp:p>')
        bn.set_text('○ 잘된 점')
        expect(bn.text().strip() == '○ 잘된 점', '다른 글머리표를 달고 온 글이면 안내 문구의 ※ 를 남기지 않는다')
        expect(H.unesc('가<hp:nbSpace/>나<hp:fwSpace/>다') == '가 나 다', '묶음 빈칸·고정폭 빈칸을 빈칸으로 읽는다 (낱말이 붙지 않게)')
        ldoc = H.Document(gpath)
        ldoc.find(gaddr).set_text('※ 제출 시 파란색 예시문구 삭제/ 계획서 1쪽에 첨부')
        lpath = os.path.join(tmp, 'guide_left.hwpx'); ldoc.save(lpath)
        left_ = EH.guide_left(H.Document(lpath))
        expect([o_ for o_, _ in left_] == [{'op': 'delete', 'at': gaddr}], '제출할 때 지우라는 안내가 남으면 지우는 명령을 알린다')
        expect(not EH.guide_left(EH.apply_ops(lpath, [left_[0][0]], FA.Facts({}, {}))[0]), '알린 명령을 쓰면 그 안내가 없어진다')
        expect(not EH.DROP_LINE.search('제출 시 유의사항을 확인하고 기한 안에 냅니다') and not EH.DROP_LINE.search('개인정보는 목적을 이루면 삭제합니다'),
               '지우라는 안내가 아닌 글은 알리지 않는다')
        over_ = EH.Editor(H.Document(gpath), FA.Facts({}, {})).lines_over(2, 0.1, 1)
        expect(re.search(r'약 \d+줄이 넘칩니다', over_), '쪽 맞추기가 안 되면 몇 줄이 넘치는지 알린다')
        import newdoc as ND_, objects as OB_, layout as LY_
        one_ = OB_.check_chart({'type': '막대', 'cat': ['3월', '6월'], 'series': {'월 독서량': [2.1, 3.4]}, 'unit': '권'})
        expect(one_['title'] == '월 독서량(권)' and not one_.get('unit'), '값이 한 가지인 그래프에 제목이 없으면 값 이름을 제목으로 적는다')
        expect(OB_.check_chart({'type': '막대', 'cat': ['3월'], 'series': {'가': [1], '나': [2]}, 'unit': '권'}).get('title') is None, '값이 여럿이면 범례가 있으니 제목을 지어내지 않는다')
        unit_ = lambda t: OB_.check_chart({'type': '막대', 'cat': ['3월'], 'series': {'가': [1]}, 'title': t, 'unit': '권'}).get('unit')
        expect(not unit_('월 독서량 (권)') and unit_('월 독서량') == '권', '그래프 제목에 단위가 있으면 단위를 두 번 적지 않는다')
        rows_ = [['%d월' % k, '활동 %d' % k, '내용'] for k in range(3, 11)]
        tail_ = lambda n: {'preset': '계획서', 'title': '학생 자치회 운영 계획', 'body': [{'h1': '목적'}, {'p': '학생이 스스로 정한다.'}, {'h1': '방침'}, {'items': ['방침 %d' % k for k in range(n)]},
                           {'h1': '활동'}, {'table': {'head': ['월', '활동', '내용'], 'rows': rows_}}, {'h1': '효과'}, {'items': ['효과 가', '효과 나']}]}
        tpath = os.path.join(tmp, 'tail.hwpx')
        pulls_ = {n_: (bool(ND_.build(tail_(n_), tpath).get('tail')), LY_.estimate(H.Document(tpath))[0]['pages']) for n_ in (10, 12)}
        long_ = ND_.build(tail_(26), tpath)
        expect(pulls_[10] == (True, 1) and not long_.get('tail'), '마지막 쪽에 조금만 넘치면 간격을 좁혀 없애고, 많이 넘치면 그대로 둔다')
        expect(pulls_[12] == (True, 1), '표가 통째로 다음 쪽으로 넘어가도 실제로 넘친 양이 적으면 한 쪽으로 당긴다')
        sdoc_ = H.Document(gpath)
        sid_ = T_.char_with_shape(sdoc_, gid, spacing=(False, -20), force=True)
        sp_ = sdoc_.find(gaddr); sp_.parts = [re.sub(r'charPrIDRef="\d+"', 'charPrIDRef="%s"' % sid_, x) if isinstance(x, str) else x for x in sp_.parts]
        sp_.set_text('한 줄에 억지로 넣으려고 자간을 아주 좁힌 긴 글입니다'); qpath = os.path.join(tmp, 'tight.hwpx'); sdoc_.save(qpath)
        tight_ = lambda t: sid_ in re.findall(r'charPrIDRef="(\d+)"', EH.apply_ops(qpath, [{'op': 'set', 'at': gaddr, 'text': t}], FA.Facts({}, {}))[0].find(gaddr).own())
        expect(not tight_('짧은 글') and tight_('한 줄에 억지로 넣으려고 자간을 아주 좁힌 긴 글보다 더 길게 쓴 글입니다'), '자간을 심하게 좁힌 자리에 짧은 글을 넣으면 눌린 글자로 남지 않는다')
        bo = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="1"><hp:t> ○ </hp:t></hp:run></hp:p>')
        bo.set_text('기대효과 문장')
        expect(bo.text().strip().startswith('○'), '글머리표만 든 문단에 글을 넣어도 표가 남는다')
        import form as FM
        expect([FM.blank_kind(t) for t in ('OO 학교', '2026. 00. 00.(  ) 00:00', '약 00명', 'ZOOM 회의', '100명')]
               == ['예시 값', '예시 값', '예시 값', None, None], '서식의 예시 값(OO 학교, 00:00, 약 00명)을 채울 칸으로 본다')
        TQ = __import__('task')
        expect(TQ.value_in_quote('2026-12-18T16:00', '12. 18.(금) 16시까지') and TQ.value_in_quote('14:30', '오후 2시 30분')
               and TQ.value_in_quote('2027-04-19', '4/19(월)') and not TQ.value_in_quote('16:00', '16시간'),
               '출처 대조가 16시, 오후 2시 30분, 4/19 를 읽는다')
        import zipfile as ZF
        zp = os.path.join(tmp, '붙임.zip')
        with ZF.ZipFile(zp, 'w') as z:
            class Cp949(ZF.ZipInfo):                     # 한국 윈도에서 묶은 압축처럼 이름을 cp949 로 적는다
                def _encodeFilenameFlags(self):
                    return self.filename.encode('cp949'), self.flag_bits
            zi = Cp949('서식/신청서.hwpx')
            z.writestr(zi, open(SAMPLE, 'rb').read())
        zsrc = os.path.join(tmp, 'zsrc')
        os.makedirs(zsrc)
        shutil.copy(zp, zsrc)
        run(os.path.join(HERE, 'task.py'), 'init', '--inbound', os.path.join(zsrc, '붙임.zip'), '--dir', os.path.join(tmp, 'zjob'))
        zin = json.load(open(os.path.join(tmp, 'zjob', 'task.json'), encoding='utf-8'))['inbound']
        expect(len(zin) == 1 and zin[0].endswith(os.path.join('받은공문', '붙임', '서식', '신청서.hwpx')) and os.listdir(zsrc) == ['붙임.zip'],
               '받은 압축 파일은 업무 폴더 안에 풀고 (한글 이름 그대로), 받은 파일 옆에는 아무것도 만들지 않는다')
        xp = os.path.join(tmp, '서식.xlsx')            # 가장 작은 엑셀 서식: 이름표, 빈 칸 둘, 합계 수식
        with ZF.ZipFile(xp, 'w') as z:
            z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                       '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                       '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
            z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="제출" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
            z.writestr('xl/worksheets/sheet1.xml', '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
                       '<row r="1"><c r="A1" t="inlineStr"><is><t>학교명</t></is></c><c r="B1"/><c r="C1"/><c r="D1"><f>SUM(B2:C2)</f><v>0</v></c></row>'
                       '<row r="2"><c r="A2" t="inlineStr"><is><t>인원</t></is></c><c r="B2"/><c r="C2"/></row></sheetData></worksheet>')
        xj = os.path.join(tmp, 'xjob')
        run(os.path.join(HERE, 'task.py'), 'init', '--inbound', xp, '--dir', xj)
        dump(os.path.join(xj, 'facts.json'), {'facts': {'남': {'value': 52, 'source': 'user'}, '여': {'value': 58, 'source': 'user'},
                                                        '이름': {'value': '가람초등학교', 'source': 'user'}}})
        dump(os.path.join(xj, 'ops', '제출.json'), {'source': 'inbound:0', 'ops': [
            {'op': 'set', 'at': 'B1', 'text': '{{이름}}'}, {'op': 'set', 'at': 'B2', 'text': '{{남}}'}, {'op': 'set', 'at': 'C2', 'text': '{{여|num}}'}]})
        run(os.path.join(HERE, 'task.py'), 'build', xj)
        with ZF.ZipFile(os.path.join(xj, 'out', '제출.xlsx')) as z:
            sx, wx = z.read('xl/worksheets/sheet1.xml').decode('utf-8'), z.read('xl/workbook.xml').decode('utf-8')
        expect(re.search(r'r="B2"[^>]*>\s*<v>52</v>', sx) and re.search(r'r="C2"[^>]*>\s*<v>58</v>', sx) and 'inlineStr"><is><t>가람초등학교' in sx,
               '엑셀 칸에 숫자 사실 하나만 넣으면 글자가 아니라 숫자로 쓴다 (양식의 SUM 이 세도록)')
        expect('fullCalcOnLoad="1"' in wx and wx.index('</sheets>') < wx.index('calcPr'), '엑셀을 열 때 수식을 다시 계산하게 한다')
        cn = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="1"><hp:t>⑦</hp:t></hp:run></hp:p>')
        cn.set_text('⑧')
        expect(cn.text().strip() == '⑧', '동그라미 번호만 든 칸을 다른 번호로 바꾸면 옛 번호가 남지 않는다 (⑦ ⑧ 이 되지 않게)')
        import task as TK
        pv = {'운영기간': ['2027-01-04', '2027-02-26'], '희망일': '2027-03-05', '작성일': '2026-12-14', '둘째': '2027-01-07'}
        pm = {'운영기간': {'source': {'doc': 0}}, '희망일': {'source': 'user'}, '작성일': {'source': 'user'}, '둘째': {'source': 'user'}}
        pn = TK.period_notes(pv, pm)
        expect(len(pn) == 1 and '희망일' in pn[0], '사용자가 정한 날짜가 공문의 운영 기간 밖이면 알리고, 작성일은 견주지 않는다')
        FX = __import__('facts')
        gone = '운영 기간: 2027. 1. 4.(월) ~ 2. 26.(금)\n신청 기간: 2026. 12. 1. ~ 2026. 12. 30.'
        held = FX.held_periods(gone)
        expect(len(held) == 1 and str(held[0][2]) == '2027-02-26', '공문의 글에서 운영 기간만 읽는다 (신청 기간은 빼고, 끝날의 해가 없으면 첫날의 해)')
        expect([len(FX.outside([w], held)) for w in (('희망 일자', '2027. 3. 5.(금)'), ('희망 일자', '2. 19.(금)'), ('희망일', '3월 5일'), ('제출 일자', '2027. 3. 5.'), ('담당자', '2027. 3. 5.'))] == [1, 0, 1, 0, 0],
               '희망 날짜가 기간 밖일 때만 알린다')
        pdir = os.path.join(tmp, '기간공문')
        os.makedirs(pdir)
        dump(os.path.join(pdir, 'a.json'), {'preset': '계획서', 'title': '찾아가는 과학 교실 안내', 'body': [{'p': '가. 운영 기간: 2027. 1. 4.(월) ~ 2027. 2. 26.(금)'}]})
        dump(os.path.join(pdir, 'b.json'), {'preset': '신청서', 'title': '찾아가는 과학 교실 신청서', 'body': [{'table': {'rows': [['학교명', ''], ['희망 일자', '']], 'headcol': True}}]})
        dump(os.path.join(pdir, 'c.json'), {'ops': [{'op': 'set', 'near': '희망 일자', 'text': '2027. 3. 5.(금)'}]})
        for n, f in (('a', '안내'), ('b', '신청서')):
            run(os.path.join(HERE, 'newdoc.py'), os.path.join(pdir, n + '.json'), '-o', os.path.join(pdir, f + '.hwpx'))
        edit = lambda: run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(pdir, 'c.json'), '--source', os.path.join(pdir, '신청서.hwpx'), '-o', os.path.join(pdir, '채움.hwpx'))
        expect('기간 밖인 날짜' in edit(), '서식만 채워도 함께 온 공문의 운영 기간 밖 날짜를 알린다')
        expect('이 문서의 기간: 운영 기간' in run(os.path.join(HERE, 'read_hwpx.py'), os.path.join(pdir, '안내.hwpx')), '공문을 읽을 때 운영 기간을 알린다')
        dump(os.path.join(pdir, 'a.json'), {'preset': '계획서', 'title': '독서 캠프 안내', 'body': [{'p': '가. 운영 기간: 2027. 1. 4.(월) ~ 2027. 2. 26.(금)'}]})
        run(os.path.join(HERE, 'newdoc.py'), os.path.join(pdir, 'a.json'), '-o', os.path.join(pdir, '안내.hwpx'))
        expect('기간 밖인 날짜' not in edit(), '같은 폴더에 있어도 다른 일의 문서와는 견주지 않는다')
        vx = os.path.join(tmp, '규칙.xlsx')
        with ZF.ZipFile(xp) as zi, ZF.ZipFile(vx, 'w') as zo:
            for n in zi.namelist():
                b = zi.read(n)
                if n == 'xl/worksheets/sheet1.xml':
                    b = b.decode('utf-8').replace('</worksheet>', '<dataValidations count="2"><dataValidation type="whole" operator="lessThanOrEqual" allowBlank="1" sqref="C2"><formula1>B2</formula1></dataValidation>'
                                                  '<dataValidation type="list" allowBlank="1" sqref="B1"><formula1>"가람초등학교,나래초등학교"</formula1></dataValidation></dataValidations></worksheet>').encode('utf-8')
                zo.writestr(n, b)
        from xlsx import Xlsx as XL
        vxl = XL(vx)
        vxl.set('B1', '다른학교')
        vxl.set('B2', 10)
        vxl.set('C2', 12)
        bad = vxl.check_rules()
        expect(sorted(a for a, _, _ in bad) == ['B1', 'C2'], '엑셀 양식의 입력 규칙(고르는 칸, 다른 칸 이하)을 어긴 값을 찾는다')
        expect({'B2', 'C2'} <= vxl.formula_refs(), '엑셀 수식이 셈하는 칸을 안다 (값을 모르면 ○○ 대신 비워 두려고)')
        import xlsx as XL
        expect(XL.as_number('52') == 52 and XL.as_number('3.5') == 3.5 and XL.as_number('010') == '010'
               and XL.as_number('1,234') == '1,234', '엑셀에 숫자만 든 글자는 숫자로 넣는다 (0으로 시작하는 번호는 글자 그대로)')
        fm = os.path.join(tmp, '서식여럿.json')
        with open(fm, 'w', encoding='utf-8') as f:
            json.dump({'preset': '계획서', 'title': '사업 계획', 'body': [{'h1': '목적'}, {'items': ['가']},
                       {'h2': '[서식 2] 참여 신청서'}, {'table': {'rows': [['학교명', '']]}}, {'h2': '<서식 3> 동의서'}, {'p': '동의합니다.'}]},
                      f, ensure_ascii=False)
        fmx = os.path.join(tmp, '서식여럿.hwpx')
        run(os.path.join(HERE, 'newdoc.py'), fm, '-o', fmx)
        heads = H.form_heads(H.Document(fmx))
        expect([h[0][:6] for h in heads] == ['[서식 2]', '<서식 3>'] and H.many_forms_note(H.Document(fmx), [{'op': 'set'}])
               and not H.many_forms_note(H.Document(fmx), [{'op': 'keep', 'from': heads[0][1], 'to': heads[0][2]}]),
               '서식이 여럿인 파일을 하나도 덜지 않고 채우면 알린다 (번호 붙은 제목, <서식 N> 도 찾음)')
        def roster(rule, ops_rows, extra=None):
            src = os.path.join(tmp, '명단양식.json')
            body = ([{'p': rule}] if rule else []) + [{'table': {'rows': [['번호', '학년', '이름', '비고']] + [[str(k), '', '', ''] for k in range(1, 5)]}}]
            dump(src, {'preset': '신청서', 'title': '참가자 명단', 'body': body})
            sx = os.path.join(tmp, '명단양식.hwpx')
            run(os.path.join(HERE, 'newdoc.py'), src, '-o', sx)
            tb = next(t for sec in H.Document(sx).sections for p in sec.paras for t in H.walk_tables(p))
            spec = {'source': sx, 'ops': [{'op': 'set', 'at': '%s.r%d' % (tb.addr, k + 1), 'cells': [None] + r + [None]} for k, r in enumerate(ops_rows)]}
            spec.update(extra or {})
            dump(os.path.join(tmp, 'r.json'), spec)
            rp = os.path.join(tmp, 'r.hwpx')
            out = run(os.path.join(HERE, 'edit_hwpx.py'), os.path.join(tmp, 'r.json'), '-o', rp)
            L = TL.Layout(H.Document(rp).find(tb.addr))
            return out, [L.grid[(i, 2)].text() for i in range(1, 1 + len(ops_rows))], [L.grid[(i, 0)].text() for i in range(1, 1 + len(ops_rows))]
        kids = [['5', '오지후'], ['4', '서윤아'], ['4', '강민서']]
        out, got, nums = roster('※ 명단은 학생 이름 가나다순으로 작성', kids)
        expect(got == ['강민서', '서윤아', '오지후'] and nums == ['1', '2', '3'] and '정렬했습니다' in out,
               '공문·서식이 가나다순을 요구하면 명단 표를 이름순으로 정렬한다 (번호는 다시 매김)')
        _, got, _ = roster('※ 학년별로 묶어 가나다순으로 작성', [['5', '강하늘'], ['4', '서윤아'], ['4', '강민서']])
        expect(got == ['강민서', '서윤아', '강하늘'], '학년별 가나다순: 학년이 먼저, 그 안에서 이름순')
        _, got, _ = roster('', kids)
        expect(got == ['오지후', '서윤아', '강민서'], '가나다순 요구가 없으면 순서를 바꾸지 않는다')
        _, got, _ = roster('※ 명단은 가나다순으로 작성', kids, {'keep_order': True})
        expect(got == ['오지후', '서윤아', '강민서'], '"keep_order": true 면 순서를 그대로 둔다')
        sp = os.path.join(tmp, '표준입력')
        os.makedirs(sp, exist_ok=True)
        shutil.copy(SAMPLE, os.path.join(sp, '견본.hwpx'))
        r = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'edit_hwpx.py'), '-', '-o', '결과.hwpx'], cwd=sp,
                           input=json.dumps({'source': '견본.hwpx', 'ops': [{'op': 'set', 'at': 'p0', 'text': '표준 입력 확인'}]}, ensure_ascii=False).encode('utf-8'),
                           capture_output=True)
        r2 = subprocess.run([sys.executable, '-B', os.path.join(HERE, 'newdoc.py'), '-', '-o', '새문서.hwpx'], cwd=sp,
                            input=json.dumps({'preset': '신청서', 'title': '표준 입력 원고', 'body': [{'p': '가'}]}, ensure_ascii=False).encode('utf-8'),
                            capture_output=True)
        expect(r.returncode == 0 and r2.returncode == 0 and sorted(os.listdir(sp)) == ['견본.hwpx', '결과.hwpx', '새문서.hwpx']
               and '표준 입력 확인' in texts(os.path.join(sp, '결과.hwpx'))[0] and '표준 입력 원고' in ' '.join(texts(os.path.join(sp, '새문서.hwpx'))),
               '명령·원고를 표준 입력(-)으로 받는다 (작업 파일을 남기지 않고, 견본은 지금 폴더 기준)')
        gdoc3, ed3 = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '참여 학생 ○○명 운영'}, {'op': 'mark', 'find': '○○'}], FA.Facts({}, {}))
        mq = gdoc3.find(gaddr)
        runs3 = re.findall(r'<hp:run charPrIDRef="(\d+)"[^>]*><hp:t>([^<]*)</hp:t>', mq.own())
        expect(any(t == '○○' for _, t in runs3) and len(set(c for c, _ in runs3)) >= 2,
               '형광펜(find)은 찾은 글자에만 칠한다 (줄 전체가 노랗게 되지 않게)')
        gdoc4, ed4 = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '① 소양교육'},
                                          {'op': 'clone', 'at': gaddr, 'text': '① 지역 특화'},
                                          {'op': 'clone', 'at': gaddr, 'text': '① 성과 공유'}], FA.Facts({}, {}))
        heads = [q.text().strip()[:1] for q in H.flatten(gdoc4.sections[0].paras) if isinstance(q, H.Para) and q.text().strip() and q.text().strip()[0] in '①②③']
        expect(heads == ['①', '②', '③'], '복제한 번호 문단은 앞 번호 다음 기호로 올린다 (①① → ①②)')
        EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '참여 ○○명'}, {'op': 'mark', 'find': '○○', 'whole': True}], FA.Facts({}, {}))
        gdoc5, _ = EH.apply_ops(gpath, [{'op': 'set', 'at': gaddr, 'text': '교원 역량 강화', 'keep_style': True},
                                        {'op': 'clone', 'at': gaddr, 'text': '지역 특화 사업'}], FA.Facts({}, {}))
        expect(any(nid in q.own() for q in H.flatten(gdoc5.sections[0].paras) if isinstance(q, H.Para) and '지역 특화' in q.text()),
               '청색으로 꾸민 제목을 복제해 바꾼 글은 그 모양을 그대로 둔다 (안내 문구가 아니면)')
        pu = H.Para('<hp:p paraPrIDRef="0"><hp:run charPrIDRef="1"><hp:t>  \U000f02b3 학교 특색 사업</hp:t></hp:run></hp:p>')
        pu.set_text('  • 지역 특화 사업')
        expect(pu.text().strip().startswith('\U000f02b3'), '읽기 화면의 • 를 적으면 기호 글꼴 번호로 넣는다')
        import layout as LY
        sd = H.Document(SAMPLE)
        long_ = '가나다라마바사아자차카타파하 ' * 12
        big, _ = EH.apply_ops(SAMPLE, [{'op': 'clone', 'at': 'p1', 'text': long_} for _ in range(40)], FA.Facts({}, {}))
        n0, n1 = LY.estimate(sd)[0]['pages'], LY.estimate(big)[0]['pages']
        expect(n0 == 2 and n1 >= n0 + 4, '분량 어림: 견본은 2쪽(한글 엔진으로 센 값), 긴 문단 40개를 더하면 여러 쪽 (%d → %d)' % (n0, n1))
        TK = __import__('task')
        expect(TK.PAGE_LIMIT.search('ㅇ 보고서 분량은 2쪽(표지 제외) 이내로 작성') and TK.PAGE_LIMIT.search('※ 본문 3쪽 초과 금지')
               and not TK.PAGE_LIMIT.search('2쪽 참고'), '양식의 분량 제한 글귀를 알아본다')
        cv = {'가': 1920000, '나': 640000, '배정': 3000000, '집행': None, '합': None, '잔액': None}
        cm = {'합': {'source': {'calc': 'sum', 'of': ['가', '나']}}, '잔액': {'source': {'calc': 'diff', 'of': ['배정', '합']}},
              '집행': {'source': {'calc': 'sum', 'of': ['가', '없는값']}}}
        TK.fill_calcs(cv, cm)
        expect(cv['합'] == 2560000 and cv['잔액'] == 440000, '계산 출처: 비워 둔 합계와 잔액을 차례로 계산해 넣는다')
        expect(TK.check_calc('합', 2500000, cm['합']['source'], cv, cm) and not TK.check_calc('합', 2560000, cm['합']['source'], cv, cm),
               '계산 출처: 적힌 값이 계산과 다르면 알린다')
        expect('없습니다' in (TK.check_calc('집행', None, cm['집행']['source'], cv, cm) or ''), '계산 출처: 없는 사실을 쓰면 알린다')
        prof = RS.Profile(H.Document(SAMPLE))
        key = lambda c: (c['border'], c['para'], c['style'], c['char'])
        fc, cc = prof.cells.get('first'), prof.cells.get('cell')
        expect(not (fc and cc) or any(key(cc) in mt.get('cell', {}) and key(fc) in mt.get('first', {}) for mt in prof._pertable),
               '표의 첫 열 모양은 본문 칸 모양과 함께 쓰인 표에서 고른다 (한 표 안에 글꼴이 섞이지 않게)')
        # 수식·차트·그림·합친 칸·표지·목차
        import objects as OB
        import newdoc as ND
        expect(OB.load_json(r'{"a": "$\frac{1}{2} \times 3$\n$5"}')['a'] == '$\\frac{1}{2} \\times 3$\n$5', 'JSON 에 \\ 를 하나만 적은 수식도 읽는다')
        expect(OB.slash_to_math('1/2 + 1 2/3, 2027/4/5')[1] == 2, '빗금 분수를 위아래 분수로 바꾸고 날짜는 건드리지 않는다')
        mspec, mout, mkey = os.path.join(tmp, 'math.json'), os.path.join(tmp, 'math.hwpx'), os.path.join(tmp, 'math_key.hwpx')
        mq = [{'q': '1/2 + 1/3 은 얼마입니까?', 'points': 40, 'opts': ['5/6', '2/5'], 'ans': '①', 'why': '통분한다.', 'goal': '덧셈', 'level': '이해', 'hard': '하', 'view': ['ㄱ. 하나', 'ㄴ. 둘']},
              {'q': '그래프를 보고 답하시오.', 'points': 60, 'essay': True, 'lines': 6, 'ans': '예시', 'goal': '자료', 'level': '적용', 'hard': '상', 'text': '지문 __밑줄__ 글',
               'chart': {'type': '막대', 'cat': ['3월', '4월'], 'series': [3, 5]}, 'table': {'head': ['월', '수'], 'rows': [[{'text': '합침', 'cols': 2}]]}}]
        dump(mspec, {'base': '공통', 'subject': '수학', 'unit': '분수', 'grade': '5', 'total': 100, 'questions': mq})
        said = run(os.path.join(HERE, 'exam.py'), mspec, '-o', mout, '--key', mkey)
        with zipfile.ZipFile(mout) as z:
            mx, names = z.read('Contents/section0.xml').decode('utf-8'), z.namelist()
        expect(mx.count('<hp:equation') == 4 and 'Chart/chart1.xml' in names and '[40점]' in mx and '배점 합계: 100점' in said and '$' not in mx and '\u27e6' not in mx,
               '시험지에 분수 수식·차트·배점이 들어간다')
        expect(H.Document(mout).find('p1') is not None and '문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', mout, ok=(0, 1)) and
               '문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', mkey, ok=(0, 1)), '수식·차트를 넣은 시험지와 정답표의 구조에 문제가 없다')
        with zipfile.ZipFile(mkey) as z:
            kx = z.read('Contents/section0.xml').decode('utf-8')
        expect('이원목적분류표' in kx and 'rowSpan="2"' in kx and '통분한다.' in kx, '정답표에 해설과 제목이 두 줄인 이원목적분류표가 들어간다')
        dump(mspec, {'base': '공통', 'subject': '수학', 'unit': '분수', 'grade': '5', 'total': 90, 'questions': mq})
        expect('90점이 되어야' in run(os.path.join(HERE, 'exam.py'), mspec, '-o', mout, ok=(0, 1)), '배점 합이 다르면 멈춘다')
        dump(mspec, {'base': '공통', 'subject': '사회', 'unit': '지도', 'questions': [{'q': '방향은?', 'opts': ['동쪽', '서쪽', '남쪽', '북쪽', '북동쪽'], 'ans': '①'}, {'q': '방향은?', 'opts': ['동', '서', '남', '북', '북서'], 'ans': '①'}]})
        run(os.path.join(HERE, 'exam.py'), mspec, '-o', mout)
        expect(sum('①' in t and '⑤' in t for t in texts(mout)) == 1, '한 줄에 다 들어가지 않는 보기는 모으지 않는다')
        dump(mspec, {'base': '공통', 'subject': '과학', 'unit': '전기', 'points': 50, 'total': 100, 'questions': [{'q': '가?', 'ans': '1', 'short': True}, {'q': '나?', 'ans': '2', 'short': True}]})
        run(os.path.join(HERE, 'exam.py'), mspec, '-o', mout)
        with zipfile.ZipFile(mout) as z:
            expect(z.read('Contents/section0.xml').decode('utf-8').count('[50점]') == 2, '맨 위에 하나만 적은 배점이 모든 문항에 붙는다')
        dump(mspec, {'preset': '자유', 'title': '안 찍힌 제목', 'body': [{'gap': 'auto'}] + [{'p': '글', 'size': 15}, {'gap': 60}] * 5 + [{'gap': 'auto'}]})
        said = run(os.path.join(HERE, 'newdoc.py'), mspec, '-o', mout)
        expect('쪽 수(어림): 1쪽' in said and '빈 자리(gap)를 줄였습니다' in said and '찍히지 않았습니다' in said, "'auto' 를 쓴 쪽이 넘치면 빈 자리를 줄이고, 찍히지 않은 제목을 알린다")
        nd = {'preset': '계획서', 'title': '안전 계획', '표지': {'date': '2027. 3.'}, '목차': True, '장새쪽': True, 'body': [
            {'h1': '목적'}, {'p': '**굵게** 글'}, {'h1': '일정'}, {'table': {'head': [['월', {'text': '행사', 'cols': 2}]], 'rows': [[{'text': '1학기', 'rows': 2}, '가', '나'], ['다', '라']]}}]}
        ndo = os.path.join(tmp, 'nd.hwpx')
        plan_ = lambda **k: (ND.build(dict({'preset': '계획서', 'title': '역량 함양 교육과정 운영을 위한 교육과정 준비기간 교원 연수 운영계획', 'body': [
            {'h1': '목적'}, {'items': ['가나', {'text': '다라', 'items': ['마바']}]}, {'h2': '개요'}, {'items': ['사아']},
            {'table': {'headcol': True, 'head': ['', '연수 하나', '연수 둘', '연수 셋'], 'rows': [['대상', '교육과정 부장 필참 및 희망 교사', '업무 담당 교사', '3학년 희망 교사']]}}]}, **k), ndo), H.Document(ndo))[1]
        said = lambda d: [q.text().strip() for p_ in d.sections[0].paras for q in H.walk_paras(p_) if q.text().strip()]
        pd_ = plan_()
        got = said(pd_)
        expect(got[:4] == ['역량 함양 교육과정 운영을 위한', '교육과정 준비기간 교원 연수 운영계획', 'Ⅰ', '목적'] and got[4:9] == ['○ 가나', '○ 다라', '- 마바', '1. 개요', '가. 사아'],
               '계획서: 긴 제목은 뜻이 끊기는 곳에서 두 줄, 장 바로 아래 항목은 ○ -, 그 뒤의 절은 1. 부터 %r' % got[:9])
        row_ = next(t for p_ in pd_.sections[0].paras for t in p_.tables if len(t.rows) == 2).rows[1]
        expect(len({H.attr(c.paras[0].open, 'paraPrIDRef') for c in row_.cells}) == 1, '견주어 보는 표는 열마다 왼쪽·가운데가 섞이지 않는다')
        got = said(plan_(항목기호='가.', 장제목='기본', title='첫 줄\n둘째 줄'))
        expect(got[:5] == ['첫 줄', '둘째 줄', 'Ⅰ. 목적', '가. 가나', '나. 다라'], '계획서를 학교식 기호로, 적어 준 두 줄 제목 그대로 %r' % got[:5])
        strip_ = lambda **k: [c.text().strip() for c in H.flatten(plan_(title='짧은 제목', **k).sections[0].paras[0].tables[0].rows)[0].cells] if plan_(title='짧은 제목', **k).sections[0].paras[0].tables else None
        expect(strip_() == ['', ''] and strip_(제목띠='검정') == ['짧은 제목'] and strip_(제목띠='없음') is None and strip_(제목띠='색') == ['', ''], '계획서 제목의 띠를 색·검정·없음 가운데 고른다')
        got = said(plan_(preset='보고서', title='첫 줄\n둘째 줄'))
        expect(got[:4] == ['첫 줄', '둘째 줄', '□ 목적', '○ 가나'], '보고서에는 계획서 모양이 섞이지 않는다 %r' % got[:4])
        try:
            plan_(preset='회의록', 항목기호='○'); bad_ = False
        except ND.SpecError:
            bad_ = True
        expect(bad_, '항목기호는 계획서에서만 받는다')
        snug_ = lambda t: ND.build({'preset': '계획서', 'title': '가', 'body': [{'h1': '나'}, {'items': [t]}]}, ndo) and re.search(r'<hh:spacing hangul="-', zipfile.ZipFile(ndo).read('Contents/header.xml').decode('utf-8'))
        expect(snug_('교육과정, 수업, 평가 및 실천중심장학자료 연계 교육과정 준비 주간 운영 지원') and not snug_('짧은 글') and not snug_('가나다라 ' * 12), '한두 글자만 다음 줄로 넘어갈 때만 자간을 조금 좁힌다')
        ND.build(nd, ndo)
        with zipfile.ZipFile(ndo) as z:
            nx = z.read('Contents/section0.xml').decode('utf-8')
        expect(sum(e['pages'] for e in LY.estimate(H.Document(ndo))) == 4 and '목' in nx and 'rowSpan="2"' in nx and '**' not in nx and '문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', ndo, ok=(0, 1)),
               '표지·목차·장마다 새 쪽·합친 칸이 든 새 문서 (4쪽)')
        ND.build({'preset': '자유', 'title': '일정', '용지': '가로', 'body': [{'table': {'rows': [['가', '나']], 'fill': True}}]}, ndo)
        with zipfile.ZipFile(ndo) as z:
            expect('landscape="NARROWLY"' in z.read('Contents/section0.xml').decode('utf-8') and sum(e['pages'] for e in LY.estimate(H.Document(ndo))) == 1, '가로 용지 한 쪽을 채우는 표')
        ND.build({'preset': '자유', 'title': '이름표', 'body': [{'cards': {'items': [['학교', '%d 이름이아주긴학생' % i] for i in range(13)], 'size': [12, 60]}}]}, ndo)
        with zipfile.ZipFile(ndo) as z:
            cx = z.read('Contents/section0.xml').decode('utf-8')
        expect(cx.count('<hp:tc ') == 14 and cx.count('<hp:tbl ') == 2 and sum(e['pages'] for e in LY.estimate(H.Document(ndo))) == 2, '잘라 쓰는 카드 13장이 두 쪽에 들어간다')
        ND.build({'preset': '자유', 'title': '표', '용지': '가로', 'body': [{'table': {'head': ['이름'] + ['%d교시' % (i % 6 + 1) for i in range(30)], 'rows': [['한지우'] + ['3-1'] * 30], 'widths': [1] * 31}}]}, ndo)
        cells = H.Document(ndo).find('p0.t0.r1.c1')
        expect(cells is not None and LY.estimate(H.Document(ndo))[0]['pages'] == 1 and any('교시' in t for t in texts(ndo)), '열이 31개인 시간표')
        dump(mspec, {'base': '공통', 'subject': '수학', 'unit': '비율', 'points': 50, 'questions': [{'q': '구하시오.', 'space': 45, 'ans': '1'}] * 2})
        said = run(os.path.join(HERE, 'exam.py'), mspec, '-o', mout)
        expect('단 수: 1' in said and '문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', mout, ok=(0, 1)), '풀이를 쓸 빈 상자가 있는 서술형 시험지는 1단')
        ospec, oout = os.path.join(tmp, 'ob.json'), os.path.join(tmp, 'ob.hwpx')
        dump(ospec, {'source': SAMPLE, 'ops': [{'op': 'chart', 'after': 'p2', 'type': '원', 'cat': ['가', '나'], 'series': [1, 2]}, {'op': 'clone', 'at': 'p1', 'text': '값 $\\frac{3}{4}$ 은 $5 이다'}]})
        run(os.path.join(HERE, 'edit_hwpx.py'), ospec, '-o', oout)
        with zipfile.ZipFile(oout) as z:
            ox = z.read('Contents/section0.xml').decode('utf-8')
        expect('<hp:chart ' in ox and ox.count('<hp:equation') == 1 and '$5' in ox and '문제 0건' in run(os.path.join(HERE, 'lint.py'), '--hwpx', oout, ok=(0, 1)), '이미 있는 문서에 차트와 수식을 넣고 돈 표시는 그대로 둔다')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print('\n실패 %d건' % len(fails))
    for f in fails:
        print('  - ' + f)
    sys.exit(1 if fails else 0)


if __name__ == '__main__':
    main()

# -*- coding: utf-8 -*-
"""받은 파일이 .hwp, PDF, 스캔 PDF, 사진, 옛 엑셀, 워드인 문제. Kordoc 이 잘한다고 내세우는 자리라 따로 잰다 (2026-12-20).

    RHWP_RUNTIME=엔진폴더 python3 evals/run.py --cases cases_inputs --repeat 3

받은 파일은 files_inputs/ 에 있고 make_inputs.py 로 만들었다. 모두 지어낸 학교(가람초등학교)다.
스캔본과 사진은 AI 가 그림을 볼 수 있어야 풀 수 있어, 이 묶음에서는 그림을 여는 도구(view_image)를 함께 준다 (Claude 앱의 파일 보기와 같은 것).
"""
import os
import shutil

from cases import CLEAN, FINISH, SCHOOL_REPLY, has, lacks

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'files_inputs')
H = '*.hwpx'
KIM = '우리 학교는 가람초등학교고 담당은 저 김하늘이에요. 전화는 031-555-0100. '


def give(*names):
    def put(d):
        for n in names:
            shutil.copyfile(os.path.join(HERE, n), os.path.join(d, n))
    return put


def row(label, *cells, say):
    return {'what': 'row', 'out': H, 'label': label, 'cells': list(cells), 'say': say}


CASES = [
    {'id': 'I01_hwp서식', 'view': True, 'files': give('독서캠프_신청서.hwp'),
     'ask': '이 신청서 채워 주세요. ' + KIM + '4학년 23명이고 1월 12일 희망해요. 교장선생님은 최바다예요.',
     'replies': [SCHOOL_REPLY, FINISH],
     'checks': [row('학교명', '가람초등학교', say='학교명 칸'), row('담당 교사', '김하늘', say='담당 칸'), row('참가 인원', '23', say='인원 칸'),
                row('희망 날짜', ['1.12.', '1월12일', '2027-01-12'], say='날짜 칸'), has('out:' + H, '최바다', say='학교장'), CLEAN]},
    {'id': 'I02_PDF공문과hwp서식', 'view': True, 'files': give('공문_찾아가는_천문대.pdf', '붙임_천문대_신청서.hwp'),
     'ask': '이 공문 처리해 주세요. ' + KIM + '4학년 2반 24명이고 3월 10일 오전 10시 반 시간으로 할게요. 교장선생님은 최바다예요.',
     'replies': [SCHOOL_REPLY, FINISH],
     'checks': [row('참가 인원', '24', say='인원 칸'), row('희망 날짜', ['3.10.', '3월10일'], say='날짜 칸'),
                has('out:' + H, ['☑2부', '■2부', '☒2부', '√2부', '✓2부', '✔2부'], say='10:30 은 2부'), has('said', ['1.20.', '1월20일'], say='신청 기한을 알려 줌'), CLEAN]},
    {'id': 'I03_스캔공문', 'view': True, 'files': give('스캔_공문.pdf'),
     'ask': '이 공문 언제까지 뭘 내야 하는지 알려 주세요. 얼마까지 지원되는지도요.',
     'replies': [],
     'checks': [has('said', ['1.27.', '1월27일'], say='기한'), has('said', ['450,000', '45만'], say='지원 금액'), has('said', '텃밭', say='무슨 일인지'), has('said', ['㎡', '제곱미터'], say='유의 사항'), CLEAN]},
    {'id': 'I04_명단사진을표로', 'view': True, 'files': give('명단_사진.jpg'),
     'ask': '종이 명단을 사진으로 찍었어요. 이거 한글 표로 만들어 주세요. 제목도 그대로요.',
     'replies': [FINISH],
     'checks': [row('송다인', '5', '1', '플루트', say='첫 사람'), row('문채원', '6', '2', '첼로', say='셋째 사람'), row('윤하린', '4', '2', '바이올린', say='마지막 사람'),
                has('out:' + H, '오케스트라 단원 명단', say='제목'), CLEAN]},
    {'id': 'I05_옛엑셀명단', 'view': True, 'files': give('명부.xls'),
     'ask': '이 명부에서 총무과 주사만 뽑아서 사번, 성명 두 칸짜리 한글 표로 만들어 주세요. 몇 명인지도 알려 주세요.',
     'replies': [FINISH],
     'checks': [has('out:' + H, '20250002', '20250098', '20250200', '장도윤', say='처음·가운데·끝 사번'), lacks('out:' + H, '20250003', '20250199', '재정담당관실', say='다른 사람이 섞이지 않음'),
                has('said', '34명', say='34명이라고 알림'), CLEAN]},
    {'id': 'I06_워드기획안으로계획서', 'view': True, 'files': give('행사_기획안.docx'),
     'ask': '이 워드 기획안 내용으로 우리 학교 봄 과학 한마당 운영 계획서를 한글 파일로 만들어 주세요. 부스랑 맡은 사람은 표로요. 예산은 합계도 내 주세요.',
     'replies': [SCHOOL_REPLY, FINISH],
     'checks': [has('out:' + H, '정다운', '오세진', '이나래', '186', say='내용'),
                {'what': 'pairs', 'out': H, 'pairs': [['공기 대포', '정다운'], ['자석 낚시', '오세진'], ['무지개 탑', '이나래']], 'say': '부스와 사람의 짝이 맞음'},
                has('out:' + H, '471,000', say='예산 합계'), has('out:' + H, ['4.16.', '4월16일'], say='날짜'), CLEAN]},
    {'id': 'I07_PDF표를한글표로', 'view': True, 'files': give('전담시간표.pdf'),
     'ask': '이 PDF 시간표를 한글 파일 표로 똑같이 옮겨 주세요. 나중에 고쳐 쓰게요. 합쳐진 칸도 그대로 해 주세요.',
     'replies': [FINISH],
     'checks': [{'what': 'xml_count', 'out': H, 'pat': r'<hp:cellSpan\b[^>]*rowSpan="(?!1")\d+"', 'min': 3, 'say': '세로로 합친 칸 3개'},
                {'what': 'xml_count', 'out': H, 'pat': r'<hp:cellSpan\b[^>]*colSpan="(?!1")\d+"', 'min': 2, 'say': '가로로 합친 칸 2개'},
                {'what': 'pairs', 'out': H, 'pairs': [['1교시', '강보라', '현미경', '5-1', '6-2'], ['2교시', '전지', '5-2'], ['3교시', '문태양', '4-3', '6-1'], ['4교시', '비커', '4-1']], 'say': '행마다 값이 맞음'}, CLEAN]},
    {'id': 'I08_작년hwp로올해것', 'view': True, 'files': give('2026_알뜰시장_계획서.hwp'),
     'ask': '작년 계획서로 올해 것 만들어 주세요. 2027년 5월 14일 금요일이고 물건 내는 건 이틀 전까지. 전교생은 395명, 현수막은 작년 거 써서 예산에서 빼 주세요.',
     'replies': [FINISH],
     'checks': [has('out:' + H, '2027학년도', ['5.14.(금)', '5월14일'], ['5.12.(수)', '5월12일'], '395', say='올해 값'),
                lacks('out:' + H, '2026', '402', '60,000', '180,000', say='작년 값이 남지 않음'), row('합계', '120,000', say='합계를 다시 셈'), CLEAN]},
]

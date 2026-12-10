# hwpxin

한글(HWPX) 문서를 읽고, 채우고, 고치는 스킬입니다. 한국의 교사가 학교 문서 일을 덜 수 있게 만들었습니다.

A skill for Korean Hangul (HWPX) documents: it reads a document, fills in forms, edits text and tables, and keeps dates, amounts and names consistent across several documents. It is written for teachers in Korean schools.

## 하는 일

- 받은 서식(신청서, 계획서, 보고서, 명부)의 칸 채우기
- 작년 문서를 견본으로 올해 문서 만들기
- 공문과 붙임을 읽고 할 일 정리, 회신 글 준비
- 한글에서 사람이 고친 내용을 다른 문서에 반영하기
- 날짜의 요일, 금액의 한글 표기, 표의 합계 검산
- 예전 형식(.hwp)을 .hwpx 로 바꾸기. PDF·워드·파워포인트·옛 엑셀은 읽기만 합니다.

## 쓰는 법

문서 파일을 주고 말로 부탁합니다. 예: "이 양식 채워 줘", "작년 계획서로 올해 것 만들어 줘", "이 공문 뭐 해야 돼?"

## 이 플러그인이 실행하는 것과 보내는 것

- `skills/hwpxin/scripts/` 의 Python 스크립트를 실행합니다. Python 표준 라이브러리만 쓰며, 따로 설치하는 것이 없습니다 (Python 3.8 이상).
- 사용자가 준 문서 파일을 읽고, 결과 파일을 사용자의 작업 폴더에 씁니다. 원본 파일은 바꾸지 않습니다.
- 인터넷에 아무것도 보내지 않고, 아무것도 받아 오지 않습니다. 네트워크를 쓰는 코드가 없습니다.
- 개인 정보를 모으거나 저장하지 않습니다. 주민등록번호·생년월일·개인 전화번호 칸은 채우지 않고 사용자가 직접 적도록 남깁니다.
- 훅(hooks)과 MCP 서버가 없습니다. 스킬 하나만 들어 있습니다.
- `skills/hwpxin/assets/` 와 `examples/` 의 .hwpx 파일은 견본 양식입니다 (지어낸 학교 이름을 씁니다).

## 한계

화면을 보지 못하므로 줄 넘침과 쪽 나뉨은 한글에서 확인해야 합니다. 암호가 걸린 문서와 스캔한 그림 문서는 다루지 못합니다.

## 라이선스

MIT. 본 제품은 한글과컴퓨터의 HWP 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.

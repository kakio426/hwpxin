# hwpxin 현재 기능 목록 (소스 기준, 2026-12-10 조사)

조사 방법: `~/hwpx/plugins/hwpxin/skills/hwpxin/` 의 스크립트 18개(약 7,400줄)와 SKILL.md, references/*.md, README.md, package.py, benchmarks 를 읽고 `--help` 와 `selftest.py` 를 실행했다. 아무 파일도 고치지 않았다. 아래 출처 표기에서 `S/` 는 `~/hwpx/plugins/hwpxin/skills/hwpxin/`, `R/` 은 `~/hwpx/` 를 뜻한다. 줄 번호는 조사 시점 기준이다.

버전·규모: plugin.json 기준 1.0.0, MIT. 배포 zip(`R/dist/hwpxin.zip`)은 파일 31개, 약 478KB. git 커밋 6개.

## 1. 스크립트마다 무엇을 하나 (명령, 하위 명령, 편집 명령 전부)

### Takeaway
실행 진입점은 7개(read_hwpx, edit_hwpx, task, lint, merge, exam, form)와 시험용 2개(selftest, corpus_test)이고, 나머지 9개는 라이브러리다. 편집 명령(op)은 HWPX 용 17종과 엑셀 용 2종(set, clear)이다.

### Cited Findings

**진입점 (CLI)**

- `read_hwpx.py` (288줄): 문서를 주소 붙은 개요로 출력. 옵션 `--full`(표의 모든 칸·글상자), `--at 주소…`(글자 칸 번호까지 자세히), `--section N`, `--find 글자…`(칸이면 오른쪽·아래 칸도 표시), `--facts`(찾은 곳을 facts.json 출처 뼈대 JSON 으로), `--diff 다른.hwpx`(두 문서의 글자 차이. 글자 모양·표 짜임은 보지 않음), `--form`(채울 칸·체크·누름틀·합계 검산), `--task 폴더 --doc N`(업무 폴더의 받은 공문 읽기), `--width`. — `S/scripts/read_hwpx.py:183-196`, diff 는 `:224-248`
- `edit_hwpx.py` (852줄): 명령 JSON 으로 견본을 고쳐 새 파일로 저장. 인자 `ops`, `-o`, `--source`, `--facts`, `--keep-meta`, `--max-untouched`. 견본과 결과가 같은 파일이면 거부. 결과로 op 횟수, unfilled, unused_facts, 손대지 않은 원본 글자 목록(숫자 든 곳은 `!`)을 출력. — `S/scripts/edit_hwpx.py:799-848`
- `task.py` (1,133줄): 하위 명령 6개 `init`, `check`, `build`, `sync`, `pack`, `unpack`. — `S/scripts/task.py:1093-1123`
  - `init --inbound … [--dir] [--title] [--school] [--relative]`
  - `check [폴더]`
  - `build [폴더] [--force] [--all]`
  - `sync [폴더] [--apply] [--prefer file|facts] [--trust-date]`
  - `pack [폴더] [-o]`, `unpack 묶음.zip [고친파일…] [--dir] [--as 올린이름=결과물이름]`
- `lint.py` (213줄): `--ops 명령.json [--facts]`(명령에 직접 적은 날짜·시각·금액 표기, 주민등록번호 모양, 빈칸), `--hwpx 파일`(구조 검사), `--letter 글.txt`(공문 작성 규칙). 문제 있으면 종료 코드 1. — `S/scripts/lint.py:174-209`
- `merge.py` (195줄): 명단별 개인 문서. 인자 `template roster -o 폴더 [--name] [--sheet] [--header] [--where 열=값] [--ops] [--combine 합본.hwpx]`. — `S/scripts/merge.py:123-134`
- `exam.py` (259줄): 문항 JSON → 시험지와 정답표. 인자 `spec -o 시험지.hwpx [--key 정답표.hwpx]`. 내부에서 `edit_hwpx.py` 를 subprocess 로 호출. — `S/scripts/exam.py:221-252`
- `form.py` (390줄): `form.py 서식.hwpx [--json]`. `read_hwpx.py --form` 과 같음. — `S/scripts/form.py:1-9`

**라이브러리**

- `hwpxlib.py` (884줄): 문서 모델. XML 을 파서로 다시 직렬화하지 않고 원본 문자열을 문단·표·행·칸으로 잘라 두었다가 손댄 부분만 바꿔 이어 붙임. 주소 체계 `p`(문단) `s`(구역) `t`(표) `r`(행) `c`(칸) `k`(열) `x`(글상자·머리말·꼬리말). 주소는 언제나 원본 기준. `Document.find`, `find_label`(near), `save`. — `S/scripts/hwpxlib.py:1-17, 628-856`
- `tablelib.py` (1,194줄): 표 격자 계산(`Layout`), 행·행 묶음 삽입/삭제, 열 삽입/삭제, 병합, 분할, 새 표(`build_table`), 행 정렬(`sort_rows`), 글자 정렬, 오른쪽 점선 탭, 쪽 묶기(keep with next) 문단 모양. 원칙은 "새 표·칸을 처음부터 그리지 않고 문서의 것을 복제". — `S/scripts/tablelib.py:1-9`
- `ziprw.py` (96줄): 바뀐 zip 항목만 새로 압축하고 나머지는 원본의 압축 바이트를 그대로 옮김. — `S/scripts/ziprw.py:1-6`
- `docmerge.py` (339줄): 다른 문서의 문단 가져오기(글자 모양·문단 모양·테두리·글꼴·그림 정의를 받는 문서 header.xml 로 옮기고 번호 재배정), 그림 파일 추가(`add_binary`), 그림 크기 읽기, 그림 바꾸기(`put_image`). — `S/scripts/docmerge.py:1-6, 249-339`
- `facts.py` (374줄): `{{이름|형식}}` 치환과 포매터, 역변환(`unformat`), 요일·금액 한글 표기 검산(`verify_text`), 민감 항목 처리. — `S/scripts/facts.py:1-24, 198-262, 338-374`
- `form.py`: 위 CLI 겸 라이브러리. `scan`(빈 칸·체크·누름틀·글줄 속 빈자리·빗금 나열), `sums`(세로 합계·행 끝 계), `across`(배정액 − 집행액 = 잔액, 단가 × 수량 = 금액). — `S/scripts/form.py:92-150, 177-240`
- `gonmun.py` (130줄): 공문 본문 규칙 검사. — `S/scripts/gonmun.py:1-9`
- `layout.py` (107줄): 한글이 저장한 줄 배치 기록(linesegarray)으로 쪽수·쪽 끝 홀로 남은 제목·한 쪽 넘는 표 추정. 렌더링 아님. — `S/scripts/layout.py:1-8, 49-86`
- `odt.py` (38줄): ODT 의 content.xml 에서 글자가 든 문단만 p0, p1… 로 읽기. 읽기 전용. — `S/scripts/odt.py:1-33`
- `xlsx.py` (169줄): XLSX 칸 읽기와 값 채우기. 서식 번호는 유지, 수식 칸과 서식에 없는 행은 거부. — `S/scripts/xlsx.py:1-5` 및 `set` 의 오류 문구
- `selftest.py` (433줄), `corpus_test.py` (323줄): 5번 항목 참고.

**HWPX 편집 명령 17종** (허용 키는 `S/scripts/edit_hwpx.py:733-751` 의 표에서 그대로)

| op | 하는 일 | 받는 키 |
|---|---|---|
| `set` | 문단·칸·행에 글자 넣기 | at, near, side, text, runs, cells, keep_style |
| `replace` | 문단·칸의 일부 글자만 바꾸기 | at, near, side, find, text |
| `check` | □→■, ☐→☑ 선택 표시 | at, near, side, choose, mark, keep_others |
| `pick` | 빗금 나열에서 고른 항목만 남기기 | at, near, side, choose |
| `clone` | 문단·행·행 묶음·열 복제 | at, to, after, before, as, text, runs, cells, rows, grow |
| `fill` | 문단 범위·행 범위를 목록 개수에 맞추기 | from, to, items, rows |
| `keep` | 범위만 남기기 / 다음 문단과 쪽 묶기 | from, to, at, with_next, lines |
| `delete` | 문단·행·열·구역·문단 안의 표 하나 삭제 | at, from, to, grow |
| `merge` | 칸 병합 | from, to |
| `split` | 병합 풀기 / 칸 나누기 | at, rows, cols |
| `table` | 새 표 (문서의 표 모양을 빌림, 또는 `like: "basic"`) | after, before, rows, cols, like, head, widths, cells, as |
| `sort` | 표 행 정렬 (수·날짜·가나다), 번호 다시 매기기 | from, to, by, desc, renumber |
| `align` | 가로 정렬, 표 칸 세로 정렬 | at, near, side, align, valign, head |
| `import` | 다른 HWPX 의 최상위 문단 범위 가져오기 | source, from, to, after, before, ops, page_break, column_break, as |
| `image` | 기존 그림 바꾸기 / 그림 문단 복제해 바꾸기 / 그림 빼기 | at, like, after, before, file, width, as, remove |
| `columns` | 구역의 단 수 바꾸기 (1~8) | count, section |
| `tabstop` | 문단에 오른쪽 끝 점선 탭 | at, pos, inset, leader |

- 모르는 키가 있으면 쓸 수 있는 키 목록과 함께 거부한다. — `S/scripts/edit_hwpx.py:752-753`
- 명령 파일 최상위 키: `source`, `facts`, `ops`, `keep_header`. — `S/scripts/edit_hwpx.py:809-828`
- `set` 으로 칸을 통째 채울 때 자동 동작 두 가지: `(인)`·`(서명)`·`(직인)` 표시를 남기고 그 앞에 넣기, 색·기울임 안내 문구의 글자 모양 대신 같은 표의 보통 글자 모양 쓰기. — `S/references/ops.md` "칸에 글자를 넣을 때 자동으로 하는 일", 출력은 `S/scripts/edit_hwpx.py:835-838`

**엑셀 편집 명령 2종** (업무 폴더 `build` 안에서만): `{"op":"set","at":"B3","text":…}`, `{"op":"clear","from":"A5","to":"K24"}`. 그 밖의 op 는 거부. — `S/scripts/task.py:453-491`

**값 형식 16종**: date, dateday, md, longdate, longday, longdayfull, kmd, time, datetime, num, won, money, cheonwon, dday, plain, (없음=자동). — `S/SKILL.md` "사실과 형식" 표, `S/scripts/facts.py:166-196`

### Inferences
- 편집기는 "기존 문서를 고친다" 한 가지 모델뿐이다. 빈 문서에서 시작하는 생성 경로는 코드에 없다(견본 `source` 가 없으면 `edit_hwpx.py` 가 종료한다: `S/scripts/edit_hwpx.py:814-815`).
- SKILL.md 의 "편집 명령 한눈에"에는 `tabstop` 이 예시 JSON 에 없고 references/ops.md 에만 있다. 문서와 코드의 op 목록은 일치한다(17종).

### Gaps
- `hwpxlib.py` 의 문단 분해는 `<hp:tbl>` 과 `<hp:subList>` 만 따로 떼어 낸다(`CONTAINER_RE`, `S/scripts/hwpxlib.py:25`). 각주·미주·메모 안의 글자가 `x` 주소로 읽히는지, 수식(`hp:equation`) 스크립트가 글자로 나오는지는 실제 문서로 확인하지 않았다. `read_hwpx.py` 는 수식·그림·누름틀·도형이 있다는 표시만 붙인다(`S/scripts/read_hwpx.py:37-47`).
- `tablelib.py` 와 `task.py` 의 `align`·`match_tpl` 내부(약 1,500줄)는 함수 목록과 문서 설명으로만 확인했고 줄 단위로 읽지 않았다.

## 2. 읽는 형식과 거부하는 형식

### Takeaway
읽는 것은 HWPX(구조까지), ODT(글자만), XLSX(칸 값만)이고 명단용으로 CSV·JSON 을 더 받는다. .hwp 와 PDF 는 파일 첫 바이트로 알아보고 한국어 안내 문장과 함께 거부한다.

### Cited Findings
- HWPX: 문단·표·행·칸·글상자·머리말·꼬리말 구조까지 읽고 쓴다. — `S/scripts/hwpxlib.py:1-17`
- ODT: 업무관리시스템에서 내려받은 공문 본문용. 글자 있는 문단만, 주소는 `p0…`. 읽기 전용. 표 구조는 읽지 않는다. — `S/scripts/odt.py:1-33`
- XLSX: 값이 있는 칸의 (주소, 값, 수식 여부). 주소 `B3` 또는 `시트이름!B3`. 값 채우기 가능, 행 추가·수식 변경 불가. 옛 `.xls` 나 암호 걸린 파일은 "XLSX 파일이 아닙니다 … .xlsx 로 다시 저장해 주세요" 로 거부. — `S/scripts/xlsx.py:44-48` 및 `set` 오류 문구, `S/SKILL.md` "한계"
- 명단(merge.py): `.xlsx`, `.csv`(UTF-8 BOM·CP949 자동 판별), `.json`(객체 배열). — `S/scripts/merge.py:35-78`
- 그림 파일(image op): PNG, JPEG, GIF, BMP. 크기를 직접 파싱. — `S/scripts/docmerge.py:268-290`
- `.hwp` 거부: 첫 바이트가 `D0 CF 11 E0`(OLE)면 "예전 형식(.hwp)의 한글 문서입니다. 이 도구는 .hwpx 만 다룹니다. 한글에서 열어 … (*.hwpx) 로 바꿔 저장한 뒤 그 파일을 주세요." — `S/scripts/hwpxlib.py:640-642`
- PDF 거부: 첫 바이트가 `%PDF` 면 "PDF 파일입니다. 이 도구는 한글 문서(.hwpx)만 다룹니다." — `S/scripts/hwpxlib.py:643-644`
- 그 밖의 거부: 빈 파일, zip 이 아닌 파일(확장자만 .hwpx), 손상된 zip, MS 오피스 문서(`word/`·`xl/`·`ppt/` 항목이 있으면 "한글 문서가 아니라 MS 오피스 문서입니다"), 암호 문서(manifest.xml 에 `encryption-data`), 본문 구역이 없는 파일, 클라우드에만 있어 읽지 못하는 파일. 모두 Traceback 없이 한 문장. — `S/scripts/hwpxlib.py:635-675`
- `task.py init` 은 확장자가 .hwpx/.odt/.xlsx 가 아니면 ".hwp 는 한글에서 다른 이름으로 저장 → HWPX 로" 안내와 함께 멈춘다. — `S/scripts/task.py:206-207`
- 자체 시험 9번이 열지 못하는 파일의 안내 문구를 확인한다. — `S/scripts/selftest.py:217-226`
- 문서로도 명시: "`.hwp` 와 PDF 는 다루지 못한다. `.hwpx` 만 된다. 암호가 걸린 문서, 배포용으로 잠긴 문서도 열지 못한다. 스캔한 그림으로 된 서식은 글자를 읽지 못한다." — `S/SKILL.md` "한계", `R/README.md` "안 되는 것"

### Inferences
- DOCX·PPTX 는 "MS 오피스 문서"로 분류되어 거부될 뿐, 읽는 코드는 없다.
- 배포용 잠금 문서는 문서에 "열지 못한다"고 적혀 있으나, 코드에서 따로 판별하는 분기는 보지 못했다. 본문 구역을 UTF-8 로 풀지 못할 때의 일반 오류("손상·암호화된 파일")로 떨어질 것으로 보인다.

### Gaps
- ODT 안의 표(공문 본문에 표가 든 경우)가 문단 글자로 얼마나 온전히 나오는지 실제 파일로 확인하지 않았다.

## 3. 작업 흐름 수준의 기능

### Takeaway
hwpxin 의 고유한 부분은 편집기보다 업무 폴더 흐름이다. 값을 사실 파일 한 곳에 두고(출처 인용 포함), 문서를 거기서 만들고, 사람이 한글에서 고친 값을 되받아 다른 문서로 전파한다.

### Cited Findings
- **업무 폴더**: `task.json`, `facts.json`, `ops/*.json`, `text/*.txt`, `out/`, `record/`. — `S/references/task.md` 첫 블록, `S/scripts/task.py:11-17`
- **학교 정보 파일**(`학교정보.json`): 여러 업무가 함께 쓰는 값. 뼈대 키 10개(학교명, 학교_주소, 학교_전화, 학교장, 교감, 담당자, 담당자_직위, 학급수, 학생수, 교원수). `init` 이 공문 폴더에서 위로 5단계까지 찾는다. — `S/scripts/task.py:59-60, 218-229`
- **출처 인용이 붙은 facts.json**: 값마다 `source: {doc, at, quote}` 또는 `"user"`. `kind` 는 `deadline`, `sensitive`. — `S/references/task.md` "facts.json"
- **check (출처 대조)**: (1) `quote` 가 공문의 `at` 자리에 글자 그대로 있는지(빈칸·줄바꿈 무시), (2) 값이 인용문 안에 실제로 있는지(날짜·수의 여러 표기 인식), (3) 민감 항목에 값이 들어 있으면 문제, (4) 기한까지 남은/지난 날수, (5) 받은 공문 모든 문단의 `날짜(요일)` 과 `금…원(금…원)` 검산, (6) 공문 값을 사용자가 고친 경우 알림. — `S/scripts/task.py:299-363`
- **build**: check 통과 뒤 `ops/*.json` 마다 `out/이름.hwpx` 와 `record/이름.json` 생성, `.xlsx` 견본이면 `out/이름.xlsx`, `text/*.txt` 로 글 결과물 생성. 보고 항목: unfilled, fill_by_hand, unused_facts, sum_mismatch, 구조 문제(lint), 직접 적은 숫자, 학교 정보에서 온 값, 아직 빈 칸, 표시 안 한 선택 칸, 남은 그림 경고, 손대지 않은 원본 글자(날짜·수 든 곳 / 안내·예시 문구) 15곳까지(`--all` 로 전부). 사람이 고친 파일은 sha 로 알아보고 다시 만들기를 거부(`--force` 로만). — `S/scripts/task.py:497-612`
- **sync (되받기와 전파)**: 기록의 문단과 지금 문단을 글자로 짝짓고, 사실에 묶인 문단에서 값을 되읽어 기록 당시 값·문서 값·사실 파일 값 세 가지를 비교. 문서만 바뀜 → 되받기, 사실만 바뀜 → 문서에 넣기, 둘 다 다르게 → 충돌(`--prefer file|facts`). 날짜와 요일이 안 맞으면 멈춤(`--trust-date`). `--apply` 때 바꾸기 전 파일을 `.prev.hwpx` 로 남기고, 공문에서 온 값이 바뀌면 `original` 에 원래 값과 출처를 남긴다. 종료 코드 0/1/2. — `S/scripts/task.py:743-975`, `S/references/task.md` "sync 가 하는 일"
- **배치 추정**: sync 가 `layout.analyze` 로 "약 N쪽", 쪽 끝 홀로 남은 제목, 한 쪽 넘는 표를 알린다. 줄 배치 기록이 없는 문단이 있으면 "아직 알 수 없음". — `S/scripts/task.py:847-861`, `S/scripts/layout.py:49-86`
- **민감 항목**: `kind: sensitive` 항목은 값을 가지면 오류(`FactError`), 문서에는 `(직접 입력)` 으로 남는다. 기록 파일은 주민등록번호·휴대전화·8자리 생년월일·전자우편 모양이 든 문단을 글자 대신 sha256 지문 20자로만 남기고, 화면 출력도 가린다. `lint.py --ops` 는 명령에 주민등록번호 모양이 있으면 문제로 낸다. — `S/scripts/facts.py:27-29, 357-362`, `S/scripts/task.py:87-111`, `S/scripts/lint.py:32`
- **pack / unpack (작업 묶음)**: 채팅창 환경용. 업무 폴더 전체 + 받은 공문 사본 + 학교 정보 사본을 zip 하나로. 묶음 표식 파일 `hwpxin-bundle.txt`(옛 이름 `hwpx-doc-bundle.txt` 도 인식). unpack 은 경로 검사를 하고, 고친 파일 이름이 `(1)` 처럼 조금 달라도 맞춘다. — `S/scripts/task.py:980-1090`, `S/references/chat.md`
- **명단별 문서**: 서식의 `{{열이름|형식}}` 을 사람마다 채워 파일 하나씩, `--combine` 으로 사람마다 새 쪽인 합본. 서식의 필드가 명단 열에 없으면 거부. 같은 이름은 `_2` 번호. 합본에는 각 문서의 첫 구역만 들어간다. — `S/scripts/merge.py:96-191`
- **시험지 생성**: 기존 시험지 양식의 문단을 역할(number, ask, ask_blank, option, short, essay, gap, head, box, picture)별 본으로 삼아 문항을 넣고, `--key` 로 번호·성취기준·유형·정답 표를 만든다. 양식이 없으면 내장 공통 평가지(`assets/평가지/평가지_양식.hwpx`, `"base": "공통"`). 답 칸이 줄 끝에 들어갈지를 줄 배치 기록으로 잰다. — `S/scripts/exam.py:1-36, 202-219`, `S/references/exam.md`
- **공문 규칙 검사**: 항목 기호 순서(1. → 가. → 1) → 가) → (1) → (가) → ① → ㉮)와 단계 건너뜀, "끝." 표시와 앞 띄어쓰기, 붙임 번호, 금액의 한글 병기, 24시각제. 근거는 행정업무규정 영 제7조, 시행규칙 제2조·제4조. 글 결과물(.txt)에만 적용되고 `build` 가 이름·첫 줄로 공문 글인지 판별한다. — `S/scripts/gonmun.py:1-9, 51-125`, `S/references/texts.md`
- **서식 살피기**: 빈 칸(왼쪽·위 이름표 붙임), "틀만 있는 칸"(년 월 일 등), 체크 선택지, 누름틀(CLICK_HERE 필드), 글줄 속 빈자리, 빗금 나열, 합계 검산. — `S/scripts/form.py:92-150`
- **두 문서 글자 비교**: `read_hwpx.py --diff` 가 바뀜/없어짐/생김을 주소와 함께 출력. 터미널 글자 출력뿐이다. — `S/scripts/read_hwpx.py:224-248`
- **저장할 때 자동 정리**: 쓰이지 않는 BinData 그림을 패키지에서 빼고, 미리보기 그림(`Preview/PrvImage.png`)을 빼고 미리보기 글(`PrvText.txt`)을 새로 쓰고, 제목·작성자 메타를 지운다(`--keep-meta` 로 유지). 지운 문단의 구역 설정·머리말·꼬리말·쪽 번호는 남은 첫 문단으로 옮긴다. — `S/scripts/hwpxlib.py:805-855`
- **배포 묶기**(`R/package.py`): 자체 시험 → 개인 정보·로컬 경로 모양 검사(`LEAK` 정규식) → zip 생성(.hwpx 는 base64 글자 파일로) → 풀어서 다시 자체 시험. 산출물 `hwpxin.zip`, `hwpxin.skill`, `맞춤 지침.txt`. — `R/package.py:1-100`

### Inferences
- 사실 파일 출처 대조, 되받기(sync), 민감 값 미저장, 작업 묶음은 Kordoc 기능 목록(질문 4의 항목들)에 대응하는 것이 없는 hwpxin 쪽 고유 기능으로 보인다. Kordoc 쪽 확인은 이 조사의 범위 밖이다.
- 되받기는 `{{이름}}` 으로 넣은 자리에만 동작하므로, `edit_hwpx.py` 만 쓴 문서(업무 폴더 없음)에는 되받기가 없다. — 근거: `S/SKILL.md` "한계"

### Gaps
- sync 의 문단 짝짓기(`align`)와 값 되읽기(`match_tpl`, `unformat`)가 실제 교사 수정에서 얼마나 자주 "읽지 못함"으로 떨어지는지 수치 기록은 저장소에 없다.

## 4. Kordoc 기능 목록과 견주어 없는 것

### Takeaway
입력 형식 확장(HWP, PDF, DOCX, PPTX, OCR), 견본 없는 생성, 렌더링, 서버(MCP·HTTP), Markdown·RAG 내보내기는 코드에 전혀 없다. 그림 넣기·구조 검증·글자 비교는 좁은 형태로만 있다.

### Cited Findings

| Kordoc 기능 | hwpxin 상태 | 근거 |
|---|---|---|
| HWP 3.x/5.x 읽기 | 없음. OLE 매직 바이트로 알아보고 거부 | `S/scripts/hwpxlib.py:640-642` |
| HWP→HWPX 변환 | 없음. 사용자에게 한글에서 다시 저장하라고 안내. 변환 코드를 넣지 않기로 한 결정 | `S/SKILL.md` "사용자를 대하는 법", 메모리 `hwpx-doc-skill.md` |
| PDF 읽기 | 없음. `%PDF` 로 알아보고 거부 | `S/scripts/hwpxlib.py:643-644` |
| DOCX 읽기 | 없음. "MS 오피스 문서입니다" 로 거부 | `S/scripts/hwpxlib.py:661-662` |
| PPTX 읽기 | 없음. 위와 같음 | 같은 곳 |
| 스캔 문서 OCR | 없음 | `S/SKILL.md` "한계" 마지막 줄 |
| 견본 없이 Markdown→HWPX 생성 (기안문·보고서·계획서 프리셋) | 없음. 반드시 `source` 견본이 있어야 함. 내장 견본은 평가지 양식 1개와 예시 sample.hwpx 1개뿐 | `S/scripts/edit_hwpx.py:814-815`, `S/assets/평가지/`, `S/examples/` |
| SVG/PNG 렌더링 미리보기 | 없음. 줄 배치 기록으로 쪽수만 추정. 저장 때 원본 미리보기 그림은 오히려 뺌 | `S/scripts/layout.py:1-8`, `S/scripts/hwpxlib.py:852-853` |
| 신구대조표 생성 | 없음. `--diff` 는 글자 차이를 터미널에 줄로 출력할 뿐 표 문서를 만들지 않음 | `S/scripts/read_hwpx.py:224-248` |
| 기존 문서의 개인정보 가리기(PII redaction) | 문서를 가려서 내보내는 기능은 없음. 있는 것은 (a) 민감 사실 값을 받지 않기, (b) 기록 파일·화면 출력에서 개인정보 모양 가리기, (c) 명령 파일의 주민등록번호 모양 경고 | `S/scripts/task.py:87-111`, `S/scripts/lint.py:32` |
| 직인·도장 그림 배치 | 전용 기능 없음. `(인)`·`(직인)` 글자 표시를 남기는 것과, 남은 그림이 도장·서명인지 확인하라는 경고만 있음 | `S/references/ops.md` "서명 표시를 남긴다", `S/scripts/task.py:557-559` |
| 그림 삽입 | 부분적. 문서에 이미 있는 그림을 다른 파일로 바꾸거나, 그림 문단을 복제해 바꾸거나, 빼는 것만. 그림 요소를 새로 만들지 않음. 표·글상자 안의 그림은 대상 아님 | `S/scripts/docmerge.py:323-339`, `S/scripts/edit_hwpx.py:400-437` |
| 기관 팩 (여러 문서에서 양식·문체 학습) | 없음. 문서 하나의 모양을 빌리는 것(복제, `table` 의 `like`, `exam.py` 의 roles)만 있음. 문체는 스킬 지침상 AI 가 참고 문서를 읽고 따르는 것이며 코드가 저장·학습하지 않음 | `S/SKILL.md` "사용자를 대하는 법" 둘째 항목 |
| 구조 검증 | 있음(자체 규칙). mimetype 첫 항목·무압축, XML 형식, content.hpf 항목 존재, 구역 번호 연속, secCnt, charPr/paraPr/borderFill/style 참조, 그림 참조, 구역마다 secPr 1개, 표의 rowCnt·칸 겹침·빈 자리·병합 넘침 | `S/scripts/lint.py:80-170` |
| MCP 서버 | 없음. 서버·네트워크 코드가 없음(socket, http, urllib import 0건) | 스크립트 전체 import 조사 |
| HTTP API | 없음 | 같은 곳 |
| 문서→Markdown 내보내기 | 없음. 출력은 주소 붙은 개요 글자와 일부 JSON(`--facts`, `form.py --json`) | `S/scripts/read_hwpx.py` |
| RAG 청크 | 없음 | 해당 코드 없음 |

- 문서가 스스로 밝힌 한계: 화면을 보지 못함, 그림은 기존 그림 문단을 빌려서만, 표 안 대각선과 칸마다 다른 테두리를 새로 꾸미지 못함, 합계 검산은 네 가지 꼴만, 엑셀은 값만 채우고 sync 대상 아님, 글 결과물(.txt)은 매번 다시 만들어 사용자의 직접 수정이 남지 않음. — `S/SKILL.md` "한계"
- 벤치마크 기록도 같은 점을 적었다: ".hwp·PDF 읽기, 견본 없이 새 문서 만들기, 스캔 문서 읽기는 Kordoc만 할 수 있다." — `R/benchmarks/kordoc-비교-2026-12-10.md` "한계"

### Inferences
- 구조 검증은 hwpxin 자체 규칙이며 HWPX 규격(OWPML 스키마) 전체 검증은 아니다. 벤치마크에서 hwpxin 결과물 6개가 `kordoc validate` 를 통과했다는 기록은 있으나(같은 파일 "결과물"), 두 검증기의 검사 범위가 같은지는 확인되지 않았다.
- README 의 "안 되는 것"에는 "그림 넣기"가 통째로 안 된다고 적혀 있으나, 코드와 SKILL.md 는 기존 그림 문단을 빌려 바꾸는 것까지 된다. README 가 `image` op 추가 이전 문구로 남아 있는 것으로 보인다. — `R/README.md` "안 되는 것" 대 `S/SKILL.md` "한계"
- 신구대조표는 `--diff` 의 비교 결과와 `table` op 를 엮으면 만들 재료는 있지만, 지금은 그런 명령이 없다.

### Gaps
- Kordoc 의 각 기능이 실제로 어떻게 동작하는지는 이 노트의 범위 밖이라 확인하지 않았다. 위 표의 왼쪽 열은 과제에서 준 목록을 그대로 썼다.
- 수식·각주·차트·OLE·변경 추적이 든 문서를 편집했을 때의 보존 여부는 corpus_test 가 그 유무를 세기만 하고(`S/scripts/corpus_test.py:54-70`), 결과 수치가 저장소에 없어 알 수 없다.

## 5. 시험과 그 규모

### Takeaway
자체 시험(selftest)은 19개 묶음 약 90개 확인으로 이번 조사에서 "실패 0건", 약 4초에 통과했다. 실제 문서 대량 시험 도구(corpus_test)는 있으나 몇 개 문서로 돌렸고 몇 퍼센트 통과했는지의 기록은 저장소 어디에도 없다.

### Cited Findings
- `selftest.py`: 임시 폴더에서 돌고 지운다. 묶음 제목은 1 무변경 왕복, 2 표기 변환과 역변환, 2-1 이름표 주소와 개수 맞추기, 2-2 구역 설정과 쪽 번호 보존, 3 업무 폴더 만들기와 결과물 생성, 4 되받기, 5 다른 결과물로 전파, 6 사실 파일만 고쳤을 때, 7 충돌, 8 서식 살피기·체크·합계, 9 열지 못하는 파일의 안내, 10 작업 묶음, 11 표 짜임 바꾸기, 12 행 정렬, 13 글자 정렬, 14 다른 문서 가져오기, 15 그림과 탭, 16 바뀐 것만 갈아 끼우는 저장, 17 명단별 개인 문서, 18 공문 작성 규칙. — `S/scripts/selftest.py:50-423`
- 이번 조사에서 직접 실행한 결과: 마지막 줄 "실패 0건", 실제 걸린 시간 4.2초(macOS, python3). — 2026-12-10 실행
- selftest 의 입력은 내장 예시 `examples/sample.hwpx` 하나와 시험 안에서 만든 파일이다. — `S/scripts/selftest.py:20`
- `corpus_test.py`: 폴더 안의 모든 .hwpx 에 대해 (1) 읽기, (2) 무변경 왕복이 원본과 같은지, (3) 원본 구조 검수, (4) 배치 분석과 개요 출력, (5) 무작위 편집 뒤 저장·다시 읽기·검수. 무작위 편집 종류는 글자 바꾸기, 부분 바꾸기, 행 복제·삭제, 개수 맞추기, 문단 삭제, 앞부분 삭제, 범위 남기기, 열 복제·삭제, 칸 병합, 병합 풀기, 칸 나누기, 글자 정렬, 행 정렬, 행 묶음 복제, 문단 정렬, 새 표, 구역 삭제. 만든 도구(한글/다른 도구)별 통과율, 문서 특징(머리말, 수식, 각주, 차트, OLE, 변경 추적 등 20여 가지) 보유 수를 집계. 다중 프로세스, `--limit`, `--cloud`, `--report`. 문서를 고치지 않는다. — `S/scripts/corpus_test.py:1-16, 54-163, 253-319`
- README 와 SKILL.md 는 `corpus_test.py 폴더 --limit 300` 을 사용 예로 적었다. — `R/README.md:87`, `S/SKILL.md` "스킬을 고쳤을 때"
- `package.py` 는 묶기 전과 묶은 것을 푼 뒤 두 번 selftest 를 돌린다. — `R/package.py` `main`
- Kordoc 비교 시험(2026-12-10): Claude Code 2.1.332, Kordoc 4.25.72, 실제 학교 문서 과제 3종 × 도구별 2회 = 12회. 합계 비용 $2.90 대 $3.52(18% 적음), 시간 246초 대 435초(43% 짧음), AI 왕복 37 대 58, 입력 토큰 1,856,917 대 3,201,738. 12회 모두 요청 글자를 빠짐없이 바꿨고 두 도구의 글자 결과가 같았다. 결과 파일 12개 모두 `kordoc validate` 통과. 한글 프로그램에서 열어 보지는 않았다. — `R/benchmarks/kordoc-비교-2026-12-10.md`
- 같은 기록의 한계: 과제당 2회라 표본이 작음, 값을 다 알려 주는 짧은 편집만 시험, 긴 글 쓰기·견본 없는 생성·.hwp·PDF·스캔·공문 한 건 전체 대응은 시험 안 함, Claude Code 에서만 측정. — 같은 파일 "한계"
- 설치·실행 확인: ChatGPT Plus(Work 모드)와 Gemini Pro(태스크 모드)는 2026-12-10 확인, claude.ai 는 직접 확인 못 함. Claude Code·Codex·Antigravity 설치 세 가지는 설치된 사본으로 selftest 통과. — `R/README.md` "웹에서 쓰기" 표, "컴퓨터에서 쓰기" 끝
- 실사례 시험 폴더가 7개 있다(A 컨설팅신청서 ~ G 정렬). — `R/work/실사례/`

### Inferences
- corpus_test 의 실행 결과 수치가 문서에 없으므로 "실제 문서 N개에서 검증" 같은 주장은 지금 근거가 없다. 비교 보고서에 쓰려면 다시 돌려 수치를 남겨야 한다.
- selftest 는 약 4초로 끝나 SKILL.md 의 "1분 이내" 표기 안에 든다.

### Gaps
- corpus_test 를 몇 개 문서에 돌렸는지, 통과율이 얼마였는지: README.md, SKILL.md, references/*.md, benchmarks, docs/index.html, 메모리 파일을 찾았으나 기록이 없다. 이번 조사에서는 실행하지 않았다(대상 폴더 지정이 없고 사용자의 실제 문서를 읽게 되기 때문).
- 한글 프로그램에서 결과 파일이 열리고 모양이 맞는지에 대한 체계적 기록은 없다. 벤치마크는 "한글 프로그램에서 열어 보지는 않았다"고 적었다.
- Windows 에서의 selftest 결과 기록은 저장소에서 찾지 못했다.

## 6. 설계 제약

### Takeaway
제약은 다섯 가지로 묶인다: 표준 라이브러리만, 서버 없음, .hwpx 만, 교사에게 명령을 보이지 않음, 민감 값을 저장하지 않음. 앞의 세 가지는 Kordoc 기능을 따라잡는 범위를 직접 제한한다.

### Cited Findings
- **Python 표준 라이브러리만**: "설치할 것이 없고, Python 3.8 이상이면 된다." 스크립트 전체의 import 는 표준 모듈과 자체 모듈뿐이다(re, os, sys, json, argparse, zipfile, zlib, struct, csv, difflib, hashlib, datetime, xml.etree 등). — `S/SKILL.md` 첫머리, 스크립트 import 조사
- **외부 도구 비의존**: Kordoc 등 외부 도구에 기대지 않고 자체 구현한다는 것이 사용자가 확정한 결정이다. — 메모리 `hwpx-doc-skill.md` "2026-12-09 에 확정한 결정"
- **서버 없음**: 모든 기능이 CLI 스크립트이고 네트워크 코드가 없다. 배포 형태는 스킬 zip 하나와 Claude Code·Codex 플러그인 목록. — `R/README.md` "설치", `R/package.py`
- **.hwpx 만**: .hwp 변환 코드를 넣지 않기로 했다. — `S/SKILL.md` frontmatter description 끝 문장, 메모리 "2026-12-09 에 추가로 정한 것"
- **교사에게 명령을 보이지 않음**: "사용자에게 명령, 주소(`p12.t0…`), JSON, 파일 이름 규칙을 보여 주거나 시키지 않는다." 물을 것은 모아서 한 번에, 쉬운 말로. — `S/SKILL.md` "사용자를 대하는 법"
- **민감 값 미저장**: 주민등록번호·생년월일·개인 연락처·계좌번호는 `kind: sensitive` 로만 적고 값을 받지 않는다. 사용자가 불러 줘도 파일에 적지 않는다. — `S/SKILL.md` "3. 사실 파일 쓰기", 코드 강제는 `S/scripts/facts.py:357-362`
- **지어내지 않음 / 원본 불변 / 보내지 않음 / 공문이 금지한 것은 하지 않음**(생성형 AI 사용 금지 서류의 본문은 쓰지 않음). — `S/SKILL.md` "지켜야 할 것"
- **XML 을 직접 쓰지 않음**: 기존 파일을 읽어 편집 명령으로만 고치고, 손대지 않은 부분은 원본 바이트 그대로. 스크립트를 실행할 수 없는 환경에서는 파일 속을 직접 고치지 말고 멈춘다. — `S/SKILL.md` 첫 문단과 "어디서 돌아가는지에 따라", `S/scripts/ziprw.py:1-6`
- **한글 파일 안에 표시를 심지 않음**: 출처·틀 정보는 업무 폴더의 record 파일에만 둔다. — `S/references/task.md` "결과물과 기록"
- **화면 확인 대신 줄 배치 기록**: 렌더링하지 않는다. — `S/scripts/layout.py:1-8`
- **세 서비스 공통 배포**: Claude, ChatGPT, Gemini 가 같은 zip 을 쓴다. Gemini 스킬은 글자 파일만 받으므로 내장 .hwpx 를 base64 글자 파일로 묶는다. 이 때문에 스킬에 이진 자산(글꼴, 그림, 렌더러)을 넣기 어렵다. — `R/package.py` 머리말, `S/scripts/hwpxlib.py:612-625`
- **새 표·칸을 처음부터 그리지 않음**: 문서의 표를 빌려 복제하고, 표가 없는 문서에서만 기본 테두리 정의를 더한다. — `S/scripts/tablelib.py:1-9`
- **공문 규칙은 법령 원문으로 확인한 것만**: 행안부 「AI 시대 행정문서 작성 가이드라인」은 원문 미확인이라 검사에 넣지 않았다. — `S/references/texts.md`, `S/scripts/gonmun.py:1-9`
- **그림 이용 허락**: 공공누리 1유형, CC0, CC BY, CC BY-SA, 퍼블릭 도메인만. 양식 회사의 캐릭터·로고는 뺀다. — `S/references/exam.md` "그림 쓰기"
- **자동 수집 금지, 단순한 한 화면**: 교사가 직접 파일을 넣는 방식만. — 메모리 색인 `hwpxin-ui-direction.md` 한 줄 요약(본문은 읽지 않음)

### Inferences
- "표준 라이브러리만 + 글자 파일만 묶음" 제약 아래에서는 HWP 5.x 읽기(OLE 복합 파일 + zlib 레코드)는 순수 Python 으로 가능하지만 분량이 크고, PDF 글자 추출·OCR·SVG/PNG 렌더링은 표준 라이브러리만으로는 현실적으로 어렵다. 이들을 따라잡으려면 제약 자체를 다시 정해야 한다.
- 견본 없는 생성(프리셋)은 제약과 충돌하지 않는다. 이미 평가지 양식을 base64 로 내장하는 길이 있으므로(`assets/` + `hwpxlib.bundled`), 기안문·보고서·계획서 견본을 같은 방식으로 넣을 수 있다. 다만 Markdown→문단 모양 매핑 코드는 새로 써야 한다.
- MCP·HTTP 서버는 "서버 없음"과 "세 서비스가 같은 zip" 결정에 반한다. 문서→Markdown 내보내기, 신구대조표, 기존 문서 개인정보 가리기는 제약 안에서 기존 부품(읽기 모델, `--diff`, `PRIVATE` 정규식, `table` op)으로 만들 수 있는 범위다.

### Gaps
- `hwpxin-ui-direction.md` 메모리 본문과 `docs/index.html`(프롬프트 도우미 페이지)은 읽지 않았다. 화면 방향 제약의 세부는 그 파일에서 확인해야 한다.
- "서버 없음"을 한 문장으로 못 박은 문서는 찾지 못했다. 코드에 서버가 없고 배포가 스킬 zip 이라는 사실과, 외부 도구 비의존 결정에서 읽어 낸 것이다.

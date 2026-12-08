# 책 원정대 — 구현 인수인계 (v1, 2026-12-01)

> **2026-12-08 알림**: 2.1의 snlib 행, 2.2, 5장 Phase 3(운영자 확인 휴관 대장)은 D26으로 폐기됐다. 서비스는 공공데이터만 쓴다.
> 현재 기준은 `decisions.md` D26~D32와 `docs/review_plan_2026-12-08.md`다 (제출 12/11 15:00, 코드 동결 12/9 22:00 — D28). 1장의 "5권·6곳이면 약 35건"은 실제보다 작다 (12/8 실측은 `docs/facts_2026-12-08.md`).

> 이 문서만 읽고 바로 작업에 들어갈 수 있게 썼다. 조사는 끝났으니 **2장 '확정된 사실'은 다시 조사하지 않는다.** 서울 기준 초안은 `PLAN.md`에 있고, 이 문서가 그것을 대체한다.

- 공모전: 2026 비 마이 에이전트 (과기정통부·NIA 주최, 카카오 주관). 공고 https://aifactory.space/ko/competitions/9323
- **작품 제출 마감 12/11(금) 15:00** · 빌더 오픈 12/4(금) · 심사 12/15~18 · 제출 후 결과 발표(12/21)까지 수정 금지
- 배점: 실행 완성도 30 (재실행 일관성 포함) · 문제 정의 20 · 기획과 실행의 일치 20 · 실사용 가치 20 · 구성의 적절성 10
- 제출물: 기획서 PDF(공식 양식) + 5분 이내 시연 영상 + 운영 엔드포인트

---

## 0. 한 줄 정의

**읽고 싶은 책 목록과 출발지를 받으면, 반경 N km 안의 도서관 소장·대출 현황과 실제 휴관·자료실 운영 정보를 반영해 "최소 방문·최소 이동으로 최대한 많이" 빌리는 방문 계획을 여러 안으로 제시하고, 고른 안을 톡캘린더(방문일·반납일)에 등록한다.**

- 서비스 지역: **성남시 (판교 중심)**. 심사위원이 카카오 판교아지트 근처에 있다고 보고, 시연 출발지도 그쪽으로 잡는다.
- 서울은 확장 지역이다 (설정만 추가하면 되는 구조로 설계하고, 기획서에 확장안으로 쓴다).

---

## 1. 결정된 것

| # | 결정 | 근거 |
|---|---|---|
| D1 | 1차 지역은 성남시. 시연 출발지는 카카오 판교아지트 (성남시 분당구 판교역로 166) | 심사위원 근처. 성남시립도서관은 홈페이지 하나(snlib.go.kr)를 같이 써서 수집기 하나로 전 지역을 다룰 수 있음 |
| D2 | **반경 기반 후보 선정**: 기본 3 km, 사용자가 1~10 km로 조절 가능. 다 못 빌리면 "반경을 X km로 넓히면 +N권" 제안 | 사용자 요구. 조합 탐색 규모도 제한됨 |
| D3 | 판단은 솔버가 한다. LLM은 입력 해석과 공지 해석에만 쓴다 | 재실행 일관성 (30점) |
| D4 | 데이터를 하루 단위로 캐시하고 기준 시각을 표시한다 | 일관성과 API 호출 한도 |
| D5 | 동명이서는 '작품' 단위로 묶고, 기본은 "아무 판이나 OK" | 빌릴 확률을 높이고, 저자 혼동을 막음 |
| D6 | 입력 채널은 채팅을 반드시 지원하고, 사진·음성은 빌더가 지원하면 붙인다. 모든 채널은 `BookRequest` 하나로 정규화한다 | PlayMCP 카카오톡 도구는 나에게 보내기(200자)만 가능해서 사진·음성을 받을 수 없음 |
| D7 | 성격이 다른 2~3안을 제시한다 (최소 방문 / 전부 빌리기 / 최단 이동) | 트레이드오프가 보이게 |
| D8 | 언어 Python 3.12, MCP 서버는 Python MCP SDK. 배포 방식은 12/4 빌더 확인 후 확정 | 로컬에 Python 3.12.6 있음 |

### 정보나루 호출 한도 — 기획서에 쓸 표현 (주의)

> ⚠️ "정식 출시하면 무제한"은 **사실이 아니다.** 정보나루 공지 기준으로, IP를 등록하지 않으면 하루 500건이고, **서버 IP를 등록하면 하루 최대 30,000건**이다 (2023-11 공지. 최신 공지에서 다시 확인할 것). 아래처럼 쓴다.

- **심사·시범 운영**: 하루 캐시를 쓰고 반경 안 후보만 조회한다. 1회 실행 비용은 "책 n권 → 소장 도서관 조회 n건 + 반경 안 후보 m곳 × n권 대출 가능 조회"다. 예를 들어 책 5권, 후보 6곳이면 약 35건이다. 같은 날 같은 조회는 캐시에서 꺼내서 0건이다. 그래서 하루 500건 안에서 심사가 충분히 가능하다.
- **정식 출시**: 서버 IP를 등록해 하루 최대 30,000건으로 늘린다. 캐시는 (도서관 × ISBN × 날짜) 단위로 모든 사용자가 공유하므로, 사용자가 늘어도 호출 수는 그 조합 수를 넘지 않는다. 그 이상이 필요하면 국립중앙도서관 도서관빅데이터 사무국과 협의한다.

---

## 2. 확정된 사실 (2026-12-01 직접 확인 — 다시 조사하지 말 것)

### 2.1 데이터 출처

| 용도 | 출처 | 상태 | 핵심 사실 |
|---|---|---|---|
| 도서관 목록·좌표·정기휴관·운영시간·대출 한도 | 전국도서관표준데이터 (data.go.kr/data/15013109) — CSV/JSON 파일 | ✅ 사용 | 성남 공공도서관 기준일 2026-08-21. 성남시립 대출 **6권/14일**, 경기성남교육도서관 10권/21일. 휴관일 형식 예: `둘째 주 금+넷째 주 금+1월1일+설 연휴+추석 연휴`, `월+법정공휴일`. 토요일 `00:00~00:00`은 휴관을 뜻함 |
| 소장·대출 가능 | 도서관 정보나루 REST (`http://data4library.kr/api/` libSrch, srchBooks, libSrchByBook, bookExist, `format=json`) | ⏳ 키 활성화 대기 ("API 활성화 상태가 아닙니다") | `loanAvailable`은 **전날 기준**. IP 미등록 시 하루 500건 |
| (참고) 정보나루 공식 MCP | data4library.kr/mcpUtilization | 개발 보조 | 도구 16개. `find_book_nearby`, `check_book_availability`, `search_region_codes`, `search_library_codes` 등. 지역 코드와 도서관 코드 찾을 때 쓰면 편함 |
| 임시휴관·자료실 휴실·단축 운영 | 성남시도서관 홈페이지 공지 (snlib.go.kr/{lib}/) | ⚠️ **자동 수집 금지** (robots.txt `Disallow: /`). 운영자가 직접 열람해 수기 대장에 입력 (`decisions.md` D19~D21) | 아래 2.2 참고 |
| 이동 시간 | 카카오맵 (PlayMCP: 키워드 장소 검색, 도보·자전거·대중교통 길찾기) | 12/4 연결 확인 | 카카오맵 장소 정보에는 **정기 휴무만** 있고 임시휴관은 없음 |
| (제외) 운영 상태 | 행안부 공공도서관 API (apis.data.go.kr/B551982/plr_v2) | ❌ | 열람실 좌석 연동 도서관만 들어 있음 (마포 2곳뿐). 휴관 판단 불가 |
| (서울 확장용) | 서울 도서관 찾기 목록 lib.seoul.go.kr/slibsrch/excellist, 알림마당 lib.seoul.go.kr/lbrrybbs/list/14 | 보조 | 서울 공공 214곳이 사이트 41계열. 상위 13계열이 139곳(65%) |

### 2.2 성남시도서관 홈페이지 (snlib.go.kr) — 핵심 시연 근거

- 하나의 포털에 도서관별 경로가 붙는다:
  - `pg` 판교, `cpg` 판교어린이, `uj` 운중, `bd` 분당, `sh` 서현, `sn` 수내, `gm` 구미, `ct` 중앙, `hor` 해오름, `mjg` 무지개, `bj` 복정, `wr` 위례, `gd` 고등, `ng` 논골, `jw` 중원, `cjw` 중원어린이, `sj` 수정, `bt` 책테마파크, `small` 작은도서관
  - 판교대장도서관도 있음 (경로 미확인)
- 페이지 패턴 (판교 기준):
  - 공지 목록 `/pg/menu/10551/bbs/20001/bbsPostList.do`
  - 공지 상세 `/pg/20001/bbsPostDetail.do?postIdx={n}`
  - 도서관 달력 `/pg/menu/10535/program/30012/calendar.do`
  - 이용시간·휴관일 `/pg/menu/10489/contents/40135/contents.do`
  - 메뉴 번호는 도서관마다 다를 수 있으니 수집기 설정에서 도서관별로 적는다.
- 메인 화면 미니 달력에 **"전체휴관일"과 "자료실휴관일"이 구분돼 있다.**
- **매달 "OO도서관 YYYY년 M월 휴관안내" 공지가 올라온다.** 판교도서관 12월 공지 원문 요지:
  - 12/04(금) 자료실 휴실 / 일반열람실 개방
  - 12/11(금) 전체휴관
  - 12/18(금) 자료실 휴실
  - 12/25(금) 전체휴관(성탄절)
  - "자료실(문헌정보실, 어린이실): 매주 금요일 및 공휴일 휴실"
- ⇒ **표준데이터에는 '둘째·넷째 금요일 휴관, 07:00~23:00'만 있다.** 그것만 보면 금요일에도 대출이 가능해 보이지만, 실제로는 **매주 금요일 자료실이 닫혀서 대출이 불가능하다.** 07:00~23:00은 열람실 시간으로 보인다. **이게 공지 수집이 필요한 이유이자 시연의 핵심 장면이다.**
- (참고) 마포구립도서관(mplib.mapo.go.kr)도 같은 패턴이다. 월별 휴관일 안내, 메인 배너 "오늘은 …휴관일입니다", 수요일 '두배로 대출', 어린이자료실 18시 마감.

### 2.3 그 밖의 확인 사항

- PlayMCP 카카오 도구: 카카오맵, 톡캘린더(일정·할 일 조회와 등록, 수정·삭제 불가), 카카오톡 나챗방(텍스트 200자). 친구나 단톡방으로 보내기는 없음.
- MCP 서버는 기기 GPS를 모른다. 현재 위치는 빌더가 넘겨줄 때만 쓸 수 있다 (12/4 확인).
- 공모전 규칙: API 키를 기획서·영상에 넣지 않는다. 심사용 접근 정보는 별도로 낸다. 외부 데이터와 도구의 출처·이용조건은 '기타 증빙 자료'로 낸다.

---

## 3. 아키텍처

```text
[입력: 채팅 | 사진* | 음성*]  (*빌더가 지원할 때)
        │  LLM: 정규화
        ▼
   BookRequest ──► BookResolver ──(작품→ISBN들)──┐
        │                                         │
        ▼                                         ▼
  LibraryDirectory ──(반경 R km 후보)──► HoldingsProvider (정보나루, 하루 캐시)
        │                                         │
        ▼                                         │
  ClosureResolver ◄── RegularRules(표준데이터)      │
        │        ◄── NoticeEvents(운영자 확인 휴관 대장 → 검증기, D19·D20. 자동 수집·LLM 추출 없음)
        │                                         │
        ▼                                         ▼
   Router(이동 시간: 임시 직선거리 → 카카오맵) ──► Solver(조합 전수 + 제약 플러그인 + 사전식 정렬)
                                                  │
                                                  ▼
                              Plans(A/B/C + 반경 확장 제안 + 경고 + 근거·기준 시각)
                                                  │
                     사용자 선택 → 톡캘린더 등록(선택) / 나챗방 요약 / 카카오맵 길찾기
```

### 3.1 스키마 (`src/bookexp/models.py`, pydantic)

> **확정본은 `decisions.md` D10이다** (T05). 아래는 초안이고, 다르면 D10을 따른다. 바뀐 점: `arrive_after`/`depart_by` → `depart_at`/`finish_by`, `Library`에 `loan_hours`·`in_scope`·`notice_coverage`, `PlanSet`에 `request`·`missing`·`excluded`, 새 타입 `DayStatus`.

```text
BookRequest
  books[]: {title, author?, publisher?, isbn?, edition_policy: "any"|"exact"}
  origin: {source: "current"|"place"|"address", label, lat, lng}
  date: YYYY-MM-DD, arrive_after?: HH:MM, depart_by?: HH:MM
  radius_km: float = 3.0 (1~10)
  max_libraries: int = 2, max_travel_min: int = 40
  transport: ["walk","transit"], cards: int = 1
  constraints[]: {type: "must_visit"|"exclude"|..., library_id?, value?}

Work      {work_id, title_norm, author_norm, isbns[], display{title, author, publisher, year, cover?}}
Library   {id, d4l_code, std_name, region, lat, lng, homepage, phone, site_family, site_path,
           loan_limit, loan_days, hours{weekday,sat,sun,holiday}, regular_rule(raw), rooms{children?}}
ClosureEvent {library_id, date, scope: "all"|"rooms"|"children_room",
              type: "regular"|"holiday"|"temporary"|"short_hours"|"special_service",
              hours?, note, source_url, posted_at, confidence: 0~1}
Availability {library_id, isbn, has_book, loan_available, as_of}
Plan      {plan_id, label, visits[{library_id, arrive_at, books[work_id]}], books_got, books_missing[],
           travel_min, reasons[], warnings[], radius_km, data_as_of}
PlanSet   {plans[], radius_suggestion?: {radius_km, extra_books}, disambiguation?: [...]}
```

### 3.2 솔버 규칙 (결과가 항상 같게)

1. 후보 도서관 = 반경 R km 안에서 **대출 가능한 상태**(`can_borrow(lib, date, time)`)이면서 원하는 책을 1권 이상 가진 곳. 거리순 상위 12곳까지.
2. 크기 1~`max_libraries`인 조합을 전부 따지고, 각 조합의 방문 순서도 전부 따진다 (최대 3곳이면 6가지).
3. hard 제약(플러그인)을 통과한 안만 남긴다: 도서관별 대출 한도 × 카드 수, 자료실 운영시간 안 도착, `must_visit`, `exclude`, `max_travel_min`.
4. 정렬 키 = (빌리는 권수 내림차순, 방문 수 오름차순, 이동 시간 오름차순, 도서관 ID 사전순).
5. 서로 다른 성격의 안을 고른다 (`decisions.md` D13): A = 정렬 1위(가장 많이 빌리기), B = 방문 1곳인 안 중 1위(한 곳만 들르기), C = 권수가 A의 절반 이상인 안 중 이동 시간이 가장 짧은 안. 중복이면 뺀다.
6. 반경 확장 제안: 3→5→7→10 km 순서로 다시 풀어서, 처음으로 권수가 늘어나는 반경과 늘어나는 권수를 제시한다.
   - 세부 규칙(배정, 대출 창, 편도 40분, 휴관 도서관의 `excluded` 처리, 확장 조건)은 `decisions.md` D11·D13·D14를 따른다.
7. 각 안에는 근거와 경고를 붙인다. 예: "판교도서관: 금요일 자료실 휴실(12월 휴관안내, 11/24 게시)", "대출 가능 여부 전날 기준".

### 3.3 폴더 구조

```text
book-expedition/
  CLAUDE.md  HANDOFF.md  PLAN.md(구버전)  .env  .env.example  .gitignore
  .claude/agents/  architect.md(fable)  implementer.md(opus)  worker.md(haiku)
  data/raw/            # 내려받은 원본 (gitignore)
  data/processed/      # library_master.json, closures/YYYY-MM-DD.json, cache/
  sources/             # 공지 사이트 설정: snlib.yaml (서울 확장 시 mplib.yaml 등)
  src/bookexp/
    models.py  directory.py  d4l.py  books.py  holdings.py  router.py  solver.py  server.py
    closures/ rules.py  resolver.py
  data/manual/closures/  # 운영자 수기 대장 YYYY-MM.yaml (D20)
  scripts/   probe_apis.py  build_master.py  build_closures.py  run_scenario.py
  tests/     fixtures/d4l/*.json(목업)  scenarios/*.json  test_rules.py  test_solver.py  test_books.py  test_notices.py
```

---

## 4. 모델 배정 원칙 (토큰 절약)

| 모델 | 서브에이전트 | 맡는 일 | 쓰지 않는 일 |
|---|---|---|---|
| **Fable 5.2** | `architect` | 설계 동결, 빌더 평가와 배포 구조 결정, 기획서 서사, 최종 정합성 리뷰, Opus가 두 번 막힌 문제 | 코드 작성, 데이터 정리 |
| **Opus 5.5** | `implementer` (메인 세션도 Opus 권장) | 솔버, 휴관 규칙 파서, 공지 추출 파이프라인, 책 해석기, MCP 서버, 빌더 연동, 버그 수정 | 단순 반복 작업 |
| **Haiku 5.5** | `worker` | 다운로드·필터·정리, 설정 파일 작성, 테스트 픽스처, 테스트 반복 실행과 결과 비교, 문구·포맷, 체크리스트 | 설계 판단 |

**운영 규칙**

1. 메인 세션은 **Opus 5.5**로 연다 (구현이 대부분이라서). Fable은 아래 '게이트' 작업에서만 서브에이전트로 부른다.
2. 서브에이전트에게는 **파일 경로와 작업 카드 번호만** 넘긴다. 내용을 붙여 넣지 않는다.
3. 서브에이전트는 결과를 **파일로 저장**하고, 메인에는 **15줄 이내 요약**만 돌려준다.
4. 2장 '확정된 사실'은 다시 조사하지 않는다. 바뀐 게 의심될 때만 `worker`로 해당 URL 하나를 확인한다.
5. 같은 실패가 두 번 나면 `architect`에게 넘긴다. 세 번째 시도를 하지 않는다.
6. 런타임 LLM 호출(공지 추출, 입력 정규화)도 기본은 **Haiku**다. 정확도가 부족할 때만 올린다.

---

## 5. 작업 카드

표기: `[모델] ID 제목 — 의존 / 산출물 / 완료 기준`

### Phase 0 — 데이터 기반 (12/1~12/2)

- `[Haiku] T00` 저장소 초기화 — 없음 / `git init`, 폴더 구조(3.3), `requirements.txt` (`httpx`, `pydantic`, `holidays`, `pyyaml`, `beautifulsoup4`, `mcp`, `pytest`) / `pytest`가 빈 상태로 통과
- `[Haiku] T01` 정보나루 활성화 확인 + 성남 프로브 (**T01a** 키 없이 지역 코드·파라미터 확인 / **T01b** 키 활성 후 프로브와 응답 녹화 — `decisions.md` D16·D17. 12/4 18:00까지 미활성이면 architect 호출) — T00 / `scripts/probe_apis.py`를 성남으로 바꾸고 실행 로그 저장. 지역 코드는 정보나루 MCP `search_region_codes`나 API 매뉴얼에서 확인 (추측 금지) / libSrch로 성남 도서관 목록이 나오고, srchBooks → libSrchByBook → bookExist 한 바퀴가 성공
- `[Haiku] T02` 표준데이터 내려받기와 정리 — T00 / `data/raw/std_libraries.csv` → `data/processed/std_seongnam.json` (공공 + 작은도서관, 필드는 3.1 Library 기준) / 성남 행 수와 `00:00~00:00` 처리 여부 보고
- `[Haiku] T03` 도서관 마스터 매칭 — T01·T02 / `data/processed/library_master.json` (정보나루 `libCode` ↔ 표준데이터 행, 이름 정규화 + 좌표 300 m 이내) + `match_report.md` (매칭 안 된 목록) / 성남 공공도서관 19곳 매칭, 안 되는 곳은 예외 표에 사유와 `in_scope=false` (재개 조건: T01b 성공, D17)
- `[Opus] T04` 정기 휴관 규칙 파서 — T02 / `closures/rules.py`: `is_regular_closed(lib, date)`. 처리할 형식: `매주X요일`, `첫째 주 X+셋째 주 X`, `월+법정공휴일`, `신정/1월1일`, `설 연휴`, `추석 연휴`, 토요일 `00:00~00:00`. 한국 공휴일은 `holidays.KR` / 성남 표준데이터의 휴관일 문자열을 전부 해석하고, 단위 테스트 통과
- `[Fable] T05` ✅ 설계 동결 게이트 (완료 12/1, `decisions.md` D9~D18) — T02~T04 / `decisions.md`: 스키마 확정, 기본값(반경 3 km, 최대 2곳, 40분), 시연 출발지와 날짜 / Opus가 바로 구현할 수 있는 수준

### Phase 1 — 핵심 로직 (12/3)

- `[Haiku] T06m` 목업·픽스처 작성 — T05 / `decisions.md` D15대로 `tests/fixtures/d4l/{libSrch,srchBooks,libSrchByBook,bookExist}.json`, `tests/fixtures/library_master.mock.json`, `tests/fixtures/closures/pg_2026-12.json`, 그리고 D12의 `data/origins.json`(카카오 로컬 API로 좌표 확인, 추측 금지) / JSON이 열리고 D15 행렬과 일치
- `[Opus] T06pre` 모델과 접근 계층 — T05 / `models.py`(D10), `d4l.py`(D15: Live·Fixture·Cached 클라이언트) / 픽스처 모드 단위 테스트, 같은 날 재호출 0건

- `[Opus] T06` 책 해석기 (목업으로 먼저, 규칙은 D15) — T06m·T06pre / `books.py`: 제목(+저자) → srchBooks → 작품 단위로 묶기 → `Work[]`, 동명이서면 `disambiguation` 선택지 / 테스트: '구름빵'(단일), '어린 왕자'(번역본 여럿), 저자를 함께 준 경우
- `[Opus] T07` 소장 어댑터 (목업으로 먼저, D15. 실제 전환 조건은 D16) — T06m·T06pre / `holdings.py`: libSrchByBook(성남) → 반경 필터 → bookExist. 하루 캐시(`data/processed/cache/`), 호출 수 카운터, 키 마스킹 / 같은 날 다시 실행하면 API 호출 0건
- `[Haiku] T08` 임시 이동 시간 계산기 — T00 / `router.py`: 직선거리 × 1.3 ÷ 속도(도보 4.5 km/h, 대중교통은 대기 10분 + 20 km/h). 나중에 카카오맵으로 바꿀 수 있게 인터페이스 고정 / 단위 테스트
- `[Opus] T09` 솔버 — T04·T07·T08 (목업 마스터로 진행) / `solver.py` (3.2 + D13 규칙 전부) + 제약 플러그인 등록 구조 / 같은 입력을 10번 돌려 결과가 같고, `must_visit` 플러그인 예제 테스트 통과
- `[Haiku] T10` 시연 시나리오 픽스처 — T06 / `tests/scenarios/s1~s5.json`. 출발지·날짜는 `decisions.md` D12 표. s1·s2·s5는 목업 ISBN으로 먼저 쓰고, D16 전환 뒤 실제 ISBN으로 교체. **s2는 금요일로 해서 판교도서관 자료실 휴실을 유도.** s4는 `must_visit`, s5는 반경 확장 / 시나리오마다 '기대 행동' 한 줄 포함

### Phase 2 — 빌더 게이트 (12/4)

- `[Fable] T11` 빌더 평가와 배포 결정 — 빌더 가이드 / `decisions-builder.md`에 다섯 가지 답:
  1. 이미지·음성 입력이 되는지
  2. 현재 위치를 넘겨받을 수 있는지
  3. 카카오 도구(카카오맵, 톡캘린더, 나챗방)는 어떻게 연결하고 인증하는지 (심사위원이 실행할 때 포함)
  4. 외부 API를 부를 수 있는지, 서버 IP가 고정인지
  5. 배치 작업(공지 수집)을 어디서 돌리는지
  - 그리고 배포 구조(내 MCP 서버를 어디에 올릴지) 확정
- `[Opus] T12` 간단한 버전 배포 — T11 / 빌더에 최소 에이전트를 올려 운영 엔드포인트 확보 / 엔드포인트로 호출 성공

### Phase 3 — 운영자 확인 휴관 대장 (12/5~12/6, 2차 대조 12/10)

> snlib.go.kr은 robots.txt가 `Disallow: /`라서 **자동 수집을 하지 않는다** (스크립트·에이전트 브라우저 모두 금지). 세부 명세는 `decisions.md` D19~D21. 아래 카드가 예전 T13~T15를 대체한다.

- `[Haiku + 사용자] T13′` snlib 수기 설정 — D20 / `sources/snlib.yaml`의 `hours_url`·`loan_hours`·`loan_hours_checked_at` (worker는 틀, 값은 사용자가 이용시간 페이지를 보고 입력) / 필수 4곳(`sn-cpg`·`sn-pg`·`sn-ct`·`sn-sh`) `loan_hours` 채움, 목표 5 km 안 10곳, 형식 검증 통과. URL 200 점검은 하지 않는다 (`scripts/check_snlib_sources.py`는 더 돌리지 않음)
- `[Opus] T14′` 대장 검증·변환기 — D20 / `scripts/build_closures.py`, `data/manual/closures/2026-12.yaml`(틀), `tests/test_build_closures.py`. 출력 `data/processed/closures/2026-12.json`(`{coverage, events}`)과 `2026-12_review.md`. `closures/notices.py`·`crawl_notices.py`·LLM 추출은 만들지 않는다 / 판교 4일치 YAML → 12/4·12/18 `rooms`, 12/11·12/25 `all`. V2(요일)·V4(정기 규칙 대조)·V5(매주 휴실) 위반이 실패하는 테스트. 재실행 출력이 바이트 단위로 같음
- `[사용자] T14u` 대장 1차 입력 — T14′ / 필수 4곳(목표 10곳)의 12월 휴관안내·달력을 브라우저로 직접 보고 `data/manual/closures/2026-12.yaml` 작성 / `build_closures.py` 통과. 직후 s2를 다시 돌려 기대 행동 문장을 실제 결과에 맞춘다 (T10)
- `[사용자 + Haiku] T15′` 대장 2차 대조 (12/10) — T14u / `_review.md`를 공지·달력과 대조, `rechecked_at`·`calendar_checked` 기입 / `build_closures.py --strict` 통과, 차이 집계(표준데이터로는 열림인데 실제 대출 불가인 날) 확정. 이후 12/21까지 대장 동결
- `[Opus] T16` 휴관 통합 판정 (구현 완료, 보완만) — T04·T14′ / `closures/resolver.py`는 그대로. `service.py`가 `coverage`의 확인일을 읽어 `PlanSet.warnings`에 "휴관·휴실 정보: 도서관 공지를 운영자가 확인해 입력 (확인일 …). 방문 전 도서관 공지를 확인하세요." 한 줄 추가 (D20) / live 모드 s2에서 판교도서관이 제외되고 상세 공지 URL과 확인일 문구가 붙는다

### Phase 4 — 에이전트 통합 (12/7)

- `[Opus] T17` MCP 서버 — T09·T16 / `server.py` 도구:
  - `resolve_books(titles[])`
  - `plan_library_trip(BookRequest)` → `PlanSet`
  - `get_library_status(library_id, date)`
  - `expand_radius(request, radius_km)`
  - 완료 기준: 시나리오 5개가 MCP로 실행된다
- `[Opus] T18` 빌더 에이전트 흐름 — T11·T17 / 대화 흐름:
  1. 입력을 정규화한다
  2. 출발지를 묻는다 (기본값은 현재 위치)
  3. 동명이서면 고르게 한다
  4. 2~3안을 제시한다
  5. 반경 확장을 제안한다
  6. 안을 고르면 톡캘린더 등록 여부를 묻는다 (방문일 + 반납 예정일 = 대출일 + `loan_days`)
  7. 나챗방으로 요약을 보내고, 카카오맵 길찾기를 연결한다
  - 이동 시간 계산기를 카카오맵으로 바꾼다 (가능하면)
- `[Haiku] T19` 사용자 문구와 포맷터 — T17 / 응답 템플릿(한국어), 나챗방 200자 요약기, 경고·근거 문구 / 200자 초과 테스트

### Phase 5 — 품질 확인 (12/8)

- `[Haiku] T20` 일관성 반복 테스트 — T18 / 시나리오마다 5번 실행해서 비교한 `consistency_report.md` / 불일치 0건
- `[Opus] T21` 수정 — T20 / 이슈 해결 / T20 재통과

### Phase 6 — 제출 (12/9~12/11)

- `[Fable] T22` 기획서 초안 — 전체 / 공식 양식에 맞춘 원고:
  - 문제(부모, 대출 한도, 흩어진 휴관 정보), 대상, 기능, 구성도, 테스트 시나리오
  - 확장안(서울 41계열 → 설정만 추가), 호출 한도 서술(1장)
  - **기획서에 쓴 기능 = 실제로 작동하는 기능**인지 점검표 포함
  - 휴관 정보는 "운영자 확인 휴관 대장"으로 쓴다. "자동 수집·크롤링·실시간·LLM 공지 해석"은 쓰지 않는다. 한계(robots.txt 준수, 반영 범위 M곳·12월, 확인일 이후 미반영)와 확장 경로를 먼저 밝힌다 (`decisions.md` D21)
- `[Haiku] T23` 시연 영상 대본과 촬영 목록 — T22 / 5분 이내. s2(금요일 자료실 휴실)를 핵심 장면으로. 제외 사유·공지 URL·확인일 문구가 화면에 보이게 하고, 대장 → 검증 → 되읽기 표를 15초 안팎으로 보여 준다 (D21)
- `[Haiku] T24` 증빙 자료 — 2장 / 외부 데이터와 도구의 출처·이용조건 정리 PDF 원고
- `[Fable] T25` 최종 정합성 리뷰 — T22~T24 / 기획서 ↔ 엔드포인트 ↔ 영상 일치 확인, 제출 체크리스트 / 12/10 1차 제출, 12/11 15:00 전 최종 제출

---

## 6. 일정 요약

| 날짜 | 작업 카드 |
|---|---|
| 12/1(화) | 설계 완료, 키 발급 ✅ → T00, T02 |
| 12/2(수) | T01a, T06m, T06pre, T08 (T01b·T03은 키 활성 후) |
| 12/3(목) | T06~T10 |
| 12/4(금) | T11, T12 (빌더 오픈) |
| 12/5~6 | T13′, T14′, T14u(사용자 입력), T16 보완 — Opus 남는 시간은 T18 빌더 연동으로 |
| 12/7 | T17~T19 |
| 12/8 | T20, T21 |
| 12/9 | T22, T23, T24 |
| 12/10 | T15′(대장 2차 대조, 동결) → T25 → 1차 제출 |
| 12/11 | 최종 제출 (15:00 전) |

---

## 7. 위험 요소와 대응

| 위험 | 대응 |
|---|---|
| 정보나루 키 활성화가 늦어짐 | T02~T04, T08, T13은 키 없이 진행. T06·T07·T09는 목업으로 먼저 만든다 (`decisions.md` D15, 전환 조건 D16). 12/4 18:00까지 미활성이면 architect가 대안 결정 (D17). 실제 모드 실패 시 목업으로 자동 전환하지 않는다 |
| 빌더가 이미지·음성·위치를 지원하지 않음 | 채팅만으로 완결되게 설계됨 (D6). 기획서에는 지원되는 채널만 쓴다 (기획과 실행의 일치) |
| 카카오 도구 인증 때문에 심사위원이 실행하지 못함 | 캘린더와 나챗방은 선택 기능. 핵심 결과는 로그인 없이 나오게 한다 |
| snlib robots.txt가 자동 수집을 전면 금지 | 운영자 확인 휴관 대장으로 대체 (`decisions.md` D19~D21). 필수 4곳·목표 10곳·12월만. 나머지는 "휴관안내 미확인, 정기 규칙만 적용" 경고 |
| 수기 입력 오타·누락 | 요일 쌍 검증, 표준데이터 규칙 대조, 공지·달력 대조, 12/10 되읽기 (D20) |
| 확인일 이후 임시 공지가 올라옴 | 대장은 12/10 동결. 결과마다 확인일과 "방문 전 도서관 공지 확인" 문구 |
| 정기 운영시간이 열람실 기준이라 오해할 수 있음 | 대출 판단은 자료실 기준. 공지와 이용시간 페이지 정보를 우선한다 |
| 심사 기간 중 데이터가 바뀌어 결과가 달라짐 | 결과에 기준 시각을 표시한다. 제출 후에는 코드를 고치지 않는다 (데이터 캐시 갱신만) |

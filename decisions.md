# decisions.md — T05 설계 동결 (2026-12-01, architect)

> HANDOFF와 어긋나면 **이 문서가 우선**한다. 형식: 결정 / 이유 / 영향받는 작업 카드.
> 표시: [확인] = 저장소 데이터로 확인함, [미검증] = 키 활성 후 T01b에서 확인해야 함.

## 0. 현재 상태 (근거)

- T00·T02·T04 완료. `data/processed/std_seongnam.json` 40행 (공공 19 + 작은도서관 21). [확인]
- 정보나루 키 미활성 ("API 활성화 상태가아닙니다."). T01 막힘, T03 보류.
- 판교아지트 근사 좌표(37.3957, 127.1105 — 분석용 근사값, 확정값 아님)에서 직선거리: [확인, 오차 ±0.2 km]
  - 3 km 안 공공: 판교어린이 `sn-cpg` 약 0.9 / 판교 `sn-pg` 약 1.8 / 중앙 `sn-ct` 약 2.3 / 서현 `sn-sh` 약 2.4
  - 3~5 km: 운중 `sn-uj` 3.2 / 수내 `sn-sn` 3.5 / 고등 `sn-gd` 3.6 / 책테마파크 `sn-bt` 3.8 / 분당 `sn-bd` 4.2 / 중원 `sn-jw` 4.7
- 표준데이터 `hours`에는 `sun` 값이 전부 null이고, 07:00~23:00은 열람실 시간이다 (자료실 시간 아님).

---

## D9. 범위 축소 — 후보는 "정보나루 코드가 매칭된 공공도서관"만

- **결정**: 솔버 후보는 `in_scope=true`인 도서관만. `in_scope = (std_type이 작은도서관이 아님) and (d4l_code가 있음)`. 작은도서관 21곳은 마스터에 남기되 `in_scope=false`. 경기성남교육도서관은 매칭되면 포함하되 `notice_coverage=false` (정기 규칙만 적용 + "공지 미수집, 방문 전 확인" 경고). 판교대장도서관은 표준데이터에 없으므로 v1 제외 (libSrch에 나오면 T03 예외 표에 "제외"로 기록만).
- **이유**: 작은도서관은 정보나루 소장 조회 대상인지 불확실하고, 공지가 `snlib.go.kr/small` 하나에 섞여 있어 수집 비용이 크다. 기획서에는 "성남시 공공도서관 N곳"으로 정확히 쓴다 (기획과 실행의 일치).
- **영향**: T03, T07, T09, T13(공공 18곳 + 교육도서관은 설정 제외), T22

## D10. 스키마 확정 (`src/bookexp/models.py`, pydantic v2)

HANDOFF 3.1에서 바뀐 것만 표시(★). 모든 시각은 Asia/Seoul, `HH:MM` 문자열. 모든 목록은 정해진 순서로 정렬해 출력한다.

```text
BookRequest
  books[1..8]: {title, author?, publisher?, isbn?, edition_policy: "any"|"exact" = "any"}   ★ 최대 8권
  origin: {source: "current"|"place"|"address"|"preset", label, lat, lng}                   ★ preset 추가, lat/lng 필수
  date: YYYY-MM-DD (오늘 ~ 오늘+30일)
  depart_at: HH:MM        ★ arrive_after 대체. 생략 시: date가 오늘이면 현재 시각을 10분 단위 올림, 아니면 "10:00"
  finish_by?: HH:MM       ★ depart_by 대체. 마지막 도서관 도착 시각의 상한
  radius_km: float = 3.0 (1~10)
  max_libraries: int = 2 (1~3)
  max_travel_min: int = 40 (10~120)
  transport: list["walk"|"transit"] = ["walk","transit"]
  cards: int = 1 (1~4)
  constraints[]: {type: "must_visit"|"exclude", library_id}                                 ★ v1은 두 종류만

Work {work_id, title_norm, author_norm, isbns[<=3], display{title, author, publisher, year, cover?}}
  work_id = "w-" + sha1(title_norm + "|" + author_norm)[:10]

Library  (std_seongnam.json 필드 그대로 + ★)
  {id, d4l_code, std_name, std_type, region, address, lat, lng, homepage, phone,
   site_family, site_path, loan_limit, loan_days,
   hours{weekday, sat, sun, holiday}   # "HH:MM-HH:MM" | "closed" | null
   regular_rule, rooms{}, std_as_of,
   ★ loan_hours?: {weekday, sat, sun, holiday}   # 자료실(대출) 시간. T13에서 이용시간 페이지로 채움
   ★ in_scope: bool, ★ notice_coverage: bool}

ClosureEvent {library_id, date, scope: "all"|"rooms"|"children_room",
              type: "regular"|"holiday"|"temporary"|"short_hours"|"special_service",
              hours?, note, source_url, posted_at, confidence: 0~1}

Availability {library_id, isbn, has_book, loan_available, as_of(YYYY-MM-DD)}

★ DayStatus {library_id, date, borrowable: bool, loan_window?: [start, end],
             reasons[], source_urls[], warnings[]}

Plan {plan_id: "A"|"B"|"C", label, signature,
      visits[{library_id, library_name, arrive_at, mode, leg_min, books[{work_id, isbn}]}],
      books_got: int, books_missing[work_id], travel_min: int, reasons[], warnings[], radius_km}
  signature = sha1(정렬 키를 고정한 visits JSON)[:12]

★ MissingBook {work_id, cause: "not_held"|"on_loan"|"closed_only"|"capacity", detail, library_ids[]}
★ Excluded    {library_id, library_name, reason, source_url?, works_held[work_id]}

PlanSet {request(정규화된 BookRequest 그대로), plans[0..3], missing[MissingBook], excluded[Excluded],
         radius_suggestion?: {radius_km, extra_books, library_ids[]},
         disambiguation?: [{query, options[Work]}], data_as_of, warnings[]}
```

- **이유**: (1) `depart_at`을 정규화 단계에서 확정해 두면 솔버가 '현재 시각'을 보지 않는다 → 같은 입력 = 같은 출력. (2) `Excluded`와 `MissingBook.cause="closed_only"`가 시연 핵심 장면("판교도서관에 있지만 금요일 자료실 휴실")을 데이터로 만든다. (3) `PlanSet.request`를 그대로 돌려주면 재실행 비교(T20)가 쉽다.
- 출력에 실행 시각·난수·UUID를 넣지 않는다. `data_as_of`는 캐시 날짜에서 온다. 이동 시간은 분 단위 올림 정수, 거리는 소수 둘째 자리.
- **영향**: T06, T07, T08, T09, T14, T16, T17

## D11. 기본값과 고정 상수

| 항목 | 값 | 비고 |
|---|---|---|
| 반경 | 3 km (1~10) | 원점~도서관 haversine 직선거리 `<=` |
| 최대 방문 | 2곳 (1~3) | |
| 최대 이동 | 40분 | **편도 합계**: 출발지→1번째→…→마지막. 귀가 구간과 체류 시간은 넣지 않는다 |
| 체류 시간 | 도서관당 20분 | 도착 시각 계산에만 쓴다 |
| 마감 여유 | 대출 창 종료 20분 전까지 도착 | |
| 구간 이동 시간 | 허용된 수단 중 최솟값, 동률이면 walk | T08 공식 그대로 |
| 책 수 | 최대 8권, 작품당 ISBN 최대 3개 | 호출 한도 (D15) |
| 후보 수 | 거리순 12곳 | |
| 일요일 운영시간 | `sun`이 null이면 `holiday` 값을 쓴다 | [확인] holiday가 closed인 곳은 전부 휴관일 문자열에 '일'이 있음 |
| 대출 창 | `loan_hours` 있으면 그것, 없으면 `hours ∩ 09:00~18:00` + 경고 "자료실 운영시간 미확인, 09~18시로 가정" | 열람실 23시를 대출 가능으로 오해하지 않기 위함 |
| 시간대 | Asia/Seoul. 현재 시각은 `clock` 인자로 주입 | 테스트 고정 |

- **영향**: T08, T09, T13(`loan_hours` 수집 항목 추가), T16

## D12. 시연 출발지와 날짜

- **출발지**: 카카오 판교아지트 (성남시 분당구 판교역로 166). 프리셋 출발지 파일 `data/origins.json` = 판교아지트, 판교역, 정자역, 서현역, 수내역, 야탑역. **좌표는 추측하지 않고** 카카오 로컬 API(키워드/주소 검색, `.env`의 카카오 키)로 한 번 받아 저장한다. 프리셋 이름이 들어오면 좌표 조회 없이 이 파일을 쓴다 (심사 재실행 일관성).
- **핵심 시연일: 2026-12-18(금)**. 심사 기간(12/15~18) 안의 금요일이라 심사위원이 "이번 주 금요일"로 실행해도 같은 장면이 나온다.
  - 판교도서관: 표준데이터로는 **개관**(셋째 금은 규칙에 없음), 공지로는 **자료실 휴실** → 공지 수집의 가치가 드러남
  - 서현도서관: 표준데이터 규칙(첫째·셋째 금)으로 **정기 휴관** [확인: 12/18은 셋째 금요일]
  - 판교어린이·중앙: 정기 규칙상 개관 (공지에 따른 휴실 여부는 T14 이후 확정)
  - 12/11(금)은 쓰지 않는다: 둘째 금 정기 휴관이라 표준데이터만으로도 잡혀서 차별점이 안 보인다.
- **기준 시연일: 2026-12-16(수)** — 3 km 안 4곳 모두 정기 규칙상 개관.

| 시나리오 | 출발지 | 날짜 | 기대 행동 |
|---|---|---|---|
| s1 기본 | 판교아지트 | 12/16(수) 10:00 | 2곳 방문 A안 + 1곳 B안, 근거·기준일 표시 |
| s2 핵심 | 판교아지트 | 12/18(금) 10:00 | 판교(자료실 휴실, 공지 근거 URL)·서현(정기 휴관)이 `excluded`에, 해당 책은 `closed_only` |
| s3 주말 | 정자역 | 12/19(토) 14:00 | 토요일 시간 적용, 동명이서 선택 1회 |
| s4 제약 | 서현역 | 12/16(수) | `must_visit` 반영 |
| s5 확장 | 판교역 | 12/16(수) | 3 km에서 못 빌린 책 → "5 km로 넓히면 +N권" |

- 시연 영상은 날짜를 말로 명시한다 ("12월 18일 금요일에").
- **영향**: T10, T18, T23

## D13. 솔버 명세 (HANDOFF 3.2 보완)

1. **범위 안 도서관** = `in_scope` and 거리 `<= radius_km` and `exclude` 아님. 거리순(동률은 id순) 12곳.
2. 각 도서관의 `DayStatus`를 구한다. `borrowable=false`인 곳은 후보에서 빼고 `excluded`에 넣는다 (그 도서관이 가진 작품 목록 포함 — 그래서 **휴관 도서관도 소장 조회는 한다**).
3. 작품 w를 도서관 l에서 빌릴 수 있다 = w의 ISBN 중 `has_book and loan_available`인 것이 있다. 여러 개면 `Work.isbns` 순서상 앞의 것.
4. 크기 1~`max_libraries` 조합 × 방문 순서 전부. 각 순서에서:
   - 도착 시각 = `depart_at` + 구간 이동 + 앞 도서관 체류(20분). 모든 도착이 대출 창 안(종료 20분 전까지), `finish_by` 이내, 편도 합계 `<= max_travel_min`.
   - 배정: 작품마다 최대 한 곳, 도서관별 `loan_limit × cards` 이내에서 권수 최대. 전수 탐색(8권 × 3곳 이하)으로 구하고, 동률이면 "요청 순서상 앞 작품을 방문 순서상 앞 도서관에" 배정한 쪽.
   - 한 권도 배정되지 않은 도서관이 있으면 그 조합은 버린다. `must_visit` 도서관이 없으면 버린다.
   - 같은 도서관 집합에서는 (권수 내림, 이동 시간 오름, 방문 id열 사전순) 1위 순서만 남긴다.
5. 전체 정렬 키 = (권수 내림, 방문 수 오름, 이동 시간 오름, 방문 id열 사전순).
6. **안 선택 (HANDOFF 규칙 5를 교체)** — 기존 규칙은 A가 이미 권수 최대라 B가 항상 A와 겹친다.
   - **A "가장 많이 빌리기"** = 정렬 1위.
   - **B "한 곳만 들르기"** = 방문 1곳인 안 중 (권수 내림, 이동 시간 오름, id) 1위. A와 같으면 뺀다.
   - **C "가장 가까운 곳"** = 권수가 `ceil(A 권수 / 2)` 이상인 안 중 (이동 시간 오름, 권수 내림, 방문 수 오름, id) 1위. A·B와 같으면 뺀다.
   - 안이 하나도 없으면 `plans=[]` + `missing`·`excluded`·`radius_suggestion`으로 설명한다.
7. `missing` 원인 우선순위: `closed_only`(휴관·휴실 도서관에만 대출 가능) > `on_loan`(소장하나 전부 대출 중) > `capacity`(한도·방문 수 때문에) > `not_held`.
8. **반경 확장**: A에 못 빌린 책이 있을 때만. 5→7→10 km 중 현재 반경보다 큰 값으로 순서대로 다시 풀어, A의 권수가 처음 늘어나는 반경과 증가분을 제시. `max_travel_min`은 그대로 둔다. 당일 정보나루 호출 수가 400건을 넘었으면 확장을 건너뛰고 경고를 붙인다.
9. 제약 플러그인: `Constraint` 프로토콜 `check(candidate_plan, ctx) -> (ok, reason)`. 레지스트리에 등록. 기본 등록: 대출 한도, 대출 창, `max_travel_min`, `finish_by`, `must_visit`, `exclude`.
10. 솔버는 `ClosureResolver` 인터페이스(`status(lib, date) -> DayStatus`)만 본다. T09에서는 `RegularOnlyResolver`(rules.py + D11 대출 창)와 "고정 이벤트 목록을 받는 구현"으로 테스트하고, T16이 정식 구현으로 교체한다.

- **영향**: T09, T16, T17, T19

## D14. 휴관 판정 규칙 (T14·T16용)

- **결정**: 닫힘 = 정기 규칙 **또는** 공지 이벤트(`scope`가 `all`·`rooms`, `confidence >= 0.6`). 공지의 `special_service`(특별 개관) 이벤트만 정기 휴관을 뒤집는다. `children_room`은 어린이도서관(`site_path`가 `c`로 시작하는 cpg·cjw)이면 `rooms`로 취급, 나머지는 경고만. `confidence < 0.6`은 제외하지 않고 경고만.
- "매주 금요일 자료실 휴실" 같은 반복 문장은 T14가 **그 공지가 다루는 달의 날짜별 이벤트로 펼쳐서** 저장한다 (새 타입을 만들지 않음). 요청 날짜의 달에 해당 도서관 월별 휴관안내가 없으면 경고 "M월 휴관안내 미게시, 정기 규칙만 적용".
- **이유**: 잘못 "열림"이라고 하는 쪽이 헛걸음이라 더 나쁘다. 보수적으로 합집합.
- **영향**: T14, T16

## D15. 정보나루 접근 계층과 목업 (T06·T07을 키 없이 진행)

- **결정**: 새 파일 `src/bookexp/d4l.py`에 접근 계층을 하나 둔다. `books.py`·`holdings.py`는 이것만 쓴다.

```text
class D4LClient(Protocol):
    def get(self, endpoint: str, params: dict[str, str]) -> dict   # 원본 JSON(response 포함) 그대로

LiveD4LClient     : httpx GET http://data4library.kr/api/{endpoint}, authKey·format=json을 붙임. 오류·로그에서 키 마스킹
FixtureD4LClient  : tests/fixtures/d4l/{endpoint}.json 을 읽음
CachedD4LClient(inner, cache_dir, clock) : 하루 캐시 + 호출 수 카운터. 두 클라이언트 모두 감쌀 수 있음
```

- **목업 위치와 형태**: `tests/fixtures/d4l/{libSrch,srchBooks,libSrchByBook,bookExist}.json`. 각 파일은 `{"_mock": true, "entries": {"<정규 키>": <원본 응답>}}`.
  - 정규 키 = `authKey`·`format`·`pageNo`·`pageSize`를 뺀 파라미터를 이름순으로 `k=v&k=v` (예: `title=구름빵`, `isbn=9790000000011&region=MOCK`, `isbn13=9790000000011&libCode=MOCK_sn-pg`).
  - 키가 없을 때: `bookExist`는 `hasBook=N, loanAvailable=N` 응답, 나머지는 `FixtureMissing` 예외 (빠진 픽스처가 조용히 지나가지 않게).
- **목업 응답 모양** [미검증 — 공개 매뉴얼 기억 기준. 파서는 없는 필드에 관대하게, T01b에서 계약 테스트로 확정]:

```text
srchBooks     {"response": {"numFound": n, "docs": [{"doc": {"bookname","authors","publisher","publication_year",
                             "isbn13","vol","bookImageURL","loan_count"}}]}}
libSrchByBook {"response": {"numFound": n, "libs": [{"lib": {"libCode","libName","address","latitude","longitude","homepage","closed","operatingTime"}}]}}
bookExist     {"response": {"request": {"isbn13","libCode"}, "result": {"hasBook": "Y"|"N", "loanAvailable": "Y"|"N"}}}
libSrch       {"response": {"numFound": n, "libs": [{"lib": {…libSrchByBook과 같은 필드…}}]}}
오류          {"response": {"error": "…"}}
```

- **가짜 값 규칙**: 목업 ISBN은 `9790000`으로 시작하는 13자리(실제 도서 ISBN과 겹치지 않는 대역), 목업 도서관 코드는 `MOCK_{library_id}`, 지역 코드는 `MOCK`. 목업용 마스터는 `tests/fixtures/library_master.mock.json` (std_seongnam.json 공공 19곳에 `d4l_code=MOCK_{id}`, `in_scope=true`를 채운 것).
- **목업 내용 (s1·s2·s5가 성립하는 최소 행렬)** — 소장/대출가능:

| 작품 | cpg | pg | ct | sh | uj(3.2 km) |
|---|---|---|---|---|---|
| 구름빵 (저자 그룹 1개, ISBN 2) | Y/Y | Y/Y | - | - | - |
| 어린 왕자 (저자 표기 3종, ISBN 6 이상) | - | Y/Y | Y/N | Y/Y | - |
| 아몬드 | - | Y/Y | Y/Y | - | - |
| 긴긴밤 | Y/Y | - | Y/Y | - | Y/Y |
| 불편한 편의점 | - | Y/N | - | - | Y/Y |

  - 12/16(수) 기대: A = 2곳 4권(판교 + 중앙 또는 판교어린이), B = 판교 1곳 3권, C = 판교어린이 1곳 2권, 불편한 편의점은 `on_loan`, 확장 제안 "5 km → +1권"(판교 3권 + 운중 2권).
  - 위 기대값은 손계산이다. 이동 시간이 40분 경계에 가까우니 T09에서 실제 좌표로 계산해 확정하고, 확장 제안이 안 나오면 **솔버가 아니라 행렬을** 조정한다.
  - 12/18(금) 기대 (`tests/fixtures/closures/pg_2026-12.json`에 HANDOFF 2.2의 확인된 4일치 이벤트를 넣음): 판교·서현 `excluded`, 어린 왕자는 `closed_only`, A = 3권.
- **모드**: 환경 변수 `D4L_MODE=fixture|live`. 서버 기본값은 `live`, pytest는 항상 `fixture`를 명시해 주입한다. **`live`에서 실패했을 때 목업으로 자동 전환하지 않는다** — 사용자·심사위원에게 가짜 소장 정보가 나가면 안 된다. 오류 문구로 끝낸다.
- **하루 캐시**: `data/processed/cache/d4l/{YYYY-MM-DD}/{endpoint}/{sha1(정규 키)}.json` = `{params(키 제외), fetched_at, response}`. 호출 수는 같은 폴더 `_calls.json`. 오류 응답은 캐시하지 않는다. `Availability.as_of` = 캐시 날짜 − 1일 (전날 기준).
- **호출 절차 (T07)**: ISBN마다 `libSrchByBook`(성남) 1건 → 소장 도서관 중 **범위 안**인 곳만 `bookExist`. 5권 × ISBN 2개 × 범위 안 4곳이면 최대 약 50건. 최악(8권 × 3 ISBN × 12곳)도 약 310건으로 하루 500건 이내이고, 같은 날 재실행은 0건.
- **책 해석 규칙 (T06)**:
  - `title_norm` = NFKC → 괄호와 `:`·`-`·`=` 뒤 부제 제거 → 공백·문장부호 제거 → 소문자. `author_norm` = 첫 저자에서 역할어(지은이, 글, 그림, 저, 옮긴이, 역, 원작 등) 제거 후 공백 제거. 한쪽이 다른 쪽의 접미인 저자명은 같은 그룹으로 합친다 (예: 생텍쥐페리 / 앙투안드생텍쥐페리).
  - 요청 제목과 `title_norm`이 같은 문서만 남기고 저자 그룹으로 묶는다. 그룹 1개거나, 요청에 저자가 있어 한 그룹과 맞거나, 1위 그룹의 `loan_count` 합이 2위의 3배 이상이면 자동 선택. 아니면 `disambiguation`(대출 수 내림 상위 5개).
  - ISBN은 `loan_count` 내림 → `isbn13` 오름으로 정렬해 상위 3개 (`exact`면 지정 ISBN 1개). 세트·권차(`vol` 있음)는 뺀다.
- **이유**: 접근 계층을 원본 응답 단위로 끊으면, 키가 열렸을 때 바꾸는 것은 클라이언트 하나와 픽스처뿐이고 파서·솔버는 그대로다.
- **영향**: T06, T07, T09, T10, 신규 T06m

## D16. 실제 API로 전환하는 조건 (전부 충족해야 함)

1. `libSrch`가 오류 없이 응답한다 (T01b).
2. `scripts/probe_apis.py`가 srchBooks → libSrchByBook → bookExist 한 바퀴를 돌고, 원본 응답을 `data/processed/d4l_recorded/{endpoint}.json`에 **목업과 같은 `entries` 형식**으로 저장한다 (키 마스킹).
3. 계약 테스트 `tests/test_d4l_contract.py`: `books.py`·`holdings.py` 파서가 녹화본을 오류 없이 해석한다. 필드 이름이 다르면 **파서와 목업을 녹화본에 맞춰 고친다** (목업이 기준이 아니다).
4. `library_master.json`에 공공도서관의 `d4l_code`가 채워져 있다 (T03).
5. 그다음 `.env`에 `D4L_MODE=live`, 시나리오 s1을 실제로 한 번 실행해 호출 수와 캐시 재실행 0건을 확인한다.
6. 전환 뒤 목업은 단위 테스트 전용으로 남긴다. T10 시나리오는 실제 ISBN으로 다시 쓴다.

- **영향**: T01, T03, T06, T07, T10

## D17. T01·T03 재개 조건과 마감선

- **T01을 둘로 나눈다.**
  - **T01a (키 불필요, 지금 가능)**: 정보나루 API 매뉴얼 또는 공식 MCP `search_region_codes`로 경기도·성남시 지역 코드와 4개 엔드포인트의 파라미터 이름을 확인해 `probe_apis.py`의 `D4L_REGION`·`D4L_DTL_REGION`에 적는다. 추측 금지. (참고 가설, 미검증: region 31 / dtl_region 31020 — 반드시 문서로 확인)
  - **T01b (키 활성 후)**: 하루 한 번(오전) 프로브를 돌려 활성 여부를 확인한다. `libSrch` 성공 시 D16의 2번까지 수행.
- **T03 재개 조건**: T01b 성공 + `libSrch` 녹화본 존재. 매칭 기준은 카드 그대로(이름 정규화 + 300 m). 완료 기준을 "성남 공공 19곳 매칭, 안 되는 곳은 예외 표에 사유와 `in_scope=false`"로 바꾼다.
- **마감선**: **12/4(금) 18:00까지 미활성**이면 메인이 architect를 불러 대안(정보나루 공식 MCP 경유 가능 여부, snlib 통합검색 수집)을 결정한다. 그 전까지 사용자가 할 일: 정보나루 마이페이지에서 인증키 승인 상태 확인, 필요하면 사무국 문의. 12/7(T17) 전에는 반드시 실제 데이터로 돌아야 한다.
- **영향**: T01, T03, 일정 표

## D18. 작업 순서 조정

- 12/2: T01a(Haiku), **T06m**(Haiku: D15의 목업 4파일 + `library_master.mock.json` + `closures/pg_2026-12.json` + `data/origins.json`), **T06pre**(Opus: `models.py` D10 + `d4l.py` D15), T08(Haiku)
- 12/3: T06·T07(Opus, 목업 기준), T09(Opus). T10은 s1·s2·s5를 목업 ISBN으로 먼저 쓰고 D16 이후 실제 ISBN으로 교체.
- T13에 수집 항목 추가: 도서관별 자료실 `loan_hours` (이용시간 페이지). → **D20에서 수기 입력으로 바뀜.**

---

# 추가 결정 — snlib robots.txt 전체 금지 대응 (2026-12-01 저녁, architect)

> 배경: `snlib.go.kr/robots.txt`가 `User-agent: *` / `Disallow: /`. 자동 수집(T13 URL 점검, T14 수집, T15 평가셋)은 하지 않는다. 우회(UA 변경, 검색엔진 캐시·아카이브 경유, 헤드리스 브라우저, **AI 브라우저 에이전트로 페이지 열기 포함**)도 하지 않는다. snlib 페이지는 **사람이 자기 브라우저로 직접** 연다.

## D19. 공지 데이터 확보 방식 — "운영자 확인 휴관 대장" (사람이 읽고, 기계가 검증)

- **결정**:
  1. **v1(제출본)**: 운영자(사용자)가 도서관별 "M월 휴관안내" 공지와 홈페이지 달력을 직접 열람해, **사실(날짜·범위·게시일·공지 URL)만** 수기 대장에 적는다. 공지 원문·이미지는 저장소에 넣지 않는다. 스크립트가 대장을 검증해 `resolver.load_closures`의 형식 2(`{coverage, events}`)로 만든다. 런타임과 스크립트는 snlib에 요청을 보내지 않는다.
  2. **범위**: 필수 = 판교아지트 3 km 안 4곳(`sn-cpg`, `sn-pg`, `sn-ct`, `sn-sh`). 목표 = 5 km 안 10곳(+ `sn-uj`, `sn-sn`, `sn-gd`, `sn-bt`, `sn-bd`, `sn-jw`). 나머지 8곳은 입력하지 않고, 이미 있는 경고 "M월 휴관안내 미확인, 정기 규칙만 적용"으로 나간다. 대상 달은 2026-12만 (1월 안내는 마감 전에 올라오지 않을 것으로 본다. 1월 날짜 요청은 같은 경고).
  3. **병행(제출에 의존하지 않음)**: 사용자가 성남시 도서관에 "휴관 공지의 주기적 수집 허락 또는 공식 제공 경로(공공데이터·RSS)"를 문의한다. 답이 오면 기획서 확장안에 사실대로 적고, 안 오면 "문의함(날짜), 회신 대기"로만 적는다. 허락이 와도 **제출 전에는 자동 수집기를 만들지 않는다** (일정).
  4. **LLM 공지 추출은 v1에서 뺀다.** 런타임 Anthropic 키도 없고, 사람이 확인한 값이 근거로 더 강하다. 런타임 LLM은 빌더의 입력 해석만 남는다.
  5. **제출 후 동결**: 12/10 재확인본으로 대장을 고정하고 결과 발표(12/21)까지 바꾸지 않는다 (대장은 배포물의 일부라 코드와 같이 취급). 그 사이 새 임시 공지는 반영되지 않으므로 모든 결과에 확인일과 "방문 전 도서관 공지 확인" 문구를 붙인다.
- **이유**: (1) robots 규칙을 지키면서 시연 핵심 장면(D12, 12/18 판교 자료실 휴실)을 **실제 데이터**로 유지하는 길이다. (2) 재실행 일관성(30점)에는 고정된 대장이 수집기+LLM보다 유리하다. (3) 12/5~6의 Opus 이틀치(수집기·추출기·평가셋)가 반나절로 줄어 빌더 연동에 시간을 돌릴 수 있다. (4) 입력량이 작다: 도서관 10곳 × 달 1개, 약 1시간으로 추정.
- **영향**: T13, T14, T15, T16, T17(경고 문구), T19, T22, T23, T24, T25. HANDOFF 2.1·3장 그림·5장·7장.

## D20. 대장 형식·위치·검증 (T13·T14·T15·T16 재정의)

**파일**

| 파일 | 누가 | 내용 |
|---|---|---|
| `data/manual/closures/2026-12.yaml` | 사람 (틀은 worker) | 수기 대장 (원본) |
| `data/processed/closures/2026-12.json` | `scripts/build_closures.py` | `{coverage, events}` — 런타임이 읽는 것. 손으로 고치지 않는다 |
| `data/processed/closures/2026-12_review.md` | 같은 스크립트 | 되읽기 표 + 정기 규칙과의 차이 집계. (`service.py`는 `*.json`만 읽으므로 같은 폴더에 둬도 된다) |
| `sources/snlib.yaml` | 사람 | 도서관별 `hours_url`, `loan_hours`, `loan_hours_checked_at` (수기) |

**대장 YAML** (달마다 파일 하나. 날짜는 `일 + 요일` 쌍으로 적는다 — 요일이 오타 검출 장치)

```yaml
month: "2026-12"
libraries:
  sn-pg:
    status: confirmed            # confirmed | not_posted | unchecked
    notice_title: "…12월 휴관안내"     # 제목만. 본문은 옮기지 않는다
    notice_url: "https://www.snlib.go.kr/pg/20001/bbsPostDetail.do?postIdx=…"   # 주소창에서 복사한 상세 URL
    posted_at: "2026-11-24"
    checked_at: "2026-12-05"     # 1차 입력일
    rechecked_at: null           # 2차 대조일 (12/10)
    calendar_checked: false      # 홈페이지 달력(전체휴관일/자료실휴관일)과 대조했는가
    weekly_rooms_closed: [금]    # 공지에 "매주 X요일 자료실 휴실" 문장이 있을 때만
    closed_all:   [{day: 11, wd: 금}, {day: 25, wd: 금, note: 성탄절}]
    closed_rooms: [{day: 4, wd: 금, note: 일반열람실 개방}, {day: 18, wd: 금}]
    short_hours:  []             # {day, wd, hours: "09:00-17:00", note}
    special_open: []             # {day, wd, note}  정기 휴관일인데 여는 날
    children_room_closed: []     # {day, wd, note}
    extra: []                    # 월별 안내 밖의 임시 공지: {day, wd, scope: all|rooms, note, url, posted_at}
    uncertain: []                # 판단이 애매한 날: {day, wd, scope, note} → confidence 0.5 (경고만)
    rule_exceptions: []          # 정기 규칙과 다른 날을 일부러 둘 때: {day, wd, note}
```

(위 예시의 값은 형식 설명용이다. 실제 값은 사용자가 화면을 보고 적는다.)

**변환 규칙** (`build_closures.py`. 네트워크 호출 없음, 출력은 정렬하고 실행 시각을 넣지 않는다)
- `status: confirmed`인 도서관만 `coverage`에 `{library_id, month, notice_url, posted_at, checked_at, rechecked_at}`로 들어간다. (`load_closures`는 `library_id`·`month`만 쓴다.)
- 이벤트: `closed_all`→`scope=all`, `closed_rooms`→`rooms`, `children_room_closed`→`children_room`, `short_hours`→`type=short_hours`+`hours`, `special_open`→`type=special_service`. 그 밖의 `type`은 공휴일(`rules.holiday_name`)이면 `holiday`, 정기 규칙(`regular_closure_reasons`)에 걸리면 `regular`, 아니면 `temporary`. `confidence`=1.0 (`uncertain`은 0.5). `source_url`=`notice_url`(`extra`는 자기 `url`), `posted_at`은 그대로. `note`는 적은 값, 없으면 범위 이름.
- 대상 도서관 목록은 `std_seongnam.json`의 공공 + `site_family=snlib`에서 얻는다 (`library_master.json`이 아직 없으므로 T03에 의존하지 않는다).

**검증 (하나라도 걸리면 JSON을 쓰지 않고 한국어 오류로 끝낸다)**
- V1 스키마. 알 수 없는 `library_id`·키는 오류.
- V2 `day`가 그 달에 있고 `wd`가 실제 요일과 같다.
- V3 같은 날이 `closed_all`과 `closed_rooms`(또는 `special_open`)에 동시에 없다.
- V4 **정기 규칙 대조**: `rules.py`가 그 달에 휴관이라고 한 날은 전부 `closed_all` 또는 `special_open` 또는 `rule_exceptions`에 있어야 한다. 없으면 "표준데이터 규칙과 다름 — 공지를 다시 보거나 rule_exceptions에 사유를 적으세요"로 실패.
- V5 `weekly_rooms_closed`가 있으면 그 요일의 모든 날이 `closed_all ∪ closed_rooms`에 있어야 한다.
- V6 `confirmed`면 `notice_url`·`posted_at`·`checked_at` 필수, URL은 `https://www.snlib.go.kr/{그 도서관 path}/`로 시작, `posted_at <= checked_at`.
- V7 `--strict`(제출용): 필수 4곳이 `confirmed` + `calendar_checked: true` + `rechecked_at` 있음. 목표 6곳은 빠져도 경고만.
- **되읽기**: `_review.md`에 도서관별 한 줄 달력(1~31일에 `전`/`자`/`단`/`·`)과 "정기 규칙으로는 열림인데 대장으로는 닫힘" 날짜 목록·합계를 낸다. 사람은 2차 대조 때 **대장이 아니라 이 표를** 웹 화면과 맞춰 본다 (자기가 적은 것을 다시 읽는 것보다 오류가 잘 보인다). 합계 숫자는 기획서 문제 정의의 근거로 쓴다.

**카드 재정의**
- **T13′ `[Haiku + 사용자]` snlib 수기 설정** — 산출물: `sources/snlib.yaml`에 `hours_url`·`loan_hours{weekday,sat,sun,holiday}`·`loan_hours_checked_at`. worker는 틀만 만들고, 값은 사용자가 이용시간 페이지를 보고 적는다. `notice_list_url`·`calendar_url`·`notice_detail_url_pattern`은 선택(증빙 링크용)으로 낮춘다. 완료 기준: 필수 4곳 `loan_hours` 채움(목표 10곳), 형식 `HH:MM-HH:MM|closed` 검증 통과, 나머지는 null(기존 09~18시 가정 경고). **URL 200 점검은 삭제.** `scripts/check_snlib_sources.py`는 더 돌리지 않는다. 마스터 생성(T03) 때 `loan_hours`를 병합하고, snlib 계열은 `notice_coverage=true`를 유지한다 (달별 미확인은 coverage가 처리).
- **T14′ `[Opus]` 대장 검증·변환기** — 산출물: `scripts/build_closures.py`, `data/manual/closures/2026-12.yaml`(틀), `tests/test_build_closures.py`. `closures/notices.py`·`scripts/crawl_notices.py`·LLM 추출은 **만들지 않는다**. 완료 기준: (a) 테스트용 YAML(HANDOFF 2.2의 판교 4일치) → 12/4·12/18 `rooms`, 12/11·12/25 `all`인 JSON, (b) V2·V4·V5 위반 YAML이 각각 실패하는 테스트, (c) 두 번 실행한 출력이 바이트 단위로 같다.
- **T15′ `[사용자 + Haiku]` 대장 2차 대조** (추출 평가셋과 마포 2건은 폐기) — 12/10에 사용자가 `_review.md`를 공지·달력과 대조하고 `rechecked_at`·`calendar_checked`를 채운다. worker가 `--strict` 실행과 결과 정리. 완료 기준: `--strict` 통과, `_review.md`의 차이 집계 확정.
- **T16 (구현 완료, 보완만)** — (1) live 모드에서 실제 `2026-12.json`으로 s2 재실행: 판교가 `excluded`이고 `source_urls`에 상세 공지 URL. (2) `service.py`가 형식 2의 `coverage`에서 가장 늦은 확인일(`rechecked_at`, 없으면 `checked_at`)을 읽어 `PlanSet.warnings`에 고정 문구 한 줄을 넣는다: "휴관·휴실 정보: 도서관 공지를 운영자가 확인해 입력 (확인일 YYYY-MM-DD). 방문 전 도서관 공지를 확인하세요." (3) `_event_label`의 "(공지)"는 그대로 둔다 — 근거가 공지인 것은 사실이다. 판정 규칙(D14)은 바꾸지 않는다. D14의 "T14가 날짜별로 펼친다"는 "사람이 날짜별로 적고 V5가 확인한다"로 읽는다.
- **s2 기대값 주의 (T10·T23)**: 판교어린이·중앙·서현의 12/18 상태는 대장 입력 뒤에야 확정된다. 넷 다 닫히면 `plans=[]` + 반경 확장 제안이 되는데, 이것도 유효한 장면이다. **대장 입력 직후 s2를 다시 돌려 기대 행동 문장을 실제 결과에 맞춘다** (데이터를 장면에 맞추지 않는다).

**갱신 주기** (기획서에 그대로 쓴다)
- 정기: 매달 25일~말일에 다음 달 휴관안내 확인 (판교 12월 안내는 11/24 게시).
- 수시: 매주 월요일 필수 4곳의 공지 목록에서 임시 공지 확인 → `extra`.
- 공모전: 1차 입력 12/5~6, 2차 대조 12/10, 이후 12/21까지 동결 (D19-5).

- **이유**: 수기 입력의 약점은 오타와 누락이다. 요일 쌍(V2), 표준데이터 규칙 대조(V4), 반복 문장 대조(V5), 공지·달력 두 화면 대조, 날짜를 달리한 되읽기로 다섯 겹을 둔다. 형식 2를 그대로 쓰므로 resolver·solver는 손대지 않는다.
- **영향**: T13, T14, T15, T16, T10, T03(`loan_hours` 병합), 일정 12/5~6 (Opus 작업이 반나절로 줄어듦)

## D21. 기획서·시연·증빙에서의 표현 (기획과 실행의 일치)

- **결정 — 쓰는 말**: "운영자 확인 휴관 대장", "도서관 공지를 운영자가 직접 확인해 입력하고, 프로그램이 표준데이터 규칙과 대조해 검증", "확인일 YYYY-MM-DD 기준", "성남시 공공도서관 N곳 중 M곳의 12월 휴관안내 반영" (N·M은 `--strict` 통과본의 실제 숫자).
- **쓰지 않는 말**: "공지 자동 수집", "크롤링", "실시간 휴관 정보", "LLM이 공지를 해석", "성남 전 도서관 공지 반영". 구성도의 `NoticeEvents(공지 수집기, LLM 추출)` 상자는 "운영자 확인 대장 → 검증기"로 바꾼다. LLM 역할은 "입력 해석"만 적는다.
- **문제 정의는 그대로 쓴다**: "표준데이터만 보면 금요일 판교도서관은 대출 가능으로 보이지만 실제로는 자료실 휴실" + `_review.md`의 집계("12월에 표준데이터로는 열림인데 실제로는 대출 불가인 날: M곳 합계 K일"). 숫자는 대장에서 나온 실제 값만 쓴다.
- **한계는 먼저 말한다** (기획서 '한계와 확장'): ① 성남시도서관 홈페이지는 robots.txt로 자동 수집을 전면 금지하고 있어 이를 지켰다. ② 그래서 반영 범위는 M곳·12월이고, 확인일 이후의 임시 공지는 반영되지 않는다. ③ 그 밖의 도서관·달은 정기 규칙만 적용하고 결과에 그렇게 표시한다. 확장: 기관의 허락이나 공식 제공 경로가 생기면 같은 `{coverage, events}` 형식으로 자동화한다 — 판정·솔버는 그대로다. 문의 사실은 실제로 한 만큼만 적는다. 서울(마포 등) 확장안에도 "사이트별 robots·이용조건 확인 후"라는 조건을 붙인다.
- **시연 영상 (T23)**: s2에서 제외 사유·공지 URL·확인일 문구가 화면에 보이게 한다. 15초 안팎으로 "대장 YAML → `build_closures.py` 검증 통과 → 되읽기 표"를 보여 주고, 내레이션에 "운영자가 확인해 입력"을 말로 넣는다. 일부러 요일을 틀리게 적어 검증이 막는 장면은 시간이 남을 때만.
- **증빙 (T24)**: `docs/evidence_sources.md` 3번을 "자동 수집하지 않음(robots.txt `Disallow: /` 준수). 운영자가 브라우저로 열람해 날짜·범위·게시일·URL만 기록, 원문 전재 없음, 결과에 원문 링크 표기, 확인일 …"로 고치고, 8번 목록 5항을 "이용약관 사용자 열람 / 기관 문의 여부·회신"으로 바꾼다.
- **T25 점검표 추가 항목**: 금지어 검색(기획서·대본·응답 문구), 기획서의 M·K 숫자 = `_review.md`, 영상의 확인일 = 배포된 `2026-12.json`.
- **사용자가 직접 할 일** (에이전트·스크립트가 대신하지 않는다)
  1. 12/5~6: 필수 4곳(가능하면 10곳)의 12월 휴관안내·달력을 브라우저로 열어 `data/manual/closures/2026-12.yaml` 작성 (상세 URL은 주소창에서 복사). 판교 4일치도 기억이나 HANDOFF가 아니라 화면을 다시 보고 적는다.
  2. 같은 때: 각 도서관 이용시간 페이지에서 자료실 운영시간을 `sources/snlib.yaml`의 `loan_hours`에 적는다.
  3. 12/10: `_review.md`를 화면과 2차 대조, `rechecked_at`·`calendar_checked` 기입.
  4. (선택, 이번 주 안) 성남시 도서관에 수집 허락·공식 제공 경로 문의. 보낸 날짜와 회신을 `docs/evidence_sources.md`에 기록. 문의 요지: "공모전 출품작에서 도서관별 월간 휴관안내의 날짜·범위를 이용자에게 안내하려 한다. 홈페이지 robots.txt가 수집을 금지하고 있어 지금은 직접 열람해 옮겨 적는다. 하루 1회·요청 간격 1초 이상의 자동 확인을 허락받을 수 있는지, 또는 공공데이터 등 공식 제공 경로가 있는지 알려 달라."
  5. snlib 이용약관 열람 (증빙 8번 5항).
- **이유**: 수기 대장은 숨기면 기획과 실행의 불일치가 되고, 드러내면 "제약을 지키면서 검증 가능한 운영 절차를 만든 것"으로 구성의 적절성·실사용 가치의 근거가 된다.
- **영향**: T19, T22, T23, T24, T25

## D22. snlib.go.kr 수집 허용 (사용자 결정, 2026-12-01) — D19·D20·D21 일부 대체

- **결정**: 사용자가 "공모전이라 괜찮다"며 snlib.go.kr 자동 수집을 지시했다. robots.txt(`Disallow: /`)는 그대로지만 공모전 기간에 한해 수집한다.
  - 범위: 성남 공공도서관 18곳의 메인·이용시간·도서관 달력·휴관 관련 공지만. 요청 간 1초 이상, 하루 캐시, User-Agent `book-expedition/0.1 (contest prototype)`.
  - 대장 형식(D20)과 검증기(`build_closures.py`, V1~V7)는 그대로 쓴다. 수집기가 대장 초안을 채우고, 검증기가 표준데이터 규칙과 대조한다. 사람은 되읽기 표(`_review.md`)만 확인한다.
  - 자료실 대출 시간(`loan_hours`)은 각 도서관 이용시간 페이지에서 뽑아 출처 URL·확인일과 함께 `sources/snlib.yaml`에 둔다.
- **대체되는 것**: D19-1(수기 입력만), D19-3의 "제출 전 자동 수집기를 만들지 않는다", D21의 "robots 준수" 표현. 기획서·증빙에는 실제 수집 방식(저빈도 자동 수집, 하루 1회, 원문 링크 표기)을 사실대로 쓰고 "robots.txt 준수"라고 쓰지 않는다. 금지어 중 "실시간"은 계속 쓰지 않는다 (하루 캐시라 사실이 아님).
- **위험**: 공모전 주최가 공공기관이고 증빙에 출처·이용조건을 내야 한다. 사이트가 차단하면 대장 수기 입력(D20)으로 돌아간다. CAPTCHA 등 차단 장치는 우회하지 않는다.
- **영향**: T13′, T14′, T15′, T24, T25, CLAUDE.md 규칙(예외 추가)

## D23. 자료실(대출) 시간의 공식 출처 = 경기데이터드림 공공도서관 현황 API (2026-12-01)

- **결정**: 자료실 운영시간·자료실 휴관일은 경기데이터드림 `TBGGIBLLBR`(경기도 공공도서관 현황, `GG_DATA_API_KEY`)을 공식 출처로 쓴다. 이 API는 자료실(`RECSROOM_*`)과 열람실(`READROOM_*`)의 운영시간·휴관일을 따로 준다. snlib 이용시간 페이지(D22)는 교차 확인용이다.
  - `scripts/build_hours.py`가 두 출처를 합쳐 `data/processed/library_hours.json`과 `library_hours_report.md`를 만든다. 런타임(`service.py`)은 이 파일을 쓴다 (없으면 `sources/snlib.yaml`).
  - 합치는 규칙: 시간이 다르면 **더 좁은 창**(헛걸음 방지)을 쓰고 충돌을 기록, 매주 휴실 요일은 합집합, 공휴일 휴실은 어느 한쪽이라도 그렇다면 휴실. 계절 시간(3~10월/11~2월)은 대상 달로 고른다.
  - 2026-12 결과: 성남 공공 19곳 전부 채움(경기 API에 수내도서관은 없음 → snlib 값). 충돌 1건: 논골 평일 마감 경기 20:00 / snlib·표준데이터 18:00 → 18:00.
- **이유**: 키가 있는 공식 API라 증빙·이용조건이 분명하고, "책을 빌릴 수 있는 시간과 열람실 시간의 분리"를 데이터가 직접 준다. 임시휴관은 이 API에 없으므로 snlib 달력·공지(D22)는 계속 필요하다.
- **참고**: 공공데이터포털의 15058952는 이 API의 LINK(경기데이터드림으로 연결)라서 공공데이터포털 키로는 호출되지 않는다. 전국도서관표준데이터 오픈API(15013109)는 미신청 상태이며 파일 경로로 충분하다.
- **영향**: T13, T16, T22(데이터 출처), T24

## D24. 정보나루 인증키 노출 대응 (2026-12-01, 사용자 결정)

- **사실**: 실제 모드 첫 실행 때 httpx INFO 로그가 요청 URL(authKey 포함)을 찍어 `DATA4LIBRARY_API_KEY`가 개발 세션의 도구 출력에 노출됐다. 저장소 파일·git 이력·기획서에는 없다. 경기데이터드림·공공데이터포털 키는 노출되지 않았다.
- **조치**: `src/bookexp/__init__.py`에서 httpx·httpcore 로그를 WARNING으로 올려 차단, 회귀 테스트(`test_http_logs_never_contain_key`) 추가.
- **결정**: 키 재발급은 **공모전 결과 발표(12/21) 이후**에 한다 (재발급 시 승인 대기로 마감 전 실제 데이터가 끊길 위험이 더 크다고 판단). 재발급 후 `.env`만 바꾸면 되고 코드 변경은 없다.
- **영향**: T25 제출 체크리스트에 "12/21 이후 정보나루 키 재발급" 항목 추가

## D25. 일정 압축 — 12/4(금) 빌더 오픈, 12/6(일) 촬영·제출 (사용자 결정, 2026-12-01) — 제출일은 D28로 대체

- **결정**: 제출을 12/6(일)로 당긴다. 빌더 없이 할 수 있는 일(T22 기획서 초안, T23 대본 초안, T24 증빙, T18 중 MCP 출력·배포 준비)은 12/2~12/3에 끝낸다. 12/4~12/5: T11 빌더 평가·배포 결정(architect), 카카오 키·출발지 좌표, T12 배포, T18 흐름 연결. 12/6: T20 재실행, 촬영, T25 최종 점검, 제출.
- **코드 동결**: 제출(12/6) 후 결과 발표(12/21)까지 에이전트 코드는 고치지 않는다 (CLAUDE.md). 데이터 갱신만 한다:
  - 정보나루 소장·대출: 요청 때 하루 캐시로 자동 갱신 (코드 변경 없음)
  - 휴관·자료실 시간: `scripts/refresh_data.py`(수집기 + 경기 API + 대장 검증)를 하루 1회 돌린다. 실행 위치는 T11에서 정한다
- **시연 날짜**: 시나리오의 방문일 12/18(금)은 그대로 둔다 (12/6 촬영 시점에도 30일 안의 미래 날짜이고, 심사 기간 안의 금요일). 촬영 당일 실제 데이터로 다시 돌려 결과를 확인한다.
- **영향**: HANDOFF 6장 일정, T11·T12·T18·T20·T22~T25

## D26. 공공데이터만 쓰기 — 도서관 홈페이지(snlib) 정보는 서비스에 쓰지 않는다 (사용자 결정, 2026-12-02) — D22 사용 부분 대체

- **사실**: snlib.go.kr 이용약관 제17조 ⑥은 "서비스로 얻은 정보를 도서관 사전 승낙 없이 … 타인에게 제공"하는 것을 금한다 (영리 여부와 무관). 휴관일·이용시간을 사용자에게 안내하는 것은 이에 걸린다. 공모전 주최가 공공기관이라 심사 위험으로 봤다.
- **결정**: 런타임과 데이터 갱신은 **공공데이터만** 쓴다.
  - 정기 휴관: 전국도서관표준데이터 (그대로).
  - 자료실 시간·자료실 휴관일·공휴일 휴실: 경기데이터드림 `TBGGIBLLBR` (18곳). snlib 이용시간과 합치지 않는다 (`build_hours.py` 기본값).
  - 경기 API에 없는 수내도서관: 정보나루 libSrch `operatingTime`에서 자료실 시간만 (`parse_d4l_operating`). 매주 휴실 요일은 공공데이터에 없으므로 `rooms_rest_known=false` → 결과에 "자료실 정기 휴실 요일이 공공데이터에 없음, 방문 전 도서관에 확인".
  - 공지·달력 휴관 대장(`data/processed/closures/*.json`)은 live 런타임이 읽지 않는다 (`PATHS["live"].closures_dir = None`). 임시 휴관은 반영하지 않고, 모든 결과에 `OFFICIAL_NOTE`("… 기준 (확인일). 임시 휴관은 반영되지 않으니 방문 전 도서관 공지를 확인하세요.")를 한 번 붙인다. 도서관마다 같은 경고를 반복하지 않는다 (`warn_regular_only=False`).
  - 휴실 사유에 출처 이름을 붙인다: 판정 데이터는 "매주 금요일 자료실 휴실(경기데이터드림 자료실 휴관일)", 화면에는 "판교도서관 — 자료실 휴실 · 매주 금요일 · 경기데이터드림" (`format.reason_display`).
  - `refresh_data.py`는 `build_hours.py`만 돌린다 (홈페이지 수집 없음). `crawl_snlib.py`·`build_closures.py`·`snlib.py`와 테스트는 남겨 둔다 — 도서관 승낙 후 `closures_dir`와 `--with-snlib`로 다시 켤 수 있다. 더 수집하지 않는다.
- **확인 (2026-12-02)**:
  - 12월 대조: 표준데이터로는 열림인데 자료실 기준 대출 불가인 날 32일, 19곳 중 13곳 (`library_hours_report.md` 마지막 표). 시험 수집한 홈페이지 대장과 비교하면 공공데이터가 놓치는 날은 수내 12/4·12/18 2일뿐이다.
  - 실제 시나리오 5/5 통과, 3회 동일 (`docs/consistency_report_live.md`). s2: 판교(매주 금 자료실 휴관, 경기데이터드림)·서현(셋째 주 금 정기 휴관) 제외, 구름빵 closed_only, A 판교어린이→중앙 4권.
  - 논골도서관 평일 자료실 마감은 경기 API 값 20:00 (이전 snlib 합본은 18:00).
- **대체되는 것**: D22의 수집·런타임 사용, D23의 "snlib 이용시간과 합침(좁은 쪽)", D25의 "refresh_data = 수집기 + 경기 API + 대장 검증". 기획서·대본·증빙은 공공데이터 기준으로 고쳤다.
- **남은 것**: 이미 커밋된 홈페이지 유래 파일(`sources/snlib.yaml`, `data/manual/closures/`, `data/processed/closures/`)은 저장소에만 두고 배포 이미지에서 뺀다 (`.dockerignore`).
- **영향**: T16, T20, T22~T25, CLAUDE.md 규칙 (D22 예외는 종료)

## D27. 이동 수단 4종·방문 순서 지정·이어지는 구간 표시·자동차는 카카오모빌리티 (사용자 요청, 2026-12-02)

- **사실 확인**: 구간 시간은 원래부터 이어져 있었다 (다음 도착 = 앞 도착 + 머무는 20분 + 앞 도서관→다음 도서관). 화면이 구간의 출발점을 말하지 않아 "출발지에서 각각"처럼 읽혔다.
- **결정**:
  - 이동 수단: walk(도보)·bike(자전거)·transit(대중교통)·car(자동차). `transport`로 고르고, 여러 개면 구간마다 가장 빠른 것 (동률이면 도보 > 자전거 > 대중교통 > 자동차). 기본은 도보+대중교통.
    추정치: 직선 × 1.3 ÷ 속도 — 도보 4.5 km/h, 자전거 13 km/h + 2분, 대중교통 20 km/h + 대기 10분, 자동차 25 km/h + 주차 3분.
  - 자동차 구간은 `KAKAO_REST_API_KEY`가 있으면 카카오모빌리티 길찾기: 출발 시각이 10분 이상 뒤면 미래 운행 정보 길찾기(`departure_time`), 아니면 실시간 길찾기. 요청의 출발 시각 하나로 모든 구간을 잰다 (순열마다 시각을 바꾸면 호출이 순열 수만큼 늘어남). 하루 캐시 → 같은 날 같은 입력은 같은 결과. 하루 4,000건을 넘거나 실패하면 그 구간만 추정으로 돌아가고 `leg_source="estimate"`로 남긴다.
  - 도보·자전거·대중교통은 카카오 공개 REST API가 없다 (카카오모빌리티 문서에는 자동차 길찾기·다중 경유지·미래 운행 정보뿐, 2026-12-02 확인). 서버는 추정을 쓰고, 고른 안의 구간 좌표를 `share[].route_legs`로 내보내 빌더의 카카오맵 길찾기 도구(PlayMCP: 도보·자전거·대중교통)가 실제 경로를 보여 주게 한다 (12/4 확인).
  - 방문 순서: `visit_order`(도서관 id 또는 이름, 최대 3곳)를 받으면 그 도서관들을 모두 그 순서로 들르는 안만 남긴다 (사이에 다른 도서관은 가능). 솔버 제약 플러그인 `VisitOrder`. `must_visit`·`exclude`도 이름을 받는다 ('중앙' → 중앙도서관, 여러 곳에 맞으면 후보를 알려 주는 오류).
  - 화면: 방문 줄마다 "판교어린이도서관에서 대중교통 22분"처럼 구간 출발점을 쓴다. 각주에 머무는 시간(여러 곳 들르는 안이 있을 때)과 시간 출처(카카오모빌리티 / 직선거리 추정)를 한 번씩. 기본이 아닌 수단을 고르면 첫 줄에 표시.
- **판단은 여전히 솔버**: 카카오 시간도 솔버 입력일 뿐이고, 같은 날 같은 입력이면 같은 결과다 (D13·D27 캐시).
- **남은 것 (12/4)**: 카카오 키 등록 후 실제 호출 확인, 빌더 카카오맵 도구에 `route_legs`를 넘기는 흐름, 빠른 답장 버튼(순서 바꾸기·수단 바꾸기) 지원 여부.
- **영향**: T08·T09·T17·T18·T19, 기획서 F4·5장·8장, 증빙 4-1

## D28. 일정 — 제출은 12/11(금) 15:00, 코드 동결 12/9(수) 22:00 (2026-12-08) — D25의 제출일 대체

- **결정**: D25의 "12/6(일) 촬영·제출"을 공모전 마감인 12/11(금) 15:00으로 되돌린다. 코드 동결은 12/9(수) 22:00이고, 그 뒤 코드는 빌더 연결 확인에서 나온 차단 결함만 고친다. 12/10(목) 촬영·1차 제출, 12/11(금) 12:00 최종 제출(15:00까지는 업로드 실패 대비). 제출 뒤 12/21까지 코드 수정 없음(데이터 갱신만)은 D25 그대로다.
- **이유**: 빌더 연결·배포·카카오 키가 12/6까지 끝나지 않았다. 12/8 검수(`docs/review_plan_2026-12-08.md`)에서 심사 조건의 실행 위험(H1~H6)이 나와, 남은 시간을 그 수정과 문서 정리에 쓴다.
- **영향**: HANDOFF 6장 일정, T11·T12·T18·T20·T22~T25, 검수 카드 R1~R12

## D29. 실제 시나리오 s1·s4·s5의 날짜를 12/23(수)로 (2026-12-08, R2) — D12 보완

- **결정**: `tests/scenarios/live/s1·s4·s5.json`의 방문일을 12/16(수) → 12/23(수)로 옮긴다. s2 12/18(금), s3 12/19(토)는 그대로. 목업 시나리오(`tests/scenarios/*.json`)는 `now`가 고정이라 12/16 그대로 둔다. 기획서 6장에 "s2는 12/18(금)까지 실행할 수 있고, 그 뒤에는 다른 금요일로 바꿔도 판교도서관 제외가 같다"를 적는다.
- **이유**: 심사가 12/15~18이라 12/16은 심사 중에 과거 날짜가 되고, "날짜는 오늘부터 30일 안" 오류가 난다. 12/23은 심사 마지막 날에도 미래이고 수요일이라 시나리오 성격(휴관 규칙에 걸리는 곳 없음)이 유지된다.
- **영향**: T10, T20, T22, T23

## D30. 구간 수단 규칙 — 도보 20분 이하면 도보 (2026-12-08, R6) — D27 일부 수정

- **결정**: 도보가 허용돼 있고 그 구간의 도보 시간이 20분 이하면 더 빠른 수단이 있어도 도보로 한다(`router.WALK_PREFER_MAX_MIN = 20`). 그 밖에는 D27대로 가장 빠른 수단(동률이면 도보 > 자전거 > 대중교통 > 자동차). 도보를 고르지 않은 요청(예: 자동차만)에는 영향이 없다.
- **이유**: 판교아지트 → 판교어린이도서관 0.9km가 "대중교통 14분"(대기 10분 포함)으로 나와 추정치 전체의 신뢰를 떨어뜨렸다. 규칙 하나로 고정되므로 결정성은 그대로다. 지금은 도보 16분.
- **영향**: T08, T19, T22 (기획서 F4), 안의 이동 합계·도착 시각·서명이 바뀌어 T20 재실행

## D31. 실제 모드 출발지 프리셋 — OpenStreetMap 좌표 4곳 (2026-12-08, R1) — D12 보완

- **결정**: `data/origins.json`에 판교아지트·판교역·정자역·서현역 4곳을 둔다. 좌표는 OpenStreetMap Nominatim 2026-12-01 조회값(ODbL, 출처 표시)이고 실제 시나리오가 이미 쓰던 값과 같다. 실행 중에는 Nominatim을 부르지 않는다. 모르는 출발지는 "좌표를 모릅니다. 장소 검색으로 좌표를 찾아 {label, lat, lng}로 넘겨 주세요"로 답한다. 카카오 키가 오면 `scripts/build_origins.py`로 바꾸고, 바꾼 뒤 시나리오 결과가 같은지 확인한다.
- **이유**: 파일이 없어 실제 모드에서 `origin="판교아지트"`가 오류였다(도구 설명과 기획서는 된다고 적음). 카카오 키를 기다릴 이유가 없다.
- **영향**: T18, T24 (증빙 7장), 기획서 5·6장

## D32. 정보나루 호출 줄이기 — 병렬화, 확장 기준 300건, 반경 확장 미리 보기 (2026-12-08, R7·R8) — D13-8·D15 수정

- **결정**:
  - 병렬화: `lookup_holdings`(libSrchByBook·bookExist)와 `resolve_books`(srchBooks)를 동시에 호출한다. 동시 수는 `D4L_CONCURRENCY` — **기본 3**, 1이면 순차, 최대 6. 결과 순서와 내용은 순차와 같다. 호출 수 기록과 한도 검사는 잠금 안에서 한다(호출 전에 예약).
  - 확장 기준: 그날 호출이 **300건**(이전 400건)을 넘으면 반경 확장 재계산을 건너뛰고 "오늘 도서관 정보나루 조회가 많아 반경 넓히기 제안을 생략했습니다"를 붙인다. 500건에서는 조회를 멈추고 "오늘 정보나루 조회 한도에 닿았습니다. 오늘 이미 조회한 책 목록은 다시 볼 수 있고, 새 목록은 내일 가능합니다."로 답한다.
  - 반경 확장 미리 보기: 못 빌린 이유가 휴관·대출 중·소장 없음뿐이면, 그 책만 먼저 넓은 반경에서 찾아본다. 새로 닿는 열린 도서관에 빌릴 수 있는 책이 있을 때만 전체를 다시 계산한다. 제안 결과는 미리 보지 않을 때와 같다(`test_expansion_probe_gives_same_result`).
- **이유**: 12/8 실측에서 s2 단독 첫 실행이 161건·약 32초였고 대부분이 5·7·10km 확장 계산이었다. 하루 500건 한도와 빌더의 도구 호출 제한 시간에 비해 크다. 미리 보기 뒤 같은 요청의 확장은 추가 호출 0건이다. 동시 수를 6이 아니라 3으로 둔 것은, 정보나루 이용 안내에 초당 제한이 적혀 있지 않아(확인함) 공공 API에 보수적으로 맞춘 것이다. 남은 한도에 따라 ISBN 수를 줄이는 방식은 같은 입력의 결과가 달라지므로 하지 않는다.
- **남은 것**: 새 날 첫 실행 기준 호출 수·응답 시간은 미리 보기 도입 뒤 다시 재지 않았다. 배포 서버에서 잰다(기획서 부록 A-5). 한도의 실제 해결은 서버 IP 등록이다(부록 A-6).
- **영향**: T07, T20, T22 (기획서 F2·F5·7장·8장), T24 (증빙 2장)

## D33. 릴리즈는 모아서 한 번에 (사용자 의견, 2026-12-08 저녁)

- **결정**: 에이전트 릴리즈 v1.1(서버 v1.2 연결)은 엔드포인트 시험(특히 `session_id` 후속 질문, Playground에서는 안 됨)을 위해 배포한다. 그 뒤 시험에서 나온 고칠 점은 바로 올리지 않고 목록으로 모았다가, 코드 동결(12/9 22:00, D28) 전에 서버 릴리즈 1회(+ `BOOKEXP_SHOW_EGRESS_IP=0`) → 카드 → 에이전트 릴리즈 1회로 한 번에 반영하고, 옛 릴리즈는 중지한다. 고칠 점이 없으면 IP 표시 끄기만으로 다시 배포할지는 사용자가 정한다.
- **이유**: 서버 릴리즈마다 검수 대기와 운영 비용(배포 중 시간당)이 든다. 12/8에는 v1.0.2(빌드 실패 수정)·v1.1.2(발신 IP 확인)처럼 꼭 따로 해야 했던 릴리즈도 있었지만, v1.1→v1.1.1처럼 묶을 수 있던 것도 있었다. 에이전트 MCP 카드는 운영 중인 서버 릴리즈만 고를 수 있어, 서버를 고칠 때마다 배포가 필요했다.
- **영향**: HANDOFF 다음 세션 시작점, 기획서 부록 C(변경 이력)

## D34. 자료실 시간: 공공데이터 우선, 정 없는 곳만 도서관 홈페이지 (사용자 결정, 2026-12-08 저녁) — D26 일부 완화

- **결정**: 자료실 시간·휴관일은 ① 경기데이터드림 → ② 도서관 정보나루 → ③ 둘 다 없을 때만 도서관 홈페이지 순서로 채운다.
  - 경기데이터드림 짝짓기 보완: 이름이 한쪽에 들어 있고 좌표가 100 m 안이면 같은 도서관('다원이음터도서관' ↔ '동탄다원이음터도서관').
  - 정보나루 운영시간에 '자료실' 표시가 없으면 원래 쓰지 않는다(열람실 시간일 수 있음). 홈페이지 자료실 시간과 같다고 확인한 곳만(`d4l_matches: true`) 정보나루 값을 쓴다: 고암작은도서관, 화성동탄중앙도서관, 모담도서관.
  - 홈페이지 값은 `sources/homepage_hours.yaml`에 사람이 확인한 값으로 둔다(지금 `use: true`는 장흥작은도서관 1곳). 페이지를 자동 해석하지 않는다. `scripts/check_homepage_hours.py`가 확인 때 적은 원문 문장이 페이지에 그대로 있는지만 보고, 없으면 "다시 확인 필요"로 알리고 값은 그대로 둔다(사이트 개편에 깨지지 않게). robots.txt를 지키고(김포 gimpo.go.kr는 일반 수집기 전부 금지라 자동 점검하지 않음), 요청 간격 1.5초, 하루 캐시. snlib.go.kr는 받지 않는다(D26 그대로).
  - 양주(장흥·고암) 홈페이지 약관에는 성남과 같은 "얻은 정보를 사전 승낙 없이 타인에게 제공 금지" 조항이 있다. 사용자 결정: 장흥은 서비스에 쓰되 기획서에는 따로 적지 않고, **Marketplace에 공개하게 되면 양주시 도서관에 직접 이용 승낙을 요청한다.**
- **결과**: 283곳 모두 자료실 시간이 채워짐 (경기데이터드림 278, 정보나루 4, 도서관 홈페이지 1, 없음 0 — 전에는 없음 5). 12월 대조 수치(106일·50곳)는 그대로.
- **기록**: 김포 페이지는 robots.txt 전체를 확인하기 전에 수동으로 3번 받았다(12/8). 이후 점검 스크립트는 robots.txt를 확인한다.
- **영향**: `scripts/build_hours.py`, `sources/homepage_hours.yaml`, `scripts/check_homepage_hours.py`, `service.OFFICIAL_NOTE`(홈페이지 값을 쓸 때 "공공데이터에 없는 일부 도서관은 도서관 홈페이지"), 기획서 F3·5장·8장 한계 3. CLAUDE.md 규칙 줄(홈페이지 미사용)은 사용자가 고칠지 정한다.

## D35. 서버 안 주간 자동 갱신 + 정보나루 캐시 최적화 (사용자 결정, 2026-12-08 저녁) — D32 보완

- **주간 갱신** (`src/bookexp/refresh.py`): 서버가 뜬 뒤 5분, 그 뒤 7일마다 자료실 시간을 다시 만든다(경기데이터드림 → 정보나루 → 홈페이지 확인값, build_hours와 같은 코드) + 홈페이지 원문 점검. 실패하면 이전 파일 유지, 정보나루를 못 불러 비는 도서관은 이전 값 유지. 파일은 원자적으로 바꾸고 서버가 다음 요청부터 새 값을 쓴다. 빌더 서버에 `GG_DATA_API_KEY` 시크릿이 있어야 경기데이터드림을 다시 받는다(없으면 이미지 자료 그대로 + 홈페이지 점검만). 상태는 `data/processed/cache/refresh_status.json`.
- **홈페이지는 자동 점검만, 자동 덮어쓰기는 하지 않는다**: 원문이 바뀌면 기록만 하고 사람이 확인 뒤 yaml을 고친다.
- **정보나루 7일 캐시**: 제목→ISBN(srchBooks)·소장 도서관(libSrchByBook)·도서관 목록(libSrch)은 지난 6일 안의 캐시를 쓴다(호출 0건). 대출 가능(bookExist)은 정보나루가 하루 단위로 갱신하므로 하루 캐시 그대로. 12/8 s2 첫 실행 161건 중 50건이 앞의 두 종류였다.
- **한도별 동작**: 하루 상한은 `D4L_DAILY_LIMIT`(기본 500 = IP 미등록). 반경 확장 생략 기준은 상한의 60%(500 → 300, 3000 → 1800).
  - 500(지금): 7일 캐시 + 확장 미리 보기 + 300건에서 확장 생략. 아침 미리 채우기는 하지 않는다(아무도 안 물어도 하루 한도의 약 3분의 1을 씀).
  - IP 등록으로 늘어난 한도를 확인해 1000 이상으로 올리면: 위와 같고, 매일 06시 이후 한 번 시연 시나리오 5개(`data/demo_requests.json`)로 캐시를 미리 채운다.
- **같이 바꾼 것**: Dockerfile `BOOKEXP_SHOW_EGRESS_IP=0`(IP 등록 끝남), `D4L_DAILY_LIMIT=500`, `BOOKEXP_REFRESH_DAYS=7`.
- **영향**: 다음 서버 릴리즈(D33 묶음), 기획서 5장·7장

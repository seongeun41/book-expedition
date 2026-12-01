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
- T13에 수집 항목 추가: 도서관별 자료실 `loan_hours` (이용시간 페이지).

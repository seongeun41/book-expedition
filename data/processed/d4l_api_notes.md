# 정보나루 API 매뉴얼 확인 노트 (T01a, 2026-12-01)

출처: 정보나루 API 매뉴얼 PDF, https://www.data4library.kr/downloadApiManual (버전 v20260620, 70쪽). 로컬 사본은 스크래치패드에 있음 (저장소에는 넣지 않음). robots.txt는 Disallow가 /userThemaCallForm, /question/new 두 개뿐이라 매뉴얼 경로는 허용 범위. 정보나루 API는 호출하지 않았음.

## 엔드포인트별 요청 파라미터 (쪽 번호는 PDF 쪽)

| 엔드포인트 | URL | 파라미터 | 출처 쪽 |
|---|---|---|---|
| libSrch | http://data4library.kr/api/libSrch | authKey, libCode, region, dtl_region, pageNo, pageSize, format (기본 xml, json 지정 가능) | 3~4 |
| srchBooks | http://data4library.kr/api/srchBooks | authKey, title, author, keyword, isbn13, publisher, sort, order, exactMatch, pageNo, pageSize(기본 20, 최대 300), format | 49~50 |
| libSrchByBook | http://data4library.kr/api/libSrchByBook | authKey, isbn (13자리), region, dtl_region, pageNo, pageSize, format | 38~39 |
| bookExist | http://data4library.kr/api/bookExist | authKey, libCode, isbn13, format | 34 |

- 지역 코드: region 2자리(예: 11 서울, 31 경기), dtl_region 5자리(예: 11010 종로구). 코드표는 매뉴얼 64~65쪽 근처 (region 목록은 28쪽 근처 예시와 함께 있음).
- 확인한 값: region `31` = 경기도, dtl_region `31020` = 성남시. **매뉴얼 65쪽 코드표를 이미지로 렌더링해 확인함 (2026-12-01, 메인).** 같은 표에 `31021` 성남시 수정구, `31022` 성남시 중원구, `31023` 성남시 분당구가 따로 있다 → T01b에서 `dtl_region=31020` 하나로 성남 공공도서관 19곳이 다 나오는지, 아니면 구 코드 3개로 나눠 불러야 하는지 확인할 것.
- libSrchByBook의 region은 매뉴얼 샘플에 `region=` 형태로만 나옴. dtl_region 필수 여부와 region/dtl_region 동시 사용 규칙은 매뉴얼 한글 설명(읽지 못함) → 미확인.

## 응답 필드 (영문 이름, 매뉴얼 표 기준)

- libSrch / libSrchByBook 공통 목록: numFound, resultNum, libs > lib > {libCode, libName, address, tel, fax, latitude, longitude, homepage, closed, operatingTime}. libSrch에만 BookCount 항목이 있음 (쪽 5, 의미는 한글 설명 미확인).
- srchBooks: numFound, docs > doc > {bookname, authors, publisher, publication_year, isbn13, addition_symbol, vol, class_no, class_nm, bookImageURL, bookDtlUrl, loan_count}.
- bookExist: result > {hasBook, loanAvailable} (쪽 35).

## 확인 못 한 것

- 최상위 래퍼 이름 `response`: 매뉴얼 텍스트에 나타나지 않음 (샘플 응답 글꼴 문제로 못 읽음). 목업(D15)의 `response` 래퍼는 미확인.
- 오류 응답 모양 (`response > error`): 매뉴얼 설명 미확인.
- 필드 한글 설명(필수 여부, 자료 타입): 미확인.

## D15 목업과 비교 (불일치 목록)

- srchBooks: 실제 응답 필드에 addition_symbol, class_no, class_nm, bookDtlUrl이 더 있음 (목업에는 없음). 목업의 bookname, authors, publisher, publication_year, isbn13, vol, bookImageURL, loan_count는 매뉴얼과 일치.
- srchBooks 파라미터: 목업 키 규칙에 쓴 `title`, `keyword`는 매뉴얼에 있음. 목업이 `isbn13`을 쓰는 경우도 매뉴얼에 있음. 문제 없음.
- bookExist: 매뉴얼 응답은 `result` 아래 `hasBook`, `loanAvailable`. 목업의 `request` 블록은 매뉴얼 표에 없음 (미확인, 실제 응답 기준으로 재확인 필요).
- libSrch / libSrchByBook: 목업의 필드(libCode, libName, address, latitude, longitude, homepage, closed, operatingTime)는 모두 매뉴얼에 있음. 추가로 tel, fax 있음. libSrch에는 BookCount 있음.
- libSrchByBook 목업은 `libs` 목록이고, 매뉴얼도 `libs > lib`로 일치.
- 최상위 `response` 래퍼: 목업과 같은지 확인 못함 (위 참고).

## 실제 조회로 확인 (2026-12-01, 키 활성 직후)

- `libSrch` region=31 & dtl_region=31020(성남시) → **0건**. 성남 도서관은 구 코드로 등록돼 있다: 31021 수정구 5곳(경기도교육청성남·논골·복정·수정·위례), 31022 중원구 3곳(중원·중원어린이·해오름), 31023 분당구 11곳(고등·구미·무지개·분당·서현·수내·운중·중앙·책테마파크·판교·판교어린이) = 19곳. 판교대장도서관은 없음.
- 따라서 `libSrchByBook`도 구 코드마다 불러 합친다 (`holdings.region_param_sets`).

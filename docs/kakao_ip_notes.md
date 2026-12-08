# 카카오 API·정보나루 IP 등록 — 확인한 사실 (2026-12-08)

## 카카오맵 REST API (https://developers.kakao.com/docs/ko/kakaomap/rest-api)
- 인증: 헤더 `Authorization: KakaoAK ${REST_API_KEY}` (서버에서 호출, 키는 밖에 내지 않음).
- 사용 조건 (https://developers.kakao.com/docs/ko/kakaomap/common): 앱 만들기 → 앱 관리 [카카오맵] > [사용 설정] 상태 **ON**. 무료 쿼터는 개발자 계정에서 **처음 카카오맵을 켠 앱 하나**에만. 다 쓰면 HTTP 400, 에러 코드 -10. 사용량은 [통계] > [쿼터]. 2026-07-21부터 사용 방법·무료 쿼터 방식이 바뀜.
- 키워드 장소 검색: `GET https://dapi.kakao.com/v2/local/search/keyword.json?query=…` (선택 `x`,`y`(경도·위도),`radius` ≤ 20000 m, `size` ≤ 15, `sort=accuracy|distance`). 결과 `documents[].place_name, x(경도), y(위도), address_name, road_address_name`.
- 대중교통 경로: `GET https://dapi.kakao.com/v2/routing/publictraffic?start_x&start_y&end_x&end_y` → `status`(OK·NO_RESULTS 등), `routes[].properties.totalTime`(초)·`totalDistance`(m)·`transfers`·`fare.value`, `properties.landingURL`(카카오맵 길찾기 화면).
- 도보 경로: `GET https://dapi.kakao.com/v2/routing/walk` (start/end, 경유지 5개까지) → `route.properties.totalTime`(초)·`totalDistance`·`landingUrl`. 자전거: `/v2/routing/bicycle`(문서 표기 확인 필요), 응답은 도보와 같음.
- 현재 위치는 카카오 API가 주지 않는다. 휴대폰·웹 화면(호출하는 쪽)이 좌표를 보내야 한다.

## 카카오모빌리티 길찾기 (https://developers.kakaomobility.com/guide/)
- 자동차 길찾기·다중 경유지·다중 출발지·**다중 목적지**·미래 운행 정보 길찾기. 같은 카카오 REST API 키(`KakaoAK`). 코드는 `router.KakaoCarRouter`에 이미 있음 (자동차 구간만).
- 데브톡 담당자 답변: 무료 쿼터 안이면 바로 사용, 넘으면 가격 페이지에서 제휴 문의.

## 정보나루 하루 한도
- 2026-12-08 실제 응답: "1일 500건 이상 요청 시 IP 등록이 필요합니다. 등록 후 IP를 확인하시기 바랍니다." (로컬 기록 208건 + 운영 서버·Playground 호출로 키 전체 500건 소진)
- 제3자 안내(glama.ai, 공식 아님): 마이페이지 인증키 관리의 **서버 IP**에 호출 서버 IP를 넣으면 하루 30,000건, 승인에 보통 하루. → 정보나루 사이트에서 직접 확인.
- 빌더 컨테이너가 밖으로 나가는 IP는 빌더 문서·모니터링에 없음. 서버 환경 변수 `BOOKEXP_SHOW_EGRESS_IP=1`을 켜면 한도 오류 문구 끝에 서버 IP가 붙는다 (`d4l.egress_hint`). 또는 빌더 문의하기로 물어본다.

# 실제 데이터로 전환하는 순서 (키가 열렸을 때)

키 값은 `.env`에만 넣고, 채팅·커밋·기획서·영상에 넣지 않는다. 명령은 저장소 폴더에서 PowerShell로 실행한다.

## A. 정보나루 키가 활성화되면 (decisions.md D16·D17)

1. 응답 녹화 (srchBooks → libSrchByBook → bookExist 한 바퀴, 키 가림 확인 후 저장)
   ```powershell
   .venv\Scripts\python scripts\probe_apis.py --record
   ```
   "API 활성화 상태가아닙니다"가 나오면 아직이다. 아무것도 저장되지 않는다.
2. 계약 테스트 — 녹화본을 파서가 읽는지. 실패하면 **파서와 목업을 녹화본에 맞춘다** (목업이 기준이 아니다).
   ```powershell
   .venv\Scripts\python -m pytest -q tests\test_d4l_contract.py
   ```
3. 도서관 마스터 매칭 (T03) → `data/processed/library_master.json`, `match_report.md`
   ```powershell
   .venv\Scripts\python scripts\build_master.py --mode live
   ```
   종료 코드 3이면 매칭 안 된 공공도서관이 있다 — `match_report.md` 예외 표를 본다.
4. `.env`에 `D4L_MODE=live`를 넣는다. 지역 코드는 비워 두면 경기도 31 / 성남시 구 코드 31021·31022·31023을 쓴다 (성남 도서관은 시 코드 31020이 아니라 구 코드로 등록돼 있음).
5. 시나리오를 실제 ISBN으로 바꾼다 (T10, D16-6): `tests/scenarios/s1~s5.json`의 책 제목을 성남 도서관에 실제로 있는 책으로.
6. 실제 데이터로 시나리오 실행 + 일관성 보고서 (T20). 호출 수와 같은 날 재실행 0건을 확인한다.
   ```powershell
   .venv\Scripts\python scripts\run_scenario.py --mode live --real-closures --repeat 5 --report docs\consistency_report_live.md
   ```

## B. 카카오 REST 키를 넣으면 (D12) — 12/4 빌더 오픈 때 카카오 도구 연결과 함께 진행 (사용자 결정 12/1)

```powershell
.venv\Scripts\python scripts\build_origins.py
```
→ `data/origins.json` (판교아지트·판교역·정자역·서현역·수내역·야탑역). 실제 모드는 이 파일의 좌표를 쓴다.

## C. 매달 (휴관·자료실 시간 갱신, D22·D23)

```powershell
.venv\Scripts\python scripts\crawl_snlib.py --month 2027-01
```
도서관 달력·공지·이용시간(snlib)과 경기데이터드림 자료실 시간을 모아 `sources/snlib.yaml`, `data/processed/library_hours.json`, `data/processed/closures/2027-01.json`을 만든다. 결과 표 `data/processed/closures/2027-01_review.md`와 `_crawl.md`의 "확인 필요"를 훑어본다.

## D. 촬영 직전 (응답 속도)

같은 날 같은 요청은 캐시에서 바로 나온다. 촬영할 시나리오를 한 번 미리 돌려 하루 캐시를 채운다.
```powershell
.venv\Scripts\python scripts\run_scenario.py s2 --mode live --real-closures --persist-cache
```

# 일관성 반복 테스트 (T20)

- 모드: 소장 `fixture`, 휴관 수집 데이터(data/processed/closures)
- 반복: 시나리오마다 5회, 결과 JSON 전체를 비교

결과: 5/5 통과, 불일치 0건

| id | 시나리오 | 기대 행동 확인 | 반복 | 결과 요약 (안 권수 방문순서 [서명]) | 문제 |
|---|---|---|---|---|---|
| s1 | 기본 (12/16 수, 판교아지트) | 통과 | 5회 동일 | A 4권 sn-cpg→sn-pg [144fc671f252], B 3권 sn-pg [1b76f5764564], C 2권 sn-cpg [230cda6567a5] · 제외 - · 못 빌림 on_loan | - |
| s2 | 핵심 (12/18 금, 판교아지트) | 통과 | 5회 동일 | A 3권 sn-cpg→sn-ct [6aaf4f9e41bf], B 2권 sn-cpg [230cda6567a5] · 제외 sn-pg, sn-sh · 못 빌림 closed_only, on_loan | - |
| s3 | 주말 동명이서 (12/19 토, 정자역) | 통과 | 5회 동일 | A 1권 sn-cpg [1539a49156e3] · 제외 - · 못 빌림 - | - |
| s4 | 제약 must_visit (12/16 수, 서현역) | 통과 | 5회 동일 | A 3권 sn-sh→sn-ct [5d3443ddeadf], B 2권 sn-ct [e594e668e4a4] · 제외 - · 못 빌림 capacity, on_loan | - |
| s5 | 반경 확장 제안 (12/16 수, 판교역) | 통과 | 5회 동일 | A 4권 sn-cpg→sn-pg [144fc671f252], B 3권 sn-pg [7859bd4092f3], C 2권 sn-cpg [230cda6567a5] · 제외 - · 못 빌림 on_loan | - |

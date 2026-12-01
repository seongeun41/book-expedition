# 일관성 반복 테스트 (T20)

- 모드: 소장 `live`, 휴관 수집 데이터(data/processed/closures)
- 시나리오: `tests/scenarios/live`
- 반복: 시나리오마다 3회, 결과 JSON 전체를 비교

결과: 5/5 통과, 불일치 0건

| id | 시나리오 | 기대 행동 확인 | 반복 | 결과 요약 (안 권수 방문순서 [서명]) | 문제 |
|---|---|---|---|---|---|
| s1 | 기본 (12/16 수, 판교아지트) | 통과 | 3회 동일 | A 5권 sn-cpg→sn-sh [a245a31e74af], B 4권 sn-pg [f68f3a365e6f], C 3권 sn-cpg [45d24539f61c] · 제외 - · 못 빌림 - | - |
| s2 | 핵심 (12/18 금, 판교아지트) | 통과 | 3회 동일 | A 4권 sn-cpg→sn-ct [f69d8117192a], B 3권 sn-cpg [45d24539f61c] · 제외 sn-pg, sn-sh · 못 빌림 closed_only | - |
| s3 | 주말 동명이서 (12/19 토, 정자역) | 통과 | 3회 동일 | A 2권 sn-gm [4588a5d60ef6], C 1권 sn-bd [6159a1f8aa68] · 제외 - · 못 빌림 - | - |
| s4 | 제약 must_visit (12/16 수, 서현역) | 통과 | 3회 동일 | A 4권 sn-sh→sn-ct [02ebd3ef3168], B 3권 sn-ct [8d3633bba3e4] · 제외 - · 못 빌림 capacity | - |
| s5 | 반경 확장 제안 (12/16 수, 판교역) | 통과 | 3회 동일 | A 4권 sn-pg [d19d5f87bd3d], C 3권 sn-cpg [45d24539f61c] · 제외 - · 못 빌림 capacity | - |

# Be My Agent 사용자 가이드 정리 (책 원정대용)

- 수집일: 2026-12-08
- 방법: WebFetch로 각 페이지를 읽고 요약 답을 받음. 로그인 없음. 튜토리얼 3개(agent-first-task, api-call, mcp-connect)는 제외.
- 주의: 아래 내용은 페이지를 요약 모델이 옮긴 결과다. 요청 주소, 필드명, 오류 코드처럼 값이 중요한 항목은 제출 전에 원문 페이지나 실제 호출로 한 번 더 확인한다. 확인 못 한 항목은 '미확인'으로 표시했다.

## 1. 서비스 개요
- 마켓플레이스 이름: Be My Agent. 카카오클라우드의 AI Agent 마켓플레이스. (https://docs.be-myagent.ai/user-guide)
- 상품 유형은 두 가지다. Agent와 MCP. (https://docs.be-myagent.ai/user-guide)
- Agent: Be My Agent가 실행한다. 웹 내 공간에서 쓰거나 API 키로 내 시스템에서 호출한다. (https://docs.be-myagent.ai/user-guide)
- MCP: 내 AI 도구(Claude, Codex, Cursor 등)가 실행한다. 내 AI 도구 대화창에서 쓴다. (https://docs.be-myagent.ai/user-guide)

## 2. 시작하기·찾기
- 로그인: 카카오 계정. 별도 회원가입 없음. (https://docs.be-myagent.ai/user-guide/getting-started)
- 로그인 없이 가능: 목록, 상세, 요금 열람. (https://docs.be-myagent.ai/user-guide/agent/find)
- 로그인 필요: AI 추천받기, Trial 시작, 바로 시작, 사용 신청, 내 공간. (https://docs.be-myagent.ai/user-guide/faq)
- AI 추천받기: 하고 싶은 일을 적으면 Agent와 MCP를 추천한다. 실행은 하지 않는다. (https://docs.be-myagent.ai/user-guide/recommendations)
- 목록 필터: 받게 되는 결과, 이용 방법(작업형/대화형), Trial 지원, 데이터 처리(학습 미사용). (https://docs.be-myagent.ai/user-guide/agent/find)
- 검증 완료: 운영자 검수를 거친 상품 표시. 검증 기준은 문서에 없음. (https://docs.be-myagent.ai/user-guide/agent/find)

## 3. 이용 방식과 승인
- 작업형: 자료와 요청을 넣고 작업 1건의 결과를 받는다. 입력과 결과가 정해진 일에 맞다. (https://docs.be-myagent.ai/user-guide/agent)
- 대화형: 질문하고 답을 받은 뒤 다시 묻는다. 웹에서는 질문마다 새로 실행되며 앞 질문을 기억하지 않는다. (https://docs.be-myagent.ai/user-guide/agent)
- 대화형 이어가기는 API의 session_id로만 가능하다. 상품이 지원할 때만. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 시작 버튼 3종:
  - Trial 시작: 무료 체험. Trial 지원 상품만. 승인 없음. (https://docs.be-myagent.ai/user-guide/agent/start)
  - 바로 시작: 승인 없이 누르면 바로 내 공간에 생긴다. 호출당 과금. (https://docs.be-myagent.ai/user-guide/agent/start)
  - 사용 신청: 공급자 승인 필요. 신청 후 1일 안에 회신. 별도 알림 없음. 내 공간에서 상태 확인. (https://docs.be-myagent.ai/user-guide/agent/start)
- 신청 상태: 공급자 확인 중(취소 가능), 사용 중(실행 가능), 종료·반려. (https://docs.be-myagent.ai/user-guide/my-space/applications)
- 하루 넘게 상태가 안 바뀌면 상품 상세의 '공급자에게 문의'를 쓴다. (https://docs.be-myagent.ai/user-guide/agent/start)
- 사용 정보 입력(바로 시작·사용 신청 공통): 사용 부서·담당자, 사용 목적, 예상 처리량(월 100건 이하 / 100~300 / 300~500 / 500 초과 중 택 1). 입력 내용은 공급자에게 전달된다. (https://docs.be-myagent.ai/user-guide/agent/start)
- MCP 사용 시작: 상품 상세의 '사용 시작'. 별도 승인 절차 설명 없음. 상태가 '사용 중'이 되면 켜진 것이다. (https://docs.be-myagent.ai/user-guide/mcp)

## 4. 상품 상세에 표시되는 항목 (공급자가 채울 것)
- 상품 소개: 상품명, 공급자, 버전, 최근 업데이트, 검증 완료·Trial 지원 표시. (https://docs.be-myagent.ai/user-guide/agent/find)
- 받게 되는 결과: 결과 내용, 지원하는 입력(자료 종류), 출력 형식, 처리 범위와 제한. (https://docs.be-myagent.ai/user-guide/agent/find)
- 업무 방식: 입력을 받아 결과를 내기까지의 단계. (https://docs.be-myagent.ai/user-guide/agent/find)
- 데이터 처리: 학습 사용 여부, 결과 보관 기간. (https://docs.be-myagent.ai/user-guide/agent/find)
- 요금 항목: 요금 단위와 금액, 적용 요청. 확정 안 된 항목은 상태로 표시. (https://docs.be-myagent.ai/user-guide/agent/find)
- 공급자에게 문의 버튼. (https://docs.be-myagent.ai/user-guide/agent)
- MCP 상세: 상단 요약(기능 수, 사용 업무 공간 수, 지난 30일 호출 수, 요금), 공급자, 주요 기능, 권한(읽기 전용 또는 쓰기 포함), 기능 표(도구 이름·설명·호출당 요금). (https://docs.be-myagent.ai/user-guide/mcp)
- 추천 카드 항목: 하는 일, 입력 항목, 출력 형식, 호출당 요금, Trial 지원 여부. (https://docs.be-myagent.ai/user-guide/recommendations)

## 5. 실행과 결과 (작업형)
- 상품 상세 또는 내 공간에서 '새 작업 시작' → 작업 정보(이름) → 입력 → 작업 시작 → 실행 현황 → 실행 결과. (https://docs.be-myagent.ai/user-guide/agent/run)
- 입력 형식과 개수는 상품마다 다르다. 파일 크기 수치는 이 페이지에 없음. (https://docs.be-myagent.ai/user-guide/agent/run)
- 결과 보관: 상품이 정한 기간. 예시 7일. 기간이 지나면 목록에는 남지만 열리지 않는다. (https://docs.be-myagent.ai/user-guide/glossary, https://docs.be-myagent.ai/user-guide/agent/run)
- 실패한 작업은 청구되지 않는다. 같은 자료는 새 작업으로 다시 시도. (https://docs.be-myagent.ai/user-guide/agent/run)
- 웹 1분당 한도: 계정·상품당 새 작업 시작 30건. 31번째부터 거절. (https://docs.be-myagent.ai/user-guide/limits)

## 6. Trial
- 횟수: 공급자가 상품마다 정함. 예 5건. 실행 1회마다 1건씩 줄어든다. (https://docs.be-myagent.ai/user-guide/agent/start)
- 기간: 모든 상품 공통, 첫 Trial 시작부터 7일. 횟수 소진 또는 7일 경과 중 먼저 오는 쪽에서 종료. (https://docs.be-myagent.ai/user-guide/limits, https://docs.be-myagent.ai/user-guide/agent/start)
- 종료 시 'Trial이 종료되었습니다.' 표시. Trial 결과는 내 공간에 남지 않는다. 올린 파일은 7일 뒤 삭제. (https://docs.be-myagent.ai/user-guide/agent/start, https://docs.be-myagent.ai/user-guide/limits)

## 7. API 호출 (Agent)
- 메서드: POST
- 요청 주소: `https://<상품 주소>/agent/v1/run`. 상품 상세의 API 탭 주소를 그대로 쓴다. `/agent/v1/run`을 두 번 붙이면 404. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 헤더: `x-api-key: <API 키>` (인증 헤더 하나). `Content-Type: application/json` (JSON 본문일 때). (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 응답 헤더: 401·403·429의 상세 사유는 `x-reason-code`. 429 대기 시간은 `Retry-After`. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 본문 필드(JSON):
  - `input_value` (문자열): 작업형은 자료, 대화형은 질문. 필수 여부는 문서에 명시 안 됨. 빼도 200으로 실행되지만 빈 입력도 성공 호출로 청구. (https://docs.be-myagent.ai/user-guide/agent/external-call)
  - `input_type` (선택, 기본 `chat`)
  - `output_type` (선택, 기본 `chat`)
  - `session_id` (선택): 대화 이어가기. 응답에 session_id가 오면 다음 요청 본문에 `"session_id":"<값>"`. 빼면 새 대화. (https://docs.be-myagent.ai/user-guide/agent/external-call)
  - `files` (선택, 배열): base64 방식. 각 항목에 `filename`, `mime_type`, `data_base64`. (https://docs.be-myagent.ai/user-guide/agent/external-call)
  - `file_path` (선택, 배열): https 주소만. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 파일 첨부(multipart/form-data): `input_value` 파트에 텍스트, `files` 파트에 파일을 하나씩. curl이 Content-Type 자동 설정. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 파일 한도: 요청당 최대 5개(세 방식 합산), 파일당 40MB, 요청 합계 200MB. 본문(파일 제외) 1MB 이하. 지원 형식은 상품마다 다름. (https://docs.be-myagent.ai/user-guide/agent/external-call, https://docs.be-myagent.ai/user-guide/limits)
- 응답 결과 텍스트 경로: `outputs[0].outputs[0].results.message.text`. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 응답의 session_id 경로: 미확인 (문서에 명시 없음).
- 시간 제한(타임아웃): 미확인 (문서에 명시 없음). 실행 시간 제한도 문서에 없음.
- 동시 실행 수, 요금 한도: 문서에 없음.
- 실행 기록: 상품 운영 화면의 실행 및 결과, 사용량·비용 최근 활동에 'API' 구분으로 남음. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 구조 예시 curl:
  `curl --request POST 'https://<상품 주소>/agent/v1/run' --header 'x-api-key: <API 키>' --header 'Content-Type: application/json' --data '{"input_value":"..."}'`
  (https://docs.be-myagent.ai/user-guide/agent/external-call)

### 오류 코드
- 401: 키 문제. `unauthorized`(키 없음), `invalid_key`(미등록), `key_revoked`(삭제), `key_expired`(만료). 키 확인 기능으로 검증. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 403: `agent_not_in_key`(키 대상에 없음) 또는 `entitlement_denied`(상품 이용 자격 없음, 공급자 정지·공개 중단 포함). (https://docs.be-myagent.ai/user-guide/agent/external-call, https://docs.be-myagent.ai/user-guide/my-space)
- 404: 요청 주소 오류. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 413: 파일 제외 본문 1MB 초과. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 422: JSON 형식 오류, 파일 한도 초과, 파일을 받지 않는 상품에 파일 전송. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 429: `rate_limit_exceeded`. 키당 60초에 70건, 그 키의 모든 Agent 호출 합산. `Retry-After` 후 재전송. (https://docs.be-myagent.ai/user-guide/agent/external-call, https://docs.be-myagent.ai/user-guide/limits)
- 5xx: Agent 내부 실행 실패. 청구되지 않음. 반복 시 공급자 문의. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 401·403·429의 청구 여부: 미확인 (문서에 명시 없음).

## 8. API 키
- 위치: 내 공간 → API 키. (https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 만들기: 이름(1~50자), 만료(30일 / 90일 / 1년), 호출 대상(사용 중인 Agent와 MCP 체크, 키당 1~50개). (https://docs.be-myagent.ai/user-guide/my-space/api-keys, https://docs.be-myagent.ai/user-guide/limits)
- 호출 대상은 생성 시에만 정한다. 바꾸려면 새 키. (https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 키 값은 생성 완료 화면에서만 전체 표시. 이후에는 앞 몇 글자만. 잃으면 새로 만든다. (https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 키 확인(API 호출 테스트 탭): 실행하지 않으므로 비용 없음. 처음 연동 시 먼저 확인 권장. (https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 계정당 키 10개. 만료된 키도 개수에 포함. (https://docs.be-myagent.ai/user-guide/limits)
- 교체 절차: 새 키 생성(같은 대상) → 모든 곳 교체 → 새 키 확인 → 기존 키 삭제. 삭제된 키는 즉시 401. (https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 키 발급은 무료. (https://docs.be-myagent.ai/user-guide/faq)
- 키 헤더는 `x-api-key`. (https://docs.be-myagent.ai/user-guide/glossary, https://docs.be-myagent.ai/user-guide/mcp/connections)

## 9. MCP 연결
- 서버 주소: 내 공간 → 사용 중인 MCP → 상품 → 연결 방법에서 복사. 주소 뒤에 경로를 붙이지 않는다. Agent의 `/agent/v1/run` 주소와 다르다. (https://docs.be-myagent.ai/user-guide/mcp/connections)
- 인증 헤더: `x-api-key`. 값은 이 MCP를 호출 대상에 넣어 만든 키. 다른 Agent용 키로는 안 됨. (https://docs.be-myagent.ai/user-guide/mcp/connections)
- 도구별 설정: Claude.ai(설정 → 커넥터 → 커스텀 커넥터 추가, 설치 불필요, Anthropic 서버가 접속하므로 사내망 전용 서버 불가), Claude Code(`claude mcp add` 또는 `.mcp.json`), Codex(`~/.codex/config.toml`의 `mcp_servers`), VS Code, Cursor, Windsurf, ChatGPT(헤더 인증 지원 여부 먼저 확인), 사내 시스템. (https://docs.be-myagent.ai/user-guide/mcp/connections)
- 설정 파일에 키를 직접 쓰면 노출 위험. Claude Code·Codex는 환경 변수 방식 권장. (https://docs.be-myagent.ai/user-guide/mcp/connections)
- 연결 순서: MCP 사용 시작 → API 키 → 서버 주소 → AI 도구 연결 → 도구 호출 확인. (https://docs.be-myagent.ai/user-guide/getting-started)
- 호출 확인: Claude Code는 `/mcp`에서 Status: connected. 답변 앞에 "Called 상품명" 줄이 있어야 실제 호출. 없으면 AI 자체 답변이며 비용 없음. Claude.ai는 접힌 '도구 실행 내역'. (https://docs.be-myagent.ai/user-guide/mcp/use)
- 연결 오류: 401(키 확인, 헤더 이름 확인), 403(키 대상에 MCP 없음, 상품 상태 확인), 도구 안 보임(서버 켜짐·목록 새로고침). (https://docs.be-myagent.ai/user-guide/mcp/use)
- 방금 시작한 상품은 반영 중이라 잠시 거절될 수 있음. 몇 초 뒤 재시도. (https://docs.be-myagent.ai/user-guide/mcp)
- 외부 자료 접근 권한은 API 키와 별개. 자료 쪽에서 따로 받아야 함. (https://docs.be-myagent.ai/user-guide/mcp/use)
- 읽기 전용 여부를 설정하는 방법은 문서에 없음. 상품 상세의 권한 표시로만 확인. (https://docs.be-myagent.ai/user-guide/mcp)

## 10. 비용과 과금
- 과금 단위: 성공한 호출 1건당 요금. 상품마다 다름. 상세의 요금 항목에 표시. (https://docs.be-myagent.ai/user-guide/agent/find)
- Agent: 작업형은 작업 1건 = 호출 1건. 대화형은 질문 1건 = 호출 1건. (https://docs.be-myagent.ai/user-guide/agent)
- MCP: 도구 호출 1건마다. 질문 1회에 도구가 여러 번 실행될 수 있음. 상품을 켜는 것만으로는 비용 없음. (https://docs.be-myagent.ai/user-guide/mcp)
- 무료: 사용 신청, Trial, MCP 사용 시작, API 키 발급, 키 확인. (https://docs.be-myagent.ai/user-guide/faq, https://docs.be-myagent.ai/user-guide/my-space/api-keys)
- 실패 호출: 청구 안 됨. 실패 후 재실행해 성공한 1건만 청구. MCP 기록 목록에는 실패도 보이지만 집계는 성공만. (https://docs.be-myagent.ai/user-guide/my-space/usage)
- 월정액 없음, 최소 사용 기간 없음. (https://docs.be-myagent.ai/user-guide/getting-started)
- 청구 주체(마켓플레이스인지 공급자인지): 미확인 (문서에 명시 없음).
- 사용량 표시: 내 공간 홈의 이번 달 사용량 및 비용(작업 수, 토큰 처리량, MCP 호출 수, 현재까지 비용). 반영까지 약 1시간. (https://docs.be-myagent.ai/user-guide/my-space/usage)
- 호출 1건 요금은 웹 실행과 API 호출에서 같다. (https://docs.be-myagent.ai/user-guide/agent/external-call)
- 키 여러 개가 같은 계정이면 호출이 합산된다. 구분은 최근 활동 시각과 'API' 표시로 확인. (https://docs.be-myagent.ai/user-guide/my-space/usage)

## 11. 내 공간·사용 신청 내역
- 홈: 요약 카드, 이번 달 사용량, API 키, 사용 중인 Agent, 사용 중인 MCP, 내 문의. (https://docs.be-myagent.ai/user-guide/my-space)
- 사용 신청 내역에는 '사용 신청'과 '바로 시작' 상품이 쌓인다. Trial은 나오지 않는다. (https://docs.be-myagent.ai/user-guide/my-space/applications)
- 신청 취소는 '공급자 확인 중'에서만. 취소 기록도 남는다. (https://docs.be-myagent.ai/user-guide/my-space/applications)
- 공급자가 승인하면 사용 중인 Agent에 나타난다. (https://docs.be-myagent.ai/user-guide/my-space)
- 문의: 상품 상세와 내 공간의 '공급자에게 문의'. 답변은 내 공간 문의 내역. 60분에 10건 한도. (https://docs.be-myagent.ai/user-guide/limits, https://docs.be-myagent.ai/user-guide/getting-started)

## 12. 용어
- 세션: 문서 용어 사전에 정의 없음. API에서는 `session_id`로 대화 이어가기. (https://docs.be-myagent.ai/user-guide/glossary)
- 공급자: 상품 등록과 사용 신청 승인을 맡는 쪽. (https://docs.be-myagent.ai/user-guide/glossary)
- 검증 완료: 운영자 검수를 통과한 상품. (https://docs.be-myagent.ai/user-guide/glossary)
- 작업 상태: 진행 중 / 완료 / 실패. 명시된 전체 목록은 없음. (https://docs.be-myagent.ai/user-guide/glossary)

## 13. 문서에 없어서 미확인인 항목
- API 응답의 session_id 경로
- API 요청 시간 제한(타임아웃)
- 401·403·429 호출의 청구 여부
- 청구 주체
- input_value의 필수 여부(문서상 명시 없음, 빈 값도 200으로 실행)
- 상품 목록 입력 형식별 상세 제한(상품마다 다름)
- 결과 보관 기간의 기본값(상품이 정함)
- 제한과 한도 페이지의 '동시 실행 수', '요금 한도' (문서에 없음)
- FAQ 나머지 세부 항목 (FAQ 페이지에는 4개 질문만 있었음)

## 14. 문서 간 불일치 또는 주의
- 요금 발생 단위: Agent는 작업·질문 1건, MCP는 도구 호출 1건. 질문 수와 호출 수가 다를 수 있다. 우리 출품작은 '호출'이 기준이다.
- 429는 '키당' 합산이다. 같은 키로 여러 Agent를 부르면 합쳐서 계산된다. (https://docs.be-myagent.ai/user-guide/agent/external-call, https://docs.be-myagent.ai/user-guide/limits)
- 웹 1분 30건 한도는 웹 새 작업 시작에만 해당. API는 키당 60초 70건. (https://docs.be-myagent.ai/user-guide/limits)
- 사용 신청 후 승인 알림이 오지 않는다. 내 공간에서 직접 확인해야 한다. (https://docs.be-myagent.ai/user-guide/agent/start)
- 승인 없이 쓰려면 '바로 시작' 또는 'Trial 시작' 상품을 고른다. (https://docs.be-myagent.ai/user-guide/faq)

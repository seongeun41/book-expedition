# 제출 칸 ③ "테스트 계정·접근 방법" 붙여 넣을 글 (키 값 없음)

아래 ---- 사이를 그대로 붙여 넣는다.

----
운영 엔드포인트 (에이전트 릴리즈 v1.3)
POST https://book-expedition-agent-c1b866.agent.be-myagent.ai/agent/v1/run
헤더: x-api-key: (빌더에서 일괄 발급하는 심사용 API 키), Content-Type: application/json
본문: {"input_value": "판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤"}
답: outputs[0].outputs[0].results.message.text

기본 문장은 "(출발지). (빌릴 책)"입니다. 날짜·시각을 말하지 않으면 오늘·지금 기준으로 계획합니다.
이어 묻기: 첫 응답의 session_id를 다음 요청 본문에 "session_id"로 넣으면 같은 대화로 이어집니다.
 예) "판교도서관은 왜 안 돼?", "판교어린이도서관 먼저 들렀다가 중앙도서관. 차로 갈게", 같은 제목 책 선택지에 "1번"
응답 시간은 보통 5~12초입니다. 별도 회원가입·로그인은 필요 없습니다.
테스트 시나리오(날짜 고정)는 기획서 5장에 입력과 기대 결과를 짝지어 적었습니다.
대출 가능 여부는 도서관 정보나루 전날 기준이며, 결과마다 도서관 홈페이지 확인 링크를 붙입니다.
----

PowerShell로 시험할 때 (키는 직접 환경 변수에 넣는다, 화면에 출력하지 않는다):

```powershell
$body = '{"input_value":"판교아지트. 구름빵, 어린왕자, 아몬드, 긴긴밤"}'
Invoke-RestMethod -Method Post -Uri "https://book-expedition-agent-c1b866.agent.be-myagent.ai/agent/v1/run" -Headers @{ "x-api-key" = $env:BMA_API_KEY } -ContentType "application/json; charset=utf-8" -Body ([Text.Encoding]::UTF8.GetBytes($body))
```

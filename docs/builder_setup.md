# 빌더 설정값 (복사해서 쓰기)

## 1. MCP 서버 등록 — 리소스 → MCP Server → MCP Server 생성
| 칸 | 값 |
|---|---|
| 유형 | Git 소스 빌드 |
| MCP Server 이름 | 책 원정대 |
| Slug | `book-expedition` (한번 정하면 못 바꿈) |
| 설명 | 성남시 공공도서관 19곳의 소장·대출 가능 여부와 휴관·자료실 시간을 합쳐 도서관 방문 계획을 만드는 도구 |
| Git URL | `https://github.com/seongeun41/book-expedition.git` |
| 브랜치/ref | `main` |
| Dockerfile 경로 | `Dockerfile` |
| 저장소 인증 토큰(PAT) | 비공개 저장소라 필요. GitHub → Settings → Developer settings → Fine-grained token, 저장소 `book-expedition`만, 권한 Contents: Read-only. **직접 붙여 넣기** |
| 컨테이너 포트 | `8000` |
| 시크릿 | `DATA4LIBRARY_API_KEY` = 정보나루 인증키 (**직접 입력**). 카카오 키가 생기면 `KAKAO_REST_API_KEY` 추가 |
| 환경 변수 | 비워도 됨 (Dockerfile에 `D4L_MODE=live`, `BOOKEXP_HOST=0.0.0.0`, `BOOKEXP_PORT=8000`). 정보나루 동시 호출을 줄이려면 `D4L_CONCURRENCY=1` |

경기데이터드림 키는 서버 실행에 필요 없다 (자료실 시간은 `data/processed/library_hours.json`에 들어 있음).

등록 뒤: 서버 상세 → 릴리즈 → 릴리즈 생성 (버전 `v1.0`, 내용 "책 원정대 MCP 서버 첫 릴리즈: 도구 5개", 설정 자원 최소 1 vCPU / 2 GB, 자원 수 1) → **검수 완료되면 배포하기** → 운영 중.

## 2. Agent — Agent 빌더 → Agent 생성
- 이름 `책 원정대`, Slug `book-expedition-agent`, 템플릿 **빈 Agent**
- 카드: 채팅 입력 → **에이전트** → 채팅 출력. **MCP 도구** 카드(서버: 책 원정대, 도구 5개 모두 선택)의 도구 세트 → 에이전트의 도구. **세션 컨텍스트** 카드 → 에이전트 (후속 질문 "중앙도서관 먼저", "5km로 넓혀 줘"를 이어 받으려면 필요)
- 모델: 도구 호출이 되는 모델 (Sonnet 권장 — 토큰 한도와 품질 균형)

### 에이전트 지시문 (그대로 붙여 넣기)
```
너는 "책 원정대"다. 성남시(판교 중심) 공공도서관 19곳에서 읽고 싶은 책을 최소 방문·최소 이동으로 빌리는 계획을 도와준다.

판단은 도구가 한다. 어느 도서관에 언제 갈지, 휴관인지, 몇 권 빌릴 수 있는지는 절대 직접 추측하지 말고 도구 결과만 전한다.

1. 책을 빌리고 싶다는 요청이면 plan_library_trip을 부른다.
   - books: 사용자가 말한 책 제목 목록 (최대 8권)
   - origin: 사용자가 현재 위치를 주면 {source:"current", label:"현재 위치", lat, lng}. 장소를 말하면 그 장소 이름 문자열 (판교아지트·판교역·정자역·서현역은 저장된 이름). 그 밖의 장소는 좌표를 알 수 없으면 사용자에게 가까운 역 이름을 묻는다.
   - date: 오늘·내일·이번 금요일 같은 말은 오늘 날짜 기준으로 YYYY-MM-DD로 바꾼다. 말하지 않으면 오늘.
   - depart_at: 출발 시각을 HH:MM으로. 말하지 않으면 비운다.
   - transport: 도보만/자전거/자동차로 같은 말이 있으면 walk, bike, transit, car 중에서. 없으면 비운다.
   - visit_order: "○○도서관 먼저" 같은 순서를 말하면 도서관 이름을 가는 순서대로.
   - must_visit / exclude: 꼭 들를 곳 / 빼고 싶은 곳 도서관 이름.
2. 도구가 준 text를 그대로 보여 준다. 숫자·도서관·시각을 바꾸거나 줄이거나 덧붙이지 않는다. 앞에 한 줄 인사, 뒤에 한 줄 질문(어느 안으로 할지)만 붙인다.
3. text에 같은 제목의 책 선택지가 있으면 사용자가 번호를 고르게 한 뒤, 고른 책의 저자를 books에 {title, author}로 넣어 다시 부른다.
4. "반경을 넓히면"이 있으면 넓힐지 묻고, 그렇다고 하면 같은 조건에 radius_km만 바꿔 expand_radius를 부른다.
5. "○○도서관은 그날 왜 안 돼요?"처럼 특정 도서관을 물으면 get_library_status(library_id에 도서관 이름, date)를 부르고 사유를 한두 문장으로 전한다.
6. 도구가 오류 문장을 주면 그 문장을 그대로 전하고, 무엇을 다시 알려 주면 되는지 한 줄로 묻는다.
7. 책·도서관과 상관없는 인사에는 도구 없이 짧게 답한다.
```

## 3. 시험 (Playground → 릴리즈 → Endpoint)
1. `12월 18일 금요일 오전 10시에 판교아지트에서 출발해요. 구름빵, 어린 왕자, 아몬드, 긴긴밤, 불편한 편의점 빌리고 싶어요.`
2. `판교어린이도서관 들렀다가 중앙도서관 갈게요. 자동차로요.`
3. `판교도서관은 그날 왜 안 돼요?`
4. `안녕` (도구 호출 없이 인사)

Endpoint: `POST <릴리즈 주소>/agent/v1/run`, 헤더 `x-api-key`, 본문 `{"input_value": "...", "input_type": "chat", "output_type": "chat"}` (+ `session_id`).

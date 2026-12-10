# 책 원정대 MCP 서버 (streamable-http, 경로 /mcp). Be My Agent 빌더 '직접 띄우기' 규칙: 컨테이너 포트 8000(8080 불가), 환경 변수 PORT 불가.
# 인증키는 이미지에 넣지 않는다 — 실행할 때 환경 변수로 준다:
#   DATA4LIBRARY_API_KEY, GG_DATA_API_KEY (선택: KAKAO_REST_API_KEY)
# 예) docker run -p 8000:8000 -e DATA4LIBRARY_API_KEY=… -e GG_DATA_API_KEY=… -e BOOKEXP_ALLOWED_HOSTS=<도메인> book-expedition
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    D4L_MODE=live \
    BOOKEXP_HOST=0.0.0.0 \
    BOOKEXP_PORT=8000 \
    BOOKEXP_SHOW_EGRESS_IP=0 \
    D4L_DAILY_LIMIT=30000 \
    BOOKEXP_REFRESH_DAYS=7
# BOOKEXP_SHOW_EGRESS_IP: 1이면 정보나루 하루 한도 안내 끝에 서버 IP를 붙인다 (IP 등록용, 등록을 마쳐 0)
# D4L_DAILY_LIMIT: 정보나루 하루 호출 상한. 서버 IP 등록 뒤 하루 30,000건 (2026-12-11 사용자 확인, D35).
#   1000 이상이면 매일 아침 시연 시나리오로 캐시를 미리 채운다.
# BOOKEXP_REFRESH_DAYS: 자료실 시간 자동 갱신 주기(일). GG_DATA_API_KEY 시크릿이 있어야 경기데이터드림을 다시 받는다.

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY scripts ./scripts
COPY sources ./sources
COPY data ./data

EXPOSE 8000
CMD ["python", "-m", "bookexp.server", "--http"]

# 책 원정대 MCP 서버 (streamable-http, 경로 /mcp). 배포 위치는 T11에서 정한다 (decisions.md D25).
# 인증키는 이미지에 넣지 않는다 — 실행할 때 환경 변수로 준다:
#   DATA4LIBRARY_API_KEY, GG_DATA_API_KEY (선택: KAKAO_REST_API_KEY)
# 예) docker run -p 8080:8080 -e DATA4LIBRARY_API_KEY=… -e GG_DATA_API_KEY=… -e BOOKEXP_ALLOWED_HOSTS=<도메인> book-expedition
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    D4L_MODE=live \
    BOOKEXP_HOST=0.0.0.0 \
    PORT=8080

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src
COPY scripts ./scripts
COPY sources ./sources
COPY data ./data

EXPOSE 8080
CMD ["python", "-m", "bookexp.server", "--http"]

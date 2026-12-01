"""책 원정대."""
import logging

# httpx·httpcore는 INFO 로그에 요청 URL 전체를 찍는다. 정보나루·경기데이터드림은 인증키가 URL 파라미터라
# 그대로 두면 키가 로그·콘솔에 나온다 (2026-12-01 실제로 발생). 패키지를 불러오는 순간 막는다.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

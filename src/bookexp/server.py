"""책 원정대 MCP 서버 (작업 카드 T17).

도구:
- resolve_books        책 제목 → 작품(ISBN 묶음), 동명이서면 선택지
- plan_library_trip    방문 계획 A/B/C + 못 빌리는 책 이유 + 휴관 근거 + 반경 확장 제안
- expand_radius        같은 요청을 반경만 바꿔 다시 계획
- get_library_status   그날 그 도서관에서 대출이 되는지와 근거
- list_libraries       후보 도서관 id·이름 (must_visit·exclude 지정용)

판단은 솔버가 한다. 같은 입력이면 같은 결과가 나온다 (정보나루는 하루 캐시).
실행: `.venv/Scripts/python -m bookexp.server` (stdio) 또는 `--http` (streamable-http).
"""
from __future__ import annotations

import sys
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError

from .d4l import D4LError, FixtureMissing
from .router import haversine_km
from .service import ServiceError, TripService, korean_validation_error, load_runtime

INSTRUCTIONS = (
    "경기도 공공도서관에서 읽고 싶은 책을 최소 방문·최소 이동으로 빌리는 계획을 만든다. "
    "먼저 plan_library_trip을 부르고, 결과의 text를 사용자에게 보여 준다. "
    "disambiguation이 있으면 사용자에게 고르게 한 뒤 books에 저자나 isbn을 넣어 다시 부른다. "
    "radius_suggestion이 있으면 반경을 넓힐지 물어보고 expand_radius를 부른다. "
    "날짜·출발 시각은 사용자의 말을 YYYY-MM-DD, HH:MM으로 바꿔 넣는다. "
    "출발지: 사용자의 현재 위치를 받으면 {source: 'current', label: '현재 위치', lat, lng}로, "
    "사용자가 장소(역·건물·동네)를 말하면 그 장소 이름 문자열을 그대로 넣는다 (서버가 카카오 장소 검색으로 좌표를 찾는다). "
    "날짜: '오늘', '이번 금요일'처럼 말하면 오늘 날짜를 기준으로 YYYY-MM-DD로 바꾼다 (오늘부터 30일 안). "
    "안이 없으면 text의 이유를 그대로 전하고, 이유에 맞춰 조건을 바꿀지 묻는다. "
    "이동 수단을 말하면 transport에 넣는다 (walk 도보, bike 자전거, transit 대중교통, car 자동차). "
    "방문 순서를 바꾸고 싶다고 하면 visit_order에 도서관 이름을 가는 순서대로 넣어 다시 부른다. "
    "안을 고른 뒤 길 안내가 필요하면 share의 route_legs 구간마다 카카오맵 길찾기를 부른다."
)

mcp = MCPServer(name="book-expedition", title="책 원정대", instructions=INSTRUCTIONS)
_service: TripService | None = None
_pinned = False  # set_service로 끼운 서비스는 파일이 바뀌어도 다시 만들지 않는다
_stamp: tuple = ()


def _data_stamp() -> tuple:
    """런타임이 읽는 데이터 파일의 수정 시각 (요청마다 stat 몇 번 — 비용 없음)."""
    from .service import LIBRARY_HOURS, PATHS
    from .config import get_setting

    paths = PATHS.get(get_setting("D4L_MODE", "live").lower())
    files = [LIBRARY_HOURS] + ([paths.master, paths.origins] if paths else [])
    return tuple(f.stat().st_mtime_ns if f.exists() else 0 for f in files)


def get_service() -> TripService:
    """데이터 파일(자료실 시간·도서관 마스터·출발지)이 바뀌면 다음 요청에서 다시 읽는다 (재시작 불필요, R12)."""
    global _service, _stamp
    stamp = () if _pinned else _data_stamp()
    if _service is None or (not _pinned and stamp != _stamp):
        _service = TripService(load_runtime())
        _stamp = stamp
    return _service


def set_service(service: TripService | None) -> None:
    """테스트·스크립트에서 런타임을 바꿔 끼운다."""
    global _service, _pinned
    _service = service
    _pinned = service is not None


def _run(fn, *args, **kwargs):
    """도구 공통: 서비스 준비부터 오류 문구까지 한국어 한 줄로 정리한다 (R4)."""
    try:
        return fn(*args, **kwargs)
    except ValidationError as e:
        raise ToolError(korean_validation_error(e)) from None
    except (ServiceError, D4LError, FixtureMissing, ValueError) as e:
        raise ToolError(str(e)) from None


def _request(
    books: list[Any], origin: Any, date: str | None, depart_at: str | None, finish_by: str | None, radius_km: float,
    max_libraries: int, max_travel_min: int, transport: list[str] | None, cards: int,
    must_visit: list[str] | None, exclude: list[str] | None, visit_order: list[str] | None = None,
) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "books": books, "origin": origin, "radius_km": radius_km,
        "max_libraries": max_libraries, "max_travel_min": max_travel_min, "cards": cards,
        "constraints": [{"type": "must_visit", "library_id": x} for x in must_visit or []]
        + [{"type": "exclude", "library_id": x} for x in exclude or []],
    }
    if date:  # 없으면 오늘
        raw["date"] = date
    if depart_at:
        raw["depart_at"] = depart_at
    if finish_by:
        raw["finish_by"] = finish_by
    if transport:
        raw["transport"] = transport
    if visit_order:
        raw["visit_order"] = visit_order
    return raw


@mcp.tool(title="책 찾기")
def resolve_books(titles: list[str]) -> dict[str, Any]:
    """책 제목 목록을 작품 단위(판본 ISBN 묶음)로 해석한다. 같은 제목의 다른 책이 있으면 선택지를 돌려준다."""
    res = _run(lambda: get_service().resolve(titles))
    return {
        "works": [w.model_dump(mode="json") for w in res.works],
        "disambiguation": [d.model_dump(mode="json") for d in res.disambiguation],
        "unresolved": res.unresolved,
    }


@mcp.tool(title="도서관 방문 계획")
def plan_library_trip(
    books: list[str | dict],
    origin: str | dict,
    date: str | None = None,
    depart_at: str | None = None,
    finish_by: str | None = None,
    radius_km: float = 3.0,
    max_libraries: int = 2,
    max_travel_min: int = 40,
    transport: list[str] | None = None,
    cards: int = 1,
    must_visit: list[str] | None = None,
    exclude: list[str] | None = None,
    visit_order: list[str] | None = None,
) -> dict[str, Any]:
    """읽고 싶은 책(최대 8권)과 출발지·날짜로 도서관 방문 계획 A/B/C를 만든다.

    books: 제목 문자열 또는 {title, author?, isbn?}. origin: 장소 이름(예: "수원역", "판교아지트" — 서버가 카카오 장소
    검색으로 좌표를 찾는다) 또는 현재 위치 {source: "current", label, lat, lng}. date: YYYY-MM-DD(생략 시 오늘). depart_at: HH:MM(생략 시 오늘이면 지금, 아니면 10:00).
    transport: 쓸 수 있는 이동 수단 목록 walk·bike·transit·car (기본 walk+transit, 구간마다 가장 빠른 것).
    visit_order: 이 도서관들을 이 순서로 들른다 (id 또는 이름, 예: ["중앙도서관", "판교어린이도서관"]).
    must_visit·exclude도 id 또는 이름.
    반환: text(사용자에게 보여 줄 한국어 요약), planset(구조화 결과), works(작품 정보),
    share(안마다 memo = 카카오톡 나에게 보내기용 200자 요약, calendar_events = 톡캘린더 방문·반납 일정,
    route_legs = 구간별 출발·도착 좌표와 수단 — 카카오맵 길찾기용).
    """
    raw = _request(books, origin, date, depart_at, finish_by, radius_km, max_libraries, max_travel_min,
                   transport, cards, must_visit, exclude, visit_order)
    return _run(lambda: get_service().plan(raw)).to_dict()


@mcp.tool(title="반경 넓혀 다시 계획")
def expand_radius(
    books: list[str | dict],
    origin: str | dict,
    radius_km: float,
    date: str | None = None,
    depart_at: str | None = None,
    finish_by: str | None = None,
    max_libraries: int = 2,
    max_travel_min: int = 40,
    transport: list[str] | None = None,
    cards: int = 1,
    must_visit: list[str] | None = None,
    exclude: list[str] | None = None,
    visit_order: list[str] | None = None,
) -> dict[str, Any]:
    """plan_library_trip과 같은 요청을 반경(1~10 km)만 바꿔 다시 계획하는 편의 도구."""
    raw = _request(books, origin, date, depart_at, finish_by, radius_km, max_libraries, max_travel_min,
                   transport, cards, must_visit, exclude, visit_order)
    return _run(lambda: get_service().plan(raw)).to_dict()


@mcp.tool(title="도서관 운영 상태")
def get_library_status(library_id: str, date: str | None = None) -> dict[str, Any]:
    """그날 그 도서관에서 대출이 되는지(정기 휴관·자료실 휴실)와 대출 가능 시간, 근거를 돌려준다.

    library_id: 도서관 id 또는 이름(예: "판교도서관", "중앙"). date: YYYY-MM-DD(생략 시 오늘).
    """
    def go():
        svc = get_service()
        st = svc.library_status(library_id, date)
        out = st.model_dump(mode="json")
        out["library_name"] = svc.libs[st.library_id].name
        return out

    return _run(go)


@mcp.tool(title="도서관 목록")
def list_libraries(origin: str | dict | None = None) -> dict[str, Any]:
    """계획 대상 도서관의 id와 이름. origin을 주면 거리(km)순."""
    svc = _run(get_service)
    libs = [lb for lb in svc.rt.libraries if lb.in_scope]
    rows = []
    o = None
    if origin is not None:
        od = _run(svc._origin, origin)
        o = (od["lat"], od["lng"])
    for lb in libs:
        row = {"library_id": lb.id, "name": lb.name, "region": lb.region, "address": lb.address}
        if o:
            row["distance_km"] = round(haversine_km(o, (lb.lat, lb.lng)), 2)
        rows.append(row)
    rows.sort(key=lambda r: (r.get("distance_km", 0), r["library_id"]))
    return {"libraries": rows}


def http_options(env: dict[str, str] | None = None) -> dict[str, Any]:
    """배포용 streamable-http 설정 (환경 변수).

    BOOKEXP_HOST(기본 127.0.0.1), BOOKEXP_PORT(없으면 PORT, 기본 8765), BOOKEXP_ALLOWED_HOSTS(쉼표 목록, 주면 Host 헤더 검사),
    BOOKEXP_STATELESS(기본 1: 세션 없이 요청마다 처리 — 로드밸런서·서버리스 뒤에서 안전).
    """
    import os

    from mcp.server.transport_security import TransportSecuritySettings

    env = dict(os.environ) if env is None else env
    opts: dict[str, Any] = {
        "host": env.get("BOOKEXP_HOST", "127.0.0.1"),
        # 빌더 직접 띄우기는 컨테이너 포트 기본 8000, 8080 불가, 환경 변수 이름 PORT 불가 → BOOKEXP_PORT
        "port": int(env.get("BOOKEXP_PORT") or env.get("PORT") or "8765"),
        "stateless_http": env.get("BOOKEXP_STATELESS", "1") not in ("0", "false", "False"),
    }
    allowed = [h.strip() for h in env.get("BOOKEXP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if allowed:
        opts["transport_security"] = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=allowed,
            allowed_origins=[f"https://{h.split(':')[0]}" for h in allowed])
    return opts


def main(argv: list[str] | None = None) -> None:
    """`--http`: streamable-http (경로 /mcp), 설정은 `http_options`. 인자 없으면 stdio."""
    argv = sys.argv[1:] if argv is None else argv
    if "--http" in argv:
        from .refresh import start as start_refresh

        start_refresh(lambda raw: get_service().plan(raw))  # 주간 데이터 갱신·아침 미리 채우기 (D35)
        mcp.run("streamable-http", **http_options())
    else:
        mcp.run()


if __name__ == "__main__":
    main()

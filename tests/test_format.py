"""format.py 테스트 (T19). PlanSet을 직접 만들어 쓴다 (목업 id `sn-pg` 등)."""
from datetime import date as Date

from bookexp.format import (
    calendar_events,
    format_disambiguation,
    format_planset,
    summarize_for_memo,
)
from bookexp.models import (
    BookQuery,
    BookRequest,
    Disambiguation,
    Excluded,
    Library,
    MissingBook,
    Origin,
    Plan,
    PlanSet,
    RadiusSuggestion,
    Visit,
    VisitBook,
    Work,
    WorkDisplay,
)

DAY = Date(2026, 12, 16)


def _work(wid: str, title: str, author: str = "작가", publisher: str = "", year: str = "") -> Work:
    return Work(
        work_id=wid,
        title_norm=title,
        author_norm=author,
        isbns=["9780000000001"],
        display=WorkDisplay(title=title, author=author, publisher=publisher, year=year),
    )


WORKS = {
    "w-1": _work("w-1", "구름빵", "백희나", "출판사A", "2010"),
    "w-2": _work("w-2", "어린 왕자", "생텍쥐페리", "출판사B", "2015"),
    "w-3": _work("w-3", "데미안", "헤르만 헤세"),
    "w-4": _work("w-4", "미움받을 용기", "기시미 이치로"),
}

LIBS = {
    "sn-pg": Library(id="sn-pg", std_name="판교도서관", std_type="공공도서관", region="성남시",
                     lat=37.39, lng=127.11, loan_days=14),
    "sn-jg": Library(id="sn-jg", std_name="정자도서관", std_type="공공도서관", region="성남시",
                     lat=37.36, lng=127.10, loan_days=14),
    "sn-ss": Library(id="sn-ss", std_name="서현도서관", std_type="공공도서관", region="성남시",
                     lat=37.38, lng=127.12, loan_days=None),
}


def _visit(lib_id: str, name: str, arrive: str, work_ids: list[str], mode: str = "walk", leg: int = 12) -> Visit:
    return Visit(
        library_id=lib_id,
        library_name=name,
        arrive_at=arrive,
        mode=mode,
        leg_min=leg,
        books=[VisitBook(work_id=w, isbn="9780000000001") for w in work_ids],
    )


def _request(books: int = 1) -> BookRequest:
    return BookRequest(
        books=[BookQuery(title=f"책{i}") for i in range(books)],
        origin=Origin(source="preset", label="판교아지트", lat=37.39, lng=127.11),
        date=DAY,
        depart_at="10:00",
    )


def _plan(plan_id: str, visits: list[Visit], missing: list[str] | None = None) -> Plan:
    return Plan(
        plan_id=plan_id,
        label=plan_id,
        signature="abc123def456",
        visits=visits,
        books_got=sum(len(v.books) for v in visits),
        books_missing=missing or [],
        travel_min=sum(v.leg_min for v in visits),
        radius_km=3.0,
    )


def _planset() -> PlanSet:
    plan_a = _plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1", "w-2"]),
                         _visit("sn-jg", "정자도서관", "11:05", ["w-3"], mode="transit", leg=18)],
                   missing=["w-4"])
    plan_b = _plan("B", [_visit("sn-pg", "판교도서관", "10:20", ["w-1"])], missing=["w-4"])
    return PlanSet(
        request=_request(books=4),
        plans=[plan_b, plan_a],  # 일부러 뒤집어 넣어도 A가 먼저 나와야 한다
        missing=[
            MissingBook(work_id="w-4", cause="closed_only", detail="판교도서관 금요일 자료실 휴실",
                        library_ids=["sn-pg"]),
        ],
        excluded=[
            Excluded(library_id="sn-ss", library_name="서현도서관", reason="정기 휴관 (첫째·셋째 금)",
                     source_url="https://example.invalid/notice/1", works_held=["w-3"]),
        ],
        radius_suggestion=RadiusSuggestion(radius_km=5.0, extra_books=2, library_ids=["sn-jg"]),
        data_as_of=Date(2026, 12, 15),
        warnings=["자료실 운영시간 미확인, 09~18시로 가정"],
    )


def test_planset_contains_key_phrases_and_fixed_order():
    text = format_planset(_planset(), WORKS, LIBS)
    assert "가장 많이 빌리기" in text
    assert "한 곳만 들르기" in text
    assert text.index("A안") < text.index("B안")
    assert "10:20 도착 (도보 12분)" in text
    assert "정자도서관" in text and "대중교통" in text
    assert "빌릴 책: 구름빵" in text
    assert "소장 도서관이 그날 휴관·자료실 휴실" in text
    assert "판교도서관 금요일 자료실 휴실" in text
    assert "https://example.invalid/notice/1" in text
    assert "휴관·휴실로 뺀 도서관" in text
    assert "서현도서관" in text
    assert "반경을 5 km로 넓히면 2권" in text
    assert "대출 가능 여부는 12월 15일 기준(전날)입니다." in text
    assert "자료실 운영시간 미확인" in text
    assert "반납 예정: 12월 30일" in text  # 12/16 + 14일


def test_planset_same_input_same_output():
    ps = _planset()
    assert format_planset(ps, WORKS, LIBS) == format_planset(ps, WORKS, LIBS)
    assert summarize_for_memo(ps.plans[0], WORKS, LIBS, DAY) == summarize_for_memo(ps.plans[0], WORKS, LIBS, DAY)


def test_no_plan_message_and_missing_list():
    ps = PlanSet(
        request=_request(),
        plans=[],
        missing=[MissingBook(work_id="w-4", cause="not_held")],
    )
    text = format_planset(ps, WORKS, LIBS)
    assert "조건에 맞는 방문 안을 찾지 못했습니다" in text
    assert "범위 안 도서관에 소장 없음" in text
    assert "데이터 기준일 미확인" in text


def test_missing_without_reason_fallback_and_no_data_date():
    ps = PlanSet(request=_request(), plans=[_plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1"])],
                                                  missing=["w-4"])])
    text = format_planset(ps, WORKS, LIBS)
    assert "이 안에서 들르는 도서관에서는 빌릴 수 없음" in text
    assert "데이터 기준일 미확인" in text


def test_disambiguation_format():
    text = format_disambiguation([
        Disambiguation(query="어린 왕자", options=[WORKS["w-2"], WORKS["w-3"]]),
    ])
    assert "1. 어린 왕자" in text and "2. 데미안" in text
    assert "출판사 미상" in text
    assert format_disambiguation([]) == "동명 책이 없습니다."


def _long_plan(n: int) -> tuple[Plan, dict[str, Work]]:
    works = {}
    ids = []
    for i in range(n):
        wid = f"w-long{i}"
        works[wid] = _work(wid, "가" * 60 + str(i), "작가")
        ids.append(wid)
    plan = _plan("A", [_visit("sn-pg", "판교도서관", "10:20", ids[:4]),
                       _visit("sn-jg", "정자도서관", "11:05", ids[4:])])
    return plan, works


def test_memo_within_200_chars_with_long_titles():
    plan, works = _long_plan(8)
    text = summarize_for_memo(plan, works, LIBS, DAY)
    assert len(text) <= 200
    assert "12/16(수)" in text
    assert "반납 12/30" in text
    assert "판교도서관" in text


def test_memo_shortens_titles_before_folding():
    plan, works = _long_plan(8)
    text = summarize_for_memo(plan, works, LIBS, DAY)
    # 8권 제목 60자는 축약만으로 200자 안에 들어간다 → 접기 없이 축약
    assert "…" in text
    assert "외 " not in text


def test_memo_long_library_names_stay_within_limit():
    works = {}
    ids = []
    for i in range(8):
        wid = f"w-f{i}"
        works[wid] = _work(wid, "나" * 60 + str(i), "작가")
        ids.append(wid)
    long_libs = {
        f"sn-x{k}": Library(id=f"sn-x{k}", std_name="가" * 40 + str(k), std_type="공공도서관",
                            region="성남시", lat=37.39, lng=127.11, loan_days=14)
        for k in range(3)
    }
    plan = _plan("A", [
        _visit("sn-x0", "가" * 40 + "0", "10:20", ids[:3]),
        _visit("sn-x1", "가" * 40 + "1", "11:05", ids[3:6]),
        _visit("sn-x2", "가" * 40 + "2", "11:50", ids[6:]),
    ])
    text = summarize_for_memo(plan, works, long_libs, DAY)
    assert len(text) <= 200
    assert "총 8권" in text
    assert "…" in text


def test_memo_short_plan_keeps_all_titles():
    plan = _plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1", "w-2"])])
    text = summarize_for_memo(plan, WORKS, LIBS, DAY)
    assert "구름빵" in text and "어린 왕자" in text
    assert "외 " not in text
    assert len(text) <= 200


def test_memo_empty_plan():
    text = summarize_for_memo(_plan("A", []), WORKS, LIBS, DAY)
    assert "빌릴 수 있는 안이 없습니다" in text
    assert len(text) <= 200


def test_memo_unknown_loan_days_marked():
    plan = _plan("A", [_visit("sn-ss", "서현도서관", "10:20", ["w-1"])])
    text = summarize_for_memo(plan, WORKS, LIBS, DAY)
    assert "반납 미확인" in text


def test_calendar_events_visit_and_return():
    plan = _plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1"]),
                       _visit("sn-ss", "서현도서관", "11:00", ["w-2"])])
    events = calendar_events(plan, LIBS, DAY)
    assert events[0] == {
        "title": "도서관 방문: 판교도서관",
        "date": "2026-12-16",
        "time": "10:20",
        "note": "빌릴 책 1권 · 도보 12분",
    }
    assert events[1]["title"] == "반납 예정: 판교도서관"
    assert events[1]["date"] == "2026-12-30"
    assert events[1]["time"] == ""
    # 서현도서관은 loan_days가 없어 반납 일정을 만들지 않는다
    assert len(events) == 3

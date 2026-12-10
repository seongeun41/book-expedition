"""format.py 테스트 (T19). PlanSet을 직접 만들어 쓴다 (목업 id `sn-pg` 등)."""
from datetime import date as Date, timedelta

from bookexp.format import (
    calendar_events,
    format_disambiguation,
    format_planset,
    reason_display,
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
    assert text.startswith("12월 16일 (수) 10:00 · 판교아지트 출발 · 반경 3km\n")
    assert "A안 · 가장 많이 빌리기 — 3권 · 이동 30분" in text  # 안마다 첫 줄에 핵심 숫자
    assert "B안 · 한 곳만 들르기 — 1권 · 이동 12분" in text
    assert text.index("A안") < text.index("B안")
    # 구간은 이어진다: 첫 곳은 출발지에서, 다음 곳은 앞 도서관에서
    assert "1. 판교도서관 · 10:20 도착 (판교아지트에서 도보 12분)\n   - 구름빵 · 어린 왕자" in text
    assert "2. 정자도서관 · 11:05 도착 (판교도서관에서 대중교통 18분)" in text
    assert "도서관마다 20분 머문 뒤 다음 곳으로 출발하는 것으로 계산했습니다." in text
    assert "도보·대중교통 시간은 직선거리 기반 추정입니다." in text
    assert "카카오모빌리티" not in text
    assert "반납 예정 12월 30일" in text  # 12/16 + 14일, 두 곳 같으면 한 번
    assert "이 안에서 빠지는 책" not in text  # B안이 빠뜨리는 책은 모든 안 공통(아래 한 번)뿐
    assert text.count("미움받을 용기 — 휴관·휴실 도서관에만 있음 (판교도서관)") == 1  # 모든 안 공통은 한 번만
    assert "이날 뺀 도서관" in text
    assert "- 서현도서관 — 정기 휴관 (첫째·셋째 금) (근거: https://example.invalid/notice/1)" in text
    assert "반경을 5km로 넓히면 2권을 더 빌릴 수 있습니다 (정자도서관)." in text
    assert "대출 가능 여부는 12월 15일 기준(전날)입니다." in text
    assert "※ 자료실 운영시간 미확인" in text
    for noisy in ("###", "**", "근거\n", "빌릴 책:"):  # 마크다운 기호·중복 섹션 없음
        assert noisy not in text


def test_reason_display_what_when_source():
    assert reason_display("정기 휴관: 셋째 주 금요일 휴관") == "정기 휴관 · 셋째 주 금요일 · 표준데이터"
    assert reason_display("정기 휴관: 법정공휴일 휴관(성탄절)") == "정기 휴관 · 법정공휴일(성탄절) · 표준데이터"
    assert (reason_display("매주 금요일 자료실 휴실(경기데이터드림 자료실 휴관일)")
            == "자료실 휴실 · 매주 금요일 · 경기데이터드림")
    assert reason_display("자료실 공휴일 휴실(경기데이터드림 자료실 휴관일)") == "자료실 휴실 · 공휴일 · 경기데이터드림"
    assert reason_display("매주 월요일 자료실 휴실(자료실 휴관일 안내)") == "자료실 휴실 · 매주 월요일"
    assert reason_display("자료실 휴실(공지)") == "자료실 휴실(공지)"  # 모르는 형식은 그대로
    assert reason_display("정기 휴관: 셋째 주 금요일 휴관; 자료실 휴실(공지)") == (
        "정기 휴관 · 셋째 주 금요일 · 표준데이터 / 자료실 휴실(공지)")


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
    assert "- 미움받을 용기 — 반경 안 도서관에 없음" in text
    assert "데이터 기준일 미확인" in text


def test_missing_without_reason_fallback_and_no_data_date():
    ps = PlanSet(request=_request(), plans=[_plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1"])],
                                                  missing=["w-4"])])
    text = format_planset(ps, WORKS, LIBS)
    assert "반납 예정 12월 30일 · 이 안에서 빠지는 책: 미움받을 용기" in text  # 한 줄 (마크다운에서도 안 합쳐짐)
    assert "데이터 기준일 미확인" in text


def test_disambiguation_format():
    text = format_disambiguation([
        Disambiguation(query="어린 왕자", options=[WORKS["w-2"], WORKS["w-3"]]),
    ])
    assert "1. 어린 왕자 — 생텍쥐페리 · 출판사B · 2015" in text
    assert "2. 데미안 — 헤르만 헤세\n" in text + "\n"  # 모르는 칸은 '미상'으로 채우지 않고 뺀다
    assert "미상" not in text
    assert text.startswith("'어린 왕자'는 같은 제목의 책이 여러 권입니다.")
    assert format_disambiguation([Disambiguation(query="안녕", options=[WORKS["w-1"]])]).startswith("'안녕'은 ")
    assert format_disambiguation([Disambiguation(query="Momo", options=[WORKS["w-1"]])]).startswith("'Momo'은(는) ")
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


def test_car_leg_from_kakao_is_labelled_and_stay_matches_solver():
    from bookexp import format as fmt
    from bookexp import solver

    assert fmt.STAY_MIN == solver.STAY_MIN
    car = _visit("sn-pg", "판교도서관", "10:20", ["w-1"], mode="car", leg=9).model_copy(update={"leg_source": "kakao"})
    ps = PlanSet(request=_request(), plans=[_plan("A", [car])])
    text = format_planset(ps, WORKS, LIBS)
    assert "(판교아지트에서 자동차 9분)" in text
    assert "자동차 시간은 카카오모빌리티 길찾기(출발 시각 기준 예상 교통) 결과입니다." in text
    assert "직선거리 기반 추정" not in text and "머문 뒤" not in text  # 한 곳만이면 머무는 시간 각주 없음


# ── R5·R11 ───────────────────────────────────────────────────────────


def test_return_date_on_closed_day_is_marked():
    lib = LIBS["sn-pg"].model_copy(update={"regular_rule": "1월1일"})
    libs = {**LIBS, "sn-pg": lib}
    ps = PlanSet(request=_request().model_copy(update={"date": Date(2026, 12, 18)}),
                 plans=[_plan("A", [_visit("sn-pg", "판교도서관", "10:20", ["w-1"])])])
    text = format_planset(ps, WORKS, libs)
    assert "반납 예정 1월 1일 (휴관일 — 실제 반납일은 도서관에서 확인)" in text  # 12/18 + 14일 = 신정
    memo = summarize_for_memo(ps.plans[0], WORKS, libs, Date(2026, 12, 18))
    assert "반납 1/1(휴관)" in memo and len(memo) <= 200
    ev = calendar_events(ps.plans[0], libs, Date(2026, 12, 18))
    assert "휴관일" in ev[1]["note"]
    plain = format_planset(_planset(), WORKS, LIBS)
    assert "반납 예정 12월 30일\n" in plain or "반납 예정 12월 30일 ·" in plain  # 12/30은 표시 없음


def test_wait_for_opening_is_explained():
    v = _visit("sn-pg", "판교도서관", "09:00", ["w-1"]).model_copy(update={"wait_min": 108})
    text = format_planset(PlanSet(request=_request(), plans=[_plan("A", [v])]), WORKS, LIBS)
    assert "1. 판교도서관 · 09:00부터 이용 (07:12 도착 · 판교아지트에서 도보 12분)" in text


def test_closed_libraries_without_your_books_are_folded():
    ps = _planset().model_copy(update={"excluded": [
        Excluded(library_id="sn-ss", library_name="서현도서관", reason="정기 휴관: 셋째 주 금요일 휴관", works_held=["w-3"]),
        Excluded(library_id="sn-jg", library_name="정자도서관", reason="매주 금요일 자료실 휴실(경기데이터드림 자료실 휴관일)"),
        Excluded(library_id="sn-x", library_name="구미도서관", reason="정기 휴관: 셋째 주 금요일 휴관"),
    ]})
    text = format_planset(ps, WORKS, LIBS)
    assert "- 서현도서관 — 정기 휴관 · 셋째 주 금요일 · 표준데이터" in text
    assert "- 그 밖에 이날 쉬는 곳 2곳: 정자도서관, 구미도서관" in text  # 가까운 순(솔버 순서) 그대로


def test_visit_has_homepage_link_for_checking_now():
    """대출 가능 여부는 전날 기준이라, 들르는 도서관마다 홈페이지 링크를 붙인다 (수집하지 않고 링크만)."""
    libs = {**LIBS,
            "sn-pg": LIBS["sn-pg"].model_copy(update={"homepage": "https://www.snlib.go.kr/pg"}),
            "sn-jg": LIBS["sn-jg"].model_copy(update={"homepage": "lib.example.go.kr/jg"})}
    text = format_planset(_planset(), WORKS, libs)
    assert "   - 구름빵 · 어린 왕자\n   - 지금 대출 가능 확인: https://www.snlib.go.kr/pg\n" in text
    assert "   - 지금 대출 가능 확인: http://lib.example.go.kr/jg\n" in text  # scheme 없으면 http://
    assert "방문 전에 위 링크(도서관 홈페이지)에서 책 제목으로 지금 상태를 확인하세요." in text
    assert "지금 대출 가능 확인" not in format_planset(_planset(), WORKS, LIBS)  # 홈페이지 없으면 줄도 없음


def test_future_date_says_shelf_state_unknown():
    ps = _planset().model_copy(update={"data_as_of": DAY - timedelta(days=3)})
    text = format_planset(ps, WORKS, LIBS)
    assert "미리 짜는 계획입니다" in text.splitlines()[2]


def test_today_has_no_future_notice():
    ps = _planset().model_copy(update={"data_as_of": DAY - timedelta(days=1)})
    assert "미리 짜는 계획" not in format_planset(ps, WORKS, LIBS)


def test_no_plan_does_not_point_to_links_above():
    ps = PlanSet(request=_request(), data_as_of=DAY - timedelta(days=1),
                 no_plan_reasons=["반경 3km 안에 경기도 공공도서관이 없습니다."])
    text = format_planset(ps, WORKS, LIBS)
    assert "위 링크" not in text and "도서관 홈페이지에서" in text

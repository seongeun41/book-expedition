"""T06: 책 해석기 (books.py, D15 '책 해석 규칙') — 목업 기준."""
import pytest

from bookexp.books import ResolveResult, norm_author, norm_title, resolve_books
from bookexp.d4l import D4LError, FixtureD4LClient, FixtureMissing
from bookexp.models import BookQuery, Work


def isbn(suffix: str) -> str:
    return "97900000000" + suffix


def q(title, **kw):
    return BookQuery(title=title, **kw)


def resolve(*queries):
    client = FixtureD4LClient()
    return resolve_books(client, list(queries)), client


class StubClient:
    """srchBooks 응답을 직접 주는 가짜 클라이언트."""

    def __init__(self, docs):
        self.docs = docs
        self.requests = []

    def get(self, endpoint, params):
        self.requests.append((endpoint, dict(params)))
        return {"response": {"numFound": len(self.docs), "docs": [{"doc": d} for d in self.docs]}}


# ── 정규화 ──────────────────────────────────────────────────────────


def test_norm_title():
    assert norm_title("어린 왕자") == "어린왕자"
    assert norm_title("어린 왕자 (양장본)") == "어린왕자"
    assert norm_title("아몬드 : 손원평 장편소설") == "아몬드"
    assert norm_title("모모 - 시간을 훔친 도둑") == "모모"
    assert norm_title("ＡＢＣ  [개정판]") == "abc"
    assert norm_title("불편한 편의점 2") == "불편한편의점2"


def test_norm_author():
    assert norm_author("앙투안 드 생텍쥐페리 지음 ; 황현산 옮김") == "앙투안드생텍쥐페리"
    assert norm_author("백희나 글·그림") == "백희나"
    assert norm_author("생텍쥐페리 지음") == "생텍쥐페리"
    assert norm_author("지은이: 손원평, 그림: 누군가") == "손원평"
    assert norm_author(None) == ""


# ── 해석 ────────────────────────────────────────────────────────────


def test_single_group_gureumbbang():
    r, client = resolve(q("구름빵"))
    assert isinstance(r, ResolveResult)
    assert r.disambiguation == [] and r.unresolved == []
    (w,) = r.works
    assert (w.title_norm, w.author_norm) == ("구름빵", "백희나")
    assert w.work_id == Work.make_id("구름빵", "백희나")
    assert w.isbns == [isbn("11"), isbn("12")]  # 대출 수 내림
    assert w.display.title == "구름빵" and w.display.cover is None
    assert client.requests == [("srchBooks", "title=구름빵")]


def test_little_prince_translations_merged_and_vol_excluded():
    r, _ = resolve(q("어린 왕자"))
    assert r.disambiguation == [] and r.unresolved == []
    (w,) = r.works
    # 생텍쥐페리 그룹이 앙투안드생텍쥐페리에 접미로 합쳐지고(023), 권차(026)는 빠진다. 상위 3개.
    assert w.author_norm == "앙투안드생텍쥐페리"
    assert w.isbns == [isbn("21"), isbn("22"), isbn("23")]
    assert isbn("26") not in w.isbns
    assert w.display.author.startswith("앙투안 드 생텍쥐페리")


def test_author_given_filters_results_not_api():
    r, client = resolve(q("어린 왕자", author="생떽쥐베리"), q("모모", author="미하엘 엔데"))
    assert r.disambiguation == [] and r.unresolved == []
    prince, momo = r.works
    assert (prince.author_norm, prince.isbns) == ("생떽쥐베리", [isbn("25")])
    assert (momo.author_norm, momo.isbns) == ("미하엘엔데", [isbn("61")])
    # 저자는 API에 보내지 않는다 (목업 키가 title= 뿐)
    assert client.requests == [("srchBooks", "title=어린 왕자"), ("srchBooks", "title=모모")]


def test_author_suffix_matches_merged_group():
    r, _ = resolve(q("어린 왕자", author="생텍쥐페리"))
    (w,) = r.works
    assert w.author_norm == "앙투안드생텍쥐페리" and w.isbns[0] == isbn("21")


def test_author_with_no_match_is_unresolved():
    r, _ = resolve(q("구름빵", author="없는작가"))
    assert r.works == [] and r.unresolved == ["구름빵"]


def test_same_title_different_books_momo_disambiguation():
    r, _ = resolve(q("모모"))
    assert r.works == [] and r.unresolved == []
    (d,) = r.disambiguation
    assert d.query == "모모"
    assert [o.author_norm for o in d.options] == ["미하엘엔데", "이모모"]  # 대출 수 내림
    assert [o.isbns for o in d.options] == [[isbn("61")], [isbn("62")]]


def test_title_mismatch_excluded_convenience_store():
    r, _ = resolve(q("불편한 편의점"))
    (w,) = r.works
    assert w.isbns == [isbn("51")]  # '불편한 편의점 2'(053)는 제목이 달라 빠진다


def test_request_order_kept_and_duplicates_dropped():
    r, _ = resolve(q("아몬드"), q("모모"), q("구름빵"), q("긴긴밤"), q("아몬드"))
    assert [w.title_norm for w in r.works] == ["아몬드", "구름빵", "긴긴밤"]
    assert [d.query for d in r.disambiguation] == ["모모"]


def test_exact_policy_keeps_only_given_isbn():
    r, _ = resolve(q("어린 왕자", isbn=isbn("24"), edition_policy="exact"))
    (w,) = r.works
    assert w.isbns == [isbn("24")] and w.author_norm == "앙투안드생텍쥐페리"


def test_same_input_same_output():
    queries = [q("어린 왕자"), q("모모"), q("구름빵"), q("불편한 편의점")]
    a, _ = resolve(*queries)
    b, _ = resolve(*queries)
    assert a == b


def test_doc_order_does_not_matter():
    docs = [
        {"bookname": "책", "authors": "가나 지음", "isbn13": "9790000000901", "loan_count": "100"},
        {"bookname": "책", "authors": "다라 지음", "isbn13": "9790000000902", "loan_count": "100"},
        {"bookname": "책", "authors": "가나 지음", "isbn13": "9790000000903", "loan_count": "100"},
    ]
    a = resolve_books(StubClient(docs), [q("책")])
    b = resolve_books(StubClient(list(reversed(docs))), [q("책")])
    assert a == b
    (d,) = a.disambiguation  # 200 vs 100 → 3배 미만이라 선택지
    assert [o.isbns for o in d.options] == [["9790000000901", "9790000000903"], ["9790000000902"]]


def test_lenient_parsing_and_dominance():
    docs = [
        {"bookname": "책", "authors": "가나", "isbn13": "979-0000000-91-1", "loan_count": "1,200"},
        {"bookname": "책", "isbn13": "9790000000912", "loan_count": 400},  # 저자 없음
        {"bookname": "책", "authors": "가나", "loan_count": "5"},  # ISBN 없음 → 무시
        {"bookname": "책 세트", "authors": "가나", "isbn13": "9790000000913"},  # 제목 불일치
    ]
    r = resolve_books(StubClient(docs), [q("책")])
    (w,) = r.works  # 1200 >= 3 × 400 → 자동 선택
    assert w.author_norm == "가나" and w.isbns == ["9790000000911"]
    assert w.display.publisher == "" and w.display.year == ""


def test_no_match_unresolved():
    r = resolve_books(StubClient([{"bookname": "다른 책", "authors": "가나", "isbn13": "1"}]), [q("책")])
    assert r == ResolveResult(works=[], disambiguation=[], unresolved=["책"])


def test_errors_are_not_swallowed():
    class ErrClient:
        def get(self, endpoint, params):
            return {"response": {"error": "API 활성화 상태가아닙니다."}}

    with pytest.raises(D4LError):
        resolve_books(ErrClient(), [q("구름빵")])
    with pytest.raises(FixtureMissing):
        resolve_books(FixtureD4LClient(), [q("목업에 없는 책")])

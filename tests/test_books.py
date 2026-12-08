"""T06: 책 해석기 (books.py, D15 '책 해석 규칙') — 목업 기준 + T06′ 실제 응답 모양."""
import pytest

from bookexp.books import (
    AuthorName,
    ResolveResult,
    norm_author,
    norm_full_title,
    norm_title,
    parse_docs,
    resolve_books,
    same_author,
)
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
    # 저자는 API에 보내지 않는다 (목업 키가 title= 뿐). 병렬 호출(R7)이라 순서가 아니라 집합으로 본다.
    assert sorted(client.requests) == sorted([("srchBooks", "title=어린 왕자"), ("srchBooks", "title=모모")])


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


# ── T06′: 실제 응답 모양 (2026-12-01 srchBooks 하루 캐시에서 옮긴 문서) ──────────


def real(bookname, authors, publisher, year, isbn13, loans, vol="", add="", cls_no="", cls_nm="null > null > null"):
    """실제 srchBooks `doc`과 같은 필드·문자열 값."""
    return {
        "bookname": bookname, "authors": authors, "publisher": publisher, "publication_year": year,
        "isbn13": isbn13, "addition_symbol": add, "vol": vol, "class_no": cls_no, "class_nm": cls_nm,
        "bookImageURL": "", "bookDtlUrl": "https://data4library.kr/bookV?seq=0", "loan_count": str(loans),
    }


NOVEL_KR = ("813.7", "문학 > 한국문학 > 소설")
NOVEL_FR = ("863", "문학 > 프랑스문학 > 소설")
FILM = ("688.6", "예술 > 연극 > 영화")

GUREUM_BOOK = real("구름빵", "글·그림: 백희나;빛그림: 김향수", "한솔교육", "2006", "9788953527058", 86870, add="74800",
                   cls_no="813.6", cls_nm="문학 > 한국문학 > 소설")
GUREUM_REISSUE = real("구름빵", "백희나 (지은이)", "한솔수북", "2004", "9791170283836", 33629,
                      cls_no="813.8", cls_nm="문학 > 한국문학 > 소설")
GUREUM_ADAPT = real("구름빵  ", "원작: 백희나,구성: 호박별", "한솔교육", "2011", "9788953575943", 4034, add="64800",
                    cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1])
GUREUM_BIGBOOK = real("[빅북] 구름빵", "백희나 (지은이)", "한솔수북", "2019", "9791170282761", 1015)
GUREUM_SUB_1 = real("구름빵 : 키 크는 빵 주세요", "GIMC|DPS", "한솔수북", "2011", "9788953581166", 52382, add="74800",
                    cls_no="813.8", cls_nm="문학 > 한국문학 > 소설")
GUREUM_SUB_2 = real("구름빵 : 엄마의 립스틱", "GIMC|DPS", "한솔수북", "2011", "9788953581180", 50901, add="74800",
                    cls_no="813.8", cls_nm="문학 > 한국문학 > 소설")
GUREUM_SUB_3 = real("구름빵 :욕심 바구니  ", "글·그림: GIMC,김향수", "한솔교육", "2012", "9788953584051", 46858,
                    add="74800", cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1])
GUREUM_DVD = real("구름빵", "GIMC ANIMATION 제작", "비디오여행", "2011-12-16", "8809317083650", 52)
GUREUM_DVD_VOL = real("구름빵", "GIMC ANIMATION 제작", "플래니스", "2012-04-27", "8809317083568", 280, vol="16",
                      cls_no=FILM[0], cls_nm=FILM[1])
GUREUM_LIMITED = real("구름빵 (책 + 인형) : 한정판", "한솔수북 편집부 (지은이)", "한솔수북", "2009", "9788953559981", 117,
                      cls_nm="")
GUREUM_KIT = real("구름빵 홍비 인형 꾸러미 (구름빵 홍비 인형 1종 + 구름빵 애니메이션 그림책 : 엄마의 립스틱)",
                  "한솔수북 편집부 (지은이)", "한솔수북", "2011", "9788953575127", 2828, cls_nm="")


def test_norm_full_title_keeps_subtitle():
    assert norm_full_title("구름빵 : 키 크는 빵 주세요") == "구름빵키크는빵주세요"
    assert norm_full_title("구름빵  ") == norm_full_title("[빅북] 구름빵") == "구름빵"  # 괄호는 벗긴다
    assert norm_full_title("아몬드 :손원평 장편소설  ") == "아몬드손원평장편소설"
    assert norm_title("구름빵 : 키 크는 빵 주세요") == "구름빵"  # 부제를 자르는 제목 키는 그대로


def test_norm_author_pipe_separator_and_role_prefix():
    assert norm_author("GIMC|DPS") == "gimc"
    assert norm_author("백희나|이정희") == "백희나"
    assert norm_author("원작: 백희나,구성: 호박별") == "백희나"
    assert norm_author("원작·그림: 앙투안 드 생텍쥐페리 ;글: 최은영") == "앙투안드생텍쥐페리"


def test_non_book_items_flagged_from_real_fields():
    docs = {d.isbn13: d for d in parse_docs({"response": {"docs": [{"doc": d} for d in (
        GUREUM_BOOK, GUREUM_BIGBOOK, GUREUM_DVD, GUREUM_DVD_VOL, GUREUM_LIMITED, GUREUM_KIT,
        real("불편한 편의점 (양장 렌티큘러 한정판)", "김호연 (지은이)", "나무옆의자", "2024", "9791161572055", 897),
    )]}})}
    non_book = sorted(i for i, d in docs.items() if d.non_book)
    # DVD 두 건은 isbn13이 880… 바코드, 한정판·꾸러미는 서명으로
    assert non_book == ["8809317083568", "8809317083650", "9788953559981", "9788953575127", "9791161572055"]
    assert not docs["9788953527058"].non_book and not docs["9791170282761"].non_book  # 빅북은 책
    assert all(d.excluded for d in docs.values() if d.non_book)


def test_only_non_book_matches_is_unresolved():
    # 제목이 정확히 같아도 DVD(권차 없음)와 한정판만 있으면 작품이 없다
    r = resolve_books(StubClient([GUREUM_DVD, GUREUM_LIMITED]), [q("구름빵")])
    assert r == ResolveResult(works=[], disambiguation=[], unresolved=["구름빵"])


def test_real_gureumbbang_resolves_to_original_work():
    docs = [GUREUM_BOOK, GUREUM_SUB_1, GUREUM_SUB_2, GUREUM_SUB_3, GUREUM_REISSUE, GUREUM_ADAPT, GUREUM_KIT,
            GUREUM_BIGBOOK, GUREUM_DVD_VOL, GUREUM_LIMITED, GUREUM_DVD]
    r = resolve_books(StubClient(docs), [q("구름빵")])
    assert r.disambiguation == [] and r.unresolved == []
    (w,) = r.works
    # 부제가 다른 GIMC 그룹(대출 합 15만)은 다른 작품이라 빠지고, DVD·한정판·꾸러미는 책이 아니라 빠진다
    assert w.author_norm == "백희나"
    assert w.isbns == ["9788953527058", "9791170283836", "9788953575943"]
    assert w.display.title == "구름빵" and w.display.year == "2006"


def test_exact_full_title_filter_is_by_group_not_document():
    # '아몬드' 요청: 부제 없는 문서는 대출 68회짜리 한 판뿐. 같은 저자 그룹의 부제 붙은 판은 같은 작품으로 남는다.
    docs = [
        real("아몬드 :손원평 장편소설  ", "지은이: 손원평", "창비", "2017", "9788936456788", 85868, add="43810",
             cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1]),
        real("아몬드 :손원평 장편소설  ", "지은이: 손원평", "다즐링", "2023", "9791198363503", 12711, add="43810",
             cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1]),
        real("아몬드 :큰글자도서  ", "지은이: 손원평", "창비", "2018", "9788936475109", 3302, add="03810",
             cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1]),
        real("아몬드", "손원평 지음", "미디어창비", "", "9788963475642", 68, add="03810"),
        real("아몬드 초콜릿 왈츠 :모리 에토 소설집  ", "지은이: 모리 에토 ;옮긴이: 고향옥", "비룡소", "2012",
             "9788949123172", 1574, add="03830"),
    ]
    (w,) = resolve_books(StubClient(docs), [q("아몬드")]).works
    assert w.author_norm == "손원평"
    assert w.isbns == ["9788936456788", "9791198363503", "9788936475109"]


def test_author_name_subtitle_counts_as_same_title():
    # 소설의 '저자명 + 장편소설' 부제는 다른 작품 표시가 아니다. 부제 없는 다른 저자의 동명 책이 원작을 밀어내지 않게 한다.
    novel = real("불편한 편의점 :김호연 장편소설  ", "지은이: 김호연", "나무옆의자", "2021", "9791161571188", 241692,
                 add="03810", cls_no=NOVEL_KR[0], cls_nm=NOVEL_KR[1])
    other = real("불편한 편의점", "홍길동 지음", "가상", "2020", "9790000000992", 500)
    (w,) = resolve_books(StubClient([novel, other]), [q("불편한 편의점")]).works  # 두 그룹 다 남고 3배 규칙
    assert w.author_norm == "김호연" and w.isbns == ["9791161571188"]
    # 저자명이 없는 부제는 여전히 다른 작품: 'GIMC' 그룹은 '구름빵' 요청에서 빠진다
    (w2,) = resolve_books(StubClient([GUREUM_SUB_1, GUREUM_SUB_3, GUREUM_REISSUE]), [q("구름빵")]).works
    assert w2.author_norm == "백희나"


def test_exact_full_title_in_request_selects_subtitled_work():
    docs = [GUREUM_BOOK, GUREUM_SUB_1, GUREUM_SUB_2, GUREUM_REISSUE]
    (w,) = resolve_books(StubClient(docs), [q("구름빵 : 키 크는 빵 주세요")]).works
    assert w.author_norm == "gimc" and w.isbns == ["9788953581166", "9788953581180"]


def test_no_exact_full_title_keeps_all_groups():
    # 부제까지 같은 문서가 하나도 없으면 거르지 않는다 → 기존 3배 규칙대로 선택지
    docs = [GUREUM_SUB_1, GUREUM_SUB_3, real("구름빵 : 다른 이야기", "홍길동 지음", "가상", "2020", "9790000000991", 90000)]
    (d,) = resolve_books(StubClient(docs), [q("구름빵")]).disambiguation
    assert [o.author_norm for o in d.options] == ["gimc", "홍길동"]  # 99240 vs 90000


def test_author_given_wins_over_exact_title():
    r = resolve_books(StubClient([GUREUM_BOOK, GUREUM_SUB_1, GUREUM_SUB_3]), [q("구름빵", author="GIMC")])
    (w,) = r.works
    assert w.author_norm == "gimc" and w.isbns == ["9788953581166", "9788953584051"]


@pytest.mark.parametrize(
    "a, b, same",
    [
        ("앙투안 드 생텍쥐페리 지음 ;황현산 옮김", "앙투안 마리 로제 드 생택쥐페리 지음;김화영 옮김", True),  # 가운데 이름 + 텍/택
        ("앙투안 드 생텍쥐페리 지음 ;황현산 옮김", "지은이: 앙투안 마리 로제 드 생텍쥐페리 ;옮긴이: 공나리", True),
        ("생텍쥐페리 글 그림;박성창 옮김", "앙투안 마리 로제 드 생택쥐페리 지음;김화영 옮김", True),  # 성만 + 한 글자 차이
        ("원작: 앙투안 드 생텍쥐페리 ;그림: 김혜연", "생텍쥐페리 원저 ;강혜영 그림", True),  # 그림책 각색판
        ("생텍쥐페리 지음", "생떽쥐베리 글", False),  # 두 글자 차이
        ("A. G. 로엠메르스 지음 ;김경집 옮김", "생텍쥐페리 지음", False),
        ("마크 트웨인 지음", "샤니아 트웨인 지음", False),  # 성이 같아도 이름 첫 토큰이 다르면 다른 사람
        ("김호연 지음", "김호영 지음", False),  # 3글자 한국 이름은 한 글자 차이를 합치지 않는다
        ("미하엘 엔데 지음", "엔데 글", True),  # 기존 접미 규칙
    ],
)
def test_same_author_variants(a, b, same):
    assert same_author(AuthorName.parse(a), AuthorName.parse(b)) is same
    assert same_author(AuthorName.parse(b), AuthorName.parse(a)) is same


def test_real_little_prince_variants_merge_into_one_work():
    docs = [
        real("어린 왕자 ", "생텍쥐페리 지음;김숙 그림", "가나출판사", "2003", "9788957361955", 53797, vol="2", add="74860",
             cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
        real("어린 왕자  ", "원작: 앙투안 드 생텍쥐페리 ;그림: 김혜연", "은하수미디어", "2018", "9788965793465", 20636,
             add="74800", cls_no="808.3", cls_nm="문학 > 문학 > 전집, 총서"),
        real("어린 왕자", "생텍쥐페리 글 그림;박성창 옮김", "비룡소", "2005", "9788949140865", 19921, add="73860",
             cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
        real("어린 왕자  ", "앙투안 드 생텍쥐페리 지음 ;황현산 옮김", "열린책들", "2015", "9788932917245", 18285,
             add="03860", cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
        real("어린 왕자", "앙투안 마리 로제 드 생택쥐페리 지음;김화영 옮김", "문학동네", "2007", "9788954603096", 7712,
             add="04860", cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
        real("어린왕자 :두 번째 이야기  ", "A. G. 로엠메르스 지음 ;김경집 옮김", "넥서스", "2011", "9788957979105", 5529,
             add="13890", cls_no="873", cls_nm="문학 > 스페인문학 > 소설"),
        real("어린 왕자  ", "지은이: 앙투안 마리 로제 드 생텍쥐페리 ;옮긴이: 공나리", "솔", "2015", "9791186634684", 4542,
             add="03860", cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
        real("어린왕자 - 한국어 더빙 수록", "마크 오스본 감독, 제프 브리지스 외 목소리", "비디오여행", "2016-05-25",
             "8809270746791", 3722, cls_no=FILM[0], cls_nm=FILM[1]),
    ]
    r = resolve_books(StubClient(docs), [q("어린 왕자")])
    assert r.disambiguation == [] and r.unresolved == []
    (w,) = r.works
    # 텍/택·가운데 이름·성만 쓴 표기·그림책 각색판이 한 작품. DVD·속편(다른 저자)은 빠진다.
    # vol=2는 그룹에 권차가 하나뿐이라 총서 번호로 보고 남긴다 (여러 권짜리일 때만 1권만 남김).
    assert w.isbns == ["9788957361955", "9788965793465", "9788949140865"]
    assert w.display.title.strip() == "어린 왕자"  # 표시는 요청과 같은 제목의 판
    assert w.author_norm == "앙투안마리로제드생택쥐페리"  # 그룹을 세운 이름 = 가장 긴 이름(동률이면 사전순)
    # 저자 표기가 한 글자 달라도 같은 그룹으로 거른다
    (w2,) = resolve_books(StubClient(docs), [q("어린 왕자", author="생택쥐페리")]).works
    assert w2 == w
    # 문서 순서가 달라도 같은 결과
    assert resolve_books(StubClient(list(reversed(docs))), [q("어린 왕자")]) == r


def test_dominance_rule_still_applies_after_new_filters():
    # 부제까지 같은 제목을 가진 서로 다른 저자 그룹이 남으면 기존 3배 규칙: 3배 미만이면 선택지
    docs = [
        real("어린왕자", "[written by Antoine de Saint-Exupéry];retold by Terry Nelson", "Thetext", "2006",
             "9788992228008", 3524, add="00740", cls_no="747.2", cls_nm="언어 > 영어 > 독본, 해석, 회화"),
        real("어린 왕자", "생텍쥐페리 글·그림;이효숙 옮김", "보물창고", "2006", "9788990794475", 4415, add="74860",
             cls_no=NOVEL_FR[0], cls_nm=NOVEL_FR[1]),
    ]
    (d,) = resolve_books(StubClient(docs), [q("어린 왕자")]).disambiguation
    assert [o.isbns for o in d.options] == [["9788990794475"], ["9788992228008"]]
    docs.append(real("어린 왕자  ", "앙투안 드 생텍쥐페리 지음 ;황현산 옮김", "열린책들", "2015", "9788932917245", 18285))
    (w,) = resolve_books(StubClient(docs), [q("어린 왕자")]).works  # 22700 >= 3 × 3524 → 자동 선택
    assert w.isbns == ["9788932917245", "9788990794475"]


def test_multi_volume_keeps_first_volume_only():
    from bookexp.books import _first_volume, parse_docs  # noqa: F401

    docs = [
        real("고양이", "베르나르 베르베르 지음 ;전미연 옮김", "열린책들", "2018", "9788932919126", 9000, vol="1"),
        real("고양이", "베르나르 베르베르 지음 ;전미연 옮김", "열린책들", "2018", "9788932919133", 8000, vol="2"),
    ]
    (w,) = resolve_books(StubClient(docs), [q("고양이")]).works
    assert w.isbns == ["9788932919126"]  # 1권만

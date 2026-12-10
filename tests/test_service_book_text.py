"""'제목 / 저자' 글자를 제목과 저자로 나눈다 (빌더 도구 카드가 books를 글자만 통과시킴, 2026-12-11)."""
from bookexp.service import book_from_text


def test_title_author_text_is_split():
    assert book_from_text("안녕 / 박은정") == {"title": "안녕", "author": "박은정"}


def test_plain_title_stays_title():
    assert book_from_text("어린 왕자") == {"title": "어린 왕자"}


def test_slash_without_spaces_is_part_of_title():
    assert book_from_text("A/B") == {"title": "A/B"}


def test_dict_passes_through():
    d = {"title": "안녕", "author": "박은정"}
    assert book_from_text(d) is d


def test_missing_date_means_today():
    from datetime import datetime

    from bookexp.models import KST, normalize_request
    now = datetime(2026, 12, 11, 14, 3, tzinfo=KST)
    req = normalize_request({"books": [{"title": "구름빵"}],
                             "origin": {"source": "preset", "label": "판교아지트", "lat": 37.39, "lng": 127.11}}, now)
    assert str(req.date) == "2026-12-11" and req.depart_at == "14:10"

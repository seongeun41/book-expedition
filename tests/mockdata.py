"""솔버·판정 테스트용 목업 데이터 (books.py·holdings.py 없이 픽스처에서 직접 만든다)."""
import json
from datetime import date, datetime

from bookexp.config import FIXTURES
from bookexp.models import KST, Availability, Library, Work, WorkDisplay, normalize_request
from bookexp.router import haversine_km

AS_OF = date(2026, 12, 15)


def load_json(rel: str):
    return json.loads((FIXTURES / rel).read_text(encoding="utf-8"))


def libraries() -> list[Library]:
    return [Library.model_validate(r) for r in load_json("library_master.mock.json")]


def origin(label: str = "판교아지트") -> dict:
    o = load_json("origins.mock.json")["origins"][label]
    return {"source": "preset", "label": label, "lat": o["lat"], "lng": o["lng"]}


BOOKS = [
    ("구름빵", "백희나", ["9790000000011", "9790000000012"]),
    ("어린 왕자", "앙투안드생텍쥐페리", ["9790000000021", "9790000000022", "9790000000023"]),
    ("아몬드", "손원평", ["9790000000031"]),
    ("긴긴밤", "루리", ["9790000000041"]),
    ("불편한 편의점", "김호연", ["9790000000051"]),
]


def works(titles: list[str] | None = None) -> list[Work]:
    out = []
    for title, author, isbns in BOOKS:
        if titles is not None and title not in titles:
            continue
        tn = title.replace(" ", "")
        out.append(Work(work_id=Work.make_id(tn, author), title_norm=tn, author_norm=author, isbns=isbns,
                        display=WorkDisplay(title=title, author=author)))
    if titles is not None:
        out.sort(key=lambda w: titles.index(w.display.title))
    return out


def work_id(title: str) -> str:
    return next(w.work_id for w in works() if w.display.title == title)


def availability_fn(origin_ll: tuple[float, float]):
    """holdings.lookup_holdings 흉내: bookExist 목업에서 반경 안 도서관의 (도서관, ISBN) 쌍."""
    libs = {lb.id: lb for lb in libraries()}
    entries = load_json("d4l/bookExist.json")["entries"]

    def fn(radius_km: float) -> list[Availability]:
        out = []
        for key, resp in entries.items():
            params = dict(p.split("=", 1) for p in key.split("&"))
            lib_id = params["libCode"].removeprefix("MOCK_")
            lb = libs[lib_id]
            if haversine_km(origin_ll, (lb.lat, lb.lng)) > radius_km:
                continue
            res = resp["response"]["result"]
            out.append(Availability(library_id=lib_id, isbn=params["isbn13"], has_book=res["hasBook"] == "Y",
                                    loan_available=res["loanAvailable"] == "Y", as_of=AS_OF))
        return sorted(out, key=lambda a: (a.library_id, a.isbn))

    return fn


def request(day: str, label: str = "판교아지트", titles: list[str] | None = None, **kw):
    raw = {"books": [{"title": t} for t in (titles or [b[0] for b in BOOKS])], "origin": origin(label),
           "date": day, "depart_at": kw.pop("depart_at", "10:00"), **kw}
    return normalize_request(raw, datetime(2026, 12, 15, 8, tzinfo=KST))

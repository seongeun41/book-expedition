#!/usr/bin/env python3
"""T06m 목업·픽스처 생성기 (D15). 표준 라이브러리만 쓴다.

다시 돌리면 바이트까지 같은 결과가 나온다 (ensure_ascii=False, indent=2, 키 정렬, LF).
실행: .venv/Scripts/python scripts/make_mock_fixtures.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STD = ROOT / "data" / "processed" / "std_seongnam.json"
FIX = ROOT / "tests" / "fixtures"

MOCK_PREFIX = "MOCK_"
REGION = "MOCK"
ISBN_HEAD = "97900000000"  # 13자리 목업 대역 (실제 ISBN과 겹치지 않음)
PUBLISHER = "목업출판사"  # 목업 placeholder
YEAR = "2020"  # 목업 placeholder
PG_NOTICE_URL = "https://www.snlib.go.kr/pg/menu/10551/bbs/20001/bbsPostList.do"


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(dump(obj))


def isbn(suffix):
    return ISBN_HEAD + suffix


def mock_wrap(entries):
    return {"_mock": True, "entries": entries}


# ---------- 1. 도서관 마스터 (공공도서관 19행) ----------
std = json.loads(STD.read_text(encoding="utf-8"))
public = sorted((r for r in std if r["std_type"] == "공공도서관"), key=lambda r: r["id"])
assert len(public) == 19, len(public)
by_id = {r["id"]: r for r in public}

master = []
for r in public:
    row = dict(r)
    row["d4l_code"] = MOCK_PREFIX + r["id"]
    row["in_scope"] = True
    row["notice_coverage"] = r["site_family"] == "snlib"
    row["loan_hours"] = None
    master.append(row)


def lib_obj(lib_id):
    r = by_id[lib_id]
    return {
        "libCode": MOCK_PREFIX + lib_id,
        "libName": r["std_name"],
        "address": r["address"],
        "latitude": str(r["lat"]),
        "longitude": str(r["lng"]),
        "homepage": r["homepage"],
        "closed": r["regular_rule"],
        "operatingTime": "",
    }


def libs_response(lib_ids):
    libs = [{"lib": lib_obj(i)} for i in sorted(lib_ids)]
    return {"response": {"numFound": len(libs), "libs": libs}}


# ---------- 2. srchBooks (작품 → 문서 목록) ----------
def doc(suffix, bookname, authors, loan, vol=""):
    return {
        "bookname": bookname,
        "authors": authors,
        "publisher": PUBLISHER,
        "publication_year": YEAR,
        "isbn13": isbn(suffix),
        "vol": vol,
        "bookImageURL": "",
        "loan_count": str(loan),
    }


SRCH = {
    "title=구름빵": [
        doc("11", "구름빵", "백희나 글·그림", 900),
        doc("12", "구름빵", "백희나 글·그림", 300),
    ],
    "title=어린 왕자": [
        doc("21", "어린 왕자", "앙투안 드 생텍쥐페리 지음 ; 황현산 옮김", 2000),
        doc("22", "어린 왕자", "앙투안 드 생텍쥐페리 지음 ; 황현산 옮김", 1500),
        doc("23", "어린 왕자", "생텍쥐페리 지음", 800),
        doc("24", "어린 왕자", "생텍쥐페리 지음", 400),
        doc("25", "어린 왕자", "생떽쥐베리 글", 50),
        doc("26", "어린 왕자", "앙투안 드 생텍쥐페리 지음", 600, vol="1"),
        doc("27", "어린 왕자", "김별 글", 20),
    ],
    "title=아몬드": [
        doc("31", "아몬드", "손원평 지음", 1000),
    ],
    "title=긴긴밤": [
        doc("41", "긴긴밤", "루리 글·그림", 700),
    ],
    "title=불편한 편의점": [
        doc("51", "불편한 편의점", "김호연 지음", 1200),
        doc("53", "불편한 편의점 2", "김호연 지음", 900),  # 제목 불일치, 제외되어야 함
    ],
    "title=모모": [
        doc("61", "모모", "미하엘 엔데 지음", 500),
        doc("62", "모모", "이모모 글", 300),
    ],
}

SRCH_FILE = {
    key: {"response": {"numFound": len(docs), "docs": [{"doc": d} for d in docs]}}
    for key, docs in SRCH.items()
}

# ---------- 3·4. 소장 행렬 (D15 표) ----------
# 키: ISBN 뒤 두 자리, 값: {library_id: (hasBook, loanAvailable)}
# 작품의 첫 ISBN에만 D15 표를 적용하고, 012는 pg만 소장한다.
HOLDINGS = {
    "11": {"sn-cpg": ("Y", "Y"), "sn-pg": ("Y", "Y")},
    "12": {"sn-pg": ("Y", "Y")},
    "21": {"sn-pg": ("Y", "Y"), "sn-ct": ("Y", "N"), "sn-sh": ("Y", "Y")},
    "31": {"sn-pg": ("Y", "Y"), "sn-ct": ("Y", "Y")},
    "41": {"sn-cpg": ("Y", "Y"), "sn-ct": ("Y", "Y"), "sn-uj": ("Y", "Y")},
    "51": {"sn-pg": ("Y", "N"), "sn-uj": ("Y", "Y")},
}
ALL_SUFFIXES = sorted(
    s for docs in SRCH.values() for d in docs for s in [d["isbn13"][-2:]]
)
assert len(ALL_SUFFIXES) == 15, ALL_SUFFIXES

LIB_BY_BOOK = {
    f"isbn={isbn(s)}&region={REGION}": libs_response(HOLDINGS.get(s, {}).keys())
    for s in ALL_SUFFIXES
}

BOOK_EXIST = {}
for s in ALL_SUFFIXES:
    for lib_id, (has, loan) in HOLDINGS.get(s, {}).items():
        code = MOCK_PREFIX + lib_id
        key = f"isbn13={isbn(s)}&libCode={code}"
        BOOK_EXIST[key] = {
            "response": {
                "request": {"isbn13": isbn(s), "libCode": code},
                "result": {"hasBook": has, "loanAvailable": loan},
            }
        }

LIB_SEARCH = {f"region={REGION}": libs_response(r["id"] for r in public)}

# ---------- 6. 휴관 이벤트 (판교도서관 2026-12, HANDOFF 2.2) ----------
def event(date, scope, typ, note):
    return {
        "library_id": "sn-pg",
        "date": date,
        "scope": scope,
        "type": typ,
        "hours": None,
        "note": note,
        "source_url": PG_NOTICE_URL,
        "posted_at": None,
        "confidence": 1.0,
    }


CLOSURES = [
    event("2026-12-04", "rooms", "temporary", "자료실 휴실, 일반열람실 개방"),
    event("2026-12-11", "all", "regular", "전체휴관"),
    event("2026-12-18", "rooms", "temporary", "자료실 휴실"),
    event("2026-12-25", "all", "holiday", "전체휴관(성탄절)"),
]

# ---------- 쓰기 ----------
write(FIX / "library_master.mock.json", master)
write(FIX / "d4l" / "srchBooks.json", mock_wrap(SRCH_FILE))
write(FIX / "d4l" / "libSrchByBook.json", mock_wrap(LIB_BY_BOOK))
write(FIX / "d4l" / "bookExist.json", mock_wrap(BOOK_EXIST))
write(FIX / "d4l" / "libSrch.json", mock_wrap(LIB_SEARCH))
write(FIX / "closures" / "pg_2026-12.json", CLOSURES)

print(f"master={len(master)} srchBooks={len(SRCH_FILE)} libSrchByBook={len(LIB_BY_BOOK)} "
      f"bookExist={len(BOOK_EXIST)} libSrch={len(public)} closures={len(CLOSURES)}")

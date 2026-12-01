"""D16-3 계약 테스트: 정보나루 녹화본을 books.py·holdings.py 파서가 해석하는지.

- 녹화본: data/processed/d4l_recorded/{endpoint}.json (`probe_apis.py --record`가 씀). 없으면 skip.
  `D4L_RECORDED_DIR` 환경 변수로 다른 폴더를 볼 수 있다.
- 같은 검사를 목업(tests/fixtures/d4l/)에도 돌려 검사 코드 자체가 살아 있는지 확인한다.
- 파서는 없는 필드에 관대해서 '오류 없음'만으로는 필드 이름이 달라도 지나간다. 그래서 파서가 읽는 필드가
  원본에 실제로 있는지도 본다. 실패하면 파서와 목업을 녹화본에 맞춰 고친다 (D16-3: 목업이 기준이 아니다).
"""
import importlib.util
import json
import os
import pathlib
import re
import sys

import pytest

from bookexp.books import parse_docs, resolve_query
from bookexp.config import FIXTURES, PROCESSED, secrets
from bookexp.d4l import FixtureD4LClient, canonical_key, response_error
from bookexp.holdings import parse_book_exist, parse_lib_codes
from bookexp.models import BookQuery, Disambiguation, Work

ROOT = pathlib.Path(__file__).resolve().parents[1]
RECORDED = pathlib.Path(os.environ.get("D4L_RECORDED_DIR") or (PROCESSED / "d4l_recorded"))
SOURCES = {"recorded": RECORDED, "mock": FIXTURES / "d4l"}
ENDPOINTS = ("libSrch", "srchBooks", "libSrchByBook", "bookExist")
DOC_FIELDS = ("bookname", "authors", "isbn13", "loan_count")  # books.py가 판단에 쓰는 필드
YN = {"Y", "N"}


def _load_build_master():
    if "build_master" in sys.modules:
        return sys.modules["build_master"]
    spec = importlib.util.spec_from_file_location("build_master", ROOT / "scripts" / "build_master.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["build_master"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(params=sorted(SOURCES))
def source(request):
    root = SOURCES[request.param]
    if request.param == "recorded" and not root.is_dir():
        pytest.skip("정보나루 녹화본 없음 — 키 활성 후 `probe_apis.py --record`")
    return request.param, root


def load(root: pathlib.Path, endpoint: str) -> dict:
    path = root / f"{endpoint}.json"
    if not path.exists():
        pytest.skip(f"{endpoint}.json 없음 ({root.name})")
    return json.loads(path.read_text(encoding="utf-8"))


def items(container, key: str, inner: str) -> list[dict]:
    raw = container.get(key) or []
    if isinstance(raw, dict):
        raw = [raw]
    return [x.get(inner, x) if isinstance(x, dict) else x for x in raw]


def params_of(key: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in key.split("&") if part)


# ── 파일 형식 ───────────────────────────────────────────────────────


def test_file_format_keys_and_masking(source):
    name, root = source
    found = [ep for ep in ENDPOINTS if (root / f"{ep}.json").exists()]
    if not found:
        pytest.skip(f"엔드포인트 파일 없음 ({root})")
    long_secrets = [s for s in secrets() if len(s) >= 8]
    for ep in found:
        text = (root / f"{ep}.json").read_text(encoding="utf-8")
        leaked = sum(1 for s in long_secrets if s in text)
        assert leaked == 0, f"{ep}: 파일에 키가 들어 있음"  # 값은 찍지 않는다
        data = json.loads(text)
        assert data.get("_mock") is (name == "mock"), f"{ep}: _mock 표시"
        entries = data.get("entries")
        assert isinstance(entries, dict) and entries, f"{ep}: entries가 비었음"
        for key, resp in entries.items():
            assert key == canonical_key(params_of(key)), f"{ep}: 정규 키 아님 {key!r}"
            assert not ({"authKey", "format", "pageNo", "pageSize"} & params_of(key).keys())
            # D15의 `response` 래퍼 가정을 확인 (매뉴얼에서 못 읽은 부분)
            assert isinstance(resp, dict) and isinstance(resp.get("response"), dict), f"{ep} {key}: response 래퍼 없음"
            assert response_error(resp) is None, f"{ep} {key}: 오류 응답이 녹화됨"


# ── books.py ────────────────────────────────────────────────────────


def test_srchBooks_parsed_by_books(source):
    _, root = source
    entries = load(root, "srchBooks")["entries"]
    client = FixtureD4LClient(root)
    for key, resp in entries.items():
        docs = items(resp["response"], "docs", "doc")
        assert docs, f"srchBooks {key}: docs 없음"
        for d in docs:
            missing = [f for f in DOC_FIELDS if f not in d]
            assert not missing, f"srchBooks {key}: 필드 없음 {missing} (있는 필드 {sorted(d)})"
        parsed = parse_docs(resp)
        assert len(parsed) == sum(1 for d in docs if re.sub(r"[^0-9Xx]", "", str(d.get("isbn13") or "")))
        assert all(re.fullmatch(r"\d{13}", p.isbn13) for p in parsed), f"srchBooks {key}: isbn13이 13자리 아님"
        assert all(p.title_norm for p in parsed)
        params = params_of(key)
        if set(params) == {"title"}:  # books.py가 보내는 모양이면 해석기까지 돌려 본다
            result = resolve_query(client, BookQuery(title=params["title"]))
            assert isinstance(result, (Work, Disambiguation)), f"srchBooks {key}: 작품으로 해석되지 않음"


# ── holdings.py ─────────────────────────────────────────────────────


def test_libSrchByBook_parsed_by_holdings(source):
    _, root = source
    entries = load(root, "libSrchByBook")["entries"]
    for key, resp in entries.items():
        assert "isbn" in params_of(key)
        libs = items(resp["response"], "libs", "lib")
        for lib in libs:
            assert lib.get("libCode"), f"libSrchByBook {key}: libCode 없음 (있는 필드 {sorted(lib)})"
        assert parse_lib_codes(resp) == sorted({str(lib["libCode"]).strip() for lib in libs})


def test_bookExist_parsed_by_holdings(source):
    _, root = source
    entries = load(root, "bookExist")["entries"]
    for key, resp in entries.items():
        assert set(params_of(key)) == {"isbn13", "libCode"}
        result = resp["response"].get("result")
        assert isinstance(result, dict), f"bookExist {key}: result 없음 (있는 필드 {sorted(resp['response'])})"
        has, loan = str(result.get("hasBook")).strip(), str(result.get("loanAvailable")).strip()
        assert has in YN and loan in YN, f"bookExist {key}: hasBook={has!r} loanAvailable={loan!r}"
        assert parse_book_exist(resp) == (has == "Y", has == "Y" and loan == "Y")


# ── build_master.py (T03) ───────────────────────────────────────────


def test_libSrch_parsed_by_build_master(source):
    _, root = source
    bm = _load_build_master()
    entries = load(root, "libSrch")["entries"]
    for key, resp in entries.items():
        libs = items(resp["response"], "libs", "lib")
        assert libs, f"libSrch {key}: libs 없음"
        for lib in libs:
            missing = [f for f in ("libCode", "libName", "latitude", "longitude") if f not in lib]
            assert not missing, f"libSrch {key}: 필드 없음 {missing} (있는 필드 {sorted(lib)})"
        parsed, num = bm.parse_libs(resp)
        assert len(parsed) == len(libs)
        assert num is not None and num >= len(parsed)
        with_xy = [p for p in parsed if p.coords is not None]
        assert with_xy, f"libSrch {key}: 좌표를 읽은 도서관이 없음"
        for p in with_xy:
            assert 33 < p.lat < 39 and 124 < p.lng < 132, f"libSrch {key}: {p.code} 좌표가 한국 밖 (위경도 뒤바뀜?)"

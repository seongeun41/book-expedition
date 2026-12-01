"""API 프로브 (성남시): 정보나루 REST를 실제로 호출해 응답 형태와 커버리지를 확인한다.
키는 ../.env 에서 읽고, 출력에는 절대 찍지 않는다.
지역 코드(region, dtl_region)는 정보나루 API 매뉴얼에서 확인한 값만 쓴다. 미확인이면 None.
사용:
  .venv/Scripts/python scripts/probe_apis.py            # 활성 여부와 응답 모양 확인
  .venv/Scripts/python scripts/probe_apis.py --record   # + 한 바퀴 원본 응답 녹화 (decisions.md D16-2)
--record: libSrch → srchBooks → libSrchByBook → bookExist 의 성공 응답(원본 JSON 그대로)을
  data/processed/d4l_recorded/{endpoint}.json 에 목업과 같은 {"_mock": false, "entries": {정규 키: 응답}} 형식으로 저장한다.
  정규 키 = bookexp.d4l.canonical_key (authKey·format·pageNo·pageSize 제외). 파일이 있으면 entries를 합친다.
  저장 전에 키를 가리고(***), 가린 뒤에도 키가 남아 있으면 그 파일은 저장하지 않는다.
  키가 미활성이면 libSrch에서 멈추고 아무것도 저장하지 않는다.
"""
import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from bookexp.config import mask as mask_secrets  # noqa: E402
from bookexp.config import secrets as env_secrets  # noqa: E402
from bookexp.d4l import canonical_key  # noqa: E402

_ap = argparse.ArgumentParser(description="정보나루 프로브 (성남시)")
_ap.add_argument("--record", action="store_true", help="한 바퀴 원본 응답을 data/processed/d4l_recorded/에 녹화")
_ap.add_argument("--record-dir", type=pathlib.Path, help="녹화 폴더 (기본 data/processed/d4l_recorded)")
ARGS = _ap.parse_args()
RECORD_DIR = ARGS.record_dir or (ROOT / "data" / "processed" / "d4l_recorded")
RECORDED: dict[str, dict] = {}

# 시연 지역: 경기도 성남시 (판교 중심)
# 출처: 정보나루 API 매뉴얼 PDF (https://www.data4library.kr/downloadApiManual , 버전 v20260620, 2026-12-01 내려받아 확인).
#   - 매뉴얼 지역 코드표(PDF 65쪽)에서 31 = 경기도, 31020 = 성남시를 확인 (글꼴에 텍스트가 없어 페이지를 이미지로 렌더링해 읽음).
# 엔드포인트 파라미터 이름 출처: 같은 매뉴얼 4쪽(libSrch), 39쪽(libSrchByBook), 34쪽(bookExist), 49~50쪽(srchBooks).
D4L_REGION = "31"  # 경기도 (매뉴얼 65쪽 코드표, 이미지로 라벨 확인 2026-12-01)
D4L_DTL_REGION = "31023"  # 성남시 분당구. 성남 도서관은 구 코드로 등록돼 있다 (2026-12-01 확인: 31020은 0건,
                          # 31021 수정 5곳·31022 중원 3곳·31023 분당 11곳 = 19곳). 프로브 한 바퀴는 판교가 있는 분당구로
TEST_TITLE = "구름빵"


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


ENV = load_env()
D4L = ENV.get("DATA4LIBRARY_API_KEY", "")
SECRETS = [s for s in (D4L,) if s]


def mask(text):
    for s in SECRETS:
        text = text.replace(s, "***")
    return text


def get_json(url, params):
    params = {k: v for k, v in params.items() if v is not None}
    full = url + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(full, timeout=25) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return None, f"HTTP {e.code}: {mask(e.read().decode('utf-8', 'replace'))[:400]}"
    except Exception as e:  # noqa: BLE001
        return None, mask(repr(e))[:400]
    try:
        return json.loads(body), None
    except json.JSONDecodeError:
        return None, "JSON 아님: " + mask(body)[:400]


def section(title):
    print("\n" + "=" * 70 + f"\n{title}\n" + "=" * 70)


def remember(endpoint, params, data):
    """--record일 때 성공 응답을 정규 키로 모아 둔다 (오류 응답은 녹화하지 않음)."""
    if not ARGS.record or not isinstance(data, dict):
        return
    resp = data.get("response")
    if isinstance(resp, dict) and resp.get("error"):
        return
    RECORDED.setdefault(endpoint, {})[canonical_key(params)] = data


def save_recordings():
    """모은 응답을 d4l_recorded/{endpoint}.json 에 쓴다. 키를 가린 뒤 남아 있지 않은지 확인하고 쓴다."""
    if not ARGS.record:
        return
    section(f"녹화: {RECORD_DIR}")
    if not RECORDED:
        print("녹화할 성공 응답이 없음")
        return
    secrets = [s for s in {*SECRETS, *env_secrets()} if s]
    RECORD_DIR.mkdir(parents=True, exist_ok=True)
    for endpoint in sorted(RECORDED):
        path = RECORD_DIR / f"{endpoint}.json"
        entries = {}
        if path.exists():
            entries.update(json.loads(path.read_text(encoding="utf-8")).get("entries", {}))
        entries.update(RECORDED[endpoint])
        text = json.dumps({"_mock": False, "entries": entries}, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        hits = sum(text.count(s) for s in secrets)
        text = mask_secrets(text, SECRETS)
        if any(s in text for s in secrets):
            print(f"- {endpoint}: 가린 뒤에도 키가 남아 있어 저장하지 않음")
            continue
        json.loads(text)  # 가린 뒤에도 JSON인지 확인
        path.write_text(text, encoding="utf-8", newline="\n")
        note = f" (응답 속 키 {hits}곳을 *** 로 가림)" if hits else ""
        print(f"- {path.name}: entries {len(entries)}건{note}")


print("키 로드:", "정보나루 있음" if D4L else "정보나루 없음")
D4L_BASE = "http://data4library.kr/api/"

# 1) 정보나루 libSrch — 성남 도서관 목록 (지역 코드 미확인이라 region 없이 호출: 활성화 여부 확인 겸용)
section("1) 정보나루 libSrch: 성남 도서관 목록 (지역 코드 미확인)")
params = {"authKey": D4L, "region": D4L_REGION, "dtl_region": D4L_DTL_REGION,
          "pageNo": 1, "pageSize": 100, "format": "json"}
data, err = get_json(D4L_BASE + "libSrch", params)
d4l_libs = []
ACTIVATED = False
if err:
    print("오류:", err)
else:
    resp = data.get("response", {})
    if "error" in resp:
        print("API 오류:", mask(str(resp["error"])))
    else:
        ACTIVATED = True
        remember("libSrch", params, data)
        d4l_libs = [x["lib"] for x in resp.get("libs", [])]
        print("numFound:", resp.get("numFound"), "/ 받은 수:", len(d4l_libs))
        if d4l_libs:
            print("필드:", list(d4l_libs[0].keys()))
        for lib in d4l_libs[:6]:
            print(f"- [{lib.get('libCode')}] {lib.get('libName')}")

if not ACTIVATED:
    print("\n※ libSrch가 성공하지 않아 나머지 호출(2~4)은 하지 않는다." + (" 녹화도 하지 않는다." if ARGS.record else ""))
    sys.exit(0)

# 2) 정보나루 srchBooks — 테스트 도서 ISBN 찾기
section(f"2) 정보나루 srchBooks: '{TEST_TITLE}'")
isbn = None
params = {"authKey": D4L, "title": TEST_TITLE, "pageSize": 5, "format": "json"}
data, err = get_json(D4L_BASE + "srchBooks", params)
if err:
    print("오류:", err)
elif "error" in data.get("response", {}):
    print("API 오류:", mask(str(data["response"]["error"])))
else:
    remember("srchBooks", params, data)
    docs = [d["doc"] for d in data.get("response", {}).get("docs", [])]
    for d in docs:
        print(f"- {d.get('bookname')} / {d.get('publisher')} / {d.get('publication_year')} / isbn13={d.get('isbn13')} / 대출건수={d.get('loan_count')}")
    if docs:
        isbn = docs[0].get("isbn13")

# 3) 정보나루 libSrchByBook — 이 책을 가진 도서관 (지역 코드 미확인이면 전국 기준)
holding_libs = []
if isbn:
    section(f"3) 정보나루 libSrchByBook: isbn {isbn} 소장 도서관")
    params = {"authKey": D4L, "isbn": isbn, "region": D4L_REGION, "dtl_region": D4L_DTL_REGION,
              "pageSize": 50, "format": "json"}
    data, err = get_json(D4L_BASE + "libSrchByBook", params)
    if err:
        print("오류:", err)
    elif "error" in data.get("response", {}):
        print("API 오류:", mask(str(data["response"]["error"])))
    else:
        remember("libSrchByBook", params, data)
        holding_libs = [x["lib"] for x in data.get("response", {}).get("libs", [])]
        print("소장 도서관 수:", len(holding_libs))
        for lib in holding_libs[:8]:
            print(f"- [{lib.get('libCode')}] {lib.get('libName')}")

# 4) 정보나루 bookExist — 소장 도서관별 대출 가능 여부 (전날 기준)
if isbn and holding_libs:
    section("4) 정보나루 bookExist: 소장 도서관별 대출 가능 여부 (최대 5곳)")
    for lib in holding_libs[:5]:
        params = {"authKey": D4L, "libCode": lib.get("libCode"), "isbn13": isbn, "format": "json"}
        data, err = get_json(D4L_BASE + "bookExist", params)
        if err:
            print(f"- {lib.get('libName')}: 오류 {err}")
            continue
        remember("bookExist", params, data)
        res = data.get("response", {}).get("result", {})
        print(f"- {lib.get('libName')}: 소장={res.get('hasBook')} 대출가능={res.get('loanAvailable')}")

save_recordings()

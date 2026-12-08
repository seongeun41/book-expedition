"""책 해석기 (T06, decisions.md D15 '책 해석 규칙', 실제 응답 보완 T06′).

제목(+저자) → srchBooks → 작품(저자 그룹) 단위로 묶기 → `Work[]`.
동명이서라 하나로 정할 수 없으면 `disambiguation`에 선택지(대출 수 내림 상위 5개)를 낸다.

순서: 제목(`title_norm`) 일치 → 책이 아닌 자료·세트·권차 제외 → 저자 그룹(표기 변형 병합) → ISBN·저자 지정 →
부제까지 같은 제목이 있는 그룹만 → 그룹 1개면 선택, 1위가 2위의 3배 이상이면 선택, 아니면 선택지.

- 같은 입력 = 같은 출력: 모든 정렬에 고정 키를 쓴다 (대출 수 내림 → 문자열 오름).
- srchBooks에는 `title`과 `pageSize`만 보낸다. 저자는 보내지 않고 결과에서 거른다.
- 응답 필드는 2026-12-01 실제 응답(하루 캐시·녹화본)으로 확인했다. 그래도 없는 필드·숫자 문자열에 관대하게 읽는다.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from .d4l import D4LClient, D4LError, parallel_map, response_error
from .models import MAX_ISBNS_PER_WORK, BookQuery, Disambiguation, Work, WorkDisplay

PAGE_SIZE = "50"
MAX_OPTIONS = 5
DOMINANCE = 3  # 1위 그룹 대출 수 합 >= 2위 × 3 이면 자동 선택
MIN_SUFFIX_LEN = 2  # 이보다 짧은 저자명은 접미 병합하지 않는다 (빈 문자열·한 글자 성씨 오병합 방지)
MIN_CORE_LEN = 4  # 성씨 핵심부 한 글자 차이를 허용하는 최소 길이 (3글자 한국 이름 김호연/김호영은 합치지 않는다)
BOOK_ISBN_PREFIXES = ("978", "979")  # 실제 응답의 DVD·영상물은 isbn13 자리에 880… 바코드(EAN)가 온다
# 서명에 이 낱말이 있으면 책 한 권이 아니다. 실제 응답 예: '구름빵 (책 + 인형) : 한정판',
# '불편한 편의점 (양장 렌티큘러 한정판)', '구름빵 홍비 인형 꾸러미', '구름빵 4 : … - 아웃케이스'. NFKC·소문자로 비교.
NON_BOOK_WORDS = ("세트", "한정판", "꾸러미", "아웃케이스", "dvd", "blu-ray", "블루레이")

_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}|<[^<>]*>|〈[^〈〉]*〉|《[^《》]*》")
_SUBTITLE = re.compile(r"[:\-=]")
_AUTHOR_SEP = re.compile(r"[;,/|]")  # 실제 응답에 'GIMC|DPS', '백희나|이정희' 꼴이 있다
_AUTHOR_TOKEN_SEP = re.compile(r"[\s·・:]+")
ROLE_WORDS = frozenset(
    {
        "지은이", "지음", "글", "그림", "글그림", "저", "저자", "공저", "편저", "편", "엮음", "엮은이",
        "옮긴이", "옮김", "역", "역자", "번역", "원작", "원저", "작", "감수", "기획", "사진", "해설", "각색",
        "글쓴이", "그린이", "외",
    }
)


@dataclass(frozen=True)
class ResolveResult:
    works: list[Work]
    disambiguation: list[Disambiguation]
    unresolved: list[str]


# ── 정규화 ──────────────────────────────────────────────────────────


def _alnum_lower(text: str) -> str:
    return "".join(ch for ch in text if ch.isalnum()).lower()


def _strip_brackets(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "")
    prev = None
    while prev != t:  # 중첩 괄호까지 벗긴다
        prev, t = t, _BRACKETS.sub(" ", t)
    return t


def norm_title(title: str) -> str:
    """NFKC → 괄호 제거 → `:`·`-`·`=` 뒤 부제 제거 → 공백·문장부호 제거 → 소문자."""
    t = _strip_brackets(title)
    head = _SUBTITLE.split(t, maxsplit=1)[0]
    if _alnum_lower(head):  # 부호로 시작하는 제목이면 자르지 않는다
        t = head
    return _alnum_lower(t)


def norm_full_title(title: str) -> str:
    """부제까지 포함한 제목: `norm_title`과 같되 부제를 자르지 않는다 (NFKC → 괄호 제거 → 공백·부호 제거 → 소문자)."""
    return _alnum_lower(_strip_brackets(title))


def _author_tokens(authors: str | None) -> list[str]:
    """첫 저자의 이름 토큰 (괄호·역할어 제거, 소문자 영숫자만)."""
    a = _strip_brackets(authors or "")
    first = next((part for part in _AUTHOR_SEP.split(a) if _alnum_lower(part)), "")
    tokens = [_alnum_lower(tok) for tok in _AUTHOR_TOKEN_SEP.split(first)]
    return [tok for tok in tokens if tok and tok not in ROLE_WORDS]


def norm_author(authors: str | None) -> str:
    """첫 저자에서 역할어(지은이·글·그림·옮긴이 등)를 빼고 공백을 없앤다."""
    return "".join(_author_tokens(authors))


@dataclass(frozen=True, order=True)
class AuthorName:
    """저자 비교용 이름. `full` = norm_author, `core` = 마지막 토큰(성씨 핵심부), `given` = 첫 토큰(토큰 2개 이상일 때)."""

    full: str
    core: str
    given: str

    @classmethod
    def parse(cls, authors: str | None) -> AuthorName:
        tokens = _author_tokens(authors)
        if not tokens:
            return cls("", "", "")
        return cls("".join(tokens), tokens[-1], tokens[0] if len(tokens) > 1 else "")


def _suffix_related(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_SUFFIX_LEN and long_.endswith(short)


def _core_close(a: str, b: str) -> bool:
    """짧은 쪽 핵심부가 긴 쪽의 같은 길이 끝부분과 한 글자 이내로 다르다 (생텍쥐페리 / 생택쥐페리)."""
    short, long_ = (a, b) if (len(a), a) <= (len(b), b) else (b, a)
    if len(short) < MIN_CORE_LEN:
        return False
    tail = long_[-len(short):]
    return sum(x != y for x, y in zip(short, tail)) <= 1


def same_author(a: AuthorName, b: AuthorName) -> bool:
    """같은 사람의 표기 변형인가 (T06′).

    1. 정규화한 이름이 같거나 한쪽이 다른 쪽의 접미 (생텍쥐페리 / 앙투안드생텍쥐페리) — D15 규칙 그대로.
    2. 성씨 핵심부(마지막 토큰)가 4글자 이상이고 한 글자 이내 차이이며, 이름 첫 토큰이 둘 다 있으면 서로 같다
       (앙투안 드 생텍쥐페리 / 앙투안 마리 로제 드 생택쥐페리). 첫 토큰이 다르면 다른 사람으로 본다.
    """
    if _suffix_related(a.full, b.full):
        return True
    if not _core_close(a.core, b.core):
        return False
    return not a.given or not b.given or a.given == b.given


# ── 응답 파싱 (관대하게) ────────────────────────────────────────────


def _to_int(v: Any) -> int:
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return int(v)
    digits = re.sub(r"[^0-9]", "", str(v or ""))
    return int(digits) if digits else 0


def _str(v: Any) -> str:
    return "" if v is None else str(v).strip()


@dataclass(frozen=True)
class _Doc:
    bookname: str
    authors: str
    publisher: str
    year: str
    isbn13: str
    vol: str
    cover: str
    loan_count: int
    title_norm: str
    author_norm: str
    title_full: str = ""
    author: AuthorName = AuthorName("", "", "")

    @property
    def non_book(self) -> bool:
        """책 한 권이 아닌 자료: ISBN이 978·979로 시작하지 않거나(DVD·영상의 880… 바코드), 서명에 세트·한정판 등."""
        if not self.isbn13.startswith(BOOK_ISBN_PREFIXES):
            return True
        name = unicodedata.normalize("NFKC", self.bookname).lower()
        return any(w in name for w in NON_BOOK_WORDS)

    @property
    def excluded(self) -> bool:
        """책이 아닌 자료·세트는 뺀다. 권차(`vol`)만으로는 빼지 않는다 — 실제 응답에서 vol은 총서 번호로도 쓰인다
        (아몬드 창비 판 vol=22). 여러 권짜리는 `_first_volume`이 1권만 남긴다 (2026-12-01 실데이터)."""
        return self.non_book


def parse_docs(payload: dict) -> list[_Doc]:
    err = response_error(payload)
    if err:
        raise D4LError(f"srchBooks 오류: {err}")
    resp = payload.get("response") or {}
    raw_docs = resp.get("docs") or []
    if isinstance(raw_docs, dict):  # 문서가 하나일 때 목록이 아닌 경우 대비
        raw_docs = [raw_docs]
    docs: list[_Doc] = []
    for item in raw_docs:
        d = item.get("doc", item) if isinstance(item, dict) else None
        if not isinstance(d, dict):
            continue
        isbn = re.sub(r"[^0-9Xx]", "", _str(d.get("isbn13")))
        if not isbn:
            continue
        bookname = _str(d.get("bookname"))
        authors = _str(d.get("authors"))
        docs.append(
            _Doc(
                bookname=bookname,
                authors=authors,
                publisher=_str(d.get("publisher")),
                year=_str(d.get("publication_year")),
                isbn13=isbn,
                vol=_str(d.get("vol")),
                cover=_str(d.get("bookImageURL")),
                loan_count=_to_int(d.get("loan_count")),
                title_norm=norm_title(bookname),
                author_norm=norm_author(authors),
                title_full=norm_full_title(bookname),
                author=AuthorName.parse(authors),
            )
        )
    return docs


# ── 묶기 ────────────────────────────────────────────────────────────


def _doc_order(d: _Doc) -> tuple[int, str]:
    return (-d.loan_count, d.isbn13)


@dataclass
class _Group:
    name: AuthorName  # 그룹을 세운 이름 = 그룹에서 가장 긴 저자명
    docs: list[_Doc]

    @property
    def key(self) -> str:  # Work.author_norm
        return self.name.full

    @property
    def loans(self) -> int:
        return sum(d.loan_count for d in self.docs)

    def names(self) -> list[AuthorName]:
        return sorted({d.author for d in self.docs})


def group_by_author(docs: list[_Doc]) -> list[_Group]:
    """같은 사람의 표기 변형(`same_author`)이면 같은 그룹. 긴 이름부터 그룹을 세우고, 그룹을 세운 이름과 비교한다.

    한 이름이 여러 그룹과 맞으면 먼저 세운 그룹(길이 내림 → 사전순)에 붙인다.
    """
    names = sorted({d.author for d in docs}, key=lambda n: (-len(n.full), n.full, n.core, n.given))
    owner: dict[AuthorName, _Group] = {}
    groups: list[_Group] = []
    for name in names:
        target = next((g for g in groups if same_author(name, g.name)), None)
        if target is None:
            target = _Group(name=name, docs=[])
            groups.append(target)
        owner[name] = target
    for d in docs:
        owner[d.author].docs.append(d)
    for g in groups:
        g.docs.sort(key=_doc_order)
    return sorted(groups, key=lambda g: (-g.loans, g.key))


_VOL_ORDER = {"상": 1, "上": 1, "중": 2, "하": 3, "下": 3}


def _vol_rank(vol: str) -> tuple[int, str]:
    m = re.search(r"\d+", vol)
    if m:
        return int(m.group()), vol
    return _VOL_ORDER.get(vol.strip()[:1], 99), vol


def _first_volume(docs: list[_Doc]) -> list[_Doc]:
    """한 저자 그룹에 권차가 둘 이상(1·2권, 상·하)이면 첫 권과 권차 없는 판만 남긴다. 총서 번호 하나는 그대로."""
    vols = sorted({d.vol for d in docs if d.vol}, key=_vol_rank)
    if len(vols) < 2:
        return docs
    return [d for d in docs if not d.vol or d.vol == vols[0]]


def _display_title(d: _Doc) -> str:
    """'불편한 편의점 :김호연 장편소설'처럼 저자 이름이 든 부제는 떼고 보여 준다."""
    head, sep, rest = d.bookname.partition(":")
    if sep and d.author.full and d.author.full in re.sub(r"\s+", "", rest):
        return head.strip()
    return d.bookname.strip()


def _work_from_group(title_norm: str, g: _Group, isbns: list[str] | None = None,
                     display_doc: _Doc | None = None) -> Work:
    g.docs = _first_volume(g.docs)
    top = display_doc if display_doc in g.docs else g.docs[0]
    if isbns is None:
        isbns = []
        for d in g.docs:  # 이미 (대출 수 내림, isbn13 오름) 순
            if d.isbn13 not in isbns:
                isbns.append(d.isbn13)
            if len(isbns) == MAX_ISBNS_PER_WORK:
                break
    return Work(
        work_id=Work.make_id(title_norm, g.key),
        title_norm=title_norm,
        author_norm=g.key,
        isbns=isbns,
        display=WorkDisplay(
            title=_display_title(top),
            author=top.authors,
            publisher=top.publisher,
            year=top.year,
            cover=top.cover or None,
        ),
    )


def _exact_work(q: BookQuery, title_norm: str, docs: list[_Doc]) -> Work:
    """`exact`: 지정 ISBN 1개만. 결과에 그 ISBN이 있으면 그 문서의 저자 그룹으로, 없으면 요청 값으로 만든다."""
    isbn = re.sub(r"[^0-9Xx]", "", q.isbn or "")
    hit = next((d for d in docs if d.isbn13 == isbn), None)
    if hit is not None:
        group = next(g for g in group_by_author(docs) if hit in g.docs)
        return _work_from_group(title_norm, group, isbns=[isbn])
    author_norm = norm_author(q.author)
    return Work(
        work_id=Work.make_id(title_norm, author_norm),
        title_norm=title_norm,
        author_norm=author_norm,
        isbns=[isbn],
        display=WorkDisplay(title=q.title, author=q.author or "", publisher=q.publisher or ""),
    )


def _same_full_title(d: _Doc, title_norm: str, title_full: str) -> bool:
    """부제까지 같은 제목인가. 요청에 부제가 없으면 저자 이름이 든 부제('손원평 장편소설')는 부제가 없는 것으로 본다.

    실제 응답에서 소설은 대개 '아몬드 :손원평 장편소설', '불편한 편의점 :김호연 장편소설'처럼 저자명 부제가 붙는다.
    이것을 다른 작품으로 보면 부제 없는 다른 저자의 동명 책 하나가 원작을 밀어낸다.
    """
    if d.title_full == title_full:
        return True
    if title_full != title_norm or not d.title_full.startswith(title_norm):
        return False
    rest = d.title_full[len(title_norm):]
    return bool(d.author.full) and d.author.full in rest


def resolve_query(client: D4LClient, q: BookQuery) -> Work | Disambiguation | None:
    """한 권을 해석한다. 정해지면 `Work`, 고를 수 없으면 `Disambiguation`, 못 찾으면 None."""
    title = q.title.strip()
    title_norm = norm_title(title)
    title_full = norm_full_title(title)
    docs = parse_docs(client.get("srchBooks", {"title": title, "pageSize": PAGE_SIZE}))
    docs = [d for d in docs if d.title_norm == title_norm]

    if q.edition_policy == "exact" and q.isbn:
        return _exact_work(q, title_norm, docs)

    docs = [d for d in docs if not d.excluded]  # 책이 아닌 자료(DVD·한정판·꾸러미)·세트·권차
    groups = group_by_author(docs)

    if q.isbn:  # ISBN을 알려 줬으면 그 ISBN이 든 그룹으로 정한다
        isbn = re.sub(r"[^0-9Xx]", "", q.isbn)
        pinned = [g for g in groups if any(d.isbn13 == isbn for d in g.docs)]
        if pinned:
            groups = pinned
    want = AuthorName.parse(q.author)
    if want.full:  # 저자는 API에 보내지 않고 결과에서 거른다 (같은 사람의 표기 변형이면 일치)
        groups = [g for g in groups if any(same_author(want, n) for n in g.names())]
    # 부제까지 같은 제목이 있는 그룹만 남긴다: '구름빵' 요청에 '구름빵 : 키 크는 빵 주세요'만 낸 그룹은 다른 작품.
    # 문서가 아니라 그룹 단위로 거른다 — 같은 저자의 부제 붙은 판('아몬드 : 손원평 장편소설', 큰글자도서)은
    # 같은 작품으로 남긴다. 문서 단위면 '아몬드'가 부제 없는 대출 68회짜리 한 판만 남는다 (2026-12-01 실제 응답).
    exact = [g for g in groups if any(_same_full_title(d, title_norm, title_full) for d in g.docs)]
    if exact:
        groups = exact

    if not groups:
        return None

    def make(g: _Group) -> Work:
        # 표시 정보는 요청 제목과 부제까지 같은 판을 우선 ('어린왕자:story book' 대신 '어린 왕자')
        shown = next((d for d in g.docs if d.title_full == title_full), None)
        return _work_from_group(title_norm, g, display_doc=shown)

    if len(groups) == 1:
        return make(groups[0])
    first, second = groups[0], groups[1]
    if first.loans > 0 and first.loans >= DOMINANCE * second.loans:
        return make(first)
    return Disambiguation(query=title, options=[make(g) for g in groups[:MAX_OPTIONS]])


def resolve_books(client: D4LClient, queries: list[BookQuery]) -> ResolveResult:
    """요청 순서를 지켜 해석한다. 같은 작품이 두 번 나오면 처음 것만 남긴다.

    책별 srchBooks는 `d4l.parallel_map`으로 `D4L_CONCURRENCY`개까지 동시에 부르고(R7), 결과는 입력 순서로 모은다.
    목업에 없는 요청(`FixtureMissing`)과 정보나루 오류(`D4LError`)는 삼키지 않고 올려 보낸다.
    """
    works: list[Work] = []
    disamb: list[Disambiguation] = []
    unresolved: list[str] = []
    seen: set[str] = set()
    results = parallel_map(lambda q: resolve_query(client, q), list(queries))
    for q, r in zip(queries, results):
        if r is None:
            unresolved.append(q.title)
        elif isinstance(r, Disambiguation):
            disamb.append(r)
        elif r.work_id not in seen:
            seen.add(r.work_id)
            works.append(r)
    return ResolveResult(works=works, disambiguation=disamb, unresolved=unresolved)

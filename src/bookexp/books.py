"""책 해석기 (T06, decisions.md D15 '책 해석 규칙').

제목(+저자) → srchBooks → 작품(저자 그룹) 단위로 묶기 → `Work[]`.
동명이서라 하나로 정할 수 없으면 `disambiguation`에 선택지(대출 수 내림 상위 5개)를 낸다.

- 같은 입력 = 같은 출력: 모든 정렬에 고정 키를 쓴다 (대출 수 내림 → 문자열 오름).
- srchBooks에는 `title`과 `pageSize`만 보낸다. 저자는 보내지 않고 결과에서 거른다.
- 응답 필드는 아직 실제 API로 검증되지 않았다 (D15). 없는 필드·숫자 문자열에 관대하게 읽는다.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any

from .d4l import D4LClient, D4LError, response_error
from .models import MAX_ISBNS_PER_WORK, BookQuery, Disambiguation, Work, WorkDisplay

PAGE_SIZE = "50"
MAX_OPTIONS = 5
DOMINANCE = 3  # 1위 그룹 대출 수 합 >= 2위 × 3 이면 자동 선택
MIN_SUFFIX_LEN = 2  # 이보다 짧은 저자명은 접미 병합하지 않는다 (빈 문자열·한 글자 성씨 오병합 방지)

_BRACKETS = re.compile(r"\([^()]*\)|\[[^\[\]]*\]|\{[^{}]*\}|<[^<>]*>|〈[^〈〉]*〉|《[^《》]*》")
_SUBTITLE = re.compile(r"[:\-=]")
_AUTHOR_SEP = re.compile(r"[;,/]")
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


def norm_title(title: str) -> str:
    """NFKC → 괄호 제거 → `:`·`-`·`=` 뒤 부제 제거 → 공백·문장부호 제거 → 소문자."""
    t = unicodedata.normalize("NFKC", title or "")
    prev = None
    while prev != t:  # 중첩 괄호까지 벗긴다
        prev, t = t, _BRACKETS.sub(" ", t)
    head = _SUBTITLE.split(t, maxsplit=1)[0]
    if _alnum_lower(head):  # 부호로 시작하는 제목이면 자르지 않는다
        t = head
    return _alnum_lower(t)


def norm_author(authors: str | None) -> str:
    """첫 저자에서 역할어(지은이·글·그림·옮긴이 등)를 빼고 공백을 없앤다."""
    a = unicodedata.normalize("NFKC", authors or "")
    prev = None
    while prev != a:
        prev, a = a, _BRACKETS.sub(" ", a)
    first = next((part for part in _AUTHOR_SEP.split(a) if _alnum_lower(part)), "")
    tokens = [tok for tok in _AUTHOR_TOKEN_SEP.split(first) if tok]
    kept = [tok for tok in tokens if _alnum_lower(tok) not in ROLE_WORDS]
    return _alnum_lower("".join(kept))


def _suffix_related(a: str, b: str) -> bool:
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= MIN_SUFFIX_LEN and long_.endswith(short)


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

    @property
    def excluded(self) -> bool:
        """세트·권차는 작품 ISBN에서 뺀다 (D15)."""
        return bool(self.vol) or "세트" in unicodedata.normalize("NFKC", self.bookname)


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
            )
        )
    return docs


# ── 묶기 ────────────────────────────────────────────────────────────


def _doc_order(d: _Doc) -> tuple[int, str]:
    return (-d.loan_count, d.isbn13)


@dataclass
class _Group:
    key: str  # 그룹에서 가장 긴 저자명 (Work.author_norm)
    docs: list[_Doc]

    @property
    def loans(self) -> int:
        return sum(d.loan_count for d in self.docs)

    def names(self) -> set[str]:
        return {d.author_norm for d in self.docs}


def group_by_author(docs: list[_Doc]) -> list[_Group]:
    """저자명이 같거나 한쪽이 다른 쪽의 접미면 같은 그룹. 긴 이름부터 그룹을 세운다.

    짧은 이름이 여러 그룹의 접미이면 먼저 세운 그룹(길이 내림 → 사전순)에 붙인다.
    """
    names = sorted({d.author_norm for d in docs}, key=lambda s: (-len(s), s))
    owner: dict[str, _Group] = {}
    groups: list[_Group] = []
    for name in names:
        target = next((g for g in groups if _suffix_related(name, g.key)), None)
        if target is None:
            target = _Group(key=name, docs=[])
            groups.append(target)
        owner[name] = target
    for d in docs:
        owner[d.author_norm].docs.append(d)
    for g in groups:
        g.docs.sort(key=_doc_order)
    return sorted(groups, key=lambda g: (-g.loans, g.key))


def _work_from_group(title_norm: str, g: _Group, isbns: list[str] | None = None) -> Work:
    top = g.docs[0]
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
            title=top.bookname,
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


def resolve_query(client: D4LClient, q: BookQuery) -> Work | Disambiguation | None:
    """한 권을 해석한다. 정해지면 `Work`, 고를 수 없으면 `Disambiguation`, 못 찾으면 None."""
    title = q.title.strip()
    title_norm = norm_title(title)
    docs = parse_docs(client.get("srchBooks", {"title": title, "pageSize": PAGE_SIZE}))
    docs = [d for d in docs if d.title_norm == title_norm]

    if q.edition_policy == "exact" and q.isbn:
        return _exact_work(q, title_norm, docs)

    docs = [d for d in docs if not d.excluded]
    groups = group_by_author(docs)

    if q.isbn:  # ISBN을 알려 줬으면 그 ISBN이 든 그룹으로 정한다
        isbn = re.sub(r"[^0-9Xx]", "", q.isbn)
        pinned = [g for g in groups if any(d.isbn13 == isbn for d in g.docs)]
        if pinned:
            groups = pinned
    want = norm_author(q.author)
    if want:  # 저자는 API에 보내지 않고 결과에서 거른다 (같거나 접미 관계면 일치)
        groups = [g for g in groups if any(_suffix_related(want, n) for n in sorted(g.names()))]

    if not groups:
        return None
    if len(groups) == 1:
        return _work_from_group(title_norm, groups[0])
    first, second = groups[0], groups[1]
    if first.loans > 0 and first.loans >= DOMINANCE * second.loans:
        return _work_from_group(title_norm, first)
    return Disambiguation(query=title, options=[_work_from_group(title_norm, g) for g in groups[:MAX_OPTIONS]])


def resolve_books(client: D4LClient, queries: list[BookQuery]) -> ResolveResult:
    """요청 순서를 지켜 해석한다. 같은 작품이 두 번 나오면 처음 것만 남긴다.

    목업에 없는 요청(`FixtureMissing`)과 정보나루 오류(`D4LError`)는 삼키지 않고 올려 보낸다.
    """
    works: list[Work] = []
    disamb: list[Disambiguation] = []
    unresolved: list[str] = []
    seen: set[str] = set()
    for q in queries:
        r = resolve_query(client, q)
        if r is None:
            unresolved.append(q.title)
        elif isinstance(r, Disambiguation):
            disamb.append(r)
        elif r.work_id not in seen:
            seen.add(r.work_id)
            works.append(r)
    return ResolveResult(works=works, disambiguation=disamb, unresolved=unresolved)

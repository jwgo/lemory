"""Rename aliases: a name and its renamed form find the same notes.

Work material renames things (a product, a project, a team) once, in one
message: "renaming the product from onForceX to ActionGenie", "결제 서버를
페이코어로 이름 변경", "ActionGenie (formerly onForceX)". The documents written
before keep the old name, so a question with the new name never reaches them.

`rename_pairs` reads those statements from the indexed text (zero LLM, a
LIKE prefilter + regexes, cached until the next index change) and
`alias_variants` turns a query that names one side into the same query with
the other side, which hybrid_search searches as an extra variant
(cfg.rename_aliases, weight cfg.rename_alias_weight). Only explicit rename
statements count: no guessing from similar spellings.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..storage import Store

# a name: one token of letters/digits (Latin or Hangul) with inner . _ -
_Q = r"[\"'`“”‘’]?"
_N = r"([A-Za-z0-9가-힣][\w.\-가-힣]{0,39}?)"          # lazy: Korean particles follow
# a Latin token: inner "." only between word characters ("Lynda.com", not "Genie.")
_TOK = r"[A-Za-z0-9](?:[\w\-]|\.(?=\w))*"
_CAP = r"[A-Z0-9](?:[\w\-]|\.(?=\w))*"
_NE = rf"({_TOK})"                                      # one token (before the verb)
# after "to"/"from"/"formerly": up to three Capitalized tokens ("LinkedIn
# Learning"), else one token of any case ("onForceX")
_NM = rf"({_CAP}(?:[ \t]+{_CAP}){{0,2}}|{_TOK})"
_NG = r"([A-Za-z0-9가-힣][\w.\-가-힣]{0,39})"             # greedy, particle stripped after
# keywords are case-insensitive, names are not (a scoped (?i:...) each)
_THING = (r"(?i:(?:the\s+|our\s+|this\s+|its\s+)?(?:product|project|service|app|application|"
          r"team|feature|tool|model|repo|repository|company|brand|platform|module|library|"
          r"package|codename|channel)?(?:\s+name)?)\s*")
_TO = r"(?i:to|as|into)"

_EN = [
    # renaming the product from X to Y / renamed from X to Y
    (re.compile(rf"(?i:\brenam\w*)\s+{_THING}(?i:from)\s+{_Q}{_NM}{_Q}\s+{_TO}\s+{_Q}{_NM}{_Q}"), 1, 2),
    (re.compile(rf"(?i:\brebrand\w*)\s+{_THING}(?:(?i:from)\s+)?{_Q}{_NM}{_Q}\s+{_TO}\s+{_Q}{_NM}{_Q}"), 1, 2),
    # X has been / was / will be renamed to Y
    (re.compile(rf"{_Q}{_NE}{_Q}\s+(?i:has\s+been|have\s+been|was|were|is\s+being|will\s+be|is|got|gets)\s+"
                rf"(?i:renamed|rebranded)\s+{_TO}\s+{_Q}{_NM}{_Q}"), 1, 2),
    # X is now called / known as Y
    (re.compile(rf"{_Q}{_NE}{_Q}\s+(?i:is\s+now\s+(?:called|named|known\s+as))\s+{_Q}{_NM}{_Q}"), 1, 2),
    # Y (formerly X) / Y (previously known as X) / Y (f.k.a. X)
    (re.compile(rf"{_Q}{_NE}{_Q}\s*\(\s*(?i:formerly|previously|prev\.|f\.?k\.?a\.?)\s+(?i:known\s+as\s+|called\s+)?"
                rf"{_Q}{_NM}{_Q}\s*\)"), 2, 1),
]
_KO_NOUN = r"(?:이름|명칭|제품명|서비스명|프로젝트명|팀명|브랜드명?)"
_KO = [
    # X에서 Y로 이름 변경. ("X를 Y로 이름 변경" is left out on purpose: its
    # object is usually a phrase, "결제 서버를", and one token of it is not
    # the name.)
    (re.compile(rf"{_Q}{_N}{_Q}\s*에서\s+{_Q}{_N}{_Q}\s*(?:으로|로)\s*{_KO_NOUN}\s*(?:을|를|이|가)?\s*"
                rf"(?:변경|바꾸|바꿨|바꿈|바꾼|바뀌|바뀜|바뀐|바뀔|교체)"), 1, 2),
    # 이름을 X에서 Y로 변경 / 명칭: X → Y
    (re.compile(rf"{_KO_NOUN}\s*(?:을|를|이|가|:)?\s*{_Q}{_N}{_Q}\s*에서\s*{_Q}{_N}{_Q}\s*(?:으로|로)"), 1, 2),
    (re.compile(rf"{_KO_NOUN}\s*(?:을|를|이|가|:)?\s*{_Q}{_N}{_Q}\s*(?:→|->)\s*{_Q}{_NG}{_Q}"), 1, 2),
    # Y(구 X) / Y (옛 이름 X)
    (re.compile(rf"{_Q}{_N}{_Q}\s*\(\s*(?:구|옛\s*이름|이전\s*이름|전\s*이름)\s*[:：]?\s*{_Q}{_N}{_Q}\s*\)"), 2, 1),
]
# prefilter: only chunks that can hold a rename statement are scanned
_LIKE = ("%renam%", "%rebrand%", "%formerly%", "%now called%", "%now known as%",
         "%previously known%", "%f.k.a%", "%fka %", "%이름%", "%명칭%", "%명을%", "%(구 %", "%(구%")
_STOP = {"the", "a", "an", "it", "this", "that", "them", "our", "its", "their", "product", "project",
         "service", "app", "team", "name", "names", "channel", "repo", "to", "from", "as", "and",
         "이것", "그것", "우리", "제품", "프로젝트", "서비스", "이름", "팀", "명칭", "기존", "새"}
MAX_PAIRS = 2000
_PARTICLE = re.compile(r"(?<=[가-힣A-Za-z0-9])(?:으로|로)$")


def _ok(name: str) -> bool:
    n = name.strip(".-_").lower()
    return len(n) >= 2 and n not in _STOP and not n.isdigit()


def extract_renames(text: str) -> list[tuple[str, str]]:
    """(old, new) pairs stated in `text`."""
    out: list[tuple[str, str]] = []
    for rx, oi, ni in (*_EN, *_KO):
        for m in rx.finditer(text):
            old, new = m.group(oi).strip(".-_"), m.group(ni).strip(".-_")
            new = _PARTICLE.sub("", new) if re.search(r"[가-힣]$", new) else new
            if _ok(old) and _ok(new) and old.lower() != new.lower():
                out.append((old, new))
    return out


def rename_pairs(store: "Store") -> dict[str, list[str]]:
    """lowercased name → the other names it was renamed to/from (original
    casing), transitive over chains (A→B→C). Cached per index generation."""
    def build() -> dict[str, list[str]]:
        where = " OR ".join("text LIKE ?" for _ in _LIKE)
        pairs: list[tuple[str, str]] = []
        for r in store.conn().execute(f"SELECT text FROM chunks WHERE {where}", _LIKE):
            pairs.extend(extract_renames(r["text"] or ""))
            if len(pairs) >= MAX_PAIRS:
                break
        parent: dict[str, str] = {}
        shown: dict[str, str] = {}

        def find(x: str) -> str:
            while parent.setdefault(x, x) != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for old, new in pairs:
            for n in (old, new):
                shown.setdefault(n.lower(), n)
            a, b = find(old.lower()), find(new.lower())
            if a != b:
                parent[a] = b
        groups: dict[str, list[str]] = {}
        for key in shown:
            groups.setdefault(find(key), []).append(key)
        out: dict[str, list[str]] = {}
        for members in groups.values():
            if len(members) < 2 or len(members) > 6:  # a 7-way "rename" is noise
                continue
            for k in members:
                out[k] = [shown[o] for o in members if o != k]
        return out

    return store.cached("rename_pairs", build)


def alias_variants(query: str, pairs: dict[str, list[str]], limit: int = 2) -> list[str]:
    """The query with a renamed name swapped for its other name(s)."""
    if not pairs:
        return []
    out: list[str] = []
    low = query.lower()
    for key, others in pairs.items():
        if key not in low:
            continue
        rx = re.compile(rf"(?<![A-Za-z0-9가-힣_]){re.escape(key)}(?![A-Za-z0-9_])", re.I)
        if not rx.search(query):
            continue
        for other in others:
            v = rx.sub(other, query)
            if v != query and v not in out:
                out.append(v)
            if len(out) >= limit:
                return out
    return out

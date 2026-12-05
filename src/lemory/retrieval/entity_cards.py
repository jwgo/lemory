"""Entity cards: the one-hop join ask() context assembly was missing.

Retrieved evidence often names an entity by its identifier or name only ·
a bug thread says "customer CUST-0088", a meeting says "[[김민수]] will
follow up" · while what the question needs (the company's name, the person's
role) lives in the note TITLED with that identifier. Ranking cannot fix this:
the entity note shares no words with the question. So after ranking, every
selected hit's text is scanned for exact titles/aliases of OTHER indexed
notes, and each referenced note that is not already in the context is
appended as a compact, labelled card (title + key properties + opening
lines), most-referenced first, under its own budget · cards never displace
or reorder a primary hit.

Zero-LLM and generic: titles/aliases come from the index's title table, the
match rule is the mention graph's (word-bounded, case-insensitive), extended
in two documented ways · a Korean particle may follow a title ('김민수가',
'CUST-0088의'), and short single-word titles (< 6 chars, which the mention
graph skips as noise) count only when their note is short (an entity stub,
e.g. a person note), so '회의록' in running text does not drag in a long note.
"""

from __future__ import annotations

from collections import deque
from typing import TYPE_CHECKING

from ..storage import ChunkHit
from .hangul import nfc

if TYPE_CHECKING:
    from ..engine import Engine

CARD_HEADING = "🔗 엔티티 카드 (linked note: a name/ID mentioned in the notes above)"
CARD_MAX_CHARS = 420
CARD_BODY_CHARS = 200
CARD_MAX_PROPS = 6
# Korean particles/suffixes that may directly follow a title (longest first)
_JOSA = sorted("""에게서 한테서 으로서 으로써 이라고 이라는 에서는 에서도 에게는 까지는 부터는
에게 한테 께서 으로 에서 부터 까지 처럼 보다 이랑 하고 라고 라는 이나 이고 이며 이다 이의
님의 님이 님은 님께 님과
은 는 이 가 을 를 의 에 와 과 도 로 만 께 랑 나 님 씨 측""".split(), key=len, reverse=True)
# frontmatter bookkeeping that carries nothing a reader needs on a card
_SKIP_PROPS = frozenset({
    "captured_at", "created", "updated", "modified", "url", "cssclass", "cssclasses",
    "publish", "permalink", "client", "aliases", "alias", "tags", "status", "source",
    "lemory", "related", "possible_duplicate_of"})


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


class TitleMatcher:
    """Aho-Corasick over lowercased NFC titles/aliases → doc ids, reporting
    every word-bounded occurrence (a Korean particle may follow)."""

    def __init__(self, entries: list[tuple[str, int]]):
        goto: list[dict[str, int]] = [{}]
        out: list[list[tuple[int, int]]] = [[]]
        for key, doc_id in entries:
            node = 0
            for ch in key:
                nxt = goto[node].get(ch)
                if nxt is None:
                    goto.append({})
                    out.append([])
                    nxt = len(goto) - 1
                    goto[node][ch] = nxt
                node = nxt
            out[node].append((len(key), doc_id))
        fail = [0] * len(goto)
        dq = deque(goto[0].values())
        while dq:
            node = dq.popleft()
            for ch, nxt in goto[node].items():
                dq.append(nxt)
                f = fail[node]
                while f and ch not in goto[f]:
                    f = fail[f]
                cand = goto[f].get(ch, 0)
                fail[nxt] = cand if cand != nxt else 0
                out[nxt].extend(out[fail[nxt]])
        self._goto, self._fail, self._out = goto, fail, out
        self.empty = len(goto) == 1

    @staticmethod
    def _right_ok(text: str, end: int) -> bool:
        """`end` = index just past the title."""
        n = len(text)
        if end >= n or not _is_word(text[end]):
            return True
        for j in _JOSA:
            if text.startswith(j, end):
                e2 = end + len(j)
                if e2 >= n or not _is_word(text[e2]):
                    return True
        return False

    def find(self, text: str) -> dict[int, int]:
        """doc_id -> occurrence count in `text` (already lowercased NFC)."""
        goto, fail, out = self._goto, self._fail, self._out
        found: dict[int, int] = {}
        node = 0
        for i, ch in enumerate(text):
            while node and ch not in goto[node]:
                node = fail[node]
            node = goto[node].get(ch, 0)
            if out[node]:
                for tlen, doc_id in out[node]:
                    start = i - tlen + 1
                    if (start == 0 or not _is_word(text[start - 1])) and self._right_ok(text, i + 1):
                        found[doc_id] = found.get(doc_id, 0) + 1
        return found


def _matcher(engine: "Engine") -> TitleMatcher:
    store = engine.store
    stub = int(getattr(engine.cfg, "stub_chars", 400) or 400)

    def build() -> TitleMatcher:
        body_len = store.doc_body_len()
        entries: dict[str, int] = {}
        ambiguous: set[str] = set()
        for doc_id, _path, title, aliases in store.title_rows():
            for name in [title, *aliases]:
                key = nfc(str(name)).strip().lower()
                if len(key) < 2:
                    continue
                short = " " not in key and len(key) < 6
                if short and body_len.get(doc_id, 0) >= stub:
                    continue  # short word title on a long note: noise, not an entity
                if key in entries and entries[key] != doc_id:
                    ambiguous.add(key)  # two notes share the name: no card
                entries.setdefault(key, doc_id)
        return TitleMatcher([(k, d) for k, d in entries.items() if k not in ambiguous])

    return store.cached("entity_title_matcher", build)


def _clip(s: str, n: int) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _props(fm: dict) -> list[str]:
    out = []
    for k, v in fm.items():
        ks = str(k)
        if ks.lower() in _SKIP_PROPS or ks.lower().startswith("lemory"):
            continue
        if isinstance(v, bool) or v is None:
            continue
        if isinstance(v, (str, int, float)):
            val = str(v).strip()
        elif isinstance(v, list):
            val = ", ".join(str(x) for x in v[:6] if isinstance(x, (str, int, float)))
        else:
            continue
        if val:
            out.append(f"{ks}: {_clip(val, 80)}")
        if len(out) >= CARD_MAX_PROPS:
            break
    return out


def entity_cards(engine: "Engine", hits: list[ChunkHit], budget_chars: int,
                 max_cards: int = 8) -> list[ChunkHit]:
    """Cards for notes named in `hits` but absent from them, most-referenced
    first, until `budget_chars` (rendered size) or `max_cards`. Never raises:
    a failure means no cards."""
    if budget_chars <= 0 or max_cards <= 0 or not hits:
        return []
    try:
        m = _matcher(engine)
    except Exception:
        return []
    if m.empty:
        return []
    in_ctx = {h.doc_id for h in hits}
    refs: dict[int, list[int]] = {}  # doc -> [n hits citing it, occurrences, first rank]
    for rank, h in enumerate(hits):
        if h.heading == CARD_HEADING:
            continue
        for doc_id, cnt in m.find(nfc(h.text or "").lower()).items():
            if doc_id in in_ctx:
                continue
            r = refs.setdefault(doc_id, [0, 0, rank])
            r[0] += 1
            r[1] += cnt
    if not refs:
        return []
    store = engine.store
    docs = {d.id: d for d in store.all_docs() if d.id in refs}
    ranked = sorted(refs, key=lambda d: (-refs[d][0], -refs[d][1], refs[d][2]))
    if getattr(engine.cfg, "entity_cards_mix_kinds", True):
        order = interleave_kinds(ranked, {d: docs[d].path for d in ranked if d in docs})
    else:
        order = [d for d in ranked if d in docs]
    order = order[: max_cards * 3]
    bodies = store.body_text(order)
    fms = store.docs_frontmatter(order)
    dates = store.doc_dates()
    cards: list[ChunkHit] = []
    used = 0
    for doc_id in order:
        d = docs.get(doc_id)
        if d is None:
            continue
        lines = _props(fms.get(doc_id, {}))
        body = bodies.get(doc_id, "")
        if body:
            # the H1 often repeats the title; props already listed are noise
            lines.append(_clip(body, CARD_BODY_CHARS))
        text = _clip_block("\n".join(lines) or d.title, CARD_MAX_CHARS)
        size = len(d.title) + len(CARD_HEADING) + len(text) + 24
        if used + size > budget_chars:
            continue
        used += size
        cards.append(ChunkHit(chunk_id=-doc_id, doc_id=doc_id, path=d.path, title=d.title,
                              heading=CARD_HEADING, text=text, score=0.0,
                              doc_date=dates.get(doc_id, 0.0)))
        if len(cards) >= max_cards:
            break
    return cards


def interleave_kinds(ranked: list[int], paths: dict[int, str]) -> list[int]:
    """Round-robin the ranked card candidates across their folders (a
    folder is the vault's own "kind": people/, customers/, projects/ …),
    keeping the rank order inside each. Without it the most-mentioned kind
    takes every slot: in work chat every message names its author's ID, so
    person cards filled all of them and the customer a bug report named
    once (whose card holds the company the question asks for) never got
    one. On by cfg.entity_cards_mix_kinds; measured in config.py."""
    queues: dict[str, list[int]] = {}
    for d in ranked:
        p = paths.get(d)
        if p is None:
            continue
        kind = p.rsplit("/", 1)[0] if "/" in p else ""
        queues.setdefault(kind, []).append(d)
    out: list[int] = []
    lanes = list(queues.values())  # dict order = the best candidate's rank
    i = 0
    while lanes:
        lane = lanes[i % len(lanes)]
        out.append(lane.pop(0))
        if not lane:
            lanes.remove(lane)
            if not lanes:
                break
            i %= len(lanes)
        else:
            i += 1
    return out


def _clip_block(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


"""Optional Korean morpheme leg (Kiwi), strictly additive to the bigram index.

`pip install "lemory[ko]"` installs kiwipiepy (prebuilt wheels, no compiler).
When it is importable and ``cfg.morph_leg`` allows it, every chunk also gets a
row in the ``chunks_morph`` FTS table holding its content-morpheme forms
(nouns, verb/adjective stems, roots, foreign words, numbers · 조사/어미/punct
dropped) plus the JOINED form of each noun compound Kiwi split
('부가'+'가치세' → also '부가가치세'), so a mis-split never hides the whole
term. Queries are analyzed the same way and the table is searched as its own
BM25 leg in RRF; the existing bigram leg is untouched, so a bigram-only match
is never lost.

The analyzer is seeded with a USER DICTIONARY built from the vault itself ·
note titles, aliases, wikilink targets and tags are registered as proper
nouns, so the user's own terms stay whole. Index and query side share one
dictionary (persisted in ``meta``); when it changes, only chunks containing
an added/removed word are re-tokenized.

Zero LLM, local only. Everything degrades to "no morph leg" when Kiwi is
absent.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:
    from ..engine import Engine

log = logging.getLogger("lemory.morph")

# bump when the token selection below changes: forces a full morph rebuild
ALGO_VERSION = "1"

_CONTENT = {"NNG", "NNP", "NR", "SL", "SH", "SN", "XR", "VV", "VA"}
_COMPOUND = {"NNG", "NNP", "NR", "XSN", "XPN", "SN"}
_NOUNISH = {"NNG", "NNP"}
_WORD_SPLIT = re.compile(r"[\s\[\]()/#·,.:;!?\"'`|<>{}~=+*&^%$@\\_-]+")
_HANGUL = re.compile(r"[가-힣]")

_LOCK = threading.Lock()
_ANALYZERS: dict[str, "MorphAnalyzer"] = {}  # dict hash -> analyzer (LRU-ish, max 2)


def available() -> bool:
    from ..config import has_module

    return has_module("kiwipiepy")


def enabled(cfg) -> bool:
    mode = str(getattr(cfg, "morph_leg", "off")).lower()
    if mode in ("off", "false", "0", "no"):
        return False
    return available()


def kiwi_version() -> str:
    try:
        from importlib.metadata import version

        return version("kiwipiepy")
    except Exception:
        return "?"


def signature() -> str:
    return f"kiwi={kiwi_version()}|algo={ALGO_VERSION}"


def dictionary_words(titles: Iterable[str]) -> list[str]:
    """User-dictionary entries from vault vocabulary (titles, aliases,
    wikilink targets, tags): Hangul-bearing words of 2-20 chars."""
    from .hangul import nfc

    out: set[str] = set()
    for t in titles:
        for w in _WORD_SPLIT.split(nfc(str(t))):
            if 2 <= len(w) <= 20 and _HANGUL.search(w) and not w.isdigit():
                out.add(w)
    return sorted(out)


class MorphAnalyzer:
    def __init__(self, words: list[str]):
        from kiwipiepy import Kiwi

        import os

        self.kiwi = Kiwi(num_workers=min(4, os.cpu_count() or 1))
        for w in words:
            try:
                self.kiwi.add_user_word(w, "NNP", 0)
            except Exception:
                pass  # duplicate / invalid entry: Kiwi refuses, we move on
        self.words = words

    @staticmethod
    def _terms(tokens) -> list[str]:
        out: list[str] = []
        run: list = []

        def flush():
            if len(run) >= 2 and any(t.tag in _NOUNISH for t in run):
                out.append("".join(t.form for t in run).lower())
            run.clear()

        for t in tokens:
            tag = t.tag.split("-", 1)[0]  # VV-R / VA-I → VV / VA
            if tag in _CONTENT:
                out.append(t.form.lower())
            if tag in _COMPOUND:
                if run and run[-1].start + run[-1].len != t.start:
                    flush()
                run.append(t)
            else:
                flush()
        flush()
        return out

    def terms(self, text: str) -> list[str]:
        if not text or not text.strip():
            return []
        try:
            return self._terms(self.kiwi.tokenize(text))
        except Exception:
            return []

    def index_texts(self, texts: list[str]) -> list[str]:
        if not texts:
            return []
        try:
            results = self.kiwi.tokenize([t or " " for t in texts])
            return [" ".join(self._terms(toks)) for toks in results]
        except Exception:
            return [" ".join(self.terms(t)) for t in texts]


def _analyzer(words: list[str]) -> MorphAnalyzer:
    key = hashlib.sha256("\n".join(words).encode("utf-8")).hexdigest()
    with _LOCK:
        a = _ANALYZERS.get(key)
        if a is None:
            a = MorphAnalyzer(words)
            if len(_ANALYZERS) >= 2:
                _ANALYZERS.pop(next(iter(_ANALYZERS)))
            _ANALYZERS[key] = a
        return a


def stored_words(store) -> list[str]:
    raw = store.get_meta("morph_dict")
    try:
        words = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        words = []
    return [w for w in words if isinstance(w, str)]


def index_analyzer(store) -> MorphAnalyzer:
    """The analyzer matching what is (or is about to be) in chunks_morph."""
    return _analyzer(stored_words(store))


def query_terms(engine: "Engine", query: str) -> list[str]:
    """Morpheme terms of a query, or [] when the leg is off/unavailable or the
    index holds no morpheme rows yet."""
    if not enabled(engine.cfg):
        return []
    store = engine.store
    if store.get_meta("morph_signature") != signature():
        return []  # not built (yet) with this analyzer · skip the leg
    try:
        terms = index_analyzer(store).terms(query)
        # the leg exists for Korean morphology: an all-English/number query
        # gains nothing from it (Kiwi passes foreign words through unstemmed)
        # and would only double-count the BM25 leg · measured as a paraphrase
        # regression on the English multihop variants
        return terms if any(_HANGUL.search(t) for t in terms) else []
    except Exception:
        log.debug("morph query analysis failed", exc_info=True)
        return []


def _vault_vocabulary(store) -> list[str]:
    words: list[str] = []
    for _doc, _path, title, aliases in store.title_rows():
        words.append(title)
        words.extend(aliases)
    for links in store.doc_wikilinks().values():
        words.extend(str(x) for x in links)
    for row in store.tag_counts():
        words.extend(str(row["tag"]).split("/"))
    return dictionary_words(words)


def sync(engine: "Engine", progress=None) -> int:
    """Bring chunks_morph up to date after an index sync. Returns the number
    of chunks (re)tokenized. Cheap when nothing changed: one meta read, one
    vocabulary diff, one missing-rows probe."""
    store = engine.store
    if not enabled(engine.cfg):
        return 0
    n = 0
    sig = signature()
    new_words = _vault_vocabulary(store)
    old_words = stored_words(store)
    if store.get_meta("morph_signature") != sig:
        # analyzer/algorithm changed (or first build): rebuild everything
        store.clear_morph()
        store.set_meta("morph_dict", json.dumps(new_words, ensure_ascii=False))
        old_words = new_words
        store.set_meta("morph_signature", sig)
    elif new_words != old_words:
        added = set(new_words) - set(old_words)
        removed = set(old_words) - set(new_words)
        store.set_meta("morph_dict", json.dumps(new_words, ensure_ascii=False))
        analyzer = _analyzer(new_words)
        touched: dict[int, str] = {}
        for w in sorted(added | removed):
            for cid, text in store.chunks_containing(w):
                touched[cid] = text
        if touched:
            ids = list(touched)
            for i in range(0, len(ids), 512):
                part = ids[i:i + 512]
                morph = analyzer.index_texts([touched[c] for c in part])
                store.put_morph_many(dict(zip(part, morph)))
            n += len(ids)
    analyzer = _analyzer(new_words)
    # backfill: chunks indexed while Kiwi was absent / the leg was off, or
    # written by a path that did not pass morph text
    while True:
        missing = store.chunks_without_morph(limit=1024)
        if not missing:
            break
        morph = analyzer.index_texts([t for _c, t in missing])
        store.put_morph_many({cid: m for (cid, _t), m in zip(missing, morph)})
        n += len(missing)
        if progress:
            progress(f"morph index: {n} chunks")
    return n

"""RETRIEVAL-3: fusion that cannot bury a confident leg, reference time /
as-of, extended relative-date parsing, aggregate-intent breadth and
deterministic multi-query, turn selection for ask()."""

from __future__ import annotations

from datetime import datetime

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.temporal import parse_temporal


def _day(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts).date().isoformat() if ts else None


def _noon(y: int, m: int, d: int) -> float:
    return datetime(y, m, d, 12, 0).timestamp()


@pytest.fixture
def mk(fakes):
    """Engine factory with config overrides (fake embedder, no network)."""
    dim, fake = fakes

    def make(vault, data, **over) -> Engine:
        cfg = LemoryConfig(vault=vault, data_dir=data / "data", embed_dim=dim,
                           gemini_api_key="test", chunk_chars=400, chunk_overlap=60, **over)
        return Engine(cfg, llm=fake())
    return make


@pytest.fixture
def cli_env(tmp_path, monkeypatch, fakes, vault):
    import lemory.interfaces.cli as cli
    from lemory.config import load_config

    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "LEMORY_VAULT",
                "LEMORY_DATA_DIR", "LEMORY_PROVIDER"):
        monkeypatch.delenv(var, raising=False)
    work = tmp_path / "cwd"
    work.mkdir()
    monkeypatch.chdir(work)
    dim, fake = fakes

    def make_engine(**kw):
        cfg = load_config(**kw).model_copy(update={"gemini_api_key": "test",
                                                   "embed_dim": dim, "provider": "gemini",
                                                   "data_dir": tmp_path / "clidata"})
        return Engine(cfg, llm=fake())
    monkeypatch.setattr(cli, "create_engine", make_engine)
    return cli.app


# ------------------------------------------------------------------ fusion
def test_rrf_group_is_one_ballot():
    from lemory.retrieval.search import rrf_fuse

    a = [(1, 1.0), (2, 0.5)]
    b = [(1, 1.0), (3, 0.5)]
    summed = rrf_fuse([(a, 1.0), (b, 1.0)], 10)
    one = rrf_fuse([(a, 1.0, "lex"), (b, 1.0, "lex")], 10)
    assert summed[1] == pytest.approx(2 / 11)
    assert one[1] == pytest.approx(1 / 11)  # same evidence, not two votes
    assert one[3] == pytest.approx(1 / 12) and one[2] == pytest.approx(1 / 12)
    # ungrouped lists still add up next to a group
    mixed = rrf_fuse([(a, 1.0, "lex"), (b, 1.0, "lex"), ([(3, 1.0)], 2.0)], 10)
    assert mixed[3] == pytest.approx(1 / 12 + 2 / 11)


def test_lexical_len_scale_clamps():
    from lemory.retrieval.search import lexical_len_scale

    assert lexical_len_scale(8, 8.0) == 1.0
    assert lexical_len_scale(2, 8.0) == 0.5
    assert lexical_len_scale(6, 8.0) == pytest.approx(0.75)
    assert lexical_len_scale(40, 8.0) == 2.0
    assert lexical_len_scale(5, 0.0) == 1.0  # off
    assert lexical_len_scale(0, 8.0) == 1.0


def test_fusion_defaults():
    cfg = LemoryConfig()
    assert cfg.rrf_k == 10 and cfg.lexical_variant_ballot and cfg.typo_stem_guard
    assert cfg.lexical_len_ref == 8.0 and cfg.verbatim_min_tokens_ko == 9


def test_typo_stem_guard_keeps_inflected_korean(engine, vault):
    from lemory.retrieval.search import correct_typos

    (vault / "가구.md").write_text("침대 위에 이불. 현대의 가구 디자인 이야기.",
                                   encoding="utf-8")
    engine.index()
    st = engine.store
    # '침대의' = known stem '침대' + particle: a valid word, never "corrected"
    assert correct_typos(st, "침대의 크기", stem_guard=True) == "침대의 크기"
    # a real one-syllable typo is still repaired with the guard on
    assert correct_typos(st, "헌대의 가구", stem_guard=True) == "현대의 가구"


# ------------------------------------------------------- parse_temporal
@pytest.mark.parametrize("query, ref, lo, hi", [
    ("지난 화요일 점심때 누구를 만났지?", (2023, 4, 18), "2023-04-10", "2023-04-13"),
    ("What did I eat last Tuesday?", (2023, 4, 18), "2023-04-10", "2023-04-13"),
    ("지난 토요일에 뭐 했지", (2023, 4, 22), "2023-04-14", "2023-04-17"),
    ("이번 주 금요일 회의", (2023, 7, 1), "2023-06-29", "2023-07-02"),
    ("지난 주말에 간 곳", (2023, 5, 26), "2023-05-20", "2023-05-22"),
    ("last weekend", (2023, 5, 26), "2023-05-20", "2023-05-22"),
    ("지난 한 달 동안 본 영화", (2023, 7, 1), "2023-06-01", "2023-07-02"),
    ("최근 2주 동안 운동", (2023, 7, 1), "2023-06-17", "2023-07-02"),
    ("in the past 3 months", (2023, 7, 1), "2023-04-01", "2023-07-02"),
    ("what did I buy two weeks ago", (2023, 7, 1), "2023-06-14", "2023-06-21"),
    ("두 달 전에 산 신발", (2023, 3, 11), "2022-12-27", "2023-01-27"),
    ("3개월 전에 시작한 취미", (2023, 7, 1), "2023-03-17", "2023-04-17"),
    ("작년에 간 여행", (2023, 5, 1), "2022-01-01", "2023-01-01"),
    ("last year", (2023, 5, 1), "2022-01-01", "2023-01-01"),
    ("재작년", (2023, 5, 1), "2021-01-01", "2022-01-01"),
    ("올해 읽은 책", (2023, 5, 1), "2023-01-01", "2023-05-02"),
    ("this year", (2023, 5, 1), "2023-01-01", "2023-05-02"),
    ("그끄저께", (2023, 5, 10), "2023-05-07", "2023-05-08"),
    # a bare 'last month' stays the calendar month
    ("last month", (2023, 7, 1), "2023-06-01", "2023-07-01"),
])
def test_parse_temporal_windows(query, ref, lo, hi):
    t = parse_temporal(query, now=_noon(*ref))
    assert (_day(t.range_start), _day(t.range_end)) == (lo, hi), query


@pytest.mark.parametrize("query", [
    "Turbocharged Tuesdays event",   # a name, not a date
    "매주 화요일 수업",               # recurring
    "다음 화요일 약속",               # future
    "금요일에는 뭐 해?",              # habitual weekday
])
def test_parse_temporal_no_window(query):
    t = parse_temporal(query, now=_noon(2023, 7, 1))
    assert t.range_start is None, query


# ------------------------------------------------ reference time / as-of
def _dated_vault(vault):
    (vault / "2023-04-11.md").write_text("민수랑 국수 먹었다.", encoding="utf-8")
    (vault / "2023-04-20.md").write_text("Bought a red kayak at the harbor shop.",
                                         encoding="utf-8")
    (vault / "2023-06-02.md").write_text("Sold the red kayak to a neighbour.",
                                         encoding="utf-8")


def test_engine_as_of_validates():
    with pytest.raises(ValueError):
        Engine.as_of("not a date")
    with Engine.as_of(None):
        pass
    with Engine.as_of("2023-04-18"):
        from lemory.retrieval.temporal import reference_time

        assert _day(reference_time(None)) == "2023-04-18"


def test_search_now_resolves_relative_dates(engine, vault):
    _dated_vault(vault)
    engine.index()
    # the note shares no word with the question: only the window finds it
    q = "지난 화요일에 누구를 만났지?"
    from lemory.retrieval.search import hybrid_search

    with Engine.as_of(_noon(2023, 4, 18)):
        res = hybrid_search(engine, q, k=3)
    top = [h.title for h in res.hits]
    assert "2023-04-11" in top, top
    assert any("temporal" in res.signals.get(h.chunk_id, ()) for h in res.hits
               if h.title == "2023-04-11")
    hits = engine.search(q, k=3, now="2023-04-18")
    assert "2023-04-11" in [h.title for h in hits]


def test_asof_cutoff_off_by_default_and_hides_later_notes(mk, vault, tmp_path):
    _dated_vault(vault)
    eng = mk(vault, tmp_path)
    try:
        eng.index()
        assert eng.cfg.asof_cutoff is False
        titles = [h.title for h in eng.search("red kayak", k=8, now="2023-05-01")]
        assert "2023-06-02" in titles
    finally:
        eng.close()
    eng = mk(vault, tmp_path / "b", asof_cutoff=True)
    try:
        eng.index()
        titles = [h.title for h in eng.search("red kayak", k=8, now="2023-05-01")]
        assert "2023-04-20" in titles and "2023-06-02" not in titles
        # the cut-off moves with the reference time
        titles = [h.title for h in eng.search("red kayak", k=8, now="2023-06-02")]
        assert "2023-06-02" in titles
    finally:
        eng.close()


def test_temporal_open_end_reaches_later_notes(mk, vault, tmp_path):
    from lemory.retrieval.search import hybrid_search

    (vault / "2023-04-11.md").write_text("Plain diary line.", encoding="utf-8")
    # the week's event, recorded days later
    (vault / "2023-04-17.md").write_text("Polished my hiking boots.", encoding="utf-8")
    q = "what did I do last Tuesday?"
    for open_end, expect in ((True, True), (False, False)):
        eng = mk(vault, tmp_path / str(open_end), temporal_open_end=open_end)
        try:
            eng.index()
            with Engine.as_of(_noon(2023, 4, 18)):
                res = hybrid_search(eng, q, k=5)
            sig = {h.title: res.signals.get(h.chunk_id, set()) for h in res.hits}
            assert ("temporal" in sig.get("2023-04-17", set())) is expect, sig
            assert "temporal" in sig["2023-04-11"]
        finally:
            eng.close()


def test_harness_question_ts():
    import sys
    from pathlib import Path

    suite = Path(__file__).resolve().parents[1] / "benchmarks" / "suite2026"
    if not (suite / "suite_common.py").exists():
        pytest.skip("benchmark suite not present")
    sys.path.insert(0, str(suite))
    try:
        from suite_common import asof_overrides, question_ts
    finally:
        sys.path.remove(str(suite))
    ts = question_ts({"question_date": "2023/05/28 (Sun) 06:47"})
    assert datetime.fromtimestamp(ts) == datetime(2023, 5, 28, 6, 47)
    assert question_ts({}) is None
    assert asof_overrides({"setting": "pooled"}, LemoryConfig) == {"asof_cutoff": True}
    assert asof_overrides({"setting": "per-question"}, LemoryConfig) == {}


def test_cli_as_of_option(cli_env, vault):
    from typer.testing import CliRunner

    _dated_vault(vault)
    r = CliRunner().invoke(cli_env, ["search", "지난 화요일에 누구를 만났지?", "--json",
                                     "--k", "3", "--as-of", "2023-04-18",
                                     "--vault", str(vault)])
    assert r.exit_code == 0, r.output
    r = CliRunner().invoke(cli_env, ["search", "x", "--as-of", "someday",
                                     "--vault", str(vault)])
    assert r.exit_code != 0


# ------------------------------------------- aggregate intent / sub-queries
@pytest.mark.parametrize("query, kind", [
    ("자전거랑 노트북 중에 뭘 먼저 샀지?", "order"),
    ("Which did I visit first, the museum or the zoo?", "order"),
    ("요가 수업에 총 몇 번 갔어?", "count"),
    ("How many books did I read this year?", "count"),
    ("내 고양이 이름이 뭐야?", None),
    ("What is my cat's name?", None),
    ("Can you summarize what I learned about the garden?", "summary"),
    ("Given my diet log, sleep notes, step counts, and weight entries, what changed?",
     "summary"),
    ("How can I improve my overall sleep?", None),
    ("Hey, so, what is my cat's name?", None),  # commas, but no list
])
def test_aggregate_intent(query, kind):
    from lemory.retrieval.intent import aggregate_intent

    assert aggregate_intent(query) == kind


def test_sub_queries_split_both_sides():
    from lemory.retrieval.intent import sub_queries

    subs = sub_queries("Which did I visit first, the museum or the zoo?")
    assert subs == ["Which did I visit first, the museum",
                    "Which did I visit first, the zoo"], subs
    subs = sub_queries("자전거랑 노트북 중에 뭘 먼저 샀지?")
    assert any(s.startswith("자전거") and "노트북" not in s for s in subs), subs
    subs = sub_queries("I went to workshops, lectures, and conferences. How many in total?")
    assert len(subs) == 3 and all(s != subs[0] for s in subs[1:]), subs
    assert sub_queries("What is my cat's name?") == []
    assert len(sub_queries("a, b, c, d, e, f and g items?", max_n=2)) <= 2


def _chat_vault(vault):
    long_turns = "\n\n".join(
        f"**user**: I tuned the road bike gears again, attempt {i}, chain skipped."
        f"\n\n**assistant**: Try indexing the derailleur cable, step {i}."
        for i in range(8))
    (vault / "Bike session.md").write_text(long_turns, encoding="utf-8")
    (vault / "Laptop.md").write_text("Bought a new laptop for travel; it has a bike sticker.",
                                      encoding="utf-8")
    (vault / "Kayak.md").write_text("Rented a kayak; carried it on the bike rack.",
                                    encoding="utf-8")


def test_breadth_spreads_aggregate_question_over_notes(mk, vault, tmp_path):
    from lemory.retrieval.search import hybrid_search

    _chat_vault(vault)
    q = "How many times did I do things with the bike in total?"
    eng = mk(vault, tmp_path / "on", aggregate_note_cap=1, aggregate_search_heads=1.0)
    try:
        eng.index()
        res = hybrid_search(eng, q, k=4)
        docs = [h.doc_id for h in res.hits]
        assert len(docs) == len(set(docs))  # 1.0 = one chunk per note
        # heads: the first 2 slots note-diverse, then further turns of the
        # notes found (turn selection) in fused order
        res2 = hybrid_search(eng, q, k=6, heads=2)
        d2 = [h.doc_id for h in res2.hits]
        assert len(set(d2[:2])) == 2 and len(set(d2)) < len(d2)
        # a single-fact question is untouched by the breadth setting
        one = hybrid_search(eng, "derailleur cable indexing", k=4)
        assert len({h.doc_id for h in one.hits}) < len(one.hits)
    finally:
        eng.close()


def test_breadth_heads_for_ask(mk, vault, tmp_path):
    from lemory.retrieval.answer import _breadth_heads

    eng = mk(vault, tmp_path, aggregate_note_cap=1)
    try:
        assert eng.cfg.aggregate_ask_heads == 0.5
        assert _breadth_heads(eng, "How many trips did I take in total?", 16) == 8
        assert _breadth_heads(eng, "What is my cat's name?", 16) is None
        eng.cfg.aggregate_ask_heads = 1.0
        assert _breadth_heads(eng, "How many trips did I take in total?", 16) is None
        eng.cfg.aggregate_ask_heads = 0.5
        eng.cfg.aggregate_note_cap = 0
        assert _breadth_heads(eng, "How many trips did I take in total?", 16) is None
    finally:
        eng.close()


def test_multi_query_brings_both_sides(mk, vault, tmp_path, monkeypatch):
    import lemory.retrieval.intent as intent_mod
    from lemory.retrieval.search import hybrid_search

    (vault / "Zoo trip.md").write_text("Saw the penguins at the city zoo with Mina.",
                                       encoding="utf-8")
    (vault / "Museum day.md").write_text("Visited the science museum; the dinosaur hall.",
                                         encoding="utf-8")
    q = "Which did I visit first, the museum or the zoo?"
    eng = mk(vault, tmp_path / "off")
    try:
        eng.index()
        assert eng.cfg.multi_query is False  # off by default
        base = [h.title for h in hybrid_search(eng, q, k=3).hits]
    finally:
        eng.close()
    assert "Zoo trip" not in base, base  # the toy embedder buries one side
    # pin the sub-queries (their splitting is tested above) to check the
    # fusion: a side the original query ranks low enters the top k
    monkeypatch.setattr(intent_mod, "sub_queries",
                        lambda query, max_n=3: ["the museum visit", "penguins at the city zoo"])
    eng = mk(vault, tmp_path / "on", multi_query=True, multi_query_weight=1.0)
    try:
        eng.index()
        res = hybrid_search(eng, q, k=3)
        titles = [h.title for h in res.hits]
        assert "Zoo trip" in titles and "Museum day" in titles, titles
        assert any("subquery" in s for s in res.signals.values())
    finally:
        eng.close()


def test_total_cue_is_a_word_not_a_syllable():
    """'총' counts as a total cue only as its own word or prefix ('총 얼마',
    '총합', '총비용'), not inside other words ('총무팀', '권총')."""
    from lemory.retrieval.intent import aggregate_intent

    assert aggregate_intent("지난달 총 얼마를 썼지") == "count"
    assert aggregate_intent("출장 총비용 알려줘") == "count"
    assert aggregate_intent("총무팀 연락처") is None
    assert aggregate_intent("권총 사건 기사") is None


def test_search_heads_fraction_is_configurable(tmp_path):
    """Plain search on a breadth question keeps ceil(k * aggregate_search_heads)
    note-diverse slots; an explicit heads argument (ask) wins."""
    from unittest.mock import patch

    from lemory.retrieval import search as S

    class Cfg:
        aggregate_note_cap = 1
        aggregate_search_heads = 0.7
        multi_query = False

    class Eng:
        cfg = Cfg()

    seen = {}

    def fake_once(engine, query, **kw):
        seen.update(kw)
        return S.SearchResult(hits=[])

    with patch.object(S, "_search_once", fake_once):
        S.hybrid_search(Eng(), "지금까지 모두 몇 번 갔지", k=10)
        assert seen.get("heads") == 7
        S.hybrid_search(Eng(), "지금까지 모두 몇 번 갔지", k=10, heads=3)
        assert seen.get("heads") == 3
        Eng.cfg.aggregate_search_heads = 1.0
        seen.clear()
        S.hybrid_search(Eng(), "지금까지 모두 몇 번 갔지", k=10)
        assert seen.get("heads") is None

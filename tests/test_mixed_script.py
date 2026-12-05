"""Latin words written without a space next to Hangul ('Tom이라는',
'Notion에서') must match their bare form and each other; the temporal leg can
search a window instead of listing it."""
from __future__ import annotations

from datetime import datetime

from lemory.storage.sqlite_store import (FTS_TEXT_VERSION, _fts_escape, fts_index_text,
                                         glued_latin_words)


def test_glued_latin_words_keeps_words_and_drops_numbers():
    text = "Tom이라는 남자, Notion에서 iPhone15로 찍은 300만원 5월 B2B는 A안 GPT-4를"
    assert glued_latin_words(text) == ["Tom", "Notion", "iPhone15", "B2B"]
    assert glued_latin_words("plain English and 순수 한글") == []


def test_index_text_and_query_carry_the_bare_word():
    assert fts_index_text("Notion에서 정리").split()[-1] == "Notion"
    q = _fts_escape("Tom이었어?")
    assert '"Tom"' in q and '"Tom이었어?"' in q
    # a word already standing alone is not repeated
    assert _fts_escape("Notion 회의록").count('"Notion"') == 1


def _mk(vault, name, body):
    (vault / name).write_text(body, encoding="utf-8")


def test_bare_word_finds_the_glued_mention(engine, vault):
    _mk(vault, "회의.md", "회의록은 Notion에서 정리했다. 다음 주에 다시 본다.\n")
    _mk(vault, "봉사.md", "자선 행사에서 그 단체 일을 하는 Tom이라는 남자를 만났다.\n")
    engine.index()
    for query, want in (("Notion", "회의.md"), ("Tom이었어?", "봉사.md"), ("Tom", "봉사.md")):
        paths = [h.path for h in engine.search(query, k=5, mode="bm25")]
        assert want in paths, (query, paths)


def test_old_index_is_upgraded_once_without_embedding(engine, vault):
    _mk(vault, "회의.md", "회의록은 Notion에서 정리했다.\n")
    engine.index()
    store = engine.store
    assert store.get_meta("fts_text_v") == FTS_TEXT_VERSION
    # an index written before the change: rows without the bare words
    c = store.conn()
    rows = c.execute("SELECT c.id AS id, c.text AS text FROM chunks c").fetchall()
    c.execute("DELETE FROM chunks_fts")
    for r in rows:
        c.execute("INSERT INTO chunks_fts(rowid, text, title, heading) VALUES(?,?,?,?)",
                  (r["id"], r["text"], "", ""))
    c.execute("DELETE FROM meta WHERE key='fts_text_v'")
    c.commit()
    assert "회의.md" not in [h.path for h in engine.search("Notion", k=5, mode="bm25")]

    embedded_before = engine.llm.calls["embed"]
    rep = engine.index()
    assert not rep.errors
    assert engine.llm.calls["embed"] == embedded_before  # text only, no re-embedding
    assert store.get_meta("fts_text_v") == FTS_TEXT_VERSION
    assert "회의.md" in [h.path for h in engine.search("Notion", k=5, mode="bm25")]
    assert c.execute("SELECT count(*) FROM chunks_fts").fetchone()[0] == len(rows)


def test_failed_upgrade_is_reported_not_raised(engine, vault, monkeypatch):
    engine.index()
    engine.store.conn().execute("DELETE FROM meta WHERE key='fts_text_v'")
    engine.store.conn().commit()

    def boom():
        raise RuntimeError("disk full")

    monkeypatch.setattr(engine.store, "rebuild_fts", boom)
    rep = engine.index()
    assert any(e.startswith("fts:") for e in rep.errors)
    assert engine.store.get_meta("fts_text_v") is None  # retried on the next pass
    assert engine.search("Mercury", k=3)


# ------------------------------------------------------------ temporal leg
def test_temporal_leg_searches_the_window_when_given_a_query_vector(engine, vault):
    from lemory.retrieval.search import _temporal_leg

    for day in range(1, 13):
        _mk(vault, f"log-{day:02d}.md",
            f"---\ndate: 2026-06-{day:02d}\n---\n점심 메뉴와 날씨 이야기 {day}.\n")
    _mk(vault, "race.md",
        "---\ndate: 2026-06-02\n---\n오늘 트라이애슬론 대회를 완주했다. 수영 자전거 달리기.\n")
    engine.index()
    store = engine.store
    lo = datetime(2026, 6, 1).timestamp()
    hi = datetime(2026, 7, 1).timestamp()
    path_of = lambda cid: store.get_chunks([cid])[cid].path  # noqa: E731

    listed = _temporal_leg(store, lo, hi, 4)
    assert path_of(listed[0][0]) == "log-12.md"  # newest first

    qv = engine.embed_query_cached("트라이애슬론 대회 완주")
    searched = _temporal_leg(store, lo, hi, 4, qv=qv)
    assert path_of(searched[0][0]) == "race.md"
    assert len({path_of(c) for c, _ in searched}) == len(searched)  # one chunk per note


def test_temporal_leg_rank_is_a_config_switch(engine, vault):
    from unittest.mock import patch

    from lemory.config import LemoryConfig
    from lemory.retrieval import search as S

    assert LemoryConfig.model_fields["temporal_leg_rank"].default == "recency"
    _mk(vault, "race.md", "---\ndate: 2026-06-02\n---\n트라이애슬론 대회를 완주했다.\n")
    engine.index()
    now = datetime(2026, 6, 20, 12, 0).timestamp()
    seen = []
    orig = S._temporal_leg

    def spy(*a, **kw):
        seen.append(kw.get("qv") is not None)
        return orig(*a, **kw)

    single, listing = "이번 달에 나간 대회 이름", "이번 달에 나간 대회는 모두 몇 번이야"
    want = {"aggregate": [False, True], "relevance": [True, True], "recency": [False, False]}
    with patch.object(S, "_temporal_leg", spy):
        for mode, expected in want.items():
            engine.cfg.temporal_leg_rank = mode
            seen.clear()
            engine.search(single, k=5, now=now)
            engine.search(listing, k=5, now=now)
            assert seen == expected, (mode, seen)


def test_chunk_similarities_same_on_matrix_and_row_paths(engine, vault, monkeypatch):
    """A large (ANN-backed) vault reads only the asked rows; the numbers must
    equal the in-memory matrix path."""
    engine.index()
    store = engine.store
    ids = [r["id"] for r in store.conn().execute("SELECT id FROM chunks WHERE vec IS NOT NULL")]
    assert ids
    qv = engine.embed_query_cached("pricing pilot")
    exact = store.chunk_similarities(qv, ids)
    monkeypatch.setattr(store, "vector_index_kind", lambda: "ivf-int8")
    rows = store.chunk_similarities(qv, ids + [10**9])  # an unknown id is skipped
    assert set(rows) == set(exact) == set(ids)
    assert all(abs(rows[i] - exact[i]) < 1e-5 for i in ids)
    assert store.chunk_similarities(qv, []) == {}


def test_typo_repair_leaves_glued_latin_words_alone(engine, vault):
    """The Hangul tail of 'Tom이었어' is an ending, not a misspelt word: with a
    near-spelled indexed word around ('이어') it used to become 'Tom이어'."""
    from lemory.retrieval.search import correct_typos

    _mk(vault, "회의.md", "회의록은 Notion에서 정리했다. GPT를 써서 요약했다. Tom이라는 사람도 왔다.\n"
                         "이어 다음 안건으로 넘어갔다.\n")
    engine.index()
    assert engine.store.token_known("이어")
    for q in ("Tom이었어", "아니면 Tom이었어?", "GPT였습니다", "Notion에서는"):
        assert correct_typos(engine.store, q, stem_guard=True) == q, q
    # a free-standing misspelt Hangul word is still repaired
    assert correct_typos(engine.store, "회의륵", stem_guard=True) != "회의륵"

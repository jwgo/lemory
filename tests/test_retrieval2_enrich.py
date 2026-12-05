"""RETRIEVAL-2: a stub note (frontmatter-only, found through the enrichment
chunk that quotes the notes mentioning it) stays findable by its identifier."""

from __future__ import annotations

from lemory.storage import Store


def _engine(tmp_path, fakes, vault):
    from lemory.config import LemoryConfig
    from lemory.engine import Engine

    dim, fake = fakes
    cfg = LemoryConfig(vault=vault, data_dir=tmp_path / "data", embed_dim=dim,
                       gemini_api_key="test")
    return Engine(cfg, llm=fake())


def test_exact_identifier_query_finds_its_stub_note(tmp_path, fakes):
    v = tmp_path / "v"
    (v / "people").mkdir(parents=True)
    (v / "chat").mkdir()
    (v / "people" / "emp_4471.md").write_text(
        "---\nname: Dana Okafor\nrole: engineer\n---\n", encoding="utf-8")
    for i, topic in enumerate(["latency budget for the ranking service",
                               "rollout plan for the billing migration"]):
        (v / "chat" / f"day{i}.md").write_text(
            f"# Day {i}\n\nemp_4471 proposed the {topic} during standup today. "
            f"The team agreed to revisit the {topic} next sprint.\n\n"
            "Other unrelated chatter about lunch and the office move.\n",
            encoding="utf-8")
    eng = _engine(tmp_path, fakes, v)
    eng.index()
    stub = eng.store.get_doc_by_path("people/emp_4471.md")
    enr = eng.store.conn().execute(
        "SELECT text FROM chunks WHERE doc_id=? AND heading=?",
        (stub.id, Store.ENRICH_HEADING)).fetchone()
    assert enr and "latency budget" in enr[0]  # the mentions were quoted in
    top3 = [h.path for h in eng.search("emp_4471", k=3)]
    assert "people/emp_4471.md" in top3
    eng.close()

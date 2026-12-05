"""`[[folder/note]]` wikilinks (Obsidian's path link format) resolve like
`[[note]]`: they make graph edges and are not reported as broken."""
from __future__ import annotations

from lemory.config import LemoryConfig
from lemory.engine import Engine


def test_path_style_wikilinks_resolve_and_are_not_broken(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "v"
    (v / "일지").mkdir(parents=True)
    (v / "a" / "x").mkdir(parents=True)
    (v / "b" / "x").mkdir(parents=True)
    (v / "일지" / "2026-12-01.md").write_text("# 2026-12-01\n장애 대응.\n", encoding="utf-8")
    (v / "a" / "x" / "공통.md").write_text("# 공통 a\n", encoding="utf-8")
    (v / "b" / "x" / "공통.md").write_text("# 공통 b\n", encoding="utf-8")
    (v / "회고.md").write_text(
        "# 회고\n[[일지/2026-12-01|그날]] 과 [[일지/2026-12-01.md]] 참고. "
        "[[a/x/공통]] 은 경로로, [[x/공통]] 은 두 노트가 겹쳐 모호하다. [[없는/노트]]\n",
        encoding="utf-8")
    cfg = LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim, gemini_api_key="test")
    eng = Engine(cfg, llm=Fake())
    try:
        eng.index()
        ids = {d.path: d.id for d in eng.store.all_docs()}
        edges = {(s, t) for s, t, kind, _w in eng.store.all_links() if kind == "wiki"}
        src = ids["회고.md"]
        assert (src, ids["일지/2026-12-01.md"]) in edges
        assert (src, ids["a/x/공통.md"]) in edges
        assert (src, ids["b/x/공통.md"]) not in edges          # ambiguous suffix: no guess
        broken = {b["target"] for b in eng.find_drift()["broken_wikilinks"]}
        assert "일지/2026-12-01" not in broken and "a/x/공통" not in broken
        assert "없는/노트" in broken
    finally:
        eng.close()

"""Rename aliases: a stated rename lets a query with the new name reach the
notes written under the old one (and back)."""
from __future__ import annotations

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.renames import alias_variants, extract_renames, rename_pairs


@pytest.mark.parametrize("text, pair", [
    ("I'd like to suggest renaming the product from onForceX to ActionGenie.", ("onForceX", "ActionGenie")),
    ("We renamed the project from Atlas to Orion last week", ("Atlas", "Orion")),
    ("Heimdall has been renamed to Gatekeeper.", ("Heimdall", "Gatekeeper")),
    ("PayCore (formerly PayHub) ships today", ("PayHub", "PayCore")),
    ("Bifrost is now called Rainbow.", ("Bifrost", "Rainbow")),
    ("명칭: 아틀라스 → 오리온으로 확정", ("아틀라스", "오리온")),
    ("온포스X에서 액션지니로 제품명 변경 확정", ("온포스X", "액션지니")),
    ("이름을 아틀라스에서 오리온으로 바꿨다", ("아틀라스", "오리온")),
    ("오리온(구 아틀라스) 회의록", ("아틀라스", "오리온")),
])
def test_extracts_stated_renames(text, pair):
    assert pair in extract_renames(text)


@pytest.mark.parametrize("text", [
    "@eid_fd8cecea renamed the channel to develop-emma-ActionGenie.",  # no old name stated
    "The rename went fine.",
    "이름이 뭐였지?",
    "결제 서버를 페이코어로 이름을 변경했다",  # object is a phrase: no guess
    "from 2024 to 2025 the team grew",
])
def test_no_rename_without_both_names(text):
    assert extract_renames(text) == []


def test_variants_swap_whole_names_only():
    pairs = {"actiongenie": ["onForceX"], "onforcex": ["ActionGenie"]}
    assert alias_variants("Market report for the ActionGenie product?", pairs) == \
        ["Market report for the onForceX product?"]
    assert alias_variants("ActionGenies everywhere", pairs) == []
    assert alias_variants("nothing here", pairs) == []


def test_old_name_notes_are_found_by_the_new_name(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "market report.md").write_text(
        "# Market research report\nThe onForceX market research report was written by eid_01 "
        "and reviewed by eid_02.\n", encoding="utf-8")
    (v / "chat.md").write_text(
        "# general\nTo align with branding, renaming the product from onForceX to ActionGenie.\n",
        encoding="utf-8")
    for i in range(6):
        (v / f"other{i}.md").write_text(f"# ActionGenie update {i}\nActionGenie sprint notes {i}.\n",
                                        encoding="utf-8")
    cfg = LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim, gemini_api_key="test")
    eng = Engine(cfg, llm=Fake())
    try:
        eng.index()
        assert rename_pairs(eng.store) == {"onforcex": ["ActionGenie"], "actiongenie": ["onForceX"]}
        q = "who wrote the market research report for ActionGenie"
        eng.cfg.rename_aliases = False
        off = [h.path for h in eng.search(q, k=3, mode="fast")]
        eng.cfg.rename_aliases = True
        on = [h.path for h in eng.search(q, k=3, mode="fast")]
        assert "market report.md" in on
        assert on.index("market report.md") <= (off.index("market report.md") if "market report.md" in off else 99)
    finally:
        eng.close()

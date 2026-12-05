"""ANSWER-3: entity cards · the one-hop ID/name → note join in ask() context.

A hit that names another note by its exact title/alias gets that note's
card appended (labelled, numbered on, own budget) when the note is not
already in the context; primary hits are never displaced or reordered."""
from __future__ import annotations

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.answer import compose, gather
from lemory.retrieval.entity_cards import CARD_HEADING, TitleMatcher, entity_cards
from lemory.retrieval.views import cited_numbers


@pytest.fixture
def cv(tmp_path):
    v = tmp_path / "cv"
    (v / "customers").mkdir(parents=True)
    (v / "people").mkdir()
    (v / "bugs").mkdir()
    (v / "customers" / "CUST-0088.md").write_text(
        "---\ncustomer_id: CUST-0088\ncompany: BlueWave\n---\n"
        "# Frank Lewis (CUST-0088)\n\n- name: Frank Lewis\n- role: Product Manager\n",
        encoding="utf-8")
    (v / "customers" / "CUST-0093.md").write_text(
        "---\ncompany: NextGenTech\n---\n# Ann (CUST-0093)\n\n- company: NextGenTech\n",
        encoding="utf-8")
    (v / "people" / "김민수.md").write_text(
        "---\nrole: 백엔드 엔지니어\n---\n김민수는 결제 서버 담당이다.\n", encoding="utf-8")
    (v / "회의록.md").write_text(  # a LONG note with a short common title
        "# 회의록\n\n" + ("이 문서는 여러 회의의 긴 기록이다. " * 40) + "\n", encoding="utf-8")
    (v / "bugs" / "frozen-ui.md").write_text(
        "# Frozen UI bug\n\nThe frozen interface bug hit customer CUST-0088 hard. "
        "CUST-0088 asked for a hotfix. 김민수가 결제 쪽 frozen interface 를 고쳤다. "
        "회의록 에 남겼다.\n", encoding="utf-8")
    return v


@pytest.fixture
def ce(cv, tmp_path, fakes):
    dim, Fake = fakes
    cfg = LemoryConfig(vault=cv, data_dir=tmp_path / "cd", embed_dim=dim,
                       gemini_api_key="test", chunk_chars=400, chunk_overlap=60,
                       entity_cards=True)
    eng = Engine(cfg, llm=Fake())
    eng.index()
    yield eng
    eng.close()


def _bug_hits(ce):
    hits = gather(ce, "frozen interface bug hotfix", k=1)
    assert hits and hits[0].path == "bugs/frozen-ui.md"
    return hits


def test_title_matcher_korean_particles_and_boundaries():
    m = TitleMatcher([("김민수", 1), ("cust-0088", 2)])
    assert m.find("김민수가 고쳤다") == {1: 1}
    assert m.find("김민수님의 메모, 김민수.") == {1: 2}
    assert m.find("김민수정 씨") == {}           # a different word
    assert m.find("박김민수") == {}             # left boundary
    assert m.find("cust-0088의 요청, (cust-0088)") == {2: 2}
    assert m.find("cust-00881") == {}


def test_cards_follow_primary_hits_labelled_and_numbered(ce):
    hits = _bug_hits(ce)
    out, prompt = compose(ce, "which company had the frozen interface bug?", hits)
    assert out[: len(hits)] == hits                      # primaries untouched, first
    cards = out[len(hits):]
    paths = [c.path for c in cards]
    assert paths[0] == "customers/CUST-0088.md"          # most referenced first
    assert "people/김민수.md" in paths                   # Korean name + particle
    assert "회의록.md" not in paths                      # short title, long note: noise
    assert all(c.heading == CARD_HEADING for c in cards)
    n = len(hits) + 1
    assert f"[{n}] CUST-0088" in prompt and CARD_HEADING in prompt
    assert "company: BlueWave" in prompt
    # a citation of the card resolves to the card's source
    assert cited_numbers(f"BlueWave [{n}]", len(out)) == [n]
    assert out[n - 1].path == "customers/CUST-0088.md"


def test_cards_off_by_config_and_never_for_notes_in_context(ce):
    hits = _bug_hits(ce)
    ce.cfg.entity_cards = False
    out, prompt = compose(ce, "q", hits)
    assert out == hits and CARD_HEADING not in prompt
    ce.cfg.entity_cards = True
    cust = gather(ce, "Frank Lewis BlueWave product manager", k=3)
    assert any(h.path == "customers/CUST-0088.md" for h in cust)
    both = hits + [h for h in cust if h.path == "customers/CUST-0088.md"]
    cards = entity_cards(ce, both, budget_chars=5000)
    assert "customers/CUST-0088.md" not in [c.path for c in cards]


def test_card_budget_share_is_respected(ce):
    hits = _bug_hits(ce)
    assert entity_cards(ce, hits, budget_chars=0) == []
    one = entity_cards(ce, hits, budget_chars=200)
    assert len(one) <= 1
    ce.cfg.entity_cards_share = 0.0
    out, _ = compose(ce, "q", hits)
    assert out == hits
    ce.cfg.entity_cards_share = 0.15
    out, prompt = compose(ce, "q", hits, max_chars=14000)
    card_text = prompt.split(CARD_HEADING, 1)[1] if CARD_HEADING in prompt else ""
    assert len(card_text) <= 0.15 * 14000 + 200


def test_ambiguous_titles_get_no_card(ce, cv):
    (cv / "people" / "dup").mkdir()
    (cv / "people" / "dup" / "김민수.md").write_text("동명이인\n", encoding="utf-8")
    ce.index()
    cards = entity_cards(ce, _bug_hits(ce), budget_chars=5000)
    assert "people/김민수.md" not in [c.path for c in cards]


def test_ask_stream_marks_card_sources(ce):
    frames = list(ce.ask_stream("frozen interface bug hotfix", k=1))
    src = frames[0]["sources"]
    kinds = [s.get("kind") for s in src]
    assert kinds[0] is None and "card" in kinds
    done = frames[-1]
    assert done["done"] is True

"""ANSWER-3: exact-match search (Engine.grep) and line-range reads.

grep sees exactly what the index holds (privacy opt-outs and excluded
folders stay invisible), matches NFC on both sides, numbers lines 1-based on
the raw file, and a hit's line number reads back verbatim."""
from __future__ import annotations

import time
import unicodedata

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine


@pytest.fixture
def gv(tmp_path):
    v = tmp_path / "gv"
    (v / "고객").mkdir(parents=True)
    (v / "버그").mkdir()
    (v / ".obsidian").mkdir()
    (v / "고객" / "CUST-0088.md").write_text(
        "---\ncompany: BlueWave\n---\n# Frank Lewis (CUST-0088)\n\n- name: Frank Lewis\n"
        "- company: BlueWave\n", encoding="utf-8")
    (v / "버그" / "2026-11-26.md").write_text(
        "---\ndate: 2026-11-26\n---\n# 버그 회의\n\n"
        "고객 CUST-0088 에서 화면이 멈춘다는 보고.\n"
        "CUST-0088 재현 완료, cust-0088 로그 첨부.\n"
        "다른 고객 CUST-0093 은 영향 없음.\n", encoding="utf-8")
    (v / "버그" / "2026-12-01.md").write_text(
        "# 후속\n\nCUST-0088 패치 배포.\n가격은 a.b 형식이 아니라 axb 형식.\n",
        encoding="utf-8")
    # stored decomposed (macOS-style NFD) · must still match an NFC query
    (v / "자모.md").write_text(unicodedata.normalize("NFD", "전세 보증금은 3억\n"),
                               encoding="utf-8")
    (v / "비밀.md").write_text("---\nlemory: false\n---\nCUST-0088 비밀 메모\n",
                               encoding="utf-8")
    (v / ".obsidian" / "ws.md").write_text("CUST-0088 workspace\n", encoding="utf-8")
    (v / "AGENTS.md").write_text("CUST-0088 agent file\n", encoding="utf-8")
    return v


@pytest.fixture
def ge(gv, tmp_path, fakes):
    dim, Fake = fakes
    cfg = LemoryConfig(vault=gv, data_dir=tmp_path / "gd", embed_dim=dim,
                       gemini_api_key="test", chunk_chars=400, chunk_overlap=60)
    eng = Engine(cfg, llm=Fake())
    eng.index()
    yield eng
    eng.close()


def test_literal_grep_ranks_by_count_with_line_numbers(ge):
    res = ge.grep("CUST-0088")
    paths = [n["path"] for n in res["notes"]]
    # ranked by match count: the bug note has 3 (case-insensitive), others 2/1
    assert paths[0] == "버그/2026-11-26.md"
    first = res["notes"][0]
    assert first["matches"] == 3 and first["title"] == "2026-11-26"
    assert first["date"] == "2026-11-26"
    assert [r["line"] for r in first["lines"]] == [6, 7]  # 1-based, frontmatter counted
    assert res["total_matches"] == sum(n["matches"] for n in res["notes"])
    assert res["truncated"] is False and res["hint"] is None


def test_grep_respects_privacy_exclusions_and_agent_files(ge):
    paths = {n["path"] for n in ge.grep("CUST-0088")["notes"]}
    assert "비밀.md" not in paths
    assert not any(p.startswith(".obsidian") for p in paths)
    assert "AGENTS.md" not in paths
    with pytest.raises(ValueError) as ei:
        ge.read_lines("비밀.md")
    assert getattr(ei.value, "status", None) == 404
    assert ge.note_private("비밀.md") and ge.note_private(".obsidian/ws.md")
    assert not ge.note_private("고객/CUST-0088.md")


def test_grep_skips_a_note_opted_out_after_indexing(ge, gv):
    """Stale index: the note was indexed, then marked `lemory: false` — grep
    reads the live file, so it must honour the opt-out before re-indexing."""
    before = {n["path"] for n in ge.grep("CUST-0088")["notes"]}
    target = next(p for p in before if p.startswith("고객/"))
    f = gv / target
    f.write_text("---\nlemory: false\n---\n" + f.read_text(encoding="utf-8"), encoding="utf-8")
    after = {n["path"] for n in ge.grep("CUST-0088")["notes"]}
    assert target not in after and after == before - {target}
    # the read verb (HTTP /api/read, CLI read, deep-ask "read") refuses it too
    with pytest.raises(ValueError) as ei:
        ge.read_lines(target)
    assert getattr(ei.value, "status", None) == 404


def test_grep_case_and_literal_semantics(ge):
    assert ge.grep("cust-0088")["total_matches"] == ge.grep("CUST-0088")["total_matches"]
    cs = ge.grep("cust-0088", ignore_case=False)
    assert cs["total_matches"] == 1 and cs["notes"][0]["path"] == "버그/2026-11-26.md"
    # literal by default: '.' is not a wildcard
    lit = ge.grep("a.b")
    assert lit["total_matches"] == 1
    assert "a.b" in lit["notes"][0]["lines"][0]["text"]


def test_grep_nfc_both_sides(ge):
    nfc_q = ge.grep("보증금")
    assert [n["path"] for n in nfc_q["notes"]] == ["자모.md"]
    nfd_q = ge.grep(unicodedata.normalize("NFD", "보증금"))
    assert nfd_q["total_matches"] == 1
    assert unicodedata.is_normalized("NFC", nfc_q["notes"][0]["lines"][0]["text"])


def test_grep_folder_scope_and_context_lines(ge):
    res = ge.grep("CUST", folder="고객")
    assert {n["path"] for n in res["notes"]} == {"고객/CUST-0088.md"}
    ctx = ge.grep("CUST-0093", context_lines=1)
    row = ctx["notes"][0]["lines"][0]
    assert row["line"] == 8
    assert [b["line"] for b in row["before"]] == [7]
    assert row["after"] == [] or row["after"][0]["line"] == 9


def test_grep_line_reads_back_verbatim(ge):
    res = ge.grep("CUST-0093")
    nt = res["notes"][0]
    n = nt["lines"][0]["line"]
    got = ge.read_lines(nt["path"], start=n, end=n)
    assert got["lines"] == ["다른 고객 CUST-0093 은 영향 없음."]
    assert got["start"] == got["end"] == n and got["total_lines"] == 8
    assert nt["lines"][0]["text"] == got["lines"][0]
    # '.md' optional, backslashes tolerated
    assert ge.read_lines("버그\\2026-11-26", start=n, end=n)["lines"] == got["lines"]


def test_read_lines_paging_hint(ge):
    got = ge.read_lines("버그/2026-11-26.md", start=2, max_lines=3)
    assert got["start"] == 2 and got["end"] == 4 and got["truncated"]
    assert "start=5" in got["hint"]
    past = ge.read_lines("버그/2026-11-26.md", start=99)
    assert past["lines"] == [] and "8줄" in past["hint"]


def test_grep_no_match_hint_and_truncation(ge, gv):
    miss = ge.grep("존재하지않는문자열")
    assert miss["total_notes"] == 0 and "search_notes" in miss["hint"]
    for i in range(12):
        (gv / f"반복{i:02d}.md").write_text("공통키워드 한 줄\n" * (i + 1), encoding="utf-8")
    ge.index()
    res = ge.grep("공통키워드", limit=3)
    assert res["total_notes"] == 12 and res["shown_notes"] == 3 and res["truncated"]
    assert "12개 노트 중 3개" in res["hint"]
    assert res["notes"][0]["matches"] == 12  # most matches first
    # the character budget truncates too, but always shows at least one note
    small = ge.grep("공통키워드", max_chars=500, lines_per_note=50)
    assert small["shown_notes"] >= 1 and small["truncated"]
    assert small["notes"][0]["more_lines"] == 0


@pytest.mark.parametrize("pat", [
    "(a+)+$", "(ab|a)*c", r"(\w+\s?)+$", r"(a)\1", "a*", "^", "x" * 201,
    ".*a.*b.*c.*d.*e"])
def test_unsafe_or_empty_regex_is_refused(ge, pat):
    with pytest.raises(ValueError) as ei:
        ge.grep(pat, regex=True)
    assert getattr(ei.value, "status", None) == 400


def test_bad_regex_syntax_is_a_korean_400(ge):
    with pytest.raises(ValueError, match="정규식 문법 오류"):
        ge.grep("(unclosed", regex=True)
    with pytest.raises(ValueError, match="비어"):
        ge.grep("   ")


def test_safe_regex_works_and_stays_fast_on_adversarial_lines(ge, gv):
    res = ge.grep(r"CUST-\d{4}", regex=True)
    assert res["total_matches"] >= 6
    assert any("CUST-0093" in r["text"] for n in res["notes"] for r in n["lines"])
    (gv / "적대.md").write_text(("ab " * 3000) + "\n", encoding="utf-8")
    ge.index()
    t0 = time.perf_counter()
    out = ge.grep("a.*b.*c", regex=True)  # never matches: worst case backtracking
    assert out["total_matches"] == 0
    assert time.perf_counter() - t0 < 3.0


def test_grep_text_rendering(ge):
    txt = ge.grep_text(ge.grep("CUST-0093", context_lines=1))
    assert "1 matches in 1 notes" in txt
    assert "  8: 다른 고객 CUST-0093 은 영향 없음." in txt
    assert "  7- " in txt


def test_note_links(ge):
    out = ge.note_links("버그/2026-11-26.md")
    assert {"path", "title", "out", "in"} <= set(out)
    assert any(x["path"] == "고객/CUST-0088.md" for x in out["out"])
    with pytest.raises(ValueError):
        ge.note_links("없는노트.md")


def test_grep_checks_indexed_matches_before_the_rest(ge, gv, monkeypatch):
    """A cold or large vault used to answer from whichever folder sorts first
    (measured: 1 of 5 matching notes on a 960-note vault). Notes the index
    already knows contain the phrase are read first, so the time budget is
    spent on real matches."""
    import lemory.retrieval.grep as G

    order: list[str] = []
    real = G._read_raw

    def spy(engine, rel, paths=None):
        order.append(rel)
        return real(engine, rel, paths)

    monkeypatch.setattr(G, "_read_raw", spy)
    res = ge.grep("axb 형식")
    assert [n["path"] for n in res["notes"]] == ["버그/2026-12-01.md"]
    assert order[0] == "버그/2026-12-01.md"  # not the alphabetically first note
    assert res["scan"]["indexed_first"] == 1 and res["scan"]["notes"] == res["scan"]["of"]

    # the budget runs out right after the indexed matches: they are all there,
    # and the hint says the leftover sweep (not the matches) was cut short
    ticks = iter([0.0, 0.0] + [G.TIME_BUDGET_S + 1] * 50)
    monkeypatch.setattr(G.time, "perf_counter", lambda: next(ticks))
    res = ge.grep("axb 형식")
    assert [n["path"] for n in res["notes"]] == ["버그/2026-12-01.md"]
    assert res["truncated"] and "모두 찾았습니다" in res["hint"]


def test_docs_containing_is_literal(ge):
    ids = ge.store.docs_containing("a.b 형식")
    assert {d.path for d in ge.store.all_docs() if d.id in ids} == {"버그/2026-12-01.md"}
    assert ge.store.docs_containing("a_b 형식") == set()      # _ is not a wildcard
    assert ge.store.docs_containing("%") == set()              # nor is %
    assert ge.store.docs_containing("cust-0093")               # ASCII case folds
    assert ge.store.docs_containing("cust-0093", ignore_case=False) == set()


def test_scan_path_guard_keeps_the_vault_boundary(ge, gv):
    import lemory.retrieval.grep as G

    paths = G._VaultPaths(ge)
    assert paths.target("버그/2026-12-01.md") == (gv / "버그" / "2026-12-01.md").resolve()
    assert paths.target("../outside.md") is None
    assert paths.target("버그/../../outside.md") is None
    assert paths.target("버그/..") is None

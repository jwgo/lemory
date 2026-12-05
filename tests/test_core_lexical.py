"""CORE: schema migrations, the Hangul lexical layer (title matcher, suggest
latency, snippets, chosung search, NFC), and the optional Kiwi morpheme leg."""

from __future__ import annotations

import sqlite3
import sys
import time
import unicodedata

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.hangul import (
    HL_END, HL_START, TitleMatcher, chosung, highlight_terms, snippet,
)
from lemory.storage.sqlite_store import SCHEMA_VERSION, Store


# ---------------------------------------------------------------- migrations
_V0_DOCS = """CREATE TABLE documents (id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,
 title TEXT NOT NULL, content_hash TEXT NOT NULL, mtime REAL NOT NULL DEFAULT 0,
 tags TEXT NOT NULL DEFAULT '[]', frontmatter TEXT NOT NULL DEFAULT '{}',
 indexed_at REAL NOT NULL DEFAULT 0);
 INSERT INTO documents(path, title, content_hash) VALUES ('a.md', 'a', 'h');"""


def _tables(db) -> set[str]:
    c = sqlite3.connect(db)
    try:
        return {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    finally:
        c.close()


def test_migrates_v0_db_without_wikilinks(tmp_path):
    db = tmp_path / "old.db"
    c = sqlite3.connect(db)
    c.executescript(_V0_DOCS)
    c.close()
    s = Store(db)
    try:
        assert s.schema_version() == SCHEMA_VERSION
        cols = {r[1] for r in s.conn().execute("PRAGMA table_info(documents)")}
        assert "wikilinks" in cols
        assert s.get_doc_by_path("a.md") is not None  # data survives
    finally:
        s.close()
    assert "chunks_morph" in _tables(db)
    s = Store(db)  # idempotent reopen
    try:
        assert s.schema_version() == SCHEMA_VERSION
    finally:
        s.close()


def test_fresh_db_lands_on_current_version(tmp_path):
    s = Store(tmp_path / "new.db")
    try:
        assert s.schema_version() == SCHEMA_VERSION
    finally:
        s.close()


def test_ensure_schema_is_idempotent_and_versioned(tmp_path):
    s = Store(tmp_path / "x.db")
    try:
        sql = "CREATE TABLE IF NOT EXISTS brain_t (id INTEGER PRIMARY KEY, v TEXT);"
        s.ensure_schema("brain_t", sql)
        s.conn().execute("INSERT INTO brain_t(v) VALUES ('keep')")
        s.conn().commit()
        s.ensure_schema("brain_t", sql)  # unchanged: no-op, data kept
        sql2 = sql + "\nCREATE INDEX IF NOT EXISTS idx_brain_t_v ON brain_t(v);"
        s.ensure_schema("brain_t", sql2)  # changed: re-applied
        names = {r[0] for r in s.conn().execute("SELECT name FROM sqlite_master")}
        assert {"brain_t", "idx_brain_t_v"} <= names
        assert s.conn().execute("SELECT v FROM brain_t").fetchone()[0] == "keep"
    finally:
        s.close()


# ------------------------------------------------------------ title matcher
_ROWS = [(1, "회의/회의록 2026-11.md", "회의록 2026-11", []),
         (2, "프로젝트/아틀라스 예산.md", "아틀라스 예산", ["Atlas Budget"]),
         (3, "사람/김지수.md", "김지수", []),
         (4, "Mercury Initiative.md", "Mercury Initiative", ["Project Mercury"])]


@pytest.mark.parametrize("q,doc,kind", [
    ("ㅎㅇㄹ", 1, "chosung"),           # initials only
    ("회ㅇㄹ", 1, "chosung"),           # mixed syllable + initials
    ("회의", 1, "prefix"),
    ("예산", 2, "substring"),
    ("아틀라스예산", 2, "prefix"),       # spacing differences
    ("atlas bud", 2, "prefix"),         # alias, case-insensitive
    ("MERC", 4, "prefix"),
    ("회의룩", 1, "fuzzy"),             # jamo-level typo
    ("김지", 3, "prefix"),
])
def test_title_matcher_kinds(q, doc, kind):
    out = TitleMatcher(_ROWS).search(q, k=3)
    assert out and out[0].doc_id == doc and out[0].match == kind, out


def test_suggest_one_row_per_note():
    out = TitleMatcher(_ROWS).search("mercury", k=8)
    assert [m.doc_id for m in out].count(4) == 1


def _synthetic_titles(n: int):
    import random

    rnd = random.Random(7)
    syll = [chr(0xAC00 + rnd.randrange(11172)) for _ in range(400)]
    words = ["회의록", "프로젝트", "주간", "보고서", "아이디어", "독서", "일지", "계약",
             "meeting", "notes", "plan", "draft"]
    rows = []
    for i in range(n):
        t = " ".join([rnd.choice(words), "".join(rnd.choice(syll) for _ in range(rnd.randint(2, 5))),
                      str(rnd.randint(1, 999))])
        rows.append((i, f"n/{i}.md", t, []))
    return rows


def test_suggest_latency_10k_titles():
    m = TitleMatcher(_synthetic_titles(10_000))
    queries = ["회의", "ㅎㅇㄹ", "회ㅇ", "보고서 1", "meet", "독서일지",
               "zzqx없는제목", "회의룩", "ㅋㅋㅋㅋ", "프로젝트 계약"]
    for q in queries:  # warm (lazy jamo-trigram index is built on first fuzzy)
        m.search(q, k=8)
    # best-of-N per query: the minimum is the algorithm's own cost, while a
    # loaded box (parallel test runs, indexing) only ever ADDS time · this
    # catches an O(n) regression without failing on scheduler jitter
    worst = 0.0
    for q in queries:
        best = min(_timed_ms(m.search, q, k=8) for _ in range(9))
        worst = max(worst, best)
    # contract target is 15 ms on a laptop; shared CI runners get headroom
    import os

    limit = 45.0 if os.environ.get("CI") else 15.0
    assert worst < limit, f"slowest best-of-9 {worst:.1f} ms"


def _timed_ms(fn, *a, **k) -> float:
    t0 = time.perf_counter()
    fn(*a, **k)
    return (time.perf_counter() - t0) * 1000


def test_bit_parallel_distance_matches_reference_dp():
    import random

    from lemory.retrieval.hangul import _semi_global_distance, _semi_global_distance_dp

    rnd = random.Random(3)
    alphabet = "abㄱㅏㅎㅣ"
    for _ in range(3000):
        q = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(1, 10)))
        t = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 20)))
        assert _semi_global_distance(q, t, 99) == _semi_global_distance_dp(q, t, 99)


# ------------------------------------------------------------------ snippets
def test_snippet_josa_aware_highlight_and_width():
    text = ("서론 " * 120) + "전세권자는 보증금의 우선변제를 받을 권리가 있다. " + ("결론 " * 120)
    s = snippet(text, "전세 보증금을")
    body = s.replace(HL_START, "").replace(HL_END, "")
    assert len(body) <= 242 and s.startswith("…") and s.endswith("…")
    assert f"{HL_START}보증금{HL_END}" in s and f"{HL_START}전세{HL_END}" in s
    assert "보증금" in highlight_terms("보증금을")


def test_snippet_keeps_chat_speaker_visible():
    filler = " ".join(f"**지은**: 잡담 {i}번째 메시지입니다" for i in range(12))
    text = filler + " **민수**: 그건 그렇고 다음 주 화요일 출시로 확정하자 " + filler
    s = snippet(text, "출시 확정")
    assert "민수:" in s and "**" not in s
    assert f"{HL_START}출시{HL_END}" in s


# --------------------------------------------------------- chosung + NFC
def test_chosung_only_main_search(engine):
    (engine.cfg.resolved_vault() / "주간 회의록.md").write_text("안건 정리", encoding="utf-8")
    engine.index()
    assert chosung("주간 회의록") == "ㅈㄱ ㅎㅇㄹ"
    hits = engine.search("ㅎㅇㄹ", k=5)
    assert hits and hits[0].title == "주간 회의록"


def test_nfd_filename_full_chain(vault, tmp_path, fakes):
    dim, Fake = fakes
    name = unicodedata.normalize("NFD", "한글 메모") + ".md"
    (vault / name).write_text(unicodedata.normalize("NFD", "전세 보증금 오천만 원"),
                              encoding="utf-8")
    eng = Engine(LemoryConfig(vault=vault, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        hits = eng.search("전세 보증금", k=3)  # NFC query vs NFD file
        hit = next(h for h in hits if h.title == "한글 메모")
        assert unicodedata.is_normalized("NFC", hit.title)
        assert "보증금" in unicodedata.normalize("NFC", eng.read_note(hit.path))
        eng.index(paths={hit.path})
        assert eng.store.get_doc_by_path(hit.path) is not None
        assert [m["title"] for m in eng.suggest("ㅎㄱ")][:1] == ["한글 메모"]
    finally:
        eng.close()


# --------------------------------------------------------------- morph leg
def test_morph_disabled_when_kiwi_blocked(monkeypatch):
    from lemory.retrieval import morph

    monkeypatch.setitem(sys.modules, "kiwipiepy", None)
    import lemory.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "has_module", lambda n: n != "kiwipiepy" and
                        __import__("importlib.util").util.find_spec(n) is not None)
    assert not morph.enabled(LemoryConfig(morph_leg="on"))


def _morph_engine(tmp_path, fakes, files: dict[str, str]):
    dim, Fake = fakes
    v = tmp_path / "mv"
    v.mkdir()
    for n, t in files.items():
        (v / n).write_text(t, encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "md", embed_dim=dim,
                              gemini_api_key="t", morph_leg="on"), llm=Fake())
    eng.index()
    return eng


def test_morph_leg_is_additive_mis_split_still_hits(tmp_path, fakes):
    pytest.importorskip("kiwipiepy")
    files = {"전세 계약.md": "집주인과 전세계약을 맺었다. 보증금은 오천만 원이다.",
             "점심.md": "오늘 점심은 김치찌개였다.",
             "운동.md": "저녁에 한강을 달렸다."}
    eng = _morph_engine(tmp_path, fakes, files)
    try:
        assert eng.store.morph_count() >= 3
        # whatever Kiwi does with the compound, the bigram BM25 leg still finds it
        for q in ("전세계약", "전세 계약", "계약을 맺은 전세"):
            hits = eng.search(q, k=3)
            assert hits and hits[0].title == "전세 계약", q
    finally:
        eng.close()


def test_morph_forced_mis_split_cannot_displace_the_hit(tmp_path, fakes, monkeypatch):
    """The leg is additive: even a WRONG morpheme split of the query (as Kiwi
    produces for an unknown compound) leaves the bigram leg's hit on top."""
    pytest.importorskip("kiwipiepy")
    from lemory.retrieval import morph

    files = {"전세 계약.md": "집주인과 전세계약을 맺었다. 보증금은 오천만 원이다.",
             "세계 여행.md": "세계 일주 계획. 약속 장소는 공항.",
             "전시회.md": "전시 관람 후기. 약간 지루했다."}
    eng = _morph_engine(tmp_path, fakes, files)
    try:
        eng.cfg.morph_leg = "off"
        off = [h.title for h in eng.search("전세계약", k=3)]
        eng.cfg.morph_leg = "on"
        monkeypatch.setattr(morph, "query_terms", lambda e, q: ["전", "세계", "약"])
        on = [h.title for h in eng.search("전세계약", k=3)]
        assert off[0] == "전세 계약" and on[0] == off[0], (off, on)
    finally:
        eng.close()


def test_morph_user_dictionary_from_vault_titles(tmp_path, fakes):
    pytest.importorskip("kiwipiepy")
    from lemory.retrieval import morph

    eng = _morph_engine(tmp_path, fakes, {
        "뉴진스하니.md": "좋아하는 가수 메모", "기타.md": "[[루미나리움]] 방문 기록 #꿈나무"})
    try:
        words = morph.stored_words(eng.store)
        assert "뉴진스하니" in words and "루미나리움" in words
        terms = morph.index_analyzer(eng.store).terms("뉴진스하니 노래")
        assert "뉴진스하니" in terms  # one token, not split into pieces
    finally:
        eng.close()


# ---------------------------------------------------------------- snippets
_LAW_NOTE = (
    "# 전세보증금 반환\n\n"
    "- 임대인과 ==동시이행 관계== 이므로 [[임차권등기명령|임차권 등기]]를 먼저 한다\n"
    "- 피해 사실을 스캔해 두고 내용증명을 보내야 한다\n"
    "#법령 #전세사기\n\n"
    "보증금을 돌려받지 못하면 [[지급명령]] 신청 후 소송을 한다.\n"
)


@pytest.mark.parametrize("kiwi", [True, False])
def test_highlight_only_meaningful_terms_for_a_real_question(kiwi, monkeypatch):
    from lemory.retrieval import hangul

    if not kiwi:
        monkeypatch.setattr(hangul, "_kiwi_terms", lambda q: [])
    hangul._highlight_terms.cache_clear()
    q = "전세 보증금 못 돌려받으면 어떻게 해야 해?"
    terms = hangul.highlight_terms(q)
    assert {"전세", "보증금"} <= set(terms)
    assert not {"못", "해", "해야", "어떻게", "어떻", "돌리"} & set(terms)
    assert all(len(t) >= 2 for t in terms)
    out = snippet(_LAW_NOTE, q, width=400)
    marked = [m for m in out.split(HL_START)[1:]]
    spans = [m.split(HL_END)[0] for m in marked]
    assert "전세보증금" in spans  # one span, not 전세 + 보증금 side by side
    assert "보증금" in spans and "돌려받" in spans
    for word in ("피해", "스캔해", "보내야"):  # no '해' lit inside words
        assert word in out and HL_START not in out.split(word)[0][-1:]
        assert f"{HL_START}해" not in out
    hangul._highlight_terms.cache_clear()


def test_snippet_is_plain_text():
    out = snippet(_LAW_NOTE, "동시이행 임차권 지급명령", width=400)
    plain = out.replace(HL_START, "").replace(HL_END, "")
    for raw in ("==", "[[", "]]", "#법령", "#전세사기", "# 전세", "- 임대인"):
        assert raw not in plain, raw
    assert "임차권 등기" in plain and "지급명령" in plain  # wikilink label kept
    assert " · " in plain  # list items stay visibly separate
    assert f"{HL_START}동시이행{HL_END}" in out
    from lemory.retrieval.hangul import plain_text

    assert plain_text("배경은 #121212 이다") == "배경은 #121212 이다"  # not a tag
    assert plain_text("| 현우 | 핫픽스 |\n|---|---|\n| 민수 | 배포 |") == "현우 · 핫픽스 · 민수 · 배포"


def test_captured_note_snippet_never_shows_frontmatter(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "v"
    (v / "inbox").mkdir(parents=True)
    (v / "inbox" / "전세 메모.md").write_text(
        "---\nstatus: inbox\ncaptured_at: 2026-12-04T09:00:00\nsource: web\n"
        "url: https://example.com/a\n---\n\n보증금 반환 소송 메모\n", encoding="utf-8")
    (v / "기타.md").write_text("다른 노트 본문이 충분히 길게 들어 있다. " * 20, encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        for q in ("보증금 반환", "전세 메모"):
            hits = eng.search_view(q, k=5)["hits"]
            mine = [h for h in hits if h["path"] == "inbox/전세 메모.md"]
            assert mine, q
            for h in mine:
                for leak in ("status", "captured_at", "inbox", "source:", "https://"):
                    assert leak not in h["snippet"], (q, h["snippet"])
        # frontmatter KEYS are not lexically searchable content (the dense
        # leg of a 2-note vault returns everything, so check BM25 alone)
        assert not any(h["path"] == "inbox/전세 메모.md"
                       for h in eng.search_view("captured_at status", k=5, mode="bm25")["hits"])
    finally:
        eng.close()


def test_ask_stream_sources_are_marked_without_history(tmp_path, fakes):
    """The query word lives only in the section heading ('결정 사항'): the
    snippet still shows a mark (heading context), with or without history."""
    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "주간회의.md").write_text(
        "# 주간회의\n\n## 안건\n- 로그인 버그\n\n## 결정 사항\n- PG사는 토스페이먼츠로 교체한다\n",
        encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        q = "주간회의 결정은 뭐였어?"
        for hist in (None, [], [{"role": "user", "content": "회의록 보여줘"}]):
            src = next(iter(eng.ask_stream(q, history=hist)))["sources"]
            assert src and all(HL_START in s["snippet"] for s in src), (hist, src)
        view = eng.search_view(q)["hits"]
        assert all(HL_START in h["snippet"] for h in view)
    finally:
        eng.close()


def test_identifiers_survive_rendering_and_exact_id_lookup(tmp_path, fakes):
    """render_plain v1 deleted every '_' ('eid_9da87309' → 'eid9da87309'),
    so exact-ID queries never matched (HERB). Identifiers stay verbatim;
    emphasis markup is still stripped."""
    from lemory.ingestion.markdown import render_plain

    src = ("**굵게** _기울임_ __강조__ ***둘다***\n"
           "eid_9da87309 · snake_case_name · user_profile.py · a*b*c · `__init__`\n"
           "> 인용문\nx > y 비교")
    out = render_plain(src)
    for keep in ("eid_9da87309", "snake_case_name", "user_profile.py", "a*b*c",
                 "__init__", "x > y"):
        assert keep in out, (keep, out)
    for gone in ("**", "***", "> 인용"):
        assert gone not in out, (gone, out)
    assert "굵게 기울임 강조 둘다" in out
    # Korean bold usually carries its 조사: '**보증금**을'
    assert render_plain("**보증금**을 반환. *강조*는 ***둘다***와") == "보증금을 반환. 강조는 둘다와"
    from lemory.retrieval.hangul import plain_text

    assert plain_text("**보증금**을 반환. *강조*는 ***둘다***와") == "보증금을 반환. 강조는 둘다와"

    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "티켓.md").write_text("배포 이벤트 eid_9da87309 처리 완료\n", encoding="utf-8")
    (v / "다른.md").write_text("다른 이벤트 eid_1111aaaa 대기\n", encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        hits = eng.search_view("eid_9da87309", k=3, mode="bm25")["hits"]
        assert hits and hits[0]["title"] == "티켓"
        from lemory.ingestion.markdown import RENDER_VERSION

        assert eng.store.get_meta("render_v") == RENDER_VERSION
    finally:
        eng.close()


# ------------------------------------------------------------ inline tags
@pytest.mark.parametrize("body,want", [
    ("오늘 #회의록 정리", ["회의록"]),
    ("메모 #프로젝트/레모리 진행", ["프로젝트/레모리"]),
    ("#ai정리 시작", ["ai정리"]),
    ("note #meeting here", ["meeting"]),
    ("# 제목\n## 소제목\n본문", []),
    ("see https://example.com/page#회의록 and [[노트#섹션]]", []),
    ("```\n#코드태그\n```\n~~~\n#물결태그\n~~~\n`#인라인` 끝", []),
    ("issue #123 fixed, #2024년 ok", ["2024년"]),
    ("(#괄호태그) 끝 #마침표. 그리고 ,#쉼표", ["괄호태그", "마침표", "쉼표"]),
])
def test_inline_tags_are_unicode_aware(body, want):
    from lemory.ingestion.markdown import parse_note

    assert parse_note(body, "t").tags == sorted(want)


def test_parser_upgrade_reparses_unchanged_notes(tmp_path, fakes):
    """An index built by an older parser (ASCII-only tags) gets one full
    re-parse on upgrade even though no file changed."""
    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "회의.md").write_text("주간 정리 #회의록 #프로젝트/레모리\n", encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        assert eng.store.get_doc_by_path("회의.md").tags == ["프로젝트/레모리", "회의록"]
        # simulate the v0.3 index: tags parsed by the old regex, old render version
        eng.store.conn().execute("UPDATE documents SET tags='[]'")
        eng.store.conn().commit()
        eng.store.set_meta("render_v", "1")
        eng.index()
        assert eng.store.get_doc_by_path("회의.md").tags == ["프로젝트/레모리", "회의록"]
        rep = eng.index()  # and only once
        assert not rep.changed
    finally:
        eng.close()


def test_index_plan_never_blocks_behind_a_running_index(tmp_path, fakes):
    import threading

    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "a.md").write_text("본문\n", encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        eng.index()
        assert eng.index_plan().busy is False
        hold, go = threading.Event(), threading.Event()

        def busy():
            with eng._index_lock:
                hold.set()
                go.wait(10)

        t = threading.Thread(target=busy)
        t.start()
        hold.wait(5)
        t0 = time.perf_counter()
        p = eng.index_plan(timeout=0.2)
        assert p.busy and time.perf_counter() - t0 < 2.0 and "색인 중" in p.human_eta()
        go.set()
        t.join()
    finally:
        eng.close()


def test_answer_hint_orders_claude_first_and_respects_os(monkeypatch):
    from lemory import config

    assert config.ANSWER_KEY_ENV_VARS[0] == "ANTHROPIC_API_KEY"
    monkeypatch.setattr("sys.platform", "win32")
    win = config.answer_setup_hint()
    monkeypatch.setattr("sys.platform", "linux")
    lin = config.answer_setup_hint()
    assert win.index("ANTHROPIC_API_KEY") < win.index("GEMINI_API_KEY")
    assert "lemory[llama]" not in win and "lemory[llama]" in lin


def test_list_pending_reads_heads_only(tmp_path, fakes, monkeypatch):
    from lemory.ingestion.memory import list_pending

    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "대기.md").write_text("---\ndate: 2026-12-04\nsource: ai\nlemory: false\n"
                             "lemory_pending: true\n" + "related: x\n" * 80 + "---\n\n본문\n",
                             encoding="utf-8")  # closing fence past 512 bytes
    (v / "보통.md").write_text("---\ntags: [a]\n---\n\n" + "긴 본문 " * 5000, encoding="utf-8")
    eng = Engine(LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim,
                              gemini_api_key="t"), llm=Fake())
    try:
        import pathlib

        def no_full_read(self, *a, **k):
            raise AssertionError("list_pending must not read whole notes")

        monkeypatch.setattr(pathlib.Path, "read_text", no_full_read)
        assert [p["path"] for p in list_pending(eng)] == ["대기.md"]
    finally:
        eng.close()

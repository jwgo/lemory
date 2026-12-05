"""CORE: multi-turn retrieval (zero-LLM follow-up carry-over)."""

from __future__ import annotations

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.followup import followup_query, is_context_dependent


def test_korean_followup_carries_subject():
    hist = [{"role": "user", "content": "결제팀 리드 누구야?"},
            {"role": "assistant", "content": "결제팀 리드는 김지수입니다 [1].",
             "sources": [{"n": 1, "title": "김지수"}], "cited": [1]}]
    q, carried = followup_query("그 사람 좋아하는 DB는?", hist)
    assert q.startswith("그 사람 좋아하는 DB는?")
    assert "김지수" in carried and "결제팀" in carried
    assert "누구" not in " ".join(carried)  # question furniture is never carried


def test_topic_switch_stays_clean():
    hist = [{"role": "user", "content": "김지수 면접 결과 알려줘"},
            {"role": "assistant", "content": "합격입니다 [1]."}]
    q = "프로젝트 아틀라스 예산이 얼마였지?"
    assert not is_context_dependent(q)
    assert followup_query(q, hist) == (q, [])


def test_three_turn_chain_with_decay():
    hist = [{"role": "user", "content": "김지수 면접 결과 알려줘"},
            {"role": "assistant", "content": "합격했습니다 [1].",
             "sources": [{"n": 1, "title": "김지수 면접"}], "cited": [1]},
            {"role": "user", "content": "그 사람 경력은?"},
            {"role": "assistant", "content": "결제 시스템 5년입니다 [1].",
             "sources": [{"n": 1, "title": "김지수 이력"}], "cited": [1]}]
    q, carried = followup_query("그럼 언제 입사해?", hist)
    assert "김지수" in carried  # survives two turns of decay via cited titles
    assert carried.index("김지수") < len(carried)
    # the latest turn's subject outranks the first turn's
    assert "이력" in carried and carried.index("이력") < carried.index("면접")


def test_no_history_or_no_cue_is_identity():
    assert followup_query("그건 언제였지?", []) == ("그건 언제였지?", [])
    assert followup_query("그건 언제였지?", None) == ("그건 언제였지?", [])


def test_search_view_followup_hits_the_right_person(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "v"
    v.mkdir()
    (v / "김지수.md").write_text(
        "김지수는 결제팀 리드다. 좋아하는 데이터베이스는 FoundationDB 이다.\n", encoding="utf-8")
    (v / "박민수.md").write_text(
        "박민수는 검색팀 리드다. 좋아하는 데이터베이스는 PostgreSQL 이다.\n", encoding="utf-8")
    (v / "이영희.md").write_text(
        "이영희는 인프라팀 리드다. 좋아하는 데이터베이스는 SQLite 이다.\n", encoding="utf-8")
    cfg = LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim, gemini_api_key="t")
    eng = Engine(cfg, llm=Fake())
    try:
        eng.index()
        hist = [{"role": "user", "content": "결제팀 리드가 누구야?"},
                {"role": "assistant", "content": "김지수입니다 [1].",
                 "sources": [{"n": 1, "title": "김지수"}], "cited": [1]}]
        out = eng.search_view("그 사람이 좋아하는 데이터베이스는?", k=3, history=hist)
        assert out["hits"][0]["title"] == "김지수"
        assert "김지수" in out["context_terms"]
        q, carried = eng.followup_query("그 사람이 좋아하는 데이터베이스는?", hist)
        assert "김지수" in q and carried
    finally:
        eng.close()


def test_answer_dates_and_verb_forms_are_not_carried():
    # "12월 3일" in the ANSWER is the answer, not the subject: carrying it
    # would switch on the temporal filter for the follow-up
    hist = [{"role": "user", "content": "배포일 언제로 정했지?"},
            {"role": "assistant", "content": "12월 3일 수요일 오전 10시입니다 [1].",
             "sources": [{"n": 1, "title": "2026-11-23"}], "cited": [1]}]
    q, carried = followup_query("그날 다른 결정은 없었어?", hist)
    assert is_context_dependent("그날 다른 결정은 없었어?")
    assert "배포일" in carried and "2026-11-23" in carried
    assert not {"12월", "3일", "수요일", "오전", "10시", "정했지"} & set(carried)
    _, carried = followup_query("그 사람 또 뭐라고 했어?", [
        {"role": "user", "content": "결제 모듈 바꾸자고 한 사람 누구야? 주간회의에서 제안한 거"}])
    assert "주간회의" in carried and "결제" in carried
    assert not {"바꾸자고", "제안한", "주간회"} & set(carried)


def _minutes_engine(tmp_path, fakes):
    dim, Fake = fakes
    v = tmp_path / "v"
    (v / "회의").mkdir(parents=True)
    (v / "회의" / "2026-11-25 주간회의.md").write_text(
        "# 2026-11-25 주간회의\n\n## 안건\n- 로그인 버그 재발\n- 배포 체크리스트\n\n"
        "## 결정 사항\n- 로그인 세션 만료를 2시간으로 늘린다\n- 배포는 12월 3일\n\n"
        "## 할 일\n| 담당자 | 할 일 | 기한 |\n|---|---|---|\n| 현우 | 로그인 버그 핫픽스 | 11/26 |\n",
        encoding="utf-8")
    (v / "회의" / "2026-11-18 주간회의.md").write_text(
        "# 2026-11-18 주간회의\n\n## 안건\n- 결제 모듈 교체\n\n## 결정 사항\n- PG사는 토스페이먼츠\n",
        encoding="utf-8")
    cfg = LemoryConfig(vault=v, data_dir=tmp_path / "d", embed_dim=dim, gemini_api_key="t")
    eng = Engine(cfg, llm=Fake())
    eng.index()
    return eng


def test_section_intent_shows_the_asked_section(tmp_path, fakes):
    eng = _minutes_engine(tmp_path, fakes)
    try:
        for q, want in (("11월 25일 주간회의 결정 사항", "결정 사항"),
                        ("2026-11-25 주간회의 담당자 누구야", "할 일"),
                        ("11월 25일 주간회의 안건", "안건")):
            hits = eng.search(q, k=4)
            top = [h for h in hits if h.title == "2026-11-25 주간회의"][0]
            assert top.heading.endswith(want), (q, [(h.title, h.heading) for h in hits])
        # the set of notes is unchanged by the focus step (only which section shows)
        from lemory.retrieval import search as S
        on = [h.doc_id for h in eng.search("11월 25일 주간회의 결정 사항", k=4)]
        orig = S._focus_sections
        S._focus_sections = lambda *a, **k: None
        try:
            off = [h.doc_id for h in eng.search("11월 25일 주간회의 결정 사항", k=4)]
        finally:
            S._focus_sections = orig
        assert sorted(on) == sorted(off) and on[0] == off[0]
    finally:
        eng.close()

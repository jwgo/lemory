"""ANSWER-3: multi-step answering ('깊이 묻기') driven by scripted fake LLMs.

The loop's answer QUALITY needs a real model and is not tested here; these
pin the protocol: happy path, malformed planner output, round cap, unknown
actions, insufficient-evidence exit, evidence budget, privacy, streaming."""
from __future__ import annotations

import json

import pytest

from lemory.config import LemoryConfig
from lemory.engine import Engine
from lemory.retrieval.deep import DEEP_HEADING, PLAN_SYSTEM, parse_plan


class Scripted:
    """FakeGemini embeddings + scripted planner replies + a fixed answer."""

    def __init__(self, base, plans, answer="BlueWave 입니다 [1]"):
        self._base = base
        self.plans = list(plans)
        self.answer = answer
        self.planner_calls = 0
        self.answer_calls = 0
        self.prompts: list[str] = []

    def embed(self, texts, task_type="RETRIEVAL_DOCUMENT"):
        return self._base.embed(texts, task_type)

    def generate(self, prompt, system=None, **kw):
        if system == PLAN_SYSTEM:
            self.planner_calls += 1
            self.prompts.append(prompt)
            p = self.plans.pop(0) if self.plans else '{"answer": true}'
            return p if isinstance(p, str) else json.dumps(p, ensure_ascii=False)
        self.answer_calls += 1
        self.prompts.append(prompt)
        return self.answer

    def generate_json(self, prompt, system=None, **kw):
        return {}

    def close(self):
        pass


@pytest.fixture
def dv(tmp_path):
    v = tmp_path / "dv"
    (v / "customers").mkdir(parents=True)
    (v / "bugs").mkdir()
    (v / "customers" / "CUST-0088.md").write_text(
        "---\ncompany: BlueWave\n---\n# Frank (CUST-0088)\n\n- company: BlueWave\n",
        encoding="utf-8")
    (v / "bugs" / "ui.md").write_text(
        "# UI freeze\n\nThe frozen interface bug was reported by CUST-0088.\n"
        "line four\nline five\n", encoding="utf-8")
    (v / "비밀.md").write_text("---\nlemory: false\n---\nCUST-0088 비밀\n", encoding="utf-8")
    return v


@pytest.fixture
def make(dv, tmp_path, fakes):
    dim, Fake = fakes
    made = []

    def _make(plans, **cfg_kw):
        cfg = LemoryConfig(vault=dv, data_dir=tmp_path / "dd", embed_dim=dim,
                           gemini_api_key="test", chunk_chars=400, chunk_overlap=60,
                           **cfg_kw)
        llm = Scripted(Fake(), plans)
        eng = Engine(cfg, llm=llm)
        eng.index()
        made.append(eng)
        return eng, llm

    yield _make
    for e in made:
        e.close()


def test_parse_plan_tolerates_fences_and_rejects_prose():
    assert parse_plan('```json\n{"answer": true}\n```') == {"answer": True}
    assert parse_plan('sure! {"actions": []} ok') == {"actions": []}
    assert parse_plan("I think the answer is BlueWave") is None
    assert parse_plan("[1, 2]") is None


def test_happy_path_grep_then_answer(make):
    eng, llm = make([{"actions": [{"action": "grep", "pattern": "company: BlueWave"}]},
                     {"answer": True}])
    steps = []
    ans = eng.ask("Which company reported the frozen interface bug?", k=1, deep=True,
                  on_step=steps.append)
    assert llm.planner_calls == 2 and llm.answer_calls == 1
    assert ans.outcome == "answer" and ans.text.startswith("BlueWave")
    grep_steps = [s for s in ans.steps if s["action"] == "grep"]
    assert grep_steps[0]["label"] == "정확 일치 찾는 중" and grep_steps[0]["found"] >= 1
    assert grep_steps[0]["round"] == 1
    assert [s["action"] for s in steps][-1] == "answer"   # progress callback saw it all
    extra = [h for h in ans.sources if h.heading.startswith(DEEP_HEADING)]
    assert extra and extra[0].path == "customers/CUST-0088.md"
    # loop evidence is numbered on and visible to the final answer
    n = ans.sources.index(extra[0]) + 1
    assert f"[{n}] CUST-0088" in llm.prompts[-1]
    # the planner saw the first-pass evidence and its own action log
    assert "frozen interface" in llm.prompts[1] and "grep('company: BlueWave')" in llm.prompts[1]


def test_malformed_planner_output_falls_back_to_single_shot(make):
    eng, llm = make(["Sure, let me think about that..."])
    normal = eng.ask("Which company reported the frozen interface bug?", k=2)
    deep = eng.ask("Which company reported the frozen interface bug?", k=2, deep=True)
    assert deep.outcome == "fallback" and deep.steps == []
    assert llm.planner_calls == 1
    assert [h.chunk_id for h in deep.sources] == [h.chunk_id for h in normal.sources]


def test_round_cap_is_hard(make):
    plans = [{"actions": [{"action": "search", "query": f"frozen variant {i}"}]}
             for i in range(10)]
    eng, llm = make(plans, deep_rounds=2)
    ans = eng.ask("frozen interface?", k=1, deep=True)
    assert llm.planner_calls == 2 and ans.outcome == "cap"
    eng.cfg.deep_rounds = 99  # clamped to the module's MAX_ROUNDS
    llm.plans = list(plans)
    llm.planner_calls = 0
    eng.ask("frozen interface?", k=1, deep=True)
    assert llm.planner_calls == 6


def test_unknown_and_repeated_actions_are_skipped(make):
    eng, llm = make([
        {"actions": [{"action": "delete", "path": "bugs/ui.md"},
                     {"action": "read", "path": "bugs/ui.md", "start": 4, "end": 5},
                     {"action": "read", "path": "bugs/ui.md", "start": 4, "end": 5}]},
        {"answer": True}])
    ans = eng.ask("frozen interface?", k=1, deep=True)
    errs = [s for s in ans.steps if "error" in s]
    assert any("unknown action" in s["error"] for s in errs)
    assert any(s["error"] == "already done" for s in errs)
    reads = [h for h in ans.sources if "줄 4–5" in h.heading]
    assert len(reads) == 1 and reads[0].text == "4: line four\n5: line five"


def test_private_and_bad_paths_never_leak(make):
    eng, llm = make([
        {"actions": [{"action": "read", "path": "비밀.md"},
                     {"action": "read", "path": "../../etc/passwd"},
                     {"action": "grep", "pattern": "비밀"}]},
        {"answer": True}])
    ans = eng.ask("frozen interface?", k=1, deep=True)
    assert all("비밀" not in h.text for h in ans.sources)
    assert sum(1 for s in ans.steps if "error" in s) == 2
    assert not any("비밀" in p.split("QUESTION:")[0] for p in llm.prompts)


def test_insufficient_evidence_exit(make):
    eng, llm = make([{"insufficient": True, "reason": "고객 목록이 노트에 없음"}])
    ans = eng.ask("이 버그를 신고한 회사는?", k=1, deep=True)
    assert ans.outcome == "insufficient" and llm.answer_calls == 0
    assert ans.text.startswith("노트에서 이 질문에 답할 근거를 찾지 못했습니다")
    assert "고객 목록" in ans.text


def test_evidence_budget_caps_appended_results(make):
    eng, llm = make([{"actions": [{"action": "grep", "pattern": "CUST-0088"},
                                  {"action": "links", "path": "bugs/ui.md"}]},
                     {"answer": True}], deep_max_chars=60)
    ans = eng.ask("frozen interface?", k=1, deep=True)
    assert not any(h.heading.startswith(DEEP_HEADING) for h in ans.sources)
    assert any(s.get("capped") for s in ans.steps)
    assert ans.outcome == "budget"


def test_ask_stream_deep_emits_steps_before_sources(make):
    eng, llm = make([{"actions": [{"action": "grep", "pattern": "company: BlueWave"},
                                  {"action": "links", "path": "bugs/ui.md"}]},
                     {"answer": True}])
    frames = list(eng.ask_stream("Which company reported the frozen interface bug?",
                                 k=1, deep=True))
    keys = [next(iter(f)) for f in frames]
    first_src = keys.index("sources")
    assert keys[:first_src] and all(k == "step" for k in keys[:first_src])
    labels = [f["step"]["label"] for f in frames[:first_src]]
    assert "정확 일치 찾는 중" in labels and "연결 따라가는 중" in labels
    src = frames[first_src]["sources"]
    assert any(s.get("kind") == "deep" for s in src)
    done = frames[-1]
    assert done["done"] and done["deep"]["outcome"] == "answer"
    assert done["cited"] == [1]


def test_ask_stream_without_deep_has_no_step_frames(make):
    eng, _llm = make([])
    frames = list(eng.ask_stream("frozen interface?", k=1))
    assert "step" not in frames[0] and "sources" in frames[0]
    assert "deep" not in frames[-1]

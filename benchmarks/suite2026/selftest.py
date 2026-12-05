"""Engine-free self-test of the suite's own logic (no data, no network).

    python -I -X utf8 benchmarks/suite2026/selftest.py [--eval-dir <eval>]

With --eval-dir it also checks the real <eval>/splits.json (disjoint sides,
full coverage, no straddling group, burned lists on dev) and the extracted
LongMemEval judge templates in <eval>/judge/templates.json.
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

FAILS: list[str] = []


def ok(cond: bool, msg: str) -> None:
    print(("ok   " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


# a fixture shaped like LongMemEval's get_anscheck_prompt: four templates in
# nested branches and the abstention template in the OUTER else
LME_FIXTURE = '''
def get_anscheck_prompt(task, question, answer, response, abstention=False):
    if not abstention:
        if task in ['single-session-user', 'single-session-assistant', 'multi-session']:
            template = "T0 plain. Answer yes or no only."
        elif task == 'temporal-reasoning':
            template = "T1 off-by-one. Answer yes or no only."
        elif task == 'knowledge-update':
            template = "T2 updated answer. Answer yes or no only."
        elif task == 'single-session-preference':
            template = "T3 Rubric. Answer yes or no only."
        else:
            raise NotImplementedError
    else:
        template = "T4 unanswerable. Answer yes or no only."
    return template
'''


def test_judges() -> None:
    from judges import lme_templates_in_order
    got = lme_templates_in_order(LME_FIXTURE)
    ok([s[:2] for s in got] == ["T0", "T1", "T2", "T3", "T4"],
       "judges: LongMemEval templates come out in source order")
    fn = next(n for n in ast.walk(ast.parse(LME_FIXTURE)) if isinstance(n, ast.FunctionDef))
    naive = [n.value[:2] for n in ast.walk(fn) if isinstance(n, ast.Constant)
             and isinstance(n.value, str) and "Answer yes or no only" in n.value]
    ok(naive != ["T0", "T1", "T2", "T3", "T4"],
       "judges: fixture really exercises the breadth-first trap (naive ast.walk order differs)")


def test_judge_templates(root: Path) -> None:
    p = root / "judge" / "templates.json"
    if not p.exists():
        print("skip judges: no templates.json")
        return
    bt = json.loads(p.read_text(encoding="utf-8"))["longmemeval"]["by_type"]
    ok("unanswerable" in bt["abstention"], "templates.json: abstention template is the abstention one")
    ok("off-by-one" in bt["temporal-reasoning"], "templates.json: temporal template")
    ok("updated answer" in bt["knowledge-update"], "templates.json: knowledge-update template")
    ok("Rubric" in bt["single-session-preference"], "templates.json: preference template")
    ok("unanswerable" not in bt["single-session-user"], "templates.json: single-session-user is not abstention")


def test_split_draw() -> None:
    from splits import _groups, draw
    qs = [{"id": f"q{i}", "vault": "v", "split_groups": [f"doc{i % 7}"] + (["docX"] if i % 11 == 0 else [])}
          for i in range(60)]
    gof, side = draw(qs)
    sides = {q["id"]: side[gof[q["id"]]] for q in qs}
    dev = {k for k, v in sides.items() if v == "dev"}
    held = {k for k, v in sides.items() if v == "heldout"}
    ok(not dev & held and dev | held == {q["id"] for q in qs}, "splits: draw is a partition")
    ok(len(held) * 2 >= len(qs), "splits: draw holds out >= half")
    by_doc: dict[str, set] = {}
    for q in qs:
        for g in q["split_groups"]:
            by_doc.setdefault(g, set()).add(sides[q["id"]])
    ok(all(len(s) == 1 for s in by_doc.values()), "splits: no shared document straddles the sides")
    two = [{"id": f"a{i}", "vault": "A", "split_groups": ["fam:a"]} for i in range(80)] + \
          [{"id": f"b{i}", "vault": "B", "split_groups": ["fam:b"]} for i in range(20)]
    gof, side = draw(two)
    ok(sorted(side.values()) == ["dev", "heldout"] and side[gof["a0"]] == "heldout",
       "splits: two families -> big one held out, small one dev (never all held out)")
    ok(len(set(_groups(qs).values())) <= 7, "splits: union-find merges questions linked by a shared key")


def test_real_splits(root: Path) -> None:
    from splits import check
    if not (root / "splits.json").exists():
        print("skip real splits: no splits.json")
        return
    errs = check(root)
    ok(not errs, "splits.json: " + ("; ".join(errs) if errs else "disjoint, complete, no straddling"))


def test_herb_aggregate() -> None:
    from answers import herb_aggregate
    per = {"c1": ("content", False, 0.6), "c2": ("content", False, 0.2),
           "p1": ("person", False, 1.0), "k1": ("company", False, 0.0),
           "u1": ("url", False, 1.0), "r1": ("pr", False, 0.0),
           "x1": ("unanswerable", True, 1.0)}
    a = herb_aggregate(per)
    ok(a["types"]["Artifact"]["n"] == 2 and a["types"]["Artifact"]["mean"] == 0.5,
       "herb: url and pr pooled into Artifact")
    ok(a["herb_avg_4types"] == round((0.4 + 1.0 + 0.0 + 0.5) / 4, 4), "herb: avg = mean of 4 type means")
    ok(a["unanswerable"]["n"] == 1 and not a["missing_types"], "herb: unanswerable reported apart")


def test_grade_values() -> None:
    from answers import grade_value
    g = {"judge_kind": "substring_any", "gold_values": ["Rodez", "rodez city"]}
    ok(grade_value(g, {"response": "She died in Rodez."}) == 1.0, "mab: substring_any hit")
    ok(grade_value(g, {"response": "Paris"}) == 0.0, "mab: substring_any miss")


def test_note_ndcg() -> None:
    from score import per_question
    q = {"gold_notes": ["a.md"], "gold_units": []}
    hits = [{"path": "x.md", "units": [], "text": ""}, {"path": "x.md", "units": [], "text": ""},
            {"path": "a.md", "units": [], "text": ""}]
    m = per_question(q, {"hits": hits})
    import math
    ok(abs(m["note_ndcg@10"] - 1 / math.log2(3)) < 1e-9, "score: note_ndcg@10 counts distinct notes")
    q2 = {"answer_aliases": ["Rodez"]}
    m2 = per_question(q2, {"hits": [{"path": "f.md", "units": [], "text": "... the city of Rodez."}]})
    ok(m2.get("answer_hit@5") == 1.0, "score: answer_hit proxy")


def test_aihub_loader() -> None:
    import ds_aihub_71795 as A
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        try:
            A.records(root)
            ok(False, "aihub: absent folder must fail")
        except SystemExit as e:
            ok("needs the owner" in str(e) and "71795" in str(e), "aihub: absent folder fails with a clear message")
        d = root / "data" / A.NAME / "label" / "sub"
        d.mkdir(parents=True)
        rec = {"filename": "m1.xlsx", "Date": "2020-05-01", "Meeting Name": "x", "QnA_Type": "추출형",
               "context": "본문 문단", "question": {"tag": "q", "comment": "질문?", "keyword": "k"},
               "answer": {"tag": "a", "comment": "답", "keyword": "k"}}
        (d / "a.json").write_text(json.dumps({"data": [rec]}, ensure_ascii=False), encoding="utf-8")
        rs = A.records(root)
        ok(len(rs) == 1 and A._text(A._get(rs[0], "question")) == "질문?" and A._get(rs[0], "qtype") == "추출형",
           "aihub: tolerant keys (case/space/underscore) and {comment} payloads")


def test_agentic_wrapper() -> None:
    import agentic
    cfg = {"engine_src": "C:\\x\\src", "python": "C:\\py\\python.exe", "max_calls": 8, "max_out": 100,
           "threads": 1, "cli": {"search": None, "grep": None, "read": ["read", "{note}"]}}
    src = agentic.WRAPPER.replace("__CONFIG__", repr(json.dumps(cfg, ensure_ascii=False)))
    ns: dict = {"__name__": "lem_selftest", "__file__": "lem.py"}
    try:
        exec(compile(src, "lem.py", "exec"), ns)  # our own template, not downloaded content
        ok(ns["CONFIG"] == cfg, "agentic: wrapper CONFIG round-trips (None/backslashes survive)")
    except Exception as e:  # noqa: BLE001
        ok(False, f"agentic: wrapper does not load: {e!r}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-dir", default=None)
    a = ap.parse_args()
    test_judges()
    test_split_draw()
    test_herb_aggregate()
    test_grade_values()
    test_note_ndcg()
    test_aihub_loader()
    test_agentic_wrapper()
    if a.eval_dir:
        test_real_splits(Path(a.eval_dir))
        test_judge_templates(Path(a.eval_dir))
    print(f"\n{'SELFTEST FAILED: ' + str(len(FAILS)) if FAILS else 'SELFTEST OK'}")
    raise SystemExit(1 if FAILS else 0)


if __name__ == "__main__":
    main()

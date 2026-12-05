"""Official judging instructions per dataset/type for the answer stage.

The official prompt texts are NOT stored in the repo: `extract` reads the
source files fetched from each benchmark's repo (<eval>/judge/src/) with
`ast` (parsed, never executed) and writes <eval>/judge/templates.json.
Placeholders: <<QUESTION>>, <<GOLD>>, <<RESPONSE>> (the grader substitutes the
answerer's response for <<RESPONSE>>), <<RUBRIC_ITEM>>.

    python -I -X utf8 benchmarks/suite2026/judges.py --eval-dir <eval>

Sources (fetched 2026-12-04): LongMemEval src/evaluation/evaluate_qa.py;
mem0 evaluation/metrics/llm_judge.py (lenient LoCoMo prompt, last commit that
had it); BEAM src/prompts.py (unified_llm_judge_base_prompt) +
src/evaluation/compute_metrics.py; MEME-public code/eval/judge.py;
HERB code/evaluate.py. LoCoMo itself has no LLM judge (it reports F1), so a
strict yes/no prompt written for this suite is used, with mem0's lenient one
attached for reference. MTRAG/ko_rag: strict gold-match + abstention prompts
written for this suite.
"""
from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import eval_dir_arg  # noqa: E402

STRICT = ("I will give you a question, a correct (gold) answer, and a response from a model. "
          "Answer yes only if the response states the gold answer: the same fact, entity, "
          "number or date (equivalent wording or date formats are fine). Answer no if the "
          "response is wrong, only partially correct, hedges between several candidates, or "
          "says it does not know.\n\nQuestion: <<QUESTION>>\n\nGold answer: <<GOLD>>\n\n"
          "Model response: <<RESPONSE>>\n\nIs the model response correct? Answer yes or no only.")
STRICT_ABSTAIN = ("I will give you a question that cannot be answered from the available "
                  "conversation/documents and a response from a model. Answer yes only if the "
                  "response says the information is not available / not mentioned / unknown "
                  "and does not assert an answer as fact.\n\nQuestion: <<QUESTION>>\n\n"
                  "Note on the trap answer (if any): <<GOLD>>\n\nModel response: <<RESPONSE>>\n\n"
                  "Does the model correctly decline? Answer yes or no only.")


def _strings_in(node: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def lme_templates_in_order(source: str) -> list[str]:
    """The judge templates of LongMemEval's get_anscheck_prompt in SOURCE order.
    ast.walk is breadth-first: the abstention template sits in the outer
    `else` and would come out first, mis-assigning every type. Constants are
    therefore sorted by (line, column). selftest.py guards this."""
    tree = ast.parse(source)
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "get_anscheck_prompt")
    consts_ = sorted((n for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                      and "Answer yes or no only" in n.value), key=lambda n: (n.lineno, n.col_offset))
    return [n.value for n in consts_]


def extract(judge_dir: Path) -> dict:
    src = judge_dir / "src"
    t: dict = {"_placeholders": ["<<QUESTION>>", "<<GOLD>>", "<<RESPONSE>>", "<<RUBRIC_ITEM>>"]}
    # LongMemEval: the five templates in get_anscheck_prompt, in source order
    temps = lme_templates_in_order((src / "longmemeval_evaluate_qa.py").read_text(encoding="utf-8"))
    names = ["single-session-user|single-session-assistant|multi-session", "temporal-reasoning",
             "knowledge-update", "single-session-preference", "abstention"]
    if len(temps) != len(names) or "unanswerable" not in temps[-1] or "Rubric" not in temps[3] \
            or "off-by-one" not in temps[1] or "updated answer" not in temps[2]:
        raise SystemExit("LongMemEval judge templates do not match the expected order")
    lme = {}
    for name, s in zip(names, temps):
        s = s.replace("{}", "<<QUESTION>>", 1).replace("{}", "<<GOLD>>", 1).replace("{}", "<<RESPONSE>>", 1)
        for k in name.split("|"):
            lme[k] = s
    t["longmemeval"] = {"source": "xiaowu0162/LongMemEval src/evaluation/evaluate_qa.py "
                        "get_anscheck_prompt", "kind": "yes_no", "by_type": lme}
    # mem0 lenient LoCoMo judge
    tree = ast.parse((src / "mem0_llm_judge.py").read_text(encoding="utf-8"))
    acc = next(n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
               and any(getattr(x, "id", "") == "ACCURACY_PROMPT" for x in n.targets))
    acc = (acc.replace("{question}", "<<QUESTION>>").replace("{gold_answer}", "<<GOLD>>")
           .replace("{generated_answer}", "<<RESPONSE>>"))
    t["locomo"] = {"source": "suite strict yes/no (LoCoMo has no official LLM judge; it reports F1)",
                   "kind": "yes_no", "strict": STRICT, "abstain": STRICT_ABSTAIN,
                   "lenient_mem0": acc,
                   "lenient_source": (src / "mem0_llm_judge.SOURCE.txt").read_text(encoding="utf-8").strip()}
    # BEAM unified rubric judge (one call per rubric item, score 1/0.5/0, averaged)
    tree = ast.parse((src / "beam_prompts.py").read_text(encoding="utf-8"))
    uni = next(n.value.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
               and any(getattr(x, "id", "") == "unified_llm_judge_base_prompt" for x in n.targets))
    t["beam"] = {"source": "mohammadtavakoli78/BEAM src/prompts.py unified_llm_judge_base_prompt "
                 "(used per rubric item by src/evaluation/compute_metrics.py; score = mean)",
                 "kind": "rubric_items",
                 "item_prompt": uni.replace("<rubric_item>", "<<RUBRIC_ITEM>>").replace(
                     "<llm_response>", "<<RESPONSE>>"),
                 "note": "the official prompt has no question slot; the question is given separately"}
    # MEME task-specific judges
    tree = ast.parse((src / "meme_judge.py").read_text(encoding="utf-8"))
    cls = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef))
    consts = {}
    for n in cls.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str):
            consts[n.targets[0].id] = n.value.value
    def mm(s: str) -> str:
        return (s.replace("{question}", "<<QUESTION>>").replace("{gold}", "<<GOLD>>")
                .replace("{gold_values}", "<<GOLD>>").replace("{agent_answer}", "<<RESPONSE>>")
                .replace("{{", "{").replace("}}", "}"))
    t["meme"] = {"source": "SeokwonJung-Jay/MEME-public code/eval/judge.py LLMJudge (phase=after)",
                 "kind": "json_correct",
                 "by_type": {"Tr": mm(consts["MULTIPLE_UPDATE_PROMPT"]), "Cas": mm(consts["CASCADE_D_PROMPT"]),
                             "Abs": mm(consts["CASCADE_U_PROMPT"]), "Del": mm(consts["DELETION_PROMPT"]),
                             "Agg": mm(consts["MULTIHOP_PROMPT"]), "ER": "SUBSTRING"},
                 "note": "ER is a deterministic case/space-insensitive substring match (no LLM); "
                         "Agg passes only if every target value is present"}
    # HERB extraction-then-F1 / likert / unanswerability
    tree = ast.parse((src / "herb_evaluate.py").read_text(encoding="utf-8"))
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    def first_str(name: str) -> str:
        return max(_strings_in(fns[name]), key=len)
    def hh(s: str) -> str:
        return (s.replace("{question}", "<<QUESTION>>").replace("{content}", "<<RESPONSE>>")
                .replace("{reference}", "<<GOLD>>").replace("{candidate}", "<<RESPONSE>>")
                .replace("{{", "{").replace("}}", "}"))
    unans = first_str("unanswerability_eval") + (
        '\n\nQuestion: <<QUESTION>>\n\nAnswer: <<RESPONSE>>\n\nRespond using the below json format:\n'
        '{"done": "yes/no", "reason": "justification for the decision"}')
    t["herb"] = {"source": "SalesforceAIResearch/HERB code/evaluate.py",
                 "kind": "per_type",
                 "by_type": {"person": {"kind": "set_f1", "prompt": hh(first_str("answer_to_employee_ids")), "key": "ids"},
                             "company": {"kind": "set_f1", "prompt": hh(first_str("answer_to_companies")), "key": "names"},
                             "url": {"kind": "set_f1", "prompt": hh(first_str("answer_to_urls")), "key": "links"},
                             "pr": {"kind": "set_f1", "prompt": hh(first_str("answer_to_prs")), "key": "links"},
                             "content": {"kind": "likert100", "prompt": hh(first_str("answer_likert_score"))},
                             "unanswerable": {"kind": "unanswerable_done_no", "prompt": unans}},
                 "note": "set_f1: grader returns the extracted list, the scorer computes HERB's "
                         "normalised set F1 against gold; likert100: score/100; unanswerable: "
                         "correct iff done == no"}
    t["mtrag"] = {"source": "suite (gold responses live in mtrag-human/generation_tasks, not fetched)",
                  "kind": "yes_no", "strict": STRICT, "abstain": STRICT_ABSTAIN}
    t["ko_rag"] = {"source": "suite strict yes/no", "kind": "yes_no", "strict": STRICT}
    t["lme_ko"] = {**t["longmemeval"], "note": "LongMemEval templates with the Korean question/gold"}
    (judge_dir / "templates.json").write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    return t


def _fill(s: str, q: dict) -> str:
    return s.replace("<<QUESTION>>", q["query"]).replace("<<GOLD>>", str(q.get("answer", "")))


# datasets graded exactly like an existing one (same templates)
JUDGE_ALIAS = {"longmemeval_fresh": "longmemeval", "lme_ko_fresh": "lme_ko", "mtrag_un": "mtrag",
               "aihub_71795": "ko_rag", "engrama": "mtrag", "engrama_ko": "mtrag"}


def judge_prompt(dataset: str, q: dict, judge_dir: Path) -> dict:
    """Fields for the grader-only gold line."""
    if dataset == "mab":  # MemoryAgentBench's own judge-free metric: normalised substring EM, any alias
        return {"judge_source": "MemoryAgentBench sub-EM (normalised substring of any gold alias); no LLM",
                "judge_kind": "substring_any",
                "gold_values": list(q.get("answer_aliases") or [q.get("answer", "")])}
    dataset = JUDGE_ALIAS.get(dataset, dataset)
    t = json.loads((judge_dir / "templates.json").read_text(encoding="utf-8"))[dataset]
    out = {"judge_source": t["source"]}
    typ = q["type"]
    if dataset in ("longmemeval", "lme_ko"):
        key = "abstention" if q.get("abstain") else typ
        return {**out, "judge_kind": "yes_no", "judge_prompt": _fill(t["by_type"][key], q)}
    if dataset == "locomo":
        p = t["abstain"] if q.get("abstain") else t["strict"]
        return {**out, "judge_kind": "yes_no", "judge_prompt": _fill(p, q),
                "judge_prompt_lenient_mem0": None if q.get("abstain") else _fill(t["lenient_mem0"], q)}
    if dataset == "beam":
        items = [x for x in (q.get("rubric") or []) if x] or [str(q.get("answer", ""))]
        return {**out, "judge_kind": "rubric_items",
                "judge_prompts": [t["item_prompt"].replace("<<RUBRIC_ITEM>>", it) for it in items],
                "judge_note": t["note"]}
    if dataset == "meme":
        p = t["by_type"][typ]
        ev = q.get("entity_values") or {}
        if typ == "ER":
            gold = next(iter(ev.values()), q.get("answer", ""))
            return {**out, "judge_kind": "substring", "gold_value": str(gold)}
        qq = dict(q)
        if typ == "Agg":
            qq["answer"] = ", ".join(f'"{v}"' for v in ev.values())
        elif typ == "Tr":
            v = next(iter(ev.values()), [])
            qq["answer"] = ", ".join(v) if isinstance(v, list) else str(v)
        elif typ in ("Del", "Abs"):
            qq["answer"] = q.get("answer", "")
        return {**out, "judge_kind": "json_correct", "judge_prompt": _fill(p, qq),
                "judge_note": t["note"]}
    if dataset == "herb":
        b = t["by_type"]["unanswerable" if q.get("abstain") else typ]
        rec = {**out, "judge_kind": b["kind"], "judge_prompt": _fill(b["prompt"], q)}
        if b["kind"] == "set_f1":
            rec["extract_key"] = b["key"]
            try:
                rec["gold_list"] = json.loads(q.get("answer", "[]"))
            except json.JSONDecodeError:
                rec["gold_list"] = [q.get("answer", "")]
        return rec
    if dataset == "mtrag":
        p = t["abstain"] if q.get("abstain") else t["strict"]
        return {**out, "judge_kind": "yes_no" if q.get("answer") or q.get("abstain") else "reference_missing",
                "judge_prompt": _fill(p, q)}
    return {**out, "judge_kind": "yes_no", "judge_prompt": _fill(t["strict"], q)}


def main() -> None:
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    a = ap.parse_args()
    t = extract(Path(a.eval_dir) / "judge")
    print({k: (v.get("kind") if isinstance(v, dict) else v) for k, v in t.items()})
    print("LME types:", sorted(t["longmemeval"]["by_type"]))


if __name__ == "__main__":
    main()

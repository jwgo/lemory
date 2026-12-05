"""Answer-accuracy stage: emit answerer/grader batch files, then score grades.

emit (needs an engine; reuses <eval>/idx/<label>/<dataset> from run.py):
    <venv>\\Scripts\\python.exe -I -X utf8 benchmarks/suite2026/answers.py emit \\
        --dataset locomo --engine-label v0.3.0 --engine-src <checkout> --eval-dir <eval>
  -> <eval>/answers/<label>/<dataset>/batch_NN.jsonl   (answerer sees ONLY these:
         id, question, question_date, history, context)
     <eval>/answers/<label>/<dataset>/gold_NN.jsonl    (grader only: gold, question_type,
         abstain, rubric, judge_kind, judge_prompt(s) with <<RESPONSE>> left to fill;
         official texts from <eval>/judge/templates.json, see judges.py)

  The context is what the engine's own ask() path assembles: ask() runs with a
  capturing LLM whose generate() records the prompt and returns "", and the
  NOTES block is cut out of it. Fallbacks: build_context(sources), then a plain
  formatter. Markers are stripped; the context is capped at ~3,000 tokens
  (estimate: ASCII chars/4 + other chars/1.2) on whole-source boundaries.

score (engine-free): the grader writes graded_NN.jsonl lines {"id": ..., <result>}
    with <result> one of the shapes listed in grade_value() below
    python -I -X utf8 benchmarks/suite2026/answers.py score --dataset locomo --engine-label v0.3.0
"""
from __future__ import annotations

import argparse
import inspect
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import (MARK_RE, asof_overrides, eval_dir_arg, prepared_dir,  # noqa: E402
                          read_jsonl, set_reference_time, write_jsonl)

BATCH = 20
MAX_TOKENS = 3000
ANSWERER_INSTRUCTIONS = (
    "Answer the question using ONLY the context (numbered notes with titles and dates). "
    "If the context does not contain the answer, say you don't know. Be concise. "
    "Use the question date, if given, as 'today'.")
# dataset-specific additions to the answerer instructions (the benchmark's own
# protocol states them to every system, so they are part of the task)
EXTRA_INSTRUCTIONS = {
    "mab": " The notes may contain numbered facts. When facts contradict each other, the fact "
           "with the larger number is the newer one and is the one that holds. Give only the "
           "answer (a name, place or short phrase).",
}


def est_tokens(s: str) -> int:
    a = sum(1 for ch in s if ord(ch) < 128)
    return int(a / 4 + (len(s) - a) / 1.2)


def cap_context(ctx: str, max_tokens: int = MAX_TOKENS) -> str:
    ctx = MARK_RE.sub("", ctx)
    blocks = re.split(r"\n(?=\[\d+\] )", ctx.strip())
    out, used = [], 0
    for b in blocks:
        t = est_tokens(b)
        if used + t > max_tokens:
            if not out:  # first block alone is too long: truncate it
                keep = int(len(b) * max_tokens / max(t, 1))
                out.append(b[:keep] + " …")
            break
        out.append(b)
        used += t
    return "\n".join(out)


class _CaptureLLM:
    """Wraps the engine's real client: embeddings pass through, generation is captured."""

    def __init__(self, real):  # noqa: ANN001
        self._real = real
        self.prompts: list[str] = []

    def __getattr__(self, name):  # noqa: ANN001
        return getattr(self._real, name)

    def generate(self, prompt, system=None, **kw):  # noqa: ANN001
        self.prompts.append(prompt)
        return ""

    def generate_json(self, prompt, system=None, **kw):  # noqa: ANN001
        return {}

    def stream(self, prompt, system=None, **kw):  # noqa: ANN001
        self.prompts.append(prompt)
        return iter(())


def _fallback_context(hits) -> str:  # noqa: ANN001
    try:
        from lemory.retrieval.answer import build_context
        return build_context(hits)
    except Exception:
        from datetime import datetime
        parts = []
        for i, h in enumerate(hits, 1):
            d = getattr(h, "doc_date", 0) or 0
            date = f" ({datetime.fromtimestamp(d).date().isoformat()})" if d > 0 else ""
            parts.append(f"[{i}] {h.title}{date}" + (f" › {h.heading}" if h.heading else "")
                         + f"\n{h.text}\n")
        return "\n".join(parts)


def engine_context(eng, cap: _CaptureLLM, q: dict) -> tuple[str, str]:  # noqa: ANN001
    """(context, how) exactly as ask() would assemble it."""
    question = q["query"] if not q.get("queries") else q["queries"].get("lastturn", q["query"])
    kw = {}
    params = inspect.signature(eng.ask).parameters
    if q.get("history") and "history" in params:
        kw["history"] = [{"role": "user", "content": h} for h in q["history"]]
    n0 = len(cap.prompts)
    ans = eng.ask(question, **kw)
    if len(cap.prompts) > n0:
        p = cap.prompts[-1]
        m = re.search(r"NOTES:\n(.*?)\n\nQUESTION:", p, re.S)
        if m:
            return m.group(1), "captured ask() prompt"
        return p, "captured ask() prompt (unparsed)"
    return _fallback_context(getattr(ans, "sources", []) or []), "ask() sources + build_context"


def judge_for(dataset: str, q: dict, judge_dir: Path) -> dict:
    """Pick the dataset's official grading text for this question type."""
    from judges import judge_prompt
    return judge_prompt(dataset, q, judge_dir)


def answers_dir(root: Path, label: str, dataset: str, split: str = "all") -> Path:
    """answers/<label>/<dataset> for the full answer-stage sample; a split
    emission goes to answers/<label>@<split>/<dataset> so batch numbering of
    the full sample (and its answers_/graded_ files) never shifts."""
    return root / "answers" / (label if split == "all" else f"{label}@{split}") / dataset


def emit(root: Path, dataset: str, label: str, engine_src: str | None, threads: int,
         split: str = "all") -> None:
    from run import load_engine, wire_shared_cache

    lemory, LemoryConfig, Engine = load_engine(engine_src, threads)
    pd = prepared_dir(root, dataset)
    out = answers_dir(root, label, dataset, split)
    out.mkdir(parents=True, exist_ok=True)
    qs = sorted((q for q in read_jsonl(pd / "questions.jsonl") if q.get("answer_stage")),
                key=lambda q: (q["vault"], q["id"]))
    if split != "all":
        from splits import filter_split
        qs = filter_split(root, dataset, qs, split)
    # contexts are split-independent: reuse the full sample's cache when present
    full_cache = answers_dir(root, label, dataset) / "_contexts.jsonl"
    meta = json.loads((pd / "meta.json").read_text(encoding="utf-8"))
    per_q = bool(meta.get("per_question_vault"))
    contexts: dict[str, tuple[str, str]] = {}
    cache = out / "_contexts.jsonl"
    for r in read_jsonl(full_cache) + read_jsonl(cache):
        contexts[r["id"]] = (r["context"], r["how"])
    by_vault: dict[str, list] = defaultdict(list)
    for q in qs:
        if q["id"] not in contexts:
            by_vault[q["vault"]].append(q)
    for vname, group in sorted(by_vault.items()):
        data_dir = root / "idx" / label / dataset / vname
        cfg = LemoryConfig(vault=pd / "vaults" / vname, data_dir=data_dir, provider="local",
                           **asof_overrides(meta, LemoryConfig))
        base = Engine(cfg)
        cap = _CaptureLLM(base.llm)
        eng = Engine(cfg, llm=cap, store=base.store)
        if per_q:
            data_dir.parent.mkdir(parents=True, exist_ok=True)
            wire_shared_cache(eng, data_dir.parent / "embed_shared.sqlite")
        try:
            eng.index()
            with open(cache, "a", encoding="utf-8") as fh:
                for q in group:
                    set_reference_time(eng, q)  # "today" = the question date
                    ctx, how = engine_context(eng, cap, q)
                    contexts[q["id"]] = (ctx, how)
                    fh.write(json.dumps({"id": q["id"], "context": ctx, "how": how},
                                        ensure_ascii=False) + "\n")
        finally:
            base.close()
            if per_q:
                import shutil
                shutil.rmtree(data_dir, ignore_errors=True)
        print(f"[{dataset}] contexts for {vname}: {len(group)}", flush=True)
    judge_dir = root / "judge"
    for i in range(0, len(qs), BATCH):
        part = qs[i:i + BATCH]
        nn = f"{i // BATCH:02d}"
        write_jsonl(out / f"batch_{nn}.jsonl", (
            {"id": q["id"], "instructions": ANSWERER_INSTRUCTIONS + EXTRA_INSTRUCTIONS.get(dataset, ""),
             "question": q["query"],
             "question_date": q.get("question_date"), "history": q.get("history") or [],
             "context": cap_context(contexts[q["id"]][0])} for q in part))
        write_jsonl(out / f"gold_{nn}.jsonl", (
            {"id": q["id"], "question": q["query"], "gold": q.get("answer", ""),
             "question_type": q["type"], "abstain": bool(q.get("abstain")),
             "rubric": q.get("rubric"), "context_source": contexts[q["id"]][1],
             **judge_for(dataset, q, judge_dir)} for q in part))
    print(f"[{dataset}] wrote {len(range(0, len(qs), BATCH))} batches for {len(qs)} questions -> {out}")


def _herb_norm(s: str) -> str:
    import string
    s = "".join(ch for ch in str(s).lower() if ch not in set(string.punctuation))
    return " ".join(re.sub(r"\b(a|an|the)\b", " ", s).split())


def grade_value(g: dict, r: dict) -> float:
    """Accepted graded-line shapes (pick what the judge kind asks for):
    {"correct": bool} | {"verdict": "yes"|"no"} | {"score": 0..1} (BEAM: mean of
    item scores; HERB content: likert/100) | {"item_scores": [1, .5, 0]} |
    {"extracted": [...]} (HERB set F1 vs gold_list) | {"done": "yes"|"no"} (HERB
    unanswerable: correct iff no) | {"response": "..."} (MEME ER substring)."""
    kind = g.get("judge_kind")
    if "extracted" in r and g.get("gold_list") is not None:
        t = {_herb_norm(x) for x in g["gold_list"]}
        p = {_herb_norm(x) for x in r["extracted"] or []}
        tp = len(t & p)
        prec, rec = (tp / len(p) if p else 0.0), (tp / len(t) if t else 0.0)
        return 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    if kind == "unanswerable_done_no" and "done" in r:
        return float(str(r["done"]).strip().lower() == "no")
    if kind == "substring_any" and "response" in r:  # MemoryAgentBench sub-EM, any alias
        from score import _norm_ans
        resp = _norm_ans(r["response"])
        return float(any(_norm_ans(x) and _norm_ans(x) in resp for x in g.get("gold_values") or []))
    if kind == "substring" and "response" in r:
        return float(" ".join(g["gold_value"].lower().split()) in " ".join(str(r["response"]).lower().split()))
    if "item_scores" in r:
        xs = [float(x) for x in r["item_scores"]]
        return sum(xs) / len(xs) if xs else 0.0
    if "score" in r:
        return float(r["score"])
    if "verdict" in r:
        return float(str(r["verdict"]).strip().lower().startswith("yes"))
    return float(bool(r.get("correct")))


# HERB's published "Avg" (arXiv 2506.23139 Table; code/evaluate.py): mean of the
# FOUR answerable type means · Content (Likert/100), People (person), Customer
# (company), Artifact (url and pr pooled: evaluate.py appends pr scores to the
# url list) · unanswerable questions are reported separately, never averaged in.
HERB_TYPES = {"content": "Content", "person": "People", "company": "Customer",
              "url": "Artifact", "pr": "Artifact"}


def herb_aggregate(per_id: dict[str, tuple[str, bool, float]]) -> dict:
    """per_id: {id: (question_type, abstain, value)} -> HERB published-style average."""
    buckets: dict[str, list[float]] = defaultdict(list)
    unans: list[float] = []
    for t, abstain, v in per_id.values():
        if abstain:
            unans.append(v)
        elif t in HERB_TYPES:
            buckets[HERB_TYPES[t]].append(v)
    types = {k: {"n": len(v), "mean": round(sum(v) / len(v), 4)} for k, v in sorted(buckets.items())}
    four = ["Content", "People", "Customer", "Artifact"]
    have = [k for k in four if k in types]
    out = {"types": types, "missing_types": [k for k in four if k not in types],
           "herb_avg_4types": round(sum(types[k]["mean"] for k in have) / len(have), 4) if have else None,
           "note": "mean of the four answerable type means (as HERB's Avg); unanswerable excluded"
                   + ("" if len(have) == 4 else "; INCOMPLETE: not all four types graded")}
    if unans:
        out["unanswerable"] = {"n": len(unans), "acc": round(sum(unans) / len(unans), 4)}
    return out


def score(root: Path, dataset: str, label: str, split: str = "all") -> dict:
    out = answers_dir(root, label, dataset, split)
    if not out.exists():
        out = answers_dir(root, label, dataset)  # filter the full sample by split ids
    gold = {g["id"]: g for p in sorted(out.glob("gold_*.jsonl")) for g in read_jsonl(p)}
    if split != "all":
        from splits import load
        rec = load(root)["datasets"].get(dataset)
        if rec is None:
            raise SystemExit(f"{dataset} has no entry in splits.json")
        want = set(rec[split])
        gold = {k: v for k, v in gold.items() if k in want}
    graded = {r["id"]: r for p in sorted(out.glob("graded_*.jsonl")) for r in read_jsonl(p)}
    per_id: dict[str, tuple[str, bool, float]] = {}
    by_type: dict[str, list[float]] = defaultdict(list)
    for gid, g in gold.items():
        r = graded.get(gid)
        if r is None:
            continue
        v = grade_value(g, r)
        per_id[gid] = (g["question_type"], bool(g["abstain"]), v)
        t = g["question_type"] + (" (abstain)" if g["abstain"] and "abs" not in g["question_type"] else "")
        by_type[t].append(v)
        by_type["__all__"].append(v)
    res = {"dataset": dataset, "engine_label": label, "split": split,
           "graded": len(set(graded) & set(gold)), "gold": len(gold),
           "accuracy": {t: {"n": len(v), "acc": round(sum(v) / len(v), 4)}
                        for t, v in sorted(by_type.items())}}
    if dataset == "herb":
        res["herb_published_style"] = herb_aggregate(per_id)
    sfx = "" if split == "all" else f"_{split}"
    (out / f"accuracy{sfx}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["emit", "score"])
    eval_dir_arg(ap)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--engine-label", required=True)
    ap.add_argument("--engine-src", default=None)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--split", choices=["all", "dev", "heldout"], default="all",
                    help="emit/score only this side of <eval>/splits.json (default all)")
    a = ap.parse_args()
    root = Path(a.eval_dir)
    if a.cmd == "emit":
        emit(root, a.dataset, a.engine_label, a.engine_src, a.threads, a.split)
    else:
        print(json.dumps(score(root, a.dataset, a.engine_label, a.split), indent=1))


if __name__ == "__main__":
    main()

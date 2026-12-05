"""Score run.py rows against the prepared gold.

    python -I -X utf8 benchmarks/suite2026/score.py --eval-dir <eval> \\
        --dataset locomo --engine-label v0.3.0 [--examples 5]

Definitions (identical for every engine):
  * chunk ranking = the engine's top-10 search hits; "@k" uses the first k hits.
  * note@k: notes = hit paths collapsed to unique notes in rank order, cut at k
    (the LongMemEval-full runner's definition). any = >=1 gold note, all = every gold note.
  * unit recall@k: gold turns / messages / passages credited by the first k chunks
    (marker, or >= half / >= 200 chars of the unit's text shown), averaged; all = every unit.
  * passage@k / nDCG@k (MTRAG): credited passages de-duplicated in rank order, cut at k.
  * mrr@10 on notes; latest>superseded (MEME knowledge-update types).
  * ctx_*: CONTEXT RECALL · the context the engine's own ask() path assembles
    (run.py context.jsonl), cut at the same 3,000-token budget for every engine.
    ctx_unit_recall / ctx_unit_all: gold units whose TEXT is shown in the kept
    blocks (>= half of the unit or >= 200 chars; markers ignored, so a neighbour
    line can't credit a whole turn); ctx_note_any / ctx_note_all: gold notes
    among the kept blocks' sources. Chunk size can't game it: a fixed token
    budget is a fixed amount of evidence space.
  * --recredit recomputes credits from the stored texts with the current unit
    map (units/ + units_turn/ overlay), e.g. after adding turn units to a
    dataset that was prepared note-level only.
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import (KS, eval_dir_arg, load_units, prepared_dir, read_jsonl,  # noqa: E402
                          turn_gold)


def _norm_ans(s: str) -> str:
    """MemoryAgentBench-style answer normalisation (lowercase, drop
    punctuation and English articles, fold whitespace)."""
    import re
    import string
    s = str(s).lower()
    s = "".join(ch for ch in s if ch not in set(string.punctuation))
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def context_metrics(q: dict, crow: dict) -> dict:
    m: dict[str, float] = {}
    blocks = crow.get("blocks", [])
    if q.get("answer_aliases"):
        al = [_norm_ans(x) for x in q["answer_aliases"] if _norm_ans(x)]
        blob = _norm_ans(" ".join(b.get("text", "") for b in blocks))
        m["ctx_answer_hit"] = float(any(x in blob for x in al))
    notes = {b["path"] for b in blocks if b.get("path")}
    units = {u for b in blocks for u in b.get("units", [])}
    gn = set(q.get("gold_notes") or [])
    gu = set(q.get("gold_units") or [])
    if gn:
        m["ctx_note_any"] = float(bool(gn & notes))
        m["ctx_note_all"] = float(gn <= notes)
    if gu:
        m["ctx_unit_recall"] = len(gu & units) / len(gu)
        m["ctx_unit_all"] = float(gu <= units)
    m["ctx_tokens"] = float(crow.get("tokens", 0))
    m["ctx_blocks"] = float(len(blocks))
    return m


def _notes(hits: list[dict]) -> list[str]:
    seen: list[str] = []
    for h in hits:
        if h["path"] not in seen:
            seen.append(h["path"])
    return seen


def _ranked_units(hits: list[dict]) -> list[str]:
    seen: list[str] = []
    for h in hits:
        for u in h.get("units", []):
            if u not in seen:
                seen.append(u)
    return seen


def per_question(q: dict, row: dict) -> dict:
    hits = row["hits"]
    m: dict[str, float] = {}
    notes = _notes(hits)
    gn = set(q.get("gold_notes") or [])
    gu = set(q.get("gold_units") or [])
    if gn:
        for k in KS:
            top = set(notes[:k])
            m[f"note_any@{k}"] = float(bool(gn & top))
            m[f"note_all@{k}"] = float(gn <= top)
        rr = 0.0
        for i, p in enumerate(notes[:10]):
            if p in gn:
                rr = 1.0 / (i + 1)
                break
        m["mrr@10"] = rr
        # document-level nDCG@10 / recall@10 over DISTINCT notes in rank order
        # (binary relevance; = MTEB's metric when one note is one corpus doc
        # and the run fetched >= 10 distinct notes, see meta search_k)
        top = notes[:10]
        dcg = sum(1 / math.log2(i + 2) for i, p in enumerate(top) if p in gn)
        idcg = sum(1 / math.log2(i + 2) for i in range(min(len(gn), 10)))
        m["note_ndcg@10"] = dcg / idcg if idcg else 0.0
        m["note_recall@10"] = len(gn & set(top)) / len(gn)
    aliases = q.get("answer_aliases")
    if aliases:  # PROXY (no evidence labels in the dataset): an answer alias shown in the top-k chunks
        al = [_norm_ans(x) for x in aliases if _norm_ans(x)]
        for k in KS:
            blob = _norm_ans(" ".join(h.get("text", "") for h in hits[:k]))
            m[f"answer_hit@{k}"] = float(any(x in blob for x in al))
    ep = set(q.get("gold_notes_episode") or [])
    if ep:
        for k in KS:
            m[f"note_ep_any@{k}"] = float(bool(ep & set(notes[:k])))
    if gu:
        for k in KS:
            got = set(u for h in hits[:k] for u in h.get("units", []))
            m[f"unit_recall@{k}"] = len(gu & got) / len(gu)
            m[f"unit_all@{k}"] = float(gu <= got)
        ranked = _ranked_units(hits)
        for k in (5, 10):
            top = ranked[:k]
            m[f"passage_recall@{k}"] = len(gu & set(top)) / len(gu)
            dcg = sum(1 / math.log2(i + 2) for i, u in enumerate(top) if u in gu)
            idcg = sum(1 / math.log2(i + 2) for i in range(min(len(gu), k)))
            m[f"ndcg@{k}"] = dcg / idcg if idcg else 0.0
        m["unit_ceiling@10"] = min(1.0, 10 / len(gu))  # if each chunk carried one unit
    if q.get("latest_note") and q.get("superseded_notes"):
        rank = {p: i for i, p in enumerate(notes)}
        lr = rank.get(q["latest_note"], math.inf)
        sr = min((rank.get(p, math.inf) for p in q["superseded_notes"]), default=math.inf)
        m["latest_retrieved@10"] = float(lr < math.inf)
        m["latest_above_superseded"] = float(lr < sr)
    return m


def aggregate(rows: list[dict]) -> dict:
    keys = sorted({k for r in rows for k in r})
    out = {"n": len(rows)}
    for k in keys:
        vals = [r[k] for r in rows if k in r]
        if vals:
            out[k] = round(sum(vals) / len(vals), 4)
            if len(vals) != len(rows):
                out[f"n[{k}]"] = len(vals)
    return out


def score(root: Path, dataset: str, label: str, results: Path | None = None,
          examples: int = 0, recredit: bool = False, split: str = "all",
          heldout_examples: bool = False) -> dict:
    pd = prepared_dir(root, dataset)
    res = results or root / "results" / label / dataset
    qs = {q["id"]: q for q in read_jsonl(pd / "questions.jsonl")}
    if split != "all":
        from splits import filter_split
        qs = {q["id"]: q for q in filter_split(root, dataset, list(qs.values()), split)}
    for qid, gu in turn_gold(pd).items():  # units_turn overlay (note-level datasets)
        if qid in qs and not qs[qid].get("gold_units"):
            qs[qid]["gold_units"] = list(gu)
    rows = read_jsonl(res / "rows.jsonl")
    crows = read_jsonl(res / "context.jsonl")
    if recredit:
        from suite_common import norm_path
        umaps: dict[str, object] = {}

        def umap_for(qid: str):  # noqa: ANN202
            v = qs.get(qid, {}).get("vault")
            if v not in umaps:
                umaps[v] = load_units(pd, v)
            return umaps[v]
        for r in rows:
            um = umap_for(r["id"])
            for h in r["hits"]:
                h["units"] = um.credit(norm_path(h["path"]), h.get("text", ""))
        for r in crows:
            um = umap_for(r["id"])
            for b in r.get("blocks", []):
                b["units"] = (um.credit(b["path"], b["text"], markers=False) if b.get("path")
                              else um.credit_anywhere(b["text"]))
    ctx_last: dict[tuple, dict] = {}
    for r in crows:
        ctx_last[(r["id"], r["arm"], r["cond"])] = r
    last: dict[tuple, dict] = {}
    for r in rows:
        last[(r["id"], r["arm"], r["cond"])] = r
    groups: dict[tuple, list] = defaultdict(list)
    per_type: dict[tuple, list] = defaultdict(list)
    lat: dict[tuple, list] = defaultdict(list)
    fails: dict[tuple, list] = defaultdict(list)
    for (qid, arm, cond), r in sorted(last.items()):
        q = qs.get(qid)
        if q is None or not q.get("retrieval"):
            continue
        m = per_question(q, r)
        if not m:
            continue
        crow = ctx_last.get((qid, arm, cond))
        if crow is not None:
            m.update(context_metrics(q, crow))
        groups[(arm, cond)].append(m)
        per_type[(arm, cond, q["type"])].append(m)
        lat[(arm, cond)].append(r["latency_ms"])
        miss = m.get("unit_recall@10", m.get("note_any@10", 1.0)) == 0.0
        if miss:
            fails[(arm, cond, q["type"])].append((q, r))
    summary: dict = {"dataset": dataset, "engine_label": label, "split": split, "results": {}}
    for (arm, cond), ms in sorted(groups.items()):
        l = sorted(lat[(arm, cond)])
        summary["results"][f"{arm}/{cond}"] = {
            "overall": aggregate(ms),
            "by_type": {t: aggregate(v) for (a2, c2, t), v in sorted(per_type.items())
                        if a2 == arm and c2 == cond},
            "latency_ms": {"p50": round(statistics.median(l), 1),
                           "p95": round(l[int(0.95 * (len(l) - 1))], 1),
                           "mean": round(sum(l) / len(l), 1)},
        }
    idx = read_jsonl(res / "index.jsonl")
    if idx:
        last_idx: dict[str, dict] = {}
        for x in idx:  # first full build per vault is the meaningful index time
            last_idx.setdefault(x["vault"], x)
        summary["index"] = {"vaults": len(last_idx),
                            "total_s": round(sum(x["index_s"] for x in last_idx.values()), 1),
                            "chunks": sum(x["report"].get("chunks", 0) for x in last_idx.values())}
    sfx = "" if split == "all" else f"_{split}"
    (res / f"summary{sfx}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False),
                                            encoding="utf-8")
    if examples and split == "all":
        # failure examples are what engine writers read while tuning: only dev questions
        # go in, unless the lead asks for held-out ones explicitly
        dev_only = None
        if not heldout_examples and (root / "splits.json").exists():
            sp = json.loads((root / "splits.json").read_text(encoding="utf-8")).get("datasets", {}).get(dataset)
            if sp is not None:
                dev_only = set(sp["dev"])
        ex = {"_note": "dev questions only (splits.json)" if dev_only is not None else "all questions"}
        for (arm, cond, t), items in sorted(fails.items()):
            if dev_only is not None:
                items = [(q, r) for q, r in items if q["id"] in dev_only]
                if not items:
                    continue
            ex[f"{arm}/{cond}/{t}"] = {"n_fail": len(items), "examples": [
                {"id": q["id"], "query": r["query"][:500], "answer": q.get("answer", "")[:200],
                 "gold_notes": q.get("gold_notes"), "gold_units": (q.get("gold_units") or [])[:12],
                 "retrieved": [{"path": h["path"], "units": h["units"][:6],
                                "text": h["text"][:300]} for h in r["hits"][:5]]}
                for q, r in items[:examples]]}
        (res / "failures.json").write_text(json.dumps(ex, indent=1, ensure_ascii=False),
                                           encoding="utf-8")
    return summary


def render(summary: dict, keys: list[str] | None = None) -> str:
    lines = []
    for ac, block in summary["results"].items():
        o = block["overall"]
        cols = keys or [k for k in o if k != "n" and not k.startswith("n[") and "ceiling" not in k]
        lines.append(f"### {summary['dataset']} · {summary['engine_label']} · {ac} "
                     f"(n={o['n']}, p50 {block['latency_ms']['p50']} ms)")
        lines.append("| type | n | " + " | ".join(cols) + " |")
        lines.append("|---|---|" + "---|" * len(cols))
        for t, b in list(block["by_type"].items()) + [("**all**", o)]:
            lines.append(f"| {t} | {b['n']} | " + " | ".join(
                f"{b[c]:.3f}" if c in b else "-" for c in cols) + " |")
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--engine-label", required=True)
    ap.add_argument("--results", default=None)
    ap.add_argument("--examples", type=int, default=5)
    ap.add_argument("--keys", default=None)
    ap.add_argument("--recredit", action="store_true",
                    help="recompute unit credits from stored texts (units/ + units_turn/)")
    ap.add_argument("--split", choices=["all", "dev", "heldout"], default="all",
                    help="score only this side of <eval>/splits.json (summary_<split>.json)")
    ap.add_argument("--heldout-examples", action="store_true",
                    help="lead only: also put held-out questions into failures.json")
    a = ap.parse_args()
    s = score(Path(a.eval_dir), a.dataset, a.engine_label,
              Path(a.results) if a.results else None, a.examples, a.recredit, a.split,
              a.heldout_examples)
    print(render(s, a.keys.split(",") if a.keys else None))
    if "index" in s:
        print("index:", s["index"])


if __name__ == "__main__":
    main()

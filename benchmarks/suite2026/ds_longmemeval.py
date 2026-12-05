"""LongMemEval-S (cleaned): per-question haystack vaults, protocol-identical to
benchmarks/run_longmemeval_full.py (same note layout as run_longmemeval.build_vault,
k=10 hybrid+graph chunks collapsed to unique notes, abstention excluded).

The v0.3.0 numbers are NOT re-run: `committed()` extracts the sampled ids from
benchmarks/work/longmemeval-full/rows.jsonl (read-only).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from suite_common import (SUITE_DIR, answer_sample, prepared_dir, read_jsonl, read_manifest,
                          save_prepared, stratified_sample, strata_counts)

NAME = "longmemeval"
SRC = "data/longmemeval/longmemeval_s_cleaned.json"
N_SAMPLE = 120
COMMITTED_ROWS = SUITE_DIR.parent / "work" / "longmemeval-full" / "rows.jsonl"


def build_vault(q: dict, vault: Path) -> None:
    """Byte-for-byte the layout of benchmarks/run_longmemeval.build_vault."""
    vault.mkdir(parents=True, exist_ok=True)
    dates = q.get("haystack_dates") or []
    for i, sess in enumerate(q["haystack_sessions"]):
        date = str(dates[i])[:10].replace("/", "-") if i < len(dates) else ""
        lines = [f"{t.get('role', '?')}: {t.get('content', '')}" for t in sess]
        fm = f"---\ndate: {date}\n---\n" if date else ""
        (vault / f"Session {i+1:03d}.md").write_text(
            fm + f"# Session {i+1} ({date})\n\n" + "\n".join(lines), encoding="utf-8",
            newline="\n")


def prepare(root: Path) -> None:
    data = json.loads((root / SRC).read_text(encoding="utf-8"))
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    items = []
    for q in data:
        qid = str(q["question_id"])
        gold = sorted({f"Session {q['haystack_session_ids'].index(s) + 1:03d}.md"
                       for s in q["answer_session_ids"] if s in q["haystack_session_ids"]})
        items.append({"id": qid, "vault": qid, "type": q["question_type"],
                      "query": q["question"], "question_date": str(q.get("question_date", "")),
                      "gold_notes": gold, "gold_units": [], "answer": str(q["answer"]),
                      "abstain": qid.endswith("_abs"), "_raw": q})
    retr_pool = [q for q in items if not q["abstain"]]
    retr = stratified_sample(retr_pool, lambda q: q["type"], N_SAMPLE)
    absq = [q for q in items if q["abstain"]]
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = []
    for q in items:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
        raw = q.pop("_raw")
        if q["retrieval"] or q["answer_stage"]:
            build_vault(raw, pd / "vaults" / q["vault"])
            keep.append(q)
    save_prepared(root, NAME, keep, {},
                  meta={"vault_layout": "per-question vault, one note per haystack session "
                        "(identical to benchmarks/run_longmemeval.build_vault)",
                        "per_question_vault": True},
                  manifest={"source": "xiaowu0162/longmemeval-cleaned longmemeval_s_cleaned.json",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "pool": strata_counts(retr_pool, lambda q: q["type"]),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"] + (
                                "_abs" if q["abstain"] else ""))})


def committed(out_dir: Path) -> dict:
    """v0.3.0 numbers for exactly the sampled ids, from the committed rows."""
    ids = set(read_manifest(NAME)["retrieval_ids"])
    rows = {r["qid"]: r for r in read_jsonl(COMMITTED_ROWS)}
    missing = sorted(ids - set(rows))
    sel = [rows[i] for i in sorted(ids) if i in rows]
    def agg(rs: list[dict]) -> dict:
        n = len(rs)
        return {"n": n, **{f"{m}@{k}": round(sum(bool(r[f"lemory_{m}@{k}"]) for r in rs) / n, 4)
                           for m in ("any", "all") for k in (5, 10)},
                **{f"vector_{m}@{k}": round(sum(bool(r[f"vector_{m}@{k}"]) for r in rs) / n, 4)
                   for m in ("any", "all") for k in (5, 10)}}
    by_type: dict[str, list] = {}
    for r in sel:
        by_type.setdefault(r["type"], []).append(r)
    summary = {"dataset": NAME, "engine_label": "v0.3.0", "source": str(COMMITTED_ROWS.name),
               "note": "extracted from committed v0.3.0 rows, not re-run",
               "missing_ids": missing, "overall": agg(sel),
               "by_type": {t: agg(v) for t, v in sorted(by_type.items())},
               "full_470": agg(list(rows.values()))}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    with open(out_dir / "rows_committed_extract.jsonl", "w", encoding="utf-8") as fh:
        for r in sel:
            fh.write(json.dumps(r) + "\n")
    return summary


def turn_units(root: Path) -> None:
    """Marker-free TURN units sidecar (units_turn/<qid>.json + gold.json) for
    the prepared per-question vaults: gold = the `has_answer` turns of the
    answer sessions, credited by text coverage only. Vault files untouched."""
    from suite_common import norm_text
    data = json.loads((root / SRC).read_text(encoding="utf-8"))
    pd = prepared_dir(root, NAME)
    wanted = {q["id"] for q in read_jsonl(pd / "questions.jsonl")}
    out = pd / "units_turn"
    out.mkdir(parents=True, exist_ok=True)
    gold: dict[str, list[str]] = {}
    n_units = missing = 0
    for q in data:
        qid = str(q["question_id"])
        if qid not in wanted or not (pd / "vaults" / qid).is_dir():
            continue
        units: dict[str, list[list[str]]] = {}
        for i, (sid, sess) in enumerate(zip(q["haystack_session_ids"], q["haystack_sessions"])):
            if sid not in q["answer_session_ids"]:
                continue
            rel = f"Session {i + 1:03d}.md"
            note = norm_text((pd / "vaults" / qid / rel).read_text(encoding="utf-8"))
            for j, t in enumerate(sess):
                if not t.get("has_answer"):
                    continue
                utext = norm_text(f"{t.get('role', '?')}: {t.get('content', '')}")
                if utext not in note:
                    missing += 1
                    continue
                uid = f"{rel[:-3]}#t{j}"
                units.setdefault(rel, []).append([uid, utext])
                gold.setdefault(qid, []).append(uid)
                n_units += 1
        (out / f"{qid}.json").write_text(json.dumps({"units": units}, ensure_ascii=False),
                                         encoding="utf-8")
    (out / "gold.json").write_text(json.dumps(gold, indent=0), encoding="utf-8")
    print(f"[{NAME}] turn units: {n_units} gold turns for {len(gold)}/{len(wanted)} "
          f"questions, {missing} not found verbatim", flush=True)

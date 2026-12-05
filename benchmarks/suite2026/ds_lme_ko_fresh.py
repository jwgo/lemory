"""Clean held-out Korean LongMemEval questions (same UNOFFICIAL pooled vault as
lme_ko, NEW questions).

Why: lme_ko (all 120 + 6, burned as dev) was sampled with exactly the
LongMemEval-S sample ids, so neither set has an untouched held-out side.
This draw takes question ids that no earlier sample used AND whose gold
sessions are disjoint from every burned question's gold sessions (the pooled
vault holds every session, so evidence overlap would leak tuning).

The vault is a byte-for-byte copy of prepared/lme_ko/vaults/pooled (copied
with timestamps, read-only source), so an index of lme_ko can be copied to
idx/<label>/lme_ko_fresh/pooled and only re-checked, not re-embedded.
Sample: FRESH_N stratified by question_type (+ fresh abstention items for the
answer stage). Ids are excluded from longmemeval_fresh (see that module).
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from suite_common import (answer_sample, prepared_dir, read_jsonl, read_manifest, save_prepared,
                          stratified_sample, strata_counts)

NAME = "lme_ko_fresh"
SRC = "data/lme_ko/data/train.jsonl"
VAULT = "pooled"
FRESH_N = 120


def burned_ids() -> set[str]:
    out: set[str] = set()
    for m in ("lme_ko", "longmemeval"):
        man = read_manifest(m)
        out |= set(man["retrieval_ids"]) | set(man["answer_ids"])
    return out


def fresh_items(root: Path) -> tuple[list[dict], list[dict], dict]:
    rows = read_jsonl(Path(root) / SRC)
    note_of: dict[str, str] = {}
    for r in rows:  # replay ds_lme_ko numbering
        for sid in r["haystack_session_ids"]:
            if sid not in note_of:
                note_of[sid] = f"Session {len(note_of) + 1:04d}.md"
    burned = burned_ids()
    burned_sess = {s for r in rows if str(r["question_id"]) in burned for s in r.get("answer_session_ids", [])}
    items, absq = [], []
    skipped_overlap = 0
    for r in rows:
        qid = str(r["question_id"])
        if qid in burned:
            continue
        gold = set(r.get("answer_session_ids", []))
        if gold & burned_sess:
            skipped_overlap += 1
            continue
        q = {"id": qid, "vault": VAULT, "type": r["question_type"], "query": r["question"],
             "question_date": r.get("question_date"),
             "gold_notes": sorted({note_of[s] for s in gold if s in note_of}), "gold_units": [],
             "answer": str(r.get("answer", "")), "answer_en": str(r.get("answer_en", "")),
             "query_en": r.get("question_en"), "abstain": qid.endswith("_abs")}
        (absq if q["abstain"] else items).append(q)
    items = [q for q in items if q["gold_notes"]]
    return items, absq, {"burned_ids": len(burned), "burned_gold_sessions": len(burned_sess),
                         "skipped_gold_overlap": skipped_overlap}


def selected_ids(root: Path) -> set[str]:
    """Ids this module samples (longmemeval_fresh excludes them)."""
    items, absq, _ = fresh_items(root)
    retr = stratified_sample(items, lambda q: q["type"], FRESH_N)
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    return {q["id"] for q in retr} | {q["id"] for q in ans}


def prepare(root: Path) -> None:
    pd = prepared_dir(root, NAME)
    src_vault = prepared_dir(root, "lme_ko") / "vaults" / VAULT
    if not src_vault.is_dir():
        raise SystemExit("prepare lme_ko first (its pooled vault is copied)")
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    shutil.copytree(src_vault, pd / "vaults" / VAULT)  # copy2: keeps timestamps
    items, absq, stats = fresh_items(root)
    retr = stratified_sample(items, lambda q: q["type"], FRESH_N)
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items + absq if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    save_prepared(root, NAME, keep, {},
                  meta={"setting": "UNOFFICIAL pooled (as lme_ko); fresh question ids",
                        "pool_after_filters": len(items), **stats,
                        "vault_layout": "copy of prepared/lme_ko/vaults/pooled"},
                  manifest={"source": "NAMJOON/longmemeval-oracle-ko data/train.jsonl (licence: "
                            "see lme_ko manifest)", "setting": "unofficial pooled vault, fresh ids",
                            "excluded": "every lme_ko / longmemeval sampled id and any question whose "
                                        "gold sessions overlap theirs",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"] + (
                                "_abs" if q["abstain"] else ""))})
    turn_units(root)


def turn_units(root: Path) -> None:
    import ds_lme_ko
    old = ds_lme_ko.NAME
    ds_lme_ko.NAME = NAME  # same pooled vault layout; writes units_turn/ under this dataset
    try:
        ds_lme_ko.turn_units(root)
    finally:
        ds_lme_ko.NAME = old

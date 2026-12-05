"""Clean held-out LongMemEval-S questions (protocol identical to `longmemeval`:
per-question haystack vaults, same note layout).

Why: the 120 `longmemeval` ids were all tuned on (16 directly, the rest in
Korean translation via lme_ko). This draw takes ids never sampled by
longmemeval, lme_ko or lme_ko_fresh. FRESH_N retrieval questions stratified by
question_type, plus 6 never-used abstention items for the answer stage.
Cost: one ~115k-token haystack per question (about 500-600 chunks each, the
embed cache is shared across vaults), so keep FRESH_N modest on a shared CPU.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from suite_common import (answer_sample, prepared_dir, save_prepared, stratified_sample,
                          strata_counts)

NAME = "longmemeval_fresh"
SRC = "data/longmemeval/longmemeval_s_cleaned.json"
FRESH_N = 60


def prepare(root: Path) -> None:
    import ds_lme_ko_fresh
    from ds_longmemeval import build_vault
    data = json.loads((Path(root) / SRC).read_text(encoding="utf-8"))
    excluded = ds_lme_ko_fresh.burned_ids() | ds_lme_ko_fresh.selected_ids(root)
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    items, raw = [], {}
    for q in data:
        qid = str(q["question_id"])
        if qid in excluded:
            continue
        gold = sorted({f"Session {q['haystack_session_ids'].index(s) + 1:03d}.md"
                       for s in q["answer_session_ids"] if s in q["haystack_session_ids"]})
        items.append({"id": qid, "vault": qid, "type": q["question_type"], "query": q["question"],
                      "question_date": str(q.get("question_date", "")), "gold_notes": gold,
                      "gold_units": [], "answer": str(q["answer"]), "abstain": qid.endswith("_abs")})
        raw[qid] = q
    pool = [q for q in items if not q["abstain"] and q["gold_notes"]]
    absq = [q for q in items if q["abstain"]]
    retr = stratified_sample(pool, lambda q: q["type"], FRESH_N)
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
        build_vault(raw[q["id"]], pd / "vaults" / q["vault"])
    save_prepared(root, NAME, keep, {},
                  meta={"vault_layout": "per-question vault, one note per haystack session "
                        "(identical to longmemeval)", "per_question_vault": True,
                        "excluded_ids": len(excluded), "pool": len(pool)},
                  manifest={"source": "xiaowu0162/longmemeval-cleaned longmemeval_s_cleaned.json (MIT)",
                            "excluded": "every id sampled by longmemeval, lme_ko, lme_ko_fresh",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"] + (
                                "_abs" if q["abstain"] else ""))})
    import ds_longmemeval
    old = ds_longmemeval.NAME
    ds_longmemeval.NAME = NAME
    try:
        ds_longmemeval.turn_units(root)
    finally:
        ds_longmemeval.NAME = old

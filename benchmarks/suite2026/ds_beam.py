"""BEAM-100K -> 20 vaults; one dated note per batch (BEAM's time-anchored
session), one marker per turn so source_chat_ids are scoreable at turn level.

Rows come from data/beam_rows/*.json (the HF datasets-server JSON of the
100K split; see download.py). probing_questions and the id fields inside it
are Python-literal strings: parsed with ast.literal_eval only.
"""
from __future__ import annotations

import ast
import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from suite_common import (answer_sample, chat_note, check_markers_unique, prepared_dir,
                          save_prepared, strata_counts)

NAME = "beam"
SRC = "data/beam_rows"
_SUFFIX = re.compile(r"\s*->->\s*\d+\s*,\s*\d+\s*$")  # BEAM's own turn-index tag
GOLD_KEYS = ("answer", "ideal_answer", "ideal_response", "ideal_summary", "expected_compliance")


def _lit(v):
    if isinstance(v, str):
        try:
            return ast.literal_eval(v)
        except (ValueError, SyntaxError):
            return v
    return v


def _flat_ids(v) -> list[str]:
    v = _lit(v)
    out: list[str] = []
    if isinstance(v, dict):
        for x in v.values():
            out.extend(_flat_ids(x))
    elif isinstance(v, (list, tuple)):
        for x in v:
            out.extend(_flat_ids(x))
    elif isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit()):
        out.append(str(int(v)))
    return out


def _anchor(s) -> str | None:
    s = str(s or "")
    for fmt in ("%B-%d-%Y", "%b-%d-%Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def prepare(root: Path) -> None:
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    questions: list[dict] = []
    units_by_vault: dict[str, dict] = {}
    stats = {"missing_gold_turns": 0, "batches": 0, "turns": 0}
    for p in sorted((root / SRC).glob("100K-*.json")):
        row = json.loads(p.read_text(encoding="utf-8"))
        vname = f"beam{int(row['conversation_id']):02d}"
        vault = pd / "vaults" / vname
        units: dict[str, list] = {}
        turn_note: dict[str, str] = {}
        date = None
        for b, batch in enumerate(row["chat"]):
            for t in batch:
                d = _anchor(t.get("time_anchor"))
                if d:
                    date = d
                    break
            turns = []
            for t in batch:
                spk = "User" if t.get("role") == "user" else "Assistant"
                turns.append((spk, _SUFFIX.sub("", t.get("content") or ""), str(t["id"])))
            title = f"Session {b + 1:02d}" + (f" ({date})" if date else "")
            rel, u = chat_note(vault, f"Session {b + 1:02d}.md", title, date, turns)
            units[rel] = u
            for uid, _ in u:
                turn_note[uid] = rel
            stats["batches"] += 1
            stats["turns"] += len(u)
        units_by_vault[vname] = {"units": units, "markers": check_markers_unique(turn_note)}
        pq = _lit(row["probing_questions"])
        for qtype, items in pq.items():
            for i, q in enumerate(items):
                gold = _flat_ids(q.get("source_chat_ids", []))
                ok = [g for g in gold if g in turn_note]
                stats["missing_gold_turns"] += len(gold) - len(ok)
                ans = next((q[k] for k in GOLD_KEYS if q.get(k)), "")
                questions.append({
                    "id": f"{vname}-{qtype}-{i}", "vault": vname, "type": qtype,
                    "query": q["question"], "question_date": None,
                    "gold_units": sorted(set(ok), key=int),
                    "gold_notes": sorted({turn_note[g] for g in ok}),
                    "answer": str(ans), "abstain": qtype == "abstention",
                    "rubric": [str(x) for x in (_lit(q.get("rubric")) or [])]
                    if isinstance(_lit(q.get("rubric")), list) else [str(q.get("rubric", ""))],
                    "difficulty": q.get("difficulty"),
                })
    retr = [q for q in questions if not q["abstain"] and q["gold_units"]]
    absq = [q for q in questions if q["abstain"]]
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = []
    for q in questions:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
        if q["retrieval"] or q["answer_stage"]:
            keep.append(q)
    save_prepared(root, NAME, keep, units_by_vault,
                  meta={"vault_layout": "one vault per conversation; one note per batch "
                        "(Session NN.md) dated by the batch's time_anchor (last non-null "
                        "anchor carried forward); turns '**User|Assistant**: ^lm-<id> text'; "
                        "BEAM's trailing '->-> b,q' index tags stripped from user turns",
                        **stats},
                  manifest={"source": "Mohammadta/BEAM data/100K split",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"])})

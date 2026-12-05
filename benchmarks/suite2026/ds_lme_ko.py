"""LongMemEval-oracle-ko (machine-translated) -> ONE pooled Korean vault.

UNOFFICIAL pooled setting: the oracle split ships only each question's
evidence sessions, so every evidence session of every question is pooled into
one vault (Korean `content` only, `has_answer` dropped, neutral note names) and
each question is asked against the whole pool. Sessions about a generic "user"
from other questions act as near-duplicate distractors, so this is harder in
some ways and easier in others than LongMemEval-S; it is not comparable to
published LongMemEval numbers.

Sample: the LongMemEval-S sample ids (#1) present here.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from suite_common import (answer_sample, chat_note, norm_text, prepared_dir, read_manifest,
                          read_jsonl, save_prepared, stratified_sample, strata_counts)

NAME = "lme_ko"
SRC = "data/lme_ko/data/train.jsonl"
VAULT = "pooled"


def prepare(root: Path) -> None:
    rows = read_jsonl(root / SRC)
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    vault = pd / "vaults" / VAULT
    note_of: dict[str, str] = {}
    conflicts = 0
    first: dict[str, str] = {}
    for r in rows:
        dates = r.get("haystack_dates") or []
        for i, (sid, sess) in enumerate(zip(r["haystack_session_ids"], r["haystack_sessions"])):
            body = json.dumps([t.get("content") for t in sess], ensure_ascii=False)
            if sid in note_of:
                conflicts += first[sid] != body
                continue
            n = len(note_of) + 1
            ts = str(dates[i]) if i < len(dates) else ""
            date = ts[:10].replace("/", "-") if ts else None
            turns = [("나" if t.get("role") == "user" else "AI", t.get("content", ""), None)
                     for t in sess]
            rel, _ = chat_note(vault, f"Session {n:04d}.md", f"대화 {n:04d} ({ts})", date, turns)
            note_of[sid], first[sid] = rel, body
    items = []
    for r in rows:
        qid = str(r["question_id"])
        items.append({"id": qid, "vault": VAULT, "type": r["question_type"],
                      "query": r["question"], "question_date": r.get("question_date"),
                      "gold_notes": sorted({note_of[s] for s in r.get("answer_session_ids", [])
                                            if s in note_of}),
                      "gold_units": [], "answer": str(r.get("answer", "")),
                      "answer_en": str(r.get("answer_en", "")), "query_en": r.get("question_en"),
                      "abstain": qid.endswith("_abs")})
    pool = [q for q in items if not q["abstain"] and q["gold_notes"]]
    try:
        lme_ids = set(read_manifest("longmemeval")["retrieval_ids"])
    except FileNotFoundError:
        lme_ids = set()
    retr = [q for q in pool if q["id"] in lme_ids]
    how = "LongMemEval-S sample ids present in the Korean set"
    if len(retr) < 100:
        retr = stratified_sample(pool, lambda q: q["type"], 200)
        how = "200 stratified by question_type (LME ids not available)"
    absq = [q for q in items if q["abstain"]]
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    save_prepared(root, NAME, keep, {},
                  meta={"setting": "UNOFFICIAL pooled: all evidence sessions of all questions in "
                        "one Korean vault", "notes": len(note_of), "rows": len(rows),
                        "session_content_conflicts": conflicts, "sample": how,
                        "vault_layout": "Session NNNN.md, '# 대화 NNNN (date)', turns '**나|AI**: text'"},
                  manifest={"source": "NAMJOON/longmemeval-oracle-ko data/train.jsonl",
                            "setting": "unofficial pooled vault", "sample": how,
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"] + (
                                "_abs" if q["abstain"] else ""))})


def turn_units(root: Path) -> None:
    """Marker-free TURN units for the already-prepared pooled vault (sidecar:
    units_turn/pooled.json + units_turn/gold.json). Gold = the `has_answer`
    turns of each question's answer sessions, credited by text coverage only.
    Replays prepare()'s note numbering without writing any vault file, and
    checks every unit against the note on disk, so existing vaults and indexes
    stay valid."""
    rows = read_jsonl(root / SRC)
    pd = prepared_dir(root, NAME)
    vault = pd / "vaults" / VAULT
    note_of: dict[str, str] = {}
    for r in rows:  # same iteration order as prepare()
        for sid in r["haystack_session_ids"]:
            if sid not in note_of:
                note_of[sid] = f"Session {len(note_of) + 1:04d}.md"
    wanted = {q["id"] for q in read_jsonl(pd / "questions.jsonl")}
    units: dict[str, list[list[str]]] = {}
    seen: set[str] = set()
    gold: dict[str, list[str]] = {}
    texts: dict[str, str] = {}
    missing = 0
    for r in rows:
        qid = str(r["question_id"])
        if qid not in wanted:
            continue
        ans_sids = set(r.get("answer_session_ids", []))
        for sid, sess in zip(r["haystack_session_ids"], r["haystack_sessions"]):
            if sid not in ans_sids or sid not in note_of:
                continue
            rel = note_of[sid]
            if rel not in texts:
                texts[rel] = norm_text((vault / rel).read_text(encoding="utf-8"))
            for i, t in enumerate(sess):
                if not t.get("has_answer"):
                    continue
                spk = "나" if t.get("role") == "user" else "AI"
                utext = norm_text(f"**{spk}**: " + (t.get("content") or "").strip())
                if utext not in texts[rel]:
                    missing += 1  # translated content differs from the note: skip
                    continue
                uid = f"{rel[:-3]}#t{i}"
                if uid not in seen:
                    seen.add(uid)
                    units.setdefault(rel, []).append([uid, utext])
                gold.setdefault(qid, [])
                if uid not in gold[qid]:
                    gold[qid].append(uid)
    out = pd / "units_turn"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{VAULT}.json").write_text(json.dumps({"units": units}, ensure_ascii=False),
                                       encoding="utf-8")
    (out / "gold.json").write_text(json.dumps(gold, ensure_ascii=False, indent=0),
                                   encoding="utf-8")
    print(f"[{NAME}] turn units: {sum(len(v) for v in units.values())} units in "
          f"{len(units)} notes, gold for {len(gold)}/{len(wanted)} questions, "
          f"{missing} has_answer turns not found verbatim", flush=True)

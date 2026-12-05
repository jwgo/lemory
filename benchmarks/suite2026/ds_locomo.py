"""LoCoMo (locomo10) -> 10 vaults, one dated note per session, one marker per turn.

Retrieval: every question of categories 1-4 (1,540). Category 5
(adversarial) is kept only for the answer stage.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from suite_common import (answer_sample, chat_note, check_markers_unique, prepared_dir,
                          save_prepared, strata_counts)

NAME = "locomo"
SRC = "data/locomo/original/locomo10.json"
CATS = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop", 5: "adversarial"}
_DATE_RE = re.compile(r"(\d{1,2})\s+([A-Za-z]+),?\s+(\d{4})")
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]


def parse_date(raw: str) -> str | None:
    m = _DATE_RE.search(raw or "")
    if not m:
        return None
    day, mon, year = m.groups()
    for i, name in enumerate(_MONTHS):
        if name.startswith(mon.lower()[:3]):
            return f"{int(year):04d}-{i + 1:02d}-{int(day):02d}"
    return None


def _evidence(raw) -> list[str]:
    items = raw if isinstance(raw, list) else [raw]
    out: list[str] = []
    for x in items:
        for tok in re.split(r"[;,\s]+", str(x)):
            if re.fullmatch(r"D\d+:\d+", tok):
                out.append(tok)
    return out


def prepare(root: Path) -> None:
    data = json.loads((root / SRC).read_text(encoding="utf-8"))
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    questions: list[dict] = []
    units_by_vault: dict[str, dict] = {}
    dropped = 0
    for ci, conv in enumerate(data):
        vname = f"conv{ci}"
        vault = pd / "vaults" / vname
        c = conv["conversation"]
        skeys = sorted((k for k in c if re.fullmatch(r"session_\d+", k)),
                       key=lambda s: int(s.split("_")[1]))
        units: dict[str, list] = {}
        turn_note: dict[str, str] = {}
        for sk in skeys:
            n = int(sk.split("_")[1])
            raw_dt = c.get(f"{sk}_date_time", "")
            turns = []
            for t in c[sk]:
                text = t.get("text", "") or ""
                if t.get("blip_caption"):
                    text = f"{text} [shared a photo: {t['blip_caption']}]".strip()
                turns.append((t.get("speaker", "?"), text, t.get("dia_id")))
            rel, u = chat_note(vault, f"Session {n:02d}.md", f"Session {n:02d} ({raw_dt})",
                               parse_date(raw_dt), turns)
            units[rel] = u
            for uid, _ in u:
                turn_note[uid] = rel
        markers = check_markers_unique(turn_note)
        units_by_vault[vname] = {"units": units, "markers": markers}
        for qi, q in enumerate(conv["qa"]):
            cat = int(q.get("category", 0))
            ev = _evidence(q.get("evidence", []))
            ok = [e for e in ev if e in turn_note]
            dropped += len(ev) - len(ok)
            answer = q.get("answer", q.get("adversarial_answer", ""))
            questions.append({
                "id": f"{vname}-q{qi:03d}", "vault": vname, "type": CATS.get(cat, str(cat)),
                "query": q["question"], "question_date": None,
                "gold_units": ok, "gold_notes": sorted({turn_note[e] for e in ok}),
                "answer": str(answer), "abstain": cat == 5,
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
                  meta={"vault_layout": "one vault per conversation; one note per session "
                        "(Session NN.md, frontmatter date from session_N_date_time); turns "
                        "'**Speaker**: ^lm-dN-M text' blank-line separated; photo captions "
                        "appended as [shared a photo: ...]",
                        "evidence_ids_dropped_unknown": dropped},
                  manifest={"source": "CodyTonn/LoCoMo original/locomo10.json",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"])})

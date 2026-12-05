"""EngramaBench (2026-04, MIT) -> one vault per persona, one dated note per conversation.

Five personas, 20 conversations each (late 2025 to early 2026), every
conversation filed under one of the persona's 4-5 "spaces" (grants, lab,
personal, ...). The space becomes the note's folder, the way a person files
notes by topic. 150 questions in five families: single_space, cross_space,
temporal_cross_space, emergent_insight and adversarial (a fabricated premise:
the right answer is to say the notes do not hold it).

Only the messages reach the vault. The dataset's per-conversation `summary`,
`mentioned_entities`, `cross_space_refs` and `fact_count` are annotations and
are left out, as is the entity registry.

Gold: evidence_conversation_ids -> gold notes, evidence_message_ids -> gold
units. Questions carry no date; the reference day is the day after the
persona's last conversation.

The paper scores with its own rule-based scorer (composite). This suite grades
answers with its usual model grader against `expected_answer`, so its accuracy
is NOT the paper's composite and the two must not be put side by side.
"""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from suite_common import (chat_note, check_markers_unique, prepared_dir, save_prepared,
                          strata_counts)

NAME = "engrama"
SRC = "data/engrama/datasets/full_v1"
ABSTAIN_ANSWER = "The question rests on a premise that is not in the user's history."


def prepare(root: Path) -> None:
    build(root, NAME, SRC, ABSTAIN_ANSWER,
          "julianacunadc/engramabench datasets/full_v1 (MIT)")


def build(root: Path, name: str, src_rel: str, abstain_answer: str, source: str) -> None:
    """Shared by `engrama` and its Korean translation `engrama_ko` (same schema)."""
    src = root / src_rel
    convs = json.loads((src / "conversations.json").read_text(encoding="utf-8"))
    queries = json.loads((src / "queries.json").read_text(encoding="utf-8"))
    pd = prepared_dir(root, name)
    shutil.rmtree(pd / "vaults", ignore_errors=True)

    by_persona: dict[str, list[dict]] = defaultdict(list)
    for c in convs:
        by_persona[c["persona_id"]].append(c)
    note_of: dict[str, str] = {}      # conversation_id -> note path
    unit_note: dict[str, str] = {}    # message_id -> note path
    units_by_vault: dict[str, dict] = {}
    asked_on: dict[str, str] = {}
    for persona, cs in sorted(by_persona.items()):
        cs.sort(key=lambda c: (c["timestamp"], c["conversation_id"]))
        units: dict[str, list] = {}
        for n, c in enumerate(cs, 1):
            turns = [("User" if m.get("role") == "user" else "Assistant", m.get("content", ""),
                      str(m["message_id"])) for m in c["messages"]]
            rel, u = chat_note(pd / "vaults" / persona, f"{c['space_id']}/Session {n:02d}.md",
                               f"Session {n:02d} ({c['timestamp']})", c["timestamp"], turns)
            units[rel] = u
            note_of[c["conversation_id"]] = rel
            for uid, _ in u:
                unit_note[uid] = rel
        units_by_vault[persona] = {"units": units,
                                   "markers": check_markers_unique(
                                       uid for us in units.values() for uid, _ in us)}
        last = date.fromisoformat(max(c["timestamp"] for c in cs))
        asked_on[persona] = (last + timedelta(days=1)).strftime("%Y/%m/%d")

    questions: list[dict] = []
    missing = 0
    for q in queries:
        persona = q["persona_id"]
        abstain = bool(q.get("adversarial"))
        ev = [m for m in q.get("evidence_message_ids") or [] if m in unit_note]
        missing += len(q.get("evidence_message_ids") or []) - len(ev)
        gold_notes = sorted({note_of[c] for c in q.get("evidence_conversation_ids") or []
                             if c in note_of} | {unit_note[m] for m in ev})
        expected = q.get("expected_answer")
        if isinstance(expected, list):
            expected = "; ".join(str(x) for x in expected)
        questions.append({
            "id": q["query_id"], "vault": persona, "type": q["task_family"],
            "query": q["question"], "question_date": asked_on[persona],
            "gold_notes": gold_notes, "gold_units": sorted(set(ev)),
            # for a fabricated-premise question the grader sees the dataset's note on the trap
            "answer": (q.get("notes") or abstain_answer) if abstain else str(expected),
            "abstain": abstain, "answer_type": q.get("answer_type"),
            "spaces": q.get("required_spaces") or [],
            "retrieval": not abstain and bool(gold_notes), "answer_stage": True,
        })
    retr = [q for q in questions if q["retrieval"]]
    key = lambda q: q["type"]  # noqa: E731
    save_prepared(root, name, questions, units_by_vault,
                  meta={"vault_layout": "one vault per persona; one note per conversation at "
                        "<space>/Session NN.md (NN = order by date), frontmatter date = the "
                        "conversation's timestamp; turns '**User|Assistant**: ^lm-<message id> text'",
                        "left_out": "summary, mentioned_entities, cross_space_refs, fact_count, "
                        "entity registry (annotations, not conversation)",
                        "question_date": "day after the persona's last conversation",
                        "answer_stage": "all 150 (no sub-sample: the set is small)",
                        "missing_gold_units": missing},
                  manifest={"source": source,
                            "retrieval_ids": sorted(q["id"] for q in retr),
                            "answer_ids": sorted(q["id"] for q in questions),
                            "strata": strata_counts(retr, key),
                            "answer_strata": strata_counts(questions, key)})

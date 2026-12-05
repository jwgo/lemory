"""MEME (filler32k) -> one vault per episode, one dated note per session.

Questions: the 684 `after_questions` (asked after the last session; the
`before_questions` probe an earlier state and would need a truncated vault).
Only sessions up to position_after_session are written. Session ids
(`evidence_*` / `sharegpt_*`) are oracle labels and never reach the vault.

Per-question gold (derived; the dataset only lists episode-level
evidence_session_indices): evidence sessions whose gold_facts mention one of
the question's entities, plus sessions holding a change of an entity on its
cascade chain (cascade_source -> ... -> root). Episode-level recall is also kept.
latest_note = most recent gold session; superseded_notes = the other gold
sessions (scored for the knowledge-update types Tr/Del/Cas/Abs).
"""
from __future__ import annotations

import ast
import json
import random
import re
import shutil
from pathlib import Path

from suite_common import (SEED, answer_sample, chat_note, prepared_dir, save_prepared,
                          stratified_sample, strata_counts)

NAME = "meme"
SRC = "data/meme/meme_filler32k.json"
N_SAMPLE = 300
N_EPISODES = 22  # per domain
KU_TYPES = {"Tr", "Del", "Cas", "Abs"}


def _facts(s: dict) -> list[dict]:
    gf = s.get("gold_facts") or []
    if isinstance(gf, str):
        try:
            gf = ast.literal_eval(gf)
        except (ValueError, SyntaxError):
            gf = []
    return [f for f in gf if isinstance(f, dict)]


def _chain(ep: dict, ents: list[str]) -> set[str]:
    out: set[str] = set()
    for e in ents:
        cur, seen = e, set()
        while cur and cur not in seen:
            seen.add(cur)
            src = (ep.get("entities", {}).get(cur) or {}).get("cascade_source")
            if src:
                out.add(src)
            cur = src
    return out


def prepare(root: Path) -> None:
    data = json.loads((root / SRC).read_text(encoding="utf-8"))
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    items: list[dict] = []
    vault_eps: dict[str, dict] = {}
    for ep in data:
        vname = ep["episode_id"]
        aq = ep["after_questions"]
        last = int(aq["position_after_session"])
        vault_eps[vname] = ep
        notes = {i: f"Session {i + 1:02d}.md" for i in range(min(last + 1, len(ep["sessions"])))}
        facts = {i: _facts(ep["sessions"][i]) for i in notes}
        ev_idx = [i for i in ep["evidence_session_indices"] if i in notes]
        for qi, q in enumerate(aq["questions"]):
            ents = list(q.get("entity") or [])
            chain = _chain(ep, ents)
            target = [i for i in ev_idx if any(f.get("entity") in ents for f in facts[i])]
            changes = [i for i in ev_idx if any(
                f.get("entity") in chain and (f.get("type") in ("root_change", "update", "change")
                                             or "Change" in str(ep["sessions"][i].get("evidence_type")))
                for f in facts[i])]
            gold = sorted(set(target) | set(changes))
            rec = {"id": f"{vname}-a{qi:02d}", "vault": vname, "type": q["task_type"],
                   "domain": ep["domain"], "query": q["question"],
                   "question_date": aq.get("timestamp"),
                   "gold_notes": [notes[i] for i in gold], "gold_units": [],
                   "gold_notes_episode": [notes[i] for i in ev_idx],
                   "answer": str(q.get("gold_answer", q.get("expected_answer", ""))),
                   "entity_values": q.get("entity_values") or {}, "abstain": False}
            if q["task_type"] in KU_TYPES and len(gold) >= 2:
                rec["latest_note"] = notes[gold[-1]]
                rec["superseded_notes"] = [notes[i] for i in gold[:-1]]
            items.append(rec)
    key = lambda q: f"{q['type']}|{q['domain']}"  # noqa: E731
    # cluster sample: N_EPISODES per domain (every episode carries all six task
    # types), then stratified by type x domain down to N_SAMPLE. Halves the
    # vaults to embed versus spreading 300 questions over ~96 episodes.
    rng = random.Random(SEED)
    eps: set[str] = set()
    for dom in sorted({ep["domain"] for ep in data}):
        ids = sorted(ep["episode_id"] for ep in data if ep["domain"] == dom)
        eps |= set(rng.sample(ids, min(N_EPISODES, len(ids))))
    pool = [q for q in items if q["gold_notes"] and q["vault"] in eps]
    retr = stratified_sample(pool, key, N_SAMPLE)
    ans = answer_sample(retr, [], key=key, n=60, n_abs=0)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    for vname in sorted({q["vault"] for q in keep}):
        ep = vault_eps[vname]
        last = int(ep["after_questions"]["position_after_session"])
        for i, s in enumerate(ep["sessions"][: last + 1]):
            ts = str(s.get("timestamp", ""))
            m = re.match(r"(\d{4})/(\d{2})/(\d{2})", ts)
            date = f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None
            turns = [("User" if t.get("role") == "user" else "Assistant", t.get("content", ""), None)
                     for t in s.get("conversation", [])]
            chat_note(pd / "vaults" / vname, f"Session {i + 1:02d}.md",
                      f"Session {i + 1:02d} ({ts})", date, turns)
    save_prepared(root, NAME, keep, {},
                  meta={"vault_layout": "one vault per episode; one note per session up to the "
                        "after-questions position (Session NN.md, frontmatter date from the "
                        "session timestamp); turns '**User|Assistant**: text'",
                        "questions": "after_questions (684)",
                        "sample": f"cluster: {N_EPISODES} episodes per domain (seeded), then "
                        f"stratified type x domain to {N_SAMPLE}",
                        "episodes": sorted(eps),
                        "no_gold": sum(1 for q in items if not q["gold_notes"])},
                  manifest={"source": "meme-benchmark/MEME meme_filler32k.json",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "pool": strata_counts(pool, key), "strata": strata_counts(retr, key),
                            "answer_strata": strata_counts(ans, key)})

"""MemoryAgentBench (ai-hyz/MemoryAgentBench, MIT; arXiv 2507.05257) ->
judge-free subsets only:

  * Conflict_Resolution = FactConsolidation single-hop (sh) and multi-hop (mh)
    at 6k / 32k / 64k / 262k tokens: a numbered fact list in which later facts
    contradict earlier ones; the gold answer follows the LATER fact. sh and mh
    rows of one size share the identical context -> one vault per size
    (fc_6k ... fc_262k), one note per 50 consecutive facts ('Facts NNNNN-NNNNN'),
    fact numbers kept in the text (they are the only recency signal; no dates).
  * Accurate_Retrieval, RULER-QA only: ruler_qa1_197K (SQuAD-based) and
    ruler_qa2_421K (HotpotQA-based) -> one vault each, one note per
    'Document N' passage.
  Excluded: EventQA rows (queries are long multiple-choice prompts over novel
  text) and the five `longmemeval_s*` rows (the LongMemEval questions this
  suite already uses: would leak dev questions into a held-out set).

MAB gives NO evidence labels, so no gold notes/units are invented: retrieval is
scored with a labelled PROXY (score.py answer_hit@k = any gold answer alias,
normalised, appears in the top-k chunk texts; ctx_answer_hit for the 3,000-
token ask() context). The answer stage is MAB's own judge-free metric:
substring exact match of any alias after normalisation (judge kind
substring_any). Published (paper, long-context / RAG agents, answer accuracy):
FactConsolidation-SH best about 60% (GPT-4o agents), MH at most 7%; RULER-QA
see the paper's AR table. Read them as answer accuracy, not retrieval.

Split: the four FC contexts are nested (each larger fact list contains the
smaller; questions repeat across sizes) and the two RULER contexts share
passages, so MAB has exactly two independent document families: FactConsolidation
and RULER. The seeded group draw holds FC out (800 of 1,000 questions).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from suite_common import (answer_sample, prepared_dir, save_prepared, strata_counts, write_note)

NAME = "mab"
SRC = "data/mab/rows"
FACTS_PER_NOTE = 50
RULER = {"ruler_qa1_197K": "ruler_qa1", "ruler_qa2_421K": "ruler_qa2"}
_DOC = re.compile(r"(?m)^Document (\d+):\n")


def _fact_notes(vault: Path, context: str) -> int:
    lines = [ln for ln in context.splitlines() if re.match(r"^\d+\. ", ln)]
    for i in range(0, len(lines), FACTS_PER_NOTE):
        part = lines[i:i + FACTS_PER_NOTE]
        a, b = part[0].split(".", 1)[0], part[-1].split(".", 1)[0]
        write_note(vault, f"Facts {int(a):05d}-{int(b):05d}.md",
                   f"# Facts {a}-{b}\n\n" + "\n".join(part))
    return len(lines)


def _doc_notes(vault: Path, context: str) -> int:
    ms = list(_DOC.finditer(context))
    for k, m in enumerate(ms):
        body = context[m.end(): ms[k + 1].start() if k + 1 < len(ms) else len(context)].strip()
        write_note(vault, f"Document {int(m.group(1)):05d}.md", f"# Document {m.group(1)}\n\n{body}")
    return len(ms)


def prepare(root: Path) -> None:
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    rows = {}
    for p in sorted((Path(root) / SRC).glob("*.json")):
        r = json.loads(p.read_text(encoding="utf-8"))
        rows[r["metadata"]["source"]] = (p.name, r)
    items: list[dict] = []
    stats: dict = {"vaults": {}}
    built: dict[str, str] = {}
    for src, (fname, r) in sorted(rows.items()):
        if src.startswith("factconsolidation_"):
            _, hop, size = src.split("_")
            vname, family, qtype = f"fc_{size}", "factconsolidation", f"fc_{hop}"
        elif src in RULER:
            vname, family, qtype, size = RULER[src], "ruler", RULER[src], src.rsplit("_", 1)[-1]
        else:
            continue
        if vname in built:
            if built[vname] != r["context"]:
                raise SystemExit(f"{src}: context differs from the vault built for {vname}")
        else:
            vault = pd / "vaults" / vname
            n = _fact_notes(vault, r["context"]) if family == "factconsolidation" else _doc_notes(vault, r["context"])
            built[vname] = r["context"]
            stats["vaults"][vname] = {"units": n, "context_chars": len(r["context"]), "row_file": fname}
        ids = (r.get("metadata") or {}).get("qa_pair_ids") or []
        for i, (q, ans) in enumerate(zip(r["questions"], r["answers"])):
            aliases = sorted({str(x) for x in (ans if isinstance(ans, list) else [ans]) if str(x).strip()})
            items.append({"id": ids[i] if i < len(ids) else f"{src}_no{i}", "vault": vname,
                          "type": qtype, "size": size, "family": family,
                          "query": q, "question_date": None, "gold_notes": [], "gold_units": [],
                          "answer": aliases[0] if aliases else "", "answer_aliases": aliases,
                          "split_groups": [f"mab:{family}"], "abstain": False})
    key = lambda q: f"{q['type']}|{q['size']}"  # noqa: E731
    ans = answer_sample(items, [], key=key, n=60, n_abs=0)
    aset = {q["id"] for q in ans}
    for q in items:
        q["retrieval"], q["answer_stage"] = True, q["id"] in aset
    save_prepared(root, NAME, items, {},
                  meta={"vault_layout": "FactConsolidation: one vault per context size (fc_6k..fc_262k), "
                        f"one note per {FACTS_PER_NOTE} numbered facts ('Facts NNNNN-NNNNN.md'); RULER-QA: one "
                        "vault per row, one note per 'Document N' passage; no dates",
                        "retrieval_metric": "PROXY answer_hit@k (no evidence labels in MAB)",
                        **stats},
                  manifest={"source": "ai-hyz/MemoryAgentBench (MIT) Conflict_Resolution rows 0-7 + "
                            "Accurate_Retrieval ruler_qa1_197K / ruler_qa2_421K, via datasets-server JSON rows",
                            "licence": "MIT (dataset card); RULER-QA passages derive from SQuAD "
                                       "(CC BY-SA 4.0) and HotpotQA (CC BY-SA 4.0)",
                            "excluded": ["eventqa_* (multiple-choice prompts over novels)",
                                         "longmemeval_s* (same questions as the suite's LongMemEval)"],
                            "source_files": json.loads((Path(root) / "data/mab/SOURCE.json").read_text(
                                encoding="utf-8")).get("files") if (Path(root) / "data/mab/SOURCE.json").exists() else None,
                            "retrieval_ids": sorted(q["id"] for q in items), "answer_ids": sorted(aset),
                            "strata": strata_counts(items, key), "answer_strata": strata_counts(ans, key)})

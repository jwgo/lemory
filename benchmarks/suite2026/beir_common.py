"""BEIR/MTEB-format corpora (corpus + queries + qrels) -> one vault, ONE NOTE
PER CORPUS DOCUMENT, so MTEB's document-level NDCG@10 can be computed from
the engine's ranking (score.py: note_ndcg@10 on unique notes in rank order).

Like-for-like rules with the published MTEB numbers:
  * every corpus document is indexed (no pooling), every qrels query is asked;
  * the note body is exactly what MTEB embeds: "title text" when the corpus
    has a title (as `# title` + text), else the text alone;
  * note file names are neutral (d000123.md) so a file name never leaks the
    source PDF / article name that MTEB models do not see;
  * the run searches deep enough (meta search_k) for 10 DISTINCT documents.
Differences that remain (state them next to any published number): Lemory is a
hybrid system (BM25 + dense + graph, chunked notes), not an embedder; a
document is ranked by its best chunk.
"""
from __future__ import annotations

import json
import shutil
from collections import defaultdict
from pathlib import Path

from suite_common import prepared_dir, save_prepared, strata_counts, write_note

SEARCH_K_DOCS = 40  # chunk hits fetched per query; collapsed to >= 10 distinct notes


def prepare_beir(root: Path, name: str, corpus: list[dict], queries: dict[str, str],
                 qrels: dict[str, dict[str, float]], group_of_doc, type_of_query,
                 manifest_extra: dict, meta_extra: dict, vault: str = "corpus",
                 query_groups=lambda qid: []) -> None:
    pd = prepared_dir(root, name)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    note_of: dict[str, str] = {}
    note_unit: dict[str, str] = {}
    for i, d in enumerate(sorted(corpus, key=lambda d: str(d["_id"]))):
        title = (d.get("title") or "").strip()
        text = (d.get("text") or "").strip()
        body = (f"# {title}\n\n{text}" if title else text) or "(empty)"
        rel = write_note(pd / "vaults" / vault, f"d{i:06d}.md", body)
        note_of[str(d["_id"])] = rel
        note_unit[rel] = str(d["_id"])
    items = []
    missing = 0
    for qid, qtext in sorted(queries.items()):
        rel = {c: s for c, s in (qrels.get(qid) or {}).items() if s > 0}
        if not rel:
            continue
        gold = [c for c in rel if c in note_of]
        missing += len(rel) - len(gold)
        if not gold:
            continue
        items.append({"id": qid, "vault": vault, "type": type_of_query(qid, gold),
                      "query": qtext, "question_date": None,
                      "gold_notes": sorted({note_of[c] for c in gold}), "gold_units": sorted(gold),
                      "qrels": {c: rel[c] for c in gold},
                      "split_groups": sorted({str(group_of_doc(c)) for c in gold} | set(query_groups(qid))),
                      "answer": "", "abstain": False})
    retr = items  # every qrels query (published numbers use them all)
    # MTEB retrieval sets ship no gold answers: retrieval only (no answer stage)
    ans: list[dict] = []
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    for q in items:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    save_prepared(root, name, items, {vault: {"note_unit": note_unit}},
                  meta={"vault_layout": "one note per corpus document (d######.md, neutral name; "
                        "'# title' + text when the corpus has titles)",
                        "search_k": SEARCH_K_DOCS, "mteb_style": True,
                        "documents": len(note_of), "qrels_docs_missing": missing, **meta_extra},
                  manifest={"retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]), **manifest_extra})


def read_jsonl_any(p: Path) -> list[dict]:
    with open(p, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def qrels_from_rows(rows: list[dict]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    for r in rows:
        out[str(r["query-id"])][str(r["corpus-id"])] = float(r.get("score", 1))
    return out


def qrels_from_tsv(p: Path) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = defaultdict(dict)
    lines = p.read_text(encoding="utf-8").splitlines()
    for ln in lines[1:]:
        if not ln.strip():
            continue
        q, c, s = ln.split("\t")[:3]
        out[q][c] = float(s)
    return out


def source_info(root: Path, name: str) -> dict:
    p = Path(root) / "data" / name / "SOURCE.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

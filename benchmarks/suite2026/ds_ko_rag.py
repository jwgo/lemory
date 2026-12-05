"""Surromind/rag-qa-benchmark-ko -> one Korean vault, ONE NOTE PER CHUNK
(<article>/<article> NNN.md) so expected_chunk_ids map 1:1 to notes.
Sample 300 of 1,000 questions, stratified by source article."""
from __future__ import annotations

import shutil
from pathlib import Path

from suite_common import (answer_sample, prepared_dir, read_jsonl, save_prepared, slug,
                          stratified_sample, strata_counts, write_note)

NAME = "ko_rag"
VAULT = "wiki"
N_SAMPLE = 300


def prepare(root: Path) -> None:
    corpus = read_jsonl(root / "data/ko_rag/corpus.jsonl")
    qs = read_jsonl(root / "data/ko_rag/dataset.jsonl")
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    note_of: dict[str, str] = {}
    article_of: dict[str, str] = {}
    note_unit: dict[str, str] = {}
    for c in corpus:
        art = slug(str(c.get("source_file", "doc")).rsplit(".", 1)[0], 50)
        rel = f"{art}/{art} {int(c.get('chunk_index', 0)):03d}.md"
        rel = write_note(pd / "vaults" / VAULT, rel, c["chunk_text"], {"source": art})
        note_of[c["chunk_id"]], article_of[c["chunk_id"]], note_unit[rel] = rel, art, c["chunk_id"]
    items = []
    for i, q in enumerate(qs):
        gold = [x for x in q.get("expected_chunk_ids", []) if x in note_of]
        items.append({"id": f"q{i:04d}", "vault": VAULT,
                      "type": "multi-chunk" if len(gold) > 1 else "single-chunk",
                      "article": article_of[gold[0]] if gold else "",
                      "query": q["question"], "question_date": None,
                      "gold_notes": sorted({note_of[x] for x in gold}), "gold_units": gold,
                      "answer": str(q.get("answer", "")), "abstain": False})
    pool = [q for q in items if q["gold_notes"]]
    retr = stratified_sample(pool, lambda q: q["article"], N_SAMPLE, min_per=0)
    ans = answer_sample(retr, [], key=lambda q: q["type"], n=60, n_abs=0)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    save_prepared(root, NAME, keep, {VAULT: {"note_unit": note_unit}},
                  meta={"vault_layout": "one note per corpus chunk, folder per article",
                        "notes": len(note_of), "articles": len(set(article_of.values()))},
                  manifest={"source": "Surromind/rag-qa-benchmark-ko corpus.jsonl+dataset.jsonl",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "articles": len(set(q["article"] for q in retr))})

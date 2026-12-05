"""MTRAG-UN (IBM/mt-rag-benchmark mtragun-human; arXiv 2602.23184), IBM Cloud
domain only -> one vault 'cloud', ONE NOTE PER SOURCE DOCUMENT rebuilt from the
MTRAG cloud passage corpus exactly as ds_mtrag does.

Tasks: generation_tasks/reference.jsonl rows with Collection == ibmcloud (131:
81 answerable, 5 partial, 36 unanswerable, 9 underspecified); qrels:
retrieval_tasks/qrels/cloud.tsv (86 answerable/partial tasks). Query
conditions: lastturn (last user turn) and history (all user turns,
newline-joined); MTRAG-UN ships no gold rewrite. Unanswerable / underspecified
tasks have no qrels: answer stage only (abstain).
None of these conversations occur in MTRAG's cloud qrels (checked at
preparation: overlap is recorded in meta and must stay 0).

Corpus: POOLED like ds_mtrag (qrel documents + BM25 top-POOL_K per task and
condition). Numbers on a pooled single-domain corpus are NOT comparable to the
SemEval-2026 Task 8 leaderboard (full corpora, four public + two unreleased
enterprise domains, official nDCG@5). Banking/Telco are "coming soon" in the
repo README (fetched 2026-12-04).
"""
from __future__ import annotations

import io
import json
import zipfile
import shutil
from collections import defaultdict
from pathlib import Path

from ds_mtrag import _bm25_pool, _pid, _stratum
from suite_common import (answer_sample, norm_text, prepared_dir, read_jsonl, save_prepared,
                          slug, stratified_sample, strata_counts, write_note)

NAME = "mtrag_un"
BASE = "data/mtrag_un/mtragun-human"
CORPUS = "data/mtrag/corpora/passage_level/cloud.jsonl.zip"
POOL_K = 5


def merged_docs(zpath: Path) -> dict[str, tuple[str, str, str, list]]:
    """Same overlap merge as ds_mtrag.prepare (copied, not refactored, so the
    frozen MTRAG preparation stays untouched)."""
    with zipfile.ZipFile(zpath) as z, z.open(z.namelist()[0]) as fh:
        passages = [json.loads(line) for line in io.TextIOWrapper(fh, encoding="utf-8")]
    by_doc: dict[str, list] = defaultdict(list)
    for p in passages:
        doc, s, e = _pid(p["_id"])
        by_doc[doc].append((s, e, p))
    merged = {}
    for doc, ps in by_doc.items():
        ps.sort(key=lambda x: (x[0], x[1]))
        text, base = "", ps[0][0]
        for s, e, p in ps:
            t = p.get("text") or ""
            if t.startswith("\n"):
                t = t[1:]
            if not text:
                text = t
                continue
            est = len(text) - (s - base)
            k = next((k for k in sorted(range(est - 4, est + 5), key=lambda x: abs(x - est))
                      if 0 < k <= len(t) and text.endswith(t[:k])), None)
            if k is None and est > 0:
                head = t[:80]
                j = text.rfind(head, max(0, len(text) - est - 400))
                k = len(text) - j if j >= 0 and text.endswith(t[: len(text) - j]) else None
            text = text + "\n\n" + t if k is None else text + t[k:]
        url = ps[0][2].get("url", "")
        title = (ps[0][2].get("title") or "").strip() or next(
            (ln.strip() for ln in text.splitlines() if ln.strip()), doc)
        merged[doc] = (title, url, text, ps)
    return merged


def prepare(root: Path) -> None:
    root = Path(root)
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    rows = [r for r in read_jsonl(root / BASE / "generation_tasks/reference.jsonl")
            if r.get("Collection") == "ibmcloud"]
    qrels: dict[str, list[str]] = defaultdict(list)
    for ln in (root / BASE / "retrieval_tasks/qrels/cloud.tsv").read_text(encoding="utf-8").splitlines()[1:]:
        qid, cid, score = ln.split("\t")[:3]
        if float(score) > 0:
            qrels[qid].append(cid)
    old_convs = set()
    old_q = root / "data/mtrag/mtrag-human/retrieval_tasks/cloud/qrels/dev.tsv"
    if old_q.exists():
        old_convs = {ln.split("\t")[0].split("<::>")[0] for ln in old_q.read_text(encoding="utf-8").splitlines()[1:]}
    merged = merged_docs(root / CORPUS)
    tasks = []
    for r in rows:
        users = [t["text"] for t in r["input"] if t.get("speaker") == "user"]
        if not users:
            continue
        tasks.append((r, {"lastturn": users[-1], "history": "\n".join(users)}, users))
    gold_docs = {_pid(c)[0] for cs in qrels.values() for c in cs}
    keep_docs = gold_docs | _bm25_pool({d: v[0] + "\n" + v[2] for d, v in merged.items()},
                                       [q for _, qq, _ in tasks for q in qq.values()], POOL_K)
    units: dict[str, list] = {}
    doc_rel: dict[str, str] = {}
    for doc in sorted(keep_docs & set(merged)):
        title, url, text, ps = merged[doc]
        rel = write_note(pd / "vaults" / "cloud", f"{slug(title, 80)} ({doc}).md",
                         f"# {title[:120]}\n\n{text.strip()}", {"url": url, "doc_id": doc})
        units[rel] = [[p["_id"], norm_text(p.get("text") or "")] for _, _, p in ps]
        doc_rel[doc] = rel
    items = []
    for r, queries, users in tasks:
        tid = r["task_id"]
        ans_kind = (r.get("answerability") or ["?"])[0]
        gold = sorted(set(qrels.get(tid, [])))
        tgt = next((t.get("text", "") for t in r.get("targets") or [] if t.get("speaker") == "agent"), "")
        items.append({"id": f"un:{tid}", "vault": "cloud", "type": _stratum(int(r["turn"])),
                      "answerability": ans_kind, "turn": int(r["turn"]),
                      "query": queries["lastturn"], "queries": queries, "history": users[:-1],
                      "question_date": None, "gold_units": gold,
                      "gold_notes": sorted({doc_rel[_pid(c)[0]] for c in gold if _pid(c)[0] in doc_rel}),
                      "answer": tgt, "abstain": not gold,
                      "split_groups": [f"conv:{r['conversation_id']}"]})
    pool = [q for q in items if q["gold_units"]]
    absq = [q for q in items if q["abstain"]]
    ans = answer_sample(pool, absq, key=lambda q: q["type"], n=60, n_abs=12,
                        abs_key=lambda q: q["answerability"])
    rset, aset = {q["id"] for q in pool}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    convs = {q["split_groups"][0][5:] for q in items}
    meta = {"vault_layout": "as mtrag: one note per source document '<title> (<doc id>).md'",
            "corpus": f"pooled: {len(gold_docs)} qrel docs + BM25 top-{POOL_K} per task and condition "
                      "(lastturn/history)", "documents_indexed": len(doc_rel),
            "passages_indexed": sum(len(u) for u in units.values()),
            "tasks": len(items), "answerability": strata_counts(items, lambda q: q["answerability"]),
            "conversation_overlap_with_mtrag_cloud": len(convs & old_convs)}
    save_prepared(root, NAME, keep, {"cloud": {"units": units}}, meta=meta,
                  manifest={"source": "IBM/mt-rag-benchmark mtragun-human (README: dataset CC BY-SA 4.0 per "
                            "arXiv abs; repo Apache-2.0) + MTRAG cloud passage corpus",
                            "corpus": meta["corpus"], "retrieval_ids": sorted(rset),
                            "answer_ids": sorted(aset),
                            "strata": strata_counts(pool, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["answerability"])})

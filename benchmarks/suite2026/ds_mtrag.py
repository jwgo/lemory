"""MTRAG (human, retrieval tasks) -> one vault per domain, ONE NOTE PER SOURCE
DOCUMENT rebuilt from its overlapping passages (passage ids are
<doc>-<start>-<end> character offsets; overlaps are merged, not repeated).
Retrieved chunks map back to passage ids by text coverage (suite_common.UnitMap).

Query conditions per task: lastturn (the dataset's last user turn), history
(all user turns of the questions file, role tags stripped, newline-joined),
rewrite (the dataset's gold standalone rewrite).

Corpus: embedding all 8,578 cloud documents (~110M chars, ~80k chunks) with
the default e5-small on a shared 4-thread CPU measured ~7 chunks/s (~3-4 h per
engine), so by default the corpus is POOLED: every document holding a qrel
passage plus the top-POOL_K documents of a plain BM25 for each task query
under all three conditions (TREC-style pooling keeps the hard distractors).
Set SUITE_MTRAG_FULL_CORPUS=1 before prepare.py for the full corpus.
Numbers on the pooled corpus are NOT comparable to published MTRAG results.
"""
from __future__ import annotations

import io
import json
import re
import shutil
import zipfile
from collections import defaultdict
from pathlib import Path

from suite_common import (answer_sample, norm_text, prepared_dir, read_jsonl, save_prepared,
                          slug, stratified_sample, strata_counts, write_note)

NAME = "mtrag"
BASE = "data/mtrag"
DOMAINS = ["cloud"]  # govt only if cloud indexing took < 30 min (see report)


def _pid(pid: str) -> tuple[str, int, int]:
    doc, s, e = pid.rsplit("-", 2)
    return doc, int(s), int(e)


def _turns(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"\n?\|(?:user|agent|assistant)\|:\s*", text) if p.strip()]
    return parts


def _stratum(turn: int) -> str:
    return "turn 1" if turn == 1 else ("turn 2-3" if turn <= 3 else "turn 4+")


POOL_K = 5  # per task and query condition


def _bm25_pool(doc_text: dict[str, str], queries: list[str], k: int = POOL_K) -> set[str]:
    """TREC-style pooled corpus: the top-k documents of a plain BM25 (k1=1.2,
    b=0.75, lowercase \\w+ tokens) for every task query. Keeps the hardest
    distractors while making the corpus small enough to embed on a shared CPU."""
    import math
    tok = re.compile(r"\w+")
    ids = sorted(doc_text)
    tfs, lens, df = [], [], defaultdict(int)
    for d in ids:
        c: dict[str, int] = defaultdict(int)
        for w in tok.findall(doc_text[d].lower()):
            c[w] += 1
        tfs.append(c)
        lens.append(sum(c.values()))
        for w in c:
            df[w] += 1
    n, avg = len(ids), sum(lens) / max(len(lens), 1)
    post: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for i, c in enumerate(tfs):
        for w, f in c.items():
            post[w].append((i, f))
    out: set[str] = set()
    for q in queries:
        sc: dict[int, float] = defaultdict(float)
        for w in set(tok.findall(q.lower())):
            if w not in post:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            for i, f in post[w]:
                sc[i] += idf * f * 2.2 / (f + 1.2 * (0.25 + 0.75 * lens[i] / avg))
        for i, _ in sorted(sc.items(), key=lambda x: -x[1])[:k]:
            out.add(ids[i])
    return out


def prepare(root: Path, domains: list[str] | None = None) -> None:
    import os
    full = os.environ.get("SUITE_MTRAG_FULL_CORPUS") == "1"
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    items: list[dict] = []
    units_by_vault: dict[str, dict] = {}
    meta: dict = {"vault_layout": "one note per source document ('<title> (<doc id>).md', H1 = "
                  "title or first line), "
                  "passages merged by character offset", "domains": {}}
    for dom in domains or DOMAINS:
        zpath = root / BASE / "corpora/passage_level" / f"{dom}.jsonl.zip"
        with zipfile.ZipFile(zpath) as z, z.open(z.namelist()[0]) as fh:
            passages = [json.loads(line) for line in io.TextIOWrapper(fh, encoding="utf-8")]
        by_doc: dict[str, list] = defaultdict(list)
        for p in passages:
            doc, s, e = _pid(p["_id"])
            by_doc[doc].append((s, e, p))
        units: dict[str, list] = {}
        doc_rel: dict[str, str] = {}
        merged: dict[str, tuple[str, str, str, list]] = {}
        mism = 0
        for doc, ps in by_doc.items():
            ps.sort(key=lambda x: (x[0], x[1]))
            text, base = "", ps[0][0]
            for s, e, p in ps:
                t = p.get("text") or ""
                if t.startswith("\n"):  # every passage carries one synthetic leading newline
                    t = t[1:]
                if not text:
                    text = t
                    continue
                # offsets are approximate (text length is end-start+1); confirm the
                # overlap by string match near the offset estimate, else search for it
                est = len(text) - (s - base)
                k = next((k for k in sorted(range(est - 4, est + 5), key=lambda x: abs(x - est))
                          if 0 < k <= len(t) and text.endswith(t[:k])), None)
                if k is None and est > 0:
                    head = t[:80]
                    j = text.rfind(head, max(0, len(text) - est - 400))
                    k = len(text) - j if j >= 0 and text.endswith(t[: len(text) - j]) else None
                if k is None:
                    mism += est > 0  # overlap expected but not found: appended whole
                    text += "\n\n" + t
                else:
                    text += t[k:]
            url = ps[0][2].get("url", "")
            title = (ps[0][2].get("title") or "").strip() or next(
                (ln.strip() for ln in text.splitlines() if ln.strip()), doc)
            merged[doc] = (title, url, text, ps)
        tdir = root / BASE / "mtrag-human/retrieval_tasks" / dom
        files = {c: {r["_id"]: r["text"] for r in read_jsonl(tdir / f"{dom}_{f}.jsonl")}
                 for c, f in (("lastturn", "lastturn"), ("history", "questions"),
                              ("rewrite", "rewrite"))}
        qrels: dict[str, list[str]] = defaultdict(list)
        for ln in (tdir / "qrels" / "dev.tsv").read_text(encoding="utf-8").splitlines()[1:]:
            qid, cid, score = ln.split("\t")
            if float(score) > 0:
                qrels[qid].append(cid)
        gold_docs = {_pid(c)[0] for cs in qrels.values() for c in cs}
        if full:
            keep_docs = set(merged)
        else:
            qtexts = [" ".join(_turns(files[c].get(tid, ""))) for tid in files["lastturn"]
                      for c in files]
            keep_docs = gold_docs | _bm25_pool({d: v[0] + "\n" + v[2] for d, v in merged.items()},
                                               qtexts)
        for doc in sorted(keep_docs & set(merged)):
            title, url, text, ps = merged[doc]
            rel = write_note(pd / "vaults" / dom, f"{slug(title, 80)} ({doc}).md",
                             f"# {title[:120]}\n\n{text.strip()}", {"url": url, "doc_id": doc})
            units[rel] = [[p["_id"], norm_text(p.get("text") or "")] for _, _, p in ps]
            doc_rel[doc] = rel
        units_by_vault[dom] = {"units": units}
        meta["domains"][dom] = {"passages": len(passages), "documents": len(by_doc),
                                "overlap_merge_fallbacks": mism,
                                "corpus": "full" if full else
                                f"pooled: {len(gold_docs)} qrel docs + BM25 top-{POOL_K} per task "
                                "query (lastturn/history/rewrite)",
                                "documents_indexed": len(doc_rel),
                                "passages_indexed": sum(len(u) for u in units.values())}
        for tid, last in files["lastturn"].items():
            turn = int(tid.rsplit("<::>", 1)[1])
            queries = {"lastturn": " ".join(_turns(last)),
                       "history": "\n".join(_turns(files["history"].get(tid, last))),
                       "rewrite": " ".join(_turns(files["rewrite"].get(tid, last)))}
            hist = _turns(files["history"].get(tid, last))
            items.append({"id": f"{dom}:{tid}", "vault": dom, "type": _stratum(turn),
                          "turn": turn, "query": queries["lastturn"], "queries": queries,
                          "history": hist[:-1], "question_date": None,
                          "gold_units": sorted(set(qrels.get(tid, []))),
                          "gold_notes": sorted({doc_rel[_pid(c)[0]] for c in qrels.get(tid, [])
                                                if _pid(c)[0] in doc_rel}),
                          "answer": "", "abstain": not qrels.get(tid)})
    pool = [q for q in items if q["gold_units"]]
    retr = stratified_sample(pool, lambda q: q["type"], 300)
    absq = [q for q in items if q["abstain"]]
    ans = answer_sample(retr, absq, key=lambda q: q["type"], n=60, n_abs=6)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in items if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    meta["tasks"] = len(items)
    meta["tasks_without_qrels"] = len(absq)
    save_prepared(root, NAME, keep, units_by_vault, meta=meta,
                  manifest={"source": "IBM/mt-rag-benchmark (Apache-2.0) mtrag-human retrieval_tasks",
                            "domains": domains or DOMAINS,
                            "corpus": {d: m["corpus"] for d, m in meta["domains"].items()},
                            "corpus_doc_ids": {d: sorted(Path(r).stem.rsplit("(", 1)[-1].rstrip(")")
                                                         for r in units_by_vault[d]["units"])
                                               for d in units_by_vault},
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "pool": strata_counts(pool, lambda q: q["type"]),
                            "strata": strata_counts(retr, lambda q: q["type"]),
                            "answer_strata": strata_counts(ans, lambda q: q["type"])})

"""Shared retrieval runner for suite2026 (any engine version, same protocol).

    <venv>\\Scripts\\python.exe -I -X utf8 benchmarks/suite2026/run.py \\
        --dataset locomo --engine-label v0.3.0 --engine-src <checkout> \\
        --eval-dir <eval> [--out <dir>] [--limit N] [--arms lemory,bm25] [--oracle]

Per question and arm (and query condition, for MTRAG) one JSONL row with the
top-10 chunk hits (path, score, credited gold units, text) and latency.
Checkpointed per row: re-running resumes. Indexes live in
<eval>/idx/<engine-label>/<dataset>/<vault> so labels never share an index.
Only the stable public API is used: LemoryConfig, Engine, index(), search().
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import (SEARCH_K, UnitMap, asof_overrides, eval_dir_arg,  # noqa: E402
                          load_units, norm_path, prepared_dir, read_jsonl,
                          set_reference_time)

# context recall: what the engine's own ask() path puts in front of the
# answerer, cut at the SAME token budget for every engine (answers.py's cap)
CTX_TOKENS = 3000
CTX_ARM = "lemory"
_BLOCK_SPLIT = None


def split_blocks(ctx: str) -> list[tuple[int | None, str]]:
    """[(source number or None, raw block text)] in context order."""
    import re
    global _BLOCK_SPLIT
    if _BLOCK_SPLIT is None:
        _BLOCK_SPLIT = re.compile(r"\n(?=\[\d+\] )")
    out = []
    for b in _BLOCK_SPLIT.split(ctx.strip()):
        m = re.match(r"\[(\d+)\] ", b)
        out.append((int(m.group(1)) if m else None, b))
    return out


def capped_blocks(ctx: str, max_tokens: int = CTX_TOKENS) -> list[tuple[int | None, str, int]]:
    """Whole blocks in order while the marker-stripped token estimate fits;
    a first block that alone exceeds the budget is truncated (answers.cap_context)."""
    from answers import est_tokens
    from suite_common import MARK_RE
    out, used = [], 0
    for n, raw in split_blocks(ctx):
        t = est_tokens(MARK_RE.sub("", raw))
        if used + t > max_tokens:
            if not out:
                keep = int(len(raw) * max_tokens / max(t, 1))
                out.append((n, raw[:keep], max_tokens))
            break
        out.append((n, raw, t))
        used += t
    return out


def ask_context(eng, capture, question: str) -> tuple[str, list, str]:  # noqa: ANN001
    """(raw context, numbered sources, how) via the engine's own ask()."""
    import re
    n0 = len(capture.prompts)
    ans = eng.ask(question)
    sources = list(getattr(ans, "sources", []) or [])
    if len(capture.prompts) > n0:
        p = capture.prompts[-1]
        m = re.search(r"NOTES:\n(.*?)\n\nQUESTION:", p, re.S)
        if m:
            return m.group(1), sources, "captured ask() prompt"
    from answers import _fallback_context
    return _fallback_context(sources), sources, "ask() sources + build_context"


def context_record(umap: UnitMap, ctx: str, sources: list) -> dict:
    blocks = []
    for n, raw, t in capped_blocks(ctx):
        path = norm_path(sources[n - 1].path) if n and 0 < n <= len(sources) else None
        units = umap.credit(path, raw, markers=False) if path else umap.credit_anywhere(raw)
        blocks.append({"n": n, "path": path, "tokens": t, "units": units, "text": raw})
    return {"tokens": sum(b["tokens"] for b in blocks), "blocks": blocks}

ARMS: dict[str, dict[str, Any]] = {
    "lemory": dict(mode="hybrid", graph=True),     # the engine's headline configuration
    "nograph": dict(mode="hybrid", graph=False),
    "vector": dict(mode="vector", graph=False),
    "bm25": dict(mode="bm25", graph=False),
}
KEY_VARS = ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY")


def load_engine(engine_src: str | None, threads: int):
    """Import lemory from <engine_src>/src (asserted), keyless, ONNX capped."""
    for v in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        os.environ[v] = str(threads)
    for k in KEY_VARS:
        os.environ.pop(k, None)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    if Path(".env").exists():
        raise SystemExit("refusing to run with a .env in the working directory "
                         "(LemoryConfig would read it); cd elsewhere")
    if engine_src:
        sys.path.insert(0, str(Path(engine_src).resolve() / "src"))
    import lemory
    from lemory.config import LemoryConfig
    from lemory.engine import Engine

    if engine_src:
        want = (Path(engine_src).resolve() / "src").as_posix().lower()
        got = Path(lemory.__file__).resolve().as_posix().lower()
        if not got.startswith(want):
            raise SystemExit(f"lemory imported from {got}, expected under {want}")
    try:  # same cap the repo's LongMemEval runner uses: ONNX ignores OMP_NUM_THREADS
        from fastembed import TextEmbedding
        _orig = TextEmbedding.__init__

        def _capped(self, *a, **kw):  # noqa: ANN001
            kw.setdefault("threads", threads)
            _orig(self, *a, **kw)

        TextEmbedding.__init__ = _capped  # type: ignore[method-assign]
    except Exception:
        pass
    return lemory, LemoryConfig, Engine


def wire_shared_cache(eng, db: Path) -> None:
    """Per-question vaults (LongMemEval) re-embed the same sessions; route embed
    cache misses through one SQLite (as benchmarks/run_longmemeval_full.py does).
    Keys include the model name, so engines never share vectors."""
    import numpy as np

    store = eng.store
    if not (hasattr(store, "cache_get_many") and hasattr(store, "cache_put_many")):
        return
    conn = sqlite3.connect(db, timeout=60)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS ec(key TEXT PRIMARY KEY, vec BLOB)")
    conn.commit()
    og, op = store.cache_get_many, store.cache_put_many

    def get_many(keys):  # noqa: ANN001
        out = og(keys)
        missing = [k for k in keys if k not in out]
        for i in range(0, len(missing), 500):
            b = missing[i:i + 500]
            for key, vec in conn.execute(
                    f"SELECT key, vec FROM ec WHERE key IN ({','.join('?' * len(b))})", b):
                out[key] = np.frombuffer(vec, dtype=np.float32)
        return out

    def put_many(items):  # noqa: ANN001
        op(items)
        conn.executemany("INSERT OR REPLACE INTO ec(key, vec) VALUES(?,?)",
                         [(k, v.astype(np.float32).tobytes()) for k, v in items.items()])
        conn.commit()

    store.cache_get_many, store.cache_put_many = get_many, put_many


def _report(rep) -> dict:
    out = {}
    for k in ("added", "updated", "removed", "unchanged", "chunks", "embedded", "seconds"):
        v = getattr(rep, k, None)
        if isinstance(v, (int, float)):
            out[k] = v
    return out


def oracle_query(q: dict, umap: UnitMap, vault: Path) -> str:
    """Mapping self-test: query with the gold evidence's own text."""
    for rel, units in umap.units.items():
        for uid, text in units:
            if q["gold_units"] and uid == q["gold_units"][0]:
                return text[:400]
    rel = (q.get("gold_notes") or [None])[0]
    if rel and (vault / rel).exists():
        body = (vault / rel).read_text(encoding="utf-8")
        if body.startswith("---"):
            body = body.split("\n---", 1)[-1]
        return " ".join(body.split())[:400]
    for rel, uid in umap.note_unit.items():
        if q["gold_units"] and uid == q["gold_units"][0] and (vault / rel).exists():
            return " ".join((vault / rel).read_text(encoding="utf-8").split())[:400]
    return q["query"]


def main() -> None:
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    ap.add_argument("--dataset", required=True)
    ap.add_argument("--engine-label", required=True)
    ap.add_argument("--engine-src", default=None, help="checkout whose src/lemory to import")
    ap.add_argument("--out", default=None, help="default <eval>/results/<label>/<dataset>")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--ids", default=None, help="comma-separated question ids (spot checks)")
    ap.add_argument("--arms", default="lemory")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--subset", choices=["retrieval", "answer_stage"], default="retrieval")
    ap.add_argument("--oracle", action="store_true", help="query = gold evidence text")
    ap.add_argument("--keep-index", action="store_true",
                    help="keep per-question indexes (default: deleted for per-question vaults)")
    ap.add_argument("--cfg", default=None,
                    help="JSON LemoryConfig overrides for an A/B arm (e.g. ranking knobs)")
    ap.add_argument("--idx-label", default=None,
                    help="reuse the indexes of this label (ranking-only arms; default: own label)")
    ap.add_argument("--no-context", action="store_true",
                    help="skip the context-recall pass (ask() context at a fixed token budget)")
    ap.add_argument("--split", choices=["all", "dev", "heldout"], default="all",
                    help="question subset from <eval>/splits.json (default all)")
    ap.add_argument("--wallclock", action="store_true",
                    help="resolve relative dates against the wall clock (pre-RETRIEVAL-3 "
                         "behaviour) instead of each question's question_date")
    ap.add_argument("--no-asof", action="store_true",
                    help="pooled vaults: do not hide sessions dated after the question")
    a = ap.parse_args()

    root = Path(a.eval_dir)
    pd = prepared_dir(root, a.dataset)
    meta = json.loads((pd / "meta.json").read_text(encoding="utf-8"))
    per_q = bool(meta.get("per_question_vault"))
    # MTEB-style corpora need 10 DISTINCT documents: fetch deeper, same for every engine
    search_k = int(meta.get("search_k", SEARCH_K))
    out = Path(a.out) if a.out else root / "results" / a.engine_label / a.dataset
    if a.oracle:
        out = out.with_name(out.name + "-oracle")
    out.mkdir(parents=True, exist_ok=True)
    idx_root = root / "idx" / (a.idx_label or a.engine_label) / a.dataset
    overrides = json.loads(a.cfg) if a.cfg else {}
    arms = [x.strip() for x in a.arms.split(",") if x.strip()]

    lemory, LemoryConfig, Engine = load_engine(a.engine_src, a.threads)
    # the question date is "today" (relative dates, recency); pooled vaults
    # are replayed as of that date when the engine supports it
    use_qdate = not a.wallclock
    for key, val in asof_overrides(meta, LemoryConfig, use_qdate and not a.no_asof).items():
        overrides.setdefault(key, val)

    qs = [q for q in read_jsonl(pd / "questions.jsonl") if q.get(a.subset)]
    if a.split != "all":
        from splits import filter_split
        qs = filter_split(root, a.dataset, qs, a.split)
    qs.sort(key=lambda q: (q["vault"], q["id"]))
    if a.ids:
        want = set(a.ids.split(","))
        qs = [q for q in qs if q["id"] in want]
    if a.limit:
        qs = qs[: a.limit]
    rows_f = out / "rows.jsonl"
    done = {(r["id"], r["arm"], r["cond"]) for r in read_jsonl(rows_f)}
    ctx_f = out / "context.jsonl"
    do_ctx = not a.no_context and not a.oracle and CTX_ARM in arms
    ctx_done = {(r["id"], r["cond"]) for r in read_jsonl(ctx_f)} if do_ctx else set()
    # 4th MTRAG condition: the engine's own follow-up verb (zero-LLM carry-over
    # of the history, the path ask_stream uses). Engines without it (v0.3.0)
    # run the other conditions only.
    has_followup = hasattr(Engine, "followup_query")

    def conds(q: dict) -> list[str]:
        if a.oracle:
            return ["oracle"]
        if not q.get("queries"):
            return ["default"]
        cs = list(q["queries"])
        if has_followup and "lastturn" in q["queries"]:
            cs.append("followup")
        return cs

    def query_for(eng, q: dict, c: str) -> str:  # noqa: ANN001
        if c == "default":
            return q["query"]
        if c == "followup":
            hist = [{"role": "user", "content": h} for h in (q.get("history") or [])]
            return eng.followup_query(q["queries"]["lastturn"], hist)[0]
        return q["queries"][c]

    by_vault: dict[str, list[dict]] = defaultdict(list)
    for q in qs:
        by_vault[q["vault"]].append(q)

    meta_f = out / "run_meta.json"
    run_meta = {"dataset": a.dataset, "engine_label": a.engine_label,
                "lemory_file": lemory.__file__, "lemory_version": getattr(lemory, "__version__", None),
                "python": sys.version, "platform": platform.platform(), "threads": a.threads,
                "arms": {k: ARMS[k] for k in arms}, "search_k": search_k, "subset": a.subset,
                "split": a.split,
                "oracle": a.oracle, "n_questions": len(qs), "started": time.time(),
                "cfg_overrides": overrides, "idx_label": a.idx_label or a.engine_label,
                "reference_time": "wallclock" if a.wallclock else "question_date"}
    cfg_dumped = False
    t_all = time.time()
    n_new = 0
    for vi, (vname, group) in enumerate(sorted(by_vault.items())):
        todo = [(q, arm, c) for q in group for arm in arms for c in conds(q)
                if (q["id"], arm, c) not in done]
        ctx_todo = [(q, c) for q in group for c in conds(q)
                    if do_ctx and (q["id"], c) not in ctx_done]
        if not todo and not ctx_todo:
            continue
        t_idx = 0.0
        vault = pd / "vaults" / vname
        data_dir = idx_root / vname
        cfg = LemoryConfig(vault=vault, data_dir=data_dir, provider="local", **overrides)
        eng = Engine(cfg)
        if not cfg_dumped:
            try:
                run_meta["config"] = json.loads(cfg.model_dump_json())
            except Exception:
                pass
            meta_f.write_text(json.dumps(run_meta, indent=1, default=str), encoding="utf-8")
            cfg_dumped = True
        if per_q:
            idx_root.mkdir(parents=True, exist_ok=True)
            wire_shared_cache(eng, idx_root / "embed_shared.sqlite")
        try:
            t0 = time.perf_counter()
            rep = eng.index()
            t_idx = time.perf_counter() - t0
            with open(out / "index.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"vault": vname, "index_s": round(t_idx, 3),
                                     "report": _report(rep), "ts": time.time()}) + "\n")
            umap = load_units(pd, vname)
            with open(rows_f, "a", encoding="utf-8") as fh:
                for q, arm, c in todo:
                    set_reference_time(eng, q, use_qdate)
                    if a.oracle:
                        query = oracle_query(q, umap, vault)
                    else:
                        query = query_for(eng, q, c)
                    t1 = time.perf_counter()
                    hits = eng.search(query, k=search_k, **ARMS[arm])
                    lat = (time.perf_counter() - t1) * 1000
                    recs = []
                    for r, h in enumerate(hits):
                        path = norm_path(h.path)
                        recs.append({"r": r, "path": path, "score": round(float(h.score), 5),
                                     "chunk_id": getattr(h, "chunk_id", None),
                                     "heading": getattr(h, "heading", ""),
                                     "units": umap.credit(path, h.text),
                                     "text": (h.text or "")[:2500]})
                    fh.write(json.dumps({"id": q["id"], "arm": arm, "cond": c,
                                         "query": query, "latency_ms": round(lat, 2),
                                         "hits": recs}, ensure_ascii=False) + "\n")
                    fh.flush()
                    n_new += 1
            if ctx_todo:
                from answers import _CaptureLLM
                try:
                    capture = _CaptureLLM(eng.llm)
                except Exception:
                    capture = _CaptureLLM(None)
                eng._llm = capture
                with open(ctx_f, "a", encoding="utf-8") as fh:
                    for q, c in ctx_todo:
                        set_reference_time(eng, q, use_qdate)
                        query = query_for(eng, q, c)
                        t1 = time.perf_counter()
                        ctx, sources, how = ask_context(eng, capture, query)
                        lat = (time.perf_counter() - t1) * 1000
                        rec = context_record(umap, ctx, sources)
                        fh.write(json.dumps({"id": q["id"], "arm": CTX_ARM, "cond": c,
                                             "query": query, "how": how,
                                             "latency_ms": round(lat, 2), **rec},
                                            ensure_ascii=False) + "\n")
                        fh.flush()
        finally:
            eng.close()
            if per_q and not a.keep_index:
                shutil.rmtree(data_dir, ignore_errors=True)
        el = time.time() - t_all
        print(f"[{a.dataset}/{a.engine_label}] vault {vi + 1}/{len(by_vault)} {vname}: "
              f"index {t_idx:.1f}s, {len(todo)} queries, {len(ctx_todo)} contexts, "
              f"{n_new} rows new, {el / 60:.1f} min", flush=True)
    run_meta["finished"] = time.time()
    run_meta["rows_new"] = n_new
    meta_f.write_text(json.dumps(run_meta, indent=1, default=str), encoding="utf-8")
    print("RUN_DONE", a.dataset, a.engine_label, n_new, flush=True)


if __name__ == "__main__":
    main()

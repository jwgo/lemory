"""Same-harness A/B runner for retrieval-quality changes (keyless local stack).

Unlike run_retrieval.py / run_korquad.py this script never writes into
benchmarks/work/: index dirs and results go wherever --root points (default:
a `lemory-core-ab` folder in the system temp dir). Every arm is a config
override on the SAME harness, so one variable changes at a time.

    python benchmarks/core_ab.py law --tag base
    python benchmarks/core_ab.py korquad --tag morph --cfg '{"morph_leg": "on"}'
    python benchmarks/core_ab.py robust --tag base         # multihop variants

Benches: law, maple, multihop, kepano (title-hit, run_retrieval.py scoring),
korquad (400 human questions, seed 13, run_korquad.py scoring), robust
(multihop korean/typo/paraphrase/keyword variants, full-support@8).
Always provider="local" and no .env loading, so a stray API key can't turn
an arm non-keyless.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import DATA, answer_in_text, full_support_metrics, rank_metrics  # noqa: E402

from lemory.config import LemoryConfig  # noqa: E402
from lemory.engine import Engine  # noqa: E402

K = 8
KORQUAD_FILE = DATA / "korquad" / "KorQuAD_v1.0_dev.json"


def _korquad(root: Path, n: int, seed: int) -> tuple[Path, list[dict]]:
    vault = root / "korquad_vault"
    data = json.loads(KORQUAD_FILE.read_text(encoding="utf-8"))["data"]
    vault.mkdir(parents=True, exist_ok=True)
    questions = []
    for art in data:
        title = art["title"].replace("/", "-")
        body = "\n\n".join(p["context"] for p in art["paragraphs"])
        f = vault / f"{title}.md"
        if not f.exists() or f.read_text(encoding="utf-8") != body:
            f.write_text(body, encoding="utf-8")
        for p in art["paragraphs"]:
            for qa in p["qas"]:
                golds = sorted({a["text"] for a in qa["answers"]})
                questions.append({"q": qa["question"], "article": title, "answers": golds})
    rng = random.Random(seed)
    rng.shuffle(questions)
    return vault, questions[:n]


def load(bench: str, root: Path, n: int, seed: int):
    if bench == "korquad":
        return _korquad(root, n, seed)
    if bench == "robust":
        qs = json.loads((DATA / "multihop" / "questions.json").read_text(encoding="utf-8"))
        var = json.loads((DATA / "multihop" / "robust_queries.json").read_text(encoding="utf-8"))
        out = []
        for q in qs:
            for kind, text in {"original": q["q"], **var.get(q["q"], {})}.items():
                out.append({"q": text, "kind": kind, "gold_notes": q["gold_notes"],
                            "hops": q["hops"]})
        return DATA / "multihop" / "vault", out
    qs = json.loads((DATA / bench / "questions.json").read_text(encoding="utf-8"))
    return DATA / bench / "vault", qs


def is_hit(bench: str, q: dict, h) -> bool:
    if bench == "korquad":
        return h.title == q["article"] and answer_in_text(h.text, q["answers"])
    return h.title in q["gold_notes"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("bench")
    ap.add_argument("--tag", default="base")
    ap.add_argument("--cfg", default="{}", help="JSON config overrides")
    ap.add_argument("--root", default=str(Path(tempfile.gettempdir()) / "lemory-core-ab"))
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--systems", default="lemory")
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    root = Path(args.root)
    root.mkdir(parents=True, exist_ok=True)
    vault, questions = load(args.bench, root, args.n, args.seed)
    overrides = json.loads(args.cfg)
    cfg = LemoryConfig(vault=vault, data_dir=root / f"idx-{args.bench}-{args.tag}",
                       provider="local", **overrides)
    eng = Engine(cfg)
    t0 = time.time()
    rep = eng.index()
    index_s = time.time() - t0
    print(f"index: docs={eng.store.doc_count()} chunks={eng.store.chunk_count()} "
          f"embedded={rep.embedded} {index_s:.1f}s", flush=True)

    systems = {
        "lemory": dict(mode="hybrid", graph=True),
        "lemory-nograph": dict(mode="hybrid", graph=False),
        "fast": dict(mode="fast"),
        "vector": dict(mode="vector", graph=False),
        "bm25": dict(mode="bm25", graph=False),
    }
    # untimed warm pass: fills the query-embedding cache so latencies below
    # measure retrieval, not first-call model work
    for q in questions:
        eng.search(q["q"], k=K, mode="hybrid", graph=True)

    results: dict = {"bench": args.bench, "tag": args.tag, "cfg": overrides,
                     "n": len(questions), "index_seconds": round(index_s, 2),
                     "chunks": eng.store.chunk_count(), "systems": {}}
    for name in args.systems.split(","):
        kw = systems[name]
        flags, lat, support = [], [], []
        per_kind: dict[str, list[bool]] = {}
        for q in questions:
            t = time.perf_counter()
            hits = eng.search(q["q"], k=K, **kw)
            lat.append(time.perf_counter() - t)
            flags.append([is_hit(args.bench, q, h) for h in hits])
            if args.bench != "korquad":
                found = {h.title for h in hits if h.title in q["gold_notes"]}
                support.append((len(found), len(q["gold_notes"])))
                if args.bench == "robust":
                    per_kind.setdefault(q["kind"], []).append(
                        len(found) >= len(q["gold_notes"]))
        m = rank_metrics(flags)
        if support:
            m.update(full_support_metrics(support, "@8"))
        for kind, v in per_kind.items():
            m[f"fs@8_{kind}"] = sum(v) / len(v)
        lat.sort()
        m["p50_ms"] = lat[len(lat) // 2] * 1000
        m["p95_ms"] = lat[int(len(lat) * 0.95)] * 1000
        results["systems"][name] = {k: round(v, 4) for k, v in m.items()}
        print(f"{name:14s} " + " ".join(f"{k}={v:.4f}" for k, v in m.items()), flush=True)

    out = Path(args.out) if args.out else root / f"res-{args.bench}-{args.tag}.json"
    out.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    print("saved", out)
    eng.close()


if __name__ == "__main__":
    main()

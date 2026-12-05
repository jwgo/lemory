"""Provenance block (URL, revision, licence, file sizes and sha256) for the
datasets EVAL-2 added. The loaders merge it into their manifest; `patch`
adds it to manifests that were already written, without re-preparing
(re-preparing deletes vaults that running jobs may read).

    python -I -X utf8 benchmarks/suite2026/provenance.py patch --eval-dir <eval> [--dataset D]

Only metadata goes in the manifest: never data content.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import eval_dir_arg, read_manifest, write_manifest  # noqa: E402

# dataset -> (url, licence, data dir under <eval>/data, files to hash (relative, glob ok))
SOURCES: dict[str, tuple[str, str, str, list[str]]] = {
    "autorag": ("https://huggingface.co/datasets/mteb/AutoRAGRetrieval", "MIT", "autorag", ["*-test.jsonl"]),
    "ko_strategyqa": ("https://huggingface.co/datasets/taeminlee/Ko-StrategyQA",
                      "none tagged (translated from StrategyQA, MIT): local use only", "ko_strategyqa",
                      ["corpus.jsonl", "queries.jsonl", "qrels/dev.tsv"]),
    "mab": ("https://huggingface.co/datasets/ai-hyz/MemoryAgentBench",
            "MIT (card); RULER-QA passages from SQuAD / HotpotQA (CC BY-SA 4.0)", "mab", ["rows/*.json"]),
    "mtrag_un": ("https://github.com/IBM/mt-rag-benchmark/tree/main/mtragun-human",
                 "repo Apache-2.0; dataset CC BY-SA 4.0 (paper)", "mtrag_un",
                 ["mtragun-human/generation_tasks/reference.jsonl", "mtragun-human/retrieval_tasks/qrels/cloud.tsv"]),
    "lme_ko_fresh": ("https://huggingface.co/datasets/NAMJOON/longmemeval-oracle-ko", "MIT (HF tag)", "lme_ko",
                     ["data/train.jsonl"]),
    "engrama": ("https://github.com/julianacunadc/engramabench", "MIT", "engrama",
                ["datasets/full_v1/conversations.json", "datasets/full_v1/queries.json"]),
    # local Korean machine translation of engrama (Haiku); not distributed
    "engrama_ko": ("https://github.com/julianacunadc/engramabench", "MIT (source); local translation",
                   "engrama_ko", ["datasets/full_v1/conversations.json", "datasets/full_v1/queries.json"]),
    "longmemeval_fresh": ("https://huggingface.co/datasets/xiaowu0162/longmemeval-cleaned", "MIT", "longmemeval",
                          ["longmemeval_s_cleaned.json"]),
}
EXTRA_FILES = {"mtrag_un": ("mtrag", ["corpora/passage_level/cloud.jsonl.zip"])}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _revision(d: Path) -> str | None:
    src = d / "SOURCE.json"
    if src.exists():
        s = json.loads(src.read_text(encoding="utf-8"))
        if s.get("repo_sha_at_fetch"):
            return s["repo_sha_at_fetch"]
    for m in sorted((d / ".cache" / "huggingface" / "download").rglob("*.metadata")):
        first = m.read_text(encoding="utf-8").splitlines()[:1]
        if first and len(first[0].strip()) == 40:  # HF hub commit hash
            return first[0].strip()
    return None


def provenance(root: Path, name: str) -> dict:
    url, lic, sub, pats = SOURCES[name]
    files: dict[str, dict] = {}
    groups = [(sub, pats)] + ([EXTRA_FILES[name]] if name in EXTRA_FILES else [])
    for s, ps in groups:
        d = root / "data" / s
        for pat in ps:
            for p in sorted(d.glob(pat)):
                if p.is_file():
                    files[f"{s}/{p.relative_to(d).as_posix()}"] = {"bytes": p.stat().st_size, "sha256": _sha(p)}
    return {"url": url, "licence": lic, "revision": _revision(root / "data" / sub) or "unknown (raw main)",
            "source_files": files}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["patch", "show"])
    eval_dir_arg(ap)
    ap.add_argument("--dataset", default=None)
    a = ap.parse_args()
    root = Path(a.eval_dir)
    for name in ([a.dataset] if a.dataset else list(SOURCES)):
        prov = provenance(root, name)
        if a.cmd == "show":
            print(name, json.dumps(prov, indent=1))
            continue
        man = read_manifest(name)
        man.update({"provenance": prov})
        write_manifest(name, man)
        print(f"{name}: {prov['url']} rev {prov['revision']} files {len(prov['source_files'])}")


if __name__ == "__main__":
    main()

"""Fetch the suite2026 datasets into <eval>/data/<name>/ (one fresh dir each).

Only the exact files the suite uses are fetched. Nothing downloaded is ever
written into the repository (several datasets are CC BY-NC).

    python -I -X utf8 benchmarks/suite2026/download.py --eval-dir <dir> [names...]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import eval_dir_arg  # noqa: E402

HF_FILES: dict[str, list[tuple[str, str]]] = {
    "longmemeval": [("xiaowu0162/longmemeval-cleaned", "longmemeval_s_cleaned.json")],
    "locomo": [("CodyTonn/LoCoMo", "original/locomo10.json")],
    "meme": [("meme-benchmark/MEME", "meme_filler32k.json")],
    "lme_ko": [("NAMJOON/longmemeval-oracle-ko", "data/train.jsonl")],
    "ko_rag": [("Surromind/rag-qa-benchmark-ko", "corpus.jsonl"),
               ("Surromind/rag-qa-benchmark-ko", "dataset.jsonl"),
               ("Surromind/rag-qa-benchmark-ko", "README.md")],
    "autorag_card": [("mteb/AutoRAGRetrieval", "README.md")],
    # no licence tag on the repo; machine-translated StrategyQA: local use only
    "ko_strategyqa": [("taeminlee/Ko-StrategyQA", "README.md"), ("taeminlee/Ko-StrategyQA", "corpus.jsonl"),
                      ("taeminlee/Ko-StrategyQA", "queries.jsonl"), ("taeminlee/Ko-StrategyQA", "qrels/dev.tsv")],
}
HF_SNAPSHOTS: dict[str, tuple[str, list[str] | None]] = {
    "beam": ("Mohammadta/BEAM", ["data/100K-*", "README.md"]),
    "herb": ("Salesforce/HERB", None),
}
MTRAG_RAW = "https://raw.githubusercontent.com/IBM/mt-rag-benchmark/main/"
MTRAG_API = "https://api.github.com/repos/IBM/mt-rag-benchmark/contents/"
MTRAG_TASK_DIR = "mtrag-human/retrieval_tasks/{domain}"


def _get(url: str, dest: Path | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "eval-harness"})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    if dest is not None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return data


def fetch_mtrag(root: Path, domain: str) -> None:
    """corpora/passage_level/<domain>.jsonl.zip + the retrieval task files."""
    out = root / "data" / "mtrag"
    zname = f"corpora/passage_level/{domain}.jsonl.zip"
    if not (out / zname).exists():
        print("fetch", zname, flush=True)
        _get(MTRAG_RAW + zname, out / zname)
    tdir = MTRAG_TASK_DIR.format(domain=domain)
    listing = json.loads(_get(MTRAG_API + tdir))
    wanted = [e["path"] for e in listing if e["type"] == "file" and e["name"].endswith(
        ("_questions.jsonl", "_lastturn.jsonl", "_rewrite.jsonl"))]
    wanted.append(f"{tdir}/qrels/dev.tsv")
    for p in wanted:
        if not (out / p).exists():
            print("fetch", p, flush=True)
            _get(MTRAG_RAW + p, out / p)


def fetch_beam_rows(root: Path, split: str = "100K") -> None:
    """The BEAM parquet is fetched as briefed, but neither venv ships a parquet
    reader, so the identical rows are also pulled as JSON from Hugging Face's
    own datasets-server (one row per request; truncated cells are refused)."""
    out = root / "data" / "beam_rows"
    out.mkdir(parents=True, exist_ok=True)
    base = "https://datasets-server.huggingface.co/rows?dataset=Mohammadta/BEAM&config=default"
    first = json.loads(_get(f"{base}&split={split}&offset=0&length=1"))
    total = int(first["num_rows_total"])
    for i in range(total):
        dest = out / f"{split}-{i:03d}.json"
        if dest.exists():
            continue
        page = first if i == 0 else json.loads(_get(f"{base}&split={split}&offset={i}&length=1"))
        row = page["rows"][0]
        if row.get("truncated_cells"):
            raise SystemExit(f"row {i} truncated: {row['truncated_cells']}")
        dest.write_text(json.dumps(row["row"], ensure_ascii=False), encoding="utf-8")
        print("beam row", i, flush=True)


DS_SERVER = "https://datasets-server.huggingface.co/rows?dataset={repo}&config={config}&split={split}"
# datasets fetched as JSON rows through Hugging Face's datasets-server (the
# repos ship parquet only, which neither venv can read). The server serves the
# repo's current revision: the repo sha at fetch time and each file's sha256
# are written to data/<name>/SOURCE.json and copied into the manifest.
DS_ROWS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "autorag": ("mteb/AutoRAGRetrieval", [("corpus", "test"), ("queries", "test"), ("qrels", "test")]),
    "miracl_ko": ("mteb/MIRACLRetrievalHardNegatives",
                  [("ko-corpus", "dev"), ("ko-queries", "dev"), ("ko-qrels", "dev")]),
}
# MemoryAgentBench (ai-hyz/MemoryAgentBench, MIT): one JSON per row, as BEAM.
MAB_SPLITS = ("Conflict_Resolution", "Accurate_Retrieval")
MTRAG_UN_FILES = ["mtragun-human/README.md", "mtragun-human/generation_tasks/reference.jsonl",
                  "mtragun-human/retrieval_tasks/qrels/cloud.tsv"]


# EngramaBench (julianacunadc/engramabench, MIT): two JSON files at a pinned commit.
ENGRAMA_COMMIT = "146835cdcb7cb1519eddf09e9b07cd63448aca35"
ENGRAMA_RAW = "https://raw.githubusercontent.com/julianacunadc/engramabench/" + ENGRAMA_COMMIT + "/"
ENGRAMA_FILES = ["LICENSE", "datasets/full_v1/conversations.json", "datasets/full_v1/queries.json"]


def _sha256(p: Path) -> str:
    import hashlib
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _repo_sha(repo: str) -> str | None:
    try:
        from huggingface_hub import HfApi
        return HfApi().dataset_info(repo).sha
    except Exception:  # noqa: BLE001
        return None


def write_source(dest: Path, repo: str, files: list[Path], **extra) -> dict:
    src = {"repo": repo, "repo_sha_at_fetch": _repo_sha(repo) if "/" in repo and not repo.startswith("http") else None,
           "files": {p.relative_to(dest).as_posix(): {"bytes": p.stat().st_size, "sha256": _sha256(p)}
                     for p in files}, **extra}
    (dest / "SOURCE.json").write_text(json.dumps(src, indent=1), encoding="utf-8")
    return src


def fetch_ds_rows(root: Path, name: str) -> None:
    import urllib.parse
    repo, parts = DS_ROWS[name]
    dest = root / "data" / name
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    for config, split in parts:
        out = dest / f"{config}-{split}.jsonl"
        files.append(out)
        if out.exists():
            continue
        base = DS_SERVER.format(repo=urllib.parse.quote(repo, safe=""), config=config, split=split)
        rows, off, total = [], 0, None
        while total is None or off < total:
            page = json.loads(_get(f"{base}&offset={off}&length=100"))
            total = int(page["num_rows_total"])
            for r in page["rows"]:
                if r.get("truncated_cells"):
                    raise SystemExit(f"{name} {config} row {r.get('row_idx')} truncated")
                rows.append(r["row"])
            off += len(page["rows"])
            if not page["rows"]:
                break
        tmp = out.with_suffix(".part")
        tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        tmp.replace(out)
        print(f"{name}: {config}/{split} {len(rows)} rows", flush=True)
    write_source(dest, repo, files, via="datasets-server JSON rows")


def fetch_mab(root: Path) -> None:
    import urllib.parse
    repo = "ai-hyz/MemoryAgentBench"
    dest = root / "data" / "mab" / "rows"
    dest.mkdir(parents=True, exist_ok=True)
    files = []
    for split in MAB_SPLITS:
        base = DS_SERVER.format(repo=urllib.parse.quote(repo, safe=""), config="default", split=split)
        first = json.loads(_get(f"{base}&offset=0&length=1"))
        for i in range(int(first["num_rows_total"])):
            out = dest / f"{split}-{i:03d}.json"
            files.append(out)
            if out.exists():
                continue
            page = first if i == 0 else json.loads(_get(f"{base}&offset={i}&length=1"))
            row = page["rows"][0]
            if row.get("truncated_cells"):
                raise SystemExit(f"MAB {split} row {i} truncated: {row['truncated_cells']}")
            out.write_text(json.dumps(row["row"], ensure_ascii=False), encoding="utf-8")
            print("mab", split, i, flush=True)
    write_source(root / "data" / "mab", repo, files, via="datasets-server JSON rows")


def fetch_mtrag_un(root: Path) -> None:
    dest = root / "data" / "mtrag_un"
    files = []
    for p in MTRAG_UN_FILES:
        out = dest / p
        files.append(out)
        if not out.exists():
            print("fetch", p, flush=True)
            _get(MTRAG_RAW + p, out)
    write_source(dest, "IBM/mt-rag-benchmark@main (raw.githubusercontent.com)", files,
                 corpus="reuses data/mtrag/corpora/passage_level/cloud.jsonl.zip (fetch mtrag first)")


def fetch_engrama(root: Path) -> None:
    dest = root / "data" / "engrama"
    files = []
    for p in ENGRAMA_FILES:
        out = dest / p
        files.append(out)
        if not out.exists():
            print("fetch", p, flush=True)
            _get(ENGRAMA_RAW + p, out)
    src = write_source(dest, "julianacunadc/engramabench (raw.githubusercontent.com)", files)
    src["repo_sha_at_fetch"] = ENGRAMA_COMMIT
    (dest / "SOURCE.json").write_text(json.dumps(src, indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--mtrag-domain", action="append", default=None)
    a = ap.parse_args()
    root = Path(a.eval_dir)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    from huggingface_hub import hf_hub_download, snapshot_download

    names = a.names or [*HF_FILES, *HF_SNAPSHOTS, "mtrag"]
    for name in names:
        if name in DS_ROWS:
            fetch_ds_rows(root, name)
            continue
        if name == "mab":
            fetch_mab(root)
            continue
        if name == "mtrag_un":
            fetch_mtrag_un(root)
            continue
        if name == "engrama":
            fetch_engrama(root)
            continue
        if name.startswith("aihub_"):
            raise SystemExit(f"{name}: AI Hub data needs the owner (Korean-resident sign-up and "
                             f"approval); put the extracted files in <eval>/data/{name}/ by hand")
        dest = root / "data" / name
        dest.mkdir(parents=True, exist_ok=True)
        if name in HF_FILES:
            for repo, fn in HF_FILES[name]:
                print("hf", repo, fn, flush=True)
                hf_hub_download(repo, fn, repo_type="dataset", local_dir=dest)
            if name in ("ko_strategyqa", "autorag_card"):
                write_source(dest, HF_FILES[name][0][0], [dest / fn for _, fn in HF_FILES[name]])
        elif name in HF_SNAPSHOTS:
            repo, pats = HF_SNAPSHOTS[name]
            print("hf snapshot", repo, pats, flush=True)
            snapshot_download(repo, repo_type="dataset", allow_patterns=pats, local_dir=dest)
            if name == "beam":
                fetch_beam_rows(root)
        elif name == "mtrag":
            for dom in a.mtrag_domain or ["cloud"]:
                fetch_mtrag(root, dom)
        else:
            raise SystemExit(f"unknown dataset {name}")
    print("DOWNLOAD_DONE", flush=True)


if __name__ == "__main__":
    main()

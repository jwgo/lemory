"""Convert downloaded datasets into vaults + sampled question files.

    python -I -X utf8 benchmarks/suite2026/prepare.py --eval-dir <dir> [names...]
    python -I -X utf8 benchmarks/suite2026/prepare.py --eval-dir <dir> --committed-lme <label>
    python -I -X utf8 benchmarks/suite2026/prepare.py --eval-dir <dir> --turn-units lme_ko longmemeval

Writes <eval>/prepared/<name>/{vaults/,units/,questions.jsonl,meta.json} and the
id manifest benchmarks/suite2026/manifests/<name>.json. Engine-free.
"""
from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import eval_dir_arg  # noqa: E402

DATASETS = ["longmemeval", "locomo", "beam", "meme", "lme_ko", "mtrag", "herb", "ko_rag"]


def main() -> None:
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    ap.add_argument("names", nargs="*")
    ap.add_argument("--committed-lme", metavar="LABEL",
                    help="extract committed v0.3.0 LongMemEval rows for the sampled ids")
    ap.add_argument("--turn-units", action="store_true",
                    help="add the marker-free turn-unit sidecar (units_turn/) to already-"
                         "prepared note-level datasets (lme_ko, longmemeval); vaults untouched")
    a = ap.parse_args()
    root = Path(a.eval_dir)
    if a.committed_lme:
        mod = importlib.import_module("ds_longmemeval")
        s = mod.committed(root / "results" / a.committed_lme / "longmemeval")
        print(json.dumps({k: s[k] for k in ("overall", "missing_ids")}, indent=1))
        return
    for name in a.names or DATASETS:
        mod = importlib.import_module(f"ds_{name}")
        if a.turn_units:
            if hasattr(mod, "turn_units"):
                mod.turn_units(root)
            continue
        mod.prepare(root)


if __name__ == "__main__":
    main()

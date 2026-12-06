"""Dev / held-out split of every suite2026 dataset -> <eval>/splits.json.

    python -I -X utf8 benchmarks/suite2026/splits.py build --eval-dir <eval>
    python -I -X utf8 benchmarks/suite2026/splits.py check --eval-dir <eval>

DEV questions may be used by engine writers to tune; HELD-OUT questions are
run by the lead only, once per frozen engine. run.py / score.py / answers.py
take --split dev|heldout|all (default all) and read the id lists from
<eval>/splits.json; nothing here touches prepared vaults or indexes.

Split UNIT is a conversation / vault / source document, never a single
question inside one vault: questions that share a vault (conversation-style
datasets) or a gold document / source (single-corpus datasets, via the
question's `split_groups`) always land on the same side. New datasets hold
out at least half of their questions, groups drawn with seed 20261204.

Burned-as-dev lists (earlier phases tuned on them) are fixed below, as are
the decisions taken where the brief and the data disagreed (see SPLITS.md).
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import SEED, eval_dir_arg, prepared_dir, read_jsonl  # noqa: E402

SPLITS_FILE = "splits.json"
LME_DEV16 = ["1a8a66a6", "2788b940", "6d550036", "a1cc6108", "ba358f49", "e3038f8c",
             "gpt4_372c3eed", "gpt4_7fce9456", "1de5cff2", "3249768e", "3e321797", "41275add",
             "6613b389", "001be529", "07b6f563", "07741c44"]
HERB_DEV_PRODUCTS = ["ActionGenie", "AutoTuneForce"]
BEAM_DEV_VAULTS = [f"beam{i:02d}" for i in range(1, 6)]
# the personas the seeded draw put on engrama's dev side; the Korean translation
# must split the same way or a persona tuned on in one language leaks into the other
ENGRAMA_DEV_VAULTS = ["carlos", "priya"]


def _all(side: str):
    return lambda q: side


def _vault_in(dev_vaults: list[str]):
    return lambda q: "dev" if q["vault"] in dev_vaults else "heldout"


def _lme_rule(q: dict) -> str:
    # The brief held out the 104 LongMemEval ids outside LME_DEV16, but lme_ko
    # (burned as dev, all 120 + 6) was sampled with EXACTLY the LongMemEval
    # ids (ds_lme_ko: "LongMemEval-S sample ids present in the Korean set"):
    # every one of them was tuned on in translation. Strict: all dev. Clean
    # held-out LongMemEval questions live in `longmemeval_fresh`.
    return "dev"


# dataset -> (group function, fixed side function or None for a seeded draw, note)
FIXED: dict[str, tuple] = {
    "locomo": (lambda q: q["vault"], _all("dev"), "burned: all 1,535 (+ answer-stage) tuned on"),
    "beam": (lambda q: q["vault"], _vault_in(BEAM_DEV_VAULTS), "dev = beam01-05 (burned); held-out = beam06+"),
    "lme_ko": (lambda q: q["vault"], _all("dev"), "burned: all 120 (+6 abstention) tuned on"),
    "longmemeval": (lambda q: q["vault"], _lme_rule,
                    "ALL DEV: 16 ids tuned on directly, the other 110 tuned on in Korean "
                    "translation (lme_ko uses the same ids). Use longmemeval_fresh for held-out."),
    "herb": (lambda q: q["vault"], _vault_in(HERB_DEV_PRODUCTS),
             "split by product: dev = ActionGenie, AutoTuneForce (burned); held-out = the other six"),
    "ko_rag": (lambda q: q["vault"], _all("dev"), "burned: all 300 tuned on"),
    "engrama_ko": (lambda q: q["vault"], _vault_in(ENGRAMA_DEV_VAULTS),
                   "mirrors engrama's seeded draw: dev = carlos, priya; held-out = diane, kai, sam"),
    "meme": (lambda q: q["vault"], _all("heldout"), "never tuned on"),
    "mtrag": (lambda q: q["vault"], _all("heldout"), "never tuned on"),
    "longmemeval_fresh": (lambda q: q["vault"], _all("heldout"),
                          "fresh draw from LongMemEval-S ids never sampled before (disjoint from "
                          "longmemeval, lme_ko and lme_ko_fresh); held-out only"),
    "lme_ko_fresh": (lambda q: "pooled", _all("heldout"),
                     "fresh Korean draw: ids never sampled, gold sessions disjoint from every burned "
                     "lme_ko question's gold sessions; held-out only"),
}
# seeded group draw (>= half held out); group = shared key(s) in q["split_groups"]
# or the vault when absent
DRAWN = {"autorag", "ko_strategyqa", "mab", "mtrag_un", "aihub_71795", "engrama"}


def _groups(qs: list[dict]) -> dict[str, str]:
    """Union-find over each question's split_groups (or its vault): questions
    sharing any key end up in one group. Returns {qid: group id}."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    keys_of = {q["id"]: (q.get("split_groups") or [f"vault:{q['vault']}"]) for q in qs}
    for ks in keys_of.values():
        for k in ks[1:]:
            ra, rb = find(ks[0]), find(k)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)
    return {qid: find(ks[0]) for qid, ks in keys_of.items()}


def draw(qs: list[dict], seed: int = SEED) -> tuple[dict[str, str], dict[str, str]]:
    """Seeded group draw: shuffled groups go to held-out until it holds >= half
    of the questions; if that leaves dev empty, the smallest held-out group
    moves back to dev when held-out still keeps >= half."""
    gof = _groups(qs)
    size: dict[str, int] = defaultdict(int)
    for g in gof.values():
        size[g] += 1
    order = sorted(size)
    random.Random(seed).shuffle(order)
    total = len(qs)
    held: list[str] = []
    n = 0
    for g in order:
        if n * 2 >= total:
            break
        held.append(g)
        n += size[g]
    if len(held) == len(order) and len(order) > 1:
        small = min(held, key=lambda g: (size[g], g))
        if (n - size[small]) * 2 >= total:
            held.remove(small)
    side = {g: ("heldout" if g in held else "dev") for g in size}
    return gof, side


def build(root: Path) -> dict:
    out: dict = {"seed": SEED, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                 "rule": "unit = conversation / vault / source document; never single questions "
                         "inside one vault; new datasets hold out >= half (seeded group draw)",
                 "datasets": {}}
    for pd in sorted((Path(root) / "prepared").iterdir()):
        name = pd.name
        if not (pd / "questions.jsonl").exists() or (name not in FIXED and name not in DRAWN):
            continue
        qs = read_jsonl(pd / "questions.jsonl")
        if name in FIXED:
            gfun, sfun, note = FIXED[name]
            gof = {q["id"]: str(gfun(q)) for q in qs}
            side_q = {q["id"]: sfun(q) for q in qs}
            gside: dict[str, str] = {}
            for qid, g in gof.items():
                gside.setdefault(g, side_q[qid])
            how = "fixed"
        else:
            gof, gside = draw(qs)
            side_q = {qid: gside[g] for qid, g in gof.items()}
            note = "seeded group draw (seed %d), >= half held out" % SEED
            how = "drawn"
        rec = {"how": how, "note": note,
               "dev": sorted(q for q, s in side_q.items() if s == "dev"),
               "heldout": sorted(q for q, s in side_q.items() if s == "heldout"),
               "groups": dict(sorted(gside.items())), "group_of": dict(sorted(gof.items()))}
        if name == "longmemeval":
            rec["heldout_per_brief_compromised"] = sorted(q for q in side_q if q not in LME_DEV16)
        out["datasets"][name] = rec
    p = Path(root) / SPLITS_FILE
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    errs = check(root)
    for name, rec in out["datasets"].items():
        print(f"{name:18s} dev {len(rec['dev']):5d}  heldout {len(rec['heldout']):5d}  "
              f"groups {len(rec['groups'])}  ({rec['how']})")
    if errs:
        raise SystemExit("SPLIT CHECK FAILED:\n" + "\n".join(errs))
    print("split check OK ->", p)
    return out


def load(root: Path) -> dict:
    p = Path(root) / SPLITS_FILE
    if not p.exists():
        raise SystemExit(f"{p} missing: run splits.py build --eval-dir {root}")
    return json.loads(p.read_text(encoding="utf-8"))


def filter_split(root: Path, dataset: str, qs: list[dict], side: str) -> list[dict]:
    if side == "all":
        return qs
    rec = load(root)["datasets"].get(dataset)
    if rec is None:
        raise SystemExit(f"{dataset} has no entry in splits.json: run splits.py build")
    want = set(rec[side])
    unknown = [q["id"] for q in qs if q["id"] not in want and q["id"] not in set(rec["dev"]) | set(rec["heldout"])]
    if unknown:
        raise SystemExit(f"{dataset}: {len(unknown)} question(s) not in splits.json "
                         f"(e.g. {unknown[:3]}): re-run splits.py build")
    return [q for q in qs if q["id"] in want]


def check(root: Path) -> list[str]:
    """Self-check: sides disjoint, every prepared question on exactly one side,
    no group on both sides, burned lists on dev, >= half held out for drawn sets."""
    errs: list[str] = []
    data = load(root)["datasets"]
    for name, rec in data.items():
        dev, held = set(rec["dev"]), set(rec["heldout"])
        if dev & held:
            errs.append(f"{name}: {len(dev & held)} ids on both sides")
        qp = prepared_dir(root, name) / "questions.jsonl"
        ids = {q["id"] for q in read_jsonl(qp)} if qp.exists() else dev | held
        if ids != dev | held:
            errs.append(f"{name}: coverage mismatch ({len(ids - dev - held)} unsplit, "
                        f"{len((dev | held) - ids)} unknown)")
        side_of_group: dict[str, set] = defaultdict(set)
        for qid, g in rec["group_of"].items():
            side_of_group[g].add("dev" if qid in dev else "heldout")
        bad = [g for g, s in side_of_group.items() if len(s) > 1]
        if bad:
            errs.append(f"{name}: {len(bad)} group(s) straddle dev/heldout, e.g. {bad[:3]}")
        if rec["how"] == "drawn" and len(held) * 2 < len(ids):
            errs.append(f"{name}: held-out {len(held)} < half of {len(ids)}")
    lme = data.get("longmemeval")
    if lme and not set(LME_DEV16) <= set(lme["dev"]):
        errs.append("longmemeval: a burned dev id is not on dev")
    for name in ("locomo", "lme_ko", "ko_rag"):
        if name in data and data[name]["heldout"]:
            errs.append(f"{name}: burned dataset has held-out ids")
    if "herb" in data:
        for qid in data["herb"]["heldout"]:
            if qid.split("-")[0] in HERB_DEV_PRODUCTS:
                errs.append(f"herb: dev product question {qid} on held-out")
                break
    if "beam" in data:
        for qid in data["beam"]["heldout"]:
            if qid.split("-")[0] in BEAM_DEV_VAULTS:
                errs.append(f"beam: dev conversation question {qid} on held-out")
                break
    # cross-dataset: fresh draws must not reuse burned LongMemEval ids
    burned = set(data.get("longmemeval", {}).get("dev", [])) | set(data.get("lme_ko", {}).get("dev", []))
    for name in ("longmemeval_fresh", "lme_ko_fresh"):
        if name in data and burned & (set(data[name]["dev"]) | set(data[name]["heldout"])):
            errs.append(f"{name}: reuses burned LongMemEval ids")
    if "longmemeval_fresh" in data and "lme_ko_fresh" in data:
        a = set(data["longmemeval_fresh"]["heldout"]) | set(data["longmemeval_fresh"]["dev"])
        b = set(data["lme_ko_fresh"]["heldout"]) | set(data["lme_ko_fresh"]["dev"])
        if a & b:
            errs.append("longmemeval_fresh and lme_ko_fresh share ids")
    return errs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "check"])
    eval_dir_arg(ap)
    a = ap.parse_args()
    root = Path(a.eval_dir)
    if a.cmd == "build":
        build(root)
    else:
        errs = check(root)
        print("\n".join(errs) if errs else "split check OK")
        raise SystemExit(1 if errs else 0)


if __name__ == "__main__":
    main()

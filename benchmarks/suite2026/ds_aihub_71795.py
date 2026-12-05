"""AI Hub 71795 '국회 회의록 기반 지식 검색 데이터' (National Assembly minutes ->
question/answer pairs) -> one vault of meeting notes, questions asked against
the whole vault. NEEDS THE OWNER: Korean-resident sign-up, approval on
https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71795 ; local use only,
never commit the data or anything derived from it.

Drop the extracted label JSON files (any folder depth) into
<eval>/data/aihub_71795/  and run
    python -I -X utf8 benchmarks/suite2026/prepare.py --eval-dir <eval> aihub_71795
    python -I -X utf8 benchmarks/suite2026/ds_aihub_71795.py --eval-dir <eval> --inspect

SCHEMA (UNVERIFIED: read from the dataset page through a summariser, never
from a real file): one record per QA pair with filename, original (URL), id,
date, conference/meeting/committee names and numbers, agenda, law, QnA type,
context (the minutes passage), context summary, questioner*/answerer* fields,
question {tag, comment, keyword}, answer {tag, comment, keyword}. Keys are
looked up through ALIASES below (case/underscore/space-insensitive), and a
JSON file may hold one record, a list, or a dict with a list under
data/annotations/items. If a key cannot be resolved the loader stops and
prints the keys it saw; `--inspect` prints the first record's key tree.

Vault: one note per meeting (grouped by source filename, else original URL,
else meeting name + date), dated, holding the distinct context passages of
that meeting in file order (the source minutes are PDF/XLSX, which this suite
cannot parse; the label contexts are the minutes text the QA pairs cite).
Gold note = the meeting note. Gold unit = the context passage (credited by
text coverage). Split unit = meeting (splits.py draws >= half held out).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from suite_common import (answer_sample, eval_dir_arg, norm_text, prepared_dir, save_prepared,  # noqa: E402
                          slug, stratified_sample, strata_counts, write_note)

NAME = "aihub_71795"
PAGE = "https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71795"
N_SAMPLE = 300
ALIASES = {
    "filename": ["filename", "file_name", "source_file", "파일명"],
    "original": ["original", "url", "원문", "source_url"],
    "id": ["id", "qa_id", "qid"],
    "date": ["date", "meeting_date", "일자"],
    "meeting": ["meeting_name", "meetingname", "conference_name", "회의명"],
    "committee": ["committee_name", "committeename", "위원회"],
    "agenda": ["agenda", "안건"],
    "qtype": ["qna_type", "qnatype", "qa_type", "type"],
    "context": ["context", "본문", "passage"],
    "question": ["question", "질문"],
    "answer": ["answer", "답변"],
}


def _k(s: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(s)).lower()


def _get(rec: dict, field: str, required: bool = False):
    look = {_k(k): v for k, v in rec.items()}
    for a in ALIASES[field]:
        if _k(a) in look:
            return look[_k(a)]
    if required:
        raise SystemExit(f"{NAME}: no key for '{field}' (tried {ALIASES[field]}); record keys: "
                         f"{sorted(rec)}. Adjust ALIASES in ds_aihub_71795.py.")
    return None


def _text(v) -> str:
    """question/answer may be a string or {tag, comment, keyword}: take comment."""
    if isinstance(v, dict):
        for k in ("comment", "text", "content", "value"):
            if v.get(k):
                return str(v[k])
        return " ".join(str(x) for x in v.values() if isinstance(x, str))
    if isinstance(v, list):
        return " ".join(_text(x) for x in v)
    return "" if v is None else str(v)


def records(root: Path) -> list[dict]:
    base = Path(root) / "data" / NAME
    files = sorted(base.rglob("*.json")) if base.is_dir() else []
    if not files:
        raise SystemExit(
            f"{NAME}: no JSON files under {base}.\nThis dataset needs the owner: sign up and request "
            f"access at {PAGE} (Korean nationals only), download the label (라벨링) data, merge the "
            f"split archives (.zip.part*), and extract the JSON files into {base}\\ . Local use only.")
    out = []
    for p in files:
        try:
            d = json.loads(p.read_text(encoding="utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            print(f"skip {p.name}: {e}", flush=True)
            continue
        if isinstance(d, dict):
            for key in ("data", "annotations", "items", "documents"):
                if isinstance(d.get(key), list):
                    d = d[key]
                    break
        for r in (d if isinstance(d, list) else [d]):
            if isinstance(r, dict):
                r["_file"] = p.relative_to(base).as_posix()
                out.append(r)
    return out


def prepare(root: Path) -> None:
    recs = records(root)
    pd = prepared_dir(root, NAME)
    shutil.rmtree(pd / "vaults", ignore_errors=True)
    meetings: dict[str, dict] = {}
    items = []
    for i, r in enumerate(recs):
        ctx = _text(_get(r, "context", required=True)).strip()
        q = _text(_get(r, "question", required=True)).strip()
        a = _text(_get(r, "answer", required=True)).strip()
        mkey = str(_get(r, "filename") or _get(r, "original") or
                   f"{_get(r, 'meeting') or ''} {_get(r, 'date') or ''}".strip() or r["_file"])
        m = meetings.setdefault(mkey, {"contexts": [], "date": str(_get(r, "date") or "")[:10],
                                       "title": " ".join(str(x) for x in (_get(r, "committee"), _get(r, "meeting"))
                                                         if x) or mkey})
        if ctx and ctx not in m["contexts"]:
            m["contexts"].append(ctx)
        items.append({"id": str(_get(r, "id") or f"r{i:06d}"), "meeting": mkey, "ctx": ctx,
                      "type": str(_get(r, "qtype") or "?"), "query": q, "answer": a,
                      "agenda": _text(_get(r, "agenda"))[:200]})
    note_of, units = {}, {}
    for n, (mkey, m) in enumerate(sorted(meetings.items())):
        date = m["date"] if re.fullmatch(r"\d{4}-\d{2}-\d{2}", m["date"]) else None
        rel = write_note(pd / "vaults" / "minutes", f"{slug(m['title'], 60)} {n:05d}.md",
                         f"# {m['title']}\n\n" + "\n\n".join(m["contexts"]), {"date": date, "source": mkey})
        note_of[mkey] = rel
        units[rel] = [[f"{mkey}#c{j}", norm_text(c)] for j, c in enumerate(m["contexts"])]
    qs = []
    seen = set()
    for it in items:
        if it["id"] in seen or not it["query"]:
            continue
        seen.add(it["id"])
        m = meetings[it["meeting"]]
        j = m["contexts"].index(it["ctx"]) if it["ctx"] in m["contexts"] else None
        qs.append({"id": it["id"], "vault": "minutes", "type": it["type"], "query": it["query"],
                   "question_date": None, "gold_notes": [note_of[it["meeting"]]],
                   "gold_units": [f"{it['meeting']}#c{j}"] if j is not None else [], "answer": it["answer"],
                   "abstain": False, "split_groups": [f"meeting:{it['meeting']}"]})
    retr = stratified_sample(qs, lambda q: q["type"], N_SAMPLE)
    ans = answer_sample(retr, [], key=lambda q: q["type"], n=60, n_abs=0)
    rset, aset = {q["id"] for q in retr}, {q["id"] for q in ans}
    keep = [q for q in qs if q["id"] in rset | aset]
    for q in keep:
        q["retrieval"], q["answer_stage"] = q["id"] in rset, q["id"] in aset
    save_prepared(root, NAME, keep, {"minutes": {"units": units}},
                  meta={"vault_layout": "one note per meeting (label contexts in file order)",
                        "records": len(recs), "meetings": len(meetings), "schema": "unverified (see module doc)"},
                  manifest={"source": f"AI Hub 71795 ({PAGE}); owner-supplied files, local only",
                            "licence": "AI Hub terms: Korean nationals only, no redistribution",
                            "retrieval_ids": sorted(rset), "answer_ids": sorted(aset),
                            "strata": strata_counts(retr, lambda q: q["type"])})


def inspect(root: Path) -> None:
    recs = records(root)
    r = recs[0]

    def tree(v, ind=0):
        if isinstance(v, dict):
            for k, x in v.items():
                print("  " * ind + f"{k}: {type(x).__name__}")
                tree(x, ind + 1)
    print(f"{len(recs)} records; first from {r['_file']}")
    tree(r)
    for f in ALIASES:
        print(f"{f:10s} -> {_get(r, f) is not None}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    eval_dir_arg(ap)
    ap.add_argument("--inspect", action="store_true")
    a = ap.parse_args()
    inspect(Path(a.eval_dir)) if a.inspect else prepare(Path(a.eval_dir))

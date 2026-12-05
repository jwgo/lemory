"""Shared helpers for suite2026: paths, sampling, vault writing, records.

Engine-free on purpose: dataset modules import only this, so preparing data
never imports lemory. Only run.py / answers.py touch the engine.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable, Iterable

SEED = 20261204
SUITE_DIR = Path(__file__).resolve().parent
MANIFESTS = SUITE_DIR / "manifests"
KS = (5, 10)
SEARCH_K = 10

# Stable per-turn / per-message marker, written right after the speaker tag
# ("**Caroline**: ^lm-d1-3 text"). Namespaced so code/math in the data
# (x^2, regex ^abc) never parses as a marker; render_plain strips '_' '*'
# '`' '>' so ids use only [a-z0-9-].
MARK_PREFIX = "lm-"
MARK_RE = re.compile(r"(?<!\S)\^lm-([a-z0-9][a-z0-9-]{0,62})")
# a chunk credits a unit (turn / message / passage) when it carries the unit's
# marker, or shows at least half of the unit's text or >= COVER_CHARS of it
COVER_CHARS = 200
MIN_LINE = 20

_MD_LINK = re.compile(r"\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|([^\]]*))?\]\]")
_MD_URL = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")


def norm_text(s: str) -> str:
    """Engine-agnostic normaliser applied to both note text and chunk text
    (mirrors what render_plain drops, then folds case and whitespace)."""
    s = _MD_LINK.sub(lambda m: (m.group(2) or m.group(1)), s)
    s = _MD_URL.sub(r"\1", s)
    s = re.sub(r"(?m)^#{1,6}\s+", "", s)
    s = re.sub(r"[*_`>]", "", s)
    s = MARK_RE.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip().lower()


def eval_dir_arg(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--eval-dir", default=os.environ.get("LEMORY_EVAL_DIR"),
                    required=os.environ.get("LEMORY_EVAL_DIR") is None,
                    help="root for data/, prepared/, idx/, results/ (outside the repo)")


def prepared_dir(root: Path, name: str) -> Path:
    return Path(root) / "prepared" / name


def slug(s: str, n: int = 60) -> str:
    """Filesystem-safe note/vault name (keeps Hangul)."""
    s = re.sub(r"[\\/:*?\"<>|#^\[\]\n\r\t]+", " ", str(s)).strip()
    s = re.sub(r"\s+", " ", s)
    return (s[:n].rstrip(" .") or "untitled")


def marker(uid: str) -> str:
    """Marker id (without '^lm-') for a unit id."""
    m = re.sub(r"[^a-z0-9-]+", "-", str(uid).lower()).strip("-")
    return m[:62] or "x"


def mark(uid: str) -> str:
    return f"^{MARK_PREFIX}{marker(uid)}"


class UnitMap:
    """Per-vault map from retrieved chunks to gold units.

    data = {"note_unit": {rel: uid}, "units": {rel: [[uid, norm_text], ...]},
            "markers": {marker_id: uid}} as written by the dataset modules.
    """

    def __init__(self, data: dict | None):
        data = data or {}
        self.note_unit: dict[str, str] = data.get("note_unit", {})
        self.units: dict[str, list[list[str]]] = data.get("units", {})
        self.markers: dict[str, str] = data.get("markers", {})

    def credit(self, rel: str, chunk_text: str, markers: bool = True) -> list[str]:
        """markers=False credits by shown TEXT only (>= half of the unit or
        >= COVER_CHARS of it) · the context-recall metric uses that, so a
        neighbour's first line carrying its marker can't credit a whole turn."""
        rel = norm_path(rel)
        out: list[str] = []
        if rel in self.note_unit:
            out.append(self.note_unit[rel])
        if markers:
            for m in MARK_RE.finditer(chunk_text or ""):
                uid = self.markers.get(m.group(1))
                if uid is not None and uid not in out:
                    out.append(uid)
        cands = self.units.get(rel)
        if cands:
            # '…' is what context assembly puts around neighbour excerpts
            lines = [norm_text(x.strip().strip("…")) for x in (chunk_text or "").splitlines()]
            lines = [x for x in lines if len(x) >= MIN_LINE]
            if lines:
                for uid, utext in cands:
                    if uid in out:
                        continue
                    cov = sum(len(x) for x in lines if x in utext)
                    if cov and (cov >= COVER_CHARS or cov >= 0.5 * len(utext)):
                        out.append(uid)
        return out

    def credit_anywhere(self, text: str) -> list[str]:
        """Text-only credit against every note of the vault (context blocks
        that carry no source path)."""
        out: list[str] = []
        for rel in self.units:
            for u in self.credit(rel, text, markers=False):
                if u not in out and u != self.note_unit.get(rel):
                    out.append(u)
        return out


def load_units(pd: Path, vname: str) -> "UnitMap":
    """units/<vault>.json, overlaid with units_turn/<vault>.json when present
    (marker-free turn units added after preparation, e.g. LongMemEval-ko's
    has_answer turns · vault bytes and existing indexes stay valid)."""
    data: dict = {}
    for sub in ("units", "units_turn"):
        p = Path(pd) / sub / f"{vname}.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            for key in ("note_unit", "units", "markers"):
                if key in d:
                    data.setdefault(key, {})
                    for k, v in d[key].items():
                        if key == "units":
                            data[key].setdefault(k, []).extend(v)
                        else:
                            data[key][k] = v
    return UnitMap(data or None)


def turn_gold(pd: Path) -> dict[str, list[str]]:
    """{question id: gold turn uids} from the units_turn overlay (empty when absent)."""
    p = Path(pd) / "units_turn" / "gold.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def chat_note(vault: Path, rel: str, title: str, date: str | None,
              turns: list[tuple[str, str, str | None]],
              fm_extra: dict[str, Any] | None = None) -> tuple[str, list[list[str]]]:
    """One chat session in Lemory's own chat-import layout (frontmatter date,
    '# title', blank-line separated '**Speaker**: text' paragraphs). A turn with
    a uid gets its marker right after the speaker tag. Returns (rel, units)."""
    paras: list[str] = []
    units: list[list[str]] = []
    for spk, text, uid in turns:
        text = (text or "").strip()
        if not text:
            continue
        para = f"**{spk}**: " + (f"{mark(uid)} " if uid is not None else "") + text
        paras.append(para)
        if uid is not None:
            units.append([str(uid), norm_text(para)])
    fm = {"date": date} if date else {}
    fm.update(fm_extra or {})
    rel = write_note(vault, rel, f"# {title}\n\n" + "\n\n".join(paras), fm)
    return rel, units


def check_markers_unique(uids: Iterable[str]) -> dict[str, str]:
    m: dict[str, str] = {}
    for u in uids:
        k = marker(u)
        if k in m and m[k] != u:
            raise ValueError(f"marker collision: {u!r} vs {m[k]!r} -> {k}")
        m[k] = u
    return m


def write_note(vault: Path, rel: str, body: str, fm: dict[str, Any] | None = None) -> str:
    """Write one Markdown note; returns the POSIX vault-relative path."""
    p = vault / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ""
    if fm:
        lines = ["---"]
        for k, v in fm.items():
            if v is None or v == "":
                continue
            if isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                lines.append(f"{k}: {v}")  # bare YAML date, as Obsidian writes it
            else:
                lines.append(f"{k}: {json.dumps(v, ensure_ascii=False)}")
        lines.append("---")
        head = "\n".join(lines) + "\n"
    p.write_text(head + body.rstrip() + "\n", encoding="utf-8", newline="\n")
    return Path(rel).as_posix()


def question_ts(q: dict) -> float | None:
    """A question's own date ('2023/05/28 (Sun) 06:47', LongMemEval style) as
    local epoch seconds, or None when the dataset carries none."""
    import re
    from datetime import datetime
    raw = q.get("question_date")
    if not raw:
        return None
    m = re.match(r"\s*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:\s*\(\w+\))?"
                 r"(?:[ T]+(\d{1,2}):(\d{2}))?", str(raw))
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return datetime(y, mo, d, int(m.group(4) or 0), int(m.group(5) or 0)).timestamp()
    except ValueError:
        return None


def set_reference_time(eng, q: dict | None, enabled: bool = True) -> None:  # noqa: ANN001
    """Harness fidelity: "today" is the moment the question was asked. Sets
    the engine's reference-time hook (`engine.now`, read by every engine
    version through getattr) to the question's date; clears it for questions
    without one, or when disabled (wall clock)."""
    ts = question_ts(q) if (enabled and q) else None
    if ts is None:
        eng.__dict__.pop("now", None)
    else:
        eng.now = (lambda t=ts: t)


def asof_overrides(meta: dict, config_cls, enabled: bool = True) -> dict:  # noqa: ANN001
    """Pooled vaults hold other questions' LATER sessions: replay them as of
    the question date (cfg.asof_cutoff) when the engine has the switch."""
    pooled = "pooled" in str(meta.get("setting", "")).lower()
    fields = getattr(config_cls, "model_fields", {}) or {}
    if enabled and pooled and "asof_cutoff" in fields:
        return {"asof_cutoff": True}
    return {}


def norm_path(p: str) -> str:
    """v0.3.0 on Windows stores backslash paths; compare in POSIX form."""
    return str(p).replace("\\", "/")


def stratified_sample(items: list[dict], key: Callable[[dict], str], n: int,
                      seed: int = SEED, min_per: int = 2) -> list[dict]:
    """Proportional allocation per stratum (>= min_per when available), fixed
    seed, deterministic order. Returns at most n items (all if n >= len)."""
    if n >= len(items):
        return list(items)
    rng = random.Random(seed)
    groups: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        groups[key(it)].append(it)
    total = len(items)
    alloc = {g: min(len(v), max(min_per, round(n * len(v) / total)))
             for g, v in groups.items()}
    # trim / top up to exactly n, largest strata first
    order = sorted(groups, key=lambda g: (-len(groups[g]), g))
    while sum(alloc.values()) > n:
        for g in order:
            if sum(alloc.values()) <= n:
                break
            if alloc[g] > min_per:
                alloc[g] -= 1
    while sum(alloc.values()) < n:
        grew = False
        for g in order:
            if sum(alloc.values()) >= n:
                break
            if alloc[g] < len(groups[g]):
                alloc[g] += 1
                grew = True
        if not grew:
            break
    out: list[dict] = []
    for g in sorted(groups):
        pool = sorted(groups[g], key=lambda it: str(it["id"]))
        rng.shuffle(pool)
        out.extend(pool[: alloc[g]])
    out.sort(key=lambda it: str(it["id"]))
    return out


def answer_sample(retrieval: list[dict], abstain: list[dict], key: Callable[[dict], str],
                  n: int = 60, n_abs: int = 6, abs_key: Callable[[dict], str] | None = None
                  ) -> list[dict]:
    """Fixed answer-stage sub-sample: (n - n_abs) stratified from the retrieval
    sample plus n_abs abstention / unanswerable items (which retrieval scoring
    excludes by construction)."""
    n_abs = min(n_abs, len(abstain))
    a = stratified_sample(retrieval, key, n - n_abs, seed=SEED + 1, min_per=1)
    b = stratified_sample(abstain, abs_key or key, n_abs, seed=SEED + 2, min_per=0) if n_abs else []
    return a + b


def save_prepared(root: Path, name: str, questions: list[dict],
                  units_by_vault: dict[str, dict], meta: dict, manifest: dict) -> None:
    """questions: every item in the retrieval or answer sample, each with
    id, vault, type, query, gold_notes, gold_units, answer, abstain,
    retrieval (bool), answer_stage (bool)."""
    pd = prepared_dir(root, name)
    write_jsonl(pd / "questions.jsonl", questions)
    for v, data in units_by_vault.items():
        p = pd / "units" / f"{v}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (pd / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    manifest = {"dataset": name, "seed": SEED, **manifest}
    from provenance import SOURCES, provenance  # URL / revision / licence / sha256 for EVAL-2 sets
    if name in SOURCES:
        manifest["provenance"] = provenance(root, name)
    write_manifest(name, manifest)
    nr = sum(1 for q in questions if q.get("retrieval"))
    na = sum(1 for q in questions if q.get("answer_stage"))
    print(f"[{name}] prepared: {nr} retrieval, {na} answer-stage questions, "
          f"{len(units_by_vault)} vaults -> {pd}", flush=True)


def write_manifest(name: str, payload: dict) -> Path:
    MANIFESTS.mkdir(parents=True, exist_ok=True)
    p = MANIFESTS / f"{name}.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def read_manifest(name: str) -> dict:
    return json.loads((MANIFESTS / f"{name}.json").read_text(encoding="utf-8"))


def write_jsonl(path: Path, rows: Iterable[dict]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    return n


def read_jsonl(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    with open(path, encoding="utf-8") as fh:
        return [json.loads(x) for x in fh if x.strip()]


def strata_counts(items: list[dict], key: Callable[[dict], str]) -> dict[str, int]:
    c: dict[str, int] = defaultdict(int)
    for it in items:
        c[key(it)] += 1
    return dict(sorted(c.items()))

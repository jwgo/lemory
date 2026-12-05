"""Write path: let AI clients persist memories INTO the vault as Markdown.

This is the 2026 table-stakes feature of every memory product (mem0 `add()`,
basic-memory `write_note`, supermemory ingest): a conversation shouldn't be
read-only. Lemory's twist is that a "memory" is not a row in a proprietary
store · it is a plain Markdown note in the user's own vault, immediately
visible in Obsidian, versionable, and indexed by the same pipeline as
everything else. No lock-in, full provenance.

Safety rules:
  * writes never leave the vault root (path traversal is rejected)
  * `save_memory` never overwrites · name collisions get a numeric suffix
  * `append_to_note` only appends; it cannot rewrite existing content
"""

from __future__ import annotations
from ..textio import read_text_any

import json
import logging
import re
import time
from datetime import datetime
from pathlib import Path

_SLUG_BAD = re.compile(r'[\\/:*?"<>|#^\[\]]+')

log = logging.getLogger("lemory.memory")


def _git_checkpoint(engine, rel: str, client: str, action: str) -> None:
    """Opt-in (cfg.git_autocommit): commit an AI write to the vault's git
    history so every machine edit is a reviewable, revertable commit ·
    complementing the dashboard's move-to-trash undo with real diffs
    (Tolaria-style git-first vaults, absorbed; see docs/COMPETITIVE.md).

    Strictly best-effort: not a git repo → silently skip; any git failure is
    logged and never blocks the write itself."""
    if not getattr(engine.cfg, "git_autocommit", False):
        return
    vault = engine.cfg.resolved_vault()
    if not (vault / ".git").exists():
        return
    import subprocess

    try:
        subprocess.run(["git", "add", "--", rel], cwd=vault, capture_output=True,
                       timeout=15, check=True)
        msg = f"lemory: {action} by {client or 'ai'} · {rel}"
        r = subprocess.run(["git", "commit", "-m", msg, "--", rel], cwd=vault,
                           capture_output=True, timeout=15)
        # "nothing to commit" (unchanged content) is fine — only log real errors
        if r.returncode not in (0, 1):
            log.warning("git autocommit failed for %s: %s", rel,
                        r.stderr.decode("utf-8", "ignore")[:200])
    except Exception as e:
        log.warning("git autocommit skipped for %s: %s", rel, e)



def _slug(text: str, fallback: str) -> str:
    s = _SLUG_BAD.sub(" ", text).strip()
    s = re.sub(r"\s+", " ", s)[:80].strip()
    return s or fallback


def _safe_target(vault: Path, rel: str) -> Path:
    # is_relative_to compares path components, so it holds on Windows (where a
    # hard-coded "/" prefix test rejected every path) and can't be fooled by a
    # sibling directory that merely shares the vault's name as a prefix.
    root = vault.resolve()
    target = (root / rel).resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"path escapes the vault: {rel}")
    return target


def _yaml_dq(s: str) -> str:
    """Escape a string for a double-quoted YAML scalar (backslash then quote),
    so a note title containing a quote can't break the frontmatter we write."""
    return s.replace("\\", "\\\\").replace('"', '\\"')


class SavedMemory(str):
    """The vault-relative path of the saved note (a plain str for every
    existing caller), carrying the consolidation result as `.related`.

    `.related` is set on every instance save_memory returns; the annotation
    is deliberately not a class-level ``= []`` (that mutable default would be
    shared across instances). Callers read it defensively via
    ``getattr(path, "related", [])``."""

    related: list[dict]


# frontmatter keys the writer owns — `meta` may not forge them (a spoofed
# `lemory_generated` or `lemory_pending` would subvert the trash guard and the
# approval gate)
_RESERVED_FM = frozenset(
    {"date", "source", "lemory", "lemory_generated", "lemory_pending", "tags",
     "related", "possible_duplicate_of", "client"}
)

_TOKEN_RE = re.compile(r"[a-z0-9가-힣]+")


def _token_overlap(a: str, b: str) -> float:
    """Jaccard over content tokens · the lexical confirmation for dedup."""
    ta = {t for t in _TOKEN_RE.findall(a.lower()) if len(t) > 1}
    tb = {t for t in _TOKEN_RE.findall(b.lower()) if len(t) > 1}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def find_related_memories(engine, content: str, exclude_rel: str = "",
                          k: int = 3) -> list[dict]:
    """The consolidation half of a second brain: what does the vault ALREADY
    know that this new memory relates to · or repeats?

    mem0/Zep resolve this with an LLM pass that rewrites or deletes old
    facts. Lemory links instead of destroying: the new note gets `related:`
    wikilinks and a duplicate flag, the human (or agent) decides. Zero LLM ·
    cosine over the existing index plus a lexical-overlap confirmation for
    the near-duplicate call (two thresholds beat one: embedder cosine scales
    vary, token overlap doesn't). Empty in keyless mode (no vectors)."""
    try:
        qv = engine.embed_query_cached(content[:1200])
    except Exception:
        return []
    if qv is None:
        return []
    cfg = engine.cfg
    cand = engine.store.vector_search(qv, 24)
    metas = engine.store.get_chunks([cid for cid, _ in cand])
    best: dict[str, dict] = {}
    for cid, sim in cand:
        m = metas.get(cid)
        if m is None or m.path == exclude_rel:
            continue
        cur = best.get(m.path)
        if cur is None or sim > cur["sim"]:
            best[m.path] = {"path": m.path, "title": m.title,
                            "sim": float(sim), "text": m.text}
    out = []
    for r in sorted(best.values(), key=lambda x: -x["sim"])[:k]:
        if r["sim"] < cfg.memory_related_sim:
            continue
        overlap = _token_overlap(content, r["text"])
        out.append({
            "path": r["path"], "title": r["title"], "sim": round(r["sim"], 3),
            "near_duplicate": bool(r["sim"] >= cfg.memory_dedup_sim
                                   and overlap >= cfg.memory_dedup_overlap),
        })
    return out


def _yaml_scalar(v) -> str:
    """Emit a frontmatter value. Bools stay bare (so `anchor: true` is a real
    YAML boolean, not the string "true"); lists become flow sequences;
    everything else is double-quoted, which is safe for the values agents
    actually pass (case ids with colons, Korean topics, paths)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(f'"{_yaml_dq(str(x))}"' for x in v) + "]"
    return f'"{_yaml_dq(str(v))}"'


def save_memory(
    engine,
    content: str,
    title: str = "",
    folder: str = "memories",
    tags: list[str] | None = None,
    source: str = "assistant",
    client: str = "",
    meta: dict | None = None,
    # NFC-normalized below: macOS composes Korean filenames as NFD, and a
    # vault synced across OSes would otherwise grow byte-different twins of
    # the same 한글 title
) -> SavedMemory:
    """Persist a memory as a new Markdown note. Returns the vault-relative
    path (a str subclass carrying the consolidation result as `.related`).

    `meta` adds frontmatter keys verbatim (the agent-memory layer's
    type/case/status/anchor). Keys that Lemory owns are not overridable."""
    if not content.strip():
        raise ValueError("empty memory content")
    import unicodedata
    title = unicodedata.normalize("NFC", title)
    folder = unicodedata.normalize("NFC", folder)
    vault = engine.cfg.resolved_vault()
    today = datetime.now().date().isoformat()
    name = _slug(title or content.strip().splitlines()[0], f"memory {today}")
    folder = folder.strip().strip("/") or "memories"
    base = _safe_target(vault, folder)
    base.mkdir(parents=True, exist_ok=True)

    # consolidation pass BEFORE writing: what the vault already knows.
    # (computed against the index as-is, so the new note can't match itself)
    related = find_related_memories(engine, content) if engine.cfg.memory_relate else []

    tag_line = ""
    if tags:
        clean = [c for t in tags if (c := t.strip().lstrip("#"))]
        if clean:
            tag_line = "tags: [" + ", ".join(clean) + "]\n"
    related_line = ""
    if related:
        links = ", ".join(f'"[[{_yaml_dq(r["title"])}]]"' for r in related)
        related_line = f"related: [{links}]\n"
        dup = next((r for r in related if r["near_duplicate"]), None)
        if dup:
            related_line += f'possible_duplicate_of: "[[{_yaml_dq(dup["title"])}]]"\n'
    # lemory_generated is the ONLY thing the trash guard trusts — an
    # unambiguous machine marker a human would never type. `source:` is
    # human-facing metadata (and a common human field: web clippings, quotes),
    # so it must NOT gate deletion.
    #
    # approval mode (SwarmVault's wiki-approval idea, vault edition): the note
    # is still written as a visible file, but `lemory: false` keeps it OUT of
    # the index until a human approves (lemory approve / dashboard). The
    # pending flag is what listings and the approve verb look for.
    pending_line = ""
    if engine.cfg.memory_approval:
        pending_line = "lemory: false\nlemory_pending: true\n"
    meta_line = ""
    if meta:
        meta_line = "".join(
            f"{k}: {_yaml_scalar(v)}\n"
            for k, v in meta.items()
            if v not in (None, "", [], ()) and k not in _RESERVED_FM
        )
    # which AI client wrote it (claude-desktop, cursor, mcp-http, …): the
    # memory inspector attributes writes from the note itself, not only from
    # the event log's bounded ring buffer
    client_line = f'client: "{_yaml_dq(client.strip())}"\n' if client and client.strip() else ""
    body = (
        f"---\ndate: {today}\nsource: {source}\n{client_line}lemory_generated: true\n"
        f"{pending_line}{meta_line}{tag_line}{related_line}---\n\n"
        f"{content.strip()}\n"
    )
    # exclusive create in the collision loop: `open(..., "x")` fails if the
    # name exists, so two concurrent saves of the same title can never pick
    # the same free name and clobber each other ("never overwrites").
    n = 2
    target = base / f"{name}.md"
    while True:
        try:
            with open(target, "x", encoding="utf-8") as fh:
                fh.write(body)
            break
        except FileExistsError:
            target = base / f"{name} {n}.md"
            n += 1
    rel = target.relative_to(vault).as_posix()
    engine.index(paths={rel})  # searchable immediately (no-op for pending notes)
    related_public = [{k: r[k] for k in ("path", "title", "sim", "near_duplicate")}
                      for r in related]
    if engine.cfg.event_log:
        detail = {"title": target.stem, "chars": len(content)}
        if engine.cfg.memory_approval:
            detail["pending"] = True
        if related_public:
            detail["related"] = related_public
        engine.store.log_event("memory", client=client, path=rel, detail=detail)
    _git_checkpoint(engine, rel, client, "memory")
    out = SavedMemory(rel)
    out.related = related_public
    return out


def append_to_note(engine, path: str, content: str, client: str = "") -> str:
    """Append a timestamped section to an existing note (daily logs, running
    decision records). Creates the note if it does not exist yet."""
    if not content.strip():
        raise ValueError("empty content")
    vault = engine.cfg.resolved_vault()
    rel = path if path.endswith(".md") else path + ".md"
    target = _safe_target(vault, rel)
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    block = f"\n\n## {stamp}\n\n{content.strip()}\n"
    if target.exists():
        # appending to an existing (possibly human-authored) note — must NOT
        # mark it deletable, and must not stamp a marker into its body
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(block)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        title = target.stem
        # fresh note created by Lemory → markable for undo
        target.write_text(
            f"---\nlemory_generated: true\n---\n\n# {title}{block}", encoding="utf-8")
    rel = target.relative_to(vault).as_posix()
    engine.index(paths={rel})
    if engine.cfg.event_log:
        engine.store.log_event("append", client=client, path=rel,
                               detail={"chars": len(content)})
    _git_checkpoint(engine, rel, client, "append")
    return rel


def trash_ai_note(engine, path: str, client: str = "", human: bool = False) -> str:
    """Undo for the write path: move a note to <vault>/.trash (Obsidian's own
    trash folder, so it shows up in Obsidian's trash too).

    Two callers, two trust levels:
      * AI-write undo (default): guarded twice · the path stays inside the
        vault AND the note carries `lemory_generated: true`, the machine
        marker Lemory stamps on notes it CREATES. Human-authored notes are
        refused, so the dashboard's undo can never delete something the user
        wrote, nor an existing note Lemory only appended to.
      * `human=True` (the console's delete button): the user deleting their
        OWN note through their OWN console · allowed on any note (still
        path-guarded, still recoverable from .trash). The marker check is
        skipped because the marker exists to protect the user FROM the AI,
        not from themselves."""
    vault = engine.cfg.resolved_vault()
    target = _safe_target(vault, path)
    if not target.is_file():
        raise ValueError(f"no such note: {path}")
    if not human:
        head = read_text_any(target)[:400]
        ai_written = False
        if head.startswith("---") and head.count("---") >= 2:
            frontmatter = head.split("---", 2)[1]
            ai_written = re.search(r"(?m)^lemory_generated:\s*true\s*$", frontmatter) is not None
        if not ai_written:
            raise ValueError(
                "refusing: not a Lemory-generated note (no 'lemory_generated: true' "
                "marker). Only notes Lemory created can be trashed here.")
    trash = vault / ".trash"
    trash.mkdir(exist_ok=True)
    dest = trash / target.name
    n = 2
    while dest.exists():
        dest = trash / f"{target.stem} {n}{target.suffix}"
        n += 1
    target.rename(dest)
    rel = Path(path).as_posix()
    _trash_map_set(engine, dest.name, rel)   # restore knows the home folder
    engine.index(paths={rel})  # removes it from the index
    if engine.cfg.event_log:
        engine.store.log_event("trash", client=client, path=rel)
    return dest.relative_to(vault).as_posix()


# ---------------------------------------------------------------- trash bin
# The console's recoverable-delete story: .trash is flat (Obsidian's own
# convention), so a meta-table remembers where each file came FROM. Restore
# puts it back in its home folder; a name clash suffixes instead of clobbers.
_TRASH_MAP_KEY = "trash_map"


def _trash_map(engine) -> dict:
    raw = engine.store.get_meta(_TRASH_MAP_KEY)
    try:
        return json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}


def _trash_map_set(engine, name: str, original: str) -> None:
    m = _trash_map(engine)
    m[name] = original
    engine.store.set_meta(_TRASH_MAP_KEY, json.dumps(m, ensure_ascii=False))


def _trash_entry(engine, name: str) -> Path:
    """Path-guard for trash operations: `name` must be a bare filename that
    resolves inside <vault>/.trash — no separators, no traversal."""
    if Path(name).name != name or name in (".", ".."):
        raise ValueError(f"invalid trash entry: {name}")
    p = engine.cfg.resolved_vault() / ".trash" / name
    if not p.is_file():
        raise ValueError(f"no such trash entry: {name}")
    return p


def list_trash(engine) -> list[dict]:
    """Contents of <vault>/.trash, newest first, with original locations."""
    trash = engine.cfg.resolved_vault() / ".trash"
    if not trash.is_dir():
        return []
    m = _trash_map(engine)
    rows = []
    for p in trash.iterdir():
        if not p.is_file() or p.suffix.lower() != ".md":
            continue
        st = p.stat()
        rows.append({"name": p.name, "original": m.get(p.name, ""),
                     "mtime": st.st_mtime, "size": st.st_size})
    rows.sort(key=lambda r: -r["mtime"])
    return rows


def restore_note(engine, name: str, client: str = "") -> str:
    """Move a trashed note back to its original folder (vault root if the
    origin is unknown). Never clobbers: an occupied destination suffixes."""
    src = _trash_entry(engine, name)
    vault = engine.cfg.resolved_vault()
    m = _trash_map(engine)
    original = m.get(name, "")
    dest = _safe_target(vault, original) if original else vault / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = 2
    while dest.exists():
        dest = dest.with_name(f"{dest.stem} {n}{dest.suffix}")
        n += 1
    src.rename(dest)
    if name in m:
        del m[name]
        engine.store.set_meta(_TRASH_MAP_KEY, json.dumps(m, ensure_ascii=False))
    rel = dest.relative_to(vault).as_posix()
    engine.index(paths={rel})
    if engine.cfg.event_log:
        engine.store.log_event("restore", client=client, path=rel)
    return rel


def purge_note(engine, name: str, client: str = "") -> str:
    """Permanently delete one file from .trash. The only destructive verb in
    the whole write surface, and it only ever reaches inside .trash."""
    src = _trash_entry(engine, name)
    src.unlink()
    m = _trash_map(engine)
    if name in m:
        del m[name]
        engine.store.set_meta(_TRASH_MAP_KEY, json.dumps(m, ensure_ascii=False))
    if engine.cfg.event_log:
        engine.store.log_event("purge", client=client, path=name)
    return name


_PENDING_RE = re.compile(r"(?m)^lemory_pending:\s*true\s*$")
_EXCLUDE_RE = re.compile(r"(?m)^lemory:\s*false\s*\n")


def list_pending(engine) -> list[dict]:
    """AI-written notes waiting for approval (frontmatter `lemory_pending`).

    Filesystem scan, head-only reads · pending notes are by definition NOT in
    the index, so the index can't answer this."""
    vault = engine.cfg.resolved_vault()
    out = []
    skip = {".trash", ".obsidian", ".git", ".lemory", "node_modules"}
    for p in sorted(vault.rglob("*.md")):
        if skip.intersection(p.parts):
            continue
        # the flag lives in the frontmatter: read 512 bytes, not the whole
        # note (a full read of every note took ~3 s cold on 4,400 notes)
        try:
            with open(p, "rb") as fh:
                head = fh.read(512).decode("utf-8", errors="replace")
        except OSError:
            continue
        # frontmatter = up to the closing fence, or the whole head when the
        # fence lies past 512 bytes (Lemory writes the flag near the top)
        if head.startswith("---") and _PENDING_RE.search(head[3:].split("\n---", 1)[0]):
            out.append({
                "path": p.relative_to(vault).as_posix(),
                "title": p.stem,
                "mtime": p.stat().st_mtime,
            })
    return out


def approve_memory(engine, path: str, client: str = "") -> str:
    """Approve a pending AI-written note: drop the exclusion+pending flags so
    the normal pipeline indexes it. Human notes / non-pending notes refused."""
    vault = engine.cfg.resolved_vault()
    target = _safe_target(vault, path)
    if not target.is_file():
        raise ValueError(f"no such note: {path}")
    text = read_text_any(target)
    if not (text.startswith("---") and text.count("---") >= 2):
        raise ValueError("not a pending note (no frontmatter)")
    fm, rest = text.split("---", 2)[1], text.split("---", 2)[2]
    if not _PENDING_RE.search(fm):
        raise ValueError("not a pending note (no 'lemory_pending: true' marker)")
    fm = _EXCLUDE_RE.sub("", _PENDING_RE.sub("", fm)).replace("\n\n", "\n")
    target.write_text(f"---{fm}---{rest}", encoding="utf-8")
    rel = target.relative_to(vault).as_posix()
    engine.index(paths={rel})  # now searchable
    if engine.cfg.event_log:
        engine.store.log_event("approve", client=client, path=rel)
    return rel


def context_block(engine, max_chars: int = 2400) -> str:
    """Zep-style pre-assembled context: one cheap deterministic call that gives
    an agent situational awareness of the vault without a search round-trip.

    Sections (all local, no LLM at call time): stats → persona (L3) →
    scene map (L2) → pinned anchors → open cases → recent activity →
    frequently referenced notes → most-linked hub notes → top tags.

    The ordering IS the memory pyramid's read path (TDBAM-style, absorbed):
    the stable top tiers are always injected · persona says who the user is,
    the scene map says which contexts exist and how hot each is · and
    drilling into a scene body or raw notes stays a deliberate tool call
    (read_note / recall / search_notes). No router, just a cheap first
    screen an agent can act on."""
    store = engine.store
    lines: list[str] = []
    st = engine.status()
    lines.append(
        f"# Vault context · {Path(st['vault']).name if st['vault'] else 'unconfigured'}"
    )
    lines.append(
        f"{st['documents']} notes, {st['chunks']} chunks, {st['links']} links "
        f"(index: {st['vector_index']})"
    )

    from .fragments import anchored
    from .pyramid import persona_block, scene_index
    from ..retrieval.recall import open_cases

    persona = persona_block(engine, max_chars=max(400, max_chars // 4))
    if persona:
        lines.append(f"\n## Persona ({engine.cfg.persona_note})")
        lines.append(persona)

    smap = scene_index(engine, limit=8)
    if smap:
        lines.append("\n## Scenes (drill down with read_note)")
        for s in smap:
            fire = "🔥" * min(3, 1 + s["heat"] // 5) if s["heat"] >= 5 else ""
            summary = f" · {s['summary']}" if s["summary"] else ""
            lines.append(f"- {s['title']} ({s['path']}) heat {s['heat']}{fire}{summary}")

    pins = anchored(engine, limit=8)
    if pins:
        lines.append("\n## Anchors (pinned core memory)")
        for p in pins:
            kind = f" · {p['type']}" if p["type"] else ""
            lines.append(f"- {p['title']} ({p['path']}){kind}")

    cases = [c for c in open_cases(engine, limit=5)]
    if cases:
        lines.append("\n## Open cases")
        for c in cases:
            unresolved = f", 미해결 {c['open']}건" if c["open"] else ""
            phase = f" · {c['phase']}" if c["phase"] else ""
            lines.append(f"- {c['case']}{phase} — 기록 {c['fragments']}건"
                         f"{unresolved} (최근 {c['last_touched']})")

    docs = {d.id: d for d in store.all_docs()}  # reused by the hot/hub sections

    recent = store.recent_docs(days=14, limit=8)
    if recent:
        lines.append("\n## Recent notes (14d)")
        for ts, d in recent:
            lines.append(f"- {datetime.fromtimestamp(ts).date().isoformat()} · "
                         f"{d.title} ({d.path})")

    hits = store.hit_stats()
    hot = sorted(((h, did) for did, (h, _ts) in hits.items() if did in docs),
                 key=lambda x: -x[0])[:6]
    if hot:
        lines.append("\n## Frequently referenced")
        for h, did in hot:
            lines.append(f"- {docs[did].title} ({docs[did].path}) · {h}×")

    degree = store.link_degrees()
    hubs = sorted(((n, did) for did, n in degree.items() if did in docs),
                  key=lambda x: -x[0])[:6]
    if hubs:
        lines.append("\n## Hub notes (most linked)")
        for n, did in hubs:
            lines.append(f"- {docs[did].title} ({docs[did].path}) · {n} links")

    tags = store.tag_counts()[:12]  # already sorted by count
    if tags:
        lines.append("\n## Top tags")
        lines.append(", ".join(f"#{t['tag']} ({t['count']})" for t in tags))

    out = "\n".join(lines)
    return out[:max_chars]

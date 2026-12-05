"""Shared helpers for the second-brain features: safe filenames, exclusive
creates, frontmatter read/write, note dates, Korean-aware token estimates."""

from __future__ import annotations

import datetime as _dt
import hashlib
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Iterable

import yaml

# ------------------------------------------------------------------ clock

def now(engine) -> float:
    """Wall clock, overridable per engine (`engine.now = lambda: ts`) so the
    day-dependent features are testable · same convention as chat_import."""
    fn = getattr(engine, "now", None)
    return float(fn()) if callable(fn) else time.time()


def day_seed(*parts: str) -> int:
    """Stable per-day pseudo-random key (hashlib, never the salted hash())."""
    h = hashlib.sha1("\x1f".join(parts).encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big")


WEEKDAYS_KO = "월화수목금토일"


# -------------------------------------------------------------- filenames
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f#^\[\]]')
_RESERVED = {"CON", "PRN", "AUX", "NUL",
             *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def safe_filename(name: str, fallback: str = "제목 없음", max_len: int = 90) -> str:
    """A filename stem that is legal on Windows, macOS and Linux and harmless
    in Obsidian: NFC, no `<>:"/\\|?*` (nor `#^[]`, which break wikilinks), no
    control chars, no trailing dots/spaces, no reserved device names."""
    s = unicodedata.normalize("NFC", str(name or ""))
    s = _ILLEGAL.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip()
    s = s[:max_len].strip().rstrip(". ").lstrip(". ")
    if not s:
        s = fallback
    if s.split(".")[0].upper() in _RESERVED:
        s = f"_{s}"
    return s


def safe_folder(folder: str) -> str:
    """A vault-relative folder (POSIX) with every segment sanitized and no
    traversal segments. '' means the vault root."""
    parts = []
    for seg in re.split(r"[\\/]+", unicodedata.normalize("NFC", folder or "")):
        seg = seg.strip()
        if not seg or seg in (".", ".."):
            continue
        parts.append(safe_filename(seg, fallback="폴더", max_len=80))
    return "/".join(parts)


def create_exclusive(directory: Path, stem: str, ext: str, content: "str | bytes") -> Path:
    """Write a NEW file, never clobbering: `stem.ext`, then `stem 2.ext`, …
    Exclusive-create (`x` mode) so two concurrent writers can't pick the
    same free name."""
    directory.mkdir(parents=True, exist_ok=True)
    ext = ext if not ext or ext.startswith(".") else "." + ext
    n = 1
    while True:
        name = f"{stem}{ext}" if n == 1 else f"{stem} {n}{ext}"
        target = directory / name
        try:
            if isinstance(content, bytes):
                with open(target, "xb") as fh:
                    fh.write(content)
            else:
                with open(target, "x", encoding="utf-8", newline="\n") as fh:
                    fh.write(content)
            return target
        except FileExistsError:
            n += 1
            if n > 9999:
                raise


def rel_path(engine, p: Path) -> str:
    return p.resolve().relative_to(engine.cfg.resolved_vault()).as_posix()


def under(rel: str, folder: str) -> bool:
    folder = folder.strip("/")
    return bool(folder) and (rel == folder or rel.startswith(folder + "/"))


# ------------------------------------------------------------ frontmatter

def split_frontmatter(raw: str) -> tuple[dict, str]:
    """(frontmatter dict, body). A leading `---` block that doesn't parse to a
    mapping is body content, exactly like the indexer treats it."""
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            try:
                fm = yaml.safe_load(raw[3:end])
            except yaml.YAMLError:
                fm = None
            if isinstance(fm, dict):
                nl = raw.find("\n", end + 1)
                body = raw[nl + 1:] if nl != -1 else ""
                return fm, body.lstrip("\n")
    return {}, raw


def frontmatter_block(raw: str) -> tuple[str, str] | None:
    """(frontmatter text without fences, rest-after-closing-fence) or None."""
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            nl = raw.find("\n", end + 1)
            rest = raw[nl + 1:] if nl != -1 else ""
            return raw[3:end].strip("\n"), rest
    return None


def yaml_line(key: str, value: Any) -> str:
    """One top-level `key: value` in block style, short scalar lists inline
    (`tags: [a, b]`, the Obsidian convention). safe_dump does the quoting."""
    if isinstance(value, (list, tuple)) and all(
            not isinstance(x, (dict, list, tuple)) for x in value):
        flow = yaml.safe_dump(list(value), allow_unicode=True, default_flow_style=True,
                              width=100000).strip()
        return f"{key}: {flow}"
    return yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False,
                          default_flow_style=False, width=100000).rstrip("\n")


def dump_frontmatter(fm: dict) -> str:
    """`---` fenced YAML. safe_dump quotes whatever needs quoting (URLs with
    colons, titles with quotes, room names) · hand-built YAML breaks on those."""
    lines = [yaml_line(k, v) for k, v in fm.items()
             if v is not None and v != "" and v != []]
    return "---\n" + "\n".join(lines) + "\n---\n"


def fm_update(raw: str, set_keys: dict[str, Any] | None = None,
              drop_keys: Iterable[str] = ()) -> str:
    """Surgical frontmatter edit: remove/replace only the named top-level keys
    (with their indented continuation lines); every other line and the body
    are copied through byte-for-byte. Adds a block if the note has none."""
    set_keys = dict(set_keys or {})
    kill = set(drop_keys) | set(set_keys)
    blk = frontmatter_block(raw)
    if blk is None:
        if not set_keys:
            return raw
        return dump_frontmatter(set_keys) + "\n" + raw.lstrip("\n")
    fm_text, rest = blk
    kept: list[str] = []
    skipping = False
    for ln in fm_text.split("\n"):
        m = re.match(r"^([^\s#:][^:]*?)\s*:", ln)
        if m and not ln.startswith((" ", "\t", "-")):
            skipping = m.group(1).strip() in kill
        elif not ln.startswith((" ", "\t", "-")) and ln.strip():
            skipping = False
        if not skipping:
            kept.append(ln)
    for k, v in set_keys.items():
        if v is None:
            continue
        kept.append(yaml_line(k, v))
    block = "\n".join(x for x in kept if x is not None).strip("\n")
    if not block.strip():
        return rest.lstrip("\n")
    return f"---\n{block}\n---\n{rest}"


def json_safe(v: Any) -> Any:
    """Frontmatter values as JSON-serializable data (YAML dates → ISO str)."""
    if isinstance(v, dict):
        return {str(k): json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, set)):
        return [json_safe(x) for x in v]
    if isinstance(v, (_dt.date, _dt.datetime)):
        return v.isoformat()
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


# ------------------------------------------------------------------ dates
_NAME_DATE_RES = (
    re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})\.(\d{1,2})\.(\d{1,2})(?!\d)"),
    re.compile(r"(?<!\d)(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일"),
    re.compile(r"(?<!\d)(20\d{2}|19\d{2})(\d{2})(\d{2})(?!\d)"),
)


def _mkdate(y: str, m: str, d: str) -> _dt.date | None:
    try:
        return _dt.date(int(y), int(m), int(d))
    except ValueError:
        return None


def parse_date(value: Any) -> _dt.date | None:
    if isinstance(value, _dt.datetime):
        return value.date()
    if isinstance(value, _dt.date):
        return value
    if isinstance(value, (int, float)) and value > 1e9:
        return _dt.datetime.fromtimestamp(value).date()
    if isinstance(value, str):
        for pat in _NAME_DATE_RES:
            m = pat.search(value)
            if m:
                return _mkdate(*m.groups())
    return None


def note_date(path: str, fm: dict | None, mtime: float) -> tuple[_dt.date, str]:
    """When is a note 'about'? filename date → frontmatter date/created →
    mtime. Returns (date, source) where source ∈ name|frontmatter|mtime."""
    stem = path.rsplit("/", 1)[-1]
    for pat in _NAME_DATE_RES:
        m = pat.search(stem)
        if m:
            d = _mkdate(*m.groups())
            if d:
                return d, "name"
    for key in ("date", "created", "day"):
        if fm and key in fm:
            d = parse_date(fm[key])
            if d:
                return d, "frontmatter"
    return _dt.datetime.fromtimestamp(mtime or 0).date(), "mtime"


def parse_epoch(value: Any, default: float = 0.0) -> float:
    """ISO datetime / date / epoch number → epoch seconds."""
    if isinstance(value, _dt.datetime):
        return value.timestamp()
    if isinstance(value, _dt.date):
        return _dt.datetime(value.year, value.month, value.day, 12).timestamp()
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        s = value.strip().replace("Z", "+00:00")
        try:
            return _dt.datetime.fromisoformat(s).timestamp()
        except ValueError:
            d = parse_date(s)
            if d:
                return _dt.datetime(d.year, d.month, d.day, 12).timestamp()
    return default


# ------------------------------------------------------------------- text
_HANGUL = re.compile(r"[가-힣ᄀ-ᇿ㄰-㆏]")
_CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]")
_LATIN_WORD = re.compile(r"[A-Za-z]+")
_DIGITS = re.compile(r"\d+")


def estimate_tokens(text: str) -> int:
    """Script-aware token estimate for LLM context budgeting. `len/4` is an
    English rule and undercounts Korean ~2.5×: Hangul is estimated at 1.7
    chars/token (the ratio this repo measured for Korean, see config
    chunk_chars), Latin words at ~4 chars/token (min 1 per word), digit runs
    at 3 per token, CJK ideographs/kana at 1 each, other symbols 1 each;
    whitespace is free."""
    if not text:
        return 0
    hangul = len(_HANGUL.findall(text))
    cjk = len(_CJK.findall(text))
    latin = sum(max(1, round(len(w) / 4)) for w in _LATIN_WORD.findall(text))
    digits = sum(max(1, -(-len(d) // 3)) for d in _DIGITS.findall(text))
    rest = _HANGUL.sub("", _CJK.sub("", _LATIN_WORD.sub("", _DIGITS.sub("", text))))
    symbols = sum(1 for c in rest if not c.isspace())
    return int(round(hangul / 1.7)) + cjk + latin + digits + symbols


_SENT_SPLIT = re.compile(r"(?<=[.!?。…])\s+|(?<=[다요죠음함됨임])[.!?]?\s+(?=\S)|\n+")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT.split(text or "") if s and s.strip()]


def flat_snippet(text: str, limit: int = 160) -> str:
    """One-line preview of a body: drop headings/frontmatter fences/task
    boxes, flatten whitespace."""
    out = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s or s.startswith("#") or s == "---":
            continue
        out.append(re.sub(r"^[-*+]\s+(\[[ xX]\]\s+)?", "", s))
        if sum(len(x) for x in out) > limit * 2:
            break
    flat = " ".join(" ".join(out).split())
    return flat[:limit] + ("…" if len(flat) > limit else "")


_TOKEN_RE = re.compile(r"[a-z0-9가-힣]+")


def token_set(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall((text or "").lower()) if len(t) > 1}


def jaccard(a: str, b: str) -> float:
    ta, tb = token_set(a), token_set(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)

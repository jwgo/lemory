"""Obsidian-flavored markdown parsing and heading-aware chunking."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import yaml

WIKILINK_RE = re.compile(r"\[\[([^\]\|#]+)(?:#[^\]\|]*)?(?:\|([^\]]*))?\]\]")
# Obsidian inline tags, Unicode-aware (#회의록, #프로젝트/레모리, #ai정리): starts
# after whitespace/([,; or at line start, never a pure number (#123), never a
# heading ("# 제목"), URL fragment or [[note#section]] · fences and inline
# code are removed before matching
TAG_RE = re.compile(r"(?:^|(?<=[\s(\[,;]))#(?!\d+(?![\w/-]))(\w[\w/-]*)", re.M)
FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.S | re.M)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
MDLINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
CODEBLOCK_RE = re.compile(r"```.*?```", re.S)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.M)


@dataclass
class ParsedNote:
    title: str
    frontmatter: dict = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    wikilinks: list[str] = field(default_factory=list)
    body: str = ""  # markdown body without frontmatter


def parse_note(raw: str, title: str) -> ParsedNote:
    frontmatter: dict = {}
    body = raw
    if raw.startswith("---"):
        end = raw.find("\n---", 3)
        if end != -1:
            try:
                fm = yaml.safe_load(raw[3:end])
            except yaml.YAMLError:
                fm = None
            # only treat it as frontmatter if it parses to a mapping —
            # otherwise it's content (e.g. a leading horizontal rule) and
            # stripping it would silently drop indexable text
            if isinstance(fm, dict):
                frontmatter = fm
                body = raw[end + 4 :].lstrip("\n")

    wikilinks = [m.group(1).strip() for m in WIKILINK_RE.finditer(body)]

    tags = set()
    for m in TAG_RE.finditer(INLINE_CODE_RE.sub("", FENCE_RE.sub("", body))):
        tags.add(m.group(1).rstrip("/"))
    fm_tags = frontmatter.get("tags") or []
    if isinstance(fm_tags, str):
        fm_tags = [t.strip() for t in re.split(r"[,\s]+", fm_tags) if t.strip()]
    for t in fm_tags:
        if isinstance(t, str):
            tags.add(t.lstrip("#"))

    return ParsedNote(
        title=title, frontmatter=frontmatter, tags=sorted(tags),
        wikilinks=wikilinks, body=body,
    )


# bump when render_plain's output or parse_note's tag/link extraction
# changes: existing indexes re-parse every note once (unchanged text keeps its
# cached embedding). 2: identifiers keep '_'. 3: Unicode inline tags.
# 4: '**굵게**을' (emphasis closing before a 조사) is stripped too.
RENDER_VERSION = "4"

_CODE_SPAN = re.compile(r"`([^`\n]+)`")
# emphasis pairs only: a marker must hug its text and sit outside a word, so
# identifiers keep their underscores/asterisks (eid_9da87309, snake_case,
# file_name.py, a*b) · v1 deleted every [*_`>] and broke exact-ID lookups
#   '*' may close right before a word char: '**보증금**을' (조사 attached) is
#   the most common Korean bold; '_' is intraword-literal per CommonMark
_EMPH = re.compile(r"(?<![\w*])(\*{1,3})(?=\S)(.+?)(?<=\S)\1(?!\*)"
                   r"|(?<![\w_])(_{1,3})(?=\S)(.+?)(?<=\S)\3(?![\w_])")


def render_plain(md: str) -> str:
    """Light markdown -> plain text for indexing (keeps content, drops syntax).
    Identifiers and inline code survive verbatim."""
    text = md
    text = WIKILINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), text)
    text = MDLINK_RE.sub(r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.M)
    # inline code: shield its content from emphasis stripping, drop the ticks
    codes: list[str] = []

    def _shield(m: "re.Match[str]") -> str:
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    text = _CODE_SPAN.sub(_shield, text)
    text = re.sub(r"^`{3,}.*$", "", text, flags=re.M)  # fence lines
    for _ in range(2):  # nested ***bold italic*** / **_x_**
        text = _EMPH.sub(lambda m: m.group(2) if m.group(1) else m.group(4), text)
    text = re.sub(r"^(\s*)>+\s?", r"\1", text, flags=re.M)  # blockquote markers
    text = re.sub(r"\x00(\d+)\x00", lambda m: codes[int(m.group(1))], text)
    text = re.sub(r"^\s*[-+*]\s+", "- ", text, flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass
class Section:
    heading: str  # breadcrumb like "H1 > H2"
    text: str


def split_sections(body: str) -> list[Section]:
    """Split a note body into heading-scoped sections with breadcrumbs."""
    matches = list(HEADING_RE.finditer(body))
    sections: list[Section] = []
    trail: list[tuple[int, str]] = []  # (level, heading text)

    def breadcrumb() -> str:
        return " > ".join(h for _, h in trail)

    if not matches:
        t = body.strip()
        return [Section("", t)] if t else []

    pre = body[: matches[0].start()].strip()
    if pre:
        sections.append(Section("", pre))
    for i, m in enumerate(matches):
        level = len(m.group(1))
        heading = m.group(2).strip()
        while trail and trail[-1][0] >= level:
            trail.pop()
        trail.append((level, heading))
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        content = body[m.end() : end].strip()
        if content:
            sections.append(Section(breadcrumb(), content))
    return sections


# chat-import layout: '**나**: ...' / '**아리**: ...' paragraphs. Matched on
# the PLAIN rendering (render_plain strips the **), so the name group must not
# cross a colon or newline and stays short — prose with a colon mid-sentence
# ("결론: ...") can match one line, which is why layout detection requires a
# MAJORITY of paragraphs to match, never a single one.
CHAT_SPEAKER_RE = re.compile(r"^([^:：\n]{1,24})\s*[:：]\s*\S")

# Quality gate for burst chunking: a burst this short and digit-free is chat
# filler ("헐 대박", "고마워!") — real facts are longer or carry a number.
# Filler is still indexed (packed together), it just never stands alone.
_BURST_MIN_CONTENT = 25

# Heading marker for focused burst chunks (mirrors Store.ENRICH_HEADING's
# role; Store.BURST_HEADING must stay equal — storage can't import ingestion
# without a cycle, a test pins the two literals together). Burst chunks are
# VECTOR-ONLY: lexically they add nothing (the packed sibling contains every
# token) and their short length distorts BM25 normalization — measured on
# clean RoleMemQA long-type, a focused template chunk flooded the lexical
# leg above the gold note.
BURST_HEADING = "↔ 발췌"


def _is_chat_section(paras: list[str]) -> bool:
    if len(paras) < 4:
        return False
    hits = sum(1 for p in paras if CHAT_SPEAKER_RE.match(p))
    return hits / len(paras) >= 0.6


def _chat_burst_chunks(
    paras: list[str], chunk_chars: int, overlap: int
) -> list[str]:
    """Focused burst chunks for a chat-layout section (Cerebras-style).

    Uniform packing dilutes a fact line's embedding with the filler around
    it · measured messy-chat doc@1 dropped 16pt vs clean notes. Consecutive
    same-speaker messages form a burst; a burst that carries signal (the
    quality gate: enough content or a number) becomes its own chunk,
    prefixed with the previous turn when that turn was weak (a question or
    reaction · the antecedent a reply needs; duplicating a STRONG previous
    burst instead double-counts it in rank fusion, which measurably let old
    values outrank newer ones on update questions).

    These are ADDITIONAL granularity: callers index them alongside the
    normal packed chunks, which keep doc-level keyword aggregation (two
    weak mentions in one note still add up) · dropping the packed layer
    measurably broke exactly that."""
    bursts: list[str] = []
    speaker = None
    for p in paras:
        m = CHAT_SPEAKER_RE.match(p)
        who = m.group(1).strip() if m else speaker
        if bursts and who == speaker:
            bursts[-1] += "\n" + p
        else:
            bursts.append(p)
        speaker = who

    def content_len(burst: str) -> int:
        # signal length = text minus the speaker tags
        return sum(
            len(CHAT_SPEAKER_RE.sub("", line, count=1).strip())
            for line in burst.splitlines()
        )

    chunks: list[str] = []
    prev_tail = ""
    prev_strong = False
    for b in bursts:
        strong = content_len(b) >= _BURST_MIN_CONTENT or any(
            c.isdigit() for c in b)
        if not strong:
            # filler never gets a focused chunk — it lives in the packed
            # layer the caller indexes anyway
            prev_tail, prev_strong = b, False
            continue
        carry = prev_tail if (prev_tail and not prev_strong) else ""
        text = f"{carry[-overlap:]}\n{b}" if carry and overlap > 0 else b
        # a single huge burst still respects the size cap via hard splits
        while len(text) > chunk_chars * 1.5:
            cut = text.rfind(" ", max(chunk_chars - 200, 1), chunk_chars)
            cut = cut if cut > 0 else chunk_chars
            chunks.append(text[:cut].strip())
            text = text[cut - min(overlap, cut // 2):]
        chunks.append(text.strip())
        prev_tail, prev_strong = b, True
    return [c for c in chunks if c]


# ----------------------------------------------------------------- turn layout
# Conversation notes (chat imports, the assistant session log, KakaoTalk day
# notes, meeting transcripts) chunked by SPEAKER TURN instead of by packed
# paragraphs. Measured failure of packing on long assistant chats: a 60-char
# user turn shares an 882-char window with the 2,000-char reply around it and
# is outranked by it; the reply's own headings ('### Step 1') even split the
# chat into fake sections. Turns are parsed on the RAW body, before heading
# splitting, so a reply's headings and lists stay inside its turn.

# bump when parse_turns/chunk_turns output changes: on upgrade only notes in
# turn layout are re-chunked (Indexer, meta 'turn_chunk_v'); document notes keep
# their chunk rows and embeddings.
TURN_CHUNK_VERSION = "2"

# role marks, carried in the chunk heading ('Session 01 > 👤 나'): the heading
# is the per-chunk free-text channel the burst/enrichment markers already use,
# so no schema change. Store mirrors these literals (a test pins them).
TURN_USER = "👤"  # the human side of a human–AI chat
TURN_PIN = "📌"   # ...a human turn that states a standing instruction/preference
TURN_AI = "🤖"    # the AI side
TURN_MARKS = (TURN_USER, TURN_PIN, TURN_AI)

# whole-label, case-insensitive. A human–AI chat needs one of these AND exactly
# one other speaker; 'bot'-suffixed names (slack_admin_bot) are not AIs here.
# Human–human chats (KakaoTalk rooms, LoCoMo, Slack) are NOT turn-chunked: on
# LoCoMo the packed + burst path kept single-hop recall that turn windows lost.
AI_SPEAKERS = frozenset({
    "ai", "assistant", "chatgpt", "claude", "gpt", "gemini", "copilot", "bard",
    "ai assistant", "챗봇", "어시스턴트", "ai 어시스턴트", "에이아이"})
# plain 'name: text' lines (LongMemEval's 'user:'/'assistant:' layout) are only
# trusted with role-word labels · prose like 'Note: …' must never parse as chat
_HUMAN_ROLE_WORDS = frozenset({"user", "human", "me", "나", "사용자"})

_BOLD_TURN_RE = re.compile(
    r"^\*\*([^*\n]{1,40}?)(?:\s*[:：]\s*\*\*|\*\*\s*[:：])[ \t]*", re.M)
_PLAIN_TURN_RE = re.compile(r"^([A-Za-z가-힣][A-Za-z가-힣 ]{0,23}?)[ \t]*[:：][ \t]+(?=\S)", re.M)
_TAIL_HEADINGS_RE = re.compile(r"(?:\n[ \t]*#{1,6}[ \t]+[^\n]*)+\s*$")
# the rendered speaker label ('User: ', '나: ') of a turn's first line
_LABEL_STRIP_RE = re.compile(r"^[^:：\n]{1,40}?[:：][ \t]*")


@dataclass
class Turn:
    speaker: str
    raw: str      # the turn's markdown, label included
    heading: str  # section breadcrumb the turn sits under ('' = none)


@dataclass
class TurnLayout:
    turns: list[Turn]
    preamble: str   # markdown before the first turn (title heading, summary…)


def is_ai_speaker(name: str) -> bool:
    return name.strip().casefold() in AI_SPEAKERS


def _fence_spans(body: str) -> list[tuple[int, int]]:
    return [(m.start(), m.end()) for m in FENCE_RE.finditer(body)]


def _labels(rx: "re.Pattern[str]", body: str,
            fences: list[tuple[int, int]]) -> list[tuple[int, str]]:
    out = []
    for m in rx.finditer(body):
        if any(a <= m.start() < b for a, b in fences):
            continue  # 'user: root' inside a code block is not a turn
        out.append((m.start(), m.group(1).strip()))
    return out


def parse_turns(body: str) -> "TurnLayout | None":
    """Human–AI speaker-turn layout of a note body, or None for anything else
    (documents, human–human chats).

    Bold labels ('**나**: …', '**User:** …') are the importers' layout: with an
    AI speaker among them, the roster is that AI plus the most frequent other
    label · a reply's own bold run-ins ('**Note**:', '**You**:' in a role-play
    script) stay inside the reply. Plain 'user:' / 'assistant:' lines count
    only with role-word labels. Labels inside code fences never count."""
    if not body or ("**" not in body and ":" not in body and "：" not in body):
        return None
    fences = _fence_spans(body)
    roster: set[str] = set()
    labels = _labels(_BOLD_TURN_RE, body, fences)
    if labels:
        counts = Counter(n for _, n in labels)
        ai = {n for n in counts if is_ai_speaker(n)}
        humans = [(n, c) for n, c in counts.most_common() if n not in ai]
        n_ai = sum(counts[n] for n in ai)
        # one human dominates, or the AI answers about as often as the top
        # human speaks: a group room where a bot chimes in now and then
        # (민수 40 · 지은 35 · 나 30 · 챗봇 5) is a human–human chat
        if ai and humans and (len(humans) == 1 or humans[0][1] >= 2 * humans[1][1]
                              or n_ai >= 0.75 * humans[0][1]):
            roster = ai | {humans[0][0]}
    if not roster:
        labels = _labels(_PLAIN_TURN_RE, body, fences)
        counts = Counter(n for _, n in labels)
        ai = {n for n in counts if is_ai_speaker(n)}
        hum = {n for n in counts if n.casefold() in _HUMAN_ROLE_WORDS}
        if ai and len(hum) == 1:
            roster = ai | hum
    if not roster:
        return None
    starts = [(p, n) for p, n in labels if n in roster]
    if len({n for _, n in starts}) < 2 or len(starts) < 2:
        return None
    preamble = body[: starts[0][0]]
    trail: list[tuple[int, str]] = []

    def _push(heading_block: str) -> None:
        for m in HEADING_RE.finditer(heading_block):
            level = len(m.group(1))
            while trail and trail[-1][0] >= level:
                trail.pop()
            trail.append((level, m.group(2).strip()))

    _push(FENCE_RE.sub("", preamble))
    turns: list[Turn] = []
    for i, (pos, name) in enumerate(starts):
        end = starts[i + 1][0] if i + 1 < len(starts) else len(body)
        raw = body[pos:end]
        heading = " > ".join(h for _, h in trail)
        tail = _TAIL_HEADINGS_RE.search(raw) if i + 1 < len(starts) else None
        if tail and not any(a < pos + tail.start() < b for a, b in fences):
            # a heading right before the next speaker opens a new section
            # ('## 오후'); headings inside a reply are followed by its text
            _push(tail.group(0))
            raw = raw[: tail.start()]
        turns.append(Turn(name, raw.strip(), heading))
    return TurnLayout(turns=turns, preamble=preamble)


# standing instructions / preferences the human states to the AI. Precision
# over recall: a wrong 'standing instruction' would ride along with every
# answer. EN: an imperative opened by always/never/from now on…, or an
# explicit 'I prefer'; KO: a universal adverb (항상/앞으로/절대…) followed by
# an imperative ending in the same sentence, or an explicit 선호.
_EN_STANDING_START = re.compile(
    r"^(?:please\s+|and\s+|also,?\s+|so\s+)?(?:always|never|from now on|going forward"
    r"|in the future|for future reference|whenever i ask|when(?:ever)? i ask"
    r"|any ?time i ask)\b")
_EN_STANDING_ANY = re.compile(
    r"\b(?:i(?:'d| would)? (?:really |much |strongly )?prefer|my preference is"
    r"|i like it (?:better )?when you|make sure (?:to|you) always|remember to always"
    r"|please (?:always|never)|(?:don't|do not) ever)\b")
_KO_UNIVERSAL = r"(?<![가-힣])(?:앞으로는?|이제부터는?|항상|늘|매번|언제나|절대로?|무조건)"
_KO_IMPERATIVE = (r"(?:해\s?줘|해\s?주세요|해\s?줄래|해\s?주실래요|해\s?주시겠어요|해\s?줘요"
                  r"|주세요|줘요|줘|지\s?마|지\s?마세요|지\s?말아|말아\s?줘|말아\s?주세요"
                  r"|지\s?말고|마세요)(?![가-힣])")  # '줘서' is a connective, not an order
_KO_STANDING = re.compile(_KO_UNIVERSAL + r"[^.!?\n]{0,60}?" + _KO_IMPERATIVE)
_KO_PREFER = re.compile(r"(?:을|를|로|으로)?\s?선호(?:해|합니다|해요|하는\s?편|한다)")
_BLOCK_ID_RE = re.compile(r"(?<!\S)\^[A-Za-z0-9-]+(?!\S)")  # Obsidian block ids
_SENT_RE = re.compile(r"(?<=[.!?。])\s+|\n+")


def standing_instruction(text: str) -> bool:
    """True when a human chat turn states a standing instruction/preference
    ('always format dates as mm/dd/yyyy', '앞으로는 존댓말로 답해 줘',
    'I prefer minimal dependencies', '…를 선호해'). Only the opening 800
    characters are read: a long pasted document is not the user talking."""
    t = _BLOCK_ID_RE.sub(" ", _LABEL_STRIP_RE.sub("", text.strip(), count=1)[:800])
    for sent in _SENT_RE.split(t):
        s = sent.strip().strip("\"'“”‘’*-– ").lower()
        if len(s) < 8:
            continue
        if _EN_STANDING_START.search(s) or _EN_STANDING_ANY.search(s):
            return True
        if _KO_STANDING.search(s) or _KO_PREFER.search(s):
            return True
    return False


def standing_excerpt(text: str, max_chars: int = 450) -> str:
    """The part of a 📌 turn worth carrying into every relevant answer: the
    whole turn when short, else its standing-instruction sentences (after
    the speaker label), joined and capped."""
    t = text.strip()
    if len(t) <= max_chars:
        return t
    label = _LABEL_STRIP_RE.match(t)
    head = label.group(0) if label else ""
    keep = [s.strip() for s in _SENT_RE.split(t[len(head):])
            if s.strip() and standing_instruction(s)]
    out = head + " ".join(keep) if keep else t[:max_chars]
    return out if len(out) <= max_chars else out[:max_chars].rstrip() + "…"


_TURN_FILLER_CHARS = 8


def _content_len(plain: str) -> int:
    return len(_LABEL_STRIP_RE.sub("", plain, count=1).strip())


def _split_turn(plain: str, chunk_chars: int) -> list[str]:
    """One long turn → pieces of at most ~chunk_chars on paragraph (else line)
    boundaries; an over-long paragraph is hard-split at a space."""
    if len(plain) <= chunk_chars:
        return [plain]
    sep = "\n\n" if "\n\n" in plain else "\n"
    pieces: list[str] = []
    buf = ""
    for p in plain.split(sep):
        if buf and len(buf) + len(sep) + len(p) > chunk_chars:
            pieces.append(buf)
            buf = p
        else:
            buf = f"{buf}{sep}{p}" if buf else p
        while len(buf) > chunk_chars * 1.5:
            cut = buf.rfind(" ", max(chunk_chars - 200, 1), chunk_chars)
            cut = cut if cut > 0 else chunk_chars
            pieces.append(buf[:cut])
            buf = buf[cut:].lstrip()
    if buf.strip():
        pieces.append(buf)
    out = [x.strip() for x in pieces if x.strip()]
    # a tiny tail rides with the piece before it
    if len(out) > 1 and len(out[-1]) < 120:
        tail = out.pop()
        out[-1] = out[-1] + sep + tail
    return out


def _turn_heading(base: str, label: str) -> str:
    return f"{base} > {label}" if base else label


def chunk_turns(layout: TurnLayout, chunk_chars: int = 882) -> list[tuple[str, str]]:
    """Chunks for a human–AI chat note: one chunk per turn, the heading
    carrying the role (👤/📌 human, 🤖 AI). Every turn is kept whole when it
    fits; a long turn splits on its own (a 2,000-char reply never shares a
    chunk with the 60-char question it answers). Filler turns ('넵',
    'thanks!') ride with their neighbour."""
    out: list[tuple[str, str]] = []
    pending = ""  # filler waiting for the next chunk
    if render_plain(FENCE_RE.sub("", HEADING_RE.sub("", layout.preamble))).strip():
        out.extend(chunk_note(layout.preamble, chunk_chars, chat_bursts=False))

    def emit(heading: str, text: str) -> None:
        nonlocal pending
        if pending:
            text = f"{pending}\n\n{text}"
            pending = ""
        out.append((heading, text))

    def filler(plain: str) -> bool:
        # pure reactions only ('넵', 'ㅋㅋㅋ', 'thanks!'): Korean states a fact
        # in 15 characters ('강아지 이름은 보리야'), so the burst gate's 25 is
        # far too coarse for whole turns
        return _content_len(plain) < _TURN_FILLER_CHARS and not any(
            c.isdigit() for c in plain)

    def absorb(plain: str) -> None:
        nonlocal pending
        if out and len(out[-1][1]) + len(plain) <= chunk_chars * 1.25 and not pending:
            h, t = out[-1]
            out[-1] = (h, f"{t}\n\n{plain}")
        else:
            pending = f"{pending}\n\n{plain}" if pending else plain

    for turn in layout.turns:
        plain = render_plain(turn.raw)
        if not plain:
            continue
        if filler(plain):
            absorb(plain)
            continue
        if is_ai_speaker(turn.speaker):
            mark = TURN_AI
        else:
            mark = TURN_PIN if standing_instruction(plain) else TURN_USER
        for i, piece in enumerate(_split_turn(plain, chunk_chars)):
            # only the opening piece carries the instruction (standing_instruction
            # reads the first 800 chars): a 60k-char turn — a paste, or replies
            # whose label was lost — must not pin its every piece
            m = TURN_USER if mark == TURN_PIN and i else mark
            emit(_turn_heading(turn.heading, f"{m} {turn.speaker}"), piece)
    if pending:
        if out:
            h, t = out[-1]
            out[-1] = (h, f"{t}\n\n{pending}")
        else:
            out.append(("", pending))
    return out


def chunk_note(
    body: str, chunk_chars: int = 882, overlap: int = 180, min_chars: int = 120,
    chat_bursts: bool = True, turns: bool = False,
) -> list[tuple[str, str]]:
    """Heading-aware chunking. Returns [(heading_breadcrumb, chunk_text)].

    Each chunk stays within one section; long sections are split on paragraph
    boundaries with overlap. Tiny trailing pieces merge into the previous
    chunk. Title context is added later by embed_text_for_chunk, not here.
    Chat-layout sections (speaker-prefixed paragraphs, e.g. chat imports)
    additionally get focused speaker-burst chunks on top of the packed ones
    · multi-granularity, see _chat_burst_chunks.

    turns=True: a human–AI chat note (parse_turns) is chunked by TURN instead
    (chunk_turns) · every other note takes the path below, byte-identical to
    turns=False.
    """
    if turns:
        layout = parse_turns(body)
        if layout is not None:
            return chunk_turns(layout, chunk_chars)
    chunks: list[tuple[str, str]] = []
    for sec in split_sections(body):
        plain = render_plain(sec.text)
        if not plain:
            continue
        sec_paras = re.split(r"\n\n+", plain)
        if chat_bursts and _is_chat_section(sec_paras):
            chunks.extend(
                (BURST_HEADING, t)
                for t in _chat_burst_chunks(sec_paras, chunk_chars, overlap))
            # fall through: the packed layer is still indexed below
        if len(plain) <= chunk_chars:
            chunks.append((sec.heading, plain))
            continue
        paras = sec_paras
        buf = ""
        for p in paras:
            if buf and len(buf) + len(p) + 2 > chunk_chars:
                chunks.append((sec.heading, buf.strip()))
                tail = buf[-overlap:] if overlap > 0 else ""
                buf = (tail + "\n" + p) if tail else p
            else:
                buf = f"{buf}\n\n{p}" if buf else p
            # a single paragraph can still exceed the limit: hard-split it
            while len(buf) > chunk_chars * 1.5:
                cut = buf.rfind(" ", max(chunk_chars - 200, 1), chunk_chars)
                cut = cut if cut > 0 else chunk_chars
                chunks.append((sec.heading, buf[:cut].strip()))
                # cap the carried overlap so the loop always makes progress,
                # even with pathological overlap >= chunk_chars configs
                back = min(overlap, cut // 2)
                buf = buf[cut - back:]
        if buf.strip():
            if chunks and chunks[-1][0] == sec.heading and len(buf.strip()) < min_chars:
                prev_h, prev_t = chunks[-1]
                chunks[-1] = (prev_h, prev_t + "\n\n" + buf.strip())
            else:
                chunks.append((sec.heading, buf.strip()))
    return chunks


def embed_text_for_chunk(title: str, heading: str, text: str,
                         tags: "list[str] | None" = None) -> str:
    """Contextualized text sent to the embedder (title/heading breadcrumb,
    optionally the note's tags). Only the EMBEDDED text carries this context;
    stored/displayed chunk text stays the note's own words. Changing the
    shape changes every embed-cache key, so Engine.embed_signature() must
    change with it (cfg.embed_context does both)."""
    ctx = title if not heading else f"{title} > {heading}"
    if tags:
        ctx += "\n" + " ".join("#" + t for t in tags[:8])
    return f"{ctx}\n\n{text}"

# Changelog

All notable changes to Lemory. Dates are the merge date of the release.

## Unreleased

- **Cloud answers read up to 40 chunks (was 20).** At 20, the chunk cap
  ended the context before the 40,000-char budget did (about half the
  chars went unused). The char budget is unchanged, and the first 20 chunks
  are the same as before. Questions that ask for exact wording, and local
  models, keep 8 chunks / 14,000 chars. Input tokens per cloud answer
  roughly double (HERB dev mean context 17.8k → 28.9k chars). Measured
  after the held-out run, on dev only, with a Haiku answerer and a Haiku
  grader: HERB (n=51) .44 → .54 (22 better, 11 worse, 18 tie); EngramaBench
  Korean (n=60) .75 → .77 (3 better, 2 worse), i.e. flat.
- **List questions are never narrowed.** Widening for list and count
  questions (`adaptive_list_k`) used to cap the depth at 24 even when the
  base depth was higher, so a list question could see fewer chunks than a
  plain lookup. Widening now only ever adds.
- **Entity cards on for cloud answers.** When a cloud model answers
  (Claude, Gemini, OpenAI's API), a hit that names another note by its exact
  title or ID (`CUST-0079`, a person note) now gets that note appended as a
  labelled card (`entity_cards_cloud`, default on; `entity_cards` still
  forces cards for every model). Card slots now rotate across note folders
  (`entity_cards_mix_kinds`): in work chat every message names its author,
  and person cards used to take every slot, so the customer a bug report
  named once, whose card holds the company, never got one. Up to 24 cards
  (`entity_cards_max`, was 8) inside the cards' own budget share. Measured on
  HERB dev (Haiku answerer and grader, n=14, directional): .45 → .60,
  company questions 0 → .70. Local models keep cards off.
- **EngramaBench, Korean.** `benchmarks/suite2026/ds_engrama_ko.py` loads a
  local Korean machine translation of EngramaBench (same ids and gold, split
  mirrored on the English set's personas). The translation itself is not
  distributed.
- **Answers without an API key, set up in the console.** Settings › 모델 ›
  답변 연결 takes an Ollama or LM Studio address, tests it by listing its
  models (nothing is generated), and applies it at once: only the answer
  client is rebuilt, the loaded embedder stays (`POST /api/answer/probe`;
  `openai_llm_model` is now a console setting). Windows is no longer told to
  `pip install "lemory[llama]"`, which needs a compiler there. The 묻기
  screen's "설정에서 연결하기" link now opens that section.
- **묻기 threads are kept.** Each answered turn is appended to one session
  note per thread in `chats/` (`<date> 묻기 <id>.md`, same
  `assistant_log_sessions` toggle), citations turned into wikilinks. ask()
  never cites those notes (`ask_skip_ask_logs`): an answer must not vouch
  for itself. Search still finds them.
- **`[[folder/note]]` links resolve.** Obsidian's path link format now makes
  graph edges and is no longer reported as a broken link (a trailing path
  two notes share resolves to neither).
- **One `lemory doctor`.** Two commands had the same name and the fuller one
  was never reached; they are merged (vault, index integrity, search probe,
  FTS5, embedder, Kiwi, answer model). It no longer sends a billed "ping" to
  the answer model; it reads who answers instead.
- **Rename aliases.** A stated rename ("renaming the product from X to Y",
  "Y (formerly X)", "X에서 Y로 이름 변경") lets a query naming one side search
  the other as a fused variant (`rename_aliases`, on; zero LLM). Retrieval
  only, dev, same snapshot off → on: HERB nDCG@10 .463 → .498 (person
  questions .394 → .462); EngramaBench en/ko, LongMemEval en/ko and ko_rag
  unchanged.
- 묻기 no longer lists the same note twice with the same excerpt (an
  index-time metadata chunk is folded into the note's row unless cited).
- **First held-out numbers.** With the tree frozen at `d4cf35f`, the
  held-out halves of EngramaBench, its Korean translation and HERB were
  answered and graded once (Haiku answerer + Haiku grader, self-measured):
  .83 (n=90), .84 (n=90) and .46 (n=46), against dev .85, .70 and .60.
  The other held-out halves stay unspent. BENCHMARKS §15.

## 0.4.0 · 2026-12-05 · Claude answers, a Korean second brain, a rebuilt console, public memory suites

**What a 0.3.0 user gets.** Answers can come from Claude (Haiku by default)
or any OpenAI-compatible local server, picked separately from the embedder.
The vault gains the second-brain verbs a person uses daily (`today`,
`capture`, `review`, `import`) plus exact-match `grep`/`read` for agents.
KakaoTalk exports, 한글 HWP/HWPX documents and web pages come in as plain
notes. The console was rebuilt from scratch on Meta's Astryx design system.
Retrieval defaults were re-tuned on a new evaluation suite of public memory
and Korean retrieval sets, and the December numbers are published with their
limits (BENCHMARKS §15). Indexing still makes zero LLM calls.

### Upgrading from 0.3.0

- **The first index after upgrading makes one full pass.** The indexed text
  rendering changed (identifiers keep `_`, Unicode inline tags, `**굵게**을`
  with a particle attached is stripped like any bold), so every note is
  re-parsed once. Chunk text that comes out identical reuses its cached
  embedding; only chunks whose rendered text changed, and human–AI chat notes
  (now chunked by turn, below), are embedded again. Notes are never touched.
- **Full-text row upgrade.** Indexes that already have the current rendering
  but older full-text rows get those rows rewritten once from the stored
  chunks (Latin words glued to Hangul, below): no file is read and nothing is
  re-embedded. Measured on a 940-note vault: 7.2 s, second pass 1.0 s.
- The index DB now carries a schema version (`PRAGMA user_version`) with
  ordered migrations; `lemory up`/`serve` say so when they upgrade an old
  index, and when a corrupt DB was moved aside (`lemory.db.corrupt`) and
  rebuilt.
- **Python 3.10 is no longer supported** (3.11+).
- The console's 묻기 screen does not write conversations into `chats/` as
  the 0.3.0 assistant view did; type `/기억 …` there to keep something. The
  `POST /api/assistant/chat` endpoint and the memory proxy still log sessions.
- `lemory ask --deep` means something different now (below).
- Changed defaults: `rrf_k` 60 → 10, `w_temporal` 0.35 → 0.7,
  `chat_turn_chunking`, `temporal_open_end` and `standing_max = 2` on; the
  default Gemini answer model is `gemini-3.6-flash` (fallback
  `gemini-3.5-flash-lite`) and the default OpenAI one `gpt-6-luna`.

### Answers & models

- **Claude as the answer model** (`providers/claude.py`, official `anthropic`
  SDK, streaming). New `llm_provider = auto | anthropic | gemini | openai |
  local | none` chooses who answers independently of who embeds. In `auto`,
  an Anthropic key (`ANTHROPIC_API_KEY`, `LEMORY_ANTHROPIC_API_KEY` or
  `~/.lemory/env`) makes Claude answer unless `provider` is pinned to
  gemini/openai; embeddings stay where they were (local unless a Gemini or
  OpenAI key selects that provider, as in 0.3.0). `anthropic_llm_model` defaults to
  `claude-haiku-5-5`. `none` = search-only.
- **Any OpenAI-compatible server for answers** (`openai_base_url`: Ollama,
  LM Studio, llama-server). This is the no-compiler local route, including
  Windows, where llama-cpp-python ships no wheels.
- **Provider-aware evidence budget**: `ask_k` / `ask_context_chars` 0 = auto,
  i.e. 20 chunks / 40,000 chars for a cloud answer model, 8 / 14,000 for a
  local one, and 8 / 14,000 everywhere for questions that ask for exact
  wording. `lemory ask --k` defaults to this.
- **Standing instructions**: preferences and instructions the user stated in
  a human–AI chat ("앞으로는 존댓말로", "I prefer …") are detected at index
  time; `ask()` leads its context with at most `standing_max` (2) of them
  whose similarity to the question is at least `standing_min_sim` (0.6).
- The answer instruction now asks the model to tailor advice to what the
  notes say about the user's own situation and preferences.
- **`ask --deep` rewritten** (`retrieval/deep.py`): the answer model may ask
  for up to `deep_rounds` (3) rounds of `search` / `grep` / `read` / `links`
  from a closed JSON protocol before answering, capped at `deep_max_chars`
  (16,000). It replaces 0.3.0's sub-question decomposition. Off unless
  requested; its answer quality has not been measured yet.
- **Entity cards** (`entity_cards`, off): a hit that names another note by
  its exact title or alias (an ID, a person) gets a short card of that note
  appended. Off because on the dev sets it only moved a few lookup questions.
- **Follow-ups** carry the subject of earlier turns and of the titles the
  previous answer cited, without an LLM; `followup_rewrite` (off) spends one
  call on a rewrite instead.
- `--as-of YYYY-MM-DD` for `search`/`ask` (and `as_of` on MCP) reads
  relative dates ("지난주", "yesterday") against that day; `--json` on both.
- Optional ONNX cross-encoder reranker (`reranker_backend = "onnx"`,
  bge-reranker-v2-m3 int8 via fastembed, `pip install "lemory[reranker]"`).
  Still off: on the dev sets it was mixed (more gold notes, fewer evidence
  turns) at roughly 80x the CPU search latency.
- `local_embed_model = "nlpai-lab/KURE-v1"` is available as a 1024-d int8
  ONNX option (about 721 MB); the default stays
  `dragonkue/multilingual-e5-small-ko-v2`. Switching re-embeds cleanly.

### Retrieval

- **Chat turn chunking**: human–AI chat notes (imports, assistant and proxy
  logs) are chunked by turn, so a long assistant reply never shares a chunk
  with the short user turn it answers; human–human chats (KakaoTalk) keep the
  burst chunking. Related knobs: `turn_role_prior` 0.15 (lift for the
  user's side unless the question is about what the assistant said),
  `chat_cap_scale` 40 (long session logs may contribute more hits).
- **Breadth questions** (count / order / compare / summarize) keep the
  result list note-diverse (`aggregate_note_cap`, `aggregate_search_heads`
  0.7, `aggregate_ask_heads` 0.5). Deterministic multi-query
  (`multi_query`) exists but is off: it did not win on these sets.
- **Temporal**: `w_temporal` 0.35 → 0.7; an explicit window now covers notes
  dated from its start up to the reference time (`temporal_open_end`);
  `temporal_leg_rank` chooses the window list's order (default `recency`);
  `asof_cutoff` (off) hides notes dated after the reference day.
- Fusion: `rrf_k` 60 → 10; the typo-repaired query joins the original BM25
  ballot instead of voting twice; lexical weight scales with query length
  (`lexical_len_ref`).
- **`lemory grep` / `lemory read`** (and `grep_notes`, `/api/grep`,
  `/api/read`): exact-match search over the raw text of indexed notes with
  1-based line numbers, and line-range reads that use the same numbering.
  Regex is opt-in and limited to a safe subset. Notes excluded from the
  index (`lemory: false`, excluded folders) stay invisible.
- Every default above was picked on the suite2026 dev split and re-checked
  by switching it off (BENCHMARKS §15).
- Local embedding batches of 32 instead of 256: identical vectors, far lower
  peak memory on long chunks (about 2.5 GB instead of 10.8 GB in the case
  measured).

### Korean handling

- **Encodings**: notes saved as CP949 ("ANSI" Notepad), UTF-16 or UTF-8
  with BOM are decoded correctly (`textio.py`) instead of indexing as
  replacement characters.
- **NFC everywhere**: titles from macOS (NFD) filenames are normalized, and
  an index holding NFD text is normalized once.
- **Latin words glued to Hangul** (`Tom이었어`, `API를`) are also indexed
  and queried bare, and typo repair no longer "fixes" them.
- Inflected words (`도입했을`, `침대의`) are no longer treated as typos
  (`typo_stem_guard`).
- **Title matching for the console** (`retrieval/hangul.py`): chosung only
  (`ㅎㅇㄹ`), mixed, a half-typed last syllable, spacing and jamo-level typos
  all find the note.
- Optional Kiwi morpheme leg (`pip install "lemory[ko]"`, `morph_leg`),
  additive to the bigram index, seeded with the vault's own titles, aliases
  and tags. Off by default: it did not win on these sets.

### Ingestion

- **KakaoTalk exports** → one note per room per day (`lemory import kakao`,
  console 받은함, `POST /api/import/kakao`): Android / iOS / PC `.txt` and PC
  `.csv`, 오전/오후 edge cases, system lines dropped, media kept as markers,
  UTF-8 / BOM / UTF-16 / CP949. Re-importing is idempotent; a day you edited
  is left alone. `--room`, `--me`, `--dry-run`.
- **한글 documents** → Markdown inbox notes (`lemory import file`,
  `POST /api/import/file`): `.hwpx` with the standard library (headings from
  paragraph styles, tables in order), legacy `.hwp` 5.0 with
  `pip install "lemory[hwp]"`. The original is kept next to the inbox;
  encrypted or distribution documents are refused with a message; zip-bomb
  and entity-expansion guards. `.txt` / `.md` work too.
- **Web clipping** (`lemory capture --url`, MCP `capture`, console): the
  readable part of a page becomes Markdown (standard library only, Naver blog
  posts handled). http(s) only, size and time caps, and URLs that resolve to
  private or loopback addresses are refused unless
  `capture_allow_private_urls`. A failed fetch still keeps the link.

### Second-brain features (`brain/`)

- **`lemory today`** (MCP `today`, console 오늘, `GET /api/today`): the daily
  note (`daily_folder` 일지, `daily_format`) plus a zero-LLM briefing: open
  loops (unchecked tasks from the last 30 days, open errors, open cases' next
  steps), on this day, notes worth resurfacing, recent AI writes. `--open`
  creates the daily note.
- **`lemory capture`** (MCP `capture`, console ⌘J): drop text or a URL into
  the inbox (`inbox_folder` 받은함) with zero-LLM filing suggestions
  (folder, tags, links, possible duplicates); file or discard it later.
- **`lemory review`** (console 복습): pending AI writes, conflicts, broken
  links and spaced recall cards (SM-2-lite; anchored notes and
  fact/decision/procedure/preference/belief fragments are enrolled
  automatically, any note with `--track`). `--go` grades card by card.
- Memory inspector, backlinks with sentence context and unlinked mentions,
  graph JSON and the agent's-eye note view (abstract / overview / full with
  token estimates) for the console (`/api/memories`, `/api/mentions`,
  `/api/graph`, `/api/note_view`).

### Console

- **Rebuilt** as a React app on Meta's Astryx design system
  (`@astryxdesign/*`, MIT) with a CodeMirror editor. The built bundle ships
  inside the wheel (`interfaces/console/dist`); its sources live in `web/`
  and are not packaged. The 0.3.0 single-file console is only served when
  the bundle is missing.
- Screens: 오늘 · 받은함 · 노트 · 묻기 · 복습 · 기억 · 그래프 · 설정.
  ⌘K palette, ⌘J quick capture, `G` + letter go-to chords, Alt 1…8, `?`
  for the sheet; shortcuts keep working with the Korean IME on. Old
  bookmarks (`#/overview`, `#/knowledge`, `#/search`, `#/assistant`,
  `#/health`) redirect.
- First run: an onboarding flow with live index progress; the server
  answers at once while the first index runs in the background.
- 묻기 streams answers with sources, `/검색` and `/기억` commands, voice
  input and read-aloud when `lemory[assistant]` is installed.
- 기억 › 활동 is the AI read/write timeline with per-client counts and undo
  for AI writes. 설정: 볼트 · 모델 · 검색 · 연결된 AI · 화면 (theme,
  density) · 정보.

### MCP & HTTP

- MCP tools 20 → 23: **`grep_notes`**, **`capture`**, **`today`**.
  `search_notes` gains `response_format` (concise excerpts by default),
  dates and `as_of`; `ask_notes` gains `deep` and `as_of` and returns a hint
  instead of failing when no answer model is set; `read_note` echoes
  `first_line` and refuses private notes. Tools sync incrementally and never
  wait on an embedding model that is still loading.
- **MCP over Streamable HTTP at `/mcp`** on `lemory serve` (needs the `mcp`
  extra), behind the same host guard and token auth as the rest of the
  server. `lemory mcp` (stdio) is unchanged.
- New routes: `/api/search`, `/api/grep`, `/api/read`, `/api/suggest`,
  `POST /api/ask/stream`, `/api/system`, `/api/today`, `/api/capture`,
  `/api/inbox*`, `/api/import/*`, `/api/review*`, `/api/memories`,
  `/api/graph`, `/api/mentions`, `/api/note_view`, `/api/index/progress`.
  `POST /ask` takes `deep`, and `k` is optional.
- **CSRF guard**: a POST/PUT/PATCH/DELETE carrying a foreign `Origin` gets
  403 (`allowed_origins` to extend); requests without an Origin (CLI, MCP,
  scripts) pass. **Streaming body caps** (8 MB API, 50 MB imports, 25 MB
  speech). Console static files are served through a hardened path check.
- The settings API accepts `llm_provider`, `anthropic_llm_model`,
  `openai_base_url`, `local_embed_model`, `reranker`, `reranker_backend`,
  `ask_k`, `ask_context_chars`, `entity_cards`, `deep_rounds`,
  `daily_folder`, `daily_format`, `inbox_folder`. API keys are never
  accepted over HTTP.

### First-run robustness

- `lemory up` handles a missing folder (asks, or `--create`), a file instead
  of a folder, a read-only folder, a port already taken (by Lemory for the
  same vault: prints the URL and exits 0; otherwise suggests a free
  `--port`), and never rewrites an existing `lemory.toml`. The on-device
  answer prompt now defaults to No. Serving, the first index runs in the
  background.
- An embedding model that is still downloading, or cannot load (offline,
  proxy, disk), never blocks: notes index lexically first and vectors are
  back-filled once it loads (`embed_load_wait`, `embed_query_wait`,
  `embed_retry_seconds`).
- Fixed in the clean-install rehearsal: `lemory --help` crashing on a piped
  cp949 console; `ask` crashing on notes with bracket markup like `[/INST]`
  and swallowing `[llama]` in the install hint (Windows paths with `[...]`
  folders printed wrong for the same reason); `doctor` silently creating a
  missing vault folder; `doctor`/`restore` crashing on a malformed
  `lemory.toml`; tracebacks when the index DB is locked by another process
  or read-only (now a Korean "what happened, what next" message;
  `LEMORY_DEBUG=1` shows the traceback).
- `lemory up` recognizes an Anthropic key: with only `ANTHROPIC_API_KEY` set it
  used to announce a keyless start and offer the on-device model; it now
  reports Claude answers with local search. `--key` stores a key starting
  with `sk-ant-` as the Anthropic key (anything else is still the Gemini key).
- **Live sync fix**: the file watcher is armed before the catch-up index, so
  a note saved in that window is no longer missed.
- `lemory daemon start` recognizes a daemon that is already running and
  adopts the child process a Windows venv launcher spawns; `restore` uses
  tarfile's `data` filter where Python provides it.
- Verified in the rehearsal (clean venv, offline wheel install, empty home,
  no keys): empty vault, Korean vault and file names, cp949 / BOM / empty /
  5 MB notes (40,006 chunks indexed in 213 s), missing embedding model
  offline (keyword search), an interrupted index resuming, the console
  serving. Not exercised: `lemory mcp` over stdio, daemon start/stop, the
  `pdf` / `llama` / `assistant` extras.

### Packaging

- `requires-python >= 3.11` (classifiers 3.11 to 3.13; `tomli` dropped).
- New base dependency `anthropic>=2.17,<3`.
- New extras: `hwp` (olefile), `ko` (kiwipiepy), `reranker` (fastembed>=0.5);
  `mcp` now requires `mcp>=1.30,<2`.
- The console bundle ships in the wheel and the sdist.
- Entry point `lemory = "lemory.interfaces.cli:main"` (fixes the output
  encoding before any parsing; `python -m lemory` uses it too).
- Dockerfile: `python:3.13-slim`, runs as an unprivileged user (uid 10001),
  installs the `mcp` extra; pass `ANTHROPIC_API_KEY` (or `GEMINI_API_KEY`)
  for answers.
- CI: Linux on 3.11 / 3.12 / 3.13 plus a Windows 3.13 leg, `PYTHONUTF8=1`,
  with the `mcp` extra. At release the suite was run on Windows only (864
  passed, 3 skipped, both with and without `-X utf8`); the Linux legs had not
  run on this tree yet.

### Evaluation suite (`benchmarks/suite2026`)

- One harness for public memory and Korean retrieval sets: LongMemEval-S,
  a pooled Korean translation of LongMemEval, EngramaBench, BEAM, HERB,
  LoCoMo, MEME, MemoryAgentBench, MTRAG, Surromind rag-qa-benchmark-ko,
  AutoRAG, Ko-StrategyQA. `download.py` → `prepare.py` → `splits.py` →
  `run.py` → `score.py`, plus `answers.py` for the answer stage.
- Datasets are fetched by the user and never redistributed: the repo holds
  only loaders and id manifests with source, revision and hashes (several
  sets are non-commercial, e.g. HERB and LoCoMo are CC BY-NC 4.0).
- Every set has a dev / held-out split by conversation or source document;
  the defaults were tuned on dev only and the held-out halves are unspent.
- Results (Haiku answerer + Haiku grader, dev split, small n) are in
  BENCHMARKS §15, with what is weak.

### Earlier work in this release

Merged between 0.3.0 and the December work above and listed as "Unreleased"
until now. Figures in these entries describe the engine at the time; where
a default changed since, the sections above state the current value.

#### repositioned: the context database for AI agents, on real files

The market converged on the category ByteDance's OpenViking named: "context
database" (filesystem paradigm, tiered L0/L1/L2 loading, memory+skills
unified). We cloned their monorepo, read the engine at source level, and
repositioned Lemory into that category with the differentiator only we can
claim: **the filesystem is real.** Full analysis in docs/COMPETITIVE.md.

- **Repositioning**: README (ko/en) hero + pyproject rewritten around
  "컨텍스트 데이터베이스 · 가상 파일시스템이 아니라 진짜 파일로": memory,
  knowledge and skills as one file system; tiered loading; measured
  retrieval; observability; self-evolution. Positioning one-liner updated.
- **Tiered context loading (L0/L1/L2), LLM-0**: `read_note` gains
  `level=abstract|overview|full` (MCP/HTTP), plus a `context_tree` MCP tool
  / `lemory tree` / `GET /api/tree`: the vault as a browsable tree with
  one-line L0 abstracts per note. Where OpenViking GENERATES tiers with an
  LLM at write time (and degrades to embedded "[not ready]" placeholders
  without one, verified at source), Lemory DERIVES them deterministically
  at read time: zero LLM calls, zero drift, nothing to go stale.
- **Korean-filename NFC normalization** (their real-FS hazard list, absorbed
  as a fix): new notes, rename destinations, and save_memory titles are born
  NFC, so a macOS(NFD)-synced vault never grows byte-different twins of the
  same 한글 title; existing NFD files stay reachable.
- Source-level findings recorded (README-vs-source gaps): tiered system is
  LLM-required, recursive retrieval only runs when a reranker is configured,
  trace events are defined but never emitted, AGPL + unconditional
  volcengine SDK dependency, Korean as fallback-only language
  (`_PRIMARY_LANGUAGES = {"zh-CN", "en"}`), bundled local embedder is
  Chinese-tuned. Their LoCoMo harness is pluggable at the CSV boundary
  (same-harness roadmap alongside Hindsight's LongMemEval).
- MCP tool count 19 → 20; tests for tiered views, context tree, HTTP
  surfaces, and NFC roundtrips.

#### hard-benchmark proof: full LongMemEval re-run on HEAD

The rework above re-proven on the hardest full-set benchmark we run:
LongMemEval_S cleaned, **all 470 evidence-bearing questions**, zero API
calls (BENCHMARKS §7d). Row-level compare vs the previous record: all@5
**0.9043 identical**, any@5 0.9851 (+0.2pp), all@10 0.9255 (+0.2pp), with
exactly 2 per-question flips out of 470. No regression from the belief
type, temporal 4th leg, date operators, NFC, tiered loading, or the #17
HTTP contracts, verified per row rather than asserted. The temporal leg is
confirmed zero-effect on this set by design (it fires on explicit
time-window intent, which LME's English phrasing doesn't trigger). Guard
benches (RoleMemQA clean/messy, AgentMemQA) re-measured stable on the same
HEAD. Harness hardening from the run: shard-parallel workers, a
cross-question shared embed cache (unique chunks embed once per run),
per-worker ONNX thread caps, and a gate preventing partial runs from
overwriting canonical results. Hindsight same-harness head-to-head now also
lives in BENCHMARKS (§0 row + §4j).

#### measured head-to-head: Lemory vs Hindsight, same harness

Proof over prose. Hindsight 0.9.0 (pip) on the shared Korean harness:
KorQuAD 113 real paragraphs · 120 human questions · recall@1 · end-to-end
p50 · both sides fully local and LLM-free (Hindsight in its OWN officially
supported no-LLM mode: LLM_PROVIDER=none → chunks retain, embedded pg0
Postgres). Five configs swept, steelman included:

| system | recall@1 | p50 |
|---|---|---|
| Lemory keyless hybrid (e5-ko) | 0.983 | 40.4 ms |
| Lemory fast (no embedding) | 0.967 | 6.9 ms |
| Hindsight default (bge-en + ms-marco CE) | 0.142 | 7,000 ms |
| Hindsight best (ONNX multilingual-e5 + CE off) | 0.233 | 59.4 ms |

Findings recorded in docs/COMPETITIVE.md: the English cross-encoder pins
recall at 0.142 regardless of embedder (three configs converge identically)
while costing ~7 s/query on CPU; even their best supported multilingual
config loses 4.2x to our hybrid and 4.1x to our embedding-free fast path;
their ST "local" provider skips e5 query/passage prefixes (0.225 vs 0.233
on the prefix-correct ONNX path); their BM25 arm is whitespace +
to_tsquery('english') → zero signal for Korean. Reproduce:
benchmarks/run_hindsight_korean.py · results in
benchmarks/work/results_hindsight_korean.json. Scope honestly labeled:
this measures the retrieval axis; their LLM-extraction/LongMemEval axis
still awaits the same-harness adapter (roadmap).

#### Hindsight source-level pass: temporal leg · trail cap · merge rules

Cloned the monorepo and read the engine (75k lines) across four parallel
sweeps: corrections and a second absorption round, all LLM-free:

- **Correction recorded**: current Hindsight source has DELETED the opinion
  fact type and confidence_score column (migration; CHECK now allows
  world/experience/observation; proof_count fills the role at ±5% rerank
  weight). Our `belief` remains the only live implementation of the design
  their blog/paper describe.
- **Temporal as a candidate-generating 4th leg**: explicit-window queries
  ("지난주에 뭐 했지", "5월 회의") now feed in-window docs into RRF as their
  own list (`w_temporal` 0.35, works in fast mode too, no embedding cost).
  Boost-only recency could never surface a window note the lexical/semantic
  legs missed; now it surfaces. Vague "요즘" stays boost-only by design.
- **Belief trail cap 50** with an elision marker (their unbounded-JSONB
  256MB incident, avoided by construction; marker never double-counts).
- **Consolidation merge rules** in scene/persona prompts: NO COMPUTATION
  ("2 dogs" + "a dog named Rex" ≠ 3 dogs), PRESERVE event history in 전개,
  latest-statement-supersedes.
- **Degenerate fragment guard**: remember() rejects content with no
  letter/digit/Hangul (the "..." retry-loop accumulation).
- Their defects found at source (documented, not replicated): temporal-arm
  sort is a no-op (nonexistent field), token budget counts text only, no
  query typo repair, zero Korean (vs 1,819 lines of Chinese temporal rules).
- Harness fact: their LongMemEval runner needs only a 4-method duck-typed
  adapter to test Lemory; same-harness comparison path secured (roadmap).

#### Hindsight absorbed: belief fragments · time-range operators

Head-to-head with [Hindsight](https://github.com/vectorize-io/hindsight)
(Vectorize's benchmark-armed agent memory · LongMemEval SOTA claims). Full
analysis in docs/COMPETITIVE.md; what it taught us shipped immediately:

- **`belief` fragment type** (their opinions network, vault-shaped): the
  eighth type, carrying `confidence` (0-1, default 0.6) in frontmatter ·
  evidence types (fact 등) deliberately carry none; that absence IS the
  evidence-vs-inference separation. Re-remembering a belief with the same
  title REVISES the note in place: new statement on top, confidence updated,
  the superseded statement appended to a `## 변천` trail (accumulates, never
  overwrites · readable history in Obsidian). Threaded through CLI
  (`--confidence`), HTTP, and MCP; recall rows expose `confidence`.
- **`after:` / `before:` operators** (`since:`/`until:` synonyms) · the one
  of Hindsight's four recall strategies we lacked as an explicit control.
  YYYY / YYYY-MM / YYYY-MM-DD with period-inclusive bounds
  (`after:2026-07 before:2026-07` = exactly July), filtering on doc_date
  (frontmatter date > filename date > mtime). Works identically in CLI, web
  search, and MCP recall; a bare range is a scoped listing.
- NOT taken (documented with reasons): LLM-extraction retain (0-LLM indexing
  is our reason to exist), canonical-entity service, Postgres stack. Their
  other three recall strategies (semantic/BM25+RRF/graph + cross-encoder
  rerank) we already had.
- Honest limits: their LongMemEval numbers are not yet reproduced on our
  harness (roadmap) · no superiority claim on that axis until same-harness.

#### gap audit vs Tolaria: trash bin · drag-move · saved views

An honest re-audit of "did we really absorb them?" found three console gaps
that couldn't be excused as editor-only territory. All three closed:

- **Trash bin with restore**: `.trash` was a one-way street (files moved,
  origin forgotten, no UI). Now a meta-table remembers each file's home
  folder; the 지식 tree gets a 휴지통 section listing entries (origin, age,
  size) with 복구 (back to its home folder · never clobbers, suffixes on
  conflict) and 영구 삭제 (the only destructive verb in the write surface,
  path-guarded to never reach outside `.trash`). Engine verbs
  `list_trash`/`restore_note`/`purge_note` + HTTP `/api/trash{,/restore,/purge}`.
- **Drag a note onto a tree folder to move it** · rename under the hood, so
  both paths reindex and wikilinks keep resolving; drop-target highlight,
  same-folder no-op.
- **Saved views** (Tolaria's Saved Views, console-sized): bookmark the
  current folder/tag/filter/sort as a named view pinned at the top of the
  tree · click applies, × deletes, persisted per browser.
- Fixed live: `.prop-new { display:flex }` was overriding the `[hidden]`
  attribute, showing the add-property inputs uninvited.
- docs/COMPETITIVE.md Tolaria section updated with the console-shell absorb
  table and the (still deliberate) non-absorptions.
- Verified in-browser: delete → bin shows origin → restore lands back in
  리서치/ → drag-move to 회의록 confirmed on disk → view save/apply/delete.
  JS errors 0; engine/HTTP tests added (roundtrip, no-clobber restore,
  purge guard).

#### property inspector · list snippets · palette chord fix

- **Frontmatter property inspector** (본문 탭 상단): flat `key: value` /
  `key: [list]` frontmatter renders as an editable panel · click a value to
  edit inline, tag lists are chips with ×-remove and a +input, `+ 속성` adds
  a new key (comma value → list). Saves go through the same optimistic-
  concurrency PUT as the editor (409 on disk conflict) and round-trip the
  YAML byte-cleanly. Nested YAML we can't round-trip safely stays as the
  read-only folded block · the inspector never guesses.
- **Note list snippets**: every row now carries a one-line content preview
  (first real chunk, headings/frontmatter stripped, server-side in
  `doc_overview_rows`) · scanning the list stops requiring opening notes.
- **⌘K/Ctrl+K fix** (found live): the palette chord was bound in TWO keydown
  handlers, so one keypress opened and instantly closed it, on every OS.
  The SHORTCUTS table is now the only owner (and toggles).
- Verified in-browser end to end: add/edit/remove property → disk YAML
  checked → cleanup; snippet rows on all 11 notes; Ctrl+K opens. JS errors
  0; 494 tests pass (new store-level snippet test included).

#### design system v2: the console gets a real visual language

A token-first redesign of the whole console (app.css rewritten around a
single ramp) · every color, size, shadow and motion now comes from :root
tokens, so components stop inventing values and both themes derive from the
same semantics.

- **Tokens**: layered graphite palette (chrome darker than canvas, cards
  above both), hairline rgba borders, semantic hue set (ok/warn/danger/info/
  purple/teal/pink + soft variants) that chips, badges and link-kinds all
  share, type scale (10.5–26px), elevation levels (card sheen + e1–e3),
  motion tokens, and a global `:focus-visible` ring for keyboard users.
- **Note detail header**: restructured to a desktop-app pattern · breadcrumb
  + actions on top, 20px title, meta line with inline tags, and **underline
  tabs** instead of a pill group. The whole header is **sticky** inside the
  pane, so title/tabs stay in reach on long notes (TOC scroll-spy verified
  against it).
- **Sidebar**: brand mark in a lemon tile, active nav with surface+sheen,
  hover reveals each view's ⌘n shortcut (data-kbd), footer reorganized
  (palette hint, then watch-dot + theme toggle in one row).
- **Primary buttons** get a subtle gradient + inner highlight; inputs sit in
  inset wells; palette/overlays gained blur + pop-in motion; empty count
  chips vanish (`:empty`) instead of rendering as gray dots (found live).
- Light theme re-derived token-by-token (own scrollbars, shadows, hues).
- Verified hands-on across all 8 views + palette + both themes; JS errors 0;
  493 tests pass.

#### desktop-grade console shell: 하이라이트 편집기 · 리사이즈 · 상태바 · TOC

Closing the visible gap to desktop knowledge tools (Tolaria-class shells):

- **Syntax-highlighted editor**: the edit tab now colors markdown source ·
  headings, bold, inline/fenced code, `[[wikilinks]]`, links, tags, quotes,
  frontmatter. Zero libraries: a transparent-text textarea sits over an
  identically-metriced highlight layer; the textarea auto-grows instead of
  scrolling internally, so the two layers can never drift. Color-only tokens
  (no weight changes · bold shifts CJK fallback glyph widths and would
  desync the caret). Both themes get their own token palette.
- **Resizable columns**: drag the gutters between 계층/목록/본문 to set pane
  widths (clamped 180–420 / 230–540), persisted in localStorage, double-click
  to reset. Small screens and focus-editing override the custom widths.
- **Bottom status bar**: vault · 노트/청크/연결 counts · watcher dot ·
  마지막 색인 age · provider · version, refreshed on the existing 30s poll.
  Answers "is it alive, is it indexed" from every view.
- **본문 목차 (TOC)**: notes with 3+ headings get a sticky outline next to
  the body · click scrolls, scroll-spy highlights the section you're reading.
- **Clickable breadcrumb**: the note path renders as folder segments · click
  one to scope the note list to that folder (tree opens the branch).
- Verified hands-on in the browser (drag, type, click-through, both themes):
  highlight/textarea alignment measured at 0px drift, JS errors 0.

#### direct authoring: the console writes notes now, production-grade

The console stops being read-mostly · you author notes in it, like Almanac's
viewer-plus and Tolaria's editor, at web-console cost.

- **New note, folder-aware**: a `+` in the note list (and ⌘N) creates a note
  in the folder you're browsing and drops you in the editor.
- **Rename / delete** from the note detail header · rename moves the file
  and reindexes both paths (wikilinks target titles, so they keep resolving);
  delete trashes to `.trash` (recoverable). A new `human=True` path lets the
  user delete their OWN note through their OWN console · the AI-write trash
  guard (lemory_generated marker) still protects them from the *agent*, never
  from themselves.
- **Live preview**: edit tab is a split · markdown source left, rendered
  preview right, updating as you type (frontmatter folds, wikilinks click
  through). Toggle with the 미리보기 switch.
- **`[[wikilink]]` autocomplete**: type `[[`, get a title picker (↑↓ Enter),
  backed by `GET /api/titles`. No CDN, no editor library.
- **Focus editing**: entering the edit tab folds the tree+note-list so the
  editor+preview get the full width · found live: without it the preview
  column was ~230px and CJK wrapped to one glyph per line (unreadable). Also
  fixed the preview inheriting `.ed-col`'s flex, which laid its headings out
  as flex items.
- Backend: engine `write_note`/`rename_note`/`trash_note(human=)`/`read_note`
  facade verbs; HTTP `PUT /api/note`, `POST /api/note/rename` (409 on
  clobber), `POST /api/note/delete`, `GET /api/titles`. All browser-verified
  end to end (create → type → live preview → wikilink autocomplete → rename
  → delete), JS errors 0.

#### dogfood UX pass: touched every screen, fixed the friction

Walked all eight views + palette as a real user (screenshot → critique →
fix → re-verify), not a scripted check. What the walkthrough caught:

- **A live race crash** (`Cannot set innerHTML of null`): navigating away
  from 현황 mid-fetch hit a detached node · 4 times in one tour. All async
  overview fills now go through a `put()` guard that no-ops on a gone node;
  a test pins that they never regress to a bare assignment.
- **검색 empty state was a blank screen** · the one place a new user stalls.
  It is now a tutorial built from THIS vault: 3 rotating example questions,
  the real tag histogram (click to scope with `tag:`), the 5 most-recent
  notes (click to open), and an operator hint. Idle is the tutorial.
- **회상 list noise**: every plain note carried a meaningless "전체" type
  chip · the chip now shows only for real typed fragments.
- **현황 system card** dumped full absolute vault/DB paths (line-wrapped and
  ugly) · home-shortened to `~/…` with the full path on hover.
- **지식 empty pane** now shows `↑ ↓ 이동 · Enter 열기` so the keyboard
  navigation built last pass is discoverable instead of hidden.
- Re-verified live after each fix; JS errors 0 across the whole tour.

#### usability pass: shortcuts everywhere, nothing ever lost

- **Data-driven shortcuts + ? help**: one table drives the key handler AND
  the ?-overlay (Tolaria's command-manifest pattern, console-sized). ⌘1-8
  jump between the eight views, ⌘N creates an Untitled note and lands in the
  editor, ⌘K stays the palette, Esc closes overlays. Bare keys never fire
  inside text fields.
- **Keyboard-first knowledge list**: ↑/↓ (or j/k) walk the visible note rows
  with wrap-around and scroll-into-view, Enter opens the note · the mouse
  becomes optional.
- **Leave-flush**: switching tab/note or closing the page inside the 1.5s
  autosave window no longer loses the typing tail · tab switches AWAIT the
  flush (so the read view shows what you just typed), page unload uses
  fetch keepalive.
- **Daemon adopts no strangers** (found live, again): a stale server already
  on the port made `daemon start` report success while the new process died
  on bind. /health now reports its pid and start() verifies the responder IS
  its own child · a foreign pid fails loudly with "port in use by pid N".
- All five flows browser-verified end-to-end (keynav-open, ⌘4 graph, ?
  overlay open/close, ⌘N-to-editor, leave-flush), JS errors 0.

#### desktop-grade console: editor, wikilink nav, themes, graph

**The console stops being a dashboard and starts being a workspace** · the
Tolaria (Tauri/React desktop KB) UI was read at source level (504 component
tests, 145 e2e specs · the shortlist is in the commit) and codealmanac's
wiki viewer alongside; what fits a memory engine's console was absorbed, at
web-console cost instead of a desktop stack:

- **Note body + editor tabs** (지식 상세: 본문 | 편집 | 연결·색인). 본문 is
  rendered markdown from a small self-contained renderer (no CDN · headings,
  lists, task boxes, tables, fenced code, quotes, ==mark==, frontmatter as a
  folded block) with **clickable wikilinks** that navigate in-console. 편집
  is a real editor: ⌘S, Tab-indent, dirty state, **1.5s autosave debounce**
  (Tolaria's number), and **optimistic concurrency** · the mtime token from
  open travels back on save, a disk change under the editor 409s instead of
  being clobbered. Server side is one facade verb (`engine.write_note`) with
  path guard, git checkpoint, instant reindex, event-log entry.
- **⌘K create-from-query** (their quick-open affordance): a palette query
  matching nothing becomes the new note's title · Enter creates it and lands
  straight in the editor.
- **Light/dark theme toggle**, persisted, same semantic-token design system
  (one `:root[data-theme=light]` block · the variables were the theme system
  all along).
- **그래프 view**: the whole-vault interactive graph (`lemory graph`'s HTML)
  embedded as a console route (`GET /graph`).
- Backend: `GET /api/raw`, `PUT /api/note` (409 on stale token), engine verbs
  `read_note`/`write_note`. Everything browser-verified live: render →
  wikilink nav → edit → autosave → theme → graph, JS errors 0.
- Deliberately NOT absorbed (their desktop-app territory, our engine focus):
  BlockNote WYSIWYG, spreadsheets, whiteboards, multi-window. The console
  edits honestly in markdown source · Obsidian stays the rich editor.

#### production architecture: engine / daemon / interfaces, enforced

**The layers are now real, and a test keeps them real** (docs/ARCHITECTURE.md).

- **Engine facade:** ~30 verbs on `Engine` (remember/recall/resume_case/
  consolidate/extract_skills/context/persona/…) are now the ONLY way the
  CLI, HTTP server, MCP, proxy and hooks reach domain logic. Every deep
  `from ..ingestion/..retrieval import` in the interface layer was removed
  (40+ call sites), including the private-helper leak
  (`_safe_target` → `engine.safe_path`, `_has_module` → `config.has_module`).
- **tests/test_architecture.py:** four boundary rules that fail CI on
  violation · interfaces call only the facade, the engine side never
  imports interfaces, daemon.py stays process-level (talks HTTP like any
  client), no private names cross module lines. The checker caught a real
  leak on its first run.
- **lemory.assistant:** the conversation service extracted out of the HTTP
  handlers (remember-intent, anaphora repair, grounded-turn assembly,
  proxy preamble) · the /api/assistant/chat handler is transport only now,
  and any future surface (TUI, bot) reuses the same service.
- **`lemory daemon start|stop|status|logs`:** a managed background server
  with pidfile + liveness (stale pidfiles after crash/reboot are detected
  and cleaned, never trusted), startup failure surfaces the log tail in
  the error, SIGTERM-then-KILL stop (WAL keeps the DB safe). Verified
  live: start → healthy in ~1s → logs → stop.
- **GET /health:** liveness+readiness in one call (version, watcher,
  auto-consolidate, proxy readiness, index counts, uptime) · the daemon's
  probe target, and anyone's monitoring hook.
- Found live during the smoke test: loopback probes must bypass
  HTTP(S)_PROXY env vars (ProxyHandler({})) · in proxy environments the
  daemon looked dead while uvicorn was up.

#### competitiveness sweep: 103 review passes, 6 fixes (docs/REVIEW.md)

A full self-audit against the current market, item by item, with verdicts and
receipts · 72 fresh checkpoints plus the 31 regression-tested findings from
the previous passes. Ledger committed as docs/REVIEW.md. Fixed this pass:

- **Auto-consolidate (the #1 gap vs TDBAM's automatic pipeline):**
  `auto_consolidate = true` makes `lemory serve` promote new atoms up the
  pyramid on its own once they sit quiet for a few minutes · idle-debounce
  predicate unit-tested (burst→wait, idle→run, cursor→no-op), toggle read
  per tick so flipping it in Settings needs no restart, failures never kill
  the loop. Off by default: LLM spend stays an explicit opt-in.
- Scene naming: `general`/`undated` artifacts → `일반`, month tails stripped.
- Fully-local proxy documented: point `proxy_upstream` at Ollama's /v1 and
  the memory proxy runs with zero remote calls, model included.
- CLI Rich-markup injection: note titles/snippets in 4 more tables are now
  escaped (`[WIP] 설계` no longer breaks rendering).
- `proxy_capture`/`auto_consolidate` joined the console Settings (live PATCH).
- ROUTINE.ko: pyramid promotion added to the daily-routine doc.

#### every surface gets the pyramid: proxy, panel UI, skills

**The pivot finishes only when the new memory reaches every place agents
actually live.** Three TDBAM territories absorbed, verified end-to-end:

- **Memory proxy (their MemoryProxy):** `lemory serve` now exposes an
  OpenAI-compatible `/v1/chat/completions` (+`/v1/models`). Change a baseURL
  and any SDK/script/IDE plugin gets memory: the pyramid boot (persona +
  scene map) and this turn's hybrid recall are injected as a system message,
  and the exchange is captured as a `chats/proxy/` session note that the
  next consolidate promotes. Streaming passes through (capture re-assembled
  from SSE deltas best-effort). The upstream key comes from config only ·
  a client's Authorization header is never forwarded. Live-verified against
  real OpenAI: a vanilla API call answered "배포 포트 15000, 8080은 사내
  프록시" from vault memory, and the capture note landed.
- **Skill extraction (their Skill asset):** `lemory skills extract` / MCP
  `extract_skills` runs finished cases (zero open errors) through their
  acceptance gate · recurring task class, executable by a stranger,
  transferable steps, otherwise write NOTHING. Passing cases become
  `스킬/<kebab-name>.md` with When-to-use/Workflow/Pitfalls sections,
  case-bound for incremental updates ("변경 없음" respected). Gate verified
  live: a thin 2-fragment case was correctly judged 없음 by the real model.
  Keyless mode extracts nothing by design · the judgment IS the feature.
- **Panel UI (their MemoryPanel):** the console 기억 view now shows the
  whole pyramid · persona card (L3), scene list with heat (L2), anchors,
  cases, skills, plus a "피라미드 통합" button that runs consolidate and
  reports what moved. New HTTP surface: `/api/persona`, `/api/scenes`,
  `/api/skills`, `POST /memory/consolidate`, `POST /memory/skills-extract`.
- MCP grows to 19 tools (`extract_skills` joins `consolidate_memory`).

#### identity pivot: the memory pyramid (L2 scenes + L3 persona)

**Lemory is now, first, a long-term memory engine for AI agents.** The vault
stays the substrate; Obsidian becomes one integration among several.

The prompt was TencentDB Agent Memory (11.3k★). We cloned it and read the
pipeline at source level (785 files) instead of the marketing: their L2/L3
are Markdown files too, their retrieval routing is a tool budget rather than
a router, their "local mode" still requires a remote OpenAI-compatible model,
and their embedder ships disabled (FTS-only default). Full analysis in
docs/COMPETITIVE.md. What their design validated, we absorbed; where their
floor is weak, we differ:

- **`lemory consolidate` / MCP `consolidate_memory`:** one incremental pass
  promotes new L1 atoms (fact-sheet bullets + typed fragments) into L2
  **scene notes** (`장면/*.md` · scene_group/heat/summary frontmatter,
  UPDATE-first, `scene_cap` default 12 · at the cap the coldest scene
  absorbs instead of a new file appearing) and the L3 **persona note**
  (`페르소나.md` · 2000-char hard cap, incremental evolution, "변경 없음"
  respected as a first-class LLM outcome, no-speculation guard). Cursor-based
  (`pyramid_cursor` meta), so running it every session end is cheap and
  idempotent.
- **Offline floor they don't have:** with no LLM the scene body degrades to a
  deterministic sectioned digest (the `## 전개` trail still accumulates,
  never overwrites) and the persona to a ranked fact sheet. Their pipeline
  hard-requires a remote model; ours prefers one.
- **Top-down boot:** `vault_context` now leads with persona → scene map
  (heat-sorted, one line each) → anchors → open cases, and the MCP tool
  doc carries the drill-down budget (~3 searches/turn, then answer from what
  you have) · their auto-recall guide, absorbed as guidance instead of
  infrastructure.
- Scenes and persona are ordinary vault notes: hybrid retrieval, the link
  graph, the trash guard and the dashboard feed all see them with zero new
  storage paths.
- New bench `benchmarks/run_pyramid.py` (RoleMemQA, gpt-4o-mini pipeline,
  BENCHMARKS §14): always-on boot context 1,345 tokens = 1/48.8 of the raw
  dump, covering 0.347 of persona-fact questions by itself; one scene
  drill-down 0.667 @ 2,084 tokens; the search layer stays 1.000. Their
  PersonaMem +59% claim has no harness in their repo; every number here
  regenerates from this script.
- `mcp` extra pinned `<2` (mcp 2.0 moved `mcp.server.fastmcp`; the 1.x
  FastMCP surface is what `lemory mcp` targets).

#### agent working memory: typed fragments, anchors, work threads

**An agent stops starting over, and the memory stays in your vault.**

The head-to-head prompt was AnchorMind (anchormind.net), a hosted long-term
memory MCP server for coding agents. Its fragment taxonomy is good, so it was
adopted verbatim rather than reinvented: an agent that learned
`type="decision"` elsewhere keeps the habit here, and fragment exports map
1:1. Everything underneath is ours. Full head-to-head in COMPETITIVE.

- **Typed fragments:** `remember(type=...)` writes one of `fact` ·
  `decision` · `error` · `preference` · `procedure` · `relation` ·
  `episode` as a Markdown note in the vault: visible in Obsidian
  immediately, hand-editable, git-diffable, deletable without an API call.
  An `error` is born `status: open`, so forgetting to mark it defaults to
  "still broken", which is the useful direction to be wrong in. No account,
  no fragment quota (AnchorMind caps at 5,000/account).
- **Scoped recall:** `type:`/`case:`/`status:`/`topic:` join `tag:`/`folder:`
  as ordinary search operators, backed by frontmatter, so the same scoping
  works from MCP, the CLI and the web search box. The narrowing selects
  candidates; the full hybrid retriever (BM25 + vectors + RRF + link graph +
  recency) still ranks them, rather than a lone pgvector cosine.
- **Work threads:** `case`/`phase`/`status` group fragments across sessions,
  and `resume_case` *reconstructs* the thread (timeline, decisions so far,
  still-unresolved errors, and the next steps the last session recorded)
  instead of just filtering rows. `list_cases` answers "what was I in the
  middle of?".
- **`reflect`:** session close-out writes one `episode` note whose touched
  notes become [[wikilinks]], making it a real node in the graph the
  retriever already walks.
- **Anchors:** `anchor_note` pins a note as core memory, and `vault_context`
  now leads with pinned anchors and open cases before the derived sections,
  because those two describe the *work* while the rest describes the vault.
- Surfaces: 6 new MCP tools (17 total), CLI `recall`/`case`/`cases`/`anchor`
  and a typed `remember`, HTTP `/memory/fragment` · `/api/recall` ·
  `/api/cases` · `/api/case` · `/memory/anchor` · `/api/anchors`, and a new
  **기억** console view (anchors, cases, case brief, typed recall).
- Fixes found while building it: recall returned the same fragment once per
  chunk; `open_cases` blanked a case's phase when the newest fragment omitted
  it; fragment excerpts showed flattened frontmatter ("date: ... source:
  assistant ...") because short notes rank via the enrichment pseudo-chunk,
  so display paths now ask for the prose; `lemory case` lost its `[open]`
  markers to Rich markup parsing.
- `meta` on the write path cannot forge `lemory_generated`/`lemory_pending`,
  so the trash guard and the approval gate stay honest.

#### the memory loop closes: auto-remember, distill, messy-chat bench

**A conversation is now a memory without anyone doing anything.**

- **Session auto-save (write half of the loop):** every console-assistant
  conversation persists as a dated session note in `chats/` - a plain,
  visible, editable Markdown file. Toggle: `assistant_log_sessions`
  (console: 답변 생성 › 비서 대화 기억). The skill teaches external
  assistants the same policy via `lemory remember`.
- **`lemory distill` (opt-in):** chat sessions → fact-sheet notes
  (기억요약/) with [[wikilink]] provenance, on-device Gemma, retraction-
  aware. Measured honestly on the messy bench: +3.1pt answer-presence at
  rank 1, mixed elsewhere - profile in BENCHMARKS §7e; stays opt-in.
- **RoleMemQA-messy:** retractions, joke-fakes, and vocabulary-poisoning
  small talk, all code-verified. Keyless hybrid: retraction recall 1.000
  (zero stale traps), overall doc@1 0.820 vs 0.984 clean - the honest cost
  of noise, and the target the loop features are measured against.
- **AgentMemQA:** the general-agent memory axis (work/coding assistant, 5
  projects x 12 weeks, mixed KR/EN tech sessions, scored reversed-decision
  traps). Hybrid doc@1 0.956 > vector 0.911 > bm25 0.889. Drove two fixes:
  최종/결국 join the recency lexicon, and the corpus-wide vague-recency
  multiplier is gentler (0.6x) while the pin choice keeps full strength.
  Counter-finding: the reranker is temporally blind (decision 0.80 -> 0.50
  with it ON) - documented in BENCHMARKS §7f.
- New demo: `demo4_memoryloop.gif` - day-1 fact, day-30 recall in 4ms with
  citation, replayed from real pipeline output.

#### roleplay memory, exact-recall vectors, linear mention pass

**Lemory measured as a roleplay long/short-term memory store, and two silent
recall taxes removed.**

- **RoleMemQA (new benchmark, §7e):** 8 personas × 30 dated chat sessions,
  144 code-verified questions over 7 memory types (short/long/episodic/
  preference-update/temporal/2-hop/abstention). Keyless hybrid **doc@1 0.984**
  (update-type 1.000 with zero stale-preference traps), above its own vector
  (0.938) and BM25 (0.820) legs; opt-in reranker 0.992.
- **Memory-timeline recency:** vague-recency queries ("요즘 ...") now anchor at
  the vault's newest note instead of the wall clock, and the verbatim-pin
  choice is recency-weighted - an archival or resumed chat vault keeps its
  internal order (RoleMemQA update doc@1 0.625 → 1.000).
- **Boilerplate-aware fusion:** when every query content token is
  corpus-common (chat greetings/reactions), the verbatim machinery abstains
  and BM25 is damped in fusion (`common_bm25_damp`, vector leg required).
- **Exact-recall vectors by default up to 60k chunks:** IVF at the old 20k
  threshold silently cost -4.5 pt vector doc@8 at 42k chunks (0.900 vs 0.945
  exact) and varied between builds. `ann_threshold` 20k → 60k, `ann_nprobe`
  48 → 256 past it. KorMapleQA doc@8 **0.889 → 0.899**, doc@1 0.628 → 0.641
  (masked +6.5 pt); the honest cost is ~0.11 s/query at 42k chunks.
- **Linear mention detection:** unlinked-mention scanning replaced the
  per-title regex loop (O(text × titles) - hours at 57k docs) with a
  pure-Python Aho-Corasick automaton with identical word-boundary semantics
  (~24 s for the same corpus). BEIR-scale ingests no longer appear to hang.
- **Dated daily notes get the title boost:** numeric date-stamp tokens no
  longer veto title-boost coverage ("2023-09-12 Meeting with Steph").
- LOCOMO gains a key-free retrieval table (§7, hybrid 0.771 evidence-recall);
  BEIR §4i and the qmd-329 rematch re-measured under the exact regime
  (rematch 0.875 → 0.887 vs qmd's 0.769).

## 0.3.0 · Korean-tuned e5 default (0.889 doc@8), one-command setup, on-device Gemma, no Ollama

**Better retrieval, simpler stack, one way in.** The keyless local default is now a
Korean-tuned e5 embedder that measures **hybrid doc@8 0.889 on KorMapleQA** -
above the old MiniLM default (0.788) and the llama.cpp Harrier tier
(0.853), second only to the Gemini config (0.906). Onboarding collapsed to a
single command (`lemory up`). On-device answers moved to
Gemma 4 on llama.cpp (GPU everywhere: Metal / CUDA / Vulkan / CPU offload), now
selectable in the web dashboard. A dedicated reranker is available but ships
**off** - measured, a small reranker doesn't help a strong embedder (details
below). Ollama and LiteRT-LM are gone.

### Local embeddings

- **The default local embedder is dragonkue's Korean-tuned
  `multilingual-e5-small-ko-v2`** (fastembed, 384d), replacing MiniLM. Registered
  from a community ONNX export so it stays pure-Python and torch-free, ~9 ms/embed,
  no native compile. Measured **hybrid doc@8 0.889 on the full KorMapleQA v2**
  (2,067) - above MiniLM's 0.788 **and the 1024-d Harrier's 0.853**, and it never
  lost to Harrier on the English/long-doc corpora tested. `local_embed_backend =
  "auto"` picks it everywhere.
- **Chunk size tuned to the embedder's window: `chunk_chars` 1400 → 882.**
  882 characters ≈ 512 tokens of Korean (measured 1.70 char/token), exactly the
  e5-small-ko-v2 context window - the largest chunk it encodes in full, so no
  content is truncated before embedding while each chunk stays maximally coherent.
  A full sweep on KorMapleQA (700–2200 chars) showed note-level doc@8 is flat
  within noise across the range (the 1024-token BM25 leg covers whatever the
  vector leg truncates), so we picked the principled point; 1400 happened to sit
  at the sweep's low. e5's Korean re-measurement lifts the local dense leg sharply
  - vector-only doc@8 0.149 → 0.863, masked-entity 0.461 → 0.777, 2-hop
  full-support 0.141 → 0.477 (now ahead of qmd's 0.333).
- **Harrier-OSS-0.6B is now an option, not the default.** The in-process
  llama.cpp Qwen3-based embedder (doc@8 0.853) measured *below* e5-small-ko-v2 and
  is heavier (~640 MB GGUF, ~100 ms/query), so it is demoted to an explicit
  choice (`local_embed_backend = "llamacpp"`); llama.cpp's job in the best-local
  stack is now the Gemma 4 *answer* model, not embeddings.

### Retrieval quality

- **Dedicated cross-encoder reranker** (`reranker = true`) - available but
  **off by default, and here is the honest reason.** On the full KorMapleQA v2
  over the e5 default (chunk 882): no reranker doc@1 0.628 / doc@8 0.889 (~16 ms/q);
  Qwen3-Reranker-0.6B doc@1 **0.605** (it *hurt* - a 0.6B reranker second-guessing
  an already-correct top result) at ~1.9 s/q. (An earlier fastembed jina-reranker-v2
  path, since retired, bought ~+1 pt doc@8 at ~40x latency.) A strong embedder +
  BM25 + link-graph fusion already ranks well, so retrieval ships without a
  reranker; `reranker` stays an opt-in precision knob.

### On-device answers & assistant

- **Local answers with no key, no daemon.** `lemory ask` and the web console's
  search view answer fully on-device via **Gemma 4** on llama.cpp (Q4_K_M GGUF -
  E4B default, switch to the lighter E2B in the console; `pip install
  "lemory[llama]"`). The answer model shares the engine with the embedder and
  reranker; it runs with an 8192-token context and the RAG prompt is fit to it.
- **Voice assistant mode** in the web console: grounded chat over the vault with
  local STT (faster-whisper) and on-device neural TTS (Supertonic), streamed
  sentence-by-sentence - no cloud round-trip. `pip install "lemory[assistant]"`.
### Onboarding & web console

- **One command to start: `lemory up`.** Onboarding was scattered across three
  overlapping commands - `init` (config only), `setup` (interactive wizard), and
  `up` (auto). Now there is one way: `lemory up` prompts for the vault when run
  bare, `lemory up ~/Vault` runs zero-question for scripts, `--key <KEY>` selects
  Gemini. It auto-detects the best mode and offers to install `lemory[llama]` for
  Gemma answers; the old number-menu is gone. `init`/`setup` remain as hidden
  deprecated aliases that forward to `up`.
- **Pick the answer model in the dashboard.** Settings gained a **Models** card -
  the one place to see and switch the on-device answer LLM (Gemma 4 E4B ⇄ E2B,
  with size/context/GPU shown) and read the resolved embedding and reranker
  identities. Previously the model toggle was buried in the assistant view - and
  silently broken: its switch request omitted the JSON `Content-Type`, so the
  server rejected it with 422. Fixed.

### Removed

- **Ollama is gone entirely.** No server to install, run, or `pull` from - the
  `ollama` provider, the `ollama_*` config keys, and the Ollama setup mode were
  removed.
- **LiteRT-LM dropped for a single llama.cpp engine.** An earlier build ran
  answers on Google's LiteRT-LM; consolidating on llama.cpp gives one GPU
  runtime for embeddings + reranker + answers across Mac/Linux/Windows, and
  retired the fastembed ONNX reranker path too.

### Benchmark

- **KorMapleQA v2**: question phrasing de-monotonized (the share ending in the
  identical `~은 무엇인가?` dropped 72% to 12%, varied by answer type) and the
  seeded typo now lands on the entity rather than the question word. Every
  zero-key system re-measured; ranking and story unchanged (all moved
  <2.5 doc@8 points). Published at github.com/jwgo/KorMapleQA.

## 0.2.0 · Korean-first retrieval, second-brain behaviors, KorMapleQA

### Retrieval quality (Korean)

- **CJK bigram indexing.** The Hangul bigram machinery now also covers kana
  and CJK ideographs, so mixed-script runs (`ナイトロード나이트로드`) and
  JMS/CMS name tables match instead of collapsing into one unmatchable token.
- **Morphology-aware verbatim detection.** IDF-weighted coverage over a
  top-8 BM25 window lets a quoted rare identifier carry the verbatim gate;
  jamo-level stem matching survives conjugation and 띄어쓰기 variation;
  question furniture (`~한 인물은?`) is stripped before scoring.
- **Reciting pin + covering-chunk anchor.** When a query recites a note,
  BM25's own top-3 ordering is preserved and the single best-covering chunk
  is pinned to the top wherever BM25 ranked it (masked-entity identifiers
  often sit at rank 4-8).
- **Syllable-level Korean typo repair.** `메플이스토리` corrects to
  메이플스토리 (Damerau-Levenshtein over syllables); first-syllable typos are
  reached via a second-character index. Corrections apply as spans over the
  original query so they can never corrupt a longer indexed word.
- **Lexical-evidence graph expansion.** A linked neighbor whose chunk already
  ranks in BM25 survives the expansion ceiling and gets the boost, gated by
  the stronger of cosine or BM25 rank.
- KorQuAD 1.0 recall@1 is now 0.940, ahead of pure BM25 (0.928) for the first
  time. Big Korean corpora: the BM25 leg is ~5.6x faster after dropping
  interior query unigrams.

### Second-brain behaviors

- **`save_memory` consolidation.** Every new memory is checked against the
  vault; related notes get `related:` wikilinks and near-duplicates get a
  `possible_duplicate_of:` flag. Links, does not rewrite.
- **`lemory suggest-links`** (+ MCP `suggest_links`): unlinked mentions as
  actionable `[[link]]` proposals with the mention's sentence.
- **`lemory graph`**: the whole vault as one self-contained interactive HTML
  knowledge graph, ~1s for 1,469 notes, zero LLM calls.
- **`lemory skill install claude-code|codex|cursor`**: writes a SKILL.md so
  the assistant treats the vault as long-term memory.
- **`lemory drift`**: broken wikilinks, dead file links, and unresolved
  duplicate flags, with `--prompt` rendering an agent-ready repair prompt.

### Benchmarks

- **KorMapleQA** (`benchmarks/data/kormapleqa/`): a new 2,075-question,
  100%-code-generated, machine-verified Korean RAG benchmark over the real
  namuwiki MapleStory domain (1,469 documents). Seven question types plus
  verified-absent abstention.
- Measured the memory-system field on it: qmd (3 modes), MemPalace, mem0,
  Smart-Connections-class, Omnisearch. On identical questions Lemory ties
  qmd's headline local-LLM mode at ~3,000x the speed and beats mem0 on every
  axis with an embeddings-only ingest.

### Fixes (from a high-effort review of the release diff)

- Korean typo replacement is span-based (no more corrupting a longer word
  that shares a substring).
- `lemory graph` HTML-escapes note-derived strings and splits `</` in the
  inline JSON (a note titled `</script>` can no longer break the export).
- `save_memory` YAML-escapes titles in the frontmatter it writes.
- `lemory skill` rejects unknown actions instead of silently installing.
- The graph sim-floor gates on max(cosine, BM25-rank), so a tail hit can't
  push an unrelated linked note into results.
- Lexical structures are background-warmed at index time on large vaults, so
  the first search doesn't pay a full-vocabulary scan inline.

## 0.1.0 · Initial

Local memory middleware: hybrid retrieval (vector + BM25 + wikilink graph)
on a SQLite + numpy stack, MCP read/write tools, dashboard with the AI
memory feed and undo, keyless / local / Gemini / Ollama modes, IVF-int8 for
million-chunk vaults, and the reproducible benchmark suite in BENCHMARKS.md.

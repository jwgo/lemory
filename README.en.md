<div align="center">

# 🍋 Lemory

### The context database for AI agents. On real files, not a virtual filesystem.
**Memory, knowledge, and skills unified as Markdown in your own folder. No hosted DB, no account, no quota, every claim measured.**
<sub>AI 에이전트의 컨텍스트 데이터베이스 · **[한국어 README (기본)](README.md)**</sub>

[![CI](https://github.com/jwgo/lemory/actions/workflows/ci.yml/badge.svg)](https://github.com/jwgo/lemory/actions)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Benchmarks](https://img.shields.io/badge/benchmarks-reproducible-orange.svg)](BENCHMARKS.md)
[![KorMapleQA](https://img.shields.io/badge/KorMapleQA-2%2C075%20questions-yellow.svg)](benchmarks/data/kormapleqa/README.md)

<img src="docs/assets/demo1_en.gif" alt="Live instant search on the demo vault: an English question answered in ~0.1s of local compute, no query embedding" width="840">

<sub>Not a mock. A real 1,469-note / ~42,000-chunk namuwiki vault: a natural
Korean question answered in ~0.1 s of local compute, a typo repaired without
any API call. Reproducible from [`benchmarks/`](benchmarks/).</sub>

</div>

---

**Lemory is a local context database for AI agents.** It unifies the
context an agent needs (memory, knowledge, skills) as one system of
Markdown files in a folder you own. Claude Code, Claude Desktop, Cursor, or
your own agent stops starting every session as a stranger; and if you
already keep Markdown notes (Obsidian or just a folder), those are context
too, instantly.

In 2026 the market converged on this direction: ByteDance's OpenViking
coined the "context database" and picked a **filesystem paradigm** over
vector stores; Tencent's Agent Memory picked the memory pyramid; Vectorize's
Hindsight picked retain-recall-reflect. The direction is right. But their
filesystems are **virtual**: `viking://` paths over their database. Lemory
starts from the opposite end: **the real files you already own ARE the
database.** `ls`, `grep`, `git`, and Obsidian remain your admin tools, and
the cost of leaving is zero. And we prove, on the same harness, against
every competitor we can run, that this choice doesn't cost performance; on
those harnesses (v0.3.0 era, through August 2026) it came out ahead.

- **One file system for all context**: typed memory fragments, scene
  narratives, the persona, extracted skills, and your notes, all plain
  `.md` in the vault. No virtual layer, so the agent's view and the human's
  view are the same file, one `rm` from gone. No account, no fragment
  quota, nothing to migrate off of.
- **Tiered loading (L0/L1/L2) cuts token spend**: every note reads as an L0
  one-liner, an L1 overview (heading skeleton + section openings), or the
  L2 raw file. Other context DBs **generate** these tiers with an LLM at
  write time; Lemory **derives them deterministically at read time**: zero
  LLM calls, zero drift from the source. Session boot is the pyramid's job:
  persona + scene map at 1/48.8 of the raw-dump tokens.
- **Retrieval is built by measuring it**: semantic + Korean-aware keyword +
  your `[[wikilink]]` graph + explicit time windows, fused four-leg hybrid.
  On the KorQuAD harness (2026-08): keyless 0.983 @ 40 ms, embedding-free
  fast mode 0.967 @ 6.9 ms. In 2026-12 we also measured answer accuracy on
  public long-term-memory benchmarks, weak spots included
  ([below](#december-2026-measurements-public-memory-benchmarks-040)).
- **A second brain you use daily**: `lemory today` (the day's briefing),
  `lemory capture` (a line or a web clip into the inbox), `lemory review`
  (spaced recall), and **KakaoTalk chat exports and 한글 HWP/HWPX
  documents** as imports. Everything lands as plain `.md` in the vault.
- **Pick an answer model, or none**: with an Anthropic key Claude Haiku
  answers; otherwise a Gemini or OpenAI key, or a local Ollama / LM Studio
  server. With no key at all, search, capture and imports still run entirely
  on your machine.
- **Observable**: every query, every note an AI wrote (one-click undo),
  per-client usage on a timeline. All local, one SQLite file.
- **Self-evolving**: sessions distill into fact atoms, promote into scene
  narratives and the persona (`auto_consolidate` makes it automatic). No
  LLM? A deterministic fallback keeps the pyramid alive fully offline.

> **Nothing has to go "through" Lemory.** The vault is just files. Write
> notes the way you always did (Obsidian, any editor, a shell script) and
> the live watcher indexes them within a second. `save_memory` and
> `lemory remember` exist so that *AI* writes get attribution, duplicate
> checks, and an undo button. They are a courtesy entrance, not a gate.

The industry's memory products want your knowledge as rows in *their*
database. We think the file you already own is the better database, and we
spent the benchmarks (through August 2026) showing it doesn't cost you
accuracy on the harnesses we ran.

## Why it wins in this market (as of August 2026)

Agent memory is now a first-class architectural component with its own
benchmark suites and survey literature, and the industry's required-capability
list has converged: multi-signal retrieval, metadata filtering, temporal
reasoning, update semantics (preserving contradictions and drift),
observability, and token efficiency. **Lemory covers the whole list, with a
reproducible number attached to each item.** The numbers and comparisons in
this section were measured on v0.3.0-era harnesses through August 2026 and
were not re-run for 0.4.0; the 0.4.0 measurements on public memory
benchmarks are in
[December 2026 measurements](#december-2026-measurements-public-memory-benchmarks-040).

| What the market demands | Lemory's answer | Measured |
|---|---|---|
| Multi-signal retrieval | vector + CJK-bigram BM25 + link graph + time window, 4-leg fusion | multi-hop 1.000 · keyless 0.983@40ms ([§0](BENCHMARKS.md)) |
| Temporal reasoning | time-aware ranking + `after:`/`before:` operators + a temporal retrieval leg | LongMemEval temporal 0.835, any@5 0.983 ([§7d](BENCHMARKS.md)) |
| Update semantics | `belief` in-place revision with history, delete-nothing recency preference, measured reversal traps | AgentMemQA trap-fooled rate 0 ([§7f](BENCHMARKS.md)) |
| Token efficiency | L0/L1/L2 tiered loading + pyramid boot | boot context = 1/48.8 of a raw dump ([§14](BENCHMARKS.md)) |
| Observability | full query/write timeline, client attribution, one-click undo | standard in the dashboard |
| Indexing cost | **zero-LLM** deterministic indexing | 1,469 notes in seconds vs 14–45 min elsewhere ([§4](BENCHMARKS.md)) |

On top of that, four axes are structurally hard for competitors to follow:

1. **Real files.** OpenViking's tiers are LLM-generated at write time (and
   degrade to placeholders without one); its storage is their DB behind
   virtual paths. Lemory's tiers are derived deterministically at read time
   and the storage is your `.md`. Zero exit cost is a consequence of the
   architecture, not a marketing claim.
2. **Keyless local performance.** Out of the box, no API key, millisecond
   search. In the same no-LLM condition, 4.2× the recall of Hindsight's best
   configuration ([§4j](BENCHMARKS.md)). Managed-API headline numbers (mem0
   et al.) sit on thousands of LLM tokens per query.
3. **Korean (and CJK) as a first-class citizen.** Every top player in this
   space is English-first. Closing that gap requires multilingual benchmarks
   like the ones we publish, and as far as we knew in August 2026 nobody
   else was publishing them (KorMapleQA, 2,075 questions).
4. **A measurement culture.** As far as we knew in August 2026, no other
   project in this market published same-harness cross-tool numbers,
   including losses, failed
   experiments, and regressions. In a market where benchmark claims face
   immediate community scrutiny, that is itself a moat.

## The receipts, up front

The charts below and the numbers through August 2026 regenerate from
committed code and public data (the December answer accuracies in the next
section reproduce in protocol only; BENCHMARKS §15 says exactly how far).
Methodology, losses, and open problems: [BENCHMARKS.md](BENCHMARKS.md).

<div align="center">
<img src="docs/assets/chart_kormapleqa.svg" width="840" alt="KorMapleQA standings">
<img src="docs/assets/chart_latency.svg" width="840" alt="Latency comparison, log scale">
</div>

## December 2026 measurements: public memory benchmarks (0.4.0)

Not just retrieval this time: **answers**. Claude Haiku reads the context
Lemory assembles and answers in one call (no agentic search, no LLM at
indexing time); Haiku then grades blind with each benchmark's judge prompt.
No API key was used (both roles ran as Haiku subagents), so read these as
"Haiku answerer + Haiku grader", graded by a model, not by people. All
numbers are on the **dev split**, the same questions the 0.4.0 defaults
were tuned on (EngramaBench excepted: first run, never tuned on).
EngramaBench (English and Korean) and HERB were also run once on their
held-out questions, on a frozen tree (second table); the other held-out
splits are unspent. Small n: read them as direction (roughly ±0.08 at
n=60).

| set | what it is | n | accuracy |
|---|---|---|---|
| LongMemEval-S (English, 2024) | about 50 chat sessions per question | 60 | **0.90** |
| LongMemEval, Korean translation, pooled | all 940 sessions in ONE vault (harder than the official setting) | 60 | **0.78 to 0.83** (ceiling with the gold sessions handed over: 0.85 to 0.88) |
| EngramaBench (2026-04) | 5 personas × 20 conversations, first run | 60 | **0.85** |
| EngramaBench, Korean | the same set translated by Haiku (local only, not distributed) | 60 | **0.70** |
| BEAM 100K (2025-10) | long single-user chats, ten memory abilities | 16 | **0.64** |
| HERB (2025-06) | work material: Slack, meetings, PRs, docs | 14 | **0.60** (entity cards on; 0.45 off) |

Held-out (questions never used for tuning, measured once on a frozen tree):

| set | n | accuracy | dev |
|---|---|---|---|
| EngramaBench (the other 3 personas) | 90 | **0.83** | 0.85 |
| EngramaBench, Korean translation | 90 | **0.84** | 0.70 |
| HERB (the other source documents) | 46 | **0.46** | 0.60 |

Retrieval only (no LLM, dev): Korean pooled LongMemEval note_all@10 0.783 ·
English LongMemEval 0.950 · ko_rag mrr@10 0.928 · AutoRAG nDCG@10 0.953 ·
Ko-StrategyQA nDCG@10 0.763 (vector-only edges it there at 0.767). Search
p50 is about 75 to 105 ms on the 940-session vault.

- **Work material (HERB) is the weak spot**: 0.46 on held-out, below the
  0.60 dev figure. Entity cards (on by default for a cloud answer model) get
  most customer-ID-to-company questions right, but more than half of the
  person and document-content questions still fail. Raising the cloud
  answer budget from 20 to 40 chunks afterwards moved dev (51 questions)
  from 0.44 to 0.54. That is a dev measurement taken after the held-out
  run, so the held-out numbers do not include it.
- **Korean trailed English on dev (0.70 vs 0.85) but not on held-out (0.84
  vs 0.83).** Other personas, small n: read it as "the gap is smaller than
  dev suggested", not as a fix.
- Questions that connect facts the notes never state together (emergent
  insight) are the weakest conversational family (held-out 0.50 English,
  0.42 Korean).
- Published LongMemEval-S results from memory vendors are self-reported and
  use different answer models and judges; we do not rank these numbers
  against them.
- There is no public Korean long-term-memory QA benchmark, so there is no
  external Korean leaderboard to compare with; the Korean set above is an
  unofficial pooled setting of a machine translation.

Per-type scores, method, reproduction commands and data licences (HERB and
LoCoMo are CC BY-NC 4.0: you fetch the data yourself, the repo holds only id
manifests and hashes) are in [BENCHMARKS §15](BENCHMARKS.md).

## Same question, three real tools, live

<div align="center">
<img src="docs/assets/demo2_rivals.gif" width="840" alt="qmd returns 0 results, MemPalace returns noise, Lemory returns the boss note first">
</div>

That is [tobi/qmd](https://github.com/tobi/qmd) and MemPalace running for
real on the same vault, not screenshots of their docs. qmd's BM25 uses AND
semantics, so a natural Korean question returns nothing. MemPalace ships an
English-first embedder with no Korean lexical path. Lemory returns the boss
note itself as the first hit, in ~0.1 s, with zero LLM calls.

When qmd runs its full local-LLM pipeline (query expansion + rerank), it still
lands below Lemory's LLM-free hybrid on the same 329 questions - and pays
59.5 seconds per query to get there:

<div align="center">
<img src="docs/assets/chart_qmd_rematch.svg" width="840" alt="Identical 329 questions: Lemory 0.887 at ~0.11s vs qmd query 0.769 at 59.5s">
</div>

And against mem0, the most-starred OSS memory layer, same corpus and same
Gemini models end to end:

<div align="center">
<img src="docs/assets/chart_mem0.svg" width="840" alt="Lemory vs mem0, same corpus, same models, every axis">
</div>

## Start with one command

```bash
pipx install "git+https://github.com/jwgo/lemory"   # Python 3.11+
lemory up ~/Obsidian/MyVault     # config → console opens → first index in the background
lemory ask "요새 내가 하던 그 프로젝트 어디까지 했지?"
```

`lemory up` is the one way in. Run it bare and it prompts for the vault, and
offers to create a missing folder (`--create`). Search needs **no key**: the
bundled Korean-tuned e5-small-ko-v2 embedder runs on your machine, and while
the model is still downloading Lemory starts with keyword search and turns
semantic search on by itself once it is ready. The console opens right away;
the first index runs behind it.

Answers (`ask`) need an answer model. With `ANTHROPIC_API_KEY` set, Claude
(Haiku by default) answers; otherwise a Gemini key (`--key <KEY>` saves
one), an OpenAI key, a local Ollama / LM Studio server via
`openai_base_url`, or on-device Gemma 4 after `pip install "lemory[llama]"`
(llama-cpp-python has no prebuilt Windows wheels, so on Windows a local
server is the easy route). Without a key, start Ollama or LM Studio and
put its address in the console's **설정 › 모델 › 답변 연결** (Settings ›
Model › Answer connection); "연결 시험" (test) lists its models and saving
turns answers on without a restart. With none of these, `ask` shows the
best-matching notes instead. Model and search settings live in the
console's **설정 Settings**.

Then **`lemory daemon start` keeps the backend running** (survives the
terminal; `status`/`logs`/`stop` manage it, stale pidfiles are auto-cleaned;
`lemory serve` still works for foreground). It's the always-on backend for the
Obsidian plugin, Claude/MCP, and the web dashboard, and it re-indexes your
edits within seconds. One-off `lemory ask "..."` works without it. The full
day-to-day flow (when to keep it on, when to re-index) is in the
[guide](docs/GUIDE.md#4-how-to-use-it-set-up-once-then-keep-using-it).

No LLM pipeline runs at ingest either way. **Indexing 1,000 notes costs 0
LLM calls** and is searchable in seconds, not the ~45 minutes of LLM
graph-building some competitors need for a 54-note vault:

<div align="center">
<img src="docs/assets/chart_ingest.svg" width="840" alt="Time until 1,469 notes are searchable">
</div>

**New here? Step-by-step: [docs/GUIDE.md](docs/GUIDE.md)
(한국어: [docs/GUIDE.ko.md](docs/GUIDE.ko.md) · 루틴: [docs/ROUTINE.ko.md](docs/ROUTINE.ko.md)).**

## Give your AI a memory. Any AI.

```bash
claude mcp add lemory -- lemory mcp --vault ~/Obsidian/MyVault --client claude-desktop
lemory skill install claude-code    # and teach the assistant to use it well
```

| Client | Setup |
|---|---|
| Claude Code / Desktop | `claude mcp add lemory -- lemory mcp --vault <vault> --client claude-code` |
| Cursor | add to `.cursor/mcp.json`: `{"lemory": {"command": "lemory", "args": ["mcp", "--vault", "<vault>", "--client", "cursor"]}}` |
| Windsurf / VS Code / Codex CLI / any MCP client | same stdio command: `lemory mcp --vault <vault> --client <name>` |
| Scripts / your own agent | REST with an `X-Lemory-Client` header (below) |

The `--client` name is how each app shows up in the dashboard's per-client
usage. You always know who is reading and writing your memory.

While `lemory serve` (or the daemon) runs, the same tools are also served
over **Streamable HTTP at `http://127.0.0.1:8377/mcp`** (needs the `mcp`
extra; the server's host guard and token auth apply).

Twenty-three tools (with MCP behavior annotations, so clients know what's
read-only). Read: `search_notes` (concise excerpts by default, with dates;
`as_of` sets the reference day) · `grep_notes` (**exact match** for IDs,
names, numbers, with line numbers) · `ask_notes` (`deep=true` lets the
answer model request a few more rounds of search / grep / line reads) ·
`recent_notes` ·
`read_note` (**tiered loading**: `level=abstract|overview|full` · judge
relevance from the L0 line, pay for the raw file only when needed) ·
`context_tree` (browse the vault like a filesystem: folder tree + one L0
line per note) · `list_notes` · `related_notes` · `suggest_links` (unlinked
mentions as [[link]] proposals with the mention's sentence) · `vault_status`
· `vault_context` (one-call session context: persona, scene map, pinned
anchors, open cases, recent activity; ~ms, zero LLM at call time). Write:
`save_memory` (with consolidation: related existing memories get linked,
near-duplicates get flagged) · `append_note` (never overwrites, can't escape
the vault) · `capture` (a line or a URL into the inbox). `today` returns the
day at a glance. Plus the eight agent-memory tools below.

### Agent working memory: remember → recall → reflect → resume

The tools that make an agent stop starting over. A fragment is **typed**
· `fact`, `decision`, `error`, `preference`, `procedure`, `relation`,
`episode`, `belief` (with a 0-1 confidence; re-remembering the same title
revises it in place) · and optionally tied to a `case`, a work thread that
outlives the session.

| Tool | What it does |
|---|---|
| `remember` | write one typed fragment (an `error` is born `open` until you resolve it) |
| `recall` | retrieve, narrowed by type/case/topic/status/recency · the narrowing picks candidates, the hybrid retriever still ranks them |
| `reflect` | session close-out: summary, decisions, resolved errors, next steps → one `episode` note, wikilinked to the notes you touched |
| `resume_case` | rebuild a thread: timeline, decisions so far, still-unresolved errors, and the next steps the last session wrote down |
| `list_cases` | "what was I in the middle of?" |
| `anchor_note` | pin a note as core memory, injected into every future session's `vault_context` |
| `consolidate_memory` | pyramid promotion: fold new memories into scene notes and the persona (below) |
| `extract_skills` | distill reusable SKILL documents from finished cases · writes nothing unless the gate passes (which is the normal outcome) |

The same loop from the CLI:

```bash
lemory remember "포트 8080이 이미 점유되어 서버가 안 뜬다" --type error --case 배포
lemory recall 포트 --type error      # scoped recall
lemory cases                          # threads with unresolved counts
lemory case 배포                      # resume the thread
lemory anchor "memories/언어 선호.md"  # pin as core memory
lemory consolidate                    # promote L1 atoms → L2 scenes → L3 persona
```

### The memory pyramid: conversation → atom → scene → persona

The four-tier structure TencentDB Agent Memory (11.3k★) validated, running
on your vault. Facts distilled from session logs (L1) get promoted into
**scene notes** (`장면/*.md` · one living narrative per context, with a hard
count cap so consolidation beats sprawl) and a **persona note**
(`페르소나.md` · 2000-char cap, incrementally evolved). At session start,
`vault_context` leads with the persona and the scene map; scene bodies are a
`read_note` away and raw notes a search away, only when needed. With the
server running, `auto_consolidate = true` makes promotion automatic ·
new memories that sit quiet for a few minutes get folded up on their own
(toggle in Settings).

Measured (RoleMemQA, 8 relationships × 30 sessions; reproduce with
`benchmarks/run_pyramid.py`): the always-injected boot context is **1,345
tokens · 1/48.8 of the raw dump (65,602)** and already answers 34.7% of
persona-fact questions; one scene drill-down reaches 66.7% at 2,084 tokens;
the search layer keeps 100% for the rest. Their published PersonaMem +59%
ships without a harness and cannot be reproduced · every number here
regenerates from one script.

The difference is the floor. Their distillation requires an OpenAI-compatible
API (their "local mode" still calls a remote model); `lemory consolidate`
writes narratives when an LLM is available and **degrades to a deterministic
structured digest when it isn't** · the pyramid survives fully offline. And
because scenes and the persona are ordinary vault notes, the hybrid retriever
and the link graph see them immediately. Source-level analysis and the
head-to-head: [docs/COMPETITIVE.md](docs/COMPETITIVE.md).

### Clients that can't speak MCP: the memory proxy

`lemory serve` also exposes an **OpenAI-compatible `/v1/chat/completions`**.
Change a baseURL and any SDK, script, or IDE plugin gets memory:

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8377/v1", api_key="unused-locally")
r = client.chat.completions.create(model="gpt-4o-mini",
    messages=[{"role": "user", "content": "우리 배포 포트가 몇 번이었지?"}])
# → a memory-grounded answer: port 15000, and WHY (8080 is taken by the
#   corporate proxy) · straight from the vault
```

On the way out, the pyramid boot (persona + scene map) and this turn's
relevant memories are injected as a system message; on the way back, the
exchange is captured as a `chats/proxy/` session note (`proxy_capture =
false` to disable) that the next `consolidate` promotes up the pyramid.
**Read and write memory, for free.** Streaming passes through; the upstream
key comes from config only · the client's Authorization header is never
forwarded, so a leaked local port can't leak a paid key. Point
`proxy_upstream` at any OpenAI-compatible endpoint · aim it at Ollama
(`http://localhost:11434/v1`) and the memory proxy is **fully local,
model included**.

The point is what a fragment *is*: not a row in someone's Postgres but a
Markdown note in your vault. It shows up in Obsidian the moment it is written,
you can edit it by hand, it diffs in git, and it lives in the same index and
the same link graph as the rest of your notes · so an episode `reflect` wrote
is a real graph node connected to the notes it cites. There is no account and
no fragment quota; the ceiling is your disk. The typed layer narrows, it never
forks the store: `search_notes` still sees everything.

Fragment metadata is ordinary frontmatter, so the scoping works everywhere ·
`type:error case:배포` in the CLI, the web search box, or `search_notes`.

### Automatic session memory (one command)

```bash
lemory hooks install claude-code
```

Registers a SessionEnd lifecycle hook: when a Claude Code session ends, the
decisions, facts and open threads worth keeping are summarized into **one
dated Markdown note** in your vault. No discipline required, and unlike the
hook-based memory tools, every capture lands in the dashboard feed with
attribution and one-click undo. Prefer manual control? The `CLAUDE.md`
instruction pattern still works:

```markdown
At the start of a session, call lemory's vault_context once for situational
awareness. When we settle a decision, a fact worth keeping, or a preference,
save it with save_memory (concise, one memory per note). Search the vault
with search_notes before asking me things my notes already answer.
```

**Privacy is a file property**: put `lemory: false` in any note's frontmatter
and it is never indexed, never retrieved, never sent to any model. If it was
indexed before, the flag removes it.

## The memory loop: say it once, it's remembered

<div align="center">
<img src="docs/assets/demo4_en.gif" width="840" alt="Day 1: a conversation auto-saves as a session note. Day 30: the assistant recalls the fact in 4ms with a citation.">
</div>

The console's **묻기 Ask** screen streams cited answers, carries the subject
of earlier turns into follow-ups (no LLM), and `/기억 …` saves a line as a
note on the spot (`/검색 …` searches without answering). Unlike the 0.3.0
assistant view, 0.4.0's Ask screen does **not** auto-save conversations to
`chats/`. Conversations are kept by the memory proxy (`chats/proxy/`), the
older assistant API (`POST /api/assistant/chat`), `lemory import-chats`, and
the Claude Code session hook. What is kept is a plain Markdown file you can
open, edit, or delete (that transparency is the undo button), and a month
later "내 여동생 이름 뭐랬지?" comes back with the source cited. The demo
above replays the 0.3.0 pipeline. Two optional layers on top:

- **`lemory distill`** - an opt-in post-pass (on-device Gemma, zero keys)
  that writes per-conversation fact sheets into the vault with [[wikilink]]
  provenance. Measured on the messy-chat bench: +3.1pt answer-presence at
  rank 1; profile and limits in [BENCHMARKS §7e](BENCHMARKS.md).
- **The skill** (`lemory skill install`) teaches external assistants the
  same policy: save session facts via `lemory remember` before the session
  ends.

The general-agent side is measured too: **AgentMemQA** ([§7f](BENCHMARKS.md)) - 12 weeks of work-assistant sessions (mixed Korean/English tech talk, code blocks, error traces) with scored reversed-decision traps. Keyless hybrid doc@1 **0.978** with **zero** reversed-decision traps, beating both its own legs; and an honest counter-finding: a cross-encoder reranker is temporally blind and UNDOES recency on updated facts (decision 0.80 -> 0.50), one more reason it ships off.

Retrieval under real chat mess is measured, not assumed: RoleMemQA-messy
plants retracted facts, joke-fakes, and vocabulary-poisoning small talk.
Overall doc@8 0.977; episodic-recall doc@8 0.875 (0.792 before the
informativeness prior). Episodic questions ("what did we promise?") carry
zero lexical discrimination, so on exactly those the vector leg is re-ranked
by rare-content informativeness, lifting the real fact over filler that
quotes the query's own words ("noted, promise!"). Reference-QA queries
(KorQuAD, AgentMemQA) never trip the gate, so their numbers are bit-identical.
Full win/regression ledger in [§7e](BENCHMARKS.md).

## A second brain, not a log file

<div align="center">
<img src="docs/assets/demo3_en.gif" width="840" alt="Duplicate memory flagged with a wikilink, unlinked mentions become link suggestions">
</div>

Human notes never need any of this machinery: drop a file in the vault and
it is searchable on the next query. The features below are for the notes
*machines* write.

- **`save_memory` consolidates.** Every new memory is checked against what
  the vault already knows: near-duplicates get `possible_duplicate_of:`
  frontmatter, related notes get `related:` wikilinks. mem0-style fact
  updating without the destructive rewrite. We link, you decide, and a
  wikilink is its own undo story.
- **`lemory suggest-links`** surfaces notes that mention each other but were
  never linked, with the sentence as evidence. Zero LLM: it reads the graph
  the index already built.
- **`lemory graph`** exports the whole vault as one self-contained
  interactive HTML file (force layout, folder colors, search,
  click-to-explore). About 1 second for 1,469 notes and 24,850 edges, zero
  LLM calls. The 2026 graph-tool wave needs an LLM pass per file for the
  same artifact.
- **`lemory drift`** answers "does my memory still match reality?": broken
  [[wikilinks]], links to files that no longer exist, duplicate flags nobody
  resolved. `--prompt` renders the findings as one agent-ready repair prompt.
  Deterministic, zero tokens. (Tip of the hat to
  [mex](https://github.com/mex-memory/mex), which pioneered drift detection
  for coding-agent scaffolds; mex has no ranked retrieval to benchmark, so
  it lives here as an idea we adopted rather than a row in our tables.)
- **`lemory conflicts`** answers "does my memory agree with itself?": pairs
  of notes that say almost the same thing but disagree on a number, negate
  each other, or are outright duplicates. It runs cosine over the chunk
  matrix the index already has, classified lexically. Zero LLM. (`drift` is
  memory-vs-reality; `conflicts` is memory-vs-memory. Vestige made
  contradiction detection its flagship; we ported the idea without the
  571ms/query cognitive pipeline.)
- **`lemory search --fast`** (`/search?mode=fast`): the instant path.
  Hangul-bigram BM25 + typo repair + title/recency/usage boosts, no query
  embedding. Measured 0.975 recall@1 @ 3.8ms on the KorQuAD harness (hybrid:
  0.967 @ 21ms; hybrid stays the default because paraphrase, cross-lingual
  and multi-hop questions need the vector leg). For as-you-type search boxes
  and agent polling loops.
- **Time awareness**: "요새 내가 하던 그거 뭐였지?" ranks the current fact
  above the superseded one that has more mentions; "3월에 읽던 책은?" still
  reaches history.

Every write shows up in the console's **기억 › 활동 Activity** timeline with
who wrote it and an undo button (moves the note to `<vault>/.trash`,
Obsidian's own trash; human-authored notes are refused by construction).
Reads show up there too, per client. That's the middleware contract:
nothing passes through invisibly.

<img src="docs/assets/demo-write_en.gif" alt="Claude saves a memory and it appears in the feed as a Markdown file, attributed to claude-desktop, with one-click undo" width="820">

## Demo gallery: every feature, really running

Each clip re-types a **verbatim capture of the real CLI** on a small Korean
demo vault (regenerate: `docs/assets/make_gifs.py`, outputs included in the
script, nothing is mocked).

| | |
|---|---|
| **Instant search** `--fast` · 0 embeddings, 3.8ms<br><img src="docs/assets/demo5_en.gif" width="420"> | **Conflict scan** `lemory conflicts` · memory vs memory<br><img src="docs/assets/demo6_en.gif" width="420"> |
| **AI-write approval gate** pending → approve<br><img src="docs/assets/demo7_en.gif" width="420"> | **Drift detection** `lemory drift` · memory vs reality<br><img src="docs/assets/demo8_en.gif" width="420"> |
| **Scope operators** `tag:` `folder:` `path:` `after:` `before:`<br><img src="docs/assets/demo9_en.gif" width="420"> | **Time-aware** "…lately" → latest decision ranks first<br><img src="docs/assets/demo10_en.gif" width="420"> |
| **Typo repair** FoundatoinDB → FoundationDB<br><img src="docs/assets/demo12_en.gif" width="420"> | **Full-scale validation** KorQuAD 9,663 paras × 60,407 Q<br><img src="docs/assets/demo11_en.gif" width="420"> |

## The console

`lemory up` or `lemory serve` → `http://127.0.0.1:8377/`. 0.4.0 rebuilt the
console on Meta's Astryx design system (`@astryxdesign/*`, MIT). The built
bundle ships inside the package, so there is nothing extra to install; the
sources are in `web/`. ⌘K palette (find · go · act), ⌘J quick capture,
`G` + letter go-to chords (`G T` for 오늘), Alt 1…8, `?` for the shortcut
sheet; shortcuts keep working with the Korean IME on. A first-run flow
shows live index progress.

- **오늘 Today**: today's daily note plus a zero-LLM briefing (open loops,
  on this day, notes worth resurfacing, recent AI writes)
- **받은함 Inbox**: quick captures, web clips and imported documents land
  here; file them with folder / tag / link suggestions and duplicate
  warnings, or discard them. KakaoTalk import lives here too
- **노트 Notes**: folder navigation, read ⇄ edit (CodeMirror, `[[`
  autocomplete), properties, backlinks and unlinked mentions, a local graph,
  and the L0/L1/L2 view an agent gets
- **묻기 Ask**: streaming cited answers, `/검색` and `/기억` commands, voice
  input and read-aloud when `lemory[assistant]` is installed
- **복습 Review**: pending AI writes, contradiction pairs, broken links and
  spaced-recall cards, keyboard-driven
- **기억 Memory**: fragment list, the pyramid, cases and skills, and
  **활동 Activity** (what AI clients read and wrote, by day, per-client
  counts, undo for AI writes)
- **그래프 Graph**: the whole-vault interactive graph
- **설정 Settings**: vault · model · search · connected AI · display (theme,
  density) · about. API keys are never entered here; they come from the
  environment or `~/.lemory/env`

Old bookmarks (`#/overview`, `#/knowledge`, `#/search`, `#/assistant`,
`#/health`) redirect to the new screens. Below is the 0.4 console on a
fictional demo vault (the interface is in Korean).

<img src="docs/assets/console-notes.png" alt="Console notes screen: folders and tags, a note in reading mode, backlinks and outgoing links" width="820">

| | |
|---|---|
| **Today**: journal, recently edited, often opened<br><img src="docs/assets/console-today.png" width="420"> | **Graph**: colored by folder, wikilinks and mentions<br><img src="docs/assets/console-graph.png" width="420"> |

## Files vs rows: why this beats a memory API for personal knowledge

The closest thing to Lemory is mem0's OpenMemory (local MCP memory with a
dashboard). The difference is what a "memory" *is*:

| | **Lemory** | OpenMemory (mem0) | supermemory self-host | basic-memory | qmd |
|---|---|---|---|---|---|
| A memory is | **a Markdown file you own** | a row in Postgres+Qdrant | a record in its binary's store | a Markdown file | (read-only index) |
| Runs as | 1 process, 1 SQLite file | Docker: Postgres + Qdrant + UI | 1 binary + external embeddings | pip package | bun CLI |
| Ingests your existing notes | **yes, that's the point** | no (chat-extracted memories) | uploads | partially | yes |
| Ingest LLM calls | **0** | per-conversation extraction | API-side | 0 | 0 |
| Dashboard | timeline + undo + clients | memory CRUD UI | console | none | none |
| Retrieval, measured by us | **multi-hop 1.000 · ~3 ms** | mem0 OSS: 0.579 · 212 ms | 0.579 · 327 ms | not benchmarkable¹ | 0.526 · 0.6-59 s |
| Korean retrieval | **CJK-bigram FTS + typo repair** | EN-first | EN-first | EN-first | EN-first |
| Leaving costs | nothing, files stay | export/migrate | export/migrate | nothing | nothing |

<sub>¹ basic-memory is graph-navigation-first; it has no ranked retrieval to
measure. All measured numbers from the same harness, same models, same
corpus, measured through August 2026: [methodology](BENCHMARKS.md).</sub>

Extraction-based memories (rows) are *summaries of* what you said: lossy at
write time, unverifiable later. File-based memory retrieves the actual note,
with the date, in context. That's also why retrieval quality is measurable
here at all.

## Proof on real data, not our own synthetic sets

**Questions the way people actually ask them** (paraphrased, Korean question
over English notes, keyword shorthand, typos; full-support@8):

<div align="center">
<img src="docs/assets/chart_robustness.svg" width="840" alt="Robustness across paraphrase, Korean, keyword, typo">
</div>

**Multi-hop, against the LLM-graph field.** Your `[[wikilinks]]` and
unlinked title mentions *are* the knowledge graph. Reading them for free
scored higher than the graphs competitors pay LLM pipelines to build:

<div align="center">
<img src="docs/assets/chart_multihop.svg" width="840" alt="2-hop questions: Lemory 1.000 vs LLM-graph pipelines">
</div>

| | **Lemory** | LightRAG | MemPalace | mem0 | cognee | supermemory | LlamaIndex | qmd |
|---|---|---|---|---|---|---|---|---|
| Multi-hop answer-in-context@8 | **1.000** | 0.807¹ | 0.596 | 0.579 | 0.561 | 0.579 | 0.649 | 0.526 |
| 2-hop questions only | **1.000** | 0.738 | 0.452 | 0.548 | 0.405 | - | 0.524 | 0.381 |
| Ingest, 54 notes | **0 LLM calls, ~30 s** | 165 calls, 14 min | local embeds | 1-2 calls/note | ~45 min | API-side | 0 | 0 |
| Retrieval latency (p50) | **~3 ms** | 7.5 s² | ~1 s³ | 212 ms | ~5 s | 327 ms | 649 ms⁴ | 0.6-59 s |
| 한국어 질문 (full-support) | **0.950** | - | 0.350 | - | - | - | - | - |

<sub>¹ Generous to LightRAG: its merged entity+relation+chunk context blob is
larger than the 8 chunks every other system gets. Its LLM-built graph is
real, the best competitor 2-hop score. It just costs an LLM pipeline at
ingest AND at query. ² Includes its per-query LLM keyword-extraction call
under our free-tier rate limit; ~1-2 s on a paid tier. ³ MemPalace CLI
wall-clock incl. process startup, sqlite_exact backend, its marketed
zero-API config. ⁴ LlamaIndex embeds every query via API, uncached;
local-only ~2 ms.</sub>

**Memory benchmarks the field reports.** Full 500-question LongMemEval_S
retrieval, zero API calls, local embedder:

<div align="center">
<img src="docs/assets/chart_longmemeval.svg" width="840" alt="LongMemEval full 500 questions, zero API calls">
</div>

Recall@5 **0.983** on the protocol most headline numbers use, and we lead
with the stricter all-evidence number (0.904) instead of quoting only the
flattering one - the Korean-tuned e5 default improves both over the old MiniLM
(0.972 / 0.857). LOCOMO LLM-judge 0.706 vs mem0's published 0.669 (and on
the key-free retrieval axis, hybrid 0.771 evidence-recall@10 beats both its
own legs); DMR (500 q) 0.694 vs 0.668 same-harness naive RAG
([§7b](BENCHMARKS.md)).

**Roleplay memory - the axis chat companions actually need.** We built and
published **RoleMemQA** ([§7e](BENCHMARKS.md)): 8 personas x 30 dated chat
sessions, 144 code-verified questions across short-term / long-term /
episodic / preference-update / temporal / 2-hop / abstention memory. Keyless
Lemory answers the memory-store question - *does the right session surface?*
- at **doc@1 0.977** (update-type 1.000 with **zero** stale-preference
traps), beating its own vector (0.938) and BM25 (0.820) legs at ~1ms. It
also caught two real defects we then fixed: recency must anchor to the
memory's own timeline (not the wall clock), and chat boilerplate must not
own the lexical leg.

**[KorQuAD 1.0](https://korquad.github.io/)**, 140 real Korean Wikipedia
articles, 400 human-written questions - keyless local (e5-small-ko-v2):

| System | Recall@1 | Recall@5 | MRR@10 |
|---|---|---|---|
| **Lemory** (hybrid+graph) | **0.930** | 0.980 | **0.951** |
| BM25 | 0.900 | **0.985** | 0.937 |
| Vector-only RAG | 0.840 | 0.953 | 0.887 |

<sub>For most of this project's history BM25 won this table and we printed
that anyway, because SQuAD-family questions are written while looking at the
passage and vocabulary overlap is total. The 2026-07 Korean retrieval work
(IDF-weighted verbatim detection, jamo-level stem matching, syllable typo
repair) finally flipped it. The old table stays in the git history; the
robustness chart above is still the number that matters for real memory
queries. The 400-question sample wobbles ±2 questions on coverage ties; a
10x sample (4,000 questions) measures the current code at r@1 0.9795
(BENCHMARKS §7e).</sub>

**[KorMapleQA](benchmarks/data/kormapleqa/README.md)** is our contribution
back: 2,075 questions over the real namuwiki MapleStory domain (1,469
documents). Infobox facts, entity-masked references, 2-hop over real
wikilinks with shortcut-proof verification, temporal, keyword/반말/typo
registers, and verified-absent abstention questions. 100% code-generated
and machine-verified: reproducible with zero API keys, no LLM drafting
bias. e2e with a Gemini generator: containment-EM 0.617, and 7 of 8
unanswerable questions correctly refused.

Real vaults we didn't write are in the suite too: Steph Ango's (Obsidian
CEO) public vault and the official Obsidian Help vault
([§5d](BENCHMARKS.md)).

## Korean is a first-class citizen

Most of this space treats Korean as an afterthought. Lemory treats it as a
benchmark suite:

- **Hangul + kana + hanzi bigram indexing**: 조사가 붙은 어절, mixed-script
  runs like `ナイトロード나이트로드`, and JMS/CMS name tables all match.
  unicode61 tokenizers glue those into unmatchable tokens; bigrams fix it.
- **Syllable-level typo repair**: `메플이스토리` finds 메이플스토리. Adjacent
  transposition costs one edit (Damerau-Levenshtein over syllables), the way
  Korean typos actually happen. First-syllable typos are covered by a
  second-character index.
- **Morphology-aware verbatim detection**: jamo-level stem matching survives
  conjugation (`만든` matches `만들었다`), ㄹ-drop, and 띄어쓰기 variation.
  Question furniture (`~한 인물은?`) is stripped before coverage is scored.
- Queries in Korean over English notes score 0.950 full-support where BM25
  gets 0.250 and MemPalace 0.350.

## What it feels like

```
$ lemory ask "3분기 킥오프에서 예산 얼마로 잡았지?"                 # meetings
$ lemory ask "데이터플랫폼팀 리드가 누구고 무슨 일 하는 팀이지?"      # org / people
$ lemory ask "재택근무 정책, 작년이랑 지금이랑 뭐가 달라졌지?"        # policy diff over time
$ lemory ask "자바스크립트 이벤트 루프 뭐였지? 내 노트 기준으로"      # study notes
$ lemory ask "카오스 벨룸 가기 전에 준비물 뭐라고 적어놨더라?"        # game prep notes
$ lemory ask "오사카에서 갔던 그 라멘집 이름이 뭐였지?"              # travel log
```

The ones plain RAG structurally can't do:

```
$ lemory ask "프로젝트 아틀라스 리드가 좋아하는 DB가 뭐더라?"
# multi-hop: Atlas note → [[lead]] wikilink → that person's note has the answer

$ lemory ask "요새 내가 읽던 책 뭐였지?"
요즘 읽는 책은 어스시의 마법사이다 [1, 3].     # temporal: the *current* book
$ lemory ask "3월에 읽던 책은?"                # asking about March reaches history

$ lemory search "tag:회의록 folder:2026 예산"   # scoping operators, all modes
$ lemory remember "VPN 갱신은 매년 3월, 담당 김하늘" --tags ops   # write from the CLI
$ lemory import-chats conversations.json        # ChatGPT/Claude export → searchable notes
$ lemory import kakao "카카오톡 대화.txt" --me 나  # KakaoTalk export → one note per day (re-import safe)
$ lemory import file 계약서.hwpx                 # 한글 document → inbox note (.hwp needs lemory[hwp])
$ lemory capture --url https://example.com/post  # a web page's article → inbox
$ lemory today                                  # briefing: open loops, on this day, resurfaced notes
$ lemory review --go                            # spaced recall, one card at a time
$ lemory grep CUST-0088                         # exact match + line numbers → lemory read <path> --start N
$ lemory connect ./my_source.py                 # connector SDK: any source → vault notes
$ lemory agents install                         # AGENTS.md so ANY agent uses the vault as memory
$ lemory graph --open                           # the whole vault as an interactive graph
$ lemory context                                # one-call vault digest for any agent
```

Typos are repaired against your vault's own vocabulary (no API). Renames,
deletes, aliases, Korean filenames: the watcher keeps up live.

## Why it performs: mechanism, not magic

- **Multi-hop 1.000 vs 0.53-0.81 (everyone else)**: retrieval expands 1 hop
  along your links, gated by query similarity AND lexical evidence (a
  neighbor chunk that already ranks in BM25's list carries the query's
  residual keywords), capped below direct evidence. Mined at index time
  without an LLM.
- **Robustness 0.95+ vs 0.25-0.67**: dense vectors and BM25 fail in
  *different* ways; weighted RRF fusion covers both. When a query quotes a
  note nearly verbatim (IDF-weighted coverage), BM25's ordering is pinned
  outright; rank-only fusion can't honor a decisive lexical margin.
- **Milliseconds, not seconds**: everything in-process, SQLite FTS5 + numpy.
  Above 20k chunks the vector side auto-switches to an IVF-int8 index
  (still numpy only): **1M chunks = 5.9 ms/query, recall@10 1.000 vs exact,
  732 MB RAM** ([§12b](BENCHMARKS.md)). We also benchmarked *replacing*
  SQLite (DuckDB, LanceDB) and published why we didn't
  ([report](docs/STORAGE.md)).
- **Cost that rounds to zero**: content-addressed embedding cache; the free
  Gemini tier runs ~250 questions/day; a fully on-device mode (Korean-tuned e5
  embeddings + Gemma 4 answers on llama.cpp, no daemon) for airgapped/망분리
  environments where zero bytes may leave the machine.

## For developers

```python
import lemory
lemory.configure(vault="~/Obsidian/MyVault")
lemory.index()
print(lemory.ask("what did I decide about pricing?").text)
```

For TypeScript/Node (Vercel AI SDK, LangChain.js, plain agents) there is a
zero-dep client
in [`clients/js`](clients/js): `new Lemory({client: "my-agent"}).search(...)`.

For Python frameworks, drop the vault into an existing pipeline
(`lemory.integrations`, soft deps, tested against both):

```python
from lemory.integrations.langchain import LemoryRetriever     # langchain-core
from lemory.integrations.llamaindex import LemoryLlamaRetriever  # llama-index-core
```

Self-hosting: `docker build -t lemory . && docker run -p 127.0.0.1:8377:8377
-v ~/vault:/vault lemory`. Something broken? `lemory doctor` checks vault,
index integrity, FTS5, embedder and generator in one shot. Paste its output
into your issue.

Adopted from [Cerebras' enterprise KB write-up](https://www.cerebras.ai/blog/how-we-built-our-knowledge-base)
(credited, like the mex nod): **post-ranking neighbor expansion**: once
ranking is final, each winning chunk is re-joined with the tail/head of its
neighboring chunks so the preconditions and caveats that chunking split
apart aren't lost (`context_neighbors`; always on in the console assistant,
opt-in for ask() so published e2e numbers stay exact). Their other core
moves (hybrid lexical+vector+recency fused with RRF, per-source result
caps, LLM-free MCP primitives with the agent as orchestrator, thread
distillation) are architecture Lemory already shipped and measured.

Recent additions the gap analysis asked for: `lemory ask --deep` (since
0.4.0 the answer model may request up to three more rounds of search /
exact match / line reads / link following before it answers; opt-in, more
LLM calls, answer quality not measured yet); `lemory grep` / `lemory read`
(exact match over raw note text and line-range reads, `--json` for agents);
`lemory backup` / `restore` (index +
usage state; your notes are already your files); `index_docx = true` (stdlib
Word text extraction); and the **mobile story**: `lemory serve --host 0.0.0.0`
+ `api_token` in lemory.toml → phone/tailnet clients authenticate with
`Authorization: Bearer <token>` while localhost stays zero-setup.

A negative result, published per policy: **semantic fallback links**
(cosine-nearest edges for linkless notes) were built, measured on a delinked
multihop corpus, and REFUTED: verbatim title mentions alone fully recover
(1.000) while sem edges score below no-graph even when mentions can't fire
(`benchmarks/run_linkless.py`). Shipped default-off as an opt-in; the honest
takeaway is that Lemory's multihop already survives linkless vaults through
mention links, and similarity edges are not relational bridges.

REST on `lemory serve`: `GET /search` · `POST /ask` (with `deep`) ·
`GET /context` · `POST /memory` · `POST /append` · `POST /memory/trash` ·
`POST /index` · `GET /status`, plus the console API (`/api/search`,
`/api/grep`, `/api/read`, `POST /api/ask/stream`, `/api/today`,
`/api/capture`, `/api/import/kakao`, `/api/import/file`, `/api/review`,
`/api/events`, `/api/index/progress`, ...) and MCP at `/mcp`. Browser
writes from a foreign `Origin` get 403 (extend with `allowed_origins`) and
request bodies are size-capped. Identify your integration with the
`X-Lemory-Client` header (or `lemory mcp --client <name>`) and it shows up
attributed in the console's activity timeline.

Obsidian sidebar plugin (3-file copy install), PDF indexing
(`pip install 'lemory[pdf]'`, `index_pdf = true`), every retrieval knob in
[`lemory.toml`](docs/GUIDE.md), engineering deep-dives in
[BENCHMARKS.md](BENCHMARKS.md) · [docs/STORAGE.md](docs/STORAGE.md) ·
[docs/COMPETITIVE.md](docs/COMPETITIVE.md).

## How it works

```
 your vault (*.md) ──watch──► parse: frontmatter · tags · [[links]] · dates
                                 │
                                 ▼
              one SQLite file: chunks · BM25 · link graph · embed cache
                              + event timeline        + IVF-int8 (big vaults)
                                 │
 query ─► typo repair ─► dense + lexical (RRF fusion) ─► title & recency boosts
                                 │
                        1-hop graph expansion   ← multi-hop answers come from here
                                 │
                                 ▼
              dated, cited context ─► LLM ─► answer [n]

 save_memory ─► duplicate check ─► plain .md in your vault ─► searchable next question
```

Search is local and LLM-free: single- to low-double-digit milliseconds on
small vaults, p50 about 75 to 105 ms on the 940-session vault of the
December 2026 measurements. One embedding call per query (cached), one
generation call per `ask()` (more with `--deep`). The answer context is
sized to the answer model automatically: 40 chunks / 40,000 chars for a
cloud model, 8 / 14,000 for a local one. Questions that ask for exact
wording get 8 / 14,000.

## Honesty section

- **The December 2026 numbers are model-graded, dev-split and small-n.**
  Haiku answered and Haiku graded, on the very questions the 0.4.0 defaults
  were tuned on (EngramaBench excepted); only the EngramaBench (English and
  Korean) and HERB held-out splits have been spent, once.
- **Work material (HERB) is still weak**: entity cards lifted dev from 0.45
  to 0.60 (14 questions), but held-out is 0.46 (46 questions); more than
  half of the person and document-content questions still fail. With 40
  chunks, dev (51 questions) is 0.44 → 0.54 (measured after the held-out
  run, dev only).
- **Questions that connect facts the notes never state together** are the
  weakest conversational family (held-out 0.50 English, 0.42 Korean).
- There is no public Korean long-term-memory QA benchmark, so there is no
  external Korean leaderboard; our Korean answer numbers come from an
  unofficial pooled setting of a machine-translated LongMemEval.
- Multi-query (`multi_query`) and agentic search (an answering agent
  calling search / grep / read itself) exist but are off by default: they
  did not win on these sets, and agentic search costs extra model calls.
  The product's `ask --deep` is a similar loop whose own quality has not
  been measured yet. The Kiwi morpheme leg (`lemory[ko]`) is off because it
  did not win either.
- 0.4.0's test suite passed on Windows (864 passed, 3 skipped); Linux CI has
  not run on this tree yet, and the clean-install rehearsal did not exercise
  `lemory mcp` over stdio, daemon start/stop, or the `pdf` / `llama` /
  `assistant` extras.
- The items below are measurements from through August 2026 (v0.3.0 era).
- Verbatim quote-the-document questions used to favor pure BM25 and we
  printed that for as long as it was true. It stopped being true in the
  2026-07 Korean retrieval round (KorQuAD table above); the git history
  keeps the old numbers.
- On qmd's headline mode Lemory now leads on quality too: 0.875 vs 0.769
  on identical questions once the Korean-tuned e5 default landed (it was a
  tie, 0.775, under the old MiniLM). The ~3,700x latency gap was always there.
- kepano's small English vault nearly saturates for dense-only retrieval;
  vector-only edges us there by one question and BENCHMARKS says so.
- 2-hop full-support on the ~42k-chunk namuwiki corpus is hard for every
  system we measured; the e5 default lifts our local number to 0.477 (from
  0.141 under MiniLM), now ahead of qmd's 0.333 (which costs 60 s/query).
  BENCHMARKS keeps it as a standing challenge.
- LOCOMO/LongMemEval judged numbers use stratified samples sized for API
  budgets; `--all` flags run the full sets. Other teams' published numbers
  use different generators/judges and are quoted as context, not victory
  laps. Zep reports DMR 94.8 with a GPT-4-class setup; we don't claim it's
  beaten.
- We benchmarked replacing SQLite itself (DuckDB, LanceDB:
  [full report](docs/STORAGE.md)). LanceDB's FTS is genuinely ~5x faster
  than our FTS5 path on a worst-case corpus; we publish that and stay on
  SQLite anyway. It wins the other four axes (incremental sync x82, PK
  lookups x75, two-process access, zero native deps).
- mem0/cognee/supermemory/LightRAG comparisons on KorMapleQA use a labeled
  400-note subcorpus protocol because their per-note LLM ingest is billed;
  the full-corpus columns fill in when someone funds the API bill.

## Roadmap

- [ ] PyPI (`pip install lemory`) · [ ] Obsidian community plugin listing
- [x] AI write path + dashboard timeline with undo · [x] client attribution
- [x] Memory consolidation (duplicate flags + related links)
- [x] Link suggestions · [x] interactive graph export · [x] assistant skills
- [x] PDF indexing (opt-in) · [x] ANN index for 1M-chunk vaults
- [x] chat-export import (ChatGPT/Claude) · [x] KorMapleQA benchmark
- [x] web clipper (`capture --url`) · [x] KakaoTalk and 한글 (HWP/HWPX) import
- [x] today briefing · inbox · spaced review · [x] Claude answers · MCP over HTTP
- [ ] image OCR / audio transcription (opt-in extras)
- [ ] multi-vault profiles

## Contributing

`uv venv && uv pip install -e ".[dev,mcp,local,pdf]" && pytest`: about 860
tests, fully offline. To work on the console: `npm install && npm run build`
in `web/` (output goes to `src/lemory/interfaces/console/dist`).
[CONTRIBUTING.md](CONTRIBUTING.md) · 한국어 이슈/PR 환영합니다.

Local-first by design. The trust model, the localhost server's guards
(CORS + Host-allowlist against DNS-rebinding; since 0.4.0 also an Origin
check on state-changing requests and request-body caps), and how to report a
vulnerability are in [SECURITY.md](SECURITY.md).

**[한국어 README](README.md)** · MIT

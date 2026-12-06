# Lemory benchmarks

All systems share the same corpus, chunking, and Gemini embeddings; they differ
only in retrieval strategy (for mem0: its own full OSS pipeline with the same
Gemini models). Generator model, prompt, and context budget are identical in the
end-to-end eval. Benchmark corpora and code live in `benchmarks/`; multi-hop
gold labels are correct by construction (relations wired deterministically in
code, prose leakage scrubbed and verified; see `gen_multihop.py`).

Environment note: run on a Gemini free-tier key; retrieval latency numbers
exclude the query-embedding API call (identical for every system).

## 0. Market position: every head-to-head, one table (v0.3.0-era harnesses, through 2026-08)

Every row below is **measured by us, on the same harness as Lemory** (same
corpus, same models where applicable, code in `benchmarks/`), with the
engine and competitor versions of the date of each run (up to 2026-08,
Lemory 0.3.0 and the work merged after it); they were not re-run for 0.4.0.
When these were taken we knew of no other project in this market publishing
cross-tool same-harness numbers; these regenerate from committed scripts.
The last column marks where the competitor genuinely leads.

| System (★ at time of test) | Shared axis | Them | **Lemory** | Where they win |
|---|---|---|---|---|
| mem0 (~40k★) | multi-hop answer-in-context@8, same Gemini | 0.579 | **1.000** | SDK breadth, hosted option |
| cognee v1.3 (~10k★) | same, keyless local | 0.632 @ 5.7 s | **1.000 @ 3.5 ms** | pipeline framework flexibility |
| LlamaIndex | same, same embeddings | 0.649 | **1.000** | ecosystem size |
| LightRAG (37.6k★, EMNLP'25) | same, same Gemini | 0.807 | **1.000** | best external 2-hop (0.738); real LLM graph |
| MemPalace (57.2k★) | same + Korean axis | 0.596 · ko 0.350 | **1.000 · ko 0.950** | 1-hop verbatim lookups (1.000) |
| qmd (tobi/qmd) | full-support@8, 329 q | 0.769 @ 59.5 s | **0.887 @ 0.11 s** | zero-config single binary |
| memvid v1 (16k★) | Korean paragraph recall@1 | 0.050 (EN control: 0.933) | **0.958** | multimodal (clip/whisper), Rust/Node SDK |
| EchoVault v0.5 | Korean recall@1, offline | 0.867 @ 0.5 ms | **0.975 @ 3.8 ms** (fast) | raw FTS latency |
| Vestige v2.2.1 | Korean recall@1, embedder ON | 0.217 @ 571 ms | **0.967 @ 21 ms** | FSRS/contradiction cognitive features |
| Hindsight (vectorize-io) | Korean recall@1, both LLM-free local (§4j) | best 0.233 @ 59 ms · default 0.142 @ 7.0 s | **0.983 @ 40 ms · fast 0.967 @ 6.9 ms** | LLM-extraction retain, LongMemEval harness rigor |
| Omnisearch / Smart Connections | Obsidian-native search (§4g) | below | **leads** | in-app UX, zero install friction |

Against **published** headline numbers (different setups, not same-harness,
so labeled, not claimed as wins): mem0's own LOCOMO judge score is 0.669 where
our same-condition all-Gemini run scores Lemory 0.706 (§7); Zep's DMR 94.8
uses a GPT-4-class generator+judge we don't reproduce; in our controlled
ablation Lemory leads its own baseline +2.6pt (§7b); MemPalace markets
"96.6% R@5 (any) LongMemEval, zero API"; our full-500 zero-API run: **0.983
any@5 / 0.904 all@5** (§7d), and we publish the stricter "all" number too.

Scale is validated separately: 1M-chunk ANN at 5.9 ms recall@10 1.000 (§12b)
and the full-KorQuAD stress run (ALL 9,663 paragraphs × ALL 60,407 human
questions, keyless): **r@1 0.858 / r@5 0.961** (§6c).

The 0.4.0 self-measurement on public memory sets, with answer accuracy
(Haiku answerer + Haiku grader, dev split, small n) and its weak spots, is
§15. It has no rows here because no other system was run on that harness.

## 1. Multi-hop retrieval (LemoryBench, 57 questions / 54-note vault)

Full-support@8 = both gold notes for a 2-hop question retrieved in the top 8:
the precondition for a correct multi-hop answer.

| System | Full-support@8 (2-hop) | Full-support@8 (all) | Recall@1 | MRR@10 | ms/query* |
|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 1.000 | 1.000 | 2.139 |
| Lemory w/o graph (ablation) | 0.357 | 0.526 | 1.000 | 1.000 | 1.396 |
| Vector-only (naive RAG) | 0.381 | 0.544 | 0.965 | 0.982 | 0.249 |
| BM25 (lexical) | 0.429 | 0.579 | 0.825 | 0.912 | 0.761 |

## 2. Single-hop retrieval (SQuAD v2 dev, real external data)

18 Wikipedia articles as notes (~1,200 paragraphs), 300 real questions. 
Hit = retrieved chunk is from the gold article and contains a gold answer.

| System | Recall@1 | Recall@3 | Recall@5 | Recall@8 | MRR@10 | ms/query* |
|---|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 0.812 | 0.955 | 0.965 | 0.968 | 0.881 | 7.001 |
| Lemory w/o graph (ablation) | 0.840 | 0.955 | 0.970 | 0.970 | 0.897 | 5.675 |
| Vector-only (naive RAG) | 0.777 | 0.927 | 0.965 | 0.985 | 0.855 | 5.991 |
| BM25 (lexical) | 0.818 | 0.948 | 0.968 | 0.973 | 0.881 | 6.424 |

## 3. End-to-end QA: LemoryBench (synthetic multi-hop)

Same Gemini generator and prompt for every system; only retrieval differs. Token-F1 / containment-EM vs gold answers (30 questions).

| System | F1 | EM (contain) | n |
|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 30 |
| BM25 (lexical) | 0.467 | 0.467 | 30 |
| Vector-only (naive RAG) | 0.433 | 0.433 | 30 |

Failure mode of the baselines is uniform: the bridge note is found, the answer
note isn't, and the pinned generator honestly replies "unknown".

## 3b. End-to-end QA: 실제 나무위키 메이플스토리 (real data)

Same Gemini generator and prompt for every system; only retrieval differs. Token-F1 / containment-EM vs gold answers.

| System | F1 | EM (contain) | F1 (2-hop) | F1 (1-hop) | n |
|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 0.594 | 0.640 | 0.481 | 0.762 | 50 |
| Vector-only (naive RAG) | 0.562 | 0.620 | 0.432 | 0.758 | 50 |
| BM25 (lexical) | 0.406 | 0.460 | 0.366 | 0.466 | 50 |

## 4. External system: mem0 (OSS)

mem0 with the identical Gemini LLM/embedder, default fact-extraction
pipeline, local Qdrant. Shared metric: answer-in-context@8: the gold
answer string appears in the top-8 retrieved texts (LemoryBench, 57 q).

| System | Answer-in-context@8 |
|---|---|
| **Lemory** (hybrid + graph) | 1.000 |
| Vector-only (naive RAG) | 0.561 |
| BM25 (lexical) | 0.667 |
| mem0 OSS (Gemini backend) | 0.579 |
| LlamaIndex (VectorStoreIndex, same embeddings) | 0.649 |

mem0 by hops: 1-hop 0.667, 2-hop 0.548 · 212 ms/query (p50) · ingestion ran its
LLM fact-extraction once per note (rate-limited; resumable state file).

## 4b. External system: cognee (OSS), re-run on v1.3.0 (2026-07-15)

Same 54-note multi-hop vault, default local stores (LanceDB + Kuzu graph).
Two regimes, because cognee's `cognify` is LLM-native (it extracts an
entity/relationship graph and summaries with ~2 LLM calls per chunk; there is
no LLM-free ingest path):

**(a) cognee's cloud best-case (v1.2, Gemini).** flash-lite for graph
extraction + gemini-embedding-001 @768d, the strongest setup we could give it.

**(b) cognee keyless-local (v1.3.0, this machine).** To match Lemory's keyless
story we pointed cognee at a local OpenAI-compatible endpoint (llama.cpp server)
+ Fastembed multilingual-MiniLM-L12 (384d). **Key finding: cognee cannot ingest
reliably with a small local model**: its Instructor/Pydantic structured
extraction raised fatal `ValidationError`s (missing schema fields) with
**Gemma-4-E4B** and **Qwen2.5-3B**, crashing `cognify` mid-run. Only **Qwen2.5-7B**
completed the graph build (**cognify: 28 min** for 54 notes).

| System | Answer-in-context@8 | 1-hop | 2-hop | p50 latency | ingest |
|---|---|---|---|---|---|
| **Lemory** (hybrid + graph, keyless e5-ko) | **1.000** | **1.000** | **1.000** | **3.5 ms** | ~0.1 s, 0 LLM |
| cognee v1.3.0 `CHUNKS` (keyless, Qwen2.5-7B + e5-MiniLM) | 0.632 | - | - | 5656 ms | 28 min, ~2 LLM/chunk |
| cognee v1.2 `CHUNKS` (cloud Gemini, best-case) | 0.561 | 1.000 | 0.405 | 4994 ms | ~45 min |
| cognee v1.2 `GRAPH_COMPLETION` (native graph-QA) | - | - | - | - | (e2e F1 0.394) |

cognee 1.3.0's incremental updates (Topic Index, "truth-subspace" reranking,
more search modes) lift keyless CHUNKS retrieval to 0.632 but do not close the
gap: Lemory is still **1.000 at ~1,600× lower query latency and no LLM at
ingest**, and cognee remains unusable keyless without a 7B-class local model.
cognee's *recommended* multi-hop mode, `GRAPH_COMPLETION_COT`, is a multi-round
LLM reasoning loop: keyless-local on the same 7B it ran **~2 min/query** (10 of
57 in ~20 min) before we stopped it; impractical for interactive use without a
fast cloud LLM, whereas Lemory answers from retrieval in milliseconds. No
Korean-specific support in cognee (Korean quality is entirely the plugged-in
LLM/embedder). cognee's own headline benchmark (BEAM 0.79) is first-party and
self-judged; treat as a target, not ground truth.

## 4c. External system: LlamaIndex (OSS framework)

The 'build it yourself' path most teams take first: `llama-index-core`
VectorStoreIndex over the same 54-note vault, default SentenceSplitter
chunking, cosine top-8, with the SAME gemini-embedding-001 @768d as every
other row (custom adapter over Lemory's batched client). Fifth externally
measured system (`benchmarks/run_llamaindex.py`).

| System | Answer-in-context@8 | 1-hop | 2-hop | Full-support@8 |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 1.000 | 1.000 |
| LlamaIndex VectorStoreIndex | 0.649 | 1.000 | 0.524 | 0.596 |

Latency p50: 649 ms as shipped (its retrieval embeds every query via the API,
uncached); 1.8 ms local-only with a pre-embedded query; the gap to Lemory is
architectural (no cache, no lexical leg, no graph), not compute.

## 4d. Query robustness (real-world phrasings)

The multi-hop questions re-asked as committed variants: an English
paraphrase, a natural Korean phrasing (Korean query → English notes),
a terse keyword lookup, and a typo'd version (1-2 injected typos).
Metric: full-support@8 against the original gold notes. Lemory's typo
resilience comes from local did-you-mean correction over the vault
vocabulary (zero API calls; hybrid pipeline only, baselines stay pure).

| System | original | paraphrase | korean | keyword | typo |
|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 0.982 | 0.950 | 1.000 | 1.000 |
| MemPalace (external, §4f) | 0.596 | 0.643 | 0.350 | 0.554 | 0.667 |
| Lemory w/o graph (ablation) | 0.544 | 0.446 | 0.275 | 0.464 | 0.526 |
| Vector-only (naive RAG) | 0.544 | 0.464 | 0.475 | 0.482 | 0.491 |
| BM25 (lexical) | 0.579 | 0.429 | 0.250 | 0.482 | 0.404 |

(re-measured 2026-07-11 after the ANN/scoping/BM25-two-phase changes;
variants file unchanged, baselines unchanged.)

## 4e. External system: LightRAG (HKU, EMNLP 2025, 37.6k stars)

`benchmarks/run_lightrag.py`: its extraction LLM = gemini-2.5-flash-lite
(same as the cognee run), embeddings = gemini-embedding-001 @768d (same as
Lemory), flagship "mix" mode with `only_need_context`, top_k=8. The metric is
GENEROUS to LightRAG: its merged entity+relation+chunk context blob is larger
than the 8 chunks every other system receives.

| | answer-in-context@8 | 1-hop | 2-hop | ingest (54 notes) | p50 query |
|---|---|---|---|---|---|
| LightRAG (mix) | 0.807 | 1.000 | 0.738 | 165 LLM calls · 14 min | 7.5 s¹ |
| **Lemory** | **1.000** | 1.000 | **1.000** | **0 LLM calls · ~30 s** | **~3 ms** |

<sub>¹ mix mode makes an LLM keyword-extraction call per query; 7.5 s includes
our free-tier rate limit; expect ~1–2 s on a paid tier. Still 3 orders of
magnitude above lexical+graph retrieval that needs no per-query LLM.</sub>

Honest read: LightRAG's LLM-built graph is the real thing: its 2-hop score
(0.738) is the best of any external system we've measured, far above the
~0.45-0.58 wall (mem0/cognee/supermemory/MemPalace). The difference is the
bill: an LLM pipeline at ingest AND at query buys LESS multi-hop coverage
than reading the wikilinks the user already wrote for free.

## 4f. External system: MemPalace (57.2k stars, Apr 2026)

`benchmarks/run_mempalace.py`: configured exactly as its own headline
markets: `sqlite_exact` backend + bundled local embeddinggemma ONNX, "zero
API calls", verbatim storage. Vault mined with its own CLI; queries through
`mempalace search --results 8`; answer-in-context over the full CLI output an
agent would consume (generous: includes drawer metadata beyond raw chunks).

| | aic@8 | 1-hop | 2-hop | paraphrase | korean | keyword | typo | p50 |
|---|---|---|---|---|---|---|---|---|
| MemPalace | 0.596 | 1.000 | 0.452 | 0.643 | 0.350 | 0.554 | 0.667 | ~1 s¹ |
| **Lemory** | **1.000** | 1.000 | **1.000** | **0.982** | **0.950** | **1.000** | **1.000** | **~3 ms** |

<sub>¹ CLI wall-clock including Python process startup. Its daemon mode
would be faster; the quality numbers are unaffected by process overhead.</sub>

Honest read: on 1-hop lookups MemPalace is perfect: verbatim storage works.
On 2-hop questions it hits the same ~0.45 wall as every embedding-first
system, because no similarity search follows a link it can't see. And with
no Korean-specific lexical path, Korean queries over English notes collapse
to 0.350 (Lemory's Hangul-bigram FTS + cross-lingual fusion: 0.950).

Optional LLM query expansion (`--expand`) was also measured: paraphrase 0.911, korean 0.950, typo 0.825; no better than the LLM-free pipeline on this corpus, which is why it stays off by default (saves one LLM call per query).

## 4g. Obsidian-native rivals: Omnisearch (BM25 plugin) · Smart Connections (semantic plugin)

The two search tools an Obsidian user most likely already has. Both measured
2026-07-11 on the same corpora and metrics as every other row.

**Omnisearch v1.29.3**: headless harness (`benchmarks/run_omnisearch.mjs`)
built from the plugin's own cloned source: the real MiniSearch library, its
exact SEPARATORS regex (loaded from `src/globals.ts` at bench time, not
transcribed), its OR-of-AND-groups query combination, default weights
(basename 10 / directory 7 / H1-3 6/5/4 / tags 2), default fuzziness 0.1,
prefix≥3, document-level index; everything except the Obsidian UI around it.

| full-support@8 | natural question | 2-hop | korean | keyword | typo | maple | law |
|---|---|---|---|---|---|---|---|
| Omnisearch | 0.000 | 0.000 | 0.000 | 0.232¹ | 0.000 | 0.000 | 0.000 |
| **Lemory** (local) | **0.860** | **0.810** | **0.850** | **0.893** | **0.772** | **1.000** | **1.000** |

<sub>¹ keyword 1-hop is Omnisearch's home turf and it is genuinely good there
(0.867 hops-1); the 0.232 overall reflects 2-hop keyword queries (0.000).</sub>

Honest read: this is not a "gotcha": Omnisearch is a quick-switcher-style
lookup tool and doesn't claim to answer questions. That's the point: its AND
semantics return **zero results** for any natural-language phrasing, every
Korean question (조사-carrying tokens never match), and every typo'd query
despite its fuzzy matching. A vault search that answers questions, Korean,
typos AND keyword lookups is a different category of tool.

**Smart Connections (2.4.x)** is measured as its retrieval core: the default
local embedding model it ships (`TaylorAI/bge-micro-v2`, confirmed from
smart-embed-model's models.json), pure cosine over the same chunks, no
lexical leg, no graph (`benchmarks/bench_smartconn.py` runs it through the
same fastembed runtime as Lemory's local mode; same chunking, so this
isolates model + architecture, which favors it if anything).

| full-support@8 | multihop | 2-hop | paraphrase | korean | typo | maple | law | kepano |
|---|---|---|---|---|---|---|---|---|
| SC-class (bge-micro-v2, cosine) | 0.456 | 0.262 | 0.446 | 0.475 | 0.404 | 0.727 | 0.842 | **1.000** |
| **Lemory** (local, MiniLM-era) | **0.860** | **0.810** | **0.821** | **0.850** | **0.772** | **1.000** | **1.000** | 0.955 |

<sub>The two "Lemory (local)" rows in §4g were measured on the retired MiniLM
default; the current e5-small-ko-v2 default measures higher on the same axes
(headline in §5e). The comparison against SC-class / Omnisearch (architecture,
not embedder) is unchanged.</sub>

Honest read: on the small English personal vault (kepano) dense-only
saturates and edges Lemory by one question, consistent with §5d. Everywhere
else the missing lexical leg and missing graph cost it 2-4x on multi-hop and
~2x on Korean/typo robustness, with an **English-only** embedding model as
the default for a tool whose users write in every language.

## 4h. The 2026 LLM-knowledge-graph wave (Graphify · Understand-Anything · openwiki · OpenKB · obsidian-second-brain · codegraph)

2026년 봄의 스타 급상승 도구들은 공통 아키텍처를 공유한다: **파일마다 LLM
파이프라인을 돌려** 그래프/위키를 만들고, 어시스턴트 스킬로 배포하며,
인터랙티브 graph.html을 대표 산출물로 내민다. 정직한 분류부터: Graphify
(22k★)·Understand-Anything(54.7k★)·codegraph는 **코드베이스** 도구다.
개인 노트/메모리와 도메인이 다르고, 이 문서의 검색 벤치마크 대상이
아니다. openwiki(LangChain)·OpenKB(Vectify)는 문서→LLM 유지 위키로 직접
경쟁군이지만 **인제스트와 질의 모두 LLM 키가 필수**라 키 없는 환경
재현·비교가 불가능하다(키 확보 시 측정 예정).

측정 가능한 축(같은 산출물의 비용):

| | 그래프 소스 | 1,469노트 그래프 생성 | 질의 비용 | 배포 |
|---|---|---|---|---|
| Graphify/UA류 | LLM 추출(문서 패스) | 문서당 LLM 호출 × 1,469 (+분 단위) | 어시스턴트 LLM | 스킬 |
| openwiki/OpenKB | LLM이 위키 작성·유지 | 코퍼스 전체 LLM 컴파일 | LLM 추론 검색 | CLI+스킬 |
| **Lemory** | **사용자가 이미 쓴 wikilink+멘션** | **~1초, LLM 0회** (`lemory graph`) | ~ms 로컬 하이브리드 | MCP + `lemory skill install` |

이 라운드에 추가된 편이성 패리티: `lemory graph`(자체완결 인터랙티브
HTML: 캔버스 포스 레이아웃, 폴더 색, 검색, 이웃 탐색; 24,850엣지
나무위키 볼트에서 안정성 헤드리스 검증)와 `lemory skill install
claude-code|codex|cursor`(볼트를 장기기억으로 다루는 법을 어시스턴트에게
가르치는 SKILL.md 원커맨드 설치). 성능 축은 §5e KorMapleQA에서 키 없이
실행 가능한 실경쟁자(qmd·MemPalace)와 직접 비교한다.

## 4i. BEIR: the standard IR benchmark, run keyless (retrieval recall, not answer gen)

RAG lives or dies on one question: **does the gold document land in the
retrieved context?** BEIR is the field-standard suite for exactly that. We run
Lemory's *keyless* stack (e5-small-ko-v2 + CJK-bigram BM25 + wikilink graph,
RRF fusion, no API key) over BEIR's own corpus/queries/qrels straight from
HuggingFace, and read the numbers against published baselines and Lemory's own
single legs. `python benchmarks/run_beir.py <name>` reproduces each row; each
doc is one note, evaluated note-level at BEIR's standard NDCG@10 plus Recall.

| Dataset | Lemory hybrid | dense (e5-ko) | bm25 | Published BM25 / e5-small |
|---|---|---|---|---|
| SciFact | **0.6899** | 0.6829 | 0.6766 | 0.665 / 0.674 |
| NFCorpus | **0.3459** | 0.3207 | 0.3182 | 0.325 / 0.335 |
| ArguAna | 0.3210 | **0.4022** | 0.2595 | 0.315 / ~0.46 |
| SciDocs | **0.1673** | 0.1647 | 0.1474 | 0.158 / 0.13 |
| FiQA | 0.2819 | **0.3406** | 0.2391 | 0.236 / ~0.37 |

<sub>FiQA's first attempt appeared to hang for hours; that turned out to be a
real O(text × titles) defect in the unlinked-mention pass at 57k documents,
since replaced with a linear Aho-Corasick automaton (see CHANGELOG); the full
57,638-doc / 71,609-chunk index now builds in ~43 min (embedding-bound) and
queries at ~50 ms p50 in the IVF regime. FiQA reads like ArguAna: hybrid beats
published BM25, dense leads the top-10 (paraphrase-heavy finance questions),
and hybrid's **R@100 0.612 vs dense 0.555** shows fusion still retrieves MORE
gold; ranking it into the top-10 is the (opt-in) reranker's job.</sub>

<sub>The *Published* column is approximate reference points from the BEIR paper
and the intfloat e5-small-v2 model card, not re-measured here; the controlled
claim is Lemory's hybrid vs **its own** dense/bm25 legs, all three measured on
the identical harness and corpus.</sub>

(Recall@100 in every row is high: SciFact 0.939, NFCorpus 0.251[hard set],
ArguAna 0.987, i.e. **the gold is almost always retrieved**; ranking is the
remaining variable.)

**Reading it honestly.** On SciFact and NFCorpus the hybrid clears both its own
legs *and* the published e5-small/BM25 baselines; fusion earns its keep when
the two legs are comparable. On **ArguAna the hybrid (0.321) drops below its own
dense leg (0.402)**: ArguAna is the well-known BEIR adversarial case (retrieve
the *counter*-argument, deliberately low lexical overlap), where a weak BM25 leg
(0.259) fed into fixed-weight RRF demotes gold that dense had ranked well. This
is not an implementation slip: hybrid/BM25 under-perform dense on ArguAna
across the BEIR literature.

**Why we don't "fix" it by re-weighting fusion.** The obvious lever (lower
`w_bm25`) would recover ArguAna and **wreck Korean**, where BM25 is
load-bearing (조사/verbatim morphology, §5–6: BM25 0.560 full-support drives the
Korean gains, dense-only 0.140 on the retired MiniLM). The fusion weights are
tuned for the Korean-first target on purpose. The demotion is a *ranking*
problem on an already-retrieved gold (ArguAna R@100=0.987), so the right tool
is the reranker, which reorders without touching fusion:

| ArguAna (n=300 subset) | NDCG@10 | R@10 |
|---|---|---|
| hybrid (fusion only) | 0.3478 | 0.7367 |
| **hybrid + Qwen3-Reranker-0.6B (top-50)** | **0.4428** | **0.8533** |
| _dense-only, reference_ | _0.4022_ | _0.8193_ |

| SciFact (n=300, full) | NDCG@10 | R@10 |
|---|---|---|
| hybrid (fusion only) | 0.6899 | 0.8076 |
| **hybrid + Qwen3-Reranker-0.6B (top-50)** | **0.6970** | **0.8254** |

The cross-encoder lifts ArguAna **+9.5pt NDCG@10 / +11.7pt R@10**, clearing not
just the fusion loss but dense-only: the retrieved-but-mis-ranked gold gets
pulled into the top-10. It also holds on SciFact where fusion was already strong
(+0.7pt), so the reranker is a **monotone** accuracy lever: biggest where fusion
is weakest, never negative. Cost is latency (top-50 cross-encoding, ~5–9 s/query
on CPU), which is why the reranker is the opt-in high-accuracy mode
(`reranker = true`), not the default fast path (~12 ms/query).

**The e5-ko trade-off, stated plainly.** ArguAna dense (0.402) sits ~5pt under
published e5-small (~0.46): dragonkue's Korean fine-tune costs a little English
argument-retrieval. That is the deliberate bargain of a Korean-first default:
the same embedder scores dense 0.86 vs generic MiniLM's 0.14 on Korean semantic
retrieval (§5). Users on English-only corpora can set any fastembed model in one
line; the default optimizes for the language the tool is built for.

## 4j. External system: Hindsight (vectorize-io), same-harness, both LLM-free

[Hindsight](https://github.com/vectorize-io/hindsight) is Vectorize's MIT
agent-memory engine (arXiv "Hindsight is 20/20", 4-network memory, its own
LongMemEval harness), the most honestly-armed direct rival in this space.
Same harness as every section above: KorQuAD 113 real paragraphs · 120 human
questions · paragraph recall@1 · end-to-end p50
(`benchmarks/run_hindsight_korean.py`, results in
`benchmarks/work/results_hindsight_korean.json`). Hindsight ran in its
officially supported no-LLM configuration (`LLM_PROVIDER=none` → chunks-mode
retain, per its own `none_llm.py` docstring) on embedded Postgres (pg0), the
same LLM-0 condition Lemory always runs in. Five configurations, steelmanned:

| System (configuration) | recall@1 | p50 | index |
|---|---|---|---|
| **Lemory keyless** (e5-ko hybrid) | **0.983** | 40.4 ms | seconds |
| **Lemory fast** (lexical only, zero embeddings) | **0.967** | **6.9 ms** | 〃 |
| Hindsight default (bge-small-en + ms-marco CE) | 0.142 | 6,999.8 ms | 48.3 s |
| Hindsight ml-e5 (sentence-transformers) + CE | 0.142 | 6,917.8 ms | 17.9 s |
| Hindsight ml-e5 (ST) + reranker off | 0.225 | 97.3 ms | 17.7 s |
| **Hindsight best**: ONNX ml-e5 (e5 prefixes applied) + reranker off | **0.233** | 59.4 ms | 13.9 s |
| Hindsight ONNX ml-e5 + CE | 0.142 | 6,755.3 ms | 13.6 s |

Root causes, not just scores:

- **The English cross-encoder reranker pins recall at 0.142 regardless of
  embedder**: it re-sorts the top-300 fused candidates with an English-only
  ms-marco model, erasing whatever the retrieval legs found (three different
  embedder configs all converging on the same 0.142 is the fingerprint), and
  costs ~7 s/query on CPU. The default install ships in this state.
- **Even fully steelmanned it reaches 0.233**: Hindsight's own ONNX provider
  (whose default model IS multilingual-e5-small, with query/passage prefixes
  correctly applied) plus reranker off. That is 1/4.2 of Lemory's hybrid and
  still 4× behind Lemory's *embedding-free* fast mode. Structural remainder:
  its BM25 leg tokenizes on whitespace through `to_tsquery('english')` (zero
  recall on Korean), and unweighted RRF fuses the dead legs (BM25, graph,
  temporal, and no entities in chunks mode) with the one live semantic leg.
- **Side finding**: the sentence-transformers ("local") provider path skips
  e5 prefixes entirely (0.225 vs 0.233 for the same model via ONNX).
- Indexing: seconds (Lemory, LLM-0, content-hash cache) vs 13.9–48.3 s
  (Hindsight, same no-LLM mode: Postgres round-trips + link building).
- Scope, stated honestly: this measures the **retrieval layer on Korean**.
  Hindsight's home axis (LLM-extraction retain + judged LongMemEval) is a
  different one; a same-harness pass there is on the roadmap via its adapter
  interface. What we absorbed from Hindsight (the belief/evidence split with
  in-place belief revision) is documented in `docs/COMPETITIVE.md`.

## 5. Korean corpus: 실제 나무위키 메이플스토리 (1,469 real documents)

All documents categorized under 메이플스토리 in the public namuwiki 2021-03-01 dump (867k docs scanned): 33,375 chunks, 24,850 real wikilink edges. QA drafted by LLM, kept only if code-verified: answer appears ONLY in the gold note, no title leakage (see gen_maple_real_qa.py).

| System | Full-support@8 | Recall@1 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 0.820 | 0.820 | 0.980 | 0.895 |
| Lemory w/o graph (ablation) | 0.700 | 0.860 | 0.960 | 0.900 |
| Vector-only (naive RAG) | 0.660 | 0.700 | 0.920 | 0.796 |
| BM25 (lexical) | 0.560 | 0.540 | 0.860 | 0.688 |

## 5b. Korean corpus: 메이플스토리 (나무위키-style, Korean)

Real game entities/terminology; relations wired by code, QA gold by construction.

| System | Full-support@8 | Recall@1 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 1.000 | 1.000 |
| Lemory w/o graph (ablation) | 0.818 | 1.000 | 1.000 | 1.000 |
| Vector-only (naive RAG) | 0.818 | 1.000 | 1.000 | 1.000 |
| BM25 (lexical) | 0.818 | 0.939 | 1.000 | 0.965 |

## 5c. Korean corpus: 전세사기 관계법령 (Korean legal)

Real statutes (주택임대차보호법, 전세사기특별법 등); QA answers code-verified to appear in gold notes.

| System | Full-support@8 | Recall@1 | Recall@5 | MRR@10 |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 1.000 | 1.000 |
| Lemory w/o graph (ablation) | 0.947 | 1.000 | 1.000 | 1.000 |
| Vector-only (naive RAG) | 0.895 | 1.000 | 1.000 | 1.000 |
| BM25 (lexical) | 0.895 | 1.000 | 1.000 | 1.000 |

## 5e. KorMapleQA: 2,075문항 결정적 한국어 RAG 벤치마크 (신규, 자체 공개)

`benchmarks/data/kormapleqa/`: 실제 나무위키 메이플스토리 도메인(1,469
문서) 위에서 100% 코드로 생성·기계검증된 2,075문항: 인포박스 단일사실
981 · 엔티티 마스킹 215(제목 부스트 무력화) · 실링크 2-hop 128(지름길
차단 검증) · 시간 83 · 키워드/반말속어/음절오타 변형 각 220 · 부재검증
무응답 8. LLM 초안이 없어 API 키 0개로 재현되고 초안 편향이 없다.
KorQuAD(문어 단일홉)와 LongMemEval(영어 대화)이 안 재는 축들을 잰다.
상세: `benchmarks/data/kormapleqa/README.md`.

**gold-doc@1 / gold-doc@8** (문서 수준: 문서 단위 시스템과 공정 비교;
로컬 임베더 e5-small-ko-v2 @ chunk 882. ANN 리콜 수정(42k 청크는 exact
스캔, config의 `ann_threshold` 주석 참조) 후 정식 러너
`run_kormapleqa.py`로 재측정. 이전 공표 0.628/0.889는 IVF 빌드 리콜
손실을 포함한 값이었다):

| 시스템 | 전체 @1 | 전체 @8 | 질문형 @8 | 마스킹 @8 | 2-hop(fs) | 시간 @8 | 키워드 @8 | 구어체 @8 | 오타 @8 |
|---|---|---|---|---|---|---|---|---|---|
| **Lemory (Gemini 임베딩)** | **0.664** | **0.906** | **0.915** | **0.856** | **0.977 (0.344)** | **0.928** | **0.982** | **0.900** | **0.796** |
| **Lemory** (로컬 e5-small-ko-v2, 키 제로) | **0.641** | **0.899** | **0.920** | **0.777** | **0.969 (0.438)** | 0.916 | **0.991** | **0.941** | 0.750 |
| BM25 (Lemory의 CJK-bigram 인덱스¹) | 0.412 | 0.756 | 0.746 | 0.730 | 0.781 (0.133) | 0.783 | 0.964 | 0.900 | 0.446 |
| Vector-only (e5-small-ko-v2) | 0.539 | 0.889 | 0.922 | 0.600 | 0.969 (0.195) | **1.000** | 0.973 | 0.964 | **0.777** |
| Smart-Connections-class | 0.075 | 0.200 | 0.220 | 0.047 | 0.117 (0.000) | 0.434 | 0.209 | 0.214 | 0.200 |
| Omnisearch (실제 MiniSearch) | 0.112 | 0.149 | 0.062 | 0.014 | - (0.000) | 0.133 | 0.945² | 0.077 | 0.041 |

<sub>¹ BM25 행도 Lemory의 색인 발명품(한글/CJK 바이그램 FTS) 위에서 돈다.
순정 FTS라면 Omnisearch처럼 무너진다. 같은 색인 위에서 하이브리드는 @1
+21.6pt, 오타 +29.1pt, 2-hop fs +34.4pt를 더 얹는다 (한국어 특화 e5 밀집
레그가 BM25 위에 크게 보탠다).
² Omnisearch의 키워드 1-hop 0.945는 진짜 실력(홈그라운드); 같은 시스템이
질문형·구어체·오타에서 0.0x인 것이 이 벤치마크의 요점.</sub>

이 벤치마크가 직접 견인한 개선 3건 (각각 가드 배터리 검증 후 채택; 아래
델타는 당시 로컬 MiniLM 임베더 기준 개발 기록이며, 절대 수치는 위 e5 표가
대체한다):
한국어 음절 Damerau-Levenshtein 오타 교정(오타 축 0.341→0.591), 가나·한자
CJK 바이그램(마스킹·표기 질문의 원인이 혼합 스크립트 토큰 접착이었다;
BM25 마스킹이 0.39→0.74로 뛴 것도 이 색인 변경), **어휘 증거 그래프
확장**(BM25 top-48에 든 이웃 청크가 코사인 대신 확장을 게이팅; 이 변경
하나로 multihop 가드가 로컬 임베더에서 만점(1.000/1.000/1.000), robustness
0.86/0.80/0.85/0.89/0.77 → **1.00/0.95/0.88/0.98/0.95**, kepano recall@1
0.864→0.909).

**실제 메모리 시스템 경쟁자 2종** (완전 로컬로 실행 가능한 전부:
`run_kormapleqa_external.py`; mem0/cognee/supermemory/LightRAG는 LLM 키
필수라 키 확보 시 측정):

| | 전체 doc8 | n | p50/query | 비고 |
|---|---|---|---|---|
| **Lemory** | **0.899** | 2,067 | **~0.11 s** (42k청크 exact; 일반 볼트 수 ms) | 하이브리드+그래프 (e5-small-ko-v2) |
| MemPalace 3.5 (57k★) | 0.033 | 2,067 | 0.76 s | sqlite_exact+번들 embeddinggemma; 한국어 대규모에서 붕괴 (자체 §4f korean 0.350과 정합) |
| qmd `search` (BM25) | 0.092 | 2,067 | 0.09 s | AND 시맨틱스; 키워드 축만 0.846 |
| qmd `vsearch` | 0.657 | 280† | 4.2 s | embeddinggemma 벡터 |
| qmd `query` (로컬 LLM 풀파이프라인) | **0.774** | 84† | **59.5 s** (CPU) | 인제스트 임베딩 33분 56초 |

<sub>† 층화 시드 샘플(지연 제약). **동일 문항 재대결(n=329)**: 한국어 특화 e5
기본으로 Lemory-local **doc8 0.887 @ ~0.11s** vs qmd query **0.769 @ 59.5s**:
품질 우위(+10.6pt)를 **~3,700× 빠르게**. (구 MiniLM 기본에선 0.775로 동률권
이었다.) 벡터 모드(vsearch)는 품질·속도 모두 밀린다(0.657@4.2s).</sub>

**LLM 인제스트 경쟁자 (400노트 서브코퍼스 프로토콜, flash-lite 추출,
동일 질문 310개·같은 Gemini 임베딩; `run_kormapleqa_llm_rivals.py`)**:

| | 전체 doc8 | 인제스트 | p50/query |
|---|---|---|---|
| **Lemory (동일조건)** | **0.926** | 임베딩만 (LLM 0회) | **14 ms** |
| mem0 OSS | 0.619 | **60분** LLM 사실추출 | 0.44 s |
| LightRAG (mix) | 인제스트 362/400에서 중단¹ | 노트당 LLM 그래프추출 | - |

mem0는 전 축 열세(단일사실 0.53/0.95, 2-hop fs 0.05/1.00, 오타 0.52/0.82).
cognee/supermemory/openwiki/OpenKB는 비용·계정 제약으로 미측정 유지.

<sub>¹ LightRAG는 서브코퍼스 400노트 중 362개까지 LLM 그래프추출을 마친
시점에 무료 Gemini 크레딧이 소진(429 prepayment depleted)되어 질의 단계에
도달하지 못했다. 부분 결과로 행을 채우지 않는다. 유료 키가 생기면 완주
후 기재한다. 이 자리를 비워두는 것 자체가 "LLM 인제스트 파이프라인은
API 예산이 곧 병목"이라는 이 표의 논지다.</sub>

**e2e (생성+채점, flash, 175 층화문항 + 무응답 8)**: containment-EM
0.617 (kw 0.80 · masked 0.76 · casual 0.68 · single 0.64 · typo 0.56 ·
temporal/twohop 0.44), **무응답 7/8 정확 거절**(환각 1); 코퍼스에 없는
답을 지어내지 않는다. `run_kormapleqa_e2e.py`, p50 7.5s(생성 왕복 포함).

Gemini 임베딩 행(2026-07-12 재측정)은 마스킹 문항에서 조금 더 앞선다(로컬 e5
0.777 → Gemini 0.856). 2-hop full-support는 여전히 전 시스템 공통 난제로, 로컬
e5 0.477 · Gemini 0.344 · qmd query 0.333(60초) 모두 0.3~0.5권이다(로컬 e5가
오히려 앞선다). 로컬 체제 한정 과제로 IDF 인지 커버리지
게이트가 다음 후보. 무응답 8문항은 e2e 채점용 플래그(answerable=false)로
분리. Gemini 체제 가드 재검증(동일 날짜): multihop·law·maple·temporal 만점
유지, robustness 1.000/0.982/0.950/1.000/1.000, KorQuAD recall@1 0.930:
**BM25(0.9275)를 처음으로 추월** (§6의 '아직 BM25가 이긴다' 문장은 이제
역사적 기록).

## 5d. Real public Obsidian vaults (kepano · obsidian-help)

The "not our benchmark" benchmark: two real, independently-authored vaults.
**kepano**: Steph Ango's (Obsidian CEO) public personal vault, MIT, committed
with attribution (51 content notes; stub-heavy, property-heavy: the messy
reality). **obsidian-help**: the official Obsidian documentation vault
(171 notes, densely interlinked; fetched at bench time by `prep_help.py`).
QA drafted by LLM and code-verified against RAW note text (answer only in the
gold note, no title leakage; enrichment pseudo-chunks excluded from drafting
and verification). kepano 22 questions (incl. frontmatter-fact questions),
help 55 questions (30 2-hop).

**obsidian-help** (hub-linked docs, the graph-expansion stress test):

| System | Full-support@8 | 2-hop | Recall@1 | MRR@10 |
|---|---|---|---|---|
| **Lemory** | **0.836** | **0.700** | **0.800** | **0.854** |
| Vector-only | 0.691 | 0.433 | 0.709 | 0.798 |
| BM25 | 0.655 | 0.400 | 0.673 | 0.787 |

**kepano** (real personal vault, the stub-note stress test):

| System | Full-support@8 | 2-hop | MRR@10 |
|---|---|---|---|
| Lemory (stub enrichment on, default) | 0.955 | **1.000** | 0.932 |
| Lemory without stub enrichment (ablation) | 0.909 | 0.500 | 0.932 |
| Vector-only | **1.000** | 1.000 | 0.930 |
| BM25 | 0.909 | 1.000 | 0.847 |

Honest notes, in both directions:

- **Stub enrichment is the real win of this round**: on the real personal
  vault it doubles 2-hop full-support (0.500 → 1.000) by making property-stub
  notes findable (flattened frontmatter + backlink context as one extra
  indexed pseudo-chunk). Zero LLM calls, index-time only, ablated above.
- **Vector-only edges Lemory by one question on kepano** (1.000 vs 0.955,
  n=22): on a 51-note vault at k=8, dense retrieval over the same enriched
  index nearly saturates. We print it; small-n, but real.
- **The graph-expansion redesign was almost a self-inflicted wound**: the
  first version (unconditioned degree normalization + gain-ranked budget)
  regressed help to 0.600 and the synthetic multihop guard to 0.842. The
  shipped version (hub-threshold normalization, budget applied after
  query-similarity weighting, seed notes eligible for boosts) restores every
  guard (multihop 1.000, law/maple 1.000, SQuAD/KorQuAD unchanged) and beats
  the pre-round code on help precision (recall@1 0.745 → 0.800, MRR 0.834 →
  0.854) and on robustness (paraphrase 0.946 → 0.982, korean 0.950 on the
  2026-07-12 re-verify).
  Full-support on help is unchanged from pre-round (0.836); the redesign's
  value is precision, robustness, and a measured defense against hub-graph
  flooding, not a recall jump.
- **graph_hops=2 (HippoRAG-style deeper propagation) showed no gain on any
  corpus**: shipped as an opt-in config, default stays 1. Measured, not
  adopted.

## 6. Real external data: KorQuAD 1.0 (한국어 위키피디아, 인간 작성 질문)

140 real Korean Wikipedia articles as notes; 400 human-written dev questions (seeded sample of 5,774). Hit = chunk from the gold article containing a gold answer span.

**This older Gemini-regime table has BM25 ahead, and we reported it** (SQuAD-family
questions quote the passage vocabulary, which is BM25's best case). It has since
been overtaken: the keyless-e5 default (§6b) and the 2026-07-12 Gemini re-verify
(§5e) both put Lemory's KorQuAD recall@1 above BM25 (0.935 vs 0.900 / 0.930 vs
0.928). The robustness section shows the same content in the user's own words:
BM25 0.25–0.48, Lemory 0.95+.

| System | Recall@1 | Recall@5 | MRR@10 | e2e EM (40q) |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 0.908 | 0.985 | 0.943 | 0.900 |
| Vector-only (naive RAG) | 0.855 | 0.968 | 0.902 | 0.925 |
| BM25 (lexical) | 0.923 | 0.993 | 0.952 | 0.950 |

The Lemory row reflects the verbatim-lean tuning pass
(`benchmarks/sweep_verbatim.py`): the per-query verbatim detector now flips to
a stronger lexical weight (gate 0.75→0.60, boost 1.8→2.4), lifting recall@1
0.895→0.908 and e2e EM 0.875→0.900 on this corpus and **halving the gap to
BM25 (3.6→1.5 pt)**, while the multi-hop (1.000) and robustness
(0.946/0.975/0.982/0.965) guards stayed exactly unchanged. Pushing the boost
further (3.0) starts costing paraphrase robustness, so this is the knee of
the curve, not the end of it.

## 6b. Keyless laptop regime: Korean morphology + the verbatim pin (dev history)

> This section documents the keyless-local hardening as it was measured on the
> **then-default MiniLM embedder**. The default is now the Korean-tuned
> e5-small-ko-v2, whose dense leg is far stronger on Korean (keyless-local
> KorQuAD hybrid recall@1 **0.935**, KorMapleQA doc@8 **0.899**; see §5e). The
> RRF-margin gate and verbatim pin below still ship and still help; the absolute
> "weak dense leg" numbers here are the historical record of why they were added.

**KorQuAD 1.0 on the current keyless-local default** (e5-small-ko-v2 @ chunk 882,
400 human-written questions; the numbers README quotes):

| System | Recall@1 | Recall@5 | MRR@10 |
|---|---|---|---|
| **Lemory** (hybrid + graph) | **0.935** | 0.980 | **0.954** |
| BM25 | 0.900 | **0.985** | 0.937 |
| Vector-only | 0.840 | 0.953 | 0.887 |

Everything above runs on Gemini embeddings. In the older **keyless local mode**
(fastembed multilingual MiniLM, CPU, zero API calls) the dense leg was far
weaker on Korean, and rank-only RRF let that weak leg corrupt decisive
lexical wins: a chunk mediocre in *both* legs outranks a decisive BM25 top-1,
because RRF sees ranks, not margins. On KorQuAD/local, hybrid recall@1 was
0.525 vs BM25's 0.923, a 40 pt hole (Gemini regime: 1.5 pt). With the e5
default this hole is gone (0.935 vs 0.900), but the margin gate stays.

Two fixes, both LLM-free (`retrieval/search.py`):

* **Korean-aware verbatim coverage**: the coverage detector was blind to
  Korean morphology: 조사-carrying tokens ("본명은") never substring-match
  note text, question-focus nouns ("~을 일으킨 인물은?", the Korean
  "who/what") deflated the denominator, and conjugation (ㄹ-drop: "만든" /
  "만들었다") broke syllable-level stem matching. Now: stem match with 1-2
  char suffix tolerance, jamo-level fallback with final-받침 drop, final
  topic-marked focus-noun exclusion (explicit questions only), and Korean
  interrogative/glue-word stop list.
* **The reciting pin** (`verbatim_pin_gate` 0.65, `verbatim_pin_head` 3):
  when a top-3 BM25 chunk covers ≥65 % of the query's content tokens, the
  query is reciting a note: BM25's top-3 is pinned above everything and the
  tail stays fused (pinning the whole list froze ranks 4-8 at a scale graph
  expansion and recency reweighting can't reach; head-only pinning gained
  law recall@1 +10.5 pt and fixed the temporal superseded-trap while keeping
  every verbatim gain). Paraphrased / cross-lingual / typo'd queries never
  reach this coverage (measured: 0 % at ≥0.9, ≤9 % at ≥0.8 on the robustness
  variants), so their fusion is untouched.

Measured (local embedder, 400 KorQuAD q / 300 SQuAD q, gate swept 0.60–0.90
with every corpus above as guard):

| | recall@1 | recall@8 | MRR@10 | gap to BM25 @1 |
|---|---|---|---|---|
| KorQuAD before | 0.525 | 0.813 | 0.639 | −39.8 pt |
| **KorQuAD after** | **0.825** | **0.945** | **0.873** | **−9.8 pt** |
| SQuAD before | 0.690 | - | - | - |
| **SQuAD after** | **0.760** | - | - | - |

Guards: multihop 0.860, korean 0.850, typo 0.772, keyword 0.893, law/maple
full-support 1.000, kepano 0.955, temporal 0.818, all bit-identical to
pre-change; paraphrase *improved* 0.804 → 0.821 (high-coverage paraphrases
are lexically close to gold, so the pin helps them too). Gate 0.60 starts
costing multihop/korean/keyword, which is why 0.65 ships.

**Korean latency at namuwiki scale.** On the real 1,469-note / 33k-chunk
maple_real corpus, the OR-query's single-syllable grams ('이/은/의') matched
nearly every row and forced FTS5 to score the whole table: 272 ms/query for
the BM25 leg, 303 ms for hybrid. Multi-syllable words are already covered by
their bigrams, so the query now keeps unigrams only for single-syllable runs,
re-emitting the stem for 2-syllable noun+조사 / verb+어미 forms ('윌의'→'윌',
'읽던'→'읽', the forms whose stems bigrams can't see). The index side is
unchanged (no reindex):

| maple_real (33k chunks, local) | before | after |
|---|---|---|
| BM25 leg ms/query | 272 | **48** (5.6×) |
| hybrid ms/query | 303 | **68** (4.5×) |
| hybrid recall@1 | 0.700 | **0.720** |
| KorQuAD recall@1 / ms | 0.825 / 8.3 | **0.845 / 3.4** |

Every guard (multihop / robustness / law / maple / kepano / SQuAD / temporal)
stayed flat: the dropped unigram matches were noise BM25's IDF already
scored ≈0; what changed is that FTS5 no longer has to *evaluate* them.

One honest local-regime note: on maple_real with the weak local embedder,
graph expansion currently *costs* full-support at ranks 5-8 (no-graph 0.660
vs 0.600): its relevance gate leans on cosine estimates that are close to
noise on this corpus (vector-only recall@1 is 0.200 here vs 0.700 for the
Gemini regime). With Gemini embeddings the same expansion is worth +12 pt
(§5). Weak-embedder graph gating is an open item; the numbers above are the
default configuration either way.

<sub>2026-07 update (e5-ko @882, exact-recall regime): the trade persists at
smaller magnitude and is now a *deliberate* one. Graph on: KorMapleQA doc@8
0.899 / twohop full-support 0.438; graph off: 0.919 / 0.234. A budget/floor
sweep (`graph_expand_budget` 4-8 × `graph_sim_floor` 0.25-0.35) moved
nothing: shrinking the budget lost fs without recovering doc@8. We keep the
graph on because full-support is what answers multi-hop questions; single-hop
purists can set `graph_expansion = false`.</sub>

## 6c. KorQuAD at FULL scale: all 9,663 paragraphs, all 60,407 questions

The stress test for "엄청 큰 데이터로 검증": the **entire KorQuAD v1.0 train
set** as one vault: every unique paragraph (9,663 → 9,747 chunks) competing
as a distractor for every question, and **every human-written question**
(60,407, no sampling). Keyless local (e5-small-ko-v2), zero API calls,
`benchmarks/run_korquad_full.py` (data download command in its header).
Indexing: 602 s for the whole corpus, 0 LLM calls.

| Mode | recall@1 | recall@5 | p50 | p95 |
|---|---|---|---|---|
| hybrid (default) | **0.858** | **0.961** | 90.5 ms | 147.3 ms |
| fast (lexical-only) | 0.831 | 0.939 | 29.9 ms | 71.5 ms |

Two honest observations:

1. **The small-corpus fast-mode win inverts at scale.** On the 113-paragraph
   harness fast beat hybrid (0.975 vs 0.967); with 85× more distractors
   hybrid leads by +2.8pt r@1. More competing paragraphs = more near-miss
   lexical collisions, and the vector leg's paraphrase matching is what
   breaks them. This is exactly why hybrid stays the default and fast is the
   as-you-type/polling mode.
2. **Latency grows with corpus size and we print it anyway.** p50 90.5 ms at
   9.7k chunks (vs ~14-21 ms at 113 chunks): query embedding on CPU plus a
   bigger FTS/matrix. Still interactive, and `fast` stays at 30 ms p50 for
   surfaces that need instant feedback. Numbers from a shared cloud CPU;
   a desktop CPU runs lower.

No memory/RAG competitor publishes a full-corpus KorQuAD number to compare
against; the row exists so OUR claims are anchored at real scale, not at a
cherry-picked sample size.

## 6d. JSQuAD: Japanese, measured (the CJK claim is not Korean-only)

Nobody in this market measures Japanese either. The ENTIRE JSQuAD (JGLUE)
validation set (4,442 human-written Japanese questions over 1,145 unique
Japanese Wikipedia paragraphs, all indexed as one vault), keyless local,
paragraph recall, `benchmarks/run_jsquad.py`:

| Arm | recall@1 | recall@5 | p50 |
|---|---|---|---|
| **hybrid (default)** | **0.864** | **0.950** | 11.1 ms |
| fast (lexical) | 0.848 | 0.932 | 3.4 ms |
| vector only | 0.837 | 0.946 | 1.2 ms |
| bm25 only | 0.848 | 0.932 | 3.3 ms |

Honest read: hybrid leads every own-leg baseline out of the box: the
kana/kanji bigram FTS (built for Korean's mixed-script tables) plus the
multilingual e5 carry Japanese with zero Japanese-specific tuning. The
hybrid-over-legs margin (+1.6pt) is smaller than on Korean, exactly what
"tuned for Korean, works for CJK" should look like; we claim measured
competence, not Japanese leadership.

## 7. Memory benchmark: LOCOMO (long-term conversational memory, 160-question stratified sample)

The benchmark mem0/zep report on. Same Gemini flash generator + LLM judge for every system; adversarial category excluded (mem0 protocol). mem0's published overall judge score is 0.669 (their own eval, gpt-4o-mini).

<sub>Historical regime (MiniLM embedder + Gemini judge era). The judge axis
needs an API key to re-run; the current-stack keyless retrieval axis is the
second table below.</sub>

| System | evidence_recall@10 | judge_acc | judge_multi_hop | judge_open_domain | judge_single_hop | judge_temporal |
|---|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 0.894 | 0.706 | 0.533 | 0.375 | 0.852 | 0.822 |
| Vector-only (naive RAG) | 0.876 | 0.688 | 0.556 | 0.375 | 0.852 | 0.733 |

**Current stack, keyless (e5-small-ko-v2 @882), retrieval axis**: the same
160-question stratified sample, evidence-recall@10 (fraction of gold dialog
turns present in the retrieved context; no LLM anywhere,
`benchmarks/run_locomo_retrieval.py`):

| System | ev-recall@10 | multi-hop | temporal | open-domain | single-hop | p50 |
|---|---|---|---|---|---|---|
| **Lemory** (hybrid) | **0.774** | 0.660 | **0.844** | **0.561** | 0.870 | 2.7ms |
| Vector-only | 0.767 | 0.691 | 0.778 | 0.522 | 0.889 | 0.4ms |
| BM25 | 0.743 | 0.602 | 0.778 | 0.467 | 0.907 | 1.1ms |

Hybrid wins the aggregate (temporal/open-domain carry it); dense leads on
multi-hop: long paraphrased questions where a weak lexical leg drags fusion,
the same structure as ArguAna (§4i), and likewise the reranker's axis to
recover. Chat-log speaker names inflating BM25 term frequency is the
underlying corpus shape.

## 7b. Memory benchmark: DMR / Deep Memory Retrieval (MemGPT/Zep), full 500 questions

MSC-Self-Instruct: recall a fact from a 5-session chat. Session speaker labels inferred from dataset summaries (sessions don't always start with Speaker 1). Published Zep/MemGPT numbers (94.8/93.4) use GPT-4-class generators and their own judges, not directly comparable to this controlled all-Gemini setup. <sub>Historical regime (MiniLM + Gemini judge); judge-only benchmark, needs a key to re-run; Lemory led its ablation then and the current stack's retrieval story is §7d/§7e.</sub>

| System | judge_acc |
|---|---|
| **Lemory** (hybrid + graph) | 0.694 |
| Vector-only (naive RAG) | 0.668 |

## 7c. Memory benchmark: LongMemEval_S (cleaned), 100-question stratified sample

Per-question ~50-session haystacks with dates; includes temporal reasoning, knowledge updates, preference personalization, and abstention. GPT-4o full-context baseline in the paper is ~0.60. <sub>Historical regime (MiniLM + Gemini judge, 100-question sample, small enough that ±3 questions move a column). The current-stack, key-free measurement of the same dataset is §7d (full 500, retrieval), where hybrid leads every column.</sub>

| System | acc_abstention | acc_knowledge-update | acc_multi-session | acc_single-session-assistant | acc_single-session-preference | acc_single-session-user | acc_temporal-reasoning | judge_acc |
|---|---|---|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 0.812 | 0.480 | 1.000 | 0.667 | 0.867 | 0.741 | 0.730 |
| Vector-only (naive RAG) | 1.000 | 0.875 | 0.520 | 1.000 | 0.833 | 1.000 | 0.667 | 0.760 |

## 7d. LongMemEval_S retrieval: FULL 500 questions, zero API calls

The field's headline currency is "R@5 on LongMemEval" measured with a local
embedder and no API (MemPalace markets "96.6% R@5, zero API calls"). This is
the identical protocol on the **entire cleaned S set**: no stratified
sampling, no LLM generator/judge, so the number is directly comparable and
reproducible on a laptop (`benchmarks/run_longmemeval_full.py`). Embedder: the
**e5-small-ko-v2** default. Re-measured on the new default, the Korean-tuned e5
model actually *improves* this English benchmark over the old MiniLM (all@5
0.857→**0.904**, any@5 0.972→**0.983**), consistent with e5-small ranking at or
above all-MiniLM-L6 on English MTEB. Metric is **session-level recall** over the
full 470 evidence-bearing questions (the 30 abstention questions have
none by construction and are excluded, per the LongMemEval retrieval protocol):

| | Recall@5 (all evidence sessions) | Recall@5 (any) | Recall@10 (all) | Recall@10 (any) |
|---|---|---|---|---|
| **Lemory** (hybrid + graph) | **0.904** | **0.983** | **0.923** | **0.987** |
| Vector-only (naive RAG) | 0.853 | 0.978 | 0.855 | 0.981 |

Two definitions are reported because they answer different questions.
**"any"** (at least one evidence session in the top-k) is what most "R@5"
claims in this space measure; Lemory is **0.983** on the full set, in the
neighborhood of the marketed headlines, with a local embedder and no API.
**"all"** (*every* evidence session retrieved, the precondition for actually
answering a multi-session question) is the stricter number we lead with:
0.904. We publish both rather than quoting only the flattering one.

By question type (strict all@5 / any@5, n): knowledge-update 0.986/1.000 (72),
single-session-user 1.000/1.000 (64), single-session-assistant 0.979/0.979
(48), single-session-preference 0.867/0.867 (30), multi-session 0.851/1.000
(121), temporal-reasoning 0.835/0.976 (127). The gap between strict and any on
multi-session / temporal is expected: those questions cite several sessions,
so retrieving *all* of them in 5 is genuinely hard, and exactly why the two
metrics are worth separating.

### Re-verification on a later HEAD (2026-07-18): exact reproduction

A full 470-question re-run on the current code (after the fast-mode /
conflict-scan / approval-gate ports and the shared-ONNX-session OOM fix) and
on a freshly re-downloaded copy of the cleaned S set (mirror
`amyxu/longmemeval-cleaned`, sha256 d6f21ea9d60a0d56…) reproduced the
published row **exactly**: all@5 0.904 / any@5 0.983 / all@10 0.923 /
any@10 0.987, with every per-type score matching (temporal 0.835, multi-
session 0.851, knowledge-update 0.986, …). Confirmations this run adds:

- **No regression from any post-measurement change**, verified end-to-end on
  the full set, not just asserted from guard benches.
- **Dataset-copy equivalence**: the re-downloaded cleaned set behaves
  identically (temporal slice per-question identical), and its hash is now
  recorded above so provenance stays pinned.
- **Recency ablation** (`benchmarks/ablate_lme_recency.py`): re-running all
  127 temporal-reasoning questions with `recency_boost=0` produced
  per-question *identical* results: the recency mechanism has zero effect on
  this benchmark's English queries, as designed (it activates on explicit
  temporal intent, which these questions' phrasing does not trigger).

Postmortem, in the honesty spirit: an interim report from this session
briefly claimed a −4.7pt regression. That number came from reading a stale
`results_longmemeval_full.json` committed in the MiniLM era while the fresh
run writes `summary.json`: a filename mismatch, not a retrieval change. The
runner now writes the canonical filename too, and the per-question
`rows.jsonl` is committed so any future claim can be checked at row level.

### Re-verification on HEAD (2026-08-23): after the context-database rework

A second full 470-question re-run, on the HEAD that carries this cycle's
absorption work: the `belief` fragment type with in-place revision, the
**temporal 4th retrieval leg** + `after:`/`before:` date operators, NFC path
normalization, tiered context loading (L0/L1/L2 + `context_tree`), and the
typed-FTS-failure HTTP contract (#17). Result, row-compared against the
previous record: **all@5 0.9043 (identical), any@5 0.9851 (+0.2pp), all@10
0.9255 (+0.2pp)**; exactly **2 per-question flips** out of 470 (one
single-session-assistant gained, one multi-session lost: rank-boundary
noise, not a mechanism change). Per-type: temporal-reasoning 0.8346 and
knowledge-update 0.9861 are per-question identical.

Two things this proves, one thing it deliberately shows:

- **No regression** from any of the cycle's retrieval changes, verified at
  row level on the hardest full-set benchmark we run, not asserted from
  guard samples.
- **The temporal leg is zero-effect here by design**: it activates on
  explicit time-window intent (`after:2026-07`, "지난주에…"), which
  LongMemEval's English question phrasing does not trigger. Same result as
  the earlier recency ablation, now confirmed for the new leg on all 127
  temporal questions.
- The run also hardened the harness itself: shard-parallel workers
  (`[limit] [shard] [shards]` argv), a **cross-question shared embed cache**
  (LongMemEval haystacks reuse sessions heavily; unique chunks now embed
  once across the whole run, 124k cached vectors), per-worker ONNX
  thread caps, and a gate so partial/limit runs can never overwrite the
  canonical results file.

## 7e. RoleMemQA: 롤플레잉 장/단기 기억 저장소 벤치마크 (신규, 자체 공개)

지금까지의 벤치는 지식베이스 QA였다. 하지만 Lemory의 또 다른 실사용은
**캐릭터 챗/롤플레잉의 기억 저장소**다: 수개월의 멀티세션 대화가 세션당
1노트로 쌓이고(=`lemory import chat`이 만드는 그 레이아웃), 봇은 다음
턴을 위해 "그때 그 기억"을 소환해야 한다. 이 축을 재는 공개 벤치가
마땅치 않아 직접 만들었다: **8 페르소나 × 30세션(약 7개월, 240노트)**,
전부 코드 생성(시드 고정, LLM 0회), 정답 문자열이 골드 세션에만
존재함을 전 볼트 스캔으로 검증(`benchmarks/data/rolememqa/generate.py`).

질문 7종 · 144문항: 단기(직전 세션), 장기(첫 세션 사실, 이후 재언급
없음), 에피소드("둘의 노래", 별명, 약속), **업데이트(선호가 중간에
바뀜; "요즘" 질문에 옛-선호 세션이 함정)**, 시간("N월에 어디
갔었지"), 2홉(선물→산 가게), 거절(언급 없는 사실).

| System (keyless local) | doc@1 | doc@8 | update doc@1 (함정↑골드) | episodic | temporal | 2홉 fs |
|---|---|---|---|---|---|---|
| **Lemory** (hybrid) | **0.977** | **1.000** | **1.000 (0.000)** | 0.938 | **1.000** | **1.000** |
| Vector-only | 0.938 | 1.000 | 0.875 (0.125) | 0.969 | 0.875 | 0.875 |
| BM25 | 0.820 | 0.953 | **0.000 (1.000)** | 0.781 | 1.000 | 1.000 |
| Lemory + Qwen3-Reranker (opt-in) | 0.992 | 1.000 | 1.000 (0.000) | - | - | - |

p50: hybrid ~1.2ms, reranker ~1.5s. (`benchmarks/run_rolememqa.py`)

<sub>외부 시스템 행이 없는 이유: 키 없이 도는 실경쟁자들의 한국어 축은
이미 대규모(2,067문항)에서 측정되어 있다: MemPalace 0.033, qmd search
0.091, Omnisearch 0.148 (§5e). 한국어 롤플레잉 144문항을 다시 돌려도
같은 붕괴를 재확인할 뿐이라 생략한다. mem0/cognee류는 인제스트에 LLM
키가 필수라 이 키리스 벤치의 대상이 아니다(§4b).</sub>

**이 벤치가 잡아낸 두 아키텍처 결함(이번 라운드에 수정):**

1. **아카이브 볼트에서 recency 붕괴.** "요즘 제일 좋아하는 음식은?":
   기억저장소의 "현재"는 벽시계가 아니라 **기억 타임라인의 끝**이어야
   한다. 볼트의 모든 노트가 몇 달 전이면(임포트된 채팅 로그, 쉬었다
   재개한 롤플레잉) 벽시계 기준 지수감쇠는 전부 ~0으로 붕괴해 옛
   선호와 새 선호가 동률이 되고, 축자 매칭이 강한 **옛 세션이
   이긴다**(BM25 함정률 1.000이 그 증거). 수정: vague-recency 앵커를
   `min(지금, 볼트 최신노트)`로 + 축자 핀 선택도 recency 가중.
   결과: update doc@1 0.625 → **1.000**, 함정률 0.375 → **0.000**.

2. **채팅 보일러플레이트가 BM25를 오염.** "약속 잊지마!" 같은 추임새가
   세션마다 반복되면, 흔한 토큰만으로 된 질문("유노랑 한 약속이
   뭐였지?")의 BM25 상위는 전부 그 잡음이다. 수정: 질문의 모든 내용
   토큰이 코퍼스-보일러플레이트(청크당 등장률 > 1/20)면 축자 기계는
   기권하고 퓨전은 시맨틱 레그에 기운다(`common_bm25_damp`, 벡터
   레그가 있을 때만; 키리스 BM25-only 설치는 무영향).
   결과: episodic doc@1 0.844 → 0.938, 전체 0.9375 → **0.9844**.

남은 2건(약속 에피소드)은 e5-ko 임베더 한계 케이스로, 리랭커(옵트인)가
1건을 추가 회수한다(0.992). 두 수정 모두 가드 배터리에서 회귀 0을
확인하고 채택했다: KorQuAD 0.935 정확 재현, KorMapleQA·robustness는
stash A/B로 비트 동일, multihop/law/maple fs=1.000, temporal 시나리오
(§10) 전 축 1.000, 348 테스트 그린.

### RoleMemQA-messy: 번복·농담·오염 잡담 변형 (`--messy`)

클린 벤치는 필요조건 테스트다. 실채팅의 지저분함을 코드-검증 가능하게
재현한 변형(`generate_messy.py`): 가짜 사실을 말했다가 몇 세션 뒤
번복(골드=번복 세션, 가짜 세션은 채점되는 함정), 같은 턴 안의 "농담이고
진짜는 Y", 사실-카테고리 어휘를 흩뿌리는 잡담(세션당 18턴). 가짜 값이
함정/골드 밖으로 새지 않음을 전 볼트 스캔으로 검증한다.

| (keyless hybrid) | doc@1 | doc@8 | 함정↑골드 | 비고 |
|---|---|---|---|---|
| retraction (번복) | **1.000** | 1.000 | 0.000 | 정보량 prior 전 0.875/0.125; 아래 원장 |
| joke / update | **1.000** | 1.000 | 0.000 | |
| episodic | **0.500** | **0.875** | - | 정보량 prior 전 0.458/0.792 (클린 0.938) |
| long | **1.000** | 1.000 | - | 정보량 prior 전 0.958 |
| twohop | 0.375 | 1.000 | - | fs 0.875 |
| **전체** | **0.867** | **0.977** | | 정보량 prior 전 0.836/0.961, 클린 0.977 |

doc@8(정답이 LLM 컨텍스트에 도달하는가)이 실전에서 중요한 지표다. episodic
doc@8이 0.792 → **0.875**로 올랐고, 이 이득의 정체를 다음 절에서 실측으로
분해한다.

### 정보량 prior: boilerplate 질문의 벡터 near-tie 깨기 (신규, 실측)

에피소드 회상 질문("우리 약속이 뭐였지?", "지어준 별명은?")은 **어휘적
변별력이 0**이다. 내용 토큰(약속/별명)이 전부 코퍼스 boilerplate라 BM25가
쓸모없고, 벡터 레그만 남는다. 그런데 벡터마저 함정에 걸린다: 필러
"기억해 둘게, 약속!"이 골드 팩트 "우리 약속 하나 하자. 장마 끝나면
자전거 여행 가기"보다 질문 단어를 더 그대로 되풀이해서 코사인이 더 높다
(실측: 골드 버스트 벡터 rank 1, 필러 버스트 rank 0).

해법: 그런 질문에서만 벡터 레그를 **희소 내용 정보량**으로 재정렬한다
(`informativeness_prior`, 기본 0.6). 각 후보 청크의 "코퍼스에서 희소한
내용어 비율"(fts5vocab의 청크 df로 계산, 질의당 캐시 1회 · 지연 +0.3ms)을
코사인에 곱한다. 골드 팩트는 희소어(장마·자전거·여행)를 담아 점수가 오르고,
필러("기억해 둘게")는 희소어가 0이라 그대로다. 버스트가 canonicalize되기
**전** raw 벡터 레그에 적용해, 오른 골드 버스트가 자기 패킹 형제를 끌어올린다.

두 겹 게이트로 정상 질문은 절대 건드리지 않는다: 엄격 게이트(모든 토큰이
색인됐고 common)는 BM25 damp를, 느슨한 게이트(색인된 변별 토큰이 없음 ·
패러프레이즈로 노트에 없는 토큰은 허용)는 정보량 prior만 발동한다.

| 벤치 | prior 0.0 | prior 0.6 | Δ |
|---|---|---|---|
| RoleMemQA-messy episodic doc@8 | 0.792 | **0.875** | +8.3pt |
| RoleMemQA-messy episodic doc@1 | 0.458 | **0.500** | +4.2pt |
| RoleMemQA-messy retraction 함정↑골드 | 0.125 | **0.000** | 함정 제거 |
| RoleMemQA-messy 전체 doc@8 | 0.961 | **0.977** | +1.6pt |
| RoleMemQA-clean 전체 doc@1 | 0.9766 | 0.9766 | **0 (동일)** |
| KorQuAD dev 400 recall@1 | 0.930 | 0.930 | **0 (동일)** |
| AgentMemQA 전체 doc@1 | 0.9778 | 0.9778 | **0 (동일)** |

게이트가 참조형/엔티티 질문(KorQuAD, clean, AgentMemQA)엔 한 번도 안 걸려
그 벤치들은 수치가 비트 단위로 동일하다. 이득은 순수하게 boilerplate
에피소드 질문에서만 나온다. p50 5.3 → 5.6ms.

### 대화 버스트 청킹 (Cerebras KB에서 이식, 실측 원장 전부 공개)

Cerebras가 사내 지식베이스에서 쓰는 burst 임베딩(같은 화자의 연속 발화 =
임베딩 단위)을 Lemory식으로 이식했다: 채팅 레이아웃 노트(`**나**: …`
문단이 과반)는 기존 패킹 청크에 **더해** 신호가 있는 화자 버스트(내용
≥25자 또는 숫자 포함; 잡담 게이트)를 집중 청크로 추가 색인한다
(`chat_burst_chunking`, 기본 on). 검색 융합에서 버스트는 **자기 패킹
형제 청크의 랭크를 올리는 별칭**으로만 작동한다. 티켓을 늘리지 않는다.

이 설계는 4번의 실측 실패를 거쳐 수렴했고, 전부 기록한다:
1. 버스트가 패킹을 **대체** → update 함정 역전 100% (문서 단위 키워드
   집적 상실). 2. 버스트+패킹 동시 융합 → 같은 노트가 RRF 티켓 2장을
   쥐고 0.0004 차 융합 마진을 뒤집음 (클린 long 회귀). 3. 레그별 중복
   **삭제** → 레그마다 다른 생존자를 골라 한 노트의 융합 질량이 두 청크로
   쪼개짐 (전 벤치 doc@8 붕괴). 4. 벡터 전용(FTS 제외) → messy 이득의
   원천이 어휘 레그였음이 드러남 (0.813, flat보다 나쁨).

최종 원장 (전부 같은 keyless local 하니스, flat = 청킹 off 대조군):

| 벤치 | flat | 버스트(별칭) | Δ |
|---|---|---|---|
| RoleMemQA-messy 전체 doc@1 | 0.820 | **0.836** | +1.6pt (long +6.3, twohop fs 0.75→0.875) |
| AgentMemQA 전체 doc@1 | 0.956 | **0.978** | +2.2pt, decision 함정 0.2→**0.0** |
| RoleMemQA-clean 전체 doc@1 | 0.984 | 0.977 | **-0.8pt** (long 1문항) |
| messy retraction 함정↑골드 | 0.000 | 0.125 | **1문항 회귀**: 융합 점수차 0.0001의 동전던지기 |
| KorQuAD dev 400 r@1 | 0.935 | 0.930 | 동률 타이브레이크 노이즈; 4,000문항에서 **0.9795 vs 0.9778로 역전** (버스트 청크 0개, 아래) |

LongMemEval/LOCOMO는 세션이 문단 하나로 합쳐지는 레이아웃이라 버스트
청킹의 영향권 밖이고, 유일하게 바뀐 경로(recency 표지 질문의 핀 깊은
스캔)에 해당하는 LME 36문항을 표적 재실행해 커밋된 470문항 원장과 문항
단위로 대조했다: **지표 차이 0건** (`scratchpad 재현: 표지 질문만 재색인
후 all/any@5/10 비교`). KorQuAD엔 버스트 청크가 0개인데도 수치가 움직인 이유: 핀 후보 순회가
사전순(사실상 SQL 임의 순서)에서 BM25 랭크순으로 바뀌며 커버리지 동률
45/400건의 선택이 갈렸다. 400문항 표본에선 -2문항, 10배 표본(4,000)에선
+7문항; 임의 순서 대신 랭크순을 채택하고 원장에 남긴다. 번복 함정
1문항 회귀는 버스트가 짧고 선명한 옛 진술("이름은 미네르바야")을
정정문("뻥이었어, 진짜는 임가을")보다 잘 부스트하는 구조적 편향이다.
"진짜/실제"를 최신성 신호로 넣는 패치는 joke 함정을 8/8→3/8로 붕괴시켜
(농담 세션이 대개 더 최신) 폐기했다. 이득은 챙기고 회귀는 공개한다.

### `lemory distill`: 사실 증류의 정직한 프로파일

옵트인 사후 배치: 세션 노트를 온디바이스 Gemma로 팩트시트 노트(기억요약/,
[[출처]] 위키링크)로 증류한다. 새 스토어 없음: 다이제스트도 평범한
노트라 검색 경로는 무변경이고, 인제스트는 여전히 LLM 0회다. messy 벤치
A/B (실제 Gemma 4 E4B, ~7s/배치):

| messy | 다이제스트 없음 | 있음 |
|---|---|---|
| ans_any@1 (rank-1에 정답 존재; 봇 컨텍스트의 1순위 축) | 0.813 | **0.844 (+3.1)** |
| ans_any@8 | 0.961 | 0.953 |
| gold-session doc@1 | 0.820 | 0.664 (다이제스트가 세션을 대체) |

번복 처리("엘라였으나 실제는 김보람")는 정확했지만, 다이제스트가 잡담
약속까지 같이 증류해 노이즈를 재생산한다. 그래서 **기본 off, 옵트인**이며
프롬프트를 벤치에 과적합시키는 추가 반복은 하지 않았다. 팩트시트의 남는
가치는 사람이 읽는 기억·프로비넌스·컨텍스트 압축이다.

**버스트 청킹 채택 후 재검토 (Cerebras 대비 최종 판단).** Cerebras는
원문 대신 LLM-정규화 데이터를 임베딩한다. 우리 축에서 그 대응물은
distill(LLM 정규화, 기본 off 유지)과 버스트 청킹(LLM 0회로 임베딩
단위를 사실 단위에 근접시킴, 기본 on)이다. 버스트 청킹이 messy +1.6pt /
AgentMemQA +2.2pt를 무LLM으로 회수한 지금, distill을 기본 경로로 올릴
근거는 더 약해졌다: 다이제스트가 골드 세션을 대체하는 실패 모드
(doc@1 0.820→0.664)는 구조적이고, 증류가 주던 집중-텍스트 이득의
상당 부분을 버스트가 인제스트 시점에 공짜로 제공한다. 결론: 정규화
임베딩 갭은 **버스트 청킹으로 닫고**, distill은 사람이 읽는 팩트시트
용도의 옵트인으로 남긴다.

## 7f. AgentMemQA: 일반 에이전트 메모리 벤치마크 (업무/코딩 비서, 신규)

RoleMemQA(§7e)가 롤플레잉 축이라면 이쪽은 claude-mem류 카테고리의 실제
워크로드다: **코딩/업무 비서가 몇 주에 걸쳐 쌓는 세션 기억**. 5개
프로젝트 × 18세션(12주, 90노트), 세션 노트는 Lemory 어시스턴트 로거가
쓰는 포맷 그대로: 영한 혼용 기술 대화, 코드블록, 에러 트레이스,
배포/빌드 잡담 포함. 질문 55개 · 8유형: 설정값, **결정(번복 함정:
"Redis로 간다" → 몇 세션 뒤 "Memcached로 변경"; 옛 결정 세션이 채점되는
함정)**, 담당자, 버그픽스(에러→해결책), 일정, 컨벤션, 2홉(담당자→그가
정한 규칙), 거절. 골드-유일성은 전 볼트 스캔으로 검증
(`benchmarks/data/agentmemqa/generate.py` · `run_agentmemqa.py`).

| System (keyless local) | doc@1 | doc@8 | decision doc@1 (함정↑골드) | 2홉 fs | p50 |
|---|---|---|---|---|---|
| **Lemory** (hybrid) | **0.978** | **1.000** | **0.90 (0.00)** | **1.000** | 6.4ms |
| Vector-only | 0.911 | 1.000 | 0.60 (0.40) | 1.000 | 0.1ms |
| BM25 | 0.889 | 1.000 | 0.50 (0.50)¹ | 1.000 | 0.5ms |

<sub>¹ BM25 단독은 번복 함정에 구조적으로 무방비다: 옛 결정이 언제나 더
축자적이므로 (recency 기계가 없는 레그의 상한).</sub>

**이 벤치가 견인한 수정 2건** (RoleMemQA·temporal·KorQuAD 가드 무결 확인
후 채택): ① "최종적으로/결국"을 결정-회상의 최신성 표지로 recency
렉시콘에 추가 (decision 함정률 0.5→0.2), ② 전역 vague-recency 배수를
완만하게(0.6×): 확산된 관련도 위에서 신상 잡담 세션이 4주 전 결정을
밀어내던 것을 수정. 핀 선택의 recency는 전강도 유지: 거긴 사실을
인용하는 후보들 사이의 서수 결정이라 결정적이어야 맞다. 이후 대화 버스트
청킹(§7e)이 decision 함정을 0.20→**0.00**으로 마저 내렸다. 세션 노트가
채팅 레이아웃이라 이 벤치도 버스트 청킹의 수혜 축이다 (전체 doc@1
0.956→0.978).

**정직한 경계, 그리고 리랭커의 시간맹.** 남은 decision 실패 2건은 정정이
극단적 패러프레이즈라("뒤집는다, Y로 최종 확정" vs 질문 "뭐 쓰기로
했지?") 커버리지가 핀 게이트 미달인 케이스다. 답은 rank-2에 존재한다
(doc@8 1.0). 역발견 하나: **Qwen3-Reranker를 켜면 decision이 0.80→0.50으로
악화된다.** cross-encoder는 텍스트 관련도만 판단할 뿐 시간적 유효성
개념이 없어서, 더 축자적인 *옛* 결정을 정정 위로 되올린다. 갱신되는
사실이 있는 기억 저장소에서 리랭커는 recency 기계를 되돌린다. 리랭커가
기본 off인 이유 목록에 "시간맹"이 추가됐다.

**시간맹 교정 재시도, 그리고 반증.** 리랭커 점수에 융합 단계와 동일한
감쇠(0.6×) recency 배수를 곱하는 "시간 보존 블렌드"를 구현해 실제
Qwen3-Reranker-0.6B로 같은 볼트에서 3팔 A/B를 돌렸다: 리랭커 off
0.978(decision 9/10) / 리랭커 on 0.889(5/10) / 리랭커 on + 블렌드
**0.867(4/10)**. 블렌드가 오히려 더 나빴다. 원인은 이중: decision
질문 다수가 최신성 표지 없이 최신 결정을 묻고(블렌드 미발동), 표지가
있는 질문에선 배수가 신선-오답 세션을 되올렸다. 블렌드 코드는 되돌렸고
(commit revert), 결론은 강화됐다: **cross-encoder는 사후 보정으로
시간축을 복구할 수 없으며 기본 off가 맞다.** 13.5s/질문의 지연은 덤이다.

## 8. External tool: qmd (tobi/qmd, local-model markdown search)

Same corpus (multihop vault) and metric (full-support@8 by gold note).
qmd ran its bundled local models (embeddinggemma-300M, 1.7B query
expander, Qwen3 reranker) on the benchmark machine's CPU; on GPU its
latency drops to seconds, but the quality numbers are hardware-independent.
qmd's vector-only mode could not be sampled reliably (per-invocation
model load, 19-190s) and is omitted.

| System | natural question | 2-hop | Korean | typo | keyword | p50 latency |
|---|---|---|---|---|---|---|
| **Lemory** (hybrid+graph) | 1.000 | 1.000 | 0.975 | 0.965 | 0.982 | ~3 ms local |
| qmd `query` (full local-LLM pipeline) | 0.526 | 0.381 | - | - | - | 59 s (CPU) |
| qmd `search` (BM25) | 0.000 | 0.000 | 0.000 | 0.000 | 0.214 | 0.6 s |

qmd's BM25 uses AND semantics: natural-language questions return zero
results, so it is effectively keyword-only. Lemory accepts any phrasing.
Convenience: qmd requires ~2.2 GB of model downloads before first use;
Lemory needs one API key (or a 220 MB model in keyless local mode), and
adds what qmd doesn't have: grounded answers with citations, temporal
awareness, a live vault watcher, a web UI, and an Obsidian plugin.

## 9. Context efficiency (supermemory-style aggregation)

supermemory's LongMemEval headline is high recall while adding only
~720 tokens of context. Lemory's precise retrieval already keeps ask()
context in that range by default, and `context_style="compact"`
aggregates further; sentence-level fact sheets built with the same
embedding cache the index uses (zero LLM calls):

| Set | Style | contain-EM | F1 | ~context tokens |
|---|---|---|---|---|
| multihop | full | 0.967 | 0.705 | 556 |
| multihop | compact | 0.933 | 0.698 | 418 |
| temporal | full | 1.000 | 0.572 | 193 |
| temporal | compact | 1.000 | 0.599 | 162 |

## 10. Temporal scenario: "요새 내가 하던 그거 뭐였지?" (real embeddings)

A generated 6-month personal vault (127 daily/meeting notes, fixed TODAY)
where facts EVOLVE: the current book/exercise/tool supersedes an older one
that has MORE mentions, the trap a recency-blind retriever falls into.
Query classes: vague recency (요새/요즘/최근/지금), explicit windows
(어제/지난주/오늘/N일 전/N월), and old-fact references (history must stay
reachable). Recency detection is rule-based KR/EN, zero API calls, and
multiplies relevance rather than replacing it (week-banded decay).
In the live `ask()` session over this vault, 6/6 Korean memory questions
were answered correctly with citations.

| System | recent-fact hit@1 | superseded-trap hit@1 | window hit@1 | old-fact hit@1 | overall hit@1 |
|---|---|---|---|---|---|
| **Lemory** (hybrid + graph) | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 |
| Lemory w/o recency (ablation) | 0.400 | 0.000 | 0.750 | 1.000 | 0.545 |
| Vector-only (naive RAG) | 0.000 | 0.000 | 0.500 | 1.000 | 0.273 |
| BM25 (lexical) | 0.600 | 1.000 | 0.750 | 0.000 | 0.636 |

## 11. Second-brain scale (948 mixed KR/EN notes, LLM-free)

Diverse realistic vault (people, projects, daily logs, meetings, tastes,
clippings) with 50 planted facts; deterministic local embedder, so this
verifies ingest/sync/graph/lexical retrieval at scale (semantic quality
is covered by the corpora above on real embeddings).

| Metric | value |
|---|---|
| Notes / chunks / links | 948 / 1428 / 1176 |
| Full index | 0.1 s |
| Incremental sync (1 edit) | 0.14 s |
| Planted-fact hit@1 (hybrid) | 1.00 |
| Planted-fact hit@1 (BM25) | 0.92 |
| Planted-fact hit@5 (hybrid) | 1.00 |
| Search latency (hybrid) | 3.1 ms |


## 12. Local retrieval latency at scale (`perf_local.py`)

Synthetic Zipfian corpus, 50 queries, SQLite FTS5 + the auto-selected vector
index (exact below 20k chunks, IVF-int8 above; §12b).
50k chunks ≈ an 8,000-note vault, well past typical personal vaults.

| Index size | hybrid+graph | hybrid | vector | bm25 |
|---|---|---|---|---|
| 2,000 chunks | 6.6 ms | 4.0 ms | 0.5 ms | 2.9 ms |
| 10,000 chunks | 19.2 ms | 13.4 ms | 2.6 ms | 9.6 ms |
| 50,000 chunks | 48.2 ms | 40.1 ms | 1.5 ms | 36.8 ms |

At 50k the vector leg went from 4.4 ms (exact) to 1.5 ms (IVF), which made
FTS5 the bottleneck (60 ms): an OR-query over common words scores nearly
every row. `bm25_search` now runs an implicit-AND pass first and only falls
back to the OR+Hangul-bigram query when AND can't fill k: 60 → 36.8 ms with
bit-identical guard results (multihop 1.000, robustness 0.964/0.975/1.000,
KorQuAD recall@1 0.908, temporal 1.000).

\* ms/query is local compute only (vector/BM25/graph math), measured on the
benchmark machine; the query embedding round-trip (~100–300 ms, identical for
all embedding-based systems) is excluded.

## 12b. Vector index at 1M chunks: the "SQLite가 발목 잡는다" question (`bench_scale.py`)

The exact float32 scan above is memory-bandwidth bound: at 1M chunks every
query streams ~3 GB. Above `ann_threshold` (**default 60k** embedded chunks)
Lemory switches to an **IVF-int8** index (`storage/ann.py`, numpy only, zero
new dependencies): spherical k-means cells, int8 vectors stored
cluster-contiguously, candidates rescored with their true float32 rows via a
handful of SQLite PK lookups. Below the threshold nothing changes: small
vaults keep exact search bit-for-bit.

<sub>The threshold was raised from 20k after measuring the IVF recall cost on
the 42k-chunk namuwiki corpus: nprobe=48 scored vector doc@8 0.900 vs 0.945
exact (and the IVF training varies between otherwise-identical builds), while
the exact scan is ~45ms p50 there; recall is worth more than 40ms in a chat
loop. Past 60k, `ann_nprobe` now defaults to 256 (0.930 at 42k for ~1ms
extra). The §5e KorMapleQA table reflects the exact regime.</sub>

Corpus: **real gemini-embedding-001 vectors** (pooled from the other
benchmarks' embed caches), scaled up by SLERP between true nearest neighbors;
random synthetic vectors are IVF's worst case and would *flatter* the exact
scan, so we don't use them. recall@10 is measured against exact search on the
same corpus. Defaults shown (`nprobe=48`); build is one-time and persisted.

| Chunks | exact scan | exact RAM | IVF-int8 (shipping path) | IVF RAM | recall@10 | build |
|---|---|---|---|---|---|---|
| 50k | 2.8 ms | 146 MB | 1.3 ms | 37 MB | 0.993 | 2.1 s |
| 200k | 16.6 ms | 586 MB | 2.6 ms | 146 MB | 1.000 | 6.4 s |
| **1M** | **95.9 ms** | **2.9 GB** | **5.9 ms** | **732 MB** | **1.000** | 33 s |

Pre-rescore recall plateaus at ~0.94-0.97 regardless of probe depth (the
loss is int8 near-tie reordering, not missed clusters), which is exactly what
the float32 rescore of the top ~26 candidates repairs (measured 0.965 → 0.995+
at 24 candidates). 1M chunks ≈ a 150k-note vault; nobody's personal vault is
bigger, and now neither the RAM nor the latency story breaks first.

End-to-end integration check: forcing IVF on (threshold 50) for the §1
multihop suite and §4d robustness suite reproduces the exact-search numbers
bit-for-bit at the default `nprobe=48` (multihop full-support 1.000;
robustness 0.964/0.975/1.000), even on a 116-chunk corpus where IVF is
pathologically mis-sized. Halving the probe depth to 16 there costs ~7 pt of
paraphrase robustness, which is why 48 is the default, not 16.

## 12c. Linkless vaults: mention links carry it; semantic edges refuted (negative result)

The standing critique of wikilink-graph multihop: "what about users who never
link?" Measured (`benchmarks/run_linkless.py`): the multihop vault with every
[[wikilink]] stripped, keyless local, full-support@8:

| Config (delinked vault) | full-support@8 | support-recall@8 | edges |
|---|---|---|---|
| no graph signals at all | 0.491 | 0.746 | 0 |
| **mention links only (default)** | **1.000** | **1.000** | 59 |
| semantic k-NN edges only | 0.474 | 0.737 | 162 |
| mentions + sem | 1.000 | 1.000 | 107 |
| titles obfuscated, no signals | 0.544 | 0.772 | 0 |
| titles obfuscated, sem only | 0.491 | 0.746 | 162 |

Two findings, one positive and one negative, both published:

1. **The linkless-vault critique mostly dissolves**: unlinked title mentions
   (shipped default since early on) fully recover multihop on a delinked
   vault. A user who never types `[[ ]]` but naturally names their notes'
   subjects gets the full graph.
2. **Semantic fallback edges are refuted.** We built cosine-kNN 'sem' edges
   for zero-outlink notes expecting them to cover the remaining regime; they
   score *below no-graph* even when title mentions are impossible (0.491 vs
   0.544).
   Similarity neighbors are not relational bridges, and the vector leg
   already carries similarity; graph-injecting it double-counts and
   displaces direct hits. Shipped **default-off** (`semantic_links`), same
   standard as usage_prior: no signal ships on without a measured win. This
   is also why LightRAG spends LLM calls extracting *relations*: relation ≠
   similarity, and our own experiment just paid for that lesson honestly.

## 13. Context ordering: CDS-inspired curriculum (negative result)

"Many-Shot CoT-ICL" (Chung et al., ICML 2026, arXiv:2605.13511) shows that
ordering in-context *demonstrations* as a smooth low-curvature trajectory in
embedding space improves reasoning. We tested the analogous idea on ask()'s
*retrieved evidence*: same hits, same generator/prompt, only the presentation
order differs (`benchmarks/run_context_order.py`; KorQuAD, k=12, 39 paired
questions, one dropped by the API safety filter for both arms).

| Order | contain-EM | token-F1 | mean path smoothness |
|---|---|---|---|
| rank (fusion order, default) | 0.872 | **0.520** | 0.682 |
| curriculum (greedy TSP + curvature penalty) | 0.872 | 0.489 | 0.728 |

The reordering does what it promises geometrically (smoothness ↑) but buys
no answer quality: containment ties, token-F1 slips ~3 pt. Consistent with
the paper's own scaling story: its gains appear at 16–128 demonstrations,
while a grounded answer here reads 8–12 evidence blocks. So `context_order`
defaults to `"rank"` and `"curriculum"` remains an opt-in experiment, same
policy as LLM query expansion (§4c): measured, not adopted.

## 14. Memory pyramid: always-on boot context vs token cost (`run_pyramid.py`)

TencentDB Agent Memory (11.3k★) validated the four-tier pyramid (L0
conversation → L1 atom → L2 scene → L3 persona) with an always-injected top
and drill-down for detail. Their headline (PersonaMem 48%→76%) ships with no
harness in their repo, so it cannot be reproduced. Ours can: this section is
`benchmarks/run_pyramid.py` on the RoleMemQA vault (8 relationships × 30
sessions), pipeline = `lemory distill` (L1) → `lemory consolidate` (L2/L3),
generator gpt-4o-mini, then a purely mechanical evaluation · a question
counts as covered only if a gold answer string literally appears in the
injected text (harsher than multiple-choice).

72 persona-fact questions (long+short, answerable):

| injection | tokens (avg) | coverage |
|---|---|---|
| boot: persona note + scene map (always-on) | **1,345** | 0.347 |
| boot + one scene note (scene-scoped hybrid search, top-1) | 2,084 | 0.667 |
| full hybrid search top-8 (no pyramid) | 2,771/question | **1.000** |
| raw dump of all 240 sessions (the no-pyramid always-on equivalent) | 65,602 | · |

Readings, honestly:

* The always-on layer is **48.8× cheaper than dumping the corpus** and
  answers a third of persona facts before any tool call. One drill-down
  (read one scene) reaches two thirds at ~2k tokens.
* The pyramid does NOT replace retrieval: the search layer stays at 1.000
  coverage and is the fallback the boot context's drill-down guide points
  to. The pyramid's job is to make the *first* screen of a session cheap
  and dense, not to answer everything.
* Caveat: RoleMemQA simulates 8 different user counterparts, which caps how
  much a single persona note can hold · per-relationship facts land in
  scenes instead. A true single-user vault should see higher boot coverage.
* `--no-llm` runs the same measurement with the deterministic fallback
  bodies (no narrative). TDBAM has no equivalent offline mode to compare.

## 15. suite2026: multi-session memory, work material, Korean (2026-12)

The sections above mostly measure retrieval, many on sets we built. This one
runs Lemory 0.4.0 (tree of 2026-12-05) on **public** long-term-memory and
Korean retrieval sets through one harness (`benchmarks/suite2026/`), and
adds an **answer-accuracy** stage. It is a self-measurement, not a
head-to-head: no other system was run on this harness, and nothing here is
a ranking.

**Setup, read this before the numbers.**

* **Engine**: local embedder `dragonkue/multilingual-e5-small-ko-v2`, hybrid
  search, no reranker, no LLM at indexing time.
* **Answering**: Claude Haiku, one call per question, no agentic search. The
  context is what Lemory's own `ask()` path assembles at the cloud budget
  (20 chunks / 40,000 chars at the time; 40 chunks since, see below),
  under the suite's answer instruction plus the
  advice-tailoring clause the product prompt also carries. This measures
  retrieval + context assembly + one Haiku call, not a `lemory ask` session.
* **Grading**: Claude Haiku with the suite's judge prompts (the benchmark's
  own prompt where it publishes one, see `judges.py`), blind to which engine
  produced the answer.
* **No API key was used**: answerer and grader both ran as Haiku subagents
  over the emitted batch files. So: Haiku answerer and Haiku grader, not an
  API run, and graded by a model, not by people.
* **Dev split**: every number below is on the DEV split, i.e. the same
  questions the 0.4.0 retrieval defaults were tuned on, except EngramaBench,
  which was run for the first time and never tuned on. Each set also has a
  held-out split (by conversation or source document). The held-out halves
  of EngramaBench (English and Korean) and HERB were spent once, on a frozen
  tree, and are reported in their own table below; the others are unspent.
* **Small n**: read the answer numbers as direction. At n=60 the noise is
  roughly ±0.08; at n=14 or 16 a single question moves the score by 0.06
  to 0.07. A re-grade of identical answers flipped 2 of 60.

### Answer accuracy (Haiku answerer + Haiku grader, dev split)

| set | what it is | n | accuracy |
|---|---|---|---|
| LongMemEval-S (English, 2024) | per-question history of about 50 chat sessions | 60 | **0.90** · knowledge-update 1.00 (9), multi-session 0.88 (17), single-session-assistant 0.67 (6), single-session-preference 0.75 (4), single-session-user 1.00 (8), temporal-reasoning 0.94 (16); mean context 18.6k chars |
| LongMemEval, Korean translation, pooled vault | all 940 sessions of all questions in ONE vault (harder than the official per-question setting) | 60 | **0.78 to 0.83** across two answer-instruction variants; the same answerer handed the gold sessions (oracle) reaches 0.85 to 0.88, the ceiling for one Haiku call |
| EngramaBench (2026-04, MIT) | 5 personas × 20 conversations; dev = 2 personas; first run, never tuned on | 60 | **0.85** · adversarial 1.00 (16), cross_space 0.92 (12), emergent_insight 0.75 (8), single_space 0.83 (12), temporal_cross_space 0.67 (12); mean context 13.0k chars |
| EngramaBench, Korean (machine translation, 2026-12) | the same 60 questions and gold, conversations and questions translated by Haiku | 60 | **0.70** (English 0.85) · adversarial 0.94 (16), cross_space 0.92 (12), emergent_insight 0.38 (8), single_space 0.92 (12), temporal_cross_space 0.17 (12); mean context 7.5k chars |
| BEAM 100K (2025-10) | long single-user chats, ten memory abilities | 16 | **0.64** (the previous engine snapshot in the same grading pass: 0.56; 5 better / 2 worse / 9 tie, inside noise) |
| HERB (2025-06) | enterprise work material: Slack, meetings, PRs, docs | 14 | **0.60** with entity cards (same pass without: 0.45; 5 better / 3 worse / 6 tie) · company 0.70 (4, was 0.00), content 0.80 (3), person 0.04 (4), unanswerable 1.00 (3) |

The Korean EngramaBench gap is mostly on the answer side, not retrieval: the
gold turns that reach the answer context are nearly the same (97 of 156 in
Korean vs 102 of 156 in English, about 20 blocks per question either way),
and 7 of the 10 questions only the Korean run missed had as much evidence
as the English run. Korean answers hedge more ("the notes don't state the
link"), and one or two misses look like grader strictness. A clause telling
the answerer to answer first and caveat after was tried and not adopted:
Korean 0.70 → 0.73, but English 0.85 → 0.82 and HERB 0.60 → 0.58 with one
fabricated answer on an unanswerable question.

The Korean pooled row was answered on the engine snapshot just before the
last retrieval changes of this release, which brought every gold session of
one more question (of the 60) into the answer context; it was not re-run.

### Held-out split, spent once (EngramaBench, EngramaBench Korean, HERB)

The tree was frozen at commit `d4cf35f` (this release, rename aliases
included) and the held-out halves of three sets were answered and graded
once, with the protocol above: Haiku answerer at the cloud budget with
entity cards on, Haiku grader, blind. The numbers below belong to that
frozen tree (cloud budget 20 chunks). One change was made after they were
seen: the cloud chunk cap went from 20 to 40 (next subsection). It was
measured on dev only, so the held-out numbers do not cover it. The held-out
halves of LongMemEval, the Korean pooled set and BEAM stay unspent.

| set | held-out half | n | accuracy | dev, for comparison |
|---|---|---|---|---|
| EngramaBench | the other 3 personas | 90 | **0.83** · adversarial 0.92 (24), cross_space 0.78 (18), emergent_insight 0.50 (12), single_space 1.00 (18), temporal_cross_space 0.83 (18); mean context 12.7k chars | 0.85 (n=60) |
| EngramaBench, Korean | the same 90 questions, translated | 90 | **0.84** · adversarial 0.96 (24), cross_space 0.83 (18), emergent_insight 0.42 (12), single_space 0.94 (18), temporal_cross_space 0.89 (18); mean context 7.5k chars | 0.70 (n=60) |
| HERB | held-out source documents | 46 | **0.46** (answerable types 0.44) · company 0.71 (4), content 0.28 (13), person 0.36 (14), pr 0.35 (7), unanswerable 1.00 (7), url 0.50 (1); mean context 19.0k chars | 0.60 (n=14) |

How to read it:

* English EngramaBench holds: 0.85 on dev, 0.83 on held-out.
* The Korean gap seen on dev (0.70 against 0.85) does not repeat on
  held-out (0.84 against 0.83). These are other personas and n is small, so
  read this as "the Korean gap is smaller than dev suggested", not as a fix.
* HERB falls from 0.60 (n=14) to 0.46 (n=46). The dev figure was
  optimistic; work material stays the weakest area, and content questions
  (0.28) are its weakest type on held-out.
* Emergent-insight questions (connecting facts the notes never state
  together) are the weakest EngramaBench type in both languages (0.50 and
  0.42).

### After the held-out run: 40 chunks for cloud answers (dev only)

At the 20-chunk cloud budget the chunk cap, not the 40,000-char budget,
ended the context: HERB dev contexts used about half the chars. The cap
went to 40, and list and count questions are no longer narrowed to 24
chunks when the base depth is higher. The char budget is unchanged and the
first 20 chunks are identical. This was decided after the held-out numbers
above were seen and is measured on the dev split only (HERB dev grown from
14 to all 51 questions for this). Treat it as a dev result, not a held-out
one.

Zero-LLM check (gold units in the answer context, dev):

| set | 20 chunks | 40 chunks |
|---|---|---|
| EngramaBench | 0.686 | 0.788 |
| EngramaBench, Korean | 0.622 | 0.724 |
| HERB, gold answer strings present | 88 / 155 | 119 / 155 |

Answer A/B (Haiku answerer + Haiku grader, blind, paired, dev):

| set | n | 20 chunks | 40 chunks | paired | mean context |
|---|---|---|---|---|---|
| HERB | 51 | 0.44 | **0.54** | 22 better / 11 worse / 18 tie | 17.8k → 28.9k chars |
| EngramaBench, Korean | 60 | 0.75 | 0.77 | 3 better / 2 worse / 55 tie | 7.5k → 15.0k chars |

By HERB type: person 0.22 → 0.45 (21), content 0.58 → 0.64 (14), company
0.59 → 0.52 (11). The Korean set is flat (inside noise). Cost: about twice
the input tokens per cloud answer. Questions that ask for exact wording
keep the tight budget, because a wider context hurt verbatim recitation
before.

For context only: published LongMemEval-S results from memory vendors are
self-reported and use other answer models and judges (often GPT-4o with the
paper's prompt), so the 0.90 above is not comparable with them and is not
offered as a ranking. It is also a different quantity from §7d's any@5
0.983, which is retrieval recall over the full set with no answer step.

### Retrieval (no LLM anywhere, dev split)

`note_all@k`: every gold note is among the first k unique notes of the
ranked chunk hits. `note_recall@10`: share of gold notes found.
`unit_recall@10`: share of gold turns / messages the first 10 chunks show
(by marker, or at least half or 200 chars of the unit's text). Definitions
in `score.py`, identical for every arm. The committed `score.py` reports
@5 and @10; the @20 column came from the deeper scoreboard used while
tuning, which is not in the repository yet.

| set | n | metric | **hybrid (default)** | vector only | BM25 only |
|---|---|---|---|---|---|
| LongMemEval, Korean pooled | 120 | note_all@10 / @20 | **0.783 / 0.850** | 0.692 / 0.767 | 0.642 / 0.742 |
| | | unit_recall@10 | **0.738** | · | · |
| LongMemEval-S (English) | 120 | note_all@10 | **0.950** | 0.900 | 0.817 |
| | | note_recall@10 / unit_recall@10 | **0.972 / 0.826** | 0.952 / · | 0.900 / · |
| ko_rag (Surromind rag-qa-benchmark-ko) | 300 | mrr@10 / any@5 | **0.928 / 0.983** | 0.919 / 0.977 | 0.886 / 0.960 |
| AutoRAG (Korean) | 57 | nDCG@10 | **0.953** | 0.849 | 0.892 |
| Ko-StrategyQA | 296 | nDCG@10 | 0.763 | **0.767** | 0.595 |
| EngramaBench (answerable) | 44 | note_all@10 / @20 | **0.636 / 0.909** | 0.591 / 0.841 | 0.500 / 0.795 |
| | | note_recall@10 | **0.844** | 0.813 | 0.798 |
| EngramaBench, Korean (answerable) | 44 | note_all@10 / @20 | **0.636 / 0.750** | 0.614 / 0.727 | 0.477 / 0.682 |
| | | note_recall@10 / unit_recall@10 | **0.843 / 0.491** | 0.834 / 0.476 | 0.734 / 0.290 |

Search latency p50 on the laptop used: about 75 to 105 ms on the 940-session
Korean vault and the LongMemEval vaults, 17 ms on a 20-note EngramaBench
vault. The millisecond figures elsewhere in this file come from other
vaults, older engines or the `--fast` path. On Ko-StrategyQA, a machine-translated Wikipedia set, the hybrid is
not ahead of vector-only.

Every current default was confirmed by switching it off on the same dev
sets (dev again, so this guards against dead weight, not against
overfitting). Options that did not win stay off: deterministic multi-query, the
Kiwi morpheme leg (`lemory[ko]`), and the ONNX cross-encoder reranker (mixed:
more gold notes on the Korean set, fewer evidence turns on both, at roughly
80x the CPU latency). Entity cards are on when a cloud model answers, after
the HERB result above; on the conversational sets no card fired (session
titles never appear in the text), so they change nothing there.

### What is weak, plainly

* **Work material (HERB) is still the weak spot.** Company questions now
  work (the ID-to-name join: a Slack message names `CUST-…`, the entity card
  brings the company), person questions do not: the documents are titled
  with the product's old name, and the one Slack message that announces the
  rename never reaches the answer context. Rename aliases
  (`rename_aliases`, on) now read stated renames from the notes and search
  the other name as a fused query variant: retrieval only, dev, same
  snapshot off → on, HERB nDCG@10 .463 → .498, person questions .394 → .462
  (n=21), while EngramaBench en/ko, LongMemEval en/ko and ko_rag are
  identical to three decimals. Ranking improves; recall of the person
  questions' full evidence does not (note recall .256 → .246), so expect
  person answers to stay weak.
* **Korean answers trail English on the same evidence** (EngramaBench 0.70
  vs 0.85, see above); the translation is machine-made and the Korean
  temporal questions are the weakest family (0.17).
* **Temporal questions across topics** are the weakest conversational
  family (EngramaBench temporal_cross_space 0.67).
* **Korean pooled**: the gap between 0.78 to 0.83 and the 0.85 to 0.88
  oracle ceiling is retrieval and turn selection; above the ceiling is the
  answer step.
* Model-graded, dev split, small n, as above. There is no public Korean
  long-term-memory QA benchmark, so there is no external Korean leaderboard
  to place these against; the Korean set here is a machine translation in an
  unofficial pooled setting.
* Multi-query and agentic search are off by default because they did not
  win on these sets. Multi-query (`multi_query`) adds deterministic
  sub-query searches. Agentic search (an answering agent calling search /
  grep / read itself, run with `benchmarks/suite2026/agentic.py`) costs
  extra model calls. The product's `ask --deep` loop is related but was not
  itself measured.

### Data and licences

Datasets are **fetched by you** (`download.py`) into an evaluation directory
outside the repository and are never redistributed. The repository ships
only the loaders and id manifests (`benchmarks/suite2026/manifests/`, with
source, revision and file hashes). Several sets are non-commercial: HERB and
LoCoMo are CC BY-NC 4.0. EngramaBench and AutoRAG are MIT; Ko-StrategyQA
carries no licence tag (translated from MIT StrategyQA) and is for local
evaluation only. The Korean EngramaBench is a local machine translation
(Haiku) of the MIT set; it is not distributed, and the translation step is
not in the repository yet. Check each set's own terms before use.

### Reproduce

```bash
E=../eval   # any directory OUTSIDE the repo
python -I -X utf8 benchmarks/suite2026/download.py --eval-dir $E longmemeval lme_ko engrama beam herb ko_rag autorag ko_strategyqa
python -I -X utf8 benchmarks/suite2026/prepare.py  --eval-dir $E longmemeval lme_ko engrama beam herb ko_rag autorag ko_strategyqa
python -I -X utf8 benchmarks/suite2026/prepare.py  --eval-dir $E --turn-units lme_ko longmemeval
python -I -X utf8 benchmarks/suite2026/judges.py   --eval-dir $E
python -I -X utf8 benchmarks/suite2026/splits.py build --eval-dir $E

# retrieval (no LLM): per dataset
.venv/bin/python -I -X utf8 benchmarks/suite2026/run.py --dataset lme_ko \
    --engine-label v0.4.0 --engine-src . --eval-dir $E --arms lemory,vector,bm25 --split dev
python -I -X utf8 benchmarks/suite2026/score.py --eval-dir $E --dataset lme_ko \
    --engine-label v0.4.0 --split dev

# answer stage: emit batches, answer + grade them, score the grades
.venv/bin/python -I -X utf8 benchmarks/suite2026/answers.py emit --dataset lme_ko \
    --engine-label v0.4.0 --engine-src . --eval-dir $E --split dev
#   answer each answers/<label>/<dataset>/batch_NN.jsonl, grade with gold_NN.jsonl
#   into graded_NN.jsonl (format in answers.py: grade_value)
python -I -X utf8 benchmarks/suite2026/answers.py score --eval-dir $E --dataset lme_ko \
    --engine-label v0.4.0 --split dev
```

The retrieval commands regenerate the retrieval tables. The answer stage
reproduces the protocol, not the exact December runs: `answers.py emit`
cuts every engine's context to a fixed 3,000 tokens for like-for-like
comparisons, while the numbers above used the product's cloud budget
(`ask_k` 20, `ask_context_chars` 40,000) through a small override wrapper
that is not in the repository yet, and the answering and grading were done
as batch steps by Haiku subagents.

## Reproduce

**One command, no API key** (the third-party check we actively invite):

```bash
./scripts/reproduce.sh          # quick tier (~15 min laptop CPU): KorQuAD + LOCOMO
./scripts/reproduce.sh --full   # + full 60k-question KorQuAD + LongMemEval 470
```

If your numbers differ materially from this document, open an issue with
hardware + output. Full per-benchmark commands:

```bash
uv venv && uv pip install -e . && export GEMINI_API_KEY=...
python benchmarks/prep_squad.py            # downloads SQuAD v2 dev
python benchmarks/gen_multihop.py          # no-op: generated vault is committed
python benchmarks/run_retrieval.py multihop
python benchmarks/run_retrieval.py squad
python benchmarks/run_e2e.py multihop 40
python benchmarks/run_mem0.py              # optional, needs mem0ai + qdrant-client
python benchmarks/run_cognee.py            # optional, needs cognee (slow: cognify)
python benchmarks/gen_robust_queries.py    # no-op: variants are committed
python benchmarks/run_robustness.py
python benchmarks/report.py

# key-free (local e5-ko) additions
python benchmarks/data/rolememqa/generate.py   # roleplay memory vault+questions (§7e)
python benchmarks/run_rolememqa.py             # §7e
python benchmarks/run_pyramid.py               # §14 memory pyramid (needs an LLM key)
python benchmarks/prep_locomo.py               # downloads locomo10.json
python benchmarks/run_locomo_retrieval.py      # §7 retrieval axis, no LLM
python benchmarks/run_beir.py scifact          # §4i (nfcorpus/arguana/scidocs/fiqa)
python benchmarks/run_beir_rerank.py arguana 300   # §4i reranker recovery
```

## Why these baselines

* **Vector-only** is the retrieval core of typical RAG/notes products (and of
  supermemory-style pipelines): cosine over the same embeddings.
* **BM25** is the classic lexical baseline (what most in-app search does).
* **Lemory w/o graph** isolates where the multi-hop gain comes from.
* **mem0** is a real external OSS memory system run end-to-end.
* **cognee** is a real external OSS knowledge-graph system run end-to-end
  (full cognify + retrieval + its native GRAPH_COMPLETION QA), same models.

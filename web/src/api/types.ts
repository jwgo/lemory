/** Typed mirror of the Lemory HTTP contract (existing §2 + new §3–4). */

export type Signals = {vector: boolean; bm25: boolean; graph: boolean; temporal: boolean; rerank: boolean};

// ---------------------------------------------------------------- existing

export interface Overview {
  vault: string | null;
  db: string;
  documents: number;
  chunks: number;
  links: number;
  vector_index: string;
  embed_model: string | null;
  llm_model: string | null;
  last_sync: string | number;
  tags: number;
  cached_embeddings: number;
  db_bytes: number;
  watcher_alive: boolean;
  uptime_s: number;
  provider: string | null;
  graph_expansion: boolean;
  activity: Array<{ts: number; kind: 'startup' | 'watch' | 'manual'; added: number; updated: number; removed: number; chunks: number; embedded: number; seconds: number}>;
}

export interface Health {
  ok: boolean;
  version: string;
  build_commit: string | null;
  services: {watcher: boolean; auto_consolidate: boolean; proxy: boolean};
  index: {documents: number; chunks: number; last_sync: number | string};
  uptime_seconds: number;
}

export interface NoteRow {
  path: string;
  title: string;
  tags: string[];
  mtime: number;
  chunks: number;
  links_out: number;
  links_in: number;
  hits: number;
  last_hit: number;
  snippet: string;
}

export interface LinkRef {
  path: string;
  title: string;
  kind: 'wiki' | 'mention' | 'entity' | string;
  weight?: number;
}

export interface NoteDetail {
  path: string;
  title: string;
  tags: string[];
  frontmatter: Record<string, unknown>;
  mtime: number;
  indexed_at: number;
  chunks: Array<{heading: string; text: string}>;
  links_out: LinkRef[];
  links_in: LinkRef[];
  hits: number;
  last_hit: number;
  /** newer servers: in the 복습 (recall) queue, and when it is next due (epoch s) */
  tracked?: boolean;
  due?: number | null;
}

export interface RawNote {
  path: string;
  content: string;
  level: string;
  mtime: number;
}

export interface TagCount {
  tag: string;
  count: number;
}

export interface TrashEntry {
  name: string;
  original: string | null;
  mtime: number;
  size: number;
}

export interface Related {
  path: string;
  title: string;
  score: number;
}

export interface IndexPlan {
  files_total: number;
  to_process: number;
  to_remove: number;
  chunks_total: number;
  embeds_needed: number;
  est_seconds: number;
  eta: string;
  rate_chunks_per_s: number;
  rate_measured: boolean;
}

export interface IndexReport {
  added: number;
  updated: number;
  removed: number;
  unchanged: number;
  chunks: number;
  embedded: number;
  seconds: number;
  error_count: number;
  errors: string[];
}

export type Tunables = Record<string, string | number | boolean>;
/** Who answers ask(): returned by PATCH /api/config when an answer setting changed. */
export interface LlmStatus {
  available: boolean;
  provider?: string;
  model?: string | null;
  detail?: string | null;
}
export interface AnswerProbe {
  ok: boolean;
  models: string[];
  error: string | null;
}
export interface ConfigResponse {
  tunable: Tunables;
  readonly: Record<string, string | number | boolean | null>;
}

export interface LemoryEvent {
  ts: number;
  kind: string;
  path?: string | null;
  client?: string | null;
  query?: string | null;
  detail?: {title?: string; [k: string]: unknown} | null;
}

export interface ClientStat {
  client: string;
  queries: number;
  writes: number;
  last: number;
}

export interface PendingNote {
  path: string;
  title: string;
  [k: string]: unknown;
}

export interface Conflict {
  kind: 'number' | 'negation' | 'duplicate' | string;
  similarity: number;
  detail: string;
  a: {path: string; title: string; text: string};
  b: {path: string; title: string; text: string};
}

export interface Drift {
  broken_wikilinks: Array<{note: string; target: string}>;
  missing_file_links: Array<{note: string; target: string}>;
  unresolved_duplicates: Array<{note: string; duplicate_of?: string; target?: string}>;
  notes_scanned: number;
}

export interface LinkSuggestion {
  from_path: string;
  from_title: string;
  to_path: string;
  to_title: string;
  weight: number;
  snippet: string;
  suggestion: string;
}

export interface LegacyHit {
  path: string;
  title: string;
  heading: string;
  score: number;
  date: string | null;
  text?: string;
}

export interface RecallFragment {
  path: string;
  type: string;
  anchor: boolean;
  note: string;
  case: string | null;
  status: string | null;
  text: string;
  [k: string]: unknown;
}

export interface CaseRow {
  case: string;
  open: number;
  fragments: number;
  [k: string]: unknown;
}

export interface CaseBrief {
  case: string;
  found: number;
  phases: string[];
  next_steps: string[];
  open: Array<{status: string; note: string}>;
  decisions: string[];
  [k: string]: unknown;
}

export interface Scene {
  path: string;
  title: string;
  summary?: string;
  heat?: number;
}

export interface Skill {
  path: string;
  name: string;
  case?: string | null;
}

export interface Anchor {
  path: string;
  title: string;
  type?: string | null;
}

export interface ConsolidateReport {
  atoms: number;
  scenes_updated: string[];
  scenes_created: string[];
  absorbed_into_existing: unknown;
  persona: string | null;
  used_llm: boolean;
}

export interface AssistantStatus {
  available: boolean;
  model: string;
  reason: string;
  size: string;
  sizes: string[];
  voices: string[];
  tts_voice: string;
  tts: boolean;
  stt: boolean;
}

// ---------------------------------------------------------------- new (§3)

export interface SearchHit {
  path: string;
  title: string;
  heading: string | null;
  score: number;
  date: string | null;
  tags: string[];
  snippet: string;
  signals: Signals;
}

export interface SearchResponse {
  query: string;
  corrected: string | null;
  took_ms: number;
  mode: string;
  hits: SearchHit[];
}

export interface SearchScope {
  folder?: string;
  tag?: string;
  type?: string;
  after?: string;
  before?: string;
}

export interface SuggestItem {
  path: string;
  title: string;
  match: 'prefix' | 'substring' | 'chosung' | 'fuzzy';
  score: number;
}

export interface AskSource {
  n: number;
  path: string;
  title: string;
  heading: string | null;
  snippet: string;
  score: number;
  signals: Signals;
}

export type AskFrame =
  | {sources: AskSource[]}
  | {delta: string}
  | {done: true; answer: string; cited: number[]; model?: string; seconds?: number; no_llm?: boolean}
  | {error: string};

// ---------------------------------------------------------------- new (§4)

export interface SystemInfo {
  version: string;
  python: string;
  platform: string;
  vault: string;
  vault_name: string;
  provider: string;
  llm_model: string | null;
  /** anthropic | gemini | openai | local | none (newer servers). */
  llm_provider?: string | null;
  embed_model: string;
  embed_dim: number;
  features: {llm: boolean; kiwi: boolean; reranker: boolean; stt: boolean; tts: boolean; hwp: boolean; mcp_http: boolean};
  folders: {
    daily: string;
    inbox: string;
    memories: string;
    /** strftime pattern of daily-note file names (newer servers). */
    daily_format?: string;
    /** Today's daily note path, resolved exactly as the server writes it (newer servers). */
    daily_today?: string | null;
  };
  /** Contract §5: present on servers with the first-run flow. */
  onboarding?: Onboarding;
}

export interface Onboarding {
  vault_ok: boolean;
  vault_empty: boolean;
  indexed_once: boolean;
  embeddings: 'ready' | 'downloading' | 'unavailable' | 'disabled';
  embeddings_detail: string | null;
  llm: 'ready' | 'none';
  llm_hint: string | null;
}

export interface IndexProgress {
  state: 'idle' | 'indexing' | 'error';
  phase: 'scan' | 'embed' | 'links' | 'done' | null;
  done: number;
  total: number;
  percent: number;
  eta_seconds: number | null;
  started_at: number | null;
  finished_at: number | null;
  message: string | null;
  error: string | null;
  first_run: boolean;
}

export interface OpenLoop {
  kind: 'task' | 'error' | 'case';
  text: string;
  path: string;
  title: string;
  date: string | null;
}

export interface TodayResponse {
  date: string;
  weekday: string;
  daily: {path: string; exists: boolean; content: string; mtime: number | null};
  briefing: {
    open_loops: OpenLoop[];
    on_this_day: Array<{path: string; title: string; date: string; label: string; snippet: string}>;
    resurfaced: Array<{path: string; title: string; snippet: string; reason: string; last_seen_days: number}>;
    recent_ai_writes: Array<{
      path: string;
      title: string;
      client: string;
      ts: number;
      /** newer servers: what kind of write it was */
      kind?: 'memory' | 'append' | 'import' | 'capture' | (string & {});
      /** newer servers: `trash` = the whole note can be moved to the trash */
      undo?: 'trash' | 'none' | (string & {});
    }>;
    counts: {pending: number; inbox: number; review_due: number; conflicts: number};
    stats: {documents: number; chunks: number; links: number; last_sync: number};
  };
}

export interface InboxSuggest {
  folder: string | null;
  tags: string[];
  links: Array<{path: string; title: string; score: number}>;
  duplicates: Array<{path: string; title: string; score: number}>;
}

export interface InboxItem {
  path: string;
  title: string;
  captured_at: number;
  source: string | null;
  url: string | null;
  snippet: string;
  chars: number;
  suggest: InboxSuggest;
}

export interface InboxResponse {
  folder: string;
  items: InboxItem[];
}

export interface CaptureResponse {
  path: string;
  title: string;
  fetched: boolean;
  error?: string;
  suggest: InboxSuggest;
}

export interface KakaoImport {
  room: string;
  participants: string[];
  messages: number;
  days: number;
  date_from: string | null;
  date_to: string | null;
  folder?: string;
  skipped?: number;
  unchanged?: number;
  format?: string;
  notes: Array<{path: string; date: string; messages: number}>;
  written: number;
  dry_run: boolean;
}

export interface FileImport {
  path: string;
  title: string;
  kind: string;
  chars: number;
  original: string | null;
}

export interface RecallCard {
  path: string;
  title: string;
  kind: 'note' | 'memory';
  type: string | null;
  snippet: string;
  due: number;
  interval_days: number;
  reps: number;
}

export interface ReviewResponse {
  counts: {approvals: number; conflicts: number; broken_links: number; recall: number};
  approvals: PendingNote[];
  conflicts: Conflict[];
  drift: Drift;
  recall: RecallCard[];
}

export type Grade = 'again' | 'hard' | 'good' | 'easy';

export const MEMORY_TYPES = ['fact', 'decision', 'error', 'preference', 'procedure', 'relation', 'episode', 'belief'] as const;
export type MemoryType = (typeof MEMORY_TYPES)[number];

export interface MemoryItem {
  path: string;
  title: string;
  type: MemoryType | string;
  case: string | null;
  topic: string | null;
  status: string | null;
  confidence: number | null;
  anchor: boolean;
  client: string | null;
  created: number;
  mtime: number;
  revisions: number;
  snippet: string;
  hits: number;
  last_hit: number | null;
}

export interface MemoriesResponse {
  total: number;
  types: Partial<Record<MemoryType, number>>;
  items: MemoryItem[];
}

export interface MemoryDetail {
  path: string;
  title: string;
  type: string;
  frontmatter: Record<string, unknown>;
  body: string;
  revisions: Array<{date: string; text: string}>;
  provenance: {client: string | null; session: string | null; sources: Array<{path: string | null; title: string}>};
  links_out: LinkRef[];
  links_in: LinkRef[];
  scenes: Array<{path: string; title: string}>;
}

export interface GraphNode {
  id: number;
  path: string;
  title: string;
  folder: string;
  deg: number;
  tags: string[];
  kind: 'note' | 'memory' | 'daily';
}

export interface GraphEdge {
  s: number;
  t: number;
  kind: 'wiki' | 'mention' | 'entity' | 'sem';
  w: number;
}

export interface GraphResponse {
  nodes: GraphNode[];
  edges: GraphEdge[];
  truncated: boolean;
  total_docs: number;
  /** newer servers, with ?focus=: false = that note is not indexed (yet); nodes are empty */
  focus_found?: boolean;
}

export interface Mentions {
  backlinks: Array<{path: string; title: string; kind: 'wiki' | 'mention'; snippets: string[]}>;
  unlinked: Array<{path: string; title: string; snippets: string[]}>;
}

export interface NoteView {
  path: string;
  title: string;
  levels: {abstract: {text: string; tokens: number}; overview: {text: string; tokens: number}; full: {tokens: number; chars?: number}};
  token_estimator?: string;
}

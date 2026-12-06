/**
 * The single typed client for the Lemory server. Same-origin only: the
 * console never talks to any other host.
 */
import {readSSE} from './sse';
import type * as T from './types';

export class ApiError extends Error {
  status: number;
  detail: unknown;
  /** The route does not exist on this server (older build) or the feature is off. */
  unavailable: boolean;
  constructor(status: number, message: string, detail: unknown, unavailable: boolean) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
    this.unavailable = unavailable;
  }
}

const CLIENT_HEADER = {'X-Lemory-Client': 'console'};

/** Turn a FastAPI error body into a readable Korean message. */
export function errorMessage(status: number, body: unknown): string {
  const d = (body as {detail?: unknown} | null)?.detail;
  if (typeof d === 'string' && d.trim()) return translate(d);
  if (d && typeof d === 'object') {
    const msg = (d as {message?: unknown}).message;
    if (typeof msg === 'string') return translate(msg);
    if (Array.isArray(d)) return '요청 형식이 올바르지 않습니다';
  }
  if (typeof body === 'string' && body.trim() && body.length < 200) return translate(body);
  if (status === 0) return '서버에 연결할 수 없습니다';
  if (status === 403) return '이 요청은 허용되지 않았습니다';
  if (status === 404) return '찾을 수 없습니다';
  if (status === 409) return '다른 곳에서 먼저 바뀌었습니다';
  if (status === 413) return '파일이 너무 큽니다';
  if (status >= 500) return '서버에서 오류가 났습니다';
  return `요청 실패 (${status})`;
}

/** Common English server messages, in natural Korean. */
function translate(msg: string): string {
  if (/^conflict/i.test(msg)) return '다른 곳에서 노트가 먼저 바뀌었습니다';
  if (/already exists/i.test(msg)) return '같은 이름의 노트가 이미 있습니다';
  if (/escapes the vault/i.test(msg)) return '볼트 밖의 경로는 쓸 수 없습니다';
  if (/^note not found|no such/i.test(msg)) return '노트를 찾을 수 없습니다';
  if (/not a Lemory-generated note|refusing/i.test(msg)) return '직접 쓴 노트는 여기서 지울 수 없습니다';
  if (/empty query/i.test(msg)) return '검색어를 입력해 주세요';
  if (/FTS query execution failed/i.test(msg)) return '검색어를 처리하지 못했습니다. 특수문자를 줄여 보세요';
  return msg;
}

interface ReqOpts {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  body?: unknown;
  raw?: BodyInit;
  contentType?: string;
  signal?: AbortSignal;
  keepalive?: boolean;
}

async function request(url: string, opts: ReqOpts = {}): Promise<Response> {
  const headers: Record<string, string> = {...CLIENT_HEADER};
  let body: BodyInit | undefined;
  if (opts.raw !== undefined) {
    body = opts.raw;
    headers['Content-Type'] = opts.contentType ?? 'application/octet-stream';
  } else if (opts.body !== undefined) {
    body = JSON.stringify(opts.body);
    headers['Content-Type'] = 'application/json';
  }
  let res: Response;
  try {
    res = await fetch(url, {method: opts.method ?? (body ? 'POST' : 'GET'), headers, body, signal: opts.signal, keepalive: opts.keepalive});
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e;
    throw new ApiError(0, '서버에 연결할 수 없습니다', null, false);
  }
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    // a proxy in front of a stopped server (the Vite dev proxy, a reverse proxy)
    // answers 502/503/504 with no body of its own: that is "server unreachable"
    if ((res.status === 502 || res.status === 503 || res.status === 504 || (import.meta.env.DEV && res.status === 500)) && !text.trim().startsWith('{')) {
      throw new ApiError(0, '서버에 연결할 수 없습니다', null, false);
    }
    let parsed: unknown = text;
    try {
      parsed = JSON.parse(text);
    } catch {
      /* plain-text error */
    }
    const detail = (parsed as {detail?: unknown} | null)?.detail ?? parsed;
    const routeMissing = res.status === 404 && (detail === 'Not Found' || text === '');
    throw new ApiError(res.status, errorMessage(res.status, parsed), detail, routeMissing || res.status === 501);
  }
  return res;
}

async function json<R>(url: string, opts?: ReqOpts): Promise<R> {
  const res = await request(url, opts);
  return (await res.json()) as R;
}

function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== '') u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : '';
}

const enc = encodeURIComponent;

/** In development only, fall back to typed fixtures when a route is missing. */
async function withFixture<R>(name: string, call: () => Promise<R>, args?: unknown): Promise<R> {
  try {
    return await call();
  } catch (e) {
    if (import.meta.env.DEV && e instanceof ApiError && e.unavailable) {
      const fx = await import('./fixtures');
      const out = fx.fixture(name, args) as R | undefined;
      if (out !== undefined) return out;
    }
    throw e;
  }
}

export const api = {
  // -------------------------------------------------------------- system
  health: () => json<T.Health>('/health'),
  overview: () => json<T.Overview>('/api/overview'),
  system: () => withFixture('system', () => json<T.SystemInfo>('/api/system')),
  config: () => json<T.ConfigResponse>('/api/config'),
  patchConfig: (changed: T.Tunables) => json<{changed: T.Tunables; llm?: T.LlmStatus}>('/api/config', {method: 'PATCH', body: changed}),
  /** Lists an Ollama / LM Studio server's chat models; never generates. */
  probeAnswerServer: (base_url: string) => json<T.AnswerProbe>('/api/answer/probe', {body: {base_url}}),
  /** null when the server predates live progress (contract §5). */
  indexProgress: async (): Promise<T.IndexProgress | null> => {
    try {
      return await json<T.IndexProgress>('/api/index/progress');
    } catch (e) {
      if (e instanceof ApiError && e.unavailable) return null;
      throw e;
    }
  },
  indexPlan: (full: boolean) => json<T.IndexPlan>(`/api/index_plan${qs({full})}`),
  index: (full: boolean) => json<T.IndexReport>('/index', {body: {full}}),
  events: (limit = 80, kinds = '') => json<T.LemoryEvent[]>(`/api/events${qs({limit, kinds})}`),
  clients: (days = 7) => json<T.ClientStat[]>(`/api/clients${qs({days})}`),

  // -------------------------------------------------------------- notes
  notes: () => json<T.NoteRow[]>('/api/notes'),
  note: (path: string) => json<T.NoteDetail>(`/api/note?path=${enc(path)}`),
  raw: (path: string) => json<T.RawNote>(`/api/raw?path=${enc(path)}`),
  tags: () => json<T.TagCount[]>('/api/tags'),
  titles: () => json<{titles: Array<{title: string; path: string}>}>('/api/titles'),
  related: (path: string, k = 8) => json<T.Related[]>(`/api/related${qs({path, k})}`),
  save: (path: string, content: string, expect_mtime?: number | null, keepalive = false) =>
    json<{saved: string; mtime: number}>('/api/note', {method: 'PUT', body: {path, content, expect_mtime: expect_mtime ?? null}, keepalive}),
  rename: (src: string, dst: string) => json<{renamed: string}>('/api/note/rename', {body: {src, dst}}),
  remove: (path: string) => json<{trashed: string; moved_to: string}>('/api/note/delete', {body: {path}}),
  trash: () => json<T.TrashEntry[]>('/api/trash'),
  restore: (name: string) => json<{restored: string}>('/api/trash/restore', {body: {name}}),
  purge: (name: string) => json<{purged: string}>('/api/trash/purge', {body: {name}}),
  mentions: (path: string) => withFixture('mentions', () => json<T.Mentions>(`/api/mentions?path=${enc(path)}`), path),
  noteView: (path: string) => withFixture('note_view', () => json<T.NoteView>(`/api/note_view?path=${enc(path)}`), path),
  graph: (p: {focus?: string; depth?: number; limit?: number} = {}) =>
    withFixture('graph', () => json<T.GraphResponse>(`/api/graph${qs(p)}`), p),

  // -------------------------------------------------------------- search & ask
  search: (q: string, p: {k?: number; mode?: string; rerank?: boolean} & T.SearchScope = {}, signal?: AbortSignal) =>
    withFixture('search', () => json<T.SearchResponse>(`/api/search${qs({q, ...p})}`, {signal}), q),
  suggest: (q: string, k = 8, signal?: AbortSignal) =>
    withFixture('suggest', () => json<{items: T.SuggestItem[]}>(`/api/suggest${qs({q, k})}`, {signal}), q),
  legacySearch: (q: string, k = 8, mode = 'hybrid') => json<T.LegacyHit[]>(`/search${qs({q, k, mode})}`),
  legacyAsk: (question: string, k = 8) => json<{answer: string; sources: T.LegacyHit[]}>('/ask', {body: {question, k}}),
  async askStream(
    body: {question: string; k?: number; scope?: T.SearchScope; history?: Array<{role: 'user' | 'assistant'; content: string}>; session?: string},
    onFrame: (f: T.AskFrame) => void,
    signal?: AbortSignal,
  ): Promise<void> {
    // DEV only: `localStorage['lemory.dev.fakeAsk'] = '1'` streams a fixture answer
    // so the LLM path (deltas, citations, history) can be exercised without a model.
    if (import.meta.env.DEV && localStorage.getItem('lemory.dev.fakeAsk') === '1') {
      const fx = await import('./fixtures');
      return fx.fakeAskStream(body.question, onFrame, signal);
    }
    try {
      const res = await request('/api/ask/stream', {body, signal});
      await readSSE<T.AskFrame>(res, onFrame);
    } catch (e) {
      if (import.meta.env.DEV && e instanceof ApiError && e.unavailable) {
        const fx = await import('./fixtures');
        return fx.fakeAskStream(body.question, onFrame, signal);
      }
      throw e;
    }
  },

  // -------------------------------------------------------------- today / inbox
  today: (date?: string) => withFixture('today', () => json<T.TodayResponse>(`/api/today${qs({date})}`), date),
  todayOpen: (date?: string) => json<{path: string; created: boolean; mtime: number}>('/api/today/open', {body: date ? {date} : {}}),
  capture: (b: {text?: string; url?: string; title?: string; tags?: string[]; source?: 'quick' | 'web' | 'share' | 'voice'}) =>
    json<T.CaptureResponse>('/api/capture', {body: b}),
  inbox: () => withFixture('inbox', () => json<T.InboxResponse>('/api/inbox')),
  inboxFile: (b: {path: string; folder: string; title?: string; tags?: string[]; links?: string[]; expect_mtime?: number | null}) =>
    json<{path: string}>('/api/inbox/file', {body: b}),
  inboxDiscard: (path: string) => json<{trashed: string; moved_to: string}>('/api/inbox/discard', {body: {path}}),
  importKakao: (file: Blob, p: {room?: string; me?: string; dry_run: boolean}) =>
    json<T.KakaoImport>(`/api/import/kakao${qs({room: p.room, me: p.me, dry_run: p.dry_run ? 1 : 0})}`, {raw: file}),
  importFile: (file: Blob, name: string) => json<T.FileImport>(`/api/import/file${qs({name})}`, {raw: file}),

  // -------------------------------------------------------------- review
  review: () => withFixture('review', () => json<T.ReviewResponse>('/api/review')),
  grade: (path: string, grade: T.Grade) => json<{path: string; due: number; interval_days: number}>('/api/review/grade', {body: {path, grade}}),
  track: (path: string, on: boolean) => json<{path: string; tracked: boolean}>('/api/review/track', {body: {path, on}}),
  pending: () => json<T.PendingNote[]>('/api/pending'),
  approve: (path: string) => json<{approved: string}>('/memory/approve', {body: {path}}),
  conflicts: (threshold = 0.75, limit = 20) => json<T.Conflict[]>(`/api/conflicts${qs({threshold, limit})}`),
  drift: () => json<T.Drift>('/api/drift'),
  suggestLinks: (k = 12, path?: string) => json<T.LinkSuggestion[]>(`/api/suggest_links${qs({k, path})}`),

  // -------------------------------------------------------------- memory
  memories: (p: {type?: string; q?: string; client?: string; limit?: number; offset?: number} = {}) =>
    withFixture('memories', () => json<T.MemoriesResponse>(`/api/memories${qs(p)}`), p),
  memory: (path: string) => withFixture('memory', () => json<T.MemoryDetail>(`/api/memory?path=${enc(path)}`), path),
  remember: (b: {content: string; title?: string; folder?: string; tags?: string[]}) =>
    json<{saved: string; related: unknown[]}>('/memory', {body: b}),
  rememberFragment: (b: {content: string; type?: string; topic?: string; case?: string; title?: string; tags?: string[]; anchor?: boolean; confidence?: number}) =>
    json<{saved: string; type: string}>('/memory/fragment', {body: b}),
  aiTrash: (path: string) => json<{trashed: string; moved_to: string}>('/memory/trash', {body: {path}}),
  anchor: (path: string, pinned: boolean) => json<{path: string; anchor: boolean}>('/memory/anchor', {body: {path, pinned}}),
  anchors: () => json<{anchors: T.Anchor[]}>('/api/anchors?limit=40'),
  persona: () => json<{path: string; body: string; exists: boolean}>('/api/persona'),
  scenes: () => json<{scenes: T.Scene[]}>('/api/scenes'),
  cases: () => json<{cases: T.CaseRow[]}>('/api/cases?limit=40'),
  caseBrief: (c: string) => json<T.CaseBrief>(`/api/case?case=${enc(c)}`),
  skills: () => json<{skills: T.Skill[]}>('/api/skills'),
  recall: (p: {q?: string; type?: string; case?: string; k?: number}) => json<{results: T.RecallFragment[]}>(`/api/recall${qs({k: 20, ...p})}`),
  consolidate: () => json<T.ConsolidateReport>('/memory/consolidate', {method: 'POST'}),
  extractSkills: () => json<{skills_written: string[]}>('/memory/skills-extract', {method: 'POST'}),

  // -------------------------------------------------------------- assistant / voice
  assistant: () => json<T.AssistantStatus>('/api/assistant/status'),
  setModel: (size: string) => json<{size: string; model: string}>('/api/assistant/model', {body: {size}}),
  stt: (audio: Blob) => json<{text: string}>('/api/assistant/stt', {raw: audio, contentType: audio.type || 'audio/webm'}),
  async tts(text: string, voice?: string): Promise<Blob> {
    const res = await request('/api/assistant/tts', {body: {text, voice}});
    return res.blob();
  },
  async warmup(onFrame: (f: {stage: string; status?: string; msg?: string}) => void, signal?: AbortSignal) {
    const res = await request('/api/assistant/warmup', {signal});
    await readSSE(res, onFrame);
  },
};

export type Api = typeof api;

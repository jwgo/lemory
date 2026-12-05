/** Pure helpers for the 기억 screen: labels, grouping, fallbacks. Tested. */
import type {ConsolidateReport, LemoryEvent, MemoryItem, RecallFragment} from '../../api/types';
import {toISODate} from '../../lib/dates';

export const TYPE_ORDER = ['fact', 'decision', 'error', 'preference', 'procedure', 'relation', 'episode', 'belief'] as const;

export const TYPE_LABEL: Record<string, string> = {
  fact: '사실',
  decision: '결정',
  error: '오류',
  preference: '선호',
  procedure: '절차',
  relation: '관계',
  episode: '세션',
  belief: '믿음',
};

export type TokenColor = 'default' | 'red' | 'orange' | 'yellow' | 'green' | 'teal' | 'cyan' | 'blue' | 'purple' | 'pink' | 'gray';

const TYPE_COLOR: Record<string, TokenColor> = {
  fact: 'blue',
  decision: 'purple',
  error: 'red',
  preference: 'pink',
  procedure: 'teal',
  relation: 'cyan',
  episode: 'gray',
  belief: 'orange',
};

export function typeLabel(t: string | null | undefined): string {
  if (!t) return '기억';
  return TYPE_LABEL[t] ?? t;
}

export function typeColor(t: string | null | undefined): TokenColor {
  return (t && TYPE_COLOR[t]) || 'default';
}

// ------------------------------------------------------------------ events

export const EVENT_LABEL: Record<string, string> = {
  search: '검색',
  ask: '질문',
  assistant: '비서 질문',
  memory: '새 기억',
  append: '덧붙임',
  trash: '되돌림',
  restore: '복원',
  purge: '영구 삭제',
  approve: '승인',
  import: '가져오기',
  review: '복습',
};

const EVENT_COLOR: Record<string, TokenColor> = {
  search: 'blue',
  ask: 'blue',
  assistant: 'blue',
  memory: 'green',
  append: 'teal',
  trash: 'orange',
  restore: 'cyan',
  purge: 'red',
  approve: 'purple',
  import: 'gray',
  review: 'gray',
};

export function eventLabel(kind: string): string {
  return EVENT_LABEL[kind] ?? kind;
}

export function eventColor(kind: string): TokenColor {
  return EVENT_COLOR[kind] ?? 'default';
}

export const READ_KINDS = new Set(['search', 'ask', 'assistant']);
export const WRITE_KINDS = new Set(['memory', 'append', 'import', 'approve', 'review']);
export const UNDO_KINDS = new Set(['trash', 'restore', 'purge']);

export type EventFilter = 'all' | 'read' | 'write' | 'undo';

export function matchesEventFilter(e: LemoryEvent, f: EventFilter): boolean {
  if (f === 'all') return true;
  if (f === 'read') return READ_KINDS.has(e.kind);
  if (f === 'write') return WRITE_KINDS.has(e.kind);
  return UNDO_KINDS.has(e.kind);
}

export interface DayGroup {
  day: string;
  events: LemoryEvent[];
}

/** Events (newest first) → day buckets in local time, order preserved. */
export function groupByDay(events: readonly LemoryEvent[]): DayGroup[] {
  const out: DayGroup[] = [];
  for (const e of events) {
    const day = toISODate(new Date((e.ts || 0) * 1000));
    const last = out[out.length - 1];
    if (last && last.day === day) last.events.push(e);
    else out.push({day, events: [e]});
  }
  return out;
}

/**
 * Paths whose newest trash/restore/purge event says the note is gone, so the
 * feed does not offer to trash it again. Events are newest first.
 */
export function goneFromEvents(events: readonly LemoryEvent[]): Set<string> {
  const seen = new Set<string>();
  const gone = new Set<string>();
  for (const e of events) {
    if (!e.path || !UNDO_KINDS.has(e.kind) || seen.has(e.path)) continue;
    seen.add(e.path);
    if (e.kind !== 'restore') gone.add(e.path);
  }
  return gone;
}

// ------------------------------------------------------------------ actions

/** Toast text for a pyramid pass (same facts as the legacy console). */
export function consolidateMessage(r: ConsolidateReport): string {
  if (!r.atoms) return '승격할 새 기억이 없어요';
  const created = Array.isArray(r.scenes_created) ? r.scenes_created.length : 0;
  const updated = Array.isArray(r.scenes_updated) ? r.scenes_updated.length : 0;
  return (
    `아톰 ${r.atoms}건 → 장면 ${created}개 생성 · ${updated}개 갱신` +
    (r.persona ? ' · 페르소나 갱신' : '') +
    (r.used_llm ? '' : ' (LLM 없이 규칙으로 정리)')
  );
}

export function skillsMessage(written: readonly string[] | null | undefined): string {
  const n = written?.length ?? 0;
  return n ? `스킬 ${n}개를 새로 추출했어요` : '새로 추출된 스킬이 없어요';
}

/** `/memory/trash` → `moved_to` is `.trash/<name>`; restore wants the bare name. */
export function trashName(movedTo: string): string {
  return movedTo.split(/[\\/]/).pop() ?? movedTo;
}

/** Server refusals for the forget action, in plain Korean. */
export function forgetErrorText(message: string): string {
  if (/lemory-generated|lemory_generated|refusing/i.test(message)) return '직접 쓴 노트라서 여기서는 잊을 수 없어요. 노트 화면에서 지워 주세요';
  if (/no such note|not found/i.test(message)) return '이미 없는 노트예요';
  return message;
}

// ------------------------------------------------------------------ rows

/** One list row; the legacy recall shape maps onto it with fewer facts. */
export interface MemRow {
  path: string;
  title: string;
  type: string | null;
  case: string | null;
  status: string | null;
  confidence: number | null;
  anchor: boolean;
  client: string | null;
  mtime: number | null;
  revisions: number | null;
  snippet: string;
  hits: number | null;
}

export function fromItem(m: MemoryItem): MemRow {
  return {
    path: m.path,
    title: m.title || basenameNoExt(m.path),
    type: m.type || null,
    case: m.case,
    status: m.status,
    confidence: typeof m.confidence === 'number' ? m.confidence : null,
    anchor: Boolean(m.anchor),
    client: m.client,
    mtime: m.mtime || null,
    revisions: typeof m.revisions === 'number' ? m.revisions : null,
    snippet: m.snippet ?? '',
    hits: typeof m.hits === 'number' ? m.hits : null,
  };
}

export function fromRecall(r: RecallFragment): MemRow {
  const text = typeof r.text === 'string' ? r.text : '';
  return {
    path: r.path,
    title: (typeof r.note === 'string' && r.note) || basenameNoExt(r.path),
    type: r.type || null,
    case: r.case ?? null,
    status: r.status ?? null,
    confidence: null,
    anchor: Boolean(r.anchor),
    client: null,
    mtime: null,
    revisions: null,
    snippet: text.length > 240 ? `${text.slice(0, 240)}…` : text,
    hits: null,
  };
}

/** Keep the first row per path (pages may overlap when the vault changes). */
export function dedupeByPath<T extends {path: string}>(rows: readonly T[]): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const r of rows) {
    if (seen.has(r.path)) continue;
    seen.add(r.path);
    out.push(r);
  }
  return out;
}

export function basenameNoExt(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.md$/i, '');
}

/** Remove the `## 변천` section (shown as its own timeline). */
export function stripTrail(body: string): string {
  return body
    .replace(/(^|\n)## 변천[ \t]*\n[\s\S]*?(?=\n## |$)/, '$1')
    .replace(/\n{3,}/g, '\n\n')
    .trimEnd();
}

/** Drop a leading `# 제목` line (the drawer header already shows it). */
export function stripTitle(body: string): string {
  return body.replace(/^\s*#\s+[^\n]*(\n|$)/, '').replace(/^\s+/, '');
}

/** `## 변천` entries (`- 2026-11-02 · text`) newest first, like the server. */
export function parseTrail(body: string): Array<{date: string; text: string}> {
  const m = /(?:^|\n)## 변천[ \t]*\n([\s\S]*?)(?=\n## |$)/.exec(body);
  if (!m) return [];
  const out: Array<{date: string; text: string}> = [];
  for (const ln of m[1].split('\n')) {
    const e = /^\s*-\s*(\d{4}-\d{2}-\d{2})\s*(?:[·:]\s*)?(.*)$/.exec(ln);
    if (e) out.push({date: e[1], text: e[2].trim()});
  }
  return out.reverse();
}

/** A frontmatter flag the server writes as `anchor: true`. */
export function isTruthy(v: unknown): boolean {
  if (typeof v === 'boolean') return v;
  if (typeof v === 'number') return v !== 0;
  if (typeof v === 'string') return ['true', 'yes', '1'].includes(v.trim().toLowerCase());
  return false;
}

/** Frontmatter value → one readable line. */
export function fmDisplay(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (Array.isArray(v)) return v.map((x) => fmDisplay(x)).join(', ');
  if (typeof v === 'object') {
    try {
      return JSON.stringify(v);
    } catch {
      return String(v);
    }
  }
  return String(v);
}

export function confidenceLabel(c: number | null | undefined): string | null {
  if (typeof c !== 'number' || !Number.isFinite(c)) return null;
  const pct = c <= 1 ? Math.round(c * 100) : Math.round(c);
  return `확신 ${pct}%`;
}

/** Distinct non-empty values, sorted for a stable menu. */
export function distinct(values: ReadonlyArray<string | null | undefined>): string[] {
  return [...new Set(values.filter((v): v is string => typeof v === 'string' && v.trim() !== ''))].sort((a, b) => a.localeCompare(b, 'ko'));
}

/** Next offset for "더 보기", or undefined when everything is loaded. */
export function nextOffset(pages: ReadonlyArray<{total: number; items: readonly unknown[]}>): number | undefined {
  if (!pages.length) return 0;
  const last = pages[pages.length - 1];
  const loaded = pages.reduce((n, p) => n + p.items.length, 0);
  if (!last.items.length || loaded >= last.total) return undefined;
  return loaded;
}

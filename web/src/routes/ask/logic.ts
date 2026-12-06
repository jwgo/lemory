/**
 * Pure logic of the 묻기 screen: the streamed-answer frame reducer, follow-up
 * history, scope ⇄ URL params, citation parsing, thread persistence and the
 * small Korean text helpers. No React, no fetch: everything here is tested.
 */
import type {AskFrame, AskSource, NoteRow, SearchScope, TagCount} from '../../api/types';
import {stripHighlights} from '../../lib/highlight';

// ------------------------------------------------------------------ turns

export type TurnStatus =
  /** request sent, nothing back yet */
  | 'searching'
  /** sources arrived; deltas may follow */
  | 'streaming'
  | 'done'
  /** the server has no answer model: sources only */
  | 'no_llm'
  | 'error'
  /** the user stopped it (partial answer kept) */
  | 'stopped';

export interface Turn {
  id: string;
  question: string;
  scope: SearchScope;
  status: TurnStatus;
  sources: AskSource[];
  /** Markdown answer so far (or final). */
  answer: string;
  /** Source numbers the answer used; live-parsed until `done.cited` arrives. */
  cited: number[];
  model?: string | null;
  seconds?: number | null;
  error?: string | null;
  /** why it failed, when the screen should say more than the message */
  errorKind?: 'unavailable' | 'offline' | null;
  /** epoch ms */
  at: number;
}

export function newTurn(question: string, scope: SearchScope, id = makeId(), at = Date.now()): Turn {
  return {id, question, scope: {...scope}, status: 'searching', sources: [], answer: '', cited: [], at};
}

export function makeId(): string {
  return `t${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`;
}

export const isLive = (t: Turn) => t.status === 'searching' || t.status === 'streaming';

/** Fold one SSE frame into a turn. Unknown frames and frames after the end are ignored. */
export function reduceFrame(t: Turn, f: AskFrame | Record<string, unknown>): Turn {
  if (!isLive(t) || !f || typeof f !== 'object') return t;
  if ('error' in f && typeof f.error === 'string') {
    return {...t, status: 'error', error: f.error || '답변하지 못했어요'};
  }
  if ('sources' in f && Array.isArray(f.sources)) {
    return {...t, status: 'streaming', sources: sanitizeSources(f.sources as unknown[])};
  }
  if ('delta' in f && typeof f.delta === 'string') {
    const answer = t.answer + f.delta;
    return {...t, status: 'streaming', answer, cited: parseCitations(answer, knownNumbers(t.sources))};
  }
  if ('done' in f && f.done) {
    const d = f as {answer?: unknown; cited?: unknown; model?: unknown; seconds?: unknown; no_llm?: unknown};
    const answer = typeof d.answer === 'string' && d.answer.trim() ? d.answer : t.answer;
    const cited = Array.isArray(d.cited) && d.cited.length
      ? d.cited.filter((n): n is number => typeof n === 'number')
      : parseCitations(answer, knownNumbers(t.sources));
    const noLlm = d.no_llm === true && !answer.trim();
    return {
      ...t,
      status: noLlm ? 'no_llm' : 'done',
      answer,
      cited,
      model: typeof d.model === 'string' ? d.model : null,
      seconds: typeof d.seconds === 'number' ? d.seconds : null,
    };
  }
  return t;
}

/** The stream closed. A turn still live here never got its `done`/`error` frame. */
export function finishTurn(t: Turn): Turn {
  if (!isLive(t)) return t;
  if (t.answer.trim()) return {...t, status: 'done', cited: parseCitations(t.answer, knownNumbers(t.sources))};
  return {...t, status: 'error', error: '답변이 중간에 끊겼어요'};
}

/** The user pressed 멈추기 (or Esc): keep what arrived, no error. */
export function stopTurn(t: Turn): Turn {
  return isLive(t) ? {...t, status: 'stopped'} : t;
}

/** A thrown request error (network, 4xx/5xx) ends the turn. */
export function failTurn(t: Turn, message: string, kind?: 'unavailable' | 'offline'): Turn {
  return isLive(t) ? {...t, status: 'error', error: message, errorKind: kind ?? null} : t;
}

function sanitizeSources(raw: unknown[]): AskSource[] {
  const out: AskSource[] = [];
  raw.forEach((r, i) => {
    if (!r || typeof r !== 'object') return;
    const s = r as Partial<AskSource>;
    if (typeof s.path !== 'string' || !s.path) return;
    out.push({
      n: typeof s.n === 'number' ? s.n : i + 1,
      path: s.path,
      title: typeof s.title === 'string' && s.title ? s.title : baseTitle(s.path),
      heading: typeof s.heading === 'string' ? s.heading : null,
      snippet: typeof s.snippet === 'string' ? s.snippet : '',
      score: typeof s.score === 'number' ? s.score : 0,
      signals: s.signals ?? {vector: false, bm25: false, graph: false, temporal: false, rerank: false},
    });
  });
  return out;
}

const knownNumbers = (sources: AskSource[]) => new Set(sources.map((s) => s.n));

// -------------------------------------------------------------- citations

/**
 * `[1]`, `[2, 3]` inside answer text, but not `[[wikilinks]]`, `[1](url)` or
 * `[x]` task boxes. Used both as an Astryx inline-plugin pattern (global flag)
 * and for parsing.
 */
export const CITE_PATTERN = /(?<!\[)\[(\d{1,3}(?:\s*[,，]\s*\d{1,3})*)\](?!\]|\()/g;

export function citeNumbers(group: string): number[] {
  return group
    .split(/[,，]/)
    .map((s) => Number(s.trim()))
    .filter((n) => Number.isInteger(n) && n > 0);
}

/** Distinct citation numbers in order of first use; limited to `known` when given. */
export function parseCitations(text: string, known?: Set<number>): number[] {
  const out: number[] = [];
  const re = new RegExp(CITE_PATTERN.source, 'g');
  let m: RegExpExecArray | null;
  while ((m = re.exec(text)) !== null) {
    for (const n of citeNumbers(m[1])) {
      if (known && known.size && !known.has(n)) continue;
      if (!out.includes(n)) out.push(n);
    }
  }
  return out;
}

/** Remove `[n]` markers (for speech and fragment titles). */
export function stripCitations(text: string): string {
  return text
    .replace(new RegExp(CITE_PATTERN.source, 'g'), '')
    .replace(/[ \t]+([.,!?。])/g, '$1')
    .replace(/[ \t]+$/gm, '');
}

/** Replace `[n]` with Obsidian wikilinks so a saved answer keeps its sources. */
export function linkifyCitations(text: string, sources: AskSource[]): string {
  const byN = new Map(sources.map((s) => [s.n, s]));
  return text.replace(new RegExp(CITE_PATTERN.source, 'g'), (whole, group: string) => {
    const links = citeNumbers(group)
      .map((n) => byN.get(n))
      .filter((s): s is AskSource => Boolean(s))
      .map((s) => `[[${s.path.replace(/\.md$/i, '')}|${s.title}]]`);
    return links.length ? `(${links.join(', ')})` : whole;
  });
}

/**
 * The source rows worth showing: a later row of the same note with the same
 * excerpt (an index-time metadata chunk is displayed with the note's body
 * text, so it reads as a duplicate) is folded into the first one, unless the
 * answer cites it. Numbers are kept, so [n] still matches the answer.
 */
export function visibleSources<S extends {n: number; path: string; snippet?: string}>(sources: S[], cited: number[] = []): S[] {
  const seen = new Set<string>();
  return sources.filter((s) => {
    const key = `${s.path}\u0000${(s.snippet ?? '').trim()}`;
    if (seen.has(key) && !cited.includes(s.n)) return false;
    seen.add(key);
    return true;
  });
}

// ---------------------------------------------------------------- history

export type HistoryMsg = {role: 'user' | 'assistant'; content: string};

/**
 * Prior exchanges for a follow-up: completed answers only (no-model, stopped
 * and failed turns carry no assistant reply and are skipped entirely), newest
 * `maxTurns`, each side trimmed to `maxChars`.
 */
export function buildHistory(turns: Turn[], maxTurns = 6, maxChars = 1500): HistoryMsg[] {
  const usable = turns.filter((t) => t.status === 'done' && t.answer.trim() && t.question.trim());
  const out: HistoryMsg[] = [];
  for (const t of usable.slice(-maxTurns)) {
    out.push({role: 'user', content: clip(t.question.trim(), maxChars)});
    out.push({role: 'assistant', content: clip(t.answer.trim(), maxChars)});
  }
  return out;
}

const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

// ------------------------------------------------------------------ scope

export const SCOPE_KEYS = ['folder', 'tag', 'type', 'after', 'before'] as const;
export type ScopeKey = (typeof SCOPE_KEYS)[number];

const DATE_RE = /^\d{4}(-\d{2}(-\d{2})?)?$/;

export function cleanScope(s: SearchScope): SearchScope {
  const out: SearchScope = {};
  for (const k of SCOPE_KEYS) {
    const v = s[k]?.trim();
    if (!v) continue;
    if ((k === 'after' || k === 'before') && !DATE_RE.test(v)) continue;
    out[k] = v;
  }
  return out;
}

export function scopeFromParams(p: URLSearchParams): SearchScope {
  const s: SearchScope = {};
  for (const k of SCOPE_KEYS) {
    const v = p.get(k);
    if (v) s[k] = v;
  }
  return cleanScope(s);
}

/** A setParams patch: every scope key, null when unset (so cleared keys leave the URL). */
export function scopeToParams(s: SearchScope): Record<ScopeKey, string | null> {
  const c = cleanScope(s);
  return {folder: c.folder ?? null, tag: c.tag ?? null, type: c.type ?? null, after: c.after ?? null, before: c.before ?? null};
}

export const sameScope = (a: SearchScope, b: SearchScope) => SCOPE_KEYS.every((k) => (a[k] ?? '') === (b[k] ?? ''));
export const scopeCount = (s: SearchScope) => SCOPE_KEYS.filter((k) => s[k]).length;

export const TYPE_LABEL: Record<string, string> = {
  fact: '사실', decision: '결정', error: '오류', preference: '선호', procedure: '절차', relation: '관계', episode: '에피소드', belief: '믿음',
};

export interface ScopeChip {
  key: ScopeKey;
  label: string;
}

/** Active filters as removable chips (after+before read as one range when both set). */
export function scopeChips(s: SearchScope): ScopeChip[] {
  const c = cleanScope(s);
  const out: ScopeChip[] = [];
  if (c.folder) out.push({key: 'folder', label: `폴더 ${c.folder}`});
  if (c.tag) out.push({key: 'tag', label: `#${c.tag.replace(/^#/, '')}`});
  if (c.type) out.push({key: 'type', label: `종류 ${TYPE_LABEL[c.type] ?? c.type}`});
  if (c.after) out.push({key: 'after', label: `${c.after} 이후`});
  if (c.before) out.push({key: 'before', label: `${c.before} 이전`});
  return out;
}

/** Every folder (and parent folder) that holds a note, sorted. */
export function foldersFromNotes(notes: Pick<NoteRow, 'path'>[]): string[] {
  const set = new Set<string>();
  for (const n of notes) {
    const parts = n.path.split('/').slice(0, -1);
    for (let i = 1; i <= parts.length; i++) set.add(parts.slice(0, i).join('/'));
  }
  return [...set].sort((a, b) => a.localeCompare(b, 'ko'));
}

// --------------------------------------------------------- instant search

/** Worth an instant lookup: two characters, or one Hangul syllable / Hanja. */
export function shouldInstant(q: string): boolean {
  const t = q.trim();
  if (!t || t.startsWith('/')) return false;
  if (t.length >= 2) return true;
  return /[가-힣一-鿿]/.test(t);
}

/** The heading worth showing next to a title (hides empty, synthetic and repeated ones). */
export function cleanHeading(title: string, heading: string | null | undefined): string | null {
  const h = (heading ?? '').trim();
  if (!h || h.startsWith('↩')) return null;
  const parts = h.split(' > ').map((p) => p.trim()).filter(Boolean);
  // a breadcrumb usually starts with the note's own H1
  while (parts.length && parts[0] === title) parts.shift();
  return parts.length ? parts.join(' › ') : null;
}

/** The last segment of a heading breadcrumb (what to scroll to in the note). */
export function headingTarget(heading: string | null | undefined): string | null {
  const h = (heading ?? '').trim();
  if (!h || h.startsWith('↩')) return null;
  const parts = h.split(' > ').map((p) => p.trim()).filter(Boolean);
  return parts[parts.length - 1] ?? null;
}

/** A short plain-text probe from a snippet, to find its paragraph in the rendered note. */
export function snippetProbe(snippet: string | null | undefined, len = 14): string | null {
  const plain = stripHighlights(snippet)
    .replace(/^[…\s.]+/, '')
    // leading list markers and #tags are not in the rendered paragraph's text the same way
    .replace(/^(?:[-*+]\s+|\d+\.\s+|#[^\s#]+\s*)+/u, '')
    .replace(/[*_`#>[\]=]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  if (plain.length < 4) return null;
  return plain.slice(0, len);
}

/** score relative to the set's best, 0–1 (scores are RRF-scale, never show them as %). */
export function relScore(score: number, all: number[]): number {
  const max = Math.max(...all.filter((x) => Number.isFinite(x)), 0);
  if (!(max > 0) || !Number.isFinite(score)) return 0;
  return Math.max(0, Math.min(1, score / max));
}

/** DOM id of the i-th instant result (aria-activedescendant target). */
export const hitId = (listId: string, i: number) => `${listId}-${i}`;

// ------------------------------------------------------------------ Korean

/** True when the last Hangul syllable has a final consonant (받침). */
export function hasBatchim(word: string): boolean {
  const ch = word.trim().slice(-1);
  const code = ch.charCodeAt(0) - 0xac00;
  if (code < 0 || code > 11171) return /[0-9]$/.test(ch) ? /[013678]$/.test(ch) : false;
  return code % 28 !== 0;
}

/** ‘보증금’으로 / ‘전세’로 / ‘서울’로 (ㄹ받침 takes 로). */
export function withRo(word: string): string {
  const ch = word.trim().slice(-1);
  const code = ch.charCodeAt(0) - 0xac00;
  const rieul = (code >= 0 && code <= 11171 && code % 28 === 8) || /[178]/.test(ch);
  return `‘${word}’${hasBatchim(word) && !rieul ? '으로' : '로'}`;
}

// ---------------------------------------------------------------- commands

export type Command = {kind: 'search'; q: string} | {kind: 'remember'; text: string} | {kind: 'help'} | null;

/** Legacy assistant slash commands: `/검색 질의`, `/기억 내용`. */
export function parseCommand(input: string): Command {
  const t = input.trim();
  if (!t.startsWith('/')) return null;
  let m = /^\/(검색|s|search)(?:\s+([\s\S]*))?$/i.exec(t);
  if (m) return m[2]?.trim() ? {kind: 'search', q: m[2].trim()} : {kind: 'help'};
  m = /^\/(기억|m|remember)(?:\s+([\s\S]*))?$/i.exec(t);
  if (m) return m[2]?.trim() ? {kind: 'remember', text: m[2].trim()} : {kind: 'help'};
  return {kind: 'help'};
}

// ------------------------------------------------------------ persistence

export const THREAD_KEY = 'lemory.ask.thread';

/** Threads are kept per vault: switching vaults never shows another vault's answers. */
export function threadKey(vault: string | null | undefined): string | null {
  const v = (vault ?? '').trim().replace(/\\/g, '/').replace(/\/+$/, '');
  return v ? `${THREAD_KEY}:${v.toLowerCase()}` : null;
}
const MAX_SAVED = 30;

export function serializeThread(turns: Turn[]): string {
  return JSON.stringify(turns.slice(-MAX_SAVED));
}

/** Restore a saved thread; a turn that was live when the page went away becomes `stopped`. */
export function parseThread(raw: string | null): Turn[] {
  if (!raw) return [];
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return [];
  }
  if (!Array.isArray(data)) return [];
  const out: Turn[] = [];
  for (const d of data) {
    if (!d || typeof d !== 'object') continue;
    const t = d as Partial<Turn>;
    if (typeof t.id !== 'string' || typeof t.question !== 'string') continue;
    const status: TurnStatus = (['done', 'no_llm', 'error', 'stopped'] as const).includes(t.status as 'done')
      ? (t.status as TurnStatus)
      : 'stopped';
    out.push({
      id: t.id,
      question: t.question,
      scope: cleanScope(t.scope ?? {}),
      status,
      sources: Array.isArray(t.sources) ? sanitizeSources(t.sources) : [],
      answer: typeof t.answer === 'string' ? t.answer : '',
      cited: Array.isArray(t.cited) ? t.cited.filter((n): n is number => typeof n === 'number') : [],
      model: typeof t.model === 'string' ? t.model : null,
      seconds: typeof t.seconds === 'number' ? t.seconds : null,
      error: typeof t.error === 'string' ? t.error : null,
      errorKind: t.errorKind === 'unavailable' || t.errorKind === 'offline' ? t.errorKind : null,
      at: typeof t.at === 'number' ? t.at : 0,
    });
  }
  return out;
}

// ------------------------------------------------------------ suggestions

const isDaily = (p: string) => /(^|\/)\d{4}-\d{2}-\d{2}\.md$/i.test(p);

/** A few starter questions from what is actually in this vault. */
export function suggestQuestions(notes: NoteRow[], tags: TagCount[], max = 4): string[] {
  const out: string[] = [];
  const recent = notes
    .filter((n) => n.title && !isDaily(n.path) && (n.snippet ?? '').trim() && !(n.snippet ?? '').trim().startsWith('!'))
    .slice()
    .sort((a, b) => b.mtime - a.mtime);
  const templates = [(t: string) => `‘${t}’에 뭐라고 적어 뒀지?`, (t: string) => `${t}, 핵심만 정리해 줘`];
  recent.slice(0, 2).forEach((n, i) => out.push(templates[i % templates.length](n.title)));
  const goodTags = tags.filter((t) => t.tag && !/[/]/.test(t.tag) && !/^categories$/i.test(t.tag)).slice(0, 2);
  for (const t of goodTags) out.push(`#${t.tag} 관련해서 정리한 내용은?`);
  if (out.length < max && recent[2]) out.push(`${recent[2].title}와 관련된 노트는?`);
  return [...new Set(out)].slice(0, max);
}

// ------------------------------------------------------------------- voice

export const VOICE_KEY = 'lemory.voice';

/** The voice 설정 stored (raw or JSON-quoted), if the server still offers it. */
export function readVoice(stored: string | null, voices: string[] | undefined, fallback?: string | null): string | undefined {
  let v = stored ?? '';
  if (v.startsWith('"')) {
    try {
      v = JSON.parse(v) as string;
    } catch {
      /* keep raw */
    }
  }
  const list = voices ?? [];
  const match = (x: string | null | undefined) => (x ? list.find((o) => o.toLowerCase() === x.toLowerCase()) : undefined);
  if (!list.length) return v || fallback || undefined;
  return match(v) ?? match(fallback) ?? undefined;
}

/** Answer markdown → text a voice can read: no citations, links, marks or code. */
export function speechText(md: string): string {
  return stripCitations(md)
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]*)`/g, '$1')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2')
    .replace(/\[\[([^\]]+)\]\]/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, '')
    .replace(/[*_~=]{1,3}/g, '')
    .replace(/\n{2,}/g, '\n')
    .trim();
}

// ------------------------------------------------------------------- saves

export function baseTitle(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.md$/i, '');
}

/** A note title from a question: one line, no trailing punctuation, ≤ 60 chars. */
export function titleFromQuestion(q: string): string {
  const one = q.replace(/\s+/g, ' ').trim().replace(/[?？!.。…]+$/, '').trim();
  return one.length > 60 ? `${one.slice(0, 59).trim()}…` : one || '묻기 답변';
}

/** Body of a 노트로 저장: the answer with wikilinked citations, then the sources used. */
export function noteFromTurn(t: Turn): string {
  const parts: string[] = [];
  parts.push(`> 질문: ${t.question.replace(/\n+/g, ' ')}`);
  if (t.answer.trim()) parts.push(linkifyCitations(t.answer.trim(), t.sources));
  const used = t.cited.length ? t.sources.filter((s) => t.cited.includes(s.n)) : t.sources;
  if (used.length) {
    parts.push(`## 근거\n${used.map((s) => `- [[${s.path.replace(/\.md$/i, '')}|${s.title}]]`).join('\n')}`);
  }
  return parts.join('\n\n');
}

/** Body of a 기억으로 저장: the answer itself, sources as wikilinks. */
export function fragmentFromTurn(t: Turn): string {
  return linkifyCitations(t.answer.trim(), t.sources);
}

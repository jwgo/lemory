/** Pure logic for 오늘: date param, daily-note merge, briefing shaping, task lookup. */
import type {NoteRow, Onboarding, TodayResponse} from '../../api/types';
import {href} from '../../app/router';
import {WEEKDAYS, dayLabel, parseISODate, toISODate, todayISO} from '../../lib/dates';

// ------------------------------------------------------------------ date param

/** A strict YYYY-MM-DD that really exists (2026-02-31 and trailing junk are rejected). */
export function isValidISODate(s: string | null | undefined): s is string {
  if (!s || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const d = parseISODate(s);
  return !!d && toISODate(d) === s;
}

/** `?date=` → the day to show; anything invalid falls back to today. */
export function parseDateParam(raw: string | null | undefined, now: Date = new Date()): string {
  return isValidISODate(raw) ? raw : todayISO(now);
}

/** The value to put in `?date=`: none for today, so the home URL stays clean. */
export function dateParamFor(iso: string, now: Date = new Date()): string | null {
  return iso === todayISO(now) ? null : iso;
}

/** Eyebrow over the date: 오늘/어제/내일, else '3일 전' · '2달 뒤' · '1년 전'. */
export function dayEyebrow(iso: string, now: Date = new Date()): string {
  const label = dayLabel(iso, now);
  if (label) return label;
  const d = parseISODate(iso);
  if (!d) return '';
  const start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const diff = Math.round((d.getTime() - start) / 86400000);
  const n = Math.abs(diff);
  const amount = n < 60 ? `${n}일` : n < 365 ? `${Math.round(n / 30)}달` : `${Math.floor(n / 365)}년`;
  return `${amount} ${diff < 0 ? '전' : '뒤'}`;
}

/** The server says whether an AI write can be undone; older servers only tell the kind (or nothing). */
export function undoable(w: {kind?: string; undo?: string}): boolean {
  return w.undo != null ? w.undo === 'trash' : !w.kind || w.kind === 'memory';
}

/** Path of a daily note when /api/today is unreachable (mirrors the old server default). */
export function fallbackDailyPath(folder: string | null | undefined, iso: string): string {
  const f = (folder ?? '일지').replace(/^\/+|\/+$/g, '');
  return f ? `${f}/${iso}.md` : `${iso}.md`;
}

/**
 * `strftime` for the locale-free codes a daily-note name can safely use
 * (%Y %y %m %d %j %%). Anything else (weekday/month names, %-d, times…) → null:
 * the caller waits for the server instead of guessing.
 */
export function strftimeDate(fmt: string, iso: string): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return null;
  const [y, mo, d] = [Number(m[1]), Number(m[2]), Number(m[3])];
  const jan1 = Date.UTC(y, 0, 1);
  const doy = Math.round((Date.UTC(y, mo - 1, d) - jan1) / 86_400_000) + 1;
  let ok = true;
  const out = fmt.replace(/%(.)?/g, (_all, c: string | undefined) => {
    switch (c) {
      case 'Y': return m[1];
      case 'y': return m[1].slice(2);
      case 'm': return m[2];
      case 'd': return m[3];
      case 'j': return String(doy).padStart(3, '0');
      case '%': return '%';
      default: ok = false; return '';
    }
  });
  return ok && out.trim() ? out : null;
}

/**
 * Where the daily note for `iso` lives, from /api/system's folder config.
 * Newer servers send `daily_format` (and today's resolved path): use those
 * and never guess; an unknown format → null (wait for /api/today).
 * Older servers (no `daily_format`) keep the `<folder>/<YYYY-MM-DD>.md` default.
 */
export function dailyPathFromConfig(
  folders: {daily?: string | null; daily_format?: string; daily_today?: string | null} | null | undefined,
  iso: string,
  todayIso: string,
): string | null {
  if (!folders) return null;
  if (iso === todayIso && folders.daily_today) return folders.daily_today;
  if (folders.daily_format == null) return fallbackDailyPath(folders.daily, iso);
  const name = strftimeDate(folders.daily_format, iso);
  if (!name) return null;
  const f = (folders.daily ?? '').replace(/^\/+|\/+$/g, '');
  return `${f ? `${f}/` : ''}${name}.md`;
}

// ------------------------------------------------------------------ merge

const MEMO_HEAD = /^##[ \t]+메모[ \t]*$/;
const ANY_HEAD = /^#{1,6}[ \t]/;

/**
 * The daily note was just created from the server template while the user was
 * typing into an empty editor. Put what they typed at the end of the
 * `## 메모` section (before the next heading), verbatim; without that heading,
 * append it. A typed full note (own frontmatter) wins over the template.
 */
export function mergeDaily(created: string, typed: string): string {
  const t = typed.replace(/\r\n/g, '\n');
  if (!t.trim()) return created;
  if (!created.trim()) return t;
  if (/^---[ \t]*\n/.test(t)) return t;
  const body = t.replace(/^\n+/, '').replace(/\s+$/, '');
  const lines = created.replace(/\r\n/g, '\n').split('\n');
  const head = lines.findIndex((l) => MEMO_HEAD.test(l));
  if (head === -1) {
    const base = created.replace(/\s+$/, '');
    return `${base}\n\n${body}\n`;
  }
  let next = lines.length;
  for (let i = head + 1; i < lines.length; i++) {
    if (ANY_HEAD.test(lines[i])) {
      next = i;
      break;
    }
  }
  // keep whatever the section already holds byte-for-byte, minus trailing blanks
  const section = lines.slice(head + 1, next);
  while (section.length && !section[section.length - 1].trim()) section.pop();
  const before = lines.slice(0, head + 1).join('\n');
  const merged = section.length ? `\n${section.join('\n')}\n${body}` : `\n\n${body}`;
  if (next === lines.length) return `${before}${merged}\n`;
  const after = lines.slice(next).join('\n');
  return `${before}${merged}\n\n${after}`;
}

/** The server's daily template, for servers without POST /api/today/open. */
export function dailyTemplate(iso: string): string {
  const d = parseISODate(iso);
  const wd = d ? ` (${WEEKDAYS[d.getDay()]})` : '';
  return `---\ndate: ${iso}\ntags: [일지]\n---\n\n# ${iso}${wd}\n\n## 오늘 할 일\n\n- [ ] \n\n## 메모\n\n\n## 회고\n\n`;
}

/**
 * Where the caret belongs after the typed text was merged into the created
 * note: the same spot inside the typed text, now at its new offset. null when
 * the typed text is not found verbatim (then leave the caret alone).
 */
export function mapCaret(merged: string, typed: string, head: number): number | null {
  const core = typed.trim();
  if (!core) return null;
  const at = merged.indexOf(core);
  if (at < 0) return null;
  const lead = typed.length - typed.trimStart().length;
  const off = Math.max(0, Math.min(head - lead, core.length));
  return Math.min(at + off, merged.length);
}

// ------------------------------------------------------------------ tasks

const TASK_LINE = /^\s*[-*+]\s+\[( |x|X)\]\s(.*)$/;
const FENCE = /^\s*(```|~~~)/;

/**
 * Index (as `toggleTask` counts it) of the one task whose text equals `text`
 * and whose state is `checked`. -1 when there is none or more than one, so a
 * checkbox never toggles the wrong line.
 */
export function findTaskIndex(src: string, text: string, checked = false): number {
  const want = text.trim();
  if (!want) return -1;
  let fence = false;
  let k = 0;
  let hit = -1;
  let hits = 0;
  for (const line of src.split('\n')) {
    if (FENCE.test(line)) fence = !fence;
    if (fence) continue;
    const m = TASK_LINE.exec(line);
    if (!m) continue;
    const isChecked = m[1] !== ' ';
    // the server reports at most 200 chars of a task
    if (isChecked === checked && m[2].trim().slice(0, 200) === want) {
      hit = k;
      hits++;
    }
    k++;
  }
  return hits === 1 ? hit : -1;
}

// ------------------------------------------------------------------ briefing

/** Strip Obsidian syntax a one-line snippet should not show. */
export function cleanSnippet(s: string | null | undefined): string {
  if (!s) return '';
  return s
    .replace(/!?\[\[([^\]|]+)\|([^\]]+)\]\]/g, '$2')
    .replace(/!?\[\[([^\]]+)\]\]/g, (_m, t: string) => t.split('#')[0].split('/').pop() ?? t)
    .replace(/==([^=]+)==/g, '$1')
    .replace(/[]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

export type Counts = TodayResponse['briefing']['counts'];

export interface CountLink {
  key: keyof Counts;
  label: string;
  n: number;
  href: string;
}

/** The quiet "할 일 거리" links: only the non-zero ones, in a fixed order. */
export function countLinks(c: Partial<Counts> | null | undefined): CountLink[] {
  if (!c) return [];
  const rows: CountLink[] = [
    {key: 'inbox', label: '받은함', n: c.inbox ?? 0, href: href('inbox')},
    {key: 'review_due', label: '복습', n: c.review_due ?? 0, href: href('review', '', {tab: 'recall'})},
    {key: 'pending', label: '승인 대기', n: c.pending ?? 0, href: href('review', '', {tab: 'approvals'})},
    {key: 'conflicts', label: '충돌', n: c.conflicts ?? 0, href: href('review', '', {tab: 'conflicts'})},
  ];
  return rows.filter((r) => r.n > 0);
}

/** '2026-12-03' → '12월 3일'; adds the year when it differs from `now`. */
export function shortDate(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return '';
  const d = parseISODate(iso);
  if (!d) return iso;
  const md = `${d.getMonth() + 1}월 ${d.getDate()}일`;
  return d.getFullYear() === now.getFullYear() ? md : `${d.getFullYear()}년 ${md}`;
}

export const LOOP_KIND: Record<string, string> = {task: '할 일', error: '열린 오류', case: '진행 중인 일'};

/** Most recently modified notes, the open daily note excluded. */
export function recentNotes(notes: readonly NoteRow[] | null | undefined, k = 5, exclude?: string | null): NoteRow[] {
  if (!Array.isArray(notes)) return [];
  return notes
    .filter((n) => n.path !== exclude)
    .slice()
    .sort((a, b) => b.mtime - a.mtime || a.path.localeCompare(b.path))
    .slice(0, k);
}

/** Notes that search and questions surfaced most (legacy "자주 참조되는 노트"). */
export function hotNotes(notes: readonly NoteRow[] | null | undefined, k = 5): NoteRow[] {
  if (!Array.isArray(notes)) return [];
  return notes
    .filter((n) => n.hits > 0)
    .slice()
    .sort((a, b) => b.hits - a.hits || b.last_hit - a.last_hit)
    .slice(0, k);
}

/**
 * First run: the server says the vault is empty, or the index holds no notes.
 * A positive note count wins over a stale `vault_empty` (cached system info).
 */
export function isVaultEmpty(onb: Onboarding | null | undefined, documents: number | null | undefined): boolean {
  if (typeof documents === 'number' && documents > 0) return false;
  if (onb?.vault_empty) return true;
  return typeof documents === 'number' && documents === 0 && onb?.indexed_once !== false;
}

/** Whether the briefing has anything worth a rail. */
export function briefingIsEmpty(b: TodayResponse['briefing'] | null | undefined): boolean {
  if (!b) return true;
  return (
    !b.open_loops?.length &&
    !b.on_this_day?.length &&
    !b.resurfaced?.length &&
    !b.recent_ai_writes?.length &&
    countLinks(b.counts).length === 0
  );
}

/** '120일 동안 안 열어 봤어요' style hint for resurfaced notes. */
export function lastSeenLabel(days: number | null | undefined): string {
  if (typeof days !== 'number' || !Number.isFinite(days) || days <= 0) return '';
  if (days < 30) return `${Math.round(days)}일 만이에요`;
  if (days < 365) return `${Math.round(days / 30)}달 만이에요`;
  return `${Math.floor(days / 365)}년 만이에요`;
}

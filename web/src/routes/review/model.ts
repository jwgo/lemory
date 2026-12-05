/** Pure model for the review screen: data assembly, tabs, session-local dismissals. */
import type {Conflict, Drift, LinkSuggestion, PendingNote, RecallCard, ReviewResponse} from '../../api/types';

export type Section<T> = {ok: true; data: T} | {ok: false; error: unknown};

export interface ReviewData {
  /** 'review' = GET /api/review; 'legacy' = assembled from the older endpoints. */
  source: 'review' | 'legacy';
  approvals: Section<PendingNote[]>;
  conflicts: Section<Conflict[]>;
  drift: Section<Drift>;
  recall: Section<RecallCard[]>;
  counts: {approvals: number | null; conflicts: number | null; broken_links: number | null; recall: number | null};
}

export const TABS = ['recall', 'approvals', 'conflicts', 'links'] as const;
export type ReviewTab = (typeof TABS)[number];

export function isTab(v: string | null | undefined): v is ReviewTab {
  return !!v && (TABS as readonly string[]).includes(v);
}

const EMPTY_DRIFT: Drift = {broken_wikilinks: [], missing_file_links: [], unresolved_duplicates: [], notes_scanned: 0};

export function normalizeDrift(d: Partial<Drift> | null | undefined): Drift {
  return {
    broken_wikilinks: Array.isArray(d?.broken_wikilinks) ? d.broken_wikilinks : [],
    missing_file_links: Array.isArray(d?.missing_file_links) ? d.missing_file_links : [],
    unresolved_duplicates: Array.isArray(d?.unresolved_duplicates) ? d.unresolved_duplicates : [],
    notes_scanned: typeof d?.notes_scanned === 'number' ? d.notes_scanned : 0,
  };
}

export function brokenCount(d: Drift): number {
  return d.broken_wikilinks.length + d.missing_file_links.length;
}

export function driftTotal(d: Drift): number {
  return d.broken_wikilinks.length + d.missing_file_links.length + d.unresolved_duplicates.length;
}

const arr = <T,>(v: unknown): T[] => (Array.isArray(v) ? (v as T[]) : []);

export function fromReview(r: Partial<ReviewResponse>): ReviewData {
  const approvals = arr<PendingNote>(r.approvals);
  const conflicts = arr<Conflict>(r.conflicts);
  const drift = normalizeDrift(r.drift ?? EMPTY_DRIFT);
  const recall = arr<RecallCard>(r.recall);
  const c = r.counts;
  return {
    source: 'review',
    approvals: {ok: true, data: approvals},
    conflicts: {ok: true, data: conflicts},
    drift: {ok: true, data: drift},
    recall: {ok: true, data: recall},
    counts: {
      approvals: c?.approvals ?? approvals.length,
      conflicts: c?.conflicts ?? conflicts.length,
      broken_links: c?.broken_links ?? brokenCount(drift),
      recall: Math.max(c?.recall ?? 0, recall.length),
    },
  };
}

function settle<T>(r: PromiseSettledResult<T>, fix: (v: T) => T = (v) => v): Section<T> {
  return r.status === 'fulfilled' ? {ok: true, data: fix(r.value)} : {ok: false, error: r.reason};
}

/** The screen without /api/review: approvals, conflicts and drift still work; recall cannot. */
export function fromLegacy(
  [pending, conflicts, drift]: [PromiseSettledResult<PendingNote[]>, PromiseSettledResult<Conflict[]>, PromiseSettledResult<Drift>],
  recallError: unknown,
): ReviewData {
  const a = settle(pending, (v) => arr<PendingNote>(v));
  const c = settle(conflicts, (v) => arr<Conflict>(v));
  const d = settle(drift, (v) => normalizeDrift(v));
  return {
    source: 'legacy',
    approvals: a,
    conflicts: c,
    drift: d,
    recall: {ok: false, error: recallError},
    counts: {
      approvals: a.ok ? a.data.length : null,
      conflicts: c.ok ? c.data.length : null,
      broken_links: d.ok ? brokenCount(d.data) : null,
      recall: null,
    },
  };
}

/** The tab to open when the URL names none: due cards first, then whatever needs attention. */
export function defaultTab(d: ReviewData, linkCount = 0): ReviewTab {
  if ((d.counts.recall ?? 0) > 0) return 'recall';
  if ((d.counts.approvals ?? 0) > 0) return 'approvals';
  if ((d.counts.conflicts ?? 0) > 0) return 'conflicts';
  if ((d.drift.ok && driftTotal(d.drift.data) > 0) || linkCount > 0) return 'links';
  return 'recall';
}

/** Header line: "되새길 카드 7 · 승인 2 · 충돌 1 · 끊긴 링크 3". Unknown counts are left out. */
export function summaryLine(c: ReviewData['counts']): string {
  const parts: string[] = [];
  if (c.recall !== null) parts.push(`되새길 카드 ${c.recall}`);
  if (c.approvals !== null) parts.push(`승인 ${c.approvals}`);
  if (c.conflicts !== null) parts.push(`충돌 ${c.conflicts}`);
  if (c.broken_links !== null) parts.push(`끊긴 링크 ${c.broken_links}`);
  if (parts.length && [c.recall, c.approvals, c.conflicts, c.broken_links].every((n) => !n)) return '오늘은 정리할 게 없어요 · 노트들이 잘 지내고 있어요';
  return parts.join(' · ');
}

// ------------------------------------------------------- dismissals (this session only)

export function conflictKey(c: Conflict): string {
  const side = (s: Conflict['a']) => `${s?.path ?? ''}\u0001${s?.text ?? ''}`;
  const [x, y] = [side(c.a), side(c.b)].sort();
  return `${c.kind}\u0002${x}\u0002${y}`;
}

export function suggestionKey(s: Pick<LinkSuggestion, 'from_path' | 'to_path'>): string {
  return `${s.from_path}\u0002${s.to_path}`;
}

export function readDismissed(storageKey: string): Set<string> {
  try {
    const raw = sessionStorage.getItem(storageKey);
    const v: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []);
  } catch {
    return new Set();
  }
}

export function writeDismissed(storageKey: string, keys: Set<string>): void {
  try {
    sessionStorage.setItem(storageKey, JSON.stringify([...keys]));
  } catch {
    /* private mode or full storage: dismissals just won't survive a reload */
  }
}

// ------------------------------------------------------- labels

export const KIND_LABEL: Record<string, string> = {number: '숫자 불일치', negation: '부정 충돌', duplicate: '중복 후보'};

export const TYPE_LABEL: Record<string, string> = {
  fact: '사실', decision: '결정', procedure: '절차', preference: '선호', belief: '믿음',
  error: '오류', relation: '관계', episode: '에피소드',
};

/** The bare file name of a trash destination (`.trash/x 2.md` → `x 2.md`), as /api/trash/restore wants it. */
export function trashName(movedTo: string): string {
  return movedTo.split(/[\\/]/).pop() ?? movedTo;
}

/** The note's file name without folders or `.md`. */
export function fileTitle(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.md$/i, '');
}

/** Korean copy for server refusals that arrive in English. */
export function rejectMessage(e: unknown): string | null {
  const msg = e instanceof Error ? e.message : String(e ?? '');
  if (/refusing: not a Lemory-generated note/i.test(msg)) return 'Lemory가 만든 기록이 아니라서 여기서는 지울 수 없어요';
  if (/not pending|refusing/i.test(msg)) return '승인 대기 중인 기록이 아니에요';
  return null;
}

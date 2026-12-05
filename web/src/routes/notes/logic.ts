/**
 * Pure logic of the 노트 screen: folder tree, list filter/sort, saved views
 * (legacy `lemory.views` shape), wikilink resolver, small text stats.
 */
import type {NoteRow} from '../../api/types';
import {hangulMatch} from '../../lib/hangul';

// ---------------------------------------------------------------- tree

export interface FolderNode {
  name: string;
  /** Full folder path ('' for the vault root). */
  full: string;
  /** Notes anywhere under this folder. */
  count: number;
  folders: FolderNode[];
  /** Notes directly in this folder, sorted by title. */
  notes: NoteRow[];
}

export function folderOf(path: string): string {
  const i = path.lastIndexOf('/');
  return i === -1 ? '' : path.slice(0, i);
}

const byName = (a: string, b: string) => a.localeCompare(b, 'ko');

export function buildTree(notes: readonly NoteRow[]): FolderNode {
  const root: FolderNode = {name: '', full: '', count: 0, folders: [], notes: []};
  const index = new Map<string, FolderNode>([['', root]]);
  for (const n of notes) {
    root.count++;
    const parts = n.path.split('/').slice(0, -1);
    let cur = root;
    let acc = '';
    for (const p of parts) {
      acc = acc ? `${acc}/${p}` : p;
      let next = index.get(acc);
      if (!next) {
        next = {name: p, full: acc, count: 0, folders: [], notes: []};
        index.set(acc, next);
        cur.folders.push(next);
      }
      next.count++;
      cur = next;
    }
    cur.notes.push(n);
  }
  const sort = (f: FolderNode) => {
    f.folders.sort((a, b) => byName(a.name, b.name));
    f.notes.sort((a, b) => byName(a.title, b.title));
    f.folders.forEach(sort);
  };
  sort(root);
  return root;
}

/** Every folder path (ancestors included), sorted, for pickers. */
export function allFolders(notes: readonly NoteRow[]): string[] {
  const set = new Set<string>();
  for (const n of notes) {
    const parts = n.path.split('/').slice(0, -1);
    for (let i = 1; i <= parts.length; i++) set.add(parts.slice(0, i).join('/'));
  }
  return [...set].sort(byName);
}

/** 'a/b/c' → ['a', 'a/b', 'a/b/c'] (to expand a branch). */
export function ancestors(folder: string): string[] {
  if (!folder) return [];
  const parts = folder.split('/');
  return parts.map((_, i) => parts.slice(0, i + 1).join('/'));
}

// ---------------------------------------------------------------- filter & sort

export const SORTS = ['mtime', 'title', 'links', 'chunks', 'hits'] as const;
export type SortKey = (typeof SORTS)[number];
export const SORT_LABEL: Record<SortKey, string> = {
  mtime: '최근 수정',
  title: '이름',
  links: '연결 많은 순',
  chunks: '분량',
  hits: '많이 찾은 순',
};

export function isSortKey(v: unknown): v is SortKey {
  return typeof v === 'string' && (SORTS as readonly string[]).includes(v);
}

export interface ListFilter {
  folder: string;
  tag: string | null;
  q: string;
}

/** Title or path matches the query (chosung-aware, spacing-insensitive). */
export function matchesQuery(n: Pick<NoteRow, 'title' | 'path'>, q: string): boolean {
  const query = q.trim();
  if (!query) return true;
  return hangulMatch(n.title, query) !== null || hangulMatch(n.path.replace(/\.md$/i, ''), query) !== null;
}

/** Legacy semantics: a tag wins over a folder; the query matches title or path. */
export function filterNotes(notes: readonly NoteRow[], f: ListFilter): NoteRow[] {
  let rows: readonly NoteRow[] = notes;
  if (f.tag) {
    const tag = f.tag;
    rows = rows.filter((n) => n.tags.includes(tag));
  } else if (f.folder) {
    const pre = f.folder + '/';
    rows = rows.filter((n) => n.path.startsWith(pre));
  }
  if (f.q.trim()) rows = rows.filter((n) => matchesQuery(n, f.q));
  return [...rows];
}

const SORTERS: Record<SortKey, (a: NoteRow, b: NoteRow) => number> = {
  mtime: (a, b) => b.mtime - a.mtime,
  title: (a, b) => byName(a.title, b.title),
  links: (a, b) => b.links_in + b.links_out - (a.links_in + a.links_out),
  chunks: (a, b) => b.chunks - a.chunks,
  hits: (a, b) => (b.hits || 0) - (a.hits || 0),
};

export function sortNotes(rows: readonly NoteRow[], key: SortKey): NoteRow[] {
  const s = SORTERS[key] ?? SORTERS.mtime;
  return [...rows].sort((a, b) => s(a, b) || byName(a.path, b.path));
}

/** Landing: most referenced by search/ask (hits), else most backlinked. */
export function hotNotes(notes: readonly NoteRow[], k = 6): {rows: NoteRow[]; by: 'hits' | 'links'} {
  const hot = notes.filter((n) => n.hits > 0).sort((a, b) => b.hits - a.hits || b.last_hit - a.last_hit);
  if (hot.length) return {rows: hot.slice(0, k), by: 'hits'};
  const linked = notes.filter((n) => n.links_in > 0).sort((a, b) => b.links_in - a.links_in || b.mtime - a.mtime);
  return {rows: linked.slice(0, k), by: 'links'};
}

// ---------------------------------------------------------------- saved views

/** Same shape the legacy console stored under localStorage `lemory.views`. */
export interface SavedView {
  name: string;
  folder: string;
  tag: string | null;
  filter: string;
  sort: SortKey;
}

export const VIEWS_KEY = 'lemory.views';

export function parseViews(raw: unknown): SavedView[] {
  if (!Array.isArray(raw)) return [];
  const out: SavedView[] = [];
  for (const v of raw) {
    if (!v || typeof v !== 'object') continue;
    const o = v as Record<string, unknown>;
    if (typeof o.name !== 'string' || !o.name.trim()) continue;
    out.push({
      name: o.name,
      folder: typeof o.folder === 'string' ? o.folder : '',
      tag: typeof o.tag === 'string' && o.tag ? o.tag : null,
      filter: typeof o.filter === 'string' ? o.filter : '',
      sort: isSortKey(o.sort) ? o.sort : 'mtime',
    });
  }
  return out;
}

export function defaultViewName(f: ListFilter): string {
  if (f.tag) return `#${f.tag}`;
  if (f.folder) return f.folder.split('/').pop() || f.folder;
  if (f.q.trim()) return `‘${f.q.trim()}’ 찾기`;
  return '모든 노트';
}

export function sameView(v: SavedView, f: ListFilter, sort: SortKey): boolean {
  return (v.tag ?? null) === (f.tag ?? null) && (v.tag ? true : v.folder === f.folder) && v.filter === f.q && v.sort === sort;
}

// ---------------------------------------------------------------- wikilinks

export interface TitleRef {
  title: string;
  path: string;
}

/**
 * Fast wikilink resolver with Obsidian's precedence (same as
 * `resolveWikilink`): exact path, then basename / title / path suffix, the
 * shortest path winning among those.
 */
export function buildResolver(titles: readonly TitleRef[]): (target: string) => string | null {
  const byPath = new Map<string, string>();
  const byName = new Map<string, string>();
  const better = (cur: string | undefined, next: string) => (cur === undefined || next.length < cur.length ? next : cur);
  for (const t of titles) {
    const noExt = t.path.replace(/\.md$/i, '').toLowerCase();
    if (!byPath.has(noExt)) byPath.set(noExt, t.path);
    const keys = new Set<string>([t.title.toLowerCase(), (noExt.split('/').pop() ?? noExt)]);
    // every path suffix ('b/c' of 'a/b/c') resolves too
    const segs = noExt.split('/');
    for (let i = 1; i < segs.length; i++) keys.add(segs.slice(i).join('/'));
    for (const k of keys) byName.set(k, better(byName.get(k), t.path));
  }
  return (target: string) => {
    const t = target.trim().replace(/\.md$/i, '').toLowerCase();
    if (!t) return null;
    return byPath.get(t) ?? byName.get(t) ?? null;
  };
}

// ---------------------------------------------------------------- text stats

export function textStats(body: string): {chars: number; words: number} {
  const plain = body.replace(/```[\s\S]*?```/g, ' ');
  const chars = [...plain.replace(/\s+/g, '')].length;
  const words = plain.split(/\s+/).filter((w) => /[\p{L}\p{N}]/u.test(w)).length;
  return {chars, words};
}

/** Headings are stored as "Note Title > Section"; drop the repeated title. */
export function subHeading(title: string, heading: string | null | undefined): string {
  if (!heading || heading === title) return '';
  return heading.startsWith(title + ' > ') ? heading.slice(title.length + 3) : heading;
}

/** A filename the vault accepts: no path-hostile or link-hostile characters. */
export function cleanName(s: string): string {
  return s.replace(/[\\/:*?"<>|#^[\]]/g, ' ').replace(/\s+/g, ' ').trim();
}

/** Destination path (without .md) for moving `src` into `folder`. */
export function moveTarget(src: string, folder: string): string {
  const base = (src.split('/').pop() ?? src).replace(/\.md$/i, '');
  return folder ? `${folder}/${base}` : base;
}

/** Trash entry name from the delete response (`.trash/x 2.md` → `x 2.md`). */
export function trashName(movedTo: string): string {
  return movedTo.split('/').pop() ?? movedTo;
}

/** Clamp a pane width into its allowed range. */
export function clampWidth(v: unknown, [def, min, max]: readonly [number, number, number]): number {
  const n = typeof v === 'number' && Number.isFinite(v) ? v : def;
  return Math.min(max, Math.max(min, Math.round(n)));
}

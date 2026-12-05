/**
 * Obsidian-flavoured Markdown helpers, pure and tested. The reader renders
 * prose with Astryx Markdown; these functions cut the source into the parts
 * Markdown does not know (frontmatter, callouts) and describe the inline
 * syntax (wikilinks, #tags, ==highlight==) for its inline plugins.
 */

export type FmValue = string | string[];
export interface Frontmatter {
  /** Parsed properties in source order, or null when there is no frontmatter. */
  props: Array<[string, FmValue]> | null;
  /** The raw YAML between the fences (without them). */
  raw: string | null;
  /** True when every line was understood (safe to edit property by property). */
  simple: boolean;
  /** Markdown after the closing fence. */
  body: string;
  /** Number of source lines the frontmatter block occupies (fences included). */
  lines: number;
}

const FENCE = /^---[ \t]*$/;
const KEY_RE = /^([A-Za-z0-9_ㄱ-ㆎ가-힣.\-]+):[ \t]*(.*)$/;

function unquote(v: string): string {
  const t = v.trim();
  if ((t.startsWith('"') && t.endsWith('"') && t.length >= 2)) {
    try {
      return JSON.parse(t) as string;
    } catch {
      return t.slice(1, -1);
    }
  }
  if (t.startsWith("'") && t.endsWith("'") && t.length >= 2) return t.slice(1, -1).replace(/''/g, "'");
  return t;
}

function parseInlineList(v: string): string[] {
  const inner = v.trim().slice(1, -1);
  if (!inner.trim()) return [];
  return inner.split(',').map((s) => unquote(s)).filter((s) => s.length > 0);
}

export function splitFrontmatter(src: string): Frontmatter {
  const text = src.replace(/^﻿/, '');
  const lines = text.split(/\r?\n/);
  if (!lines.length || !FENCE.test(lines[0])) return {props: null, raw: null, simple: true, body: text, lines: 0};
  let end = -1;
  for (let i = 1; i < lines.length; i++) {
    if (FENCE.test(lines[i]) || /^\.\.\.[ \t]*$/.test(lines[i])) {
      end = i;
      break;
    }
  }
  if (end === -1) return {props: null, raw: null, simple: true, body: text, lines: 0};
  const rawLines = lines.slice(1, end);
  const props: Array<[string, FmValue]> = [];
  let simple = true;
  for (let i = 0; i < rawLines.length; i++) {
    const line = rawLines[i];
    if (!line.trim() || line.trim().startsWith('#')) continue;
    const m = KEY_RE.exec(line);
    if (!m) {
      simple = false;
      continue;
    }
    const key = m[1];
    const val = m[2];
    if (val.trim() === '') {
      // a block list follows: "  - a"
      const items: string[] = [];
      while (i + 1 < rawLines.length && /^\s+-\s*/.test(rawLines[i + 1])) {
        items.push(unquote(rawLines[i + 1].replace(/^\s+-\s*/, '')));
        i++;
      }
      if (items.length) props.push([key, items]);
      else props.push([key, '']);
      continue;
    }
    if (val.trim().startsWith('[') && val.trim().endsWith(']')) props.push([key, parseInlineList(val)]);
    else if (/^[|>]/.test(val.trim())) {
      simple = false;
      props.push([key, val.trim()]);
    } else props.push([key, unquote(val)]);
  }
  return {
    props,
    raw: rawLines.join('\n'),
    simple,
    body: lines.slice(end + 1).join('\n'),
    lines: end + 1,
  };
}

function quoteIfNeeded(v: string): string {
  return /[:#[\]{}"',]|^\s|\s$|^[-?!*&|>%@`]/.test(v) || v === '' ? JSON.stringify(v) : v;
}

/** Serialise properties back to a frontmatter block (inline lists). */
export function serializeFrontmatter(props: Array<[string, FmValue]>): string {
  if (!props.length) return '';
  const body = props
    .map(([k, v]) => (Array.isArray(v) ? `${k}: [${v.map(quoteIfNeeded).join(', ')}]` : `${k}: ${quoteIfNeeded(v)}`))
    .join('\n');
  return `---\n${body}\n---\n`;
}

/** Replace (or add/remove) the frontmatter of a note, keeping the body byte-exact. */
export function replaceFrontmatter(src: string, props: Array<[string, FmValue]>): string {
  const fm = splitFrontmatter(src);
  const body = fm.props ? fm.body : src;
  const head = serializeFrontmatter(props);
  if (!head) return body.replace(/^\n+/, '');
  return head + (body.startsWith('\n') ? body.slice(1) : body);
}

// ---------------------------------------------------------------- wikilinks

export interface Wikilink {
  target: string;
  heading: string | null;
  alias: string | null;
  embed: boolean;
}

export const WIKILINK_RE = /(!?)\[\[([^[\]\n]+?)\]\]/g;

export function parseWikilink(inner: string, embed = false): Wikilink {
  let rest = inner;
  let alias: string | null = null;
  const bar = rest.indexOf('|');
  if (bar !== -1) {
    alias = rest.slice(bar + 1).trim() || null;
    rest = rest.slice(0, bar);
  }
  let heading: string | null = null;
  const hash = rest.indexOf('#');
  if (hash !== -1) {
    heading = rest.slice(hash + 1).replace(/^\^/, '').trim() || null;
    rest = rest.slice(0, hash);
  }
  return {target: rest.trim(), heading, alias, embed};
}

/** The text a wikilink shows: alias, else "target › heading", else target. */
export function wikilinkLabel(w: Wikilink): string {
  if (w.alias) return w.alias;
  const base = w.target.split('/').pop()?.replace(/\.md$/i, '') ?? w.target;
  if (w.heading) return base ? `${base} › ${w.heading}` : w.heading;
  return base;
}

/** Every wikilink target in a source (for tests and the editor's link check). */
export function findWikilinks(src: string): Wikilink[] {
  const out: Wikilink[] = [];
  for (const m of src.matchAll(WIKILINK_RE)) out.push(parseWikilink(m[2], m[1] === '!'));
  return out;
}

export interface TitleLike {
  path: string;
  title: string;
}

/**
 * Resolve a wikilink target the way Obsidian does: exact path, then
 * basename, then title (case-insensitive), shortest path wins.
 */
export function resolveWikilink<T extends TitleLike>(target: string, notes: readonly T[]): T | null {
  const t = target.trim().replace(/\.md$/i, '').toLowerCase();
  if (!t) return null;
  const byPath = notes.find((n) => n.path.replace(/\.md$/i, '').toLowerCase() === t);
  if (byPath) return byPath;
  const cands = notes.filter((n) => {
    const base = (n.path.split('/').pop() ?? '').replace(/\.md$/i, '').toLowerCase();
    return base === t || n.title.toLowerCase() === t || n.path.replace(/\.md$/i, '').toLowerCase().endsWith('/' + t);
  });
  if (!cands.length) return null;
  return cands.sort((a, b) => a.path.length - b.path.length)[0];
}

// --------------------------------------------------------------- tags, ==mark==

/** `#태그`, `#a/b`; not inside words, not purely numeric (#1 is not a tag). */
export const TAG_RE = /(^|[\s(（[])#([\p{L}\p{N}_][\p{L}\p{N}_/\-]*)/gu;
export const MARK_RE = /==([^=\n](?:[^\n]*?[^=\n])?)==/g;

export function findTags(text: string): string[] {
  const out: string[] = [];
  for (const m of text.matchAll(TAG_RE)) if (!/^\d+$/.test(m[2])) out.push(m[2]);
  return out;
}

// ---------------------------------------------------------------- callouts

/** `line`: 0-based line of the block's first text line in the body (callout: its first body line). */
export type Block =
  | {kind: 'md'; text: string; line: number}
  | {kind: 'callout'; type: string; title: string | null; fold: '+' | '-' | null; body: string; line: number};

const CALLOUT_HEAD = /^>\s*\[!([A-Za-z0-9_-]+)\]([+-])?[ \t]*(.*)$/;

/**
 * Cut a Markdown body into prose blocks and Obsidian callouts
 * (`> [!note] 제목` followed by `>` lines). Fenced code is never split.
 */
export function splitBlocks(body: string): Block[] {
  const lines = body.split('\n');
  const out: Block[] = [];
  let md: string[] = [];
  let mdStart = 0;
  let fence: string | null = null;
  const push = (line: string, i: number) => {
    if (!md.length) mdStart = i;
    md.push(line);
  };
  const flush = () => {
    if (md.length) {
      const text = md.join('\n');
      if (text.trim()) out.push({kind: 'md', text, line: mdStart});
    }
    md = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const f = /^\s*(```+|~~~+)/.exec(line);
    if (f) {
      if (fence === null) fence = f[1][0];
      else if (f[1][0] === fence) fence = null;
      push(line, i);
      continue;
    }
    if (fence === null) {
      const c = CALLOUT_HEAD.exec(line);
      if (c) {
        flush();
        const bodyStart = i + 1;
        const bodyLines: string[] = [];
        while (i + 1 < lines.length && /^>/.test(lines[i + 1])) {
          bodyLines.push(lines[i + 1].replace(/^>\s?/, ''));
          i++;
        }
        out.push({
          kind: 'callout',
          type: c[1].toLowerCase(),
          fold: (c[2] as '+' | '-' | undefined) ?? null,
          title: c[3].trim() || null,
          body: bodyLines.join('\n'),
          line: bodyStart,
        });
        continue;
      }
    }
    push(line, i);
  }
  flush();
  return out;
}

/** Callout type → Korean default title and tone. */
export const CALLOUT_META: Record<string, {title: string; tone: 'info' | 'success' | 'warning' | 'error' | 'neutral' | 'accent'}> = {
  note: {title: '메모', tone: 'info'},
  info: {title: '정보', tone: 'info'},
  abstract: {title: '요약', tone: 'neutral'},
  summary: {title: '요약', tone: 'neutral'},
  tldr: {title: '요약', tone: 'neutral'},
  todo: {title: '할 일', tone: 'info'},
  tip: {title: '팁', tone: 'success'},
  hint: {title: '힌트', tone: 'success'},
  important: {title: '중요', tone: 'accent'},
  success: {title: '완료', tone: 'success'},
  check: {title: '확인', tone: 'success'},
  done: {title: '완료', tone: 'success'},
  question: {title: '질문', tone: 'accent'},
  help: {title: '도움말', tone: 'accent'},
  faq: {title: '자주 묻는 질문', tone: 'accent'},
  warning: {title: '주의', tone: 'warning'},
  caution: {title: '주의', tone: 'warning'},
  attention: {title: '주의', tone: 'warning'},
  failure: {title: '실패', tone: 'error'},
  fail: {title: '실패', tone: 'error'},
  missing: {title: '누락', tone: 'error'},
  danger: {title: '위험', tone: 'error'},
  error: {title: '오류', tone: 'error'},
  bug: {title: '버그', tone: 'error'},
  example: {title: '예시', tone: 'neutral'},
  quote: {title: '인용', tone: 'neutral'},
  cite: {title: '인용', tone: 'neutral'},
};

/** Count `- [ ]` / `- [x]` tasks in a source (outside code fences). */
export function taskStats(src: string): {open: number; done: number} {
  let open = 0;
  let done = 0;
  let fence = false;
  for (const line of src.split('\n')) {
    if (/^\s*(```|~~~)/.test(line)) fence = !fence;
    if (fence) continue;
    const m = /^\s*[-*+]\s+\[( |x|X)\]\s/.exec(line);
    if (m) (m[1] === ' ' ? open++ : done++);
  }
  return {open, done};
}

/** Toggle the n-th task checkbox (0-based, outside fences). Returns the new source. */
const TASK_LINE = /^((?:[ \t]*>)*[ \t]*(?:[-*+]|\d+[.)])[ \t]+\[)( |x|X)(\])/;

/**
 * Toggle the task on 0-based line `line` (lines split on \n; a CR stays put).
 * Returns null when that line is not a task item, so a stale click never edits
 * the wrong text.
 */
export function toggleTaskLine(src: string, line: number): string | null {
  const lines = src.split('\n');
  const m = line >= 0 && line < lines.length ? TASK_LINE.exec(lines[line]) : null;
  if (!m) return null;
  lines[line] = m[1] + (m[2] === ' ' ? 'x' : ' ') + m[3] + lines[line].slice(m[0].length);
  return lines.join('\n');
}

export function toggleTask(src: string, n: number): string {
  const lines = src.split('\n');
  let fence = false;
  let k = 0;
  for (let i = 0; i < lines.length; i++) {
    if (/^\s*(```|~~~)/.test(lines[i])) fence = !fence;
    if (fence) continue;
    const m = /^(\s*[-*+]\s+\[)( |x|X)(\]\s)/.exec(lines[i]);
    if (!m) continue;
    if (k === n) {
      lines[i] = m[1] + (m[2] === ' ' ? 'x' : ' ') + m[3] + lines[i].slice(m[0].length);
      return lines.join('\n');
    }
    k++;
  }
  return src;
}

/** First `# heading` of a body, else null (for titles of new notes). */
export function firstHeading(body: string): string | null {
  const m = /^#\s+(.+)$/m.exec(body);
  return m ? m[1].trim() : null;
}

/** Note path helpers (POSIX vault-relative). */
export function basename(path: string): string {
  return (path.split('/').pop() ?? path).replace(/\.md$/i, '');
}
export function dirname(path: string): string {
  const i = path.lastIndexOf('/');
  return i === -1 ? '' : path.slice(0, i);
}

/** obsidian://open URL for a note: absolute path when the vault path is known. */
export function obsidianUrl(vault: string | null | undefined, path: string): string {
  if (vault) {
    const v = vault.replace(/\\/g, '/').replace(/\/$/, '');
    return `obsidian://open?path=${encodeURIComponent(`${v}/${path}`)}`;
  }
  return `obsidian://open?file=${encodeURIComponent(path)}`;
}

/** Last segment of a vault path, Windows or POSIX. */
export function vaultName(vault: string | null | undefined): string {
  if (!vault) return '볼트 미설정';
  return vault.replace(/[\\/]+$/, '').split(/[\\/]/).pop() || vault;
}

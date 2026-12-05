/**
 * Pure logic for the inbox screen: KakaoTalk export sniffing, file routing,
 * sample messages for the import preview, and turning an (edited)
 * suggestion into the /api/inbox/file request.
 */
import type {InboxItem, InboxSuggest} from '../../api/types';

// ------------------------------------------------------------------ decoding

/**
 * Decode the head of a file the way the server does (`decode_bytes`): BOM →
 * UTF-16 null-byte heuristic → strict UTF-8 → CP949 (euc-kr). The slice may cut
 * a multi-byte character at the end, so strict UTF-8 retries without the last
 * 1–3 bytes before giving up.
 */
export function decodeHead(bytes: Uint8Array): string {
  const b = bytes;
  if (b.length >= 3 && b[0] === 0xef && b[1] === 0xbb && b[2] === 0xbf) return new TextDecoder('utf-8').decode(b.subarray(3));
  if (b.length >= 2 && b[0] === 0xff && b[1] === 0xfe) return new TextDecoder('utf-16le').decode(b.subarray(2));
  if (b.length >= 2 && b[0] === 0xfe && b[1] === 0xff) return new TextDecoder('utf-16be').decode(b.subarray(2));
  const sample = b.subarray(0, 4000);
  let zeros = 0;
  for (const x of sample) if (x === 0) zeros++;
  if (sample.length >= 4 && zeros > sample.length / 5) {
    let odd = 0;
    let even = 0;
    for (let i = 0; i < sample.length; i++) {
      if (sample[i] !== 0) continue;
      if (i % 2) odd++;
      else even++;
    }
    return new TextDecoder(odd >= even ? 'utf-16le' : 'utf-16be').decode(b);
  }
  for (let cut = 0; cut <= 3 && cut < b.length; cut++) {
    try {
      return new TextDecoder('utf-8', {fatal: true}).decode(b.subarray(0, b.length - cut));
    } catch {
      /* try a shorter slice, then cp949 */
    }
  }
  try {
    return new TextDecoder('euc-kr').decode(b);
  } catch {
    return new TextDecoder('utf-8').decode(b);
  }
}

// ------------------------------------------------------------- kakao sniffing

const DATE_KO = String.raw`\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일`;
const DATE_DOT = String.raw`\d{4}\s*\.\s*\d{1,2}\s*\.\s*\d{1,2}\s*\.?`;
const AMPM = String.raw`(?:오전|오후|AM|PM|am|pm)`;
const TIME = String.raw`(?:${AMPM}\s*)?\d{1,2}:\d{2}(?::\d{2})?(?:\s*${AMPM})?`;

/** `2024년 3월 5일 오후 2:14, 홍길동 : 내용` / `2024. 3. 5. 오후 2:14, 홍길동 : 내용` */
const MOBILE_MSG = new RegExp(String.raw`^\s*(${DATE_KO}|${DATE_DOT})\s*(?:[가-힣]요일\s*)?(${TIME})\s*,\s*(.+?) : (.*)$`);
/** Same shape without ` : ` (join/leave/invite lines) — still a Kakao line. */
const MOBILE_ANY = new RegExp(String.raw`^\s*(?:${DATE_KO}|${DATE_DOT})\s*(?:[가-힣]요일\s*)?${TIME}\s*,\s*\S`);
/** `--------------- 2024년 3월 5일 화요일 ---------------` */
const PC_DAY = new RegExp(String.raw`^\s*-{3,}\s*(${DATE_KO})\s*(?:[가-힣]요일)?\s*-{3,}\s*$`);
/** `[홍길동] [오후 2:14] 내용` */
const PC_MSG = new RegExp(String.raw`^\[([^\]\n]{1,60})\]\s*\[(${TIME})\]\s?(.*)$`);
const HEADER_ROOM = /^\s*(.+?)\s*님과\s*카카오톡\s*대화\s*$/;
const HEADER_ROOM2 = /^\s*(.+?)\s*카카오톡\s*대화\s*$/;
const SAVED = /^\s*저장한\s*날짜\s*[:：]/;
const CSV_HEAD = /^\s*"?Date"?\s*,\s*"?User"?\s*,\s*"?Message"?/i;

function lines(text: string, max: number): string[] {
  return text.replace(/^﻿/, '').replace(/\r\n?/g, '\n').split('\n', max);
}

/**
 * Does this text look like a KakaoTalk "대화 내보내기" file? Checks the header
 * block (`… 님과 카카오톡 대화`, `저장한 날짜 : …`), the PC CSV header, and
 * otherwise needs at least two message/day-separator lines among the first 60.
 */
export function isKakaoExport(text: string): boolean {
  const ls = lines(text, 60);
  const head = ls.slice(0, 5);
  if (CSV_HEAD.test(ls[0] ?? '')) return true;
  if (head.some((l) => HEADER_ROOM.test(l))) return true;
  // weaker header hints (a plain note could say "카카오톡 대화") need one real chat line too
  const hinted = head.some((l) => SAVED.test(l) || (/^\s*\S.*카카오톡\s*대화\s*$/.test(l) && !/^\s*#/.test(l)));
  let score = hinted ? 1 : 0;
  for (const l of ls) {
    if (MOBILE_ANY.test(l) || PC_DAY.test(l) || PC_MSG.test(l)) score++;
    if (score >= 2) return true;
  }
  return false;
}

/** Room name from the export header (member count stripped), else from a PC file name. */
export function kakaoRoom(text: string, fileName = ''): string {
  for (const l of lines(text, 5)) {
    const m = HEADER_ROOM.exec(l) ?? (l.includes('카카오톡 대화') ? HEADER_ROOM2.exec(l) : null);
    if (m) return m[1].replace(/\s+\d{1,3}$/, '').trim() || m[1].trim();
  }
  const f = /^KakaoTalk_Chat_(.+?)_\d{4}-\d{2}-\d{2}/i.exec(fileName);
  return f ? f[1].trim() : '';
}

export interface KakaoSample {
  when: string;
  speaker: string;
  text: string;
}

const SKIP_TEXT = /^(삭제된 메시지입니다\.?|메시지가 삭제되었습니다\.?)$/;

/** Split one CSV line (quotes, doubled quotes). Multi-line cells are rare in samples; good enough. */
function csvCells(line: string): string[] {
  const out: string[] = [];
  let cur = '';
  let q = false;
  for (let i = 0; i < line.length; i++) {
    const c = line[i];
    if (q) {
      if (c === '"' && line[i + 1] === '"') {
        cur += '"';
        i++;
      } else if (c === '"') q = false;
      else cur += c;
    } else if (c === '"') q = true;
    else if (c === ',') {
      out.push(cur);
      cur = '';
    } else cur += c;
  }
  out.push(cur);
  return out;
}

/** The first `n` real messages of an export, for the import preview. */
export function kakaoSamples(text: string, n = 4): KakaoSample[] {
  const ls = lines(text, 4000);
  const out: KakaoSample[] = [];
  const push = (when: string, speaker: string, body: string) => {
    const t = body.trim();
    if (!t || SKIP_TEXT.test(t) || !speaker.trim()) return;
    out.push({when: when.replace(/\s+/g, ' ').trim(), speaker: speaker.trim(), text: t.length > 140 ? t.slice(0, 139) + '…' : t});
  };
  if (CSV_HEAD.test(ls[0] ?? '')) {
    for (const l of ls.slice(1)) {
      if (out.length >= n) break;
      const c = csvCells(l);
      if (c.length >= 3 && /^\d{4}/.test(c[0].trim())) push(c[0].replace(/:\d{2}$/, ''), c[1], c.slice(2).join(','));
    }
    return out;
  }
  let day = '';
  for (const l of ls) {
    if (out.length >= n) break;
    const d = PC_DAY.exec(l);
    if (d) {
      day = d[1];
      continue;
    }
    const p = PC_MSG.exec(l);
    if (p && day) {
      push(`${day} ${p[2]}`, p[1], p[3]);
      continue;
    }
    const m = MOBILE_MSG.exec(l);
    if (m) push(`${m[1]} ${m[2]}`, m[3], m[4]);
  }
  return out;
}

// ---------------------------------------------------------------- file routing

export type FileRoute = 'kakao' | 'file' | 'unsupported';

export const IMPORT_ACCEPT = '.txt,.csv,.md,.markdown,.hwpx,.hwp';
export const MAX_IMPORT_BYTES = 50 * 1024 * 1024;

export function extOf(name: string): string {
  const base = name.split(/[\\/]/).pop() ?? '';
  const i = base.lastIndexOf('.');
  return i > 0 ? base.slice(i).toLowerCase() : '';
}

/** Which files need their head read before routing. */
export function needsSniff(name: string): boolean {
  const e = extOf(name);
  return e === '.txt' || e === '.csv';
}

/**
 * Route a file: Kakao exports (.txt/.csv that sniff as Kakao) → the Kakao
 * dialog; other .txt/.md/.hwpx/.hwp → /api/import/file; anything else
 * (including a non-Kakao .csv) is unsupported.
 */
export function routeFile(name: string, head: string | null): FileRoute {
  const e = extOf(name);
  if ((e === '.txt' || e === '.csv') && head !== null && isKakaoExport(head)) return 'kakao';
  if (e === '.txt' || e === '.md' || e === '.markdown' || e === '.hwpx' || e === '.hwp') return 'file';
  return 'unsupported';
}

/** Friendly Korean for an /api/import/file failure. */
export function importErrorText(name: string, status: number, serverMessage: string): string {
  const e = extOf(name);
  if (e === '.hwp' && status === 415)
    return `한글(.hwp) 파일은 지금 바로 읽을 수 없어요. 한글에서 ‘HWPX로 저장’해 올리거나 서버에 HWP 읽기 기능을 설치해 주세요. (${serverMessage})`;
  if (e === '.hwpx' && status === 400) return `한글(.hwpx) 문서를 읽지 못했어요. 파일이 손상되지 않았는지 확인해 주세요. (${serverMessage})`;
  if (status === 413) return '파일이 너무 커요. 50MB까지 가져올 수 있어요.';
  if (status === 415) return `지원하지 않는 파일이에요. (${serverMessage})`;
  return serverMessage;
}

// ----------------------------------------------------------------- drafts

export interface Draft {
  title: string;
  /** null = not chosen yet; '' = vault root. */
  folder: string | null;
  tags: string[];
  /** Paths of suggested links that are switched on. */
  links: string[];
}

export const EMPTY_SUGGEST: InboxSuggest = {folder: null, tags: [], links: [], duplicates: []};

export function suggestOf(item: Pick<InboxItem, 'suggest'>): InboxSuggest {
  const s = item.suggest as Partial<InboxSuggest> | null | undefined;
  return {
    folder: s?.folder ?? null,
    tags: Array.isArray(s?.tags) ? s.tags : [],
    links: Array.isArray(s?.links) ? s.links : [],
    duplicates: Array.isArray(s?.duplicates) ? s.duplicates : [],
  };
}

/** Links scoring below this start switched off (suggestions are zero-LLM and can be loose). */
export const LINK_ON_SCORE = 0.65;
export const LINK_ON_MAX = 3;

export function initialDraft(item: Pick<InboxItem, 'title' | 'suggest'>): Draft {
  const s = suggestOf(item);
  return {
    title: item.title,
    folder: s.folder ?? null,
    tags: normalizeTags(s.tags),
    links: s.links
      .filter((l) => l.score >= LINK_ON_SCORE)
      .slice(0, LINK_ON_MAX)
      .map((l) => l.path),
  };
}

/** `#법 공부` → `법-공부` (the server's own normalisation), deduplicated. */
export function normalizeTag(t: string): string {
  return t.trim().replace(/^#+/, '').trim().replace(/\s+/g, '-').slice(0, 60);
}

export function normalizeTags(tags: readonly string[]): string[] {
  const out: string[] = [];
  for (const t of tags) {
    const n = normalizeTag(t);
    if (n && !out.includes(n)) out.push(n);
  }
  return out;
}

/** Split a typed tag field (`a, b #c`) into tags. */
export function parseTagInput(s: string): string[] {
  return normalizeTags(s.split(/[,\s]+/));
}

export interface FileRequest {
  path: string;
  folder: string;
  title?: string;
  tags?: string[];
  links?: string[];
}

export type BuildResult = {ok: true; body: FileRequest} | {ok: false; reason: 'folder' | 'title' | 'inbox'; message: string};

/** A folder path cleaned the way a user means it: trimmed, no leading/trailing slashes. */
export function cleanFolder(f: string): string {
  return f
    .trim()
    .replace(/\\/g, '/')
    .split('/')
    .map((s) => s.trim())
    .filter(Boolean)
    .join('/');
}

export function isUnder(path: string, folder: string): boolean {
  return !!folder && (path === folder || path.startsWith(folder + '/'));
}

/** Turn the item + its draft into the /api/inbox/file body, or say what is missing. */
export function buildFileRequest(item: Pick<InboxItem, 'path' | 'title'>, draft: Draft, inboxFolder: string): BuildResult {
  if (draft.folder === null) return {ok: false, reason: 'folder', message: '어느 폴더로 옮길지 골라 주세요'};
  const folder = cleanFolder(draft.folder);
  if (isUnder(folder, cleanFolder(inboxFolder))) return {ok: false, reason: 'inbox', message: '받은함이 아닌 다른 폴더를 골라 주세요'};
  const title = draft.title.trim();
  if (!title) return {ok: false, reason: 'title', message: '제목을 적어 주세요'};
  const body: FileRequest = {path: item.path, folder};
  if (title !== item.title.trim()) body.title = title;
  const tags = normalizeTags(draft.tags);
  if (tags.length) body.tags = tags;
  if (draft.links.length) body.links = [...draft.links];
  return {ok: true, body};
}

/** Where the note will land, for display (`법/전세 관련 메모.md`). */
export function targetPath(item: Pick<InboxItem, 'path' | 'title'>, draft: Draft): string | null {
  if (draft.folder === null) return null;
  const folder = cleanFolder(draft.folder);
  const stem = draft.title.trim() || item.title;
  return folder ? `${folder}/${stem}.md` : `${stem}.md`;
}

/** Folders that notes can be filed into: every note's folder except the inbox, trash and dot-folders. */
export function folderOptions(paths: readonly string[], inboxFolder: string, extra: ReadonlyArray<string | null> = []): string[] {
  const counts = new Map<string, number>();
  const inbox = cleanFolder(inboxFolder);
  const add = (f: string, n: number) => {
    if (!f || isUnder(f, inbox) || f.split('/').some((s) => s.startsWith('.'))) return;
    counts.set(f, (counts.get(f) ?? 0) + n);
  };
  for (const p of paths) {
    const parts = p.split('/');
    parts.pop();
    // every ancestor is a valid destination too
    for (let i = 1; i <= parts.length; i++) add(parts.slice(0, i).join('/'), 1);
  }
  for (const e of extra) if (e) add(cleanFolder(e), 0);
  return [...counts.keys()].sort((a, b) => a.localeCompare(b, 'ko'));
}

// -------------------------------------------------------------- small helpers

/** `.trash/메모.md` → `메모.md` (the name /api/trash/restore expects). */
export function trashName(movedTo: string): string {
  return movedTo.replace(/\\/g, '/').replace(/^\.trash\//, '');
}

export const SOURCE_LABEL: Record<string, string> = {
  quick: '빠른 기록',
  web: '웹',
  share: '공유',
  voice: '음성',
  import: '가져오기',
};

export function sourceLabel(source: string | null | undefined): string {
  return (source && SOURCE_LABEL[source]) || '기록';
}

/** Text that is only a URL (QuickCapture sends it as `{url}`). */
export function isUrlOnly(text: string): boolean {
  return /^https?:\/\/\S+$/i.test(text.trim());
}

/**
 * Identity of one captured item. The server reuses a freed inbox path (file
 * "테스트", capture "테스트" again), so the path alone would carry a hidden
 * flag or an old draft over to the new note.
 */
export function itemKey(item: Pick<InboxItem, 'path' | 'captured_at'>): string {
  return `${item.path}\u0000${item.captured_at ?? ''}`;
}

/** Clamp a cursor into a list of `len` rows. */
export function clampIndex(i: number, len: number): number {
  return Math.min(Math.max(0, i), Math.max(0, len - 1));
}

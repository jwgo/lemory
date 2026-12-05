import {describe, expect, it} from 'vitest';
import type {NoteRow} from '../../api/types';
import {toggleTask} from '../../lib/obsidian';
import {
  briefingIsEmpty,
  cleanSnippet,
  countLinks,
  dailyPathFromConfig,
  dailyTemplate,
  dateParamFor,
  dayEyebrow,
  mapCaret,
  fallbackDailyPath,
  findTaskIndex,
  hotNotes,
  isValidISODate,
  isVaultEmpty,
  lastSeenLabel,
  mergeDaily,
  parseDateParam,
  recentNotes,
  strftimeDate,
  undoable,
  shortDate,
} from './logic';

// exact bytes the live server wrote for POST /api/today/open {date: 2030-01-01}
const TEMPLATE = '---\ndate: 2030-01-01\ntags: [일지]\n---\n\n# 2030-01-01 (화)\n\n## 오늘 할 일\n\n- [ ] \n\n## 메모\n\n\n## 회고\n\n';
const NOW = new Date(2026, 11, 4, 9, 30);

describe('date param', () => {
  it('accepts only real YYYY-MM-DD dates', () => {
    expect(isValidISODate('2026-12-03')).toBe(true);
    expect(isValidISODate('2026-02-31')).toBe(false);
    expect(isValidISODate('2026-12-03x')).toBe(false);
    expect(isValidISODate('2026-1-3')).toBe(false);
    expect(isValidISODate('')).toBe(false);
    expect(isValidISODate(null)).toBe(false);
  });
  it('falls back to today', () => {
    expect(parseDateParam(null, NOW)).toBe('2026-12-04');
    expect(parseDateParam('garbage', NOW)).toBe('2026-12-04');
    expect(parseDateParam('2024-02-29', NOW)).toBe('2024-02-29');
  });
  it('keeps the home URL clean for today', () => {
    expect(dateParamFor('2026-12-04', NOW)).toBeNull();
    expect(dateParamFor('2026-12-03', NOW)).toBe('2026-12-03');
  });
  it('labels the day relative to today', () => {
    expect(dayEyebrow('2026-12-04', NOW)).toBe('오늘');
    expect(dayEyebrow('2026-12-03', NOW)).toBe('어제');
    expect(dayEyebrow('2026-12-05', NOW)).toBe('내일');
    expect(dayEyebrow('2026-12-01', NOW)).toBe('3일 전');
    expect(dayEyebrow('2026-12-14', NOW)).toBe('10일 뒤');
    expect(dayEyebrow('2026-09-04', NOW)).toBe('3달 전');
    expect(dayEyebrow('2025-12-04', NOW)).toBe('1년 전');
  });
  it('builds a fallback daily path', () => {
    expect(fallbackDailyPath('일지', '2026-12-04')).toBe('일지/2026-12-04.md');
    expect(fallbackDailyPath('/Daily/', '2026-12-04')).toBe('Daily/2026-12-04.md');
    expect(fallbackDailyPath('', '2026-12-04')).toBe('2026-12-04.md');
    expect(fallbackDailyPath(null, '2026-12-04')).toBe('일지/2026-12-04.md');
  });
  it('formats the locale-free strftime codes and refuses the rest', () => {
    expect(strftimeDate('%Y-%m-%d', '2026-12-04')).toBe('2026-12-04');
    expect(strftimeDate('%Y/%m/%y%m%d', '2026-03-09')).toBe('2026/03/260309');
    expect(strftimeDate('%Y-%j 100%%', '2026-02-01')).toBe('2026-032 100%');
    expect(strftimeDate('%Y-%m-%d %a', '2026-12-04')).toBeNull();
    expect(strftimeDate('%-d', '2026-12-04')).toBeNull();
    expect(strftimeDate('%', '2026-12-04')).toBeNull();
  });
  it('derives the daily path from the server config without guessing', () => {
    const T = '2026-12-04';
    // older server: no daily_format → the old default
    expect(dailyPathFromConfig({daily: '일지'}, T, T)).toBe('일지/2026-12-04.md');
    // newer server: today's path is taken verbatim
    expect(dailyPathFromConfig({daily: '일지', daily_format: '%d.%m.%Y', daily_today: '일지/04.12.2026.md'}, T, T)).toBe('일지/04.12.2026.md');
    expect(dailyPathFromConfig({daily: '/Daily/', daily_format: '%Y/%m-%d'}, '2026-12-01', T)).toBe('Daily/2026/12-01.md');
    expect(dailyPathFromConfig({daily: '', daily_format: '%Y-%m-%d'}, '2026-12-01', T)).toBe('2026-12-01.md');
    // a format the console cannot reproduce → wait for /api/today
    expect(dailyPathFromConfig({daily: '일지', daily_format: '%Y-%m-%d (%a)'}, '2026-12-01', T)).toBeNull();
    expect(dailyPathFromConfig(undefined, T, T)).toBeNull();
  });
  it('offers 되돌리기 only for writes the server can trash', () => {
    expect(undoable({kind: 'memory', undo: 'trash'})).toBe(true);
    expect(undoable({kind: 'memory', undo: 'none'})).toBe(false);
    expect(undoable({kind: 'append', undo: 'none'})).toBe(false);
    expect(undoable({kind: 'import', undo: 'trash'})).toBe(true);
    // older servers
    expect(undoable({kind: 'append'})).toBe(false);
    expect(undoable({kind: 'memory'})).toBe(true);
    expect(undoable({})).toBe(true);
  });
});

describe('mergeDaily', () => {
  it('puts typed text under ## 메모 of the fresh template', () => {
    const out = mergeDaily(TEMPLATE, '보증보험 서류 챙기기');
    expect(out).toBe(
      '---\ndate: 2030-01-01\ntags: [일지]\n---\n\n# 2030-01-01 (화)\n\n## 오늘 할 일\n\n- [ ] \n\n## 메모\n\n보증보험 서류 챙기기\n\n## 회고\n\n',
    );
  });
  it('keeps multi-line typed text verbatim', () => {
    const typed = '첫 줄\n\n- 목록\n- [[전세 보증보험]] 확인';
    const out = mergeDaily(TEMPLATE, typed);
    expect(out).toContain(`## 메모\n\n${typed}\n\n## 회고`);
  });
  it('appends after existing memo text (compact layout without blank lines)', () => {
    const created = '---\ndate: 2026-12-03\n---\n# 12월 3일\n\n## 오늘 할 일\n- [ ] 전화\n\n## 메모\n이미 있던 메모\n\n## 회고\n좋았다\n';
    const out = mergeDaily(created, '새로 쓴 줄');
    expect(out).toBe('---\ndate: 2026-12-03\n---\n# 12월 3일\n\n## 오늘 할 일\n- [ ] 전화\n\n## 메모\n이미 있던 메모\n새로 쓴 줄\n\n## 회고\n좋았다\n');
    // spaced layout keeps its blank line after the heading
    expect(mergeDaily('## 메모\n\n있던 것\n\n## 회고\n', '새 것')).toBe('## 메모\n\n있던 것\n새 것\n\n## 회고\n');
  });
  it('handles ## 메모 as the last section', () => {
    const out = mergeDaily('# 오늘\n\n## 메모\n', '끝에 붙여요');
    expect(out).toBe('# 오늘\n\n## 메모\n\n끝에 붙여요\n');
  });
  it('appends when there is no 메모 heading', () => {
    expect(mergeDaily('# 2026-12-04\n\n## 할 일\n- [ ] a\n\n', '메모')).toBe('# 2026-12-04\n\n## 할 일\n- [ ] a\n\n메모\n');
  });
  it('returns the template unchanged for empty typing', () => {
    expect(mergeDaily(TEMPLATE, '')).toBe(TEMPLATE);
    expect(mergeDaily(TEMPLATE, '  \n ')).toBe(TEMPLATE);
  });
  it('lets a typed full note win', () => {
    const own = '---\ntags: [x]\n---\n내가 쓴 노트';
    expect(mergeDaily(TEMPLATE, own)).toBe(own);
  });
  it('uses the typed text when the created file is empty', () => {
    expect(mergeDaily('', '안녕')).toBe('안녕');
  });
  it('does not treat ### sub-headings named 메모 as the section', () => {
    const out = mergeDaily('# a\n\n### 메모\n\n## 회고\n', 'x');
    expect(out).toBe('# a\n\n### 메모\n\n## 회고\n\nx\n');
  });
});

describe('dailyTemplate / mapCaret', () => {
  it('mirrors the server template byte for byte', () => {
    expect(dailyTemplate('2030-01-01')).toBe(TEMPLATE);
  });
  it('keeps the caret inside the typed text after the merge', () => {
    const typed = '보증보험 서류';
    const merged = mergeDaily(TEMPLATE, typed);
    const pos = mapCaret(merged, typed, typed.length);
    expect(pos).toBe(merged.indexOf(typed) + typed.length);
    expect(mapCaret(merged, typed, 3)).toBe(merged.indexOf(typed) + 3);
  });
  it('accounts for leading blank lines and clamps trailing ones', () => {
    const typed = '\n\n한 줄\n\n';
    const merged = mergeDaily(TEMPLATE, typed);
    const at = merged.indexOf('한 줄');
    expect(mapCaret(merged, typed, 2)).toBe(at);
    expect(mapCaret(merged, typed, typed.length)).toBe(at + '한 줄'.length);
  });
  it('gives up when the typed text is not there', () => {
    expect(mapCaret(TEMPLATE, '없는 글', 2)).toBeNull();
    expect(mapCaret(TEMPLATE, '   ', 1)).toBeNull();
  });
});

describe('findTaskIndex', () => {
  const src = '---\ndate: x\n---\n## 할 일\n- [x] 회의록 정리\n- [ ] 보증보험 전화하기\n```\n- [ ] 코드 안\n```\n* [ ] 두부, 대파, 계란\n- [ ] 중복\n- [ ] 중복\n';
  it('finds the single open task by text, counting like toggleTask', () => {
    const i = findTaskIndex(src, '보증보험 전화하기');
    expect(i).toBe(1);
    expect(toggleTask(src, i)).toContain('- [x] 보증보험 전화하기');
    const j = findTaskIndex(src, '두부, 대파, 계란');
    expect(toggleTask(src, j)).toContain('* [x] 두부, 대파, 계란');
  });
  it('refuses ambiguous, missing and fenced tasks', () => {
    expect(findTaskIndex(src, '중복')).toBe(-1);
    expect(findTaskIndex(src, '없는 일')).toBe(-1);
    expect(findTaskIndex(src, '코드 안')).toBe(-1);
    expect(findTaskIndex(src, '')).toBe(-1);
  });
  it('finds a checked task for undo', () => {
    const done = toggleTask(src, findTaskIndex(src, '보증보험 전화하기'));
    const back = findTaskIndex(done, '보증보험 전화하기', true);
    expect(toggleTask(done, back)).toBe(src);
  });
  it('matches the 200-char prefix the server reports', () => {
    const long = '가'.repeat(250);
    expect(findTaskIndex(`- [ ] ${long}\n`, '가'.repeat(200))).toBe(0);
  });
});

describe('briefing shaping', () => {
  it('cleans snippets', () => {
    expect(cleanSnippet('==손실 회피==: [[전세 보증보험|보증보험]] 와 [[법/민법 전세권#효력]]  끝')).toBe('손실 회피: 보증보험 와 민법 전세권 끝');
    expect(cleanSnippet(null)).toBe('');
  });
  it('makes count links for non-zero counts only', () => {
    const rows = countLinks({pending: 0, inbox: 2, review_due: 0, conflicts: 20});
    expect(rows.map((r) => [r.label, r.n, r.href])).toEqual([
      ['받은함', 2, '#/inbox'],
      ['충돌', 20, '#/review?tab=conflicts'],
    ]);
    expect(countLinks({pending: 1, inbox: 0, review_due: 3, conflicts: 0}).map((r) => r.href)).toEqual([
      '#/review?tab=recall',
      '#/review?tab=approvals',
    ]);
    expect(countLinks(null)).toEqual([]);
  });
  it('formats short dates', () => {
    expect(shortDate('2026-12-03', NOW)).toBe('12월 3일');
    expect(shortDate('2025-12-04', NOW)).toBe('2025년 12월 4일');
    expect(shortDate(null, NOW)).toBe('');
  });
  const row = (path: string, mtime: number, hits = 0, last_hit = 0): NoteRow => ({
    path, title: path, tags: [], mtime, chunks: 1, links_out: 0, links_in: 0, hits, last_hit, snippet: '',
  });
  it('picks recent and hot notes', () => {
    const notes = [row('a.md', 10), row('b.md', 30, 2, 5), row('일지/2026-12-04.md', 40), row('c.md', 20, 8, 1)];
    expect(recentNotes(notes, 2, '일지/2026-12-04.md').map((n) => n.path)).toEqual(['b.md', 'c.md']);
    expect(hotNotes(notes).map((n) => n.path)).toEqual(['c.md', 'b.md']);
    expect(recentNotes(undefined)).toEqual([]);
    expect(hotNotes(null)).toEqual([]);
  });
  it('detects an empty vault', () => {
    const onb = {vault_ok: true, vault_empty: false, indexed_once: true, embeddings: 'ready' as const, embeddings_detail: null, llm: 'none' as const, llm_hint: null};
    expect(isVaultEmpty({...onb, vault_empty: true}, 0)).toBe(true);
    expect(isVaultEmpty({...onb, vault_empty: true}, undefined)).toBe(true);
    expect(isVaultEmpty(onb, 0)).toBe(true);
    expect(isVaultEmpty({...onb, indexed_once: false}, 0)).toBe(false); // first index still running
    expect(isVaultEmpty(undefined, 0)).toBe(true);
    expect(isVaultEmpty(onb, 12)).toBe(false);
    expect(isVaultEmpty(undefined, undefined)).toBe(false);
    // a stale cached vault_empty loses to real notes
    expect(isVaultEmpty({...onb, vault_empty: true}, 3)).toBe(false);
  });
  it('knows when the briefing has nothing', () => {
    const empty = {open_loops: [], on_this_day: [], resurfaced: [], recent_ai_writes: [], counts: {pending: 0, inbox: 0, review_due: 0, conflicts: 0}, stats: {documents: 0, chunks: 0, links: 0, last_sync: 0}};
    expect(briefingIsEmpty(empty)).toBe(true);
    expect(briefingIsEmpty({...empty, counts: {...empty.counts, inbox: 1}})).toBe(false);
    expect(briefingIsEmpty(null)).toBe(true);
  });
  it('labels long absences', () => {
    expect(lastSeenLabel(12)).toBe('12일 만이에요');
    expect(lastSeenLabel(120)).toBe('4달 만이에요');
    expect(lastSeenLabel(800)).toBe('2년 만이에요');
    expect(lastSeenLabel(0)).toBe('');
  });
});

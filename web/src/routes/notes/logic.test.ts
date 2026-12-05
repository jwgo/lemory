import {describe, expect, it} from 'vitest';
import type {NoteRow} from '../../api/types';
import {resolveWikilink} from '../../lib/obsidian';
import {
  allFolders,
  ancestors,
  buildResolver,
  buildTree,
  clampWidth,
  defaultViewName,
  filterNotes,
  hotNotes,
  moveTarget,
  parseViews,
  sameView,
  sortNotes,
  subHeading,
  textStats,
  trashName,
} from './logic';

const row = (path: string, extra: Partial<NoteRow> = {}): NoteRow => ({
  path,
  title: (path.split('/').pop() ?? path).replace(/\.md$/, ''),
  tags: [],
  mtime: 0,
  chunks: 1,
  links_out: 0,
  links_in: 0,
  hits: 0,
  last_hit: 0,
  snippet: '',
  ...extra,
});

const NOTES = [
  row('법/전세 보증보험.md', {mtime: 30, tags: ['법'], links_in: 2, hits: 7}),
  row('법/민법 전세권.md', {mtime: 10, links_out: 2, hits: 4}),
  row('법/세부/확정일자.md', {mtime: 20, chunks: 5}),
  row('회의/회의록 2026-11.md', {mtime: 40, tags: ['회의']}),
  row('읽을거리.md', {mtime: 5}),
];

describe('buildTree', () => {
  it('nests folders with recursive counts and root notes', () => {
    const t = buildTree(NOTES);
    expect(t.count).toBe(5);
    expect(t.folders.map((f) => f.name)).toEqual(['법', '회의']);
    const law = t.folders[0];
    expect(law.count).toBe(3);
    expect(law.notes.map((n) => n.title)).toEqual(['민법 전세권', '전세 보증보험']);
    expect(law.folders[0]).toMatchObject({name: '세부', full: '법/세부', count: 1});
    expect(t.notes.map((n) => n.path)).toEqual(['읽을거리.md']);
  });
  it('lists folders and ancestors', () => {
    expect(allFolders(NOTES)).toEqual(['법', '법/세부', '회의']);
    expect(ancestors('a/b/c')).toEqual(['a', 'a/b', 'a/b/c']);
    expect(ancestors('')).toEqual([]);
  });
});

describe('filterNotes / sortNotes', () => {
  it('tag wins over folder', () => {
    expect(filterNotes(NOTES, {folder: '회의', tag: '법', q: ''}).map((n) => n.path)).toEqual(['법/전세 보증보험.md']);
  });
  it('folder includes subfolders', () => {
    expect(filterNotes(NOTES, {folder: '법', tag: null, q: ''})).toHaveLength(3);
  });
  it('query matches title, path and chosung', () => {
    expect(filterNotes(NOTES, {folder: '', tag: null, q: 'ㅎㅇㄹ'}).map((n) => n.title)).toEqual(['회의록 2026-11']);
    expect(filterNotes(NOTES, {folder: '', tag: null, q: '세부'}).map((n) => n.title)).toEqual(['확정일자']);
    expect(filterNotes(NOTES, {folder: '', tag: null, q: '전세보증'}).map((n) => n.title)).toEqual(['전세 보증보험']);
  });
  it('sorts by every legacy key', () => {
    expect(sortNotes(NOTES, 'mtime')[0].title).toBe('회의록 2026-11');
    expect(sortNotes(NOTES, 'title')[0].title).toBe('민법 전세권');
    expect(sortNotes(NOTES, 'links')[0].title).toBe('민법 전세권');
    expect(sortNotes(NOTES, 'chunks')[0].title).toBe('확정일자');
    expect(sortNotes(NOTES, 'hits')[0].title).toBe('전세 보증보험');
  });
  it('hot notes fall back to backlinks', () => {
    expect(hotNotes(NOTES).by).toBe('hits');
    const none = NOTES.map((n) => ({...n, hits: 0}));
    expect(hotNotes(none)).toMatchObject({by: 'links', rows: [{title: '전세 보증보험'}]});
  });
});

describe('saved views', () => {
  it('reads legacy entries and drops junk', () => {
    const v = parseViews([{name: '법', folder: '법', tag: null, filter: '', sort: 'links'}, {name: ''}, 3, {name: '태그', tag: '회의', sort: 'nope'}]);
    expect(v).toEqual([
      {name: '법', folder: '법', tag: null, filter: '', sort: 'links'},
      {name: '태그', folder: '', tag: '회의', filter: '', sort: 'mtime'},
    ]);
    expect(parseViews(null)).toEqual([]);
  });
  it('names and matches views', () => {
    expect(defaultViewName({folder: '법/세부', tag: null, q: ''})).toBe('세부');
    expect(defaultViewName({folder: '', tag: '회의', q: ''})).toBe('#회의');
    expect(defaultViewName({folder: '', tag: null, q: ''})).toBe('모든 노트');
    const v = {name: 'x', folder: '법', tag: null, filter: '', sort: 'mtime' as const};
    expect(sameView(v, {folder: '법', tag: null, q: ''}, 'mtime')).toBe(true);
    expect(sameView(v, {folder: '법', tag: null, q: ''}, 'title')).toBe(false);
  });
});

describe('buildResolver', () => {
  const titles = [
    {title: '전세 보증보험', path: '법/전세 보증보험.md'},
    {title: 'Readme', path: 'Notes/Readme.md'},
    {title: 'Readme', path: 'Readme.md'},
    {title: '별칭 제목', path: 'a/b/파일이름.md'},
    {title: 'x', path: 'deep/a/b/c.md'},
    {title: 'y', path: 'a/b/c.md'},
  ];
  const resolve = buildResolver(titles);
  it.each(['전세 보증보험', '법/전세 보증보험', 'readme', 'Notes/Readme', '별칭 제목', '파일이름', 'b/c', 'a/b/c', 'deep/a/b/c.md', '없는 노트', ''])(
    'agrees with resolveWikilink for %s',
    (t) => {
      expect(resolve(t)).toBe(resolveWikilink(t, titles)?.path ?? null);
    },
  );
});

describe('small helpers', () => {
  it('counts text', () => {
    expect(textStats('안녕 하세요\n\n```\ncode here\n```\nend')).toEqual({chars: 8, words: 3});
  });
  it('strips repeated title from headings', () => {
    expect(subHeading('제목', '제목 > 효력')).toBe('효력');
    expect(subHeading('제목', '제목')).toBe('');
  });
  it('builds move targets and trash names', () => {
    expect(moveTarget('법/세부/확정일자.md', '회의')).toBe('회의/확정일자');
    expect(moveTarget('법/세부/확정일자.md', '')).toBe('확정일자');
    expect(trashName('.trash/x 2.md')).toBe('x 2.md');
  });
  it('clamps widths', () => {
    expect(clampWidth(undefined, [260, 200, 420])).toBe(260);
    expect(clampWidth(999, [260, 200, 420])).toBe(420);
    expect(clampWidth('x', [260, 200, 420])).toBe(260);
  });
});

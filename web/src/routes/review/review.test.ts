import {describe, expect, it} from 'vitest';
import type {Conflict} from '../../api/types';
import {insertWikilink, protectedRanges} from './linkify';
import {conflictKey, defaultTab, fromLegacy, fromReview, summaryLine, trashName} from './model';

describe('insertWikilink', () => {
  it('links the first plain mention, Korean particle stays outside', () => {
    const r = insertWikilink('계약 전에 전세 보증보험을 확인했다.', '전세 보증보험');
    expect(r?.content).toBe('계약 전에 [[전세 보증보험]]을 확인했다.');
  });

  it('skips frontmatter, code, existing links, URLs and tags', () => {
    const src = [
      '---',
      'title: 레모리',
      '---',
      '`레모리` 와 [[레모리]] 와 [레모리](https://x.y/레모리) 와 #레모리',
      '```',
      '레모리',
      '```',
      '여기 레모리가 있다.',
    ].join('\n');
    const r = insertWikilink(src, '레모리');
    expect(r?.content.split('\n').at(-1)).toBe('여기 [[레모리]]가 있다.');
    expect(r?.content.split('\n').slice(0, 7)).toEqual(src.split('\n').slice(0, 7));
  });

  it('keeps BOM and CRLF bytes', () => {
    const src = '﻿---\r\ntags: [a]\r\n---\r\nLemory is local.\r\n';
    const r = insertWikilink(src, 'Lemory');
    expect(r?.content).toBe('﻿---\r\ntags: [a]\r\n---\r\n[[Lemory]] is local.\r\n');
  });

  it('matches case-insensitively and aliases the original words', () => {
    const r = insertWikilink('we use lemory daily', 'Lemory');
    expect(r?.content).toBe('we use [[Lemory|lemory]] daily');
  });

  it('links to the file name when the title differs', () => {
    const r = insertWikilink('민법 전세권 정리', '민법 전세권', '민법 전세권 메모');
    expect(r?.content).toBe('[[민법 전세권 메모|민법 전세권]] 정리');
  });

  it('respects Latin word boundaries', () => {
    expect(insertWikilink('MAIN and AIX', 'AI')).toBeNull();
    expect(insertWikilink('MAIN and AI.', 'AI')?.content).toBe('MAIN and [[AI]].');
  });

  it('returns null when only protected mentions exist', () => {
    expect(insertWikilink('[[노트]] `노트`', '노트')).toBeNull();
  });

  it('treats an unclosed fence as code to the end', () => {
    expect(insertWikilink('```\n노트\n', '노트')).toBeNull();
    expect(protectedRanges('```\na\n')).toEqual([[0, 6]]);
  });
});

describe('review model', () => {
  const conflict: Conflict = {
    kind: 'number', similarity: 0.9, detail: '3 vs 4',
    a: {path: 'a.md', title: 'A', text: '3'}, b: {path: 'b.md', title: 'B', text: '4'},
  };

  it('conflict keys do not depend on side order', () => {
    expect(conflictKey(conflict)).toBe(conflictKey({...conflict, a: conflict.b, b: conflict.a}));
    expect(conflictKey(conflict)).not.toBe(conflictKey({...conflict, kind: 'negation'}));
  });

  it('assembles the legacy fallback with per-section errors', () => {
    const boom = new Error('x');
    const d = fromLegacy(
      [
        {status: 'fulfilled', value: [{path: 'p.md', title: 'p'}]},
        {status: 'rejected', reason: boom},
        {status: 'fulfilled', value: {broken_wikilinks: [{note: 'n.md', target: 't'}], missing_file_links: [], unresolved_duplicates: [], notes_scanned: 3}},
      ],
      'gone',
    );
    expect(d.counts).toEqual({approvals: 1, conflicts: null, broken_links: 1, recall: null});
    expect(d.conflicts).toEqual({ok: false, error: boom});
    expect(d.recall).toEqual({ok: false, error: 'gone'});
    expect(summaryLine(d.counts)).toBe('승인 1 · 끊긴 링크 1');
    expect(defaultTab(d)).toBe('approvals');
  });

  it('tolerates a sparse /api/review body', () => {
    const d = fromReview({});
    expect(d.counts).toEqual({approvals: 0, conflicts: 0, broken_links: 0, recall: 0});
    expect(defaultTab(d)).toBe('recall');
    expect(summaryLine(d.counts)).toMatch(/정리할 게 없어요/);
  });

  it('trash names keep the extension', () => {
    expect(trashName('.trash/메모 2.md')).toBe('메모 2.md');
  });
});

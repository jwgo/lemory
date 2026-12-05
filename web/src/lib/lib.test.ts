import {describe, expect, it} from 'vitest';
import {SSEParser, parseJSONFrames} from '../api/sse';
import {contrast} from './contrast';
import {addDays, dayLabel, formatDay, intervalLabel, relTime} from './dates';
import {hangulMatch, isChosungQuery, josa, toChosung} from './hangul';
import {splitHighlights, stripHighlights} from './highlight';
import {isBareShortcut, isComposing, isSubmitEnter, shortcutLetter} from './ime';
import {
  findTags,
  findWikilinks,
  obsidianUrl,
  parseWikilink,
  replaceFrontmatter,
  resolveWikilink,
  splitBlocks,
  toggleTaskLine,
  splitFrontmatter,
  taskStats,
  toggleTask,
  vaultName,
  wikilinkLabel,
} from './obsidian';

describe('wikilinks', () => {
  it('parses target, heading and alias', () => {
    expect(parseWikilink('민법 전세권#효력|전세 효력')).toEqual({
      target: '민법 전세권', heading: '효력', alias: '전세 효력', embed: false,
    });
    expect(parseWikilink('법/확정일자 체크리스트')).toMatchObject({target: '법/확정일자 체크리스트', heading: null, alias: null});
    expect(parseWikilink('#효력')).toMatchObject({target: '', heading: '효력'});
  });
  it('labels', () => {
    expect(wikilinkLabel(parseWikilink('a/b#h'))).toBe('b › h');
    expect(wikilinkLabel(parseWikilink('a|별칭'))).toBe('별칭');
  });
  it('finds every link including embeds', () => {
    const ls = findWikilinks('보기: [[가]] 와 ![[그림.png]] 그리고 [[나#다|라]]');
    expect(ls.map((l) => l.target)).toEqual(['가', '그림.png', '나']);
    expect(ls[1].embed).toBe(true);
  });
  it('resolves by path, basename, title', () => {
    const notes = [
      {path: '법/민법 전세권.md', title: '민법 전세권'},
      {path: '회의/회의록 2026-11.md', title: '11월 회의'},
      {path: 'x/회의록 2026-11.md', title: 'dup'},
    ];
    expect(resolveWikilink('민법 전세권', notes)?.path).toBe('법/민법 전세권.md');
    expect(resolveWikilink('11월 회의', notes)?.path).toBe('회의/회의록 2026-11.md');
    expect(resolveWikilink('회의록 2026-11', notes)?.path).toBe('x/회의록 2026-11.md');
    expect(resolveWikilink('없는 노트', notes)).toBeNull();
  });
});

describe('frontmatter', () => {
  const src = '---\ntags: [법, 전세]\ndate: 2026-11-02\naliases:\n  - 전세권\n  - "전세: 권리"\n---\n# 제목\n본문';
  it('parses inline and block lists', () => {
    const fm = splitFrontmatter(src);
    expect(fm.simple).toBe(true);
    expect(fm.props).toEqual([
      ['tags', ['법', '전세']],
      ['date', '2026-11-02'],
      ['aliases', ['전세권', '전세: 권리']],
    ]);
    expect(fm.body).toBe('# 제목\n본문');
    expect(fm.lines).toBe(7);
  });
  it('round-trips edits and keeps the body', () => {
    const out = replaceFrontmatter(src, [['tags', ['법']], ['status', 'done: yes']]);
    expect(out).toBe('---\ntags: [법]\nstatus: "done: yes"\n---\n# 제목\n본문');
    expect(splitFrontmatter(out).props).toEqual([['tags', ['법']], ['status', 'done: yes']]);
  });
  it('no frontmatter', () => {
    expect(splitFrontmatter('# hi').props).toBeNull();
    expect(replaceFrontmatter('# hi', [['a', 'b']])).toBe('---\na: b\n---\n# hi');
  });
  it('flags multi-line scalars as not simple', () => {
    expect(splitFrontmatter('---\ndesc: |\n  long\n---\nx').simple).toBe(false);
  });
});

describe('blocks and callouts', () => {
  it('splits callouts out of prose, not inside code', () => {
    const body = '앞\n\n> [!tip]- 실무 메모\n> 첫 줄\n> 둘째\n\n```\n> [!note] 코드 안\n```\n뒤';
    const b = splitBlocks(body);
    expect(b.map((x) => x.kind)).toEqual(['md', 'callout', 'md']);
    expect(b[1]).toMatchObject({type: 'tip', fold: '-', title: '실무 메모', body: '첫 줄\n둘째'});
    expect((b[2] as {text: string}).text).toContain('> [!note] 코드 안');
  });
  it('plain blockquotes stay prose', () => {
    expect(splitBlocks('> 인용문').map((x) => x.kind)).toEqual(['md']);
  });
  it('records where each block starts in the body', () => {
    const b = splitBlocks('앞\n\n> [!todo] 할 일\n> - [ ] 하나\n\n- [x] 둘');
    expect(b.map((x) => x.line)).toEqual([0, 3, 4]);
  });
});

describe('toggleTaskLine', () => {
  const src = '# 제목\n- [ ] 하나\n  - [x] 둘\n> - [ ] 인용 안\n1. [ ] 번호\n- 그냥 목록\n- [ ] \r\n';
  it('toggles exactly the given line', () => {
    expect(toggleTaskLine(src, 1)?.split('\n')[1]).toBe('- [x] 하나');
    expect(toggleTaskLine(src, 2)?.split('\n')[2]).toBe('  - [ ] 둘');
    expect(toggleTaskLine(src, 3)?.split('\n')[3]).toBe('> - [x] 인용 안');
    expect(toggleTaskLine(src, 4)?.split('\n')[4]).toBe('1. [x] 번호');
    // an empty task with a CRLF ending keeps its CR
    expect(toggleTaskLine(src, 6)?.split('\n')[6]).toBe('- [x] \r');
  });
  it('refuses lines that are not tasks', () => {
    expect(toggleTaskLine(src, 0)).toBeNull();
    expect(toggleTaskLine(src, 5)).toBeNull();
    expect(toggleTaskLine(src, 99)).toBeNull();
  });
});

describe('tags and tasks', () => {
  it('finds Korean tags but not headings, numbers, or anchors', () => {
    expect(findTags('#법 그리고 #부동산/전세 이슈 #1 a#b (#괄호)')).toEqual(['법', '부동산/전세', '괄호']);
  });
  it('counts and toggles tasks outside fences', () => {
    const s = '- [ ] 하나\n- [x] 둘\n```\n- [ ] 코드\n```\n* [ ] 셋';
    expect(taskStats(s)).toEqual({open: 2, done: 1});
    expect(toggleTask(s, 0)).toBe(s.replace('- [ ] 하나', '- [x] 하나'));
    expect(toggleTask(s, 2)).toBe(s.replace('* [ ] 셋', '* [x] 셋'));
  });
});

describe('paths', () => {
  it('builds obsidian urls from Windows vault paths', () => {
    expect(obsidianUrl('C:\\Users\\me\\Vault\\', '법/a.md')).toBe(
      'obsidian://open?path=' + encodeURIComponent('C:/Users/me/Vault/법/a.md'),
    );
    expect(obsidianUrl(null, 'a b.md')).toBe('obsidian://open?file=a%20b.md');
    expect(vaultName('C:\\Users\\me\\내 볼트')).toBe('내 볼트');
    expect(vaultName('/home/me/vault/')).toBe('vault');
  });
});

describe('highlight', () => {
  it('splits marks', () => {
    expect(splitHighlights('…\uE000전세\uE001권자는 \uE000보증금\uE001의')).toEqual([
      {text: '…', hit: false},
      {text: '전세', hit: true},
      {text: '권자는 ', hit: false},
      {text: '보증금', hit: true},
      {text: '의', hit: false},
    ]);
    expect(stripHighlights('a\uE000b\uE001c')).toBe('abc');
    expect(splitHighlights('\uE000열린 채 끝')).toEqual([{text: '열린 채 끝', hit: true}]);
    expect(splitHighlights(null)).toEqual([]);
  });
});

describe('sse', () => {
  it('parses frames split across chunks, comments, CRLF', () => {
    const p = new SSEParser();
    expect(p.push('data: {"sources": []}\n\nda')).toEqual(['{"sources": []}']);
    expect(p.push('ta: {"delta": "안녕"}\r\n\r\n: ping\n\n')).toEqual(['{"delta": "안녕"}']);
    expect(p.push('data: {"done": true}')).toEqual([]);
    expect(p.end()).toEqual(['{"done": true}']);
  });
  it('joins multi-line data and drops bad json', () => {
    const p = new SSEParser();
    expect(p.push('data: {"a":\ndata: 1}\n\n')).toEqual(['{"a":\n1}']);
    expect(parseJSONFrames(['{"a":1}', 'nope'])).toEqual([{a: 1}]);
  });
});

describe('ime', () => {
  it('detects composition', () => {
    expect(isComposing({key: 'Enter', isComposing: true})).toBe(true);
    expect(isComposing({key: 'Enter', keyCode: 229})).toBe(true);
    expect(isComposing({key: 'Process'})).toBe(true);
    expect(isComposing({key: 'Enter', nativeEvent: {isComposing: true}})).toBe(true);
    expect(isSubmitEnter({key: 'Enter'})).toBe(true);
    expect(isSubmitEnter({key: 'Enter', shiftKey: true})).toBe(false);
    expect(isSubmitEnter({key: 'Enter', isComposing: true})).toBe(false);
  });
  it('maps bare shortcuts by physical key under the Hangul layout', () => {
    expect(shortcutLetter({key: 'ㅓ', code: 'KeyJ'})).toBe('j');
    expect(shortcutLetter({key: '1', code: 'Digit1'})).toBe('1');
    expect(isBareShortcut({key: 'j', target: {tagName: 'TEXTAREA'}})).toBe(false);
    expect(isBareShortcut({key: 'j', target: {tagName: 'DIV'}})).toBe(true);
    expect(isBareShortcut({key: 'j', ctrlKey: true})).toBe(false);
  });
});

describe('dates', () => {
  const now = new Date(2026, 11, 4, 15, 0, 0);
  it('formats Korean days', () => {
    expect(formatDay('2026-12-04', now)).toBe('12월 4일 (금)');
    expect(formatDay('2025-12-04', now)).toBe('2025년 12월 4일 (목)');
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(dayLabel('2026-12-03', now)).toBe('어제');
    expect(dayLabel('2026-12-05', now)).toBe('내일');
  });
  it('relative times', () => {
    const t = now.getTime() / 1000;
    expect(relTime(t - 10, now)).toBe('방금 전');
    expect(relTime(t - 300, now)).toBe('5분 전');
    expect(relTime(t - 7200, now)).toBe('2시간 전');
    expect(relTime(t - 86400 * 3, now)).toBe('3일 전');
    expect(relTime(t - 86400 * 40, now)).toBe('10월 25일');
    expect(relTime(0, now)).toBe('—');
    expect(intervalLabel(10 / 1440)).toBe('10분');
    expect(intervalLabel(16)).toBe('2주');
  });
});

describe('hangul', () => {
  it('chosung', () => {
    expect(toChosung('회의록 2026')).toBe('ㅎㅇㄹ 2026');
    expect(isChosungQuery('ㅎㅇㄹ')).toBe(true);
    expect(isChosungQuery('회ㅇ')).toBe(false);
  });
  it('matches prefix, substring, chosung and mixed, ignoring spaces', () => {
    expect(hangulMatch('회의록 2026-11', '회의')).toBe('prefix');
    expect(hangulMatch('회의록 2026-11', '2026')).toBe('substring');
    expect(hangulMatch('회의록 2026-11', 'ㅎㅇㄹ')).toBe('chosung');
    expect(hangulMatch('회의록 2026-11', '회ㅇㄹ')).toBe('chosung');
    expect(hangulMatch('민법 전세권', '민법전세')).toBe('prefix');
    expect(hangulMatch('민법 전세권', 'ㄱㄴ')).toBeNull();
  });
  it('josa', () => {
    expect(josa('노트', '을/를')).toBe('노트를');
    expect(josa('회의록', '을/를')).toBe('회의록을');
    expect(josa('서울', '으로/로')).toBe('서울로');
    expect(josa('집', '으로/로')).toBe('집으로');
  });
});

describe('theme contrast (WCAG AA)', () => {
  const LEMON = '#F5C518';
  const INK = '#1F1A0A';
  const AMBER = '#7A5A00';
  it('ink on lemon', () => expect(contrast(INK, LEMON)).toBeGreaterThan(7));
  it('accent text on light paper', () => {
    expect(contrast(AMBER, '#F6F4EF')).toBeGreaterThan(4.5);
    expect(contrast(AMBER, '#FFFDF9')).toBeGreaterThan(4.5);
  });
  it('lemon text on dark surfaces', () => {
    expect(contrast(LEMON, '#141311')).toBeGreaterThan(4.5);
    expect(contrast(LEMON, '#262421')).toBeGreaterThan(4.5);
  });
  it('secondary text in both modes', () => {
    expect(contrast('#655F54', '#F6F4EF')).toBeGreaterThan(4.5);
    expect(contrast('#655F54', '#EFECE4')).toBeGreaterThan(4.5);
    expect(contrast('#A9A397', '#141311')).toBeGreaterThan(4.5);
    expect(contrast('#A9A397', '#262421')).toBeGreaterThan(4.5);
  });
  it('focus ring vs surfaces is at least 3:1', () => {
    expect(contrast(AMBER, '#FFFDF9')).toBeGreaterThan(3);
    expect(contrast(LEMON, '#1B1A17')).toBeGreaterThan(3);
  });
});

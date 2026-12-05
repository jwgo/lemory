import {describe, expect, it} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {Markdown} from '@astryxdesign/core/Markdown';
import {SSEParser, parseJSONFrames} from '../../api/sse';
import type {AskFrame, AskSource, NoteRow} from '../../api/types';
import {CAPTURED_NO_LLM_STREAM} from './captured.fixture';
import {
  CITE_PATTERN,
  buildHistory,
  cleanHeading,
  cleanScope,
  finishTurn,
  foldersFromNotes,
  fragmentFromTurn,
  headingTarget,
  linkifyCitations,
  newTurn,
  noteFromTurn,
  parseCitations,
  parseCommand,
  parseThread,
  threadKey,
  readVoice,
  reduceFrame,
  relScore,
  sameScope,
  scopeChips,
  scopeFromParams,
  scopeToParams,
  serializeThread,
  shouldInstant,
  snippetProbe,
  speechText,
  stopTurn,
  failTurn,
  stripCitations,
  suggestQuestions,
  titleFromQuestion,
  withRo,
  type Turn,
  visibleSources,
} from './logic';

const sig = {vector: true, bm25: false, graph: false, temporal: false, rerank: false};
const src = (n: number, title = `노트 ${n}`): AskSource => ({n, path: `폴더/${title}.md`, title, heading: '', snippet: `${title} 내용`, score: 0.05, signals: sig});
const run = (frames: Array<AskFrame | Record<string, unknown>>, q = '질문'): Turn => frames.reduce<Turn>((t, f) => reduceFrame(t, f), newTurn(q, {}, 'id', 0));

describe('captured /api/ask/stream (no answer model)', () => {
  it('parses the real server bytes into a no-model turn with highlighted sources', () => {
    const p = new SSEParser();
    // feed it in awkward chunks, as a network would
    const frames: AskFrame[] = [];
    for (let i = 0; i < CAPTURED_NO_LLM_STREAM.length; i += 97) frames.push(...parseJSONFrames<AskFrame>(p.push(CAPTURED_NO_LLM_STREAM.slice(i, i + 97))));
    frames.push(...parseJSONFrames<AskFrame>(p.end()));
    expect(frames).toHaveLength(2);
    expect('sources' in frames[0]).toBe(true);
    expect(frames[1]).toEqual({done: true, answer: '', cited: [], no_llm: true});

    const t = finishTurn(frames.reduce<Turn>((acc, f) => reduceFrame(acc, f), newTurn('전세 보증금', {folder: '법'})));
    expect(t.status).toBe('no_llm');
    expect(t.sources.map((s) => s.n)).toEqual([1, 2, 3, 4]);
    expect(t.sources[0].title).toBe('전세보증금 반환보증(HUG)');
    expect(t.sources[0].heading).toBe('');
    expect(t.sources[0].snippet).toContain('');
    expect(t.answer).toBe('');
    expect(t.cited).toEqual([]);
    // a no-model turn is never sent back as history
    expect(buildHistory([t])).toEqual([]);
  });
});

describe('reduceFrame', () => {
  it('streams sources → deltas → done, with cited from the done frame', () => {
    const t = run([{sources: [src(1), src(2), src(3)]}, {delta: '첫 줄 [3]'}, {delta: ' 그리고 [1]'}, {done: true, answer: '첫 줄 [3] 그리고 [1]', cited: [1, 3], model: 'm', seconds: 1.5}]);
    expect(t.status).toBe('done');
    expect(t.answer).toBe('첫 줄 [3] 그리고 [1]');
    expect(t.cited).toEqual([1, 3]);
    expect(t.model).toBe('m');
    expect(t.seconds).toBe(1.5);
  });

  it('derives cited numbers live while streaming', () => {
    const t = run([{sources: [src(1), src(2)]}, {delta: '내용 [2]'}, {delta: ', 또 [9]'}]);
    expect(t.status).toBe('streaming');
    expect(t.cited).toEqual([2]);
  });

  it('keeps the accumulated deltas when done.answer is empty', () => {
    const t = run([{sources: [src(1)]}, {delta: '부분 답 [1]'}, {done: true, answer: '', cited: []}]);
    expect(t.status).toBe('done');
    expect(t.answer).toBe('부분 답 [1]');
    expect(t.cited).toEqual([1]);
  });

  it('lets a non-empty done.answer override the deltas', () => {
    const t = run([{sources: []}, {delta: '틀린'}, {done: true, answer: '최종', cited: []}]);
    expect(t.answer).toBe('최종');
  });

  it('no_llm with no sources is a no-model turn with zero sources (the UI says “nothing found”)', () => {
    const t = run([{sources: []}, {done: true, answer: '', cited: [], no_llm: true}]);
    expect(t.status).toBe('no_llm');
    expect(t.sources).toEqual([]);
  });

  it('error frame ends the turn and later frames are ignored', () => {
    const t = run([{sources: [src(1)]}, {error: '모델 오류'}, {delta: '늦은 조각'}]);
    expect(t.status).toBe('error');
    expect(t.error).toBe('모델 오류');
    expect(t.answer).toBe('');
  });

  it('ignores unknown frames and malformed sources', () => {
    const t = run([{ping: 1}, {sources: [null, {n: 2}, {path: 'a.md'}]}]);
    expect(t.sources).toHaveLength(1);
    expect(t.sources[0]).toMatchObject({path: 'a.md', title: 'a', n: 3});
  });

  it('finishTurn: a stream that closed without done/error', () => {
    expect(finishTurn(run([{sources: [src(1)]}])).status).toBe('error');
    const partial = finishTurn(run([{sources: [src(1)]}, {delta: '반쯤 [1]'}]));
    expect(partial.status).toBe('done');
    expect(partial.cited).toEqual([1]);
  });

  it('failTurn records why, so a missing route can show the server-update state', () => {
    const t = failTurn(run([{sources: []}]), '없음', 'unavailable');
    expect(t).toMatchObject({status: 'error', error: '없음', errorKind: 'unavailable'});
    expect(parseThread(serializeThread([t]))[0].errorKind).toBe('unavailable');
  });

  it('stopTurn keeps the partial answer without an error', () => {
    const t = stopTurn(run([{sources: [src(1)]}, {delta: '반쯤'}]));
    expect(t.status).toBe('stopped');
    expect(t.answer).toBe('반쯤');
    expect(t.error).toBeUndefined();
    // stopping a finished turn changes nothing
    const done = run([{done: true, answer: 'x', cited: []}]);
    expect(stopTurn(done)).toBe(done);
  });
});

describe('citations', () => {
  it('parses single and grouped markers, not wikilinks, links or task boxes', () => {
    expect(parseCitations('a [1] b [2, 3] c [[4]] d [5](http://x) e [x] f [1]')).toEqual([1, 2, 3]);
    expect(parseCitations('a [7] [1]', new Set([1, 2]))).toEqual([1]);
  });
  it('strips and linkifies', () => {
    expect(stripCitations('핵심입니다 [1]. 또 [2, 3]')).toBe('핵심입니다. 또');
    expect(linkifyCitations('핵심 [1] 그리고 [9]', [src(1, '민법')])).toBe('핵심 ([[폴더/민법|민법]]) 그리고 [9]');
  });
  it('reaches Astryx Markdown inline plugins when no sources map is passed', () => {
    const html = renderToStaticMarkup(
      createElement(Markdown, {
        children: '내용 [1] 그리고 [[노트]] **굵게 [2, 3]** [4](https://example.com)',
        inlinePlugins: [{pattern: new RegExp(CITE_PATTERN.source, 'g'), render: (m: RegExpMatchArray, key: string) => createElement('cite', {key}, m[1])}],
      }),
    );
    expect(html).toContain('<cite>1</cite>');
    expect(html).toContain('<cite>2, 3</cite>');
    expect(html).not.toContain('<cite>4</cite>');
    expect(html).toContain('[[노트]]');
  });
});

describe('buildHistory', () => {
  const done = (q: string, a: string): Turn => ({...newTurn(q, {}, q, 0), status: 'done', answer: a});
  it('sends only completed answers, alternating user/assistant', () => {
    const turns: Turn[] = [
      done('첫 질문', '첫 답'),
      {...newTurn('모델 없음', {}), status: 'no_llm'},
      {...newTurn('멈춤', {}), status: 'stopped', answer: '반쯤'},
      {...newTurn('실패', {}), status: 'error', error: 'x'},
      done('둘째', '둘째 답'),
    ];
    expect(buildHistory(turns)).toEqual([
      {role: 'user', content: '첫 질문'},
      {role: 'assistant', content: '첫 답'},
      {role: 'user', content: '둘째'},
      {role: 'assistant', content: '둘째 답'},
    ]);
  });
  it('keeps the newest turns and clips long text', () => {
    const turns = Array.from({length: 9}, (_, i) => done(`q${i}`, 'a'.repeat(3000)));
    const h = buildHistory(turns, 3, 100);
    expect(h).toHaveLength(6);
    expect(h[0].content).toBe('q6');
    expect(h[1].content.length).toBe(100);
  });
});

describe('scope', () => {
  it('reads and writes URL params, dropping junk dates and empty keys', () => {
    const s = scopeFromParams(new URLSearchParams('q=x&folder=법&tag=전세&after=2026-01-01&before=어제&type='));
    expect(s).toEqual({folder: '법', tag: '전세', after: '2026-01-01'});
    expect(scopeToParams(s)).toEqual({folder: '법', tag: '전세', type: null, after: '2026-01-01', before: null});
    expect(cleanScope({folder: '  ', after: '2026-11'})).toEqual({after: '2026-11'});
    expect(sameScope({folder: 'a'}, {folder: 'a', tag: ''})).toBe(true);
  });
  it('labels chips in Korean', () => {
    expect(scopeChips({folder: '법', tag: '전세', type: 'decision', before: '2026-12-01'}).map((c) => c.label)).toEqual([
      '폴더 법',
      '#전세',
      '종류 결정',
      '2026-12-01 이전',
    ]);
  });
  it('lists folders and parent folders from note paths', () => {
    expect(foldersFromNotes([{path: '법/민법/a.md'}, {path: 'b.md'}, {path: '회의/c.md'}])).toEqual(['법', '법/민법', '회의']);
  });
});

describe('small helpers', () => {
  it('instant search threshold', () => {
    expect(shouldInstant('')).toBe(false);
    expect(shouldInstant('a')).toBe(false);
    expect(shouldInstant('법')).toBe(true);
    expect(shouldInstant('ㅈㅅ')).toBe(true);
    expect(shouldInstant('/검색 x')).toBe(false);
  });
  it('headings: hide empty, synthetic and repeated titles', () => {
    expect(cleanHeading('민법 전세권', '')).toBeNull();
    expect(cleanHeading('민법 전세권', '↩ context')).toBeNull();
    expect(cleanHeading('민법 전세권', '민법 전세권')).toBeNull();
    expect(cleanHeading('민법 전세권', '민법 전세권 > 효력 > 대항력')).toBe('효력 › 대항력');
    expect(headingTarget('민법 전세권 > 효력')).toBe('효력');
    expect(headingTarget('↩ context')).toBeNull();
  });
  it('snippet probe strips marks and ellipses', () => {
    expect(snippetProbe('…반환보증은 전세보증금을 돌려')).toBe('반환보증은 전세보증금을 돌');
    expect(snippetProbe('…')).toBeNull();
    expect(snippetProbe('#법령 #전세사기 깡통전세는 주택의')).toBe('깡통전세는 주택의');
    expect(snippetProbe('- 전세권은 물권이므로')).toBe('전세권은 물권이므로');
  });
  it('relative score', () => {
    expect(relScore(0.0131, [0.0131, 0.0065])).toBe(1);
    expect(relScore(0.0065, [0.013, 0.0065])).toBeCloseTo(0.5);
    expect(relScore(1, [])).toBe(0);
  });
  it('picks 로/으로 by the last syllable', () => {
    expect(withRo('전세 보증금')).toBe('‘전세 보증금’으로');
    expect(withRo('전세')).toBe('‘전세’로');
    expect(withRo('서울')).toBe('‘서울’로');
    expect(withRo('2027')).toBe('‘2027’로');
    expect(withRo('2026')).toBe('‘2026’으로');
    expect(withRo('hello')).toBe('‘hello’로');
  });
  it('slash commands', () => {
    expect(parseCommand('질문')).toBeNull();
    expect(parseCommand('/검색 전세')).toEqual({kind: 'search', q: '전세'});
    expect(parseCommand('/기억 환불은 비동기 큐')).toEqual({kind: 'remember', text: '환불은 비동기 큐'});
    expect(parseCommand('/기억')).toEqual({kind: 'help'});
    expect(parseCommand('/뭐지')).toEqual({kind: 'help'});
  });
  it('titles and saved bodies', () => {
    expect(titleFromQuestion('  전세 보증금은\n어떻게 돌려받지?? ')).toBe('전세 보증금은 어떻게 돌려받지');
    const t: Turn = {...newTurn('보증금?', {}), status: 'done', answer: '돌려받습니다 [1].', cited: [1], sources: [src(1, '민법'), src(2, '기타')]};
    expect(noteFromTurn(t)).toBe('> 질문: 보증금?\n\n돌려받습니다 ([[폴더/민법|민법]]).\n\n## 근거\n- [[폴더/민법|민법]]');
    expect(fragmentFromTurn(t)).toBe('돌려받습니다 ([[폴더/민법|민법]]).');
  });
  it('speech text has no markdown or citations', () => {
    expect(speechText('## 요약\n- **핵심**은 [[a|에이]]입니다 [1].\n\n`code`')).toBe('요약\n핵심은 에이입니다.\ncode');
  });
  it('voice from 설정 storage', () => {
    expect(readVoice('m2', ['f4', 'm2'], 'f4')).toBe('m2');
    expect(readVoice('"M2"', ['f4', 'm2'], 'f4')).toBe('m2');
    expect(readVoice('gone', ['f4', 'm2'], 'f4')).toBe('f4');
    expect(readVoice(null, [], null)).toBeUndefined();
  });
});

describe('thread persistence', () => {
  it('round-trips and turns a live turn into stopped', () => {
    const live = reduceFrame(newTurn('q', {tag: '법'}, 'a', 1), {sources: [src(1)]});
    const back = parseThread(serializeThread([live]));
    expect(back).toHaveLength(1);
    expect(back[0].status).toBe('stopped');
    expect(back[0].scope).toEqual({tag: '법'});
    expect(back[0].sources[0].n).toBe(1);
  });
  it('survives garbage', () => {
    expect(parseThread('{')).toEqual([]);
    expect(parseThread('{"a":1}')).toEqual([]);
    expect(parseThread('[1, {"id": "x"}]')).toEqual([]);
  });
  it('keys the saved thread by vault', () => {
    expect(threadKey('C:/Users/me/vault')).toBe('lemory.ask.thread:c:/users/me/vault');
    expect(threadKey('C:\\Users\\me\\vault\\')).toBe(threadKey('C:/Users/me/vault'));
    expect(threadKey('/home/a/notes')).not.toBe(threadKey('/home/a/other'));
    expect(threadKey('')).toBeNull();
    expect(threadKey(undefined)).toBeNull();
  });
});

describe('suggestQuestions', () => {
  const note = (title: string, mtime: number, path = `${title}.md`, snippet = '내용'): NoteRow => ({path, title, tags: [], mtime, chunks: 1, links_out: 0, links_in: 0, hits: 0, last_hit: 0, snippet});
  it('builds questions from recent notes and tags, skipping dailies and bases', () => {
    const qs = suggestQuestions(
      [note('오래된', 1), note('최근', 9), note('2026-12-04', 10, '일지/2026-12-04.md'), note('Albums', 11, 'Notes/Albums.md', '!Albums.base'), note('중간', 5)],
      [{tag: 'categories', count: 21}, {tag: '법', count: 3}, {tag: 'music/genres', count: 1}],
    );
    expect(qs[0]).toBe('‘최근’에 뭐라고 적어 뒀지?');
    expect(qs[1]).toBe('중간, 핵심만 정리해 줘');
    expect(qs).toContain('#법 관련해서 정리한 내용은?');
    expect(qs.length).toBeLessThanOrEqual(4);
  });
  it('is empty for an empty vault', () => {
    expect(suggestQuestions([], [])).toEqual([]);
  });
});

describe('visibleSources', () => {
  const row = (n: number, path: string, snippet: string) => ({n, path, snippet});
  it('folds a same-note row with the same excerpt, keeps numbers and cited rows', () => {
    const src = [row(1, 'a.md', '원인: 풀 고갈'), row(2, 'b.md', 'x'), row(3, 'a.md', '원인: 풀 고갈'), row(4, 'a.md', '다른 부분')];
    expect(visibleSources(src).map((s) => s.n)).toEqual([1, 2, 4]);
    expect(visibleSources(src, [3]).map((s) => s.n)).toEqual([1, 2, 3, 4]);
  });
});

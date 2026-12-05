import {describe, expect, it} from 'vitest';
import type {LemoryEvent, RecallFragment} from '../../api/types';
import {
  consolidateMessage,
  dedupeByPath,
  eventLabel,
  forgetErrorText,
  fromRecall,
  goneFromEvents,
  groupByDay,
  isTruthy,
  nextOffset,
  parseTrail,
  skillsMessage,
  stripTitle,
  stripTrail,
  trashName,
  typeLabel,
} from './logic';

const ts = (y: number, m: number, d: number, h = 12) => new Date(y, m - 1, d, h).getTime() / 1000;

describe('consolidateMessage', () => {
  it('says nothing to promote when there are no atoms', () => {
    expect(consolidateMessage({atoms: 0, scenes_created: [], scenes_updated: [], absorbed_into_existing: null, persona: null, used_llm: true})).toBe('승격할 새 기억이 없어요');
  });
  it('reports counts, persona and the no-LLM fallback', () => {
    expect(
      consolidateMessage({atoms: 7, scenes_created: ['a'], scenes_updated: ['b', 'c'], absorbed_into_existing: null, persona: 'p.md', used_llm: false}),
    ).toBe('아톰 7건 → 장면 1개 생성 · 2개 갱신 · 페르소나 갱신 (LLM 없이 규칙으로 정리)');
    expect(consolidateMessage({atoms: 2, scenes_created: [], scenes_updated: ['x'], absorbed_into_existing: null, persona: null, used_llm: true})).toBe(
      '아톰 2건 → 장면 0개 생성 · 1개 갱신',
    );
  });
});

describe('skillsMessage', () => {
  it('treats an empty result as normal', () => {
    expect(skillsMessage([])).toBe('새로 추출된 스킬이 없어요');
    expect(skillsMessage(['스킬/a.md', '스킬/b.md'])).toBe('스킬 2개를 새로 추출했어요');
  });
});

describe('trashName', () => {
  it('takes the bare file name of moved_to', () => {
    expect(trashName('.trash/선호 짧은 답변 2.md')).toBe('선호 짧은 답변 2.md');
    expect(trashName('a.md')).toBe('a.md');
  });
});

describe('forgetErrorText', () => {
  it('explains the human-note refusal', () => {
    expect(forgetErrorText("refusing: not a Lemory-generated note (no 'lemory_generated: true' marker).")).toMatch(/직접 쓴 노트/);
    expect(forgetErrorText('no such note: a.md')).toBe('이미 없는 노트예요');
    expect(forgetErrorText('서버 오류')).toBe('서버 오류');
  });
});

describe('groupByDay', () => {
  it('buckets newest-first events by local day', () => {
    const ev: LemoryEvent[] = [
      {ts: ts(2026, 12, 4, 15), kind: 'search'},
      {ts: ts(2026, 12, 4, 9), kind: 'memory'},
      {ts: ts(2026, 12, 2, 20), kind: 'ask'},
    ];
    const g = groupByDay(ev);
    expect(g.map((x) => x.day)).toEqual(['2026-12-04', '2026-12-02']);
    expect(g[0].events).toHaveLength(2);
  });
});

describe('goneFromEvents', () => {
  it('uses the newest trash/restore per path', () => {
    const ev: LemoryEvent[] = [
      {ts: 5, kind: 'trash', path: 'a.md'},
      {ts: 4, kind: 'restore', path: 'b.md'},
      {ts: 3, kind: 'trash', path: 'b.md'},
      {ts: 2, kind: 'memory', path: 'c.md'},
    ];
    const gone = goneFromEvents(ev);
    expect([...gone]).toEqual(['a.md']);
  });
});

describe('fromRecall (legacy fallback)', () => {
  it('maps a recall fragment onto a row', () => {
    const r: RecallFragment = {path: 'memories/결정 a.md', type: 'decision', anchor: true, note: '결정: 웹 콘솔', case: '0.4', status: null, text: 'x'.repeat(300)};
    const row = fromRecall(r);
    expect(row).toMatchObject({path: 'memories/결정 a.md', title: '결정: 웹 콘솔', type: 'decision', anchor: true, case: '0.4', client: null, hits: null});
    expect(row.snippet.length).toBe(241);
  });
  it('falls back to the file name when the note title is missing', () => {
    const row = fromRecall({path: 'memories/사실 b.md', type: '', anchor: false, note: '', case: null, status: null, text: ''});
    expect(row.title).toBe('사실 b');
    expect(row.type).toBeNull();
  });
});

describe('trail', () => {
  const body = '본문 첫 줄\n\n## 변천\n- 2026-11-02 · 처음 기록\n- 2026-12-01 · 수정\n\n## 출처\n- [[a]]';
  it('parses newest first', () => {
    expect(parseTrail(body)).toEqual([
      {date: '2026-12-01', text: '수정'},
      {date: '2026-11-02', text: '처음 기록'},
    ]);
  });
  it('strips only the 변천 section', () => {
    expect(stripTrail(body)).toBe('본문 첫 줄\n\n## 출처\n- [[a]]');
    expect(stripTrail('a\n## 변천\n- 2026-01-01 · x')).toBe('a');
  });
});

describe('stripTitle', () => {
  it('drops only a leading H1', () => {
    expect(stripTitle('\n# 집 계약\n\n## 사실\n- a')).toBe('## 사실\n- a');
    expect(stripTitle('본문\n# 나중 제목')).toBe('본문\n# 나중 제목');
  });
});

describe('misc', () => {
  it('labels types and events, raw when unknown', () => {
    expect(typeLabel('episode')).toBe('세션');
    expect(typeLabel('belief')).toBe('믿음');
    expect(eventLabel('trash')).toBe('되돌림');
    expect(eventLabel('weird')).toBe('weird');
  });
  it('reads frontmatter flags', () => {
    expect(isTruthy('true')).toBe(true);
    expect(isTruthy(true)).toBe(true);
    expect(isTruthy('false')).toBe(false);
    expect(isTruthy(undefined)).toBe(false);
  });
  it('pages until total or an empty page', () => {
    expect(nextOffset([{total: 120, items: new Array(50)}])).toBe(50);
    expect(nextOffset([{total: 60, items: new Array(50)}, {total: 60, items: new Array(10)}])).toBeUndefined();
    expect(nextOffset([{total: 99, items: new Array(8)}, {total: 99, items: []}])).toBeUndefined();
  });
  it('dedupes by path', () => {
    expect(dedupeByPath([{path: 'a'}, {path: 'b'}, {path: 'a'}])).toEqual([{path: 'a'}, {path: 'b'}]);
  });
});

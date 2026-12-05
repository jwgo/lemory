import {describe, expect, it} from 'vitest';
import {
  buildGroups,
  dirtyKeys,
  initialWarm,
  onlyDirty,
  parseSection,
  pickVoice,
  planText,
  reduceWarm,
  reportText,
  roundFloat,
  selectOptions,
  SETTINGS_META,
  vectorIndexLabel,
} from './logic';

describe('settings logic', () => {
  it('parses the section param with a vault default', () => {
    expect(parseSection('model')).toBe('model');
    expect(parseSection('nope')).toBe('vault');
    expect(parseSection(null)).toBe('vault');
  });

  it('groups known tunables and puts unknown ones in 기타', () => {
    const g = buildGroups({provider: 'auto', rerank: false, daily_folder: '일지', some_ratio: 0.3, top_k: 8});
    expect(g.map((x) => x.title)).toEqual(['임베딩 · 모델', '질의 처리', '폴더 · 일지', '기타']);
    expect(g[0].flag).toContain('재시작');
    expect(g[2].rows.map((r) => r.name)).toEqual(['일지 폴더']);
    const extra = g[3].rows;
    expect(extra.map((r) => [r.key, r.type])).toEqual([
      ['some_ratio', 'num'],
      ['top_k', 'num'],
    ]);
  });

  it('covers every legacy key (plus the folder keys) exactly once', () => {
    const keys = SETTINGS_META.flatMap((g) => g.rows.map((r) => r.key));
    expect(new Set(keys).size).toBe(keys.length);
    expect(keys.length).toBe(34 + 3);
  });

  it('tracks dirty keys by string value', () => {
    const orig = {a: 1, b: true, c: 'x'};
    expect(dirtyKeys(orig, {a: 1, b: false})).toEqual(['b']);
    expect(dirtyKeys(orig, {a: '1' as unknown as number})).toEqual([]);
    expect(onlyDirty(orig, {a: 2, c: 'x', zzz: 1})).toEqual({a: 2});
  });

  it('keeps unexpected select values and rounds floats', () => {
    expect(selectOptions({key: 'p', name: 'p', desc: '', type: 'select', options: ['a', 'b']}, 'c')).toEqual(['a', 'b', 'c']);
    expect(roundFloat(0.1 + 0.05)).toBe(0.15);
  });

  it('formats index plans and reports', () => {
    const plan = {files_total: 10, to_process: 3, to_remove: 0, chunks_total: 40, embeds_needed: 12, est_seconds: 5, eta: '5초', rate_chunks_per_s: 8, rate_measured: false};
    expect(planText(plan)).toBe('노트 3개 · 청크 40개 (임베딩 필요 12개) · 예상 시간 5초 (기본값 추정 · 첫 실행 후 실측치로 보정됩니다)');
    expect(planText({...plan, rate_measured: true})).not.toContain('기본값');
    expect(reportText({added: 1, updated: 2, removed: 0, unchanged: 5, chunks: 3, embedded: 3, seconds: 1.234, error_count: 0, errors: []})).toBe(
      '색인 완료 · 추가 1 · 수정 2 · 삭제 0 (1.2초)',
    );
    expect(vectorIndexLabel('ivf-int8')).toContain('IVF');
    expect(vectorIndexLabel('exact')).toContain('정확 검색');
  });

  it('reduces warm-up frames', () => {
    let s = initialWarm();
    s = reduceWarm(s, {stage: 'brain', status: 'loading', msg: '준비 중'});
    s = reduceWarm(s, {stage: 'brain', status: 'ready'});
    s = reduceWarm(s, {stage: 'stt', status: 'skip', msg: 'No module'});
    s = reduceWarm(s, {stage: 'done'});
    expect(s.brain.status).toBe('ready');
    expect(s.stt).toEqual({status: 'skip', msg: 'No module'});
    expect(s.tts.status).toBe('idle');
  });

  it('picks a stored voice only when still offered', () => {
    expect(pickVoice('M2', ['F1', 'M2'], 'F1')).toBe('M2');
    expect(pickVoice('"M2"', ['F1', 'M2'], 'F1')).toBe('M2');
    expect(pickVoice('X', ['F1'], 'F1')).toBe('F1');
    expect(pickVoice(null, [], 'f4')).toBe('f4');
    expect(pickVoice(null, ['f1', 'f4'], 'F4')).toBe('f4');
    expect(pickVoice(null, ['f1', 'f2'], 'zz')).toBe('f1');
  });
});

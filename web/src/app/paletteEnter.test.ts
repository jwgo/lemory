import {describe, expect, it} from 'vitest';
import {pickEnterTarget, type EnterState} from './paletteEnter';

const rows = (...ids: string[]) => ids.map((value) => ({value}));
const base: EnterState = {typed: '', committed: '', highlightedIndex: -1, selectable: [], instant: null};

describe('palette Enter', () => {
  it('runs the highlighted row', () => {
    expect(pickEnterTarget({...base, typed: '설정', committed: '설정', highlightedIndex: 1, selectable: rows('a', 'b')})).toBe('b');
  });

  it('runs the first row right after the results for the typed text arrive', () => {
    expect(pickEnterTarget({...base, typed: '처음 시작', committed: '처음 시작', selectable: rows('act:onboarding', 'ask:처음 시작')})).toBe(
      'act:onboarding',
    );
  });

  it('runs the instant row while the server suggestions are still loading', () => {
    // the list on screen still belongs to the previous query
    const s = {...base, typed: '처음 시작', committed: '처음', selectable: rows('ask:처음'), instant: {query: '처음 시작', id: 'act:onboarding'}};
    expect(pickEnterTarget(s)).toBe('act:onboarding');
  });

  it('never runs a row that belongs to another query', () => {
    expect(pickEnterTarget({...base, typed: '처음 시작', committed: '처음', selectable: rows('ask:처음'), instant: {query: '처음', id: 'ask:처음'}})).toBeNull();
  });

  it('does nothing on an empty query without a highlight, and skips disabled rows', () => {
    expect(pickEnterTarget({...base, selectable: rows('nav:today')})).toBeNull();
    expect(pickEnterTarget({...base, typed: 'x', committed: 'x', selectable: [{value: 'a', disabled: true}, {value: 'b'}]})).toBe('b');
  });
});

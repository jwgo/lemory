/** Hangul-aware string helpers (chosung search, josa-free normalisation). */

const CHO = [
  'ㄱ', 'ㄲ', 'ㄴ', 'ㄷ', 'ㄸ', 'ㄹ', 'ㅁ', 'ㅂ', 'ㅃ', 'ㅅ',
  'ㅆ', 'ㅇ', 'ㅈ', 'ㅉ', 'ㅊ', 'ㅋ', 'ㅌ', 'ㅍ', 'ㅎ',
] as const;
const SYL_START = 0xac00;
const SYL_END = 0xd7a3;

export function isSyllable(ch: string): boolean {
  const c = ch.charCodeAt(0);
  return c >= SYL_START && c <= SYL_END;
}

export function isChosungChar(ch: string): boolean {
  return (CHO as readonly string[]).includes(ch);
}

/** '회의록 2026' → 'ㅎㅇㄹ 2026' (non-syllables pass through). */
export function toChosung(s: string): string {
  let out = '';
  for (const ch of s) {
    if (isSyllable(ch)) out += CHO[Math.floor((ch.charCodeAt(0) - SYL_START) / 588)];
    else out += ch;
  }
  return out;
}

/** True when the query is made only of initial consonants (and spaces). */
export function isChosungQuery(q: string): boolean {
  const t = q.replace(/\s+/g, '');
  return t.length > 0 && [...t].every(isChosungChar);
}

export function normalize(s: string): string {
  return s.normalize('NFC').toLowerCase().replace(/\s+/g, '');
}

/**
 * Does `title` match `query`, treating each consonant-only query char as
 * "a syllable starting with that consonant"? Handles pure chosung (ㅎㅇㄹ),
 * mixed (회ㅇㄹ), and ordinary substrings. Spacing is ignored.
 * Returns the match kind or null.
 */
export function hangulMatch(title: string, query: string): 'prefix' | 'substring' | 'chosung' | null {
  const t = normalize(title);
  const q = normalize(query);
  if (!q) return null;
  if (t.startsWith(q)) return 'prefix';
  if (t.includes(q)) return 'substring';
  const tc = [...t];
  const qc = [...q];
  if (!qc.some(isChosungChar)) return null;
  outer: for (let i = 0; i + qc.length <= tc.length; i++) {
    for (let j = 0; j < qc.length; j++) {
      const a = tc[i + j];
      const b = qc[j];
      if (isChosungChar(b)) {
        if (!(a === b || (isSyllable(a) && toChosung(a) === b))) continue outer;
      } else if (a !== b) continue outer;
    }
    return 'chosung';
  }
  return null;
}

/** Josa (particle) for a word: 을/를, 이/가, 은/는, 와/과, 으로/로. */
export function josa(word: string, pair: '을/를' | '이/가' | '은/는' | '와/과' | '으로/로'): string {
  const last = word.trim().slice(-1);
  if (!last) return pair.split('/')[1];
  const code = last.charCodeAt(0);
  let hasBatchim: boolean;
  if (isSyllable(last)) {
    const jong = (code - SYL_START) % 28;
    if (pair === '으로/로' && jong === 8) return word + '로'; // ㄹ 받침 + 로
    hasBatchim = jong !== 0;
  } else if (/[0-9]/.test(last)) {
    hasBatchim = '013678'.includes(last);
  } else {
    hasBatchim = /[lmnr]$/i.test(last);
  }
  const [a, b] = pair.split('/');
  return word + (hasBatchim ? a : b);
}

/**
 * Snippet highlight convention: matched query terms are wrapped in the
 * private-use characters U+E000 (start) and U+E001 (end).
 */
export const HL_START = '';
export const HL_END = '';

export interface Segment {
  text: string;
  hit: boolean;
}

/** Split a snippet into plain/hit segments; tolerant of unbalanced marks. */
export function splitHighlights(s: string | null | undefined): Segment[] {
  if (!s) return [];
  const out: Segment[] = [];
  let buf = '';
  let hit = false;
  const flush = () => {
    if (buf) {
      const last = out[out.length - 1];
      if (last && last.hit === hit) last.text += buf;
      else out.push({text: buf, hit});
    }
    buf = '';
  };
  for (const ch of s) {
    if (ch === HL_START) {
      flush();
      hit = true;
    } else if (ch === HL_END) {
      flush();
      hit = false;
    } else buf += ch;
  }
  flush();
  return out;
}

/** The snippet with the marks removed (for tooltips, aria, clipboard). */
export function stripHighlights(s: string | null | undefined): string {
  return (s ?? '').replace(/[]/g, '');
}

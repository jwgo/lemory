/**
 * What Enter runs in the command palette. Astryx clears the highlight on every
 * keystroke and only re-highlights on arrow keys, so Enter right after typing
 * used to do nothing. Rule: the highlighted row if there is one; otherwise the
 * first row of the list for exactly what is typed: the committed results when
 * they match the input, else the instant (local) rows built synchronously for
 * that text while the server suggestions are still in flight.
 */
export interface EnterState {
  /** text in the input right now */
  typed: string;
  /** query the shown results belong to */
  committed: string;
  highlightedIndex: number;
  selectable: ReadonlyArray<{value: string; disabled?: boolean}>;
  /** first instant row computed for a query, before its server answer */
  instant: {query: string; id: string} | null;
}

export function pickEnterTarget(s: EnterState): string | null {
  const hl = s.selectable[s.highlightedIndex];
  if (s.highlightedIndex >= 0 && hl && !hl.disabled) return hl.value;
  const q = s.typed.trim();
  if (!q) return null;
  if (s.committed.trim() === q) return s.selectable.find((i) => !i.disabled)?.value ?? null;
  if (s.instant && s.instant.query === q) return s.instant.id;
  return null;
}

/** Page-level bare-letter shortcuts (j/k/a/e/x …) that cooperate with the global keys. */
import {useEffect, useRef} from 'react';
import {isBareShortcut, isComposing, shortcutLetter} from '../lib/ime';

/**
 * Calls `handler(letter, e)` for bare keys on the page. Never fires while typing,
 * while a Hangul syllable is composing, while a dialog is open, or as the second
 * key of the global `G x` go-to chord. Return true from the handler to consume
 * the key (preventDefault, so the global handler leaves it alone).
 */
export function usePageKeys(active: boolean, handler: (letter: string | null, e: KeyboardEvent) => boolean | void) {
  const ref = useRef(handler);
  useEffect(() => {
    ref.current = handler;
  });
  useEffect(() => {
    if (!active) return;
    let gAt = 0;
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || isComposing(e) || !isBareShortcut(e)) return;
      if (document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]')) return;
      const letter = shortcutLetter(e);
      const now = performance.now();
      if (letter === 'g' && !e.shiftKey) {
        gAt = now;
        return;
      }
      if (gAt && now - gAt < 900) {
        gAt = 0;
        return;
      }
      gAt = 0;
      if (ref.current(letter, e) === true) e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [active]);
}

/** Data loading and the shared keyboard hook for the review screen. */
import {useQuery} from '@tanstack/react-query';
import {useCallback, useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import {isBareShortcut, isComposing, shortcutLetter} from '../../lib/ime';
import {fromLegacy, fromReview, readDismissed, writeDismissed, type ReviewData} from './model';

export const REVIEW_KEY = ['review', 'data'] as const;
export const LINKS_KEY = ['review', 'links'] as const;

/** GET /api/review, or the three older endpoints on a server that predates it. */
export async function loadReview(): Promise<ReviewData> {
  try {
    return fromReview(await api.review());
  } catch (e) {
    // older server (route missing) or a broken aggregate (5xx): the parts may still work
    if (!(e instanceof ApiError && (e.unavailable || e.status >= 500))) throw e;
    const settled = await Promise.allSettled([api.pending(), api.conflicts(0.75, 20), api.drift()]);
    return fromLegacy(settled, e);
  }
}

export function useReviewData() {
  return useQuery({queryKey: REVIEW_KEY, queryFn: loadReview, retry: 1, refetchOnWindowFocus: false});
}

export function useLinkSuggestions() {
  return useQuery({queryKey: LINKS_KEY, queryFn: () => api.suggestLinks(12), retry: 1, refetchOnWindowFocus: false});
}

/**
 * One window keydown listener for a queue. The handler gets the layout-free
 * letter (`j` even with the Hangul layout on) and returns true when it used
 * the key. Never fires while typing, composing, with modifiers, under an open
 * dialog, or as the second key of the global `G x` go-to chord.
 */
export function useQueueKeys(active: boolean, handler: (e: KeyboardEvent, letter: string | null) => boolean) {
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
        return; // second key of the global go-to chord
      }
      gAt = 0;
      if (ref.current(e, letter)) e.preventDefault();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [active]);
}

/** True when Space/Enter on this target already means "activate it". */
export function isActivatable(t: EventTarget | null): boolean {
  if (!(t instanceof Element)) return false;
  return !!t.closest('button, a[href], [role="button"], [role="tab"], [role="link"], summary, input, select, textarea');
}

/** Move keyboard focus to a row and keep it visible. */
export function focusRow(container: HTMLElement | null, index: number) {
  const el = container?.querySelector<HTMLElement>(`[data-row="${index}"]`);
  if (!el) return;
  el.focus({preventScroll: true});
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  el.scrollIntoView({block: 'nearest', behavior: reduce ? 'auto' : 'smooth'});
}

/** Keys hidden for this browser session (sessionStorage), shared by a tab and its count badge. */
export function useDismissed(storageKey: string) {
  const [set, setSet] = useState<Set<string>>(() => readDismissed(storageKey));
  const add = useCallback(
    (k: string) =>
      setSet((s) => {
        const n = new Set(s).add(k);
        writeDismissed(storageKey, n);
        return n;
      }),
    [storageKey],
  );
  const clear = useCallback(() => {
    const n = new Set<string>();
    writeDismissed(storageKey, n);
    setSet(n);
  }, [storageKey]);
  return {set, add, clear};
}
export type Dismissed = ReturnType<typeof useDismissed>;

export const CONFLICTS_STORE = 'lemory.review.dismissed.conflicts';
export const LINKS_STORE = 'lemory.review.dismissed.links';

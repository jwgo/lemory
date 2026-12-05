/** Global overlay state (palette, capture, shortcut sheet) and app-wide keys. */
import {useEffect, useSyncExternalStore} from 'react';
import {isComposing, isEditableTarget, isMod, shortcutLetter} from '../lib/ime';
import {cycleMode} from './prefs';
import {href, navigate, parseHash, type RouteName} from './router';

type Overlay = 'palette' | 'capture' | 'shortcuts' | 'newNote' | 'onboarding';
interface UIState {
  palette: boolean;
  capture: boolean;
  shortcuts: boolean;
  newNote: boolean;
  onboarding: boolean;
  newNoteTitle: string;
}

let state: UIState = {palette: false, capture: false, shortcuts: false, newNote: false, onboarding: false, newNoteTitle: ''};
const subs = new Set<() => void>();
const set = (patch: Partial<UIState>) => {
  state = {...state, ...patch};
  subs.forEach((s) => s());
};

export const ui = {
  open(o: Overlay, opts?: {title?: string}) {
    set({palette: false, capture: false, shortcuts: false, newNote: false, onboarding: false, [o]: true, newNoteTitle: opts?.title ?? ''});
  },
  close(o: Overlay) {
    set({[o]: false});
  },
  toggle(o: Overlay) {
    if (state[o]) ui.close(o);
    else ui.open(o);
  },
};

export function useUI(): UIState {
  return useSyncExternalStore(
    (cb) => {
      subs.add(cb);
      return () => subs.delete(cb);
    },
    () => state,
  );
}

const GO: Record<string, RouteName> = {t: 'today', i: 'inbox', n: 'notes', a: 'ask', r: 'review', m: 'memory', g: 'graph', s: 'settings'};
const ORDER: RouteName[] = ['today', 'inbox', 'notes', 'ask', 'review', 'memory', 'graph', 'settings'];

/**
 * ⌘/Ctrl+K palette · ⌘/Ctrl+J capture · ? shortcuts · g then a letter to go ·
 * Alt+1…8 to go · / to ask · ⇧⌘L theme. Bare keys never fire while typing or
 * while a Hangul syllable is being composed.
 */
export function useGlobalKeys(): void {
  useEffect(() => {
    let gAt = 0;
    const onKey = (e: KeyboardEvent) => {
      if (isComposing(e)) return;
      const letter = shortcutLetter(e);
      if (isMod(e) && !e.altKey && letter === 'k') {
        e.preventDefault();
        ui.toggle('palette');
        return;
      }
      if (isMod(e) && !e.altKey && letter === 'j') {
        e.preventDefault();
        ui.toggle('capture');
        return;
      }
      if (isMod(e) && e.shiftKey && letter === 'l') {
        e.preventDefault();
        cycleMode();
        return;
      }
      if (e.altKey && !isMod(e) && letter && /^[1-8]$/.test(letter)) {
        e.preventDefault();
        navigate(href(ORDER[Number(letter) - 1]));
        return;
      }
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || isEditableTarget(e.target)) return;
      if (document.querySelector('dialog[open]')) return;
      if (e.key === '?' || (e.shiftKey && e.code === 'Slash')) {
        e.preventDefault();
        ui.toggle('shortcuts');
        return;
      }
      if (e.key === '/' || (!e.shiftKey && e.code === 'Slash')) {
        e.preventDefault();
        if (parseHash(location.hash).name !== 'ask') navigate(href('ask'));
        return;
      }
      const now = performance.now();
      if (letter === 'g' && !e.shiftKey && now - gAt > 900) {
        gAt = now;
        return;
      }
      if (gAt && now - gAt < 900 && letter && GO[letter]) {
        e.preventDefault();
        gAt = 0;
        navigate(href(GO[letter]));
        return;
      }
      gAt = 0;
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);
}

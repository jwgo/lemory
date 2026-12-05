/** Persisted UI preferences (localStorage), observable from React. */
import {useSyncExternalStore} from 'react';

export type Mode = 'light' | 'dark' | 'system';
export type Density = 'comfortable' | 'compact';

const listeners = new Set<() => void>();

function read<T extends string>(key: string, fallback: T, allowed: readonly T[]): T {
  try {
    const v = localStorage.getItem(key) as T | null;
    return v && allowed.includes(v) ? v : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, v: string): void {
  try {
    localStorage.setItem(key, v);
  } catch {
    /* private mode: keep it for this session only */
  }
  listeners.forEach((l) => l());
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  const onStorage = (e: StorageEvent) => e.key?.startsWith('lemory.') && cb();
  window.addEventListener('storage', onStorage);
  return () => {
    listeners.delete(cb);
    window.removeEventListener('storage', onStorage);
  };
}

const MODES = ['light', 'dark', 'system'] as const;
const DENSITIES = ['comfortable', 'compact'] as const;

export const getMode = () => read<Mode>('lemory.mode', 'system', MODES);
export const setMode = (m: Mode) => write('lemory.mode', m);
export const getDensity = () => read<Density>('lemory.density', 'comfortable', DENSITIES);
export const setDensity = (d: Density) => write('lemory.density', d);

export function useMode(): Mode {
  return useSyncExternalStore(subscribe, getMode, () => 'system');
}
export function useDensity(): Density {
  return useSyncExternalStore(subscribe, getDensity, () => 'comfortable');
}

const darkQuery = typeof window !== 'undefined' ? window.matchMedia('(prefers-color-scheme: dark)') : null;
function subscribeScheme(cb: () => void): () => void {
  darkQuery?.addEventListener('change', cb);
  return () => darkQuery?.removeEventListener('change', cb);
}

/** The mode actually drawn: the saved choice, or the OS scheme under 'system'. */
export function useResolvedMode(): 'light' | 'dark' {
  const mode = useMode();
  const sysDark = useSyncExternalStore(subscribeScheme, () => Boolean(darkQuery?.matches), () => false);
  return mode === 'system' ? (sysDark ? 'dark' : 'light') : mode;
}

export function cycleMode(): Mode {
  const order: Mode[] = ['light', 'dark', 'system'];
  const next = order[(order.indexOf(getMode()) + 1) % order.length];
  setMode(next);
  return next;
}

export const MODE_LABEL: Record<Mode, string> = {light: '밝게', dark: '어둡게', system: '시스템 설정 따르기'};

/** Small JSON store for things like saved views. */
export function readJSON<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}
export function writeJSON(key: string, v: unknown): void {
  write(key, JSON.stringify(v));
}

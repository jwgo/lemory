/**
 * Hash router: `#/notes/법/민법 전세권.md?mode=edit`. The server needs no SPA
 * fallback and deep links survive reloads.
 */
import {useSyncExternalStore} from 'react';

export const ROUTES = ['today', 'inbox', 'notes', 'ask', 'review', 'memory', 'graph', 'settings'] as const;
export type RouteName = (typeof ROUTES)[number];

export interface Route {
  name: RouteName;
  /** Path after the route name, decoded (e.g. a note path). */
  rest: string;
  params: URLSearchParams;
}

/** Legacy console routes keep working as bookmarks. */
const ALIASES: Record<string, RouteName> = {
  overview: 'today', knowledge: 'notes', search: 'ask', assistant: 'ask', health: 'review',
};

export function parseHash(hash: string): Route {
  const h = hash.replace(/^#\/?/, '');
  const [pathPart, query = ''] = h.split('?');
  const segs = pathPart.split('/');
  let name = (segs.shift() ?? '') as string;
  if (ALIASES[name]) name = ALIASES[name];
  const rest = segs
    .map((s) => {
      try {
        return decodeURIComponent(s);
      } catch {
        return s;
      }
    })
    .join('/');
  return {
    name: (ROUTES as readonly string[]).includes(name) ? (name as RouteName) : 'today',
    rest,
    params: new URLSearchParams(query),
  };
}

export function href(name: RouteName, rest = '', params?: Record<string, string | null | undefined>): string {
  const path = rest ? '/' + rest.split('/').map(encodeURIComponent).join('/') : '';
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params ?? {})) if (v) q.set(k, v);
  const qs = q.toString();
  return `#/${name}${path}${qs ? `?${qs}` : ''}`;
}

export function noteHref(path: string, mode?: 'edit'): string {
  return href('notes', path, {mode});
}

export function navigate(to: string, replace = false, force = false): void {
  if (location.hash === to) return;
  if (!force && isBlocked(to)) return;
  if (replace) history.replaceState(null, '', to);
  else history.pushState(null, '', to);
  settled = location.hash;
  notify();
}

// ------------------------------------------------------------ leave guards

/**
 * A screen with unsaved work registers a guard. It gets the target hash and
 * returns true to stop the navigation (it then asks the user and calls
 * `navigate(to, false, true)` itself). Covers navigate(), in-app links, and
 * back/forward or a typed address (the old address is put back).
 */
export type LeaveGuard = (to: string) => boolean;
const guards = new Set<LeaveGuard>();
let settled = typeof location === 'undefined' ? '' : location.hash;

function isBlocked(to: string): boolean {
  for (const g of guards) if (g(to)) return true;
  return false;
}

function onLinkClick(e: MouseEvent) {
  if (!guards.size || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const a = (e.target as Element | null)?.closest?.('a[href^="#"]') as HTMLAnchorElement | null;
  if (!a || (a.target && a.target !== '_self')) return;
  const to = a.getAttribute('href') ?? '';
  if (to !== location.hash && isBlocked(to)) e.preventDefault();
}

function onHistory() {
  const to = location.hash;
  if (to === settled) return;
  if (guards.size && isBlocked(to)) {
    history.pushState(null, '', settled); // stay; the guard asks first
    return;
  }
  settled = to;
}

if (typeof window !== 'undefined') {
  // registered before any React subscriber, so a blocked change is undone first
  window.addEventListener('popstate', onHistory);
  window.addEventListener('hashchange', onHistory);
  document.addEventListener('click', onLinkClick, true);
}

export function addLeaveGuard(g: LeaveGuard): () => void {
  guards.add(g);
  return () => guards.delete(g);
}

const subs = new Set<() => void>();
function notify() {
  subs.forEach((s) => s());
}
function subscribe(cb: () => void) {
  subs.add(cb);
  window.addEventListener('hashchange', cb);
  window.addEventListener('popstate', cb);
  return () => {
    subs.delete(cb);
    window.removeEventListener('hashchange', cb);
    window.removeEventListener('popstate', cb);
  };
}

let lastHash = '';
let lastRoute: Route = parseHash('');
function snapshot(): Route {
  if (location.hash !== lastHash) {
    lastHash = location.hash;
    lastRoute = parseHash(lastHash);
  }
  return lastRoute;
}

export function useRoute(): Route {
  return useSyncExternalStore(subscribe, snapshot, snapshot);
}

/** Update query params on the current route without a new history entry. */
export function setParams(patch: Record<string, string | null>): void {
  const r = snapshot();
  const p = new URLSearchParams(r.params);
  for (const [k, v] of Object.entries(patch)) {
    if (v === null || v === '') p.delete(k);
    else p.set(k, v);
  }
  navigate(href(r.name, r.rest, Object.fromEntries(p)), true);
}

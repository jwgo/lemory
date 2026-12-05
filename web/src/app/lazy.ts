/**
 * Code-split screens and overlays that survive a stopped server. The chunks are
 * served by the Lemory server itself, so an import can fail while it is down:
 * retry with backoff instead of surfacing a crash, and warm every chunk on idle
 * after first paint so most of them are already in memory before any outage.
 */
import {lazy, type ComponentType, type LazyExoticComponent} from 'react';

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const loaders: Array<() => Promise<unknown>> = [];

async function serverUp(): Promise<boolean> {
  try {
    const r = await fetch('./health', {cache: 'no-store'});
    return r.ok;
  } catch {
    return false;
  }
}

async function withRetry<T>(load: () => Promise<T>): Promise<T> {
  for (let i = 0; ; i++) {
    try {
      return await load();
    } catch (e) {
      // the server answers but the chunk is gone: lemory was updated while this
      // tab was open, so the page itself is stale. Reload once (not in a loop).
      if (await serverUp()) {
        const last = Number(sessionStorage.getItem('lemory.staleReload') ?? 0);
        if (Date.now() - last > 30_000) {
          sessionStorage.setItem('lemory.staleReload', String(Date.now()));
          location.reload();
          await wait(10_000);
        }
        throw e;
      }
      // server down: keep waiting (~5 minutes), then let the error boundary offer a reload
      if (i >= 60) throw e;
      await wait(Math.min(500 * 2 ** i, 5_000));
    }
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function lazyRetry<C extends ComponentType<any>>(load: () => Promise<{default: C}>): LazyExoticComponent<C> {
  loaders.push(load);
  return lazy(() => withRetry(load));
}

/** Warm all registered chunks once the browser is idle; `then` runs after they settle. */
export function preloadChunks(then?: () => void): void {
  const run = () => {
    void Promise.allSettled(loaders.map((l) => l())).then(() => then?.());
  };
  const ric = (window as unknown as {requestIdleCallback?: (cb: () => void, o?: {timeout: number}) => number}).requestIdleCallback;
  if (ric) ric(run, {timeout: 4_000});
  else setTimeout(run, 2_000);
}

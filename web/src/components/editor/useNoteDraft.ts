/**
 * The editing buffer for one note: load once, autosave, conflict flow, offline
 * retry and leave-flush. Shared by 오늘 (daily note) and 노트.
 *
 * Rules that keep typing safe:
 * - The buffer is seeded once per path. Background refetches (watcher, index
 *   done, reconnect) only replace it when it is clean and the file really
 *   changed on disk; while dirty they never touch it.
 * - Saves send `expect_mtime`; a 409 parks the buffer in `conflict` until the
 *   user picks 다시 불러오기 or 덮어쓰기.
 * - A save that fails because the server is gone stays dirty and is retried
 *   when the connection returns.
 * - `ensure` (daily note) runs at most once; text typed before it resolves is
 *   merged into what the server created.
 */
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useCallback, useEffect, useRef, useState} from 'react';
import {api, ApiError} from '../../api/client';
import type {RawNote} from '../../api/types';
import {useOnline} from '../../app/server';

export type DraftStatus = 'loading' | 'missing' | 'clean' | 'dirty' | 'saving' | 'saved' | 'offline' | 'conflict' | 'error';

export interface NoteDraft {
  path: string | null;
  content: string;
  status: DraftStatus;
  mtime: number | null;
  /** Load error other than "missing" (e.g. server update needed). */
  loadError: unknown;
  saveError: unknown;
  isDirty: boolean;
  setContent: (next: string) => void;
  saveNow: () => Promise<void>;
  reload: () => Promise<void>;
  overwrite: () => Promise<void>;
  /** Bumped when the buffer was replaced from disk (the editor should take the new text). */
  revision: number;
}

interface Options {
  /** Create the note on first edit (daily note). Must return the created file. */
  ensure?: () => Promise<{path: string; mtime: number}>;
  /** Combine the freshly created file with what the user typed meanwhile. */
  merge?: (created: string, typed: string) => string;
  delay?: number;
  enabled?: boolean;
}

const isMissing = (e: unknown) => e instanceof ApiError && e.status === 404 && !e.unavailable;
const isOffline = (e: unknown) => e instanceof ApiError && e.status === 0;
const isConflict = (e: unknown) => e instanceof ApiError && e.status === 409;

export function useNoteDraft(path: string | null, opts: Options = {}): NoteDraft {
  const {ensure, merge, delay = 1500, enabled = true} = opts;
  const qc = useQueryClient();
  const online = useOnline();
  const raw = useQuery({
    queryKey: ['raw', path],
    queryFn: () => api.raw(path as string),
    enabled: enabled && !!path,
    retry: (n, e) => !isMissing(e) && !(e instanceof ApiError && e.status >= 400) && n < 2,
    staleTime: 5_000,
  });

  const [content, setContentState] = useState('');
  const [status, setStatus] = useState<DraftStatus>('loading');
  const [saveError, setSaveError] = useState<unknown>(null);
  const [revision, setRevision] = useState(0);
  const buf = useRef('');
  const saved = useRef<string | null>(null); // last text known to be on disk
  const mtime = useRef<number | null>(null);
  const seededFor = useRef<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const inflight = useRef<Promise<void> | null>(null);
  const again = useRef(false);
  const ensuring = useRef<Promise<{path: string; mtime: number}> | null>(null);
  const exists = useRef(true);
  const statusRef = useRef<DraftStatus>('loading');
  const pathRef = useRef(path);
  pathRef.current = path;

  const setS = (s: DraftStatus) => {
    statusRef.current = s;
    setStatus(s);
  };

  const replaceBuffer = useCallback((text: string, m: number | null) => {
    buf.current = text;
    saved.current = text;
    mtime.current = m;
    setContentState(text);
    setRevision((r) => r + 1);
  }, []);

  // seed once per path; afterwards only adopt real disk changes while clean
  useEffect(() => {
    if (!path) return;
    if (seededFor.current !== path) {
      if (raw.data && raw.data.path === path) {
        seededFor.current = path;
        exists.current = true;
        replaceBuffer(raw.data.content, raw.data.mtime);
        setS('clean');
      } else if (raw.isError && isMissing(raw.error)) {
        seededFor.current = path;
        exists.current = false;
        replaceBuffer('', null);
        setS('missing');
      }
      return;
    }
    const d: RawNote | undefined = raw.data;
    if (!d || d.path !== path) return;
    exists.current = true;
    const clean = buf.current === saved.current && !inflight.current;
    if (clean && d.content !== saved.current && (mtime.current == null || d.mtime > mtime.current + 1e-3)) {
      replaceBuffer(d.content, d.mtime);
      setS('clean');
    } else if (clean && d.content === saved.current && d.mtime > (mtime.current ?? 0)) {
      mtime.current = d.mtime;
    }
  }, [path, raw.data, raw.isError, raw.error, replaceBuffer]);

  const doSave = useCallback(
    async (force = false): Promise<void> => {
      const p = pathRef.current;
      // only ever save a buffer that was seeded from this path
      if (!p || seededFor.current !== p) return;
      if (inflight.current) {
        again.current = true;
        return inflight.current;
      }
      if (statusRef.current === 'conflict' && !force) return;
      if (buf.current === saved.current && !force) return;
      const run = (async () => {
        try {
          setS('saving');
          let target = p;
          if (!exists.current && ensure) {
            ensuring.current ??= ensure();
            const created = await ensuring.current;
            target = created.path; // the server decides the real daily path
            const fresh = await api.raw(created.path);
            const typed = buf.current;
            const merged = merge ? merge(fresh.content, typed) : typed || fresh.content;
            exists.current = true;
            mtime.current = fresh.mtime;
            buf.current = merged;
            setContentState(merged);
            setRevision((r) => r + 1);
          }
          const text = buf.current;
          const r = await api.save(target, text, force ? null : mtime.current);
          exists.current = true;
          saved.current = text;
          mtime.current = r.mtime;
          setSaveError(null);
          qc.setQueryData<RawNote>(['raw', target], {path: target, content: text, mtime: r.mtime, level: 'L2'});
          void qc.invalidateQueries({queryKey: ['note', target]});
          setS(buf.current === text ? 'saved' : 'dirty');
        } catch (e) {
          setSaveError(e);
          if (isConflict(e)) setS('conflict');
          else if (isOffline(e)) setS('offline');
          else setS('error');
        }
      })();
      inflight.current = run;
      await run;
      inflight.current = null;
      if (again.current) {
        again.current = false;
        if (buf.current !== saved.current && statusRef.current !== 'conflict') await doSave();
      }
    },
    [ensure, merge, qc],
  );

  const setContent = useCallback(
    (next: string) => {
      if (next === buf.current) return;
      buf.current = next;
      setContentState(next);
      if (statusRef.current !== 'conflict' && statusRef.current !== 'offline') setS('dirty');
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void doSave(), delay);
    },
    [delay, doSave],
  );

  // retry parked saves when the server comes back
  useEffect(() => {
    if (online && statusRef.current === 'offline') void doSave();
  }, [online, doSave]);

  // flush on path change / unmount / page hide (keepalive survives navigation)
  useEffect(() => {
    const p = path;
    const flush = () => {
      // never write a buffer that was not seeded from this very file (an
      // unseeded buffer is '' and would wipe the note)
      if (!p || seededFor.current !== p) return;
      if (buf.current === saved.current || statusRef.current === 'conflict') return;
      if (!exists.current) {
        // not created yet (daily note): go through ensure + merge, but only while
        // this hook still points at p (unmount / pagehide, not a path switch)
        if (ensure && buf.current.trim() && pathRef.current === p) {
          window.clearTimeout(timer.current);
          void doSave();
        }
        return;
      }
      window.clearTimeout(timer.current);
      if (saved.current === null) return;
      void api.save(p, buf.current, mtime.current, true).catch(() => undefined);
      saved.current = buf.current;
    };
    const onHide = () => flush();
    window.addEventListener('pagehide', onHide);
    return () => {
      window.removeEventListener('pagehide', onHide);
      flush();
      if (pathRef.current !== p) window.clearTimeout(timer.current);
      seededFor.current = null;
      ensuring.current = null;
      exists.current = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path]);

  // warn before closing the tab with unsaved text that cannot be flushed
  useEffect(() => {
    const onBefore = (e: BeforeUnloadEvent) => {
      if (statusRef.current === 'conflict' || statusRef.current === 'offline' || statusRef.current === 'error') {
        e.preventDefault();
      }
    };
    window.addEventListener('beforeunload', onBefore);
    return () => window.removeEventListener('beforeunload', onBefore);
  }, []);

  const reload = useCallback(async () => {
    const p = pathRef.current;
    if (!p) return;
    const fresh = await api.raw(p);
    qc.setQueryData(['raw', p], fresh);
    replaceBuffer(fresh.content, fresh.mtime);
    setSaveError(null);
    setS('clean');
  }, [qc, replaceBuffer]);

  const overwrite = useCallback(async () => {
    setS('dirty');
    await doSave(true);
  }, [doSave]);

  const loadError = raw.isError && !isMissing(raw.error) ? raw.error : null;
  return {
    path,
    content,
    status: path && seededFor.current !== path && !loadError ? 'loading' : status,
    mtime: mtime.current,
    loadError,
    saveError,
    isDirty: content !== saved.current,
    setContent,
    saveNow: () => {
      window.clearTimeout(timer.current);
      return doSave();
    },
    reload,
    overwrite,
    revision,
  };
}

/** Short Korean label for a draft status, for the editor's save indicator. */
export function draftLabel(s: DraftStatus): string {
  switch (s) {
    case 'loading':
      return '불러오는 중…';
    case 'missing':
      return '아직 없는 노트';
    case 'dirty':
      return '고치는 중';
    case 'saving':
      return '저장하는 중…';
    case 'saved':
    case 'clean':
      return '저장됨';
    case 'offline':
      return '연결되면 저장해요';
    case 'conflict':
      return '다른 곳에서 바뀜';
    case 'error':
      return '저장하지 못함';
  }
}

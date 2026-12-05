/** Small hooks for the 노트 screen: media query, persisted pane layout, saved views, mutations. */
import {useQueryClient} from '@tanstack/react-query';
import {useCallback, useEffect, useState, useSyncExternalStore, type DragEvent} from 'react';
import {api, ApiError} from '../../api/client';
import type {NoteDetail} from '../../api/types';
import {readJSON, writeJSON} from '../../app/prefs';
import {useNotify} from '../../components/common';
import {basename} from '../../lib/obsidian';
import {clampWidth, parseViews, trashName, VIEWS_KEY, type SavedView} from './logic';

export const DRAG_TYPE = 'text/lemory-path';

/** Start dragging a note row (drop it on a folder to move it). */
export function startNoteDrag(e: DragEvent, path: string) {
  e.dataTransfer.setData(DRAG_TYPE, path);
  e.dataTransfer.setData('text/plain', path);
  e.dataTransfer.effectAllowed = 'move';
}

/** A 404 with a server detail means "this note is not indexed (yet)", not a missing route. */
export function notIndexed(e: unknown): boolean {
  return e instanceof ApiError && e.status === 404 && !e.unavailable;
}

export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(query);
      m.addEventListener('change', cb);
      return () => m.removeEventListener('change', cb);
    },
    () => window.matchMedia(query).matches,
    () => false,
  );
}

export const LEFT_W = [260, 200, 440] as const;
export const RIGHT_W = [320, 260, 560] as const;
const PANES_KEY = 'lemory.notes.panes';

export interface Panes {
  left: number;
  right: number;
  rail: boolean;
}

function initialPanes(): Panes {
  const saved = readJSON<Partial<Panes> | null>(PANES_KEY, null);
  // the legacy console stored the tree column under lemory.knw
  const legacy = readJSON<{tree?: number} | null>('lemory.knw', null);
  return {
    left: clampWidth(saved?.left ?? legacy?.tree, LEFT_W),
    right: clampWidth(saved?.right, RIGHT_W),
    rail: saved?.rail ?? true,
  };
}

export function usePanes(): [Panes, (patch: Partial<Panes>, persist?: boolean) => void] {
  const [panes, setPanes] = useState<Panes>(initialPanes);
  const update = useCallback((patch: Partial<Panes>, persist = true) => {
    setPanes((p) => {
      const next = {...p, ...patch};
      if (persist) {
        try {
          localStorage.setItem(PANES_KEY, JSON.stringify(next));
        } catch {
          /* private mode */
        }
      }
      return next;
    });
  }, []);
  return [panes, update];
}

/** Saved views in the legacy `lemory.views` shape, synced across tabs. */
export function useSavedViews(): [SavedView[], (next: SavedView[]) => void] {
  const [views, setViews] = useState<SavedView[]>(() => parseViews(readJSON<unknown>(VIEWS_KEY, [])));
  useEffect(() => {
    const onStorage = (e: StorageEvent) => {
      if (e.key === VIEWS_KEY) setViews(parseViews(readJSON<unknown>(VIEWS_KEY, [])));
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);
  const save = useCallback((next: SavedView[]) => {
    setViews(next);
    writeJSON(VIEWS_KEY, next);
  }, []);
  return [views, save];
}

/** Note mutations with toasts and cache refresh. Callers settle the open draft first. */
export function useNoteMutations() {
  const qc = useQueryClient();
  const notify = useNotify();

  const refresh = useCallback(
    (...paths: string[]) => {
      for (const p of paths) {
        qc.removeQueries({queryKey: ['raw', p], exact: true});
        qc.removeQueries({queryKey: ['note', p], exact: true});
      }
      for (const k of ['notes', 'titles', 'tags', 'trash', 'overview', 'graph', 'mentions', 'related', 'today', 'inbox']) {
        void qc.invalidateQueries({queryKey: [k]});
      }
    },
    [qc],
  );

  /** Move/rename. Returns the new path, or null when it failed (already toasted). */
  const move = useCallback(
    async (src: string, dst: string, failMsg: string): Promise<string | null> => {
      try {
        const r = await api.rename(src, dst);
        refresh(src, r.renamed);
        return r.renamed;
      } catch (e) {
        notify.error(e, failMsg);
        return null;
      }
    },
    [notify, refresh],
  );

  const restore = useCallback(
    async (name: string): Promise<string | null> => {
      try {
        const r = await api.restore(name);
        refresh(r.restored);
        notify.ok(`‘${basename(r.restored)}’ 노트를 되살렸어요`);
        return r.restored;
      } catch (e) {
        notify.error(e, '되살리지 못했어요');
        return null;
      }
    },
    [notify, refresh],
  );

  /** Move to the vault's .trash with an undo toast. */
  const trash = useCallback(
    async (path: string, onRestored?: (p: string) => void): Promise<boolean> => {
      try {
        const r = await api.remove(path);
        refresh(path);
        notify.ok(`‘${basename(path)}’ 노트를 휴지통으로 옮겼어요`, {
          label: '되돌리기',
          run: () => void restore(trashName(r.moved_to)).then((p) => p && onRestored?.(p)),
        });
        return true;
      } catch (e) {
        notify.error(e, '휴지통으로 옮기지 못했어요');
        return false;
      }
    },
    [notify, refresh, restore],
  );

  const purge = useCallback(
    async (name: string): Promise<boolean> => {
      try {
        await api.purge(name);
        void qc.invalidateQueries({queryKey: ['trash']});
        notify.ok(`‘${name.replace(/\.md$/i, '')}’ 노트를 완전히 지웠어요`);
        return true;
      } catch (e) {
        notify.error(e, '완전히 지우지 못했어요');
        return false;
      }
    },
    [notify, qc],
  );

  /** Put a note in (or take it out of) the 복습 queue. Older servers only know "put in". */
  const track = useCallback(
    async (path: string, on = true) => {
      try {
        const r = await api.track(path, on);
        const tracked = typeof r?.tracked === 'boolean' ? r.tracked : on;
        qc.setQueryData<NoteDetail>(['note', path], (d) => (d && 'tracked' in d ? {...d, tracked, due: tracked ? d.due : null} : d));
        void qc.invalidateQueries({queryKey: ['note', path]});
        void qc.invalidateQueries({queryKey: ['review']});
        void qc.invalidateQueries({queryKey: ['today']});
        notify.ok(
          tracked
            ? `‘${basename(path)}’ 노트를 복습에 넣었어요. 복습 화면에서 때맞춰 다시 보여 드릴게요.`
            : `‘${basename(path)}’ 노트를 복습에서 뺐어요.`,
        );
      } catch (e) {
        notify.error(e, on ? '복습에 넣지 못했어요' : '복습에서 빼지 못했어요');
      }
    },
    [notify, qc],
  );

  return {move, trash, restore, purge, track, refresh};
}

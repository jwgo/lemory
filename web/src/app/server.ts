/** Server connection, index progress and system info, shared app-wide. */
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../api/client';

/** 'online' | 'offline' (server stopped / network drop), with auto-recovery. */
export function useConnection(): {online: boolean; recovered: number} {
  const qc = useQueryClient();
  const health = useQuery({
    queryKey: ['health'],
    queryFn: api.health,
    refetchInterval: (q) => (q.state.status === 'error' ? 3_000 : 10_000),
    refetchIntervalInBackground: false,
    retry: false,
  });
  const offline = health.isError && health.error instanceof ApiError && health.error.status === 0;
  const was = useRef(false);
  const [recovered, setRecovered] = useState(0);
  useEffect(() => {
    if (offline) was.current = true;
    else if (was.current && health.isSuccess) {
      was.current = false;
      // the server is back: everything on screen may be stale
      void qc.invalidateQueries();
      setRecovered((n) => n + 1);
    }
  }, [offline, health.isSuccess, qc]);
  // a failing fetch anywhere also triggers a quick health probe
  useEffect(() => {
    const onOnline = () => void health.refetch();
    window.addEventListener('online', onOnline);
    return () => window.removeEventListener('online', onOnline);
  }, [health]);
  return {online: !offline, recovered};
}

/** Read-only view of the shared health probe (no recovery side effects). */
export function useOnline(): boolean {
  const health = useQuery({queryKey: ['health'], queryFn: api.health, retry: false, refetchInterval: (q) => (q.state.status === 'error' ? 3_000 : 10_000)});
  return !(health.isError && health.error instanceof ApiError && health.error.status === 0);
}

export function useSystem() {
  return useQuery({queryKey: ['system'], queryFn: api.system, staleTime: 60_000, retry: false});
}

/** Live index progress; polls fast while indexing and refreshes data when done. */
export function useIndexProgress() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ['index-progress'],
    queryFn: api.indexProgress,
    refetchInterval: (s) => (s.state.data?.state === 'indexing' ? 1_200 : 20_000),
    retry: false,
  });
  const prev = useRef<string | undefined>(undefined);
  useEffect(() => {
    const st = q.data?.state;
    if (prev.current === 'indexing' && st && st !== 'indexing') {
      void qc.invalidateQueries({predicate: (x) => x.queryKey[0] !== 'index-progress'});
    }
    prev.current = st;
  }, [q.data?.state, qc]);
  return q.data ?? null;
}

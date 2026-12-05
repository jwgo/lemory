/** Note-title suggestions: `/api/suggest` (chosung-aware), falling back to `/api/titles` + local match. */
import type {QueryClient} from '@tanstack/react-query';
import {hangulMatch} from '../lib/hangul';
import {api, ApiError} from './client';

export interface NoteSuggestion {
  path: string;
  title: string;
  match?: string;
}

const RANK = {prefix: 0, substring: 1, chosung: 2} as const;

export async function suggestNotes(qc: QueryClient, q: string, k = 10, signal?: AbortSignal): Promise<NoteSuggestion[]> {
  const query = q.trim();
  if (query) {
    try {
      const res = await api.suggest(query, k, signal);
      return res.items;
    } catch (e) {
      if (signal?.aborted) throw e;
      if (!(e instanceof ApiError)) throw e;
    }
  }
  const ts = await qc.fetchQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000});
  if (!query) return ts.titles.slice(0, k);
  return ts.titles
    .map((t) => ({...t, match: hangulMatch(t.title, query)}))
    .filter((t): t is NoteSuggestion & {match: keyof typeof RANK} => t.match !== null)
    .sort((a, b) => RANK[a.match] - RANK[b.match] || a.title.length - b.title.length)
    .slice(0, k);
}

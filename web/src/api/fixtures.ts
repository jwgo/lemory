/**
 * LEMORY_DEV_FIXTURE: development-only stand-ins for contract §3–4 routes
 * that the local server has not shipped yet. Loaded with a dynamic import
 * behind import.meta.env.DEV, so production builds never contain this file.
 * Where possible they derive from existing endpoints so screens show the
 * vault's real content.
 */
import {hangulMatch} from '../lib/hangul';
import {todayISO, parseISODate, WEEKDAYS} from '../lib/dates';
import {splitFrontmatter} from '../lib/obsidian';
import type * as T from './types';

const sig = (v: Partial<T.Signals> = {}): T.Signals => ({vector: true, bm25: false, graph: false, temporal: false, rerank: false, ...v});
const now = () => Date.now() / 1000;

let notesCache: T.NoteRow[] | null = null;
async function notes(): Promise<T.NoteRow[]> {
  if (!notesCache) notesCache = (await (await fetch('/api/notes')).json()) as T.NoteRow[];
  return notesCache;
}

function mark(text: string, q: string): string {
  const terms = q.split(/\s+/).filter((t) => t.length > 0);
  let out = text;
  for (const t of terms) out = out.split(t).join(`${t}`);
  return out;
}

export function fixture(name: string, args?: unknown): unknown {
  switch (name) {
    case 'system':
      return (async () => {
        const o = await (await fetch('/api/overview')).json();
        const h = await (await fetch('/health')).json();
        const v = String(o.vault ?? '');
        return {
          version: h.version ?? '0.4.0-dev', python: '3.13', platform: 'win32', vault: v,
          vault_name: v.split(/[\\/]/).pop() ?? v, provider: o.provider ?? 'local', llm_model: null,
          embed_model: o.embed_model ?? '', embed_dim: 384,
          features: {llm: false, kiwi: false, reranker: false, stt: false, tts: false, hwp: true, mcp_http: true},
          folders: {daily: '일지', inbox: '받은함', memories: 'memories'},
        } satisfies T.SystemInfo;
      })();
    case 'today':
      return (async () => {
        const date = (args as string | undefined) ?? todayISO();
        const d = parseISODate(date) ?? new Date();
        const path = `일지/${date}.md`;
        const res = await fetch(`/api/raw?path=${encodeURIComponent(path)}`);
        const raw = res.ok ? ((await res.json()) as T.RawNote) : null;
        const ns = await notes();
        const pick = (i: number) => ns[i % Math.max(1, ns.length)];
        return {
          date, weekday: WEEKDAYS[d.getDay()],
          daily: {path, exists: Boolean(raw), content: raw?.content ?? '', mtime: raw?.mtime ?? null},
          briefing: {
            open_loops: [
              {kind: 'task', text: '보증보험 서류 제출 (임대차계약서 사본)', path: '법/전세 보증보험.md', title: '전세 보증보험', date: '2026-11-20'},
              {kind: 'task', text: '카카오톡 가져오기 QA 하기', path: '회의/회의록 2026-11.md', title: '회의록 2026-11', date: '2026-11-28'},
              {kind: 'error', text: '임베딩 캐시가 재색인 뒤에 비는 문제', path: 'memories/오류 임베딩 캐시.md', title: '오류: 임베딩 캐시', date: null},
              {kind: 'case', text: '0.4 릴리스: 웹 콘솔 QA 남음', path: 'memories/케이스 0.4.md', title: '0.4 릴리스', date: '2026-12-02'},
            ],
            on_this_day: [
              {path: '일지/2025-12-04.md', title: '2025-12-04', date: '2025-12-04', label: '1년 전', snippet: '작년 오늘, 처음으로 볼트를 만들었다.'},
              {path: '독서/독서 메모 - 생각에 관한 생각.md', title: '독서 메모 - 생각에 관한 생각', date: '2025-12-04', label: '1년 전', snippet: '시스템 1은 빠르고 직관적이며, 시스템 2는 느리고 신중하다.'},
              {path: '일지/2026-11-27.md', title: '2026-11-27', date: '2026-11-27', label: '1주 전', snippet: '일주일 전의 기록. 카너먼 책을 다시 꺼냈다.'},
            ],
            resurfaced: [
              {path: '독서/아주 작은 습관의 힘.md', title: '아주 작은 습관의 힘', snippet: '매일 1%씩 나아지면 1년 뒤 37배가 된다.', reason: '최근 본 ‘독서 메모 - 생각에 관한 생각’과 연결됨', last_seen_days: 176},
              {path: pick(3).path, title: pick(3).title, snippet: pick(3).snippet, reason: '이번 주 기록과 비슷한 내용', last_seen_days: 92},
            ],
            recent_ai_writes: [
              {path: 'memories/선호 답변 길이.md', title: '선호: 짧은 답변', client: 'claude-code', ts: now() - 3600 * 3},
            ],
            counts: {pending: 1, inbox: 2, review_due: 5, conflicts: 1},
            stats: {documents: ns.length, chunks: 249, links: 63, last_sync: now() - 600},
          },
        } satisfies T.TodayResponse;
      })();
    case 'inbox':
      return (async () => {
        const ns = (await notes()).filter((n) => n.path.startsWith('받은함/'));
        return {
          folder: '받은함',
          items: ns.map((n, i) => ({
            path: n.path, title: n.title, captured_at: now() - 3600 * (i + 2), source: i ? 'quick' : 'web',
            url: i ? null : 'https://www.inkandswitch.com/local-first/', snippet: n.snippet, chars: 180 + i * 40,
            suggest: {
              folder: i ? '법' : '독서', tags: i ? ['전세', '법'] : ['로컬우선'],
              links: i ? [{path: '법/전세 보증보험.md', title: '전세 보증보험', score: 0.78}] : [{path: '프로젝트/레모리 0.4.md', title: '레모리 0.4', score: 0.61}],
              duplicates: [],
            },
          })),
        } satisfies T.InboxResponse;
      })();
    case 'review':
      return (async () => {
        const [pending, conflicts, drift] = await Promise.all([
          fetch('/api/pending').then((r) => r.json()),
          fetch('/api/conflicts?limit=20').then((r) => r.json()),
          fetch('/api/drift').then((r) => r.json()),
        ]);
        const ns = await notes();
        const recall: T.RecallCard[] = ns.slice(0, 6).map((n, i) => ({
          path: n.path, title: n.title, kind: i % 3 ? 'note' : 'memory', type: i % 3 ? null : 'fact',
          snippet: n.snippet || '내용 미리보기가 없습니다', due: now() - 600, interval_days: [1, 3, 7][i % 3], reps: i % 4,
        }));
        return {
          counts: {approvals: pending.length, conflicts: conflicts.length, broken_links: drift.broken_wikilinks.length, recall: recall.length},
          approvals: pending, conflicts, drift, recall,
        } satisfies T.ReviewResponse;
      })();
    case 'memories': {
      const types: T.MemoriesResponse['types'] = {fact: 3, decision: 2, error: 1, preference: 2, procedure: 1, relation: 1, episode: 2, belief: 1};
      const items: T.MemoryItem[] = [
        ['선호: 짧은 답변', 'preference', '답변은 세 문장 이내로, 근거 링크를 붙인다.', 'claude-code'],
        ['결정: 웹 콘솔은 Astryx', 'decision', '0.4 콘솔은 Astryx 디자인 시스템으로 다시 만든다.', 'cursor'],
        ['사실: 전세 계약 만기', 'fact', '현재 전세 계약 만기는 2027년 3월 31일이다.', 'claude-code'],
        ['오류: 임베딩 캐시', 'error', '전체 재색인 뒤 임베딩 캐시가 비는 문제. 원인 조사 중.', 'codex'],
        ['절차: 릴리스', 'procedure', '1) 테스트 2) 벤치 3) 태그 4) PyPI 업로드', 'claude-code'],
        ['믿음: 로컬 우선', 'belief', '개인 기억은 내 기기에 먼저 있어야 한다.', null],
        ['세션: 12월 3일 작업', 'episode', '받은함 분류 키보드 흐름을 설계했다.', 'claude-code'],
        ['관계: 지은 ↔ 디자인', 'relation', '지은이 콘솔 디자인 시안을 맡는다.', 'cursor'],
      ].map(([title, type, snippet, client], i) => ({
        path: `memories/${title}.md`, title: title as string, type: type as string, case: i === 3 ? '0.4 릴리스' : null, topic: null,
        status: type === 'error' ? 'open' : null, confidence: i % 2 ? 0.8 : null, anchor: i === 0, client: client as string | null,
        created: now() - 86400 * i, mtime: now() - 3600 * i, revisions: i === 2 ? 3 : 1, snippet: snippet as string, hits: 5 - (i % 5), last_hit: now() - 7200,
      }));
      const p = (args ?? {}) as {type?: string; q?: string};
      const filtered = items.filter((m) => (!p.type || m.type === p.type) && (!p.q || (m.title + m.snippet).includes(p.q)));
      return {total: filtered.length, types, items: filtered} satisfies T.MemoriesResponse;
    }
    case 'memory': {
      const path = String(args);
      return {
        path, title: path.split('/').pop()?.replace(/\.md$/, '') ?? path, type: 'fact',
        frontmatter: {type: 'fact', source: 'claude-code', confidence: 0.8},
        body: '현재 전세 계약 만기는 **2027년 3월 31일**이다.\n\n## 변천\n- 2026-11-02: 만기 2026년 12월로 기록\n- 2026-12-01: 연장 합의로 2027년 3월로 수정',
        revisions: [{date: '2026-12-01', text: '연장 합의로 2027년 3월로 수정'}, {date: '2026-11-02', text: '만기 2026년 12월로 기록'}],
        provenance: {client: 'claude-code', session: 's-1a2b', sources: [{path: '법/전세 보증보험.md', title: '전세 보증보험'}]},
        links_out: [{path: '법/민법 전세권.md', title: '민법 전세권', kind: 'wiki'}], links_in: [],
        scenes: [{path: 'memories/장면/집 계약.md', title: '집 계약'}],
      } satisfies T.MemoryDetail;
    }
    case 'graph':
      return (async () => {
        const p = (args ?? {}) as {focus?: string; limit?: number};
        const ns = await notes();
        if (p.limit && p.limit >= 2000 && new URLSearchParams(location.hash.split('?')[1] ?? '').get('synthetic') === '1') return synthetic(2000);
        const idx = new Map(ns.map((n, i) => [n.path, i]));
        const edges: T.GraphEdge[] = [];
        await Promise.all(
          ns.slice(0, 160).map(async (n) => {
            const r = await fetch(`/api/note?path=${encodeURIComponent(n.path)}`);
            if (!r.ok) return;
            const d = (await r.json()) as T.NoteDetail;
            for (const l of d.links_out) {
              const t = idx.get(l.path);
              if (t !== undefined) edges.push({s: idx.get(n.path)!, t, kind: (l.kind as T.GraphEdge['kind']) ?? 'wiki', w: l.weight ?? 1});
            }
          }),
        );
        let nodes: T.GraphNode[] = ns.map((n, i) => ({
          id: i, path: n.path, title: n.title, folder: n.path.includes('/') ? n.path.split('/')[0] : '',
          deg: n.links_in + n.links_out, tags: n.tags, kind: n.path.startsWith('일지/') ? 'daily' : n.path.startsWith('memories/') ? 'memory' : 'note',
        }));
        let es = edges;
        if (p.focus && idx.has(p.focus)) {
          const f = idx.get(p.focus)!;
          const keep = new Set([f]);
          for (const e of edges) if (e.s === f || e.t === f) keep.add(e.s === f ? e.t : e.s);
          nodes = nodes.filter((n) => keep.has(n.id));
          es = edges.filter((e) => keep.has(e.s) && keep.has(e.t));
        }
        return {nodes, edges: es, truncated: false, total_docs: ns.length} satisfies T.GraphResponse;
      })();
    case 'mentions':
      return (async () => {
        const d = (await (await fetch(`/api/note?path=${encodeURIComponent(String(args))}`)).json()) as T.NoteDetail;
        return {
          backlinks: d.links_in.map((l) => ({path: l.path, title: l.title, kind: l.kind === 'mention' ? 'mention' : 'wiki', snippets: [`… ${d.title}과 함께 읽으면 좋다.`]})),
          unlinked: [{path: '받은함/전세 관련 메모.md', title: '전세 관련 메모', snippets: [`${d.title.slice(0, 2)} 보증금 돌려받을 때 임차권등기명령도 알아둘 것.`]}],
        } satisfies T.Mentions;
      })();
    case 'note_view':
      return (async () => {
        const raw = (await (await fetch(`/api/raw?path=${encodeURIComponent(String(args))}`)).json()) as T.RawNote;
        const body = splitFrontmatter(raw.content).body.trim();
        const first = body.split('\n').find((l) => l.trim() && !l.startsWith('#')) ?? '';
        const heads = body.split('\n').filter((l) => /^#{1,3}\s/.test(l)).join('\n');
        return {
          path: raw.path, title: raw.path.split('/').pop()?.replace(/\.md$/, '') ?? raw.path,
          levels: {
            abstract: {text: first.slice(0, 160), tokens: Math.ceil(first.slice(0, 160).length / 2.2)},
            overview: {text: `${heads}\n\n${first}`, tokens: Math.ceil((heads.length + first.length) / 2.2)},
            full: {tokens: Math.ceil(body.length / 2.2)},
          },
        } satisfies T.NoteView;
      })();
    case 'search':
      return (async () => {
        const q = String(args);
        const t0 = performance.now();
        const hits = (await (await fetch(`/search?q=${encodeURIComponent(q)}&k=10&mode=fast`)).json()) as T.LegacyHit[];
        return {
          query: q, corrected: null, took_ms: Math.round((performance.now() - t0) * 10) / 10, mode: 'fast',
          hits: hits.map((h, i) => ({
            path: h.path, title: h.title, heading: h.heading, score: h.score, date: h.date, tags: [],
            snippet: mark((h.text ?? '').slice(0, 220), q), signals: sig({bm25: i % 2 === 0, graph: i === 1, temporal: Boolean(h.date) && i < 2}),
          })),
        } satisfies T.SearchResponse;
      })();
    case 'suggest':
      return (async () => {
        const q = String(args);
        const ts = ((await (await fetch('/api/titles')).json()) as {titles: Array<{title: string; path: string}>}).titles;
        const items: T.SuggestItem[] = [];
        for (const t of ts) {
          const m = hangulMatch(t.title, q);
          if (m) items.push({path: t.path, title: t.title, match: m, score: m === 'prefix' ? 0.95 : m === 'substring' ? 0.8 : 0.7});
        }
        return {items: items.sort((a, b) => b.score - a.score).slice(0, 8)};
      })();
    default:
      return undefined;
  }
}

function synthetic(n: number): T.GraphResponse {
  const folders = ['법', '회의', '독서', '프로젝트', '일지', '생활', 'memories', '받은함'];
  const nodes: T.GraphNode[] = [];
  const edges: T.GraphEdge[] = [];
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < n; i++) {
    const f = folders[Math.floor(rnd() * folders.length)];
    nodes.push({id: i, path: `${f}/노트 ${i}.md`, title: `노트 ${i}`, folder: f, deg: 0, tags: [], kind: f === '일지' ? 'daily' : f === 'memories' ? 'memory' : 'note'});
    const links = 1 + Math.floor(rnd() * 2);
    for (let k = 0; k < links && i > 0; k++) {
      const t = Math.floor(rnd() ** 2 * i);
      edges.push({s: i, t, kind: (['wiki', 'mention', 'entity', 'sem'] as const)[Math.floor(rnd() * 4)], w: 1});
      nodes[t].deg++;
      nodes[i].deg++;
    }
  }
  return {nodes, edges, truncated: false, total_docs: n};
}

export async function fakeAskStream(question: string, onFrame: (f: T.AskFrame) => void, signal?: AbortSignal): Promise<void> {
  const res = (await fixture('search', question)) as T.SearchResponse;
  const sources: T.AskSource[] = res.hits.slice(0, 5).map((h, i) => ({n: i + 1, path: h.path, title: h.title, heading: h.heading, snippet: h.snippet, score: h.score, signals: h.signals}));
  onFrame({sources});
  if (!sources.length) {
    onFrame({done: true, answer: '', cited: [], no_llm: true});
    return;
  }
  const answer = `볼트에서 찾은 내용을 정리하면 다음과 같습니다.\n\n- **${sources[0].title}**에 핵심 내용이 있습니다 [1].\n- 관련 맥락은 ${sources[1]?.title ?? '다른 노트'}에서 볼 수 있습니다 [2].\n\n> 개발용 가상 답변입니다. 서버에 \`/api/ask/stream\`이 생기면 실제 답변으로 바뀝니다.`;
  for (const piece of answer.match(/.{1,6}/gsu) ?? []) {
    if (signal?.aborted) throw new DOMException('aborted', 'AbortError');
    await new Promise((r) => setTimeout(r, 18));
    onFrame({delta: piece});
  }
  onFrame({done: true, answer, cited: [1, 2], model: 'dev-fixture', seconds: 1.2});
}

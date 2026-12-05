/**
 * Pure graph logic shared by the 그래프 page and the notes rail's LocalGraph:
 * building the drawable model from `/api/graph`, folder colour slots, node
 * radius, search ranking, view-transform maths, fit bounds and a uniform grid
 * for hit-testing. No DOM here, so it is unit-tested directly.
 */
import type {GraphResponse} from '../../api/types';
import {hangulMatch} from '../../lib/hangul';

export type EdgeKind = 'wiki' | 'mention' | 'entity' | 'sem';
export type NodeKind = 'note' | 'memory' | 'daily';

export const EDGE_KINDS: readonly EdgeKind[] = ['wiki', 'mention', 'entity', 'sem'];
export const EDGE_LABEL: Record<EdgeKind, string> = {
  wiki: '위키링크',
  mention: '언급',
  entity: '같은 개체',
  sem: '의미가 비슷함',
};
export const NODE_KIND_LABEL: Record<NodeKind, string> = {note: '노트', memory: '기억', daily: '일지'};

/** Astryx categorical data colours, in slot order. */
export const CATEGORICAL = ['blue', 'orange', 'purple', 'green', 'pink', 'cyan', 'red', 'teal', 'brown', 'indigo'] as const;
/** Colour slot meaning "neutral" (folders past the tenth, and the vault root). */
export const NEUTRAL = -1;

export interface GNode {
  /** Index in model.nodes. */
  i: number;
  id: number;
  path: string;
  title: string;
  folder: string;
  tags: string[];
  kind: NodeKind;
  /** Degree in the whole vault (server). */
  deg: number;
  /** Degree inside this subgraph. */
  local: number;
  r: number;
  /** Categorical slot 0..9 or NEUTRAL. */
  color: number;
  // d3-force fields
  x: number;
  y: number;
  vx?: number;
  vy?: number;
  fx?: number | null;
  fy?: number | null;
  index?: number;
}

export interface GEdge {
  source: GNode;
  target: GNode;
  kind: EdgeKind;
  w: number;
}

export interface FolderInfo {
  name: string;
  label: string;
  count: number;
  color: number;
}

export interface GraphModel {
  nodes: GNode[];
  edges: GEdge[];
  /** Neighbour indices per node. */
  adj: number[][];
  byPath: Map<string, GNode>;
  folders: FolderInfo[];
  focus: GNode | null;
  truncated: boolean;
  totalDocs: number;
  /** Node indices sorted by degree, highest first. */
  byDegree: number[];
  /** Edge kinds that occur, in legend order. */
  kinds: EdgeKind[];
}

export function radiusFor(deg: number): number {
  return Math.min(16, 3.2 + Math.sqrt(Math.max(0, deg)) * 1.5);
}

export function folderLabel(folder: string): string {
  return folder ? folder : '최상위';
}

function edgeKind(k: unknown): EdgeKind {
  return k === 'mention' || k === 'entity' || k === 'sem' ? k : 'wiki';
}

function nodeKind(k: unknown): NodeKind {
  return k === 'memory' || k === 'daily' ? k : 'note';
}

/** Turn the API response into simulation-ready nodes and edges. Never throws on odd input. */
export function buildModel(res: GraphResponse | null | undefined, focusPath?: string | null): GraphModel {
  const nodes: GNode[] = [];
  const byId = new Map<number, GNode>();
  const byPath = new Map<string, GNode>();
  for (const n of res?.nodes ?? []) {
    if (!n || byId.has(n.id) || typeof n.path !== 'string') continue;
    const node: GNode = {
      i: nodes.length,
      id: n.id,
      path: n.path,
      title: n.title || n.path.split('/').pop()?.replace(/\.md$/i, '') || n.path,
      folder: typeof n.folder === 'string' ? n.folder : n.path.includes('/') ? n.path.split('/')[0] : '',
      tags: Array.isArray(n.tags) ? n.tags : [],
      kind: nodeKind(n.kind),
      deg: Number.isFinite(n.deg) ? n.deg : 0,
      local: 0,
      r: 0,
      color: NEUTRAL,
      x: NaN,
      y: NaN,
    };
    nodes.push(node);
    byId.set(n.id, node);
    byPath.set(n.path, node);
  }

  const edges: GEdge[] = [];
  const seen = new Set<string>();
  const adjSets = nodes.map(() => new Set<number>());
  for (const e of res?.edges ?? []) {
    const s = byId.get(e?.s);
    const t = byId.get(e?.t);
    if (!s || !t || s === t) continue;
    const kind = edgeKind(e.kind);
    const key = s.i < t.i ? `${s.i}-${t.i}-${kind}` : `${t.i}-${s.i}-${kind}`;
    if (seen.has(key)) continue;
    seen.add(key);
    edges.push({source: s, target: t, kind, w: Number.isFinite(e.w) ? e.w : 1});
    adjSets[s.i].add(t.i);
    adjSets[t.i].add(s.i);
  }
  const adj = adjSets.map((s) => [...s]);

  const counts = new Map<string, number>();
  for (const n of nodes) {
    n.local = adj[n.i].length;
    n.r = radiusFor(Math.max(n.deg, n.local));
    counts.set(n.folder, (counts.get(n.folder) ?? 0) + 1);
  }
  const named = [...counts.entries()].filter(([f]) => f !== '').sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0], 'ko'));
  const folders: FolderInfo[] = named.map(([name, count], i) => ({name, label: folderLabel(name), count, color: i < CATEGORICAL.length ? i : NEUTRAL}));
  if (counts.has('')) folders.push({name: '', label: folderLabel(''), count: counts.get('')!, color: NEUTRAL});
  const slot = new Map(folders.map((f) => [f.name, f.color]));
  for (const n of nodes) n.color = slot.get(n.folder) ?? NEUTRAL;

  const byDegree = nodes.map((n) => n.i).sort((a, b) => nodes[b].deg - nodes[a].deg || nodes[b].local - nodes[a].local);
  const present = new Set(edges.map((e) => e.kind));
  return {
    nodes,
    edges,
    adj,
    byPath,
    folders,
    focus: focusPath ? (byPath.get(focusPath) ?? null) : null,
    truncated: Boolean(res?.truncated),
    totalDocs: Number.isFinite(res?.total_docs) ? (res!.total_docs as number) : nodes.length,
    byDegree,
    kinds: EDGE_KINDS.filter((k) => present.has(k)),
  };
}

/** Title search, Hangul/chosung aware: prefix, then substring, then chosung, then path; ties by degree. */
export function searchNodes(nodes: readonly GNode[], query: string, max = 200): GNode[] {
  const q = query.trim();
  if (!q) return [];
  const rank = {prefix: 0, substring: 1, chosung: 2} as const;
  const lowered = q.toLowerCase();
  const hits: Array<[GNode, number]> = [];
  for (const n of nodes) {
    const m = hangulMatch(n.title, q);
    if (m) hits.push([n, rank[m]]);
    else if (n.path.toLowerCase().includes(lowered)) hits.push([n, 3]);
  }
  hits.sort((a, b) => a[1] - b[1] || b[0].deg - a[0].deg || a[0].title.length - b[0].title.length);
  return hits.slice(0, max).map(([n]) => n);
}

// ------------------------------------------------------------------ view

/** screen = world * k + (x, y), in CSS pixels. */
export interface View {
  k: number;
  x: number;
  y: number;
}

export const MIN_K = 0.04;
export const MAX_K = 6;

export function clampK(k: number): number {
  return Math.min(MAX_K, Math.max(MIN_K, k));
}

export function toWorld(v: View, sx: number, sy: number): [number, number] {
  return [(sx - v.x) / v.k, (sy - v.y) / v.k];
}

/** Zoom by `factor` keeping the world point under (cx, cy) fixed on screen. */
export function zoomAt(v: View, factor: number, cx: number, cy: number): View {
  const k = clampK(v.k * factor);
  const r = k / v.k;
  return {k, x: cx - (cx - v.x) * r, y: cy - (cy - v.y) * r};
}

export interface Bounds {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export function nodeBounds(nodes: readonly GNode[]): Bounds | null {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const n of nodes) {
    if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) continue;
    if (n.x - n.r < x0) x0 = n.x - n.r;
    if (n.y - n.r < y0) y0 = n.y - n.r;
    if (n.x + n.r > x1) x1 = n.x + n.r;
    if (n.y + n.r > y1) y1 = n.y + n.r;
  }
  return x0 === Infinity ? null : {x0, y0, x1, y1};
}

/** A view that shows `b` inside a w×h viewport with `pad` CSS px of margin. */
export function fitView(b: Bounds | null, w: number, h: number, pad: number, maxK = 2): View {
  if (!b || w <= 0 || h <= 0) return {k: 1, x: w / 2, y: h / 2};
  const bw = Math.max(1, b.x1 - b.x0);
  const bh = Math.max(1, b.y1 - b.y0);
  const k = clampK(Math.min((w - 2 * pad) / bw, (h - 2 * pad) / bh, maxK));
  const cx = (b.x0 + b.x1) / 2;
  const cy = (b.y0 + b.y1) / 2;
  return {k, x: w / 2 - cx * k, y: h / 2 - cy * k};
}

// ------------------------------------------------------------------ hit-testing

/** Uniform grid over world coordinates; rebuilt lazily after positions change. */
export class NodeGrid {
  cell = 32;
  private cells = new Map<number, GNode[]>();
  private maxR = 0;

  private key(cx: number, cy: number): number {
    return (cx + 1_000_000) * 2_000_003 + (cy + 1_000_000);
  }

  build(nodes: readonly GNode[]): void {
    this.cells.clear();
    this.maxR = 0;
    for (const n of nodes) {
      if (!Number.isFinite(n.x) || !Number.isFinite(n.y)) continue;
      if (n.r > this.maxR) this.maxR = n.r;
      const k = this.key(Math.floor(n.x / this.cell), Math.floor(n.y / this.cell));
      const list = this.cells.get(k);
      if (list) list.push(n);
      else this.cells.set(k, [n]);
    }
  }

  /** The node whose disc (plus `slop` world units) contains (x, y), nearest centre first. */
  query(x: number, y: number, slop = 0): GNode | null {
    const reach = this.maxR + slop;
    const c0 = Math.floor((x - reach) / this.cell);
    const c1 = Math.floor((x + reach) / this.cell);
    const r0 = Math.floor((y - reach) / this.cell);
    const r1 = Math.floor((y + reach) / this.cell);
    if ((c1 - c0 + 1) * (r1 - r0 + 1) > 4096) return null;
    let best: GNode | null = null;
    let bestD = Infinity;
    for (let cx = c0; cx <= c1; cx++) {
      for (let cy = r0; cy <= r1; cy++) {
        const list = this.cells.get(this.key(cx, cy));
        if (!list) continue;
        for (const n of list) {
          const d = Math.hypot(n.x - x, n.y - y);
          if (d <= n.r + slop && d < bestD) {
            bestD = d;
            best = n;
          }
        }
      }
    }
    return best;
  }
}

export function truncate(s: string, n: number): string {
  const chars = [...s];
  return chars.length > n ? chars.slice(0, n - 1).join('') + '…' : s;
}

/** CSS colour for a folder slot, for DOM swatches (the canvas resolves the same tokens). */
export function swatchVar(color: number): string {
  return color === NEUTRAL ? 'var(--color-data-neutral)' : `var(--color-data-categorical-${CATEGORICAL[color]})`;
}

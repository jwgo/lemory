import {describe, expect, it} from 'vitest';
import type {GraphResponse} from '../../api/types';
import {buildModel, fitView, nodeBounds, NodeGrid, NEUTRAL, searchNodes, toWorld, zoomAt, radiusFor} from './model';

const res = (over: Partial<GraphResponse> = {}): GraphResponse => ({
  nodes: [
    {id: 10, path: '법/민법 전세권.md', title: '민법 전세권', folder: '법', deg: 5, tags: ['법'], kind: 'note'},
    {id: 11, path: '법/전세 보증보험.md', title: '전세 보증보험', folder: '법', deg: 2, tags: [], kind: 'note'},
    {id: 12, path: '회의/회의록 2026.md', title: '회의록 2026', folder: '회의', deg: 9, tags: [], kind: 'note'},
    {id: 13, path: '일지/2026-11-02.md', title: '2026-11-02', folder: '일지', deg: 1, tags: [], kind: 'daily'},
    {id: 14, path: '루트 노트.md', title: '루트 노트', folder: '', deg: 0, tags: [], kind: 'memory'},
  ],
  edges: [
    {s: 10, t: 11, kind: 'wiki', w: 1},
    {s: 11, t: 10, kind: 'wiki', w: 1}, // duplicate (reverse)
    {s: 10, t: 12, kind: 'mention', w: 1},
    {s: 12, t: 99, kind: 'wiki', w: 1}, // dangling
    {s: 13, t: 13, kind: 'sem', w: 1}, // self loop
    {s: 13, t: 12, kind: 'weird' as never, w: 1}, // unknown kind
  ],
  truncated: false,
  total_docs: 5,
  ...over,
});

describe('buildModel', () => {
  it('drops dangling, duplicate and self edges and normalises kinds', () => {
    const m = buildModel(res());
    expect(m.edges).toHaveLength(3);
    expect(m.edges.every((e) => e.source && e.target)).toBe(true);
    expect(m.edges.find((e) => e.source.id === 13)?.kind).toBe('wiki');
    expect(m.adj[m.byPath.get('법/민법 전세권.md')!.i].sort()).toEqual([1, 2]);
    expect(m.kinds).toEqual(['wiki', 'mention']);
  });

  it('assigns folder colours by size and the root folder to neutral', () => {
    const m = buildModel(res());
    expect(m.folders[0]).toMatchObject({name: '법', count: 2, color: 0});
    expect(m.byPath.get('루트 노트.md')!.color).toBe(NEUTRAL);
    expect(m.folders.at(-1)).toMatchObject({name: '', label: '최상위'});
  });

  it('survives empty and malformed input', () => {
    expect(buildModel(null).nodes).toEqual([]);
    expect(buildModel({nodes: [], edges: [], truncated: false, total_docs: 0}).folders).toEqual([]);
  });

  it('finds the focus node', () => {
    expect(buildModel(res(), '회의/회의록 2026.md').focus?.id).toBe(12);
    expect(buildModel(res(), 'nope.md').focus).toBeNull();
  });

  it('radius grows with degree and is capped', () => {
    expect(radiusFor(0)).toBeLessThan(radiusFor(10));
    expect(radiusFor(10_000)).toBe(16);
  });
});

describe('searchNodes', () => {
  it('ranks prefix, substring, chosung, then degree', () => {
    const m = buildModel(res());
    expect(searchNodes(m.nodes, '전세').map((n) => n.title)).toEqual(['전세 보증보험', '민법 전세권']);
    expect(searchNodes(m.nodes, 'ㅎㅇㄹ')[0].title).toBe('회의록 2026');
    expect(searchNodes(m.nodes, '   ')).toEqual([]);
  });
});

describe('view maths', () => {
  it('zoomAt keeps the world point under the cursor fixed', () => {
    const v = {k: 1.3, x: 40, y: -25};
    const before = toWorld(v, 200, 150);
    const after = toWorld(zoomAt(v, 1.7, 200, 150), 200, 150);
    expect(after[0]).toBeCloseTo(before[0], 9);
    expect(after[1]).toBeCloseTo(before[1], 9);
  });

  it('fitView centres the bounds inside the padding', () => {
    const v = fitView({x0: -100, y0: -50, x1: 100, y1: 50}, 400, 300, 20, 5);
    expect(v.k).toBeCloseTo(1.8);
    expect(v.x).toBeCloseTo(200);
    expect(v.y).toBeCloseTo(150);
  });
});

describe('NodeGrid', () => {
  it('hits the nearest node within radius plus slop', () => {
    const m = buildModel(res());
    m.nodes.forEach((n, i) => {
      n.x = i * 100;
      n.y = 0;
    });
    expect(nodeBounds(m.nodes)?.x1).toBeGreaterThan(400);
    const g = new NodeGrid();
    g.build(m.nodes);
    expect(g.query(101, 1)?.i).toBe(1);
    expect(g.query(50, 0)).toBeNull();
    expect(g.query(300 + m.nodes[3].r + 3, 0, 4)?.i).toBe(3);
    expect(g.query(-30, 400)).toBeNull();
  });
});

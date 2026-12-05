/**
 * Imperative canvas renderer + d3-force simulation for the knowledge graph.
 * Lives entirely outside React: React hands it a model and a few props, and
 * hover/drag/zoom never cause a React render. Draws are coalesced into one
 * requestAnimationFrame; the simulation stops itself once it cools.
 */
import {forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY, type Simulation} from 'd3-force';
import {isComposing} from '../../lib/ime';
import {CATEGORICAL, EDGE_KINDS, fitView, nodeBounds, NodeGrid, toWorld, truncate, zoomAt, type EdgeKind, type GEdge, type GNode, type GraphModel, type View} from './model';

export interface EngineCallbacks {
  /** Click on a node (null = background click). */
  onSelect?: (node: GNode | null) => void;
}

export interface EngineOptions extends EngineCallbacks {
  /** Small, low-chrome variant for the notes rail. */
  compact?: boolean;
}

interface Palette {
  cat: string[];
  neutral: string;
  text: string;
  text2: string;
  bg: string;
  accent: string;
  kind: Record<EdgeKind, string>;
  font: string;
}

type Mode = {type: 'pan'; moved: boolean; sx: number; sy: number} | {type: 'node'; node: GNode; moved: boolean; sx: number; sy: number};

const reducedMotion = () => typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches;
const ease = (t: number) => 1 - Math.pow(1 - t, 3);

export class GraphEngine {
  private container: HTMLElement;
  private canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D | null;
  private probe: HTMLSpanElement;
  private opts: EngineOptions;
  private compact: boolean;

  private model: GraphModel | null = null;
  private sim: Simulation<GNode, GEdge> | null = null;
  private groups: GNode[][] = [];
  private edgesByKind: Record<EdgeKind, GEdge[]> = {wiki: [], mention: [], entity: [], sem: []};
  private positions = new Map<string, {x: number; y: number}>();

  private view: View = {k: 1, x: 0, y: 0};
  private w = 0;
  private h = 0;
  private dpr = 1;
  private palette: Palette | null = null;

  private hover: GNode | null = null;
  private selected: GNode | null = null;
  private matches: Set<GNode> | null = null;

  private autoFit = true;
  private raf = 0;
  private batchRaf = 0;
  private tween: {from: View; to: View; t0: number; dur: number} | null = null;
  private grid = new NodeGrid();
  private gridDirty = true;
  private settling = false;

  private pointers = new Map<number, {x: number; y: number}>();
  private mode: Mode | null = null;
  private pinch: {dist: number; mx: number; my: number} | null = null;

  private cleanup: Array<() => void> = [];

  constructor(container: HTMLElement, canvas: HTMLCanvasElement, opts: EngineOptions = {}) {
    this.container = container;
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.opts = opts;
    this.compact = Boolean(opts.compact);
    this.probe = document.createElement('span');
    this.probe.setAttribute('aria-hidden', 'true');
    this.probe.style.cssText = 'position:absolute;width:0;height:0;overflow:hidden;visibility:hidden;pointer-events:none';
    container.appendChild(this.probe);
    this.readPalette();

    const ro = new ResizeObserver(() => this.resize());
    ro.observe(container);
    this.cleanup.push(() => ro.disconnect());

    let themeRaf = 0;
    const mo = new MutationObserver(() => {
      cancelAnimationFrame(themeRaf);
      themeRaf = requestAnimationFrame(() => {
        this.readPalette();
        this.requestDraw();
      });
    });
    mo.observe(document.documentElement, {attributes: true, attributeFilter: ['data-mode', 'class']});
    this.cleanup.push(() => {
      mo.disconnect();
      cancelAnimationFrame(themeRaf);
    });

    const on = <K extends keyof HTMLElementEventMap>(type: K, fn: (e: HTMLElementEventMap[K]) => void, o?: AddEventListenerOptions) => {
      canvas.addEventListener(type, fn as EventListener, o);
      this.cleanup.push(() => canvas.removeEventListener(type, fn as EventListener, o));
    };
    on('pointerdown', (e) => this.onPointerDown(e));
    on('pointermove', (e) => this.onPointerMove(e));
    on('pointerup', (e) => this.onPointerUp(e));
    on('pointercancel', (e) => this.onPointerUp(e, true));
    on('pointerleave', () => {
      if (!this.pointers.size) this.setHover(null);
    });
    on('wheel', (e) => this.onWheel(e), {passive: false});
    on('keydown', (e) => this.onKey(e));
    this.resize();
  }

  setCallbacks(cb: EngineCallbacks): void {
    this.opts = {...this.opts, ...cb};
  }

  destroy(): void {
    this.sim?.stop();
    this.sim = null;
    cancelAnimationFrame(this.raf);
    cancelAnimationFrame(this.batchRaf);
    for (const c of this.cleanup) c();
    this.cleanup = [];
    this.probe.remove();
  }

  // ------------------------------------------------------------------ data

  setData(model: GraphModel): void {
    // remember where every node was so a new subgraph keeps its shape
    if (this.model) for (const n of this.model.nodes) if (Number.isFinite(n.x)) this.positions.set(n.path, {x: n.x, y: n.y});
    this.sim?.stop();
    cancelAnimationFrame(this.batchRaf);
    this.model = model;
    this.hover = null;
    if (this.selected) this.selected = model.byPath.get(this.selected.path) ?? null;
    if (this.matches) this.matches = new Set([...this.matches].map((n) => model.byPath.get(n.path)).filter((n): n is GNode => Boolean(n)));

    let known = 0;
    for (const n of model.nodes) {
      const p = this.positions.get(n.path);
      if (p) {
        n.x = p.x;
        n.y = p.y;
        known++;
      }
      n.fx = n.fy = null;
    }
    if (model.focus) {
      model.focus.fx = model.focus.x = 0;
      model.focus.fy = model.focus.y = 0;
    }
    // unknown nodes that touch a known one start next to it, not at the origin spiral
    if (known) {
      for (const n of model.nodes) {
        if (Number.isFinite(n.x)) continue;
        const anchor = model.adj[n.i].map((j) => model.nodes[j]).find((m) => Number.isFinite(m.x));
        if (anchor) {
          n.x = anchor.x + (Math.random() - 0.5) * 40;
          n.y = anchor.y + (Math.random() - 0.5) * 40;
        }
      }
    }

    this.groups = Array.from({length: CATEGORICAL.length + 1}, () => [] as GNode[]);
    for (const n of model.nodes) this.groups[n.color < 0 ? CATEGORICAL.length : n.color].push(n);
    this.edgesByKind = {wiki: [], mention: [], entity: [], sem: []};
    for (const e of model.edges) this.edgesByKind[e.kind].push(e);

    const count = model.nodes.length;
    const big = count > 800;
    const linkCount = model.adj.map((a) => a.length || 1);
    const sim = forceSimulation<GNode, GEdge>(model.nodes)
      .force(
        'link',
        forceLink<GNode, GEdge>(model.edges)
          .distance((e) => (this.compact ? 54 : 24 + e.source.r + e.target.r) * (e.kind === 'sem' ? 1.4 : 1))
          .strength((e) => (e.kind === 'sem' ? 0.25 : 0.8) / Math.min(linkCount[e.source.i], linkCount[e.target.i])),
      )
      .force('charge', forceManyBody<GNode>().strength(this.compact ? -140 : big ? -32 : -70).theta(0.9).distanceMax(big ? 360 : 700))
      .force('x', forceX<GNode>(0).strength(this.compact ? 0.08 : 0.045))
      .force('y', forceY<GNode>(0).strength(this.compact ? 0.08 : 0.045))
      .alphaDecay(big ? 0.04 : 0.0228)
      .velocityDecay(0.42)
      .stop();
    // collision costs ~30% of a tick at 2k nodes; the charge alone keeps big graphs readable
    if (!big) sim.force('collide', forceCollide<GNode>((n) => n.r + (this.compact ? 6 : 2)).iterations(1));
    if (known > count * 0.6) sim.alpha(0.35);
    this.sim = sim;
    this.gridDirty = true;
    this.autoFit = true;
    this.settling = true;

    if (reducedMotion() || count === 0) {
      // settle off-screen in small batches, then show the finished layout once
      const batch = () => {
        const t0 = performance.now();
        while (sim.alpha() > sim.alphaMin() && performance.now() - t0 < 12) sim.tick();
        if (this.sim !== sim) return;
        if (sim.alpha() > sim.alphaMin()) this.batchRaf = requestAnimationFrame(batch);
        else this.settled();
      };
      batch();
    } else {
      sim.on('tick', () => {
        this.gridDirty = true;
        if (this.autoFit) this.view = this.fitTarget();
        this.requestDraw();
      });
      sim.on('end', () => this.settled());
      sim.restart();
    }
  }

  private settled(): void {
    this.settling = false;
    this.gridDirty = true;
    if (this.autoFit) this.view = this.fitTarget();
    this.requestDraw();
  }

  setSelected(path: string | null): void {
    const n = path ? (this.model?.byPath.get(path) ?? null) : null;
    if (n === this.selected) return;
    this.selected = n;
    this.requestDraw();
  }

  /** null = no search active; [] = search with no hits (dims everything). */
  setMatches(paths: string[] | null): void {
    if (!paths || !this.model) this.matches = null;
    else this.matches = new Set(paths.map((p) => this.model!.byPath.get(p)).filter((n): n is GNode => Boolean(n)));
    this.requestDraw();
  }

  // ------------------------------------------------------------------ camera

  private fitTarget(): View {
    const pad = this.compact ? 22 : 48;
    return fitView(nodeBounds(this.model?.nodes ?? []), this.w, this.h, pad, this.compact ? 1.6 : 2);
  }

  private animateTo(to: View): void {
    if (reducedMotion()) {
      this.view = to;
      this.tween = null;
    } else this.tween = {from: {...this.view}, to, t0: performance.now(), dur: 320};
    this.requestDraw();
  }

  fit(): void {
    if (this.settling) {
      // keep following the layout until it cools
      this.autoFit = true;
      this.tween = null;
      this.view = this.fitTarget();
      this.requestDraw();
    } else this.animateTo(this.fitTarget());
  }

  zoomBy(factor: number): void {
    this.autoFit = false;
    this.animateTo(zoomAt(this.tween?.to ?? this.view, factor, this.w / 2, this.h / 2));
  }

  panBy(dx: number, dy: number): void {
    this.autoFit = false;
    const v = this.tween?.to ?? this.view;
    this.animateTo({k: v.k, x: v.x + dx, y: v.y + dy});
  }

  centerOn(path: string): void {
    const n = this.model?.byPath.get(path);
    if (!n || !Number.isFinite(n.x)) return;
    this.autoFit = false;
    const k = Math.max(this.view.k, this.compact ? 1 : 1.25);
    this.animateTo({k, x: this.w / 2 - n.x * k, y: this.h / 2 - n.y * k});
  }

  // ------------------------------------------------------------------ input

  private local(e: {clientX: number; clientY: number}): [number, number] {
    const r = this.canvas.getBoundingClientRect();
    return [e.clientX - r.left, e.clientY - r.top];
  }

  private hit(sx: number, sy: number, touch: boolean): GNode | null {
    if (!this.model) return null;
    if (this.gridDirty) {
      this.grid.build(this.model.nodes);
      this.gridDirty = false;
    }
    const [wx, wy] = toWorld(this.view, sx, sy);
    return this.grid.query(wx, wy, (touch ? 12 : 4) / this.view.k);
  }

  private setHover(n: GNode | null): void {
    if (n === this.hover) return;
    this.hover = n;
    this.canvas.style.cursor = n ? 'pointer' : '';
    this.requestDraw();
  }

  private onPointerDown(e: PointerEvent): void {
    if (e.button !== 0 && e.pointerType === 'mouse') return;
    const [x, y] = this.local(e);
    this.pointers.set(e.pointerId, {x, y});
    try {
      this.canvas.setPointerCapture(e.pointerId);
    } catch {
      /* not capturable (synthetic event) */
    }
    if (this.pointers.size === 2) {
      this.releaseDrag();
      const [a, b] = [...this.pointers.values()];
      this.pinch = {dist: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2, my: (a.y + b.y) / 2};
      this.mode = null;
      return;
    }
    const n = this.hit(x, y, e.pointerType !== 'mouse');
    this.mode = n ? {type: 'node', node: n, moved: false, sx: x, sy: y} : {type: 'pan', moved: false, sx: x, sy: y};
    this.tween = null;
  }

  private onPointerMove(e: PointerEvent): void {
    const [x, y] = this.local(e);
    const prev = this.pointers.get(e.pointerId);
    if (!prev) {
      if (e.pointerType === 'mouse') this.setHover(this.hit(x, y, false));
      return;
    }
    this.pointers.set(e.pointerId, {x, y});
    if (this.pinch && this.pointers.size === 2) {
      const [a, b] = [...this.pointers.values()];
      const dist = Math.hypot(a.x - b.x, a.y - b.y);
      const mx = (a.x + b.x) / 2;
      const my = (a.y + b.y) / 2;
      const v = zoomAt(this.view, dist / (this.pinch.dist || dist || 1), mx, my);
      this.view = {k: v.k, x: v.x + mx - this.pinch.mx, y: v.y + my - this.pinch.my};
      this.pinch = {dist, mx, my};
      this.autoFit = false;
      this.requestDraw();
      return;
    }
    const m = this.mode;
    if (!m) return;
    if (!m.moved && Math.hypot(x - m.sx, y - m.sy) < 4) return;
    if (m.type === 'pan') {
      this.view = {k: this.view.k, x: this.view.x + x - prev.x, y: this.view.y + y - prev.y};
      this.autoFit = false;
      m.moved = true;
      this.requestDraw();
    } else {
      if (!m.moved && this.sim) {
        this.sim.alphaTarget(0.25);
        if (!this.sim.on('tick')) this.attachLiveTick();
        this.sim.restart();
        this.autoFit = false;
      }
      m.moved = true;
      const [wx, wy] = toWorld(this.view, x, y);
      m.node.fx = wx;
      m.node.fy = wy;
      this.setHover(m.node);
    }
  }

  /** Reduced-motion layouts settle without a tick listener; dragging still needs one. */
  private attachLiveTick(): void {
    this.sim?.on('tick', () => {
      this.gridDirty = true;
      this.requestDraw();
    });
  }

  private releaseDrag(): void {
    const m = this.mode;
    if (m?.type === 'node' && m.moved) {
      if (m.node !== this.model?.focus) m.node.fx = m.node.fy = null;
      this.sim?.alphaTarget(0);
    }
  }

  private onPointerUp(e: PointerEvent, cancelled = false): void {
    if (!this.pointers.has(e.pointerId)) return;
    this.pointers.delete(e.pointerId);
    const m = this.mode;
    if (this.pinch) {
      if (this.pointers.size < 2) this.pinch = null;
      this.mode = null;
      return;
    }
    this.releaseDrag();
    this.mode = null;
    if (cancelled || !m || m.moved) return;
    if (m.type === 'node') this.opts.onSelect?.(m.node);
    else this.opts.onSelect?.(null);
  }

  private onWheel(e: WheelEvent): void {
    // in the narrow rail, a plain wheel scrolls the page; pinch (ctrl+wheel) still zooms
    if (this.compact && !e.ctrlKey) return;
    e.preventDefault();
    const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? this.h : 1;
    const dy = e.deltaY * unit;
    const factor = Math.exp(-dy * (e.ctrlKey ? 0.01 : 0.0015));
    const [x, y] = this.local(e);
    this.tween = null;
    this.autoFit = false;
    this.view = zoomAt(this.view, factor, x, y);
    this.requestDraw();
  }

  private onKey(e: KeyboardEvent): void {
    if (isComposing(e) || e.ctrlKey || e.metaKey || e.altKey) return;
    const step = 80;
    switch (true) {
      case e.key === '+' || e.key === '=' || e.code === 'NumpadAdd':
        this.zoomBy(1.3);
        break;
      case e.key === '-' || e.key === '_' || e.code === 'NumpadSubtract':
        this.zoomBy(1 / 1.3);
        break;
      case e.key === '0' || e.code === 'Digit0' || e.code === 'Numpad0':
        this.fit();
        break;
      case e.key === 'ArrowLeft':
        this.panBy(step, 0);
        break;
      case e.key === 'ArrowRight':
        this.panBy(-step, 0);
        break;
      case e.key === 'ArrowUp':
        this.panBy(0, step);
        break;
      case e.key === 'ArrowDown':
        this.panBy(0, -step);
        break;
      case e.key === 'Escape':
        if (!this.selected) return;
        this.opts.onSelect?.(null);
        break;
      default:
        return;
    }
    e.preventDefault();
  }

  // ------------------------------------------------------------------ sizing + colours

  private resize(): void {
    // client box: the canvas is inset:0 inside the border, so exclude it
    const w = this.container.clientWidth;
    const h = this.container.clientHeight;
    const dpr = Math.min(3, window.devicePixelRatio || 1);
    if (w === this.w && h === this.h && dpr === this.dpr) return;
    const ow = this.w;
    const oh = this.h;
    this.w = w;
    this.h = h;
    this.dpr = dpr;
    if (w <= 0 || h <= 0) return;
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    if (this.autoFit || !ow) this.view = this.fitTarget();
    else this.view = {k: this.view.k, x: this.view.x + (w - ow) / 2, y: this.view.y + (h - oh) / 2};
    this.draw();
  }

  private resolve(token: string): string {
    this.probe.style.color = `var(${token})`;
    return getComputedStyle(this.probe).color;
  }

  private background(): string {
    let el: HTMLElement | null = this.container;
    while (el) {
      const c = getComputedStyle(el).backgroundColor;
      if (c && c !== 'transparent' && !/rgba\(.*,\s*0\)$/.test(c)) return c;
      el = el.parentElement;
    }
    return this.resolve('--color-background-body');
  }

  private readPalette(): void {
    const cat = CATEGORICAL.map((c) => this.resolve(`--color-data-categorical-${c}`));
    const neutral = this.resolve('--color-data-neutral');
    this.palette = {
      cat,
      neutral,
      text: this.resolve('--color-text-primary'),
      text2: this.resolve('--color-text-secondary'),
      bg: this.background(),
      accent: this.resolve('--color-accent'),
      kind: {wiki: cat[0], mention: cat[2], entity: cat[7], sem: neutral},
      font: getComputedStyle(this.container).fontFamily || 'sans-serif',
    };
  }

  // ------------------------------------------------------------------ drawing

  requestDraw(): void {
    if (this.raf) return;
    this.raf = requestAnimationFrame(() => {
      this.raf = 0;
      this.draw();
    });
  }

  /** Indices to keep at full strength; null = nothing is emphasised. */
  private emphasis(): Set<GNode> | null {
    const m = this.model;
    if (!m) return null;
    const pivot = this.hover ?? this.selected;
    if (pivot) {
      const s = new Set<GNode>([pivot]);
      for (const j of m.adj[pivot.i]) s.add(m.nodes[j]);
      if (this.matches && !this.hover) for (const n of this.matches) s.add(n);
      return s;
    }
    return this.matches;
  }

  private draw(): void {
    const ctx = this.ctx;
    const pal = this.palette;
    if (this.tween) {
      const t = Math.min(1, (performance.now() - this.tween.t0) / this.tween.dur);
      const a = this.tween.from;
      const b = this.tween.to;
      const p = ease(t);
      this.view = {k: a.k + (b.k - a.k) * p, x: a.x + (b.x - a.x) * p, y: a.y + (b.y - a.y) * p};
      if (t >= 1) this.tween = null;
      else this.requestDraw();
    }
    if (!ctx || !pal || this.w <= 0 || this.h <= 0) return;
    const {k, x: tx, y: ty} = this.view;
    const dpr = this.dpr;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
    const m = this.model;
    if (!m || !m.nodes.length) return;
    ctx.setTransform(dpr * k, 0, 0, dpr * k, dpr * tx, dpr * ty);

    const margin = 40 / k;
    const vx0 = -tx / k - margin;
    const vy0 = -ty / k - margin;
    const vx1 = (this.w - tx) / k + margin;
    const vy1 = (this.h - ty) / k + margin;
    const visible = (n: GNode) => n.x >= vx0 && n.x <= vx1 && n.y >= vy0 && n.y <= vy1;

    const emph = this.emphasis();
    const pivot = this.hover ?? this.selected;
    const compact = this.compact;

    // ---- edges: one path per kind
    ctx.lineCap = 'round';
    const baseAlpha: Record<EdgeKind, number> = compact
      ? {wiki: 0.7, mention: 0.7, entity: 0.7, sem: 0.45}
      : {wiki: 0.42, mention: 0.42, entity: 0.5, sem: 0.2};
    for (const kind of EDGE_KINDS) {
      const list = this.edgesByKind[kind];
      if (!list.length) continue;
      ctx.beginPath();
      for (const e of list) {
        const a = e.source;
        const b = e.target;
        if ((a.x < vx0 && b.x < vx0) || (a.x > vx1 && b.x > vx1) || (a.y < vy0 && b.y < vy0) || (a.y > vy1 && b.y > vy1)) continue;
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
      }
      this.edgeStyle(ctx, kind, k, compact ? pal.kind[kind] : pal.text2);
      ctx.globalAlpha = baseAlpha[kind] * (emph ? 0.22 : 1);
      ctx.stroke();
    }
    // emphasised edges around the hovered / selected node
    if (pivot) {
      for (const kind of EDGE_KINDS) {
        ctx.beginPath();
        let any = false;
        for (const e of this.edgesByKind[kind]) {
          if (e.source !== pivot && e.target !== pivot) continue;
          ctx.moveTo(e.source.x, e.source.y);
          ctx.lineTo(e.target.x, e.target.y);
          any = true;
        }
        if (!any) continue;
        this.edgeStyle(ctx, kind, k, compact ? pal.kind[kind] : pal.text, 1.5);
        ctx.globalAlpha = 0.9;
        ctx.stroke();
      }
    }
    if (compact && m.focus) this.drawArrows(ctx, m.focus, k, pal, emph);
    ctx.setLineDash([]);

    // ---- focus halo (ego mode)
    if (m.focus && Number.isFinite(m.focus.x)) {
      ctx.beginPath();
      ctx.arc(m.focus.x, m.focus.y, m.focus.r + 7 / k, 0, Math.PI * 2);
      ctx.fillStyle = pal.accent;
      ctx.globalAlpha = 0.55;
      ctx.fill();
    }

    // ---- nodes: one fill (+ ring) path per colour, dimmed and full separately
    for (let g = 0; g < this.groups.length; g++) {
      const list = this.groups[g];
      if (!list.length) continue;
      const colour = g < CATEGORICAL.length ? pal.cat[g] : pal.neutral;
      const dim = new Path2D();
      const full = new Path2D();
      const dimRing = new Path2D();
      const fullRing = new Path2D();
      let hasDim = false;
      let hasDimRing = false;
      let hasFullRing = false;
      for (const n of list) {
        if (!visible(n)) continue;
        const faded = emph !== null && !emph.has(n);
        const p = faded ? dim : full;
        if (faded) hasDim = true;
        if (n.kind === 'daily') {
          const s = n.r * 0.9;
          p.rect(n.x - s, n.y - s, s * 2, s * 2);
        } else {
          p.moveTo(n.x + n.r, n.y);
          p.arc(n.x, n.y, n.r, 0, Math.PI * 2);
        }
        if (n.kind === 'memory') {
          const rp = faded ? dimRing : fullRing;
          const rr = n.r + 2.5 / k;
          rp.moveTo(n.x + rr, n.y);
          rp.arc(n.x, n.y, rr, 0, Math.PI * 2);
          if (faded) hasDimRing = true;
          else hasFullRing = true;
        }
      }
      ctx.fillStyle = colour;
      ctx.strokeStyle = colour;
      ctx.lineWidth = 1.3 / k;
      if (hasDim) {
        ctx.globalAlpha = 0.16;
        ctx.fill(dim);
        if (hasDimRing) ctx.stroke(dimRing);
      }
      ctx.globalAlpha = 1;
      ctx.fill(full);
      if (hasFullRing) ctx.stroke(fullRing);
    }

    // ---- rings: search matches, hover, selection
    ctx.globalAlpha = 1;
    ctx.strokeStyle = pal.text;
    if (this.matches && this.matches.size) {
      ctx.beginPath();
      for (const n of this.matches) {
        if (!visible(n)) continue;
        const rr = n.r + 3 / k;
        ctx.moveTo(n.x + rr, n.y);
        ctx.arc(n.x, n.y, rr, 0, Math.PI * 2);
      }
      ctx.lineWidth = 1.2 / k;
      ctx.stroke();
    }
    for (const [n, width] of [
      [this.hover, 1.5],
      [this.selected, 2.4],
    ] as const) {
      if (!n || !Number.isFinite(n.x)) continue;
      ctx.beginPath();
      ctx.arc(n.x, n.y, n.r + 3.5 / k, 0, Math.PI * 2);
      ctx.lineWidth = width / k;
      ctx.stroke();
    }

    this.drawLabels(ctx, m, emph, visible);
    ctx.globalAlpha = 1;
  }

  private edgeStyle(ctx: CanvasRenderingContext2D, kind: EdgeKind, k: number, colour: string, boost = 1): void {
    ctx.strokeStyle = colour;
    ctx.lineWidth = ((kind === 'sem' ? 0.8 : 1) * boost) / k;
    if (kind === 'mention') ctx.setLineDash([4 / k, 3 / k]);
    else if (kind === 'entity') ctx.setLineDash([0.5 / k, 3 / k]);
    else ctx.setLineDash([]);
    if (kind === 'entity') ctx.lineWidth = (1.6 * boost) / k;
  }

  /** Rail only: small arrowheads show which way each link points (into or out of the focus). */
  private drawArrows(ctx: CanvasRenderingContext2D, focus: GNode, k: number, pal: Palette, emph: Set<GNode> | null): void {
    ctx.setLineDash([]);
    for (const kind of EDGE_KINDS) {
      if (kind === 'sem') continue;
      ctx.beginPath();
      let any = false;
      for (const e of this.edgesByKind[kind]) {
        if (e.source !== focus && e.target !== focus) continue;
        const a = e.source;
        const b = e.target;
        const d = Math.hypot(b.x - a.x, b.y - a.y);
        if (d < 1) continue;
        const ux = (b.x - a.x) / d;
        const uy = (b.y - a.y) / d;
        const tipX = b.x - ux * (b.r + 3 / k);
        const tipY = b.y - uy * (b.r + 3 / k);
        const s = 6 / k;
        ctx.moveTo(tipX - ux * s - uy * s * 0.6, tipY - uy * s + ux * s * 0.6);
        ctx.lineTo(tipX, tipY);
        ctx.lineTo(tipX - ux * s + uy * s * 0.6, tipY - uy * s - ux * s * 0.6);
        any = true;
      }
      if (!any) continue;
      ctx.strokeStyle = pal.kind[kind];
      ctx.lineWidth = 1.2 / k;
      ctx.globalAlpha = emph ? 0.5 : 0.85;
      ctx.stroke();
    }
  }

  private drawLabels(ctx: CanvasRenderingContext2D, m: GraphModel, emph: Set<GNode> | null, visible: (n: GNode) => boolean): void {
    const pal = this.palette!;
    const {k, x: tx, y: ty} = this.view;
    const compact = this.compact;
    const dpr = this.dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'top';
    ctx.lineJoin = 'round';

    // who gets a label: the emphasised few always, others only when zoomed in
    const must: GNode[] = [];
    const pivot = this.hover ?? this.selected;
    for (const n of [this.hover, this.selected, m.focus]) if (n && !must.includes(n)) must.push(n);
    if (pivot && m.adj[pivot.i].length <= 40) for (const j of m.adj[pivot.i]) must.push(m.nodes[j]);
    if (this.matches && this.matches.size <= 60) for (const n of this.matches) must.push(n);

    const cap = compact ? 80 : Math.min(260, Math.round((this.w * this.h) / 5200));
    const threshold = compact ? 0 : m.nodes.length > 400 ? 1.05 : m.nodes.length > 120 ? 0.75 : 0.45;
    const others: GNode[] = [];
    if (k >= threshold) {
      for (const i of m.byDegree) {
        const n = m.nodes[i];
        if (others.length >= cap) break;
        if (!visible(n)) continue;
        if (emph && !emph.has(n)) continue;
        others.push(n);
      }
    }

    const placed: Array<[number, number, number, number]> = [];
    const size = compact ? 11 : 12;
    const draw = (n: GNode, strong: boolean, force: boolean) => {
      if (!Number.isFinite(n.x)) return;
      const sx = n.x * k + tx;
      const sy = n.y * k + ty + n.r * k + 4;
      if (sx < -80 || sx > this.w + 80 || sy < -20 || sy > this.h + 20) return;
      const label = truncate(n.title, compact ? 14 : 22);
      ctx.font = `${strong ? 600 : 400} ${size}px ${pal.font}`;
      const tw = ctx.measureText(label).width;
      const box: [number, number, number, number] = [sx - tw / 2 - 2, sy - 1, sx + tw / 2 + 2, sy + size + 2];
      if (!force && placed.some((b) => b[0] < box[2] && b[2] > box[0] && b[1] < box[3] && b[3] > box[1])) return;
      placed.push(box);
      ctx.globalAlpha = 1;
      ctx.strokeStyle = pal.bg;
      ctx.lineWidth = 3;
      ctx.strokeText(label, sx, sy);
      ctx.fillStyle = strong ? pal.text : pal.text2;
      ctx.fillText(label, sx, sy);
    };
    const mustSet = new Set(must);
    for (const n of must) draw(n, n === this.hover || n === this.selected || n === m.focus, n === this.hover || n === this.selected);
    for (const n of others) if (!mustSet.has(n)) draw(n, false, false);
  }
}

/**
 * 그래프: the whole vault (or one note's neighbourhood with ?focus=) as an
 * interactive canvas. Layout and drawing live in GraphEngine; this page owns
 * the data, search, selection and chrome.
 */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {TextInput} from '@astryxdesign/core/TextInput';
import {keepPreviousData, useQuery} from '@tanstack/react-query';
import {ArrowLeft, Maximize, Minus, Plus, Waypoints} from 'lucide-react';
import {useCallback, useDeferredValue, useId, useMemo, useRef, useState, type KeyboardEvent} from 'react';
import {ApiError, api} from '../../api/client';
import {navigate, noteHref, setParams, useRoute} from '../../app/router';
import {ui} from '../../app/ui';
import {ErrorState, PageHeader} from '../../components/common';
import {fmtNumber} from '../../lib/dates';
import {isComposing} from '../../lib/ime';
import {GraphCanvas} from './GraphCanvas';
import type {GraphEngine} from './engine';
import {buildModel, folderLabel, searchNodes, truncate, type GNode} from './model';
import {Legend, PreviewCard} from './parts';
import './graph.css';

const LIMITS = [200, 400, 1000, 2000] as const;
const A11Y_CAP = 200;

function titleFromPath(p: string): string {
  return p.split('/').pop()?.replace(/\.md$/i, '') ?? p;
}

export default function GraphPage() {
  const route = useRoute();
  const focus = route.params.get('focus') ?? '';
  const synthetic = route.params.get('synthetic') === '1';
  const depth = route.params.get('depth') === '2' ? 2 : 1;
  const rawLimit = Number(route.params.get('limit'));
  const limit = synthetic ? 2000 : (LIMITS as readonly number[]).includes(rawLimit) ? rawLimit : 400;

  const q = useQuery({
    queryKey: ['graph', focus || null, focus ? depth : null, limit, synthetic],
    queryFn: () => api.graph(focus ? {focus, depth, limit} : {limit}),
    // keep the old graph while a new limit/depth loads, but not across a focus change
    placeholderData: (prev, prevQuery) => (prevQuery?.queryKey[1] === (focus || null) ? keepPreviousData(prev) : undefined),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  const model = useMemo(() => (q.data ? buildModel(q.data, focus || null) : null), [q.data, focus]);

  const engineRef = useRef<GraphEngine | null>(null);
  const [selectedRaw, setSelected] = useState<string | null>(null);
  const [cardFocus, setCardFocus] = useState(false);
  const selected = selectedRaw && model?.byPath.has(selectedRaw) ? selectedRaw : null;
  const selectedNode = selected ? (model?.byPath.get(selected) ?? null) : null;

  const [query, setQuery] = useState('');
  const [cursor, setCursor] = useState(0);
  const dq = useDeferredValue(query);
  const matches = useMemo(() => (model && dq.trim() ? searchNodes(model.nodes, dq) : null), [model, dq]);
  const matchPaths = useMemo(() => matches?.map((n) => n.path) ?? null, [matches]);

  const helpId = useId();
  const [legendOpen] = useState(() => typeof matchMedia !== 'function' || matchMedia('(min-width: 720px)').matches);

  const onSelect = useCallback((n: GNode | null) => {
    setCardFocus(false);
    setSelected(n?.path ?? null);
  }, []);

  const pick = useCallback((path: string, moveFocus = false) => {
    engineRef.current?.centerOn(path);
    setCardFocus(moveFocus);
    setSelected(path);
  }, []);

  const onSearchKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (isComposing(e)) return;
    if (e.key === 'Enter') {
      e.preventDefault();
      const list = searchNodes(model?.nodes ?? [], query);
      if (!list.length) return;
      const i = ((e.shiftKey ? cursor - 2 : cursor) % list.length + list.length) % list.length;
      pick(list[i].path);
      setCursor(i + 1);
    } else if (e.key === 'Escape' && query) {
      e.preventDefault();
      setQuery('');
    }
  };

  const focusNode = focus ? (model?.byPath.get(focus) ?? null) : null;
  const focusTitle = focusNode?.title ?? (focus ? titleFromPath(focus) : '');
  const nodeCount = model?.nodes.length ?? 0;
  const edgeCount = model?.edges.length ?? 0;

  const counts = model ? (
    <span className="lm-graph-counts" aria-live="polite">
      노드 {fmtNumber(nodeCount)} · 연결 {fmtNumber(edgeCount)}
      {model.truncated ? <span className="lm-graph-trunc"> · 전체 {fmtNumber(model.totalDocs)}개 중 연결이 많은 노트만 보여요</span> : null}
      {synthetic ? <span className="lm-graph-trunc"> · 개발용 합성 그래프</span> : null}
    </span>
  ) : null;

  const header = focus ? (
    <PageHeader
      eyebrow="이 노트를 중심으로"
      title={focusTitle}
      subtitle={counts}
      actions={
        <>
          <SegmentedControl label="연결 깊이" size="sm" value={String(depth)} onChange={(v) => setParams({depth: v === '2' ? '2' : null})}>
            <SegmentedControlItem value="1" label="바로 연결" />
            <SegmentedControlItem value="2" label="두 단계" />
          </SegmentedControl>
          <Button label="전체 그래프" size="sm" icon={<Icon icon={ArrowLeft} />} onClick={() => setParams({focus: null, depth: null})} />
        </>
      }
    />
  ) : (
    <PageHeader title="그래프" subtitle={counts ?? '노트가 서로 어떻게 이어져 있는지 한눈에 봐요'} />
  );

  const toolbar = (
    <div className="lm-graph-toolbar">
      <div className="lm-graph-search">
        <TextInput
          label="노트 찾기"
          isLabelHidden
          type="search"
          startIcon="search"
          placeholder="제목으로 찾기 (초성도 돼요)"
          value={query}
          onChange={(v) => {
            setQuery(v);
            setCursor(0);
          }}
          onKeyDown={onSearchKey}
          hasClear
          enterKeyHint="search"
          size="sm"
          width="100%"
          isDisabled={!nodeCount}
        />
        {matches ? (
          <span className="lm-graph-matchcount" aria-live="polite">
            {matches.length ? `${fmtNumber(matches.length)}개 일치 · Enter로 이동` : '일치하는 노트가 없어요'}
          </span>
        ) : null}
      </div>
      <SegmentedControl
        label="보여 줄 노드 수"
        size="sm"
        value={String(limit)}
        onChange={(v) => setParams({limit: v === '400' ? null : v})}
        isDisabled={synthetic}
        disabledMessage="개발용 합성 그래프는 2,000개로 고정돼요"
      >
        {LIMITS.map((n) => (
          <SegmentedControlItem key={n} value={String(n)} label={fmtNumber(n)} />
        ))}
      </SegmentedControl>
    </div>
  );

  // an unindexed focus: newer servers send focus_found:false (empty nodes), older ones a 404
  const focusMissing = !!focus && !model && q.isError && q.error instanceof ApiError && q.error.status === 404;
  let body;
  if (q.isPending) {
    body = (
      <div className="lm-graph-stage" aria-busy="true" aria-label="그래프를 불러오는 중">
        <Skeleton height="100%" radius={3} />
      </div>
    );
  } else if (q.isError && !model && !focusMissing) {
    body = (
      <div className="lm-graph-stage is-state">
        <ErrorState error={q.error} onRetry={() => void q.refetch()} feature="그래프" />
      </div>
    );
  } else if ((model && !nodeCount) || focusMissing) {
    body = (
      <div className="lm-graph-stage is-state">
        {focus ? (
          <EmptyState
            icon={<Icon icon={Waypoints} size="lg" />}
            title="이 노트를 그래프에서 찾지 못했어요"
            description="아직 색인되지 않았거나 이름이 바뀌었을 수 있어요. 전체 그래프에서 다시 찾아보세요."
            actions={<Button label="전체 그래프 보기" onClick={() => setParams({focus: null, depth: null})} />}
            headingLevel={2}
          />
        ) : (
          <EmptyState
            icon={<Icon icon={Waypoints} size="lg" />}
            title="아직 그래프에 그릴 노트가 없어요"
            description="노트를 쓰고 [[위키링크]]로 서로 이어 보세요. 연결이 생기면 여기에서 지도처럼 펼쳐져요."
            actions={<Button label="새 노트 쓰기" variant="primary" onClick={() => ui.open('newNote')} />}
            headingLevel={2}
          />
        )}
      </div>
    );
  } else if (model) {
    const a11yNodes = model.byDegree.slice(0, A11Y_CAP).map((i) => model.nodes[i]);
    body = (
      <>
        <GraphCanvas
          className="lm-graph-stage"
          model={model}
          selected={selected}
          matches={matchPaths}
          onSelect={onSelect}
          engineRef={engineRef}
          label={`노트 그래프: 노드 ${fmtNumber(nodeCount)}개, 연결 ${fmtNumber(edgeCount)}개`}
          describedBy={helpId}
        >
          <Legend model={model} defaultOpen={legendOpen} />
          {focus && !edgeCount ? (
            <p className="lm-graph-hint">아직 이어진 노트가 없어요. 본문에 [[위키링크]]를 달면 여기에 나타나요.</p>
          ) : null}
          {q.isFetching ? (
            <span className="lm-graph-fetching" role="status">
              새로 불러오는 중…
            </span>
          ) : null}
          <div className="lm-graph-zoom" role="group" aria-label="보기 조절">
            <IconButton label="확대" tooltip="확대 (+)" icon={<Icon icon={Plus} />} size="sm" onClick={() => engineRef.current?.zoomBy(1.4)} />
            <IconButton label="축소" tooltip="축소 (−)" icon={<Icon icon={Minus} />} size="sm" onClick={() => engineRef.current?.zoomBy(1 / 1.4)} />
            <IconButton label="전체 보기" tooltip="전체 보기 (0)" icon={<Icon icon={Maximize} />} size="sm" onClick={() => engineRef.current?.fit()} />
          </div>
          {selectedNode ? (
            <PreviewCard
              node={selectedNode}
              model={model}
              isFocus={selectedNode.path === focus}
              autoFocus={cardFocus}
              onClose={() => setSelected(null)}
              onOpen={(p) => navigate(noteHref(p))}
              onFocusHere={(p) => {
                setSelected(null);
                setQuery('');
                setParams({focus: p});
              }}
              onPick={(p) => pick(p, true)}
            />
          ) : null}
        </GraphCanvas>
        <p id={helpId} className="lm-visually-hidden">
          끌어서 옮기고, 휠이나 두 손가락으로 확대해요. 키보드로는 +, − 로 확대·축소, 0 으로 전체 보기, 방향키로 이동해요. 노트는 위의 찾기 상자에서 찾아 Enter로 고를 수 있어요.
        </p>
        <section className="lm-visually-hidden" aria-label="그래프의 노트 목록">
          <ul>
            {a11yNodes.map((n) => (
              <li key={n.path}>
                {n.title} — {folderLabel(n.folder)}, 연결 {n.deg}개
                {model.adj[n.i].length ? `, 이어진 노트: ${model.adj[n.i].slice(0, 5).map((j) => truncate(model.nodes[j].title, 20)).join(', ')}` : ''}
              </li>
            ))}
          </ul>
          {nodeCount > A11Y_CAP ? <p>연결이 많은 노트 {A11Y_CAP}개만 적었어요. 외 {fmtNumber(nodeCount - A11Y_CAP)}개는 찾기 상자로 찾아보세요.</p> : null}
        </section>
      </>
    );
  }

  return (
    <div className="lm-page is-flush lm-graph">
      <div className="lm-graph-top">
        {header}
        {toolbar}
      </div>
      {body}
    </div>
  );
}

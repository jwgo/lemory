/**
 * A small ego graph of one note for the notes screen's right rail. Same
 * engine as the 그래프 page in its compact mode: edges coloured by link kind,
 * arrowheads for direction, click a neighbour to open it.
 */
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {useQuery} from '@tanstack/react-query';
import {useCallback, useMemo} from 'react';
import {ApiError, api} from '../../api/client';
import {href} from '../../app/router';
import {ErrorState} from '../../components/common';
import {GraphCanvas} from './GraphCanvas';
import {buildModel, EDGE_LABEL, type GNode} from './model';
import {EdgeSample} from './parts';
import './graph.css';

export interface LocalGraphProps {
  /** Vault path of the note in the middle. */
  focus: string;
  onOpen: (path: string) => void;
  height?: number;
}

export function LocalGraph({focus, onOpen, height = 260}: LocalGraphProps) {
  const q = useQuery({
    queryKey: ['graph', focus, 1, 60, false],
    queryFn: () => api.graph({focus, depth: 1, limit: 60}),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
    enabled: Boolean(focus),
  });
  const model = useMemo(() => (q.data ? buildModel(q.data, focus) : null), [q.data, focus]);
  const onSelect = useCallback(
    (n: GNode | null) => {
      if (n && n.path !== focus) onOpen(n.path);
    },
    [focus, onOpen],
  );

  if (q.isPending) {
    return (
      <div className="lm-graph-local" style={{height}} aria-busy="true" aria-label="로컬 그래프를 불러오는 중">
        <Skeleton height="100%" radius={3} />
      </div>
    );
  }
  // focus not indexed (yet): newer servers send focus_found:false, older ones a 404
  const notIndexed = q.data?.focus_found === false || (q.isError && q.error instanceof ApiError && q.error.status === 404);
  if (notIndexed) return <p className="lm-graph-local-empty">아직 색인되지 않은 노트예요. 색인이 끝나면 이어진 노트가 여기에 나타나요.</p>;
  if (q.isError) return <ErrorState error={q.error} onRetry={() => void q.refetch()} feature="그래프" compact />;
  if (!model || !model.edges.length) {
    return <p className="lm-graph-local-empty">아직 이어진 노트가 없어요. 본문에 [[위키링크]]를 달면 여기에 나타나요.</p>;
  }

  const others = model.nodes.filter((n) => n.path !== focus).sort((a, b) => b.deg - a.deg);
  return (
    <div className="lm-graph-localwrap">
      <GraphCanvas
        compact
        className="lm-graph-local"
        style={{height}}
        model={model}
        onSelect={onSelect}
        label={`로컬 그래프: 이어진 노트 ${others.length}개. 아래 목록에서도 열 수 있어요.`}
      />
      <div className="lm-graph-local-foot">
        <ul className="lm-graph-local-legend" aria-label="연결 종류">
          {model.kinds.map((k) => (
            <li key={k}>
              <EdgeSample kind={k} coloured />
              {EDGE_LABEL[k]}
            </li>
          ))}
          <li className="lm-muted">화살표 = 링크 방향</li>
        </ul>
        <a className="lm-graph-local-more" href={href('graph', '', {focus})}>
          크게 보기
        </a>
      </div>
      <ul className="lm-graph-local-list" aria-label="이어진 노트">
        {others.map((n) => (
          <li key={n.path}>
            <button type="button" onClick={() => onOpen(n.path)}>
              {n.title}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default LocalGraph;

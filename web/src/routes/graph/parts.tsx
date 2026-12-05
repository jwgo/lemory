/** Legend and node preview card for the 그래프 screen. */
import {Button} from '@astryxdesign/core/Button';
import {Heading} from '@astryxdesign/core/Heading';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {FileText, LocateFixed, X} from 'lucide-react';
import {useEffect, useRef} from 'react';
import {fmtNumber} from '../../lib/dates';
import {EDGE_LABEL, NODE_KIND_LABEL, NEUTRAL, swatchVar, truncate, type EdgeKind, type GNode, type GraphModel} from './model';

const DASH: Record<EdgeKind, string | undefined> = {wiki: undefined, mention: '4 3', entity: '0.5 3.5', sem: undefined};

export function EdgeSample({kind, coloured}: {kind: EdgeKind; coloured?: boolean}) {
  const stroke = coloured
    ? {wiki: 'var(--color-data-categorical-blue)', mention: 'var(--color-data-categorical-purple)', entity: 'var(--color-data-categorical-teal)', sem: 'var(--color-data-neutral)'}[kind]
    : 'currentColor';
  return (
    <svg className="lm-graph-edgesample" width="22" height="8" viewBox="0 0 22 8" aria-hidden="true">
      <line
        x1="1" y1="4" x2="21" y2="4" stroke={stroke} strokeLinecap="round"
        strokeWidth={kind === 'entity' ? 2 : 1.4} strokeDasharray={DASH[kind]} opacity={kind === 'sem' ? 0.5 : 1}
      />
    </svg>
  );
}

export function Legend({model, defaultOpen}: {model: GraphModel; defaultOpen: boolean}) {
  const shown = model.folders.filter((f) => f.color !== NEUTRAL);
  const rest = model.folders.filter((f) => f.color === NEUTRAL);
  const kinds = new Set(model.nodes.map((n) => n.kind));
  return (
    <details className="lm-graph-legend" open={defaultOpen}>
      <summary>범례</summary>
      <div className="lm-graph-legend-body">
        {model.folders.length ? (
          <ul className="lm-graph-legend-list" aria-label="폴더 색">
            {shown.map((f) => (
              <li key={f.name}>
                <span className="lm-graph-dot" style={{background: swatchVar(f.color)}} aria-hidden="true" />
                <span className="lm-graph-legend-name">{truncate(f.label, 16)}</span>
                <span className="lm-graph-legend-n">{fmtNumber(f.count)}</span>
              </li>
            ))}
            {rest.length ? (
              <li>
                <span className="lm-graph-dot" style={{background: swatchVar(NEUTRAL)}} aria-hidden="true" />
                <span className="lm-graph-legend-name">{rest.length === 1 ? rest[0].label : `기타 폴더 ${rest.length}개`}</span>
                <span className="lm-graph-legend-n">{fmtNumber(rest.reduce((a, f) => a + f.count, 0))}</span>
              </li>
            ) : null}
          </ul>
        ) : null}
        {model.kinds.length ? (
          <ul className="lm-graph-legend-list" aria-label="연결 종류">
            {model.kinds.map((k) => (
              <li key={k}>
                <EdgeSample kind={k} />
                <span className="lm-graph-legend-name">{EDGE_LABEL[k]}</span>
              </li>
            ))}
          </ul>
        ) : null}
        {kinds.has('daily') || kinds.has('memory') ? (
          <ul className="lm-graph-legend-list" aria-label="노트 종류">
            {kinds.has('daily') ? (
              <li>
                <span className="lm-graph-shape is-square" aria-hidden="true" />
                <span className="lm-graph-legend-name">일지</span>
              </li>
            ) : null}
            {kinds.has('memory') ? (
              <li>
                <span className="lm-graph-shape is-ring" aria-hidden="true" />
                <span className="lm-graph-legend-name">기억</span>
              </li>
            ) : null}
          </ul>
        ) : null}
      </div>
    </details>
  );
}

export interface PreviewCardProps {
  node: GNode;
  model: GraphModel;
  isFocus: boolean;
  autoFocus: boolean;
  onClose: () => void;
  onOpen: (path: string) => void;
  onFocusHere: (path: string) => void;
  onPick: (path: string) => void;
}

export function PreviewCard({node, model, isFocus, autoFocus, onClose, onOpen, onFocusHere, onPick}: PreviewCardProps) {
  const ref = useRef<HTMLElement>(null);
  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus, node.path]);
  const neighbours = model.adj[node.i]
    .map((j) => model.nodes[j])
    .sort((a, b) => b.deg - a.deg)
    .slice(0, 20);
  const more = model.adj[node.i].length - neighbours.length;
  const folder = model.folders.find((f) => f.name === node.folder);
  return (
    <section
      ref={ref}
      className="lm-graph-card"
      aria-label={`${node.title} 미리보기`}
      tabIndex={-1}
      onKeyDown={(e) => {
        if (e.key === 'Escape') {
          e.stopPropagation();
          onClose();
        }
      }}
    >
      <div className="lm-graph-card-head">
        <div className="lm-graph-card-eyebrow">
          <span className="lm-graph-dot" style={{background: swatchVar(node.color)}} aria-hidden="true" />
          <span>{folder?.label ?? (node.folder || '최상위')}</span>
          {node.kind !== 'note' ? <span className="lm-graph-card-kind">{NODE_KIND_LABEL[node.kind]}</span> : null}
          {isFocus ? <span className="lm-graph-card-kind">중심</span> : null}
        </div>
        <IconButton label="미리보기 닫기" icon={<Icon icon={X} />} variant="ghost" size="sm" onClick={onClose} />
      </div>
      <Heading level={2} className="lm-graph-card-title" maxLines={3}>
        {node.title}
      </Heading>
      <div className="lm-graph-card-path lm-mono" title={node.path}>
        {node.path}
      </div>
      <dl className="lm-graph-card-stats">
        <div>
          <dt>연결</dt>
          <dd>{fmtNumber(node.deg)}개</dd>
        </div>
        {node.local !== node.deg ? (
          <div>
            <dt>여기서 보이는 연결</dt>
            <dd>{fmtNumber(node.local)}개</dd>
          </div>
        ) : null}
      </dl>
      {node.tags.length ? (
        <ul className="lm-graph-card-tags" aria-label="태그">
          {node.tags.slice(0, 8).map((t) => (
            <li key={t}>#{t}</li>
          ))}
          {node.tags.length > 8 ? <li className="lm-muted">외 {node.tags.length - 8}개</li> : null}
        </ul>
      ) : null}
      {neighbours.length ? (
        <div className="lm-graph-card-nbrs">
          <div className="lm-graph-card-label">이어진 노트</div>
          <div className="lm-chips">
            {neighbours.map((n) => (
              <button key={n.path} type="button" className="lm-chip" onClick={() => onPick(n.path)} title={n.path}>
                {truncate(n.title, 18)}
              </button>
            ))}
            {more > 0 ? <span className="lm-graph-card-more">외 {fmtNumber(more)}개</span> : null}
          </div>
        </div>
      ) : null}
      <div className="lm-graph-card-actions">
        <Button label="노트 열기" variant="primary" size="sm" icon={<Icon icon={FileText} />} onClick={() => onOpen(node.path)} />
        {!isFocus ? <Button label="이 노트 중심으로 보기" size="sm" icon={<Icon icon={LocateFixed} />} onClick={() => onFocusHere(node.path)} /> : null}
      </div>
    </section>
  );
}

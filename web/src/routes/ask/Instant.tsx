/** As-you-type results (mode=fast by default): rows that open the note beside the conversation. */
import type {MouseEvent} from 'react';
import {ApiError} from '../../api/client';
import type {SearchHit, SearchResponse} from '../../api/types';
import {ErrorState, Highlighted, SignalBadges} from '../../components/common';
import {formatDay} from '../../lib/dates';
import {cleanHeading, hitId, withRo} from './logic';

export function InstantResults({
  listId,
  data,
  fetching,
  error,
  active,
  onPick,
  onRetry,
}: {
  listId: string;
  data: SearchResponse | undefined;
  fetching: boolean;
  error: unknown;
  active: number;
  onPick: (hit: SearchHit, e: MouseEvent) => void;
  onRetry: () => void;
}) {
  if (error && !data) {
    // a bad query (400) is not worth a scary state: Enter still asks
    if (error instanceof ApiError && error.status === 400) return null;
    return (
      <div className="lm-ask-instant">
        <ErrorState error={error} onRetry={onRetry} feature="빠른 검색" compact />
      </div>
    );
  }
  if (!data) {
    return (
      <div className="lm-ask-instant is-pending" aria-busy="true">
        <span className="lm-small lm-muted">찾는 중…</span>
      </div>
    );
  }
  const hits = data.hits ?? [];
  return (
    <div className={`lm-ask-instant${fetching ? ' is-fetching' : ''}`}>
      <div className="lm-ask-instant-meta lm-small lm-muted" aria-live="polite">
        <span>
          {hits.length ? `${hits.length}건` : '바로 찾은 노트가 없어요'}
          {typeof data.took_ms === 'number' ? ` · ${data.took_ms < 10 ? data.took_ms.toFixed(1) : Math.round(data.took_ms)}ms` : ''}
        </span>
        {data.corrected ? <span className="lm-ask-corrected">{withRo(data.corrected)} 찾았어요</span> : null}
        <span className="lm-ask-instant-tip">{hits.length ? '↑↓로 고르고 Enter로 열기 · 그냥 Enter는 묻기' : 'Enter로 물으면 뜻까지 넓혀 찾아요'}</span>
      </div>
      {hits.length ? (
        <ul id={listId} className="lm-rows lm-ask-hits" role="listbox" aria-label="바로 찾은 노트">
          {hits.map((h, i) => {
            const heading = cleanHeading(h.title, h.heading);
            return (
              <li key={`${h.path}-${i}`} role="presentation">
                <button
                  type="button"
                  id={hitId(listId, i)}
                  role="option"
                  aria-selected={i === active}
                  tabIndex={-1}
                  className={`lm-row lm-ask-hit${i === active ? ' is-active' : ''}`}
                  onMouseDown={(e) => e.preventDefault() /* keep focus in the input */}
                  onClick={(e) => onPick(h, e)}
                >
                  <span className="lm-ask-source-top">
                    <span className="lm-row-title">{h.title}</span>
                    {heading ? <span className="lm-ask-heading">› {heading}</span> : null}
                  </span>
                  {h.snippet ? <Highlighted className="lm-row-sub" text={h.snippet} /> : null}
                  <span className="lm-row-meta">
                    {h.date ? <time dateTime={h.date}>{formatDay(h.date)}</time> : null}
                    <SignalBadges signals={h.signals} />
                    {h.tags?.length ? <span className="lm-ask-tags">{h.tags.slice(0, 3).map((t) => `#${t}`).join(' ')}</span> : null}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      ) : null}
    </div>
  );
}

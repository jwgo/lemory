/** 활동: what AI clients read and wrote, by day, with undo for AI writes. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Token} from '@astryxdesign/core/Token';
import {useQuery} from '@tanstack/react-query';
import {Activity, SearchX} from 'lucide-react';
import {useMemo, useState} from 'react';
import {api} from '../../api/client';
import type {ClientStat, LemoryEvent} from '../../api/types';
import {noteHref, setParams} from '../../app/router';
import {ErrorState, LoadingRows, RelTime} from '../../components/common';
import {dayLabel, fmtNumber, formatDay} from '../../lib/dates';
import {basenameNoExt, eventColor, eventLabel, goneFromEvents, groupByDay, matchesEventFilter, READ_KINDS, type EventFilter} from './logic';
import {openDetail, useForget} from './shared';

const FILTERS: Array<[EventFilter, string]> = [
  ['all', '전체'],
  ['read', '읽기'],
  ['write', '쓰기'],
  ['undo', '되돌림'],
];

export function ActivityTab({client}: {client: string}) {
  const [kind, setKind] = useState<EventFilter>('all');
  const events = useQuery({queryKey: ['events', 120], queryFn: () => api.events(120)});
  const forget = useForget();

  const all = useMemo(() => (Array.isArray(events.data) ? events.data : []), [events.data]);
  const gone = useMemo(() => goneFromEvents(all), [all]);
  const shown = useMemo(() => all.filter((e) => (!client || e.client === client) && matchesEventFilter(e, kind)), [all, client, kind]);
  const days = useMemo(() => groupByDay(shown), [shown]);

  return (
    <div className="lm-memory-activity">
      <ClientStrip selected={client} />

      <div className="lm-memory-activity-bar">
        <div className="lm-chips" role="group" aria-label="활동 종류">
          {FILTERS.map(([v, label]) => (
            <button key={v} type="button" className={`lm-chip${kind === v ? ' is-on' : ''}`} aria-pressed={kind === v} onClick={() => setKind(v)}>
              {label}
            </button>
          ))}
        </div>
        {client ? <Token size="sm" label={`클라이언트: ${client}`} onRemove={() => setParams({client: null})} /> : null}
      </div>

      {events.isPending ? (
        <LoadingRows rows={6} height={44} />
      ) : events.isError ? (
        <ErrorState error={events.error} onRetry={() => void events.refetch()} feature="활동 기록" />
      ) : all.length === 0 ? (
        <EmptyState
          icon={<Icon icon={Activity} size="lg" />}
          title="아직 기록된 활동이 없어요"
          description="에이전트가 볼트를 검색하거나 기억을 남기면 여기에 시간순으로 쌓여요."
          headingLevel={2}
        />
      ) : shown.length === 0 ? (
        <EmptyState
          icon={<Icon icon={SearchX} size="lg" />}
          title="조건에 맞는 활동이 없어요"
          actions={<Button label="필터 지우기" onClick={() => {
            setKind('all');
            setParams({client: null});
          }} />}
          isCompact
          headingLevel={2}
        />
      ) : (
        <div className="lm-memory-days">
          {days.map((g) => (
            <section key={g.day} className="lm-memory-day" aria-label={formatDay(g.day)}>
              <h3 className="lm-memory-day-h">
                {dayLabel(g.day) ? <span>{dayLabel(g.day)}</span> : null}
                <span className="lm-muted">{formatDay(g.day)}</span>
              </h3>
              <ul className="lm-rows lm-memory-ul lm-memory-events">
                {g.events.map((e, i) => (
                  <EventRow key={`${e.ts}-${i}`} e={e} isGone={Boolean(e.path && gone.has(e.path))} onTrash={(p, t) => forget.ask(p, t)} />
                ))}
              </ul>
            </section>
          ))}
          <p className="lm-small lm-muted lm-memory-total">최근 {fmtNumber(all.length)}건까지 보여 드려요</p>
        </div>
      )}
      {forget.element}
    </div>
  );
}

function EventRow({e, isGone, onTrash}: {e: LemoryEvent; isGone: boolean; onTrash: (path: string, title: string) => void}) {
  const read = READ_KINDS.has(e.kind);
  const canTrash = e.kind === 'memory' && Boolean(e.path) && !isGone;
  const title = (typeof e.detail?.title === 'string' && e.detail.title) || (e.path ? basenameNoExt(e.path) : '');
  return (
    <li className="lm-row lm-memory-event">
      <span className="lm-memory-event-kind">
        <Token size="sm" label={eventLabel(e.kind)} color={eventColor(e.kind)} />
      </span>
      <span className="lm-memory-event-main">
        {read ? (
          <span className="lm-memory-event-query" title={e.query ?? ''}>
            {e.query ? `“${e.query}”` : <span className="lm-muted">질의 내용 없음</span>}
          </span>
        ) : e.path ? (
          isGone || e.kind === 'trash' || e.kind === 'purge' ? (
            <span className="lm-muted" title={e.path}>
              {title}
              {isGone && e.kind !== 'trash' && e.kind !== 'purge' ? ' · 휴지통에 있어요' : ''}
            </span>
          ) : e.kind === 'memory' ? (
            <button type="button" className="lm-memory-linkbtn" onClick={() => openDetail(e.path!)} title={e.path}>
              {title}
            </button>
          ) : (
            <a className="lm-wikilink" href={noteHref(e.path)} title={e.path}>
              {title}
            </a>
          )
        ) : (
          <span className="lm-muted">—</span>
        )}
      </span>
      <span className="lm-memory-event-meta">
        {e.client ? (
          <button type="button" className="lm-memory-clientchip" onClick={() => setParams({client: e.client ?? null})} title="이 클라이언트만 보기">
            {e.client}
          </button>
        ) : null}
        <RelTime ts={e.ts} />
        {canTrash ? <Button label="휴지통" size="sm" variant="ghost" onClick={() => onTrash(e.path!, title)} tooltip="AI가 쓴 이 기억을 되돌려요" /> : null}
      </span>
    </li>
  );
}

function ClientStrip({selected}: {selected: string}) {
  const c = useQuery({queryKey: ['clients', 7], queryFn: () => api.clients(7)});
  const rows: ClientStat[] = Array.isArray(c.data) ? c.data : [];
  if (c.isPending) return <LoadingRows rows={1} height={56} />;
  if (c.isError) return <ErrorState error={c.error} onRetry={() => void c.refetch()} feature="클라이언트 통계" compact />;
  if (!rows.length) return <p className="lm-memory-empty">최근 7일 동안 이 볼트를 쓴 클라이언트가 없어요</p>;
  return (
    <section className="lm-memory-clients" aria-label="최근 7일 클라이언트별 사용">
      <span className="lm-small lm-muted lm-memory-clients-h">최근 7일, 누가 이 기억을 쓰나요</span>
      <div className="lm-memory-clients-row">
        {rows.map((r) => {
          const on = r.client === selected;
          return (
            <button
              key={r.client}
              type="button"
              className={`lm-memory-clientcard${on ? ' is-on' : ''}`}
              aria-pressed={on}
              onClick={() => setParams({client: on ? null : r.client})}
            >
              <span className="lm-memory-clientcard-name">{r.client}</span>
              <span className="lm-small lm-muted">
                질의 {fmtNumber(r.queries || 0)} · 쓰기 {fmtNumber(r.writes || 0)}
              </span>
              <span className="lm-small lm-muted">
                마지막 <RelTime ts={r.last} />
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

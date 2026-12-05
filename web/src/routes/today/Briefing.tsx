/** 브리핑 rail: what to pick up today, built from GET /api/today and /api/notes. */
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {CheckboxInput} from '@astryxdesign/core/CheckboxInput';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {useQuery, useQueryClient, type UseQueryResult} from '@tanstack/react-query';
import {useState, type ReactNode} from 'react';
import {api} from '../../api/client';
import type {OpenLoop, TodayResponse} from '../../api/types';
import {noteHref} from '../../app/router';
import {ErrorState, RelTime, SectionTitle, useNotify} from '../../components/common';
import {fmtNumber, relTime} from '../../lib/dates';
import {toggleTask} from '../../lib/obsidian';
import {LOOP_KIND, briefingIsEmpty, cleanSnippet, countLinks, findTaskIndex, hotNotes, lastSeenLabel, undoable, recentNotes, shortDate} from './logic';

type Today = UseQueryResult<TodayResponse>;
type AiWrite = TodayResponse['briefing']['recent_ai_writes'][number];

function Section({title, count, children, label}: {title: string; count?: number; children: ReactNode; label?: string}) {
  return (
    <section className="lm-today-section" aria-label={label ?? title}>
      <SectionTitle count={count}>{title}</SectionTitle>
      {children}
    </section>
  );
}

function RailSkeleton() {
  return (
    <div className="lm-today-rail-skeleton" aria-busy="true" aria-label="브리핑 불러오는 중">
      {[0, 1, 2].map((s) => (
        <div key={s} className="lm-today-section">
          <Skeleton width={96} height={14} radius={2} index={s * 4} />
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={36} radius={2} index={s * 4 + i + 1} />
          ))}
        </div>
      ))}
    </div>
  );
}

export function Briefing({today, dailyPath}: {today: Today; dailyPath: string | null}) {
  const notes = useQuery({queryKey: ['notes'], queryFn: api.notes, staleTime: 30_000});
  if (today.isPending) return <RailSkeleton />;
  // a failed background refetch keeps showing the last good briefing
  if (!today.data)
    return <ErrorState error={today.error} feature="오늘의 브리핑" compact onRetry={() => void today.refetch()} />;
  const b = today.data.briefing;
  const recent = recentNotes(notes.data, 5, dailyPath);
  const hot = hotNotes(notes.data, 5);
  const counts = countLinks(b.counts);
  const quiet = briefingIsEmpty(b) && !recent.length && !hot.length;

  return (
    <div className="lm-today-briefing">
      {counts.length ? (
        <nav className="lm-today-counts" aria-label="정리할 것">
          {counts.map((c) => (
            <a key={c.key} className="lm-today-count" href={c.href}>
              <span>{c.label}</span>
              <span className="lm-count">{fmtNumber(c.n)}</span>
            </a>
          ))}
        </nav>
      ) : null}

      {quiet ? <p className="lm-today-quiet lm-muted">오늘은 따로 챙길 것이 없어요. 가볍게 시작해요.</p> : null}

      {b.open_loops?.length ? (
        <Section title="열린 할 일" count={b.open_loops.length}>
          <ul className="lm-today-list">
            {b.open_loops.map((l, i) => (
              <LoopRow key={`${l.path}-${l.text}-${i}`} loop={l} date={today.data.date} canToggle={l.kind === 'task' && !!l.path && l.path !== dailyPath} />
            ))}
          </ul>
        </Section>
      ) : null}

      {b.on_this_day?.length ? (
        <Section title="이날의 기록">
          <ul className="lm-today-list">
            {b.on_this_day.map((d) => (
              <li key={`${d.path}-${d.label}`}>
                <a className="lm-row lm-today-row" href={noteHref(d.path)}>
                  <span className="lm-today-row-head">
                    <span className="lm-today-tag">{d.label}</span>
                    <span className="lm-row-title">{d.title}</span>
                  </span>
                  {cleanSnippet(d.snippet) ? <span className="lm-row-sub">{cleanSnippet(d.snippet)}</span> : null}
                </a>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {b.resurfaced?.length ? (
        <Section title="다시 볼 노트">
          <ul className="lm-today-list">
            {b.resurfaced.map((r) => (
              <li key={r.path}>
                <a className="lm-row lm-today-row" href={noteHref(r.path)}>
                  <span className="lm-row-title">{r.title}</span>
                  {cleanSnippet(r.snippet) ? <span className="lm-row-sub">{cleanSnippet(r.snippet)}</span> : null}
                  <span className="lm-row-meta">
                    {r.reason ? <span>{r.reason}</span> : null}
                    {lastSeenLabel(r.last_seen_days) ? <span>{lastSeenLabel(r.last_seen_days)}</span> : null}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {b.recent_ai_writes?.length ? <AiWrites rows={b.recent_ai_writes} /> : null}

      {recent.length ? (
        <Section title="최근 고친 노트">
          <ul className="lm-today-list">
            {recent.map((n) => (
              <li key={n.path}>
                <a className="lm-row lm-today-row lm-today-row-inline" href={noteHref(n.path)}>
                  <span className="lm-row-title">{n.title}</span>
                  <span className="lm-row-meta">
                    {n.tags.slice(0, 2).map((t) => (
                      <span key={t} className="lm-today-hash">#{t}</span>
                    ))}
                    <RelTime ts={n.mtime} />
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {hot.length ? (
        <Section title="자주 찾는 노트" label="검색과 질문에 자주 오른 노트">
          <ul className="lm-today-list">
            {hot.map((n) => (
              <li key={n.path}>
                <a className="lm-row lm-today-row lm-today-row-inline" href={noteHref(n.path)}>
                  <span className="lm-row-title">{n.title}</span>
                  <span className="lm-row-meta">
                    <span>{fmtNumber(n.hits)}번 찾음</span>
                    {n.last_hit ? <RelTime ts={n.last_hit} /> : null}
                  </span>
                </a>
              </li>
            ))}
          </ul>
        </Section>
      ) : null}

      {b.stats && b.stats.documents > 0 ? (
        <p className="lm-today-stats lm-small lm-muted">
          노트 {fmtNumber(b.stats.documents)}개 · 링크 {fmtNumber(b.stats.links)}개
          {b.stats.last_sync ? ` · 마지막 동기화 ${relTime(b.stats.last_sync)}` : ''}
        </p>
      ) : null}
    </div>
  );
}

/** One open loop; tasks can be checked off right here (safely, by expect_mtime). */
function LoopRow({loop, date, canToggle}: {loop: OpenLoop; date: string; canToggle: boolean}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const refresh = () => {
    void qc.invalidateQueries({queryKey: ['today']});
    void qc.invalidateQueries({queryKey: ['raw', loop.path]});
    void qc.invalidateQueries({queryKey: ['note', loop.path]});
    void qc.invalidateQueries({queryKey: ['notes']});
  };

  /**
   * Flip the one task with this text from `checked` to the other state.
   * 'already' when it is in the wanted state already (done elsewhere).
   */
  const flip = async (checked: boolean): Promise<'flipped' | 'already'> => {
    const raw = await api.raw(loop.path);
    const i = findTaskIndex(raw.content, loop.text, checked);
    if (i < 0) {
      if (findTaskIndex(raw.content, loop.text, !checked) >= 0) return 'already';
      throw new Error('노트에서 이 할 일을 하나로 특정하지 못했어요. 노트에서 직접 체크해 주세요');
    }
    await api.save(loop.path, toggleTask(raw.content, i), raw.mtime);
    return 'flipped';
  };

  const check = async () => {
    if (busy || done) return;
    setBusy(true);
    try {
      const r = await flip(false);
      setDone(true);
      if (r === 'already') {
        notify.ok('이미 마친 할 일이에요');
        refresh();
        return;
      }
      notify.ok(`할 일을 마쳤어요 · ${loop.text}`, {
        run: () =>
          void flip(true)
            .then(() => {
              setDone(false);
              refresh();
            })
            .catch((e) => notify.error(e, '되돌리지 못했어요')),
      });
      refresh();
    } catch (e) {
      notify.error(e, '체크하지 못했어요');
    } finally {
      setBusy(false);
    }
  };

  const meta = (
    <span className="lm-row-meta">
      {loop.kind !== 'task' ? <span className="lm-today-tag">{LOOP_KIND[loop.kind] ?? loop.kind}</span> : null}
      <span className="lm-today-loop-src">{loop.title}</span>
      {loop.date && loop.date !== date ? <span>{shortDate(loop.date)}</span> : null}
    </span>
  );

  return (
    <li className={`lm-today-loop${done ? ' is-done' : ''}`}>
      {canToggle ? (
        <span className="lm-today-loop-check">
          <CheckboxInput
            label={`‘${loop.text}’ 마친 것으로 표시`}
            isLabelHidden
            size="sm"
            value={done}
            isLoading={busy}
            isDisabled={done}
            onChange={(v) => {
              if (v) void check();
            }}
          />
        </span>
      ) : (
        <span className="lm-today-loop-check" aria-hidden="true" />
      )}
      {loop.path ? (
        <a className="lm-today-loop-body" href={noteHref(loop.path)}>
          <span className="lm-today-loop-text">{loop.text}</span>
          {meta}
        </a>
      ) : (
        <div className="lm-today-loop-body">
          <span className="lm-today-loop-text">{loop.text}</span>
          {meta}
        </div>
      )}
    </li>
  );
}

/** AI writes of the last days, each undoable (moved to the vault trash, restorable). */
function AiWrites({rows}: {rows: AiWrite[]}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const [target, setTarget] = useState<AiWrite | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => {
    for (const k of ['today', 'notes', 'memories', 'events', 'overview', 'inbox'])
      void qc.invalidateQueries({queryKey: [k]});
  };

  const undo = async () => {
    if (!target) return;
    const t = target;
    setBusy(true);
    try {
      const r = await api.aiTrash(t.path);
      const name = r.moved_to.split(/[\\/]/).pop() ?? r.moved_to;
      notify.ok(`휴지통으로 옮겼어요 · ${t.title}`, {
        label: '되살리기',
        run: () =>
          void api
            .restore(name)
            .then(refresh)
            .catch((e) => notify.error(e, '되살리지 못했어요')),
      });
      refresh();
    } catch (e) {
      notify.error(e, '되돌리지 못했어요');
    } finally {
      setBusy(false);
      setTarget(null);
    }
  };

  return (
    <Section title="최근 AI가 쓴 것">
      <ul className="lm-today-list">
        {rows.map((w) => (
          <li key={w.path} className="lm-today-ai">
            <a className="lm-today-ai-body" href={noteHref(w.path)}>
              <span className="lm-row-title">{w.title}</span>
              <span className="lm-row-meta">
                {w.client ? <Badge label={w.client} /> : null}
                <RelTime ts={w.ts} />
              </span>
            </a>
            {undoable(w) ? <Button label="되돌리기" size="sm" variant="ghost" onClick={() => setTarget(w)} /> : null}
          </li>
        ))}
      </ul>
      <AlertDialog
        isOpen={target !== null}
        onOpenChange={(open) => {
          if (!open && !busy) setTarget(null);
        }}
        title="AI가 쓴 노트를 되돌릴까요?"
        description={
          target
            ? `‘${target.title}’ 노트를 통째로 볼트의 휴지통(.trash)으로 옮겨요. 휴지통에서 언제든 되살릴 수 있어요.`
            : ''
        }
        actionLabel="휴지통으로 옮기기"
        cancelLabel="취소"
        isActionLoading={busy}
        onAction={() => undo()}
      />
    </Section>
  );
}

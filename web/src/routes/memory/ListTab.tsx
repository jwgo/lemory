/** 목록: every typed memory, filterable by type, writer and text. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Selector} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {keepPreviousData, useInfiniteQuery, useQuery} from '@tanstack/react-query';
import {Brain, SearchX} from 'lucide-react';
import {useEffect, useMemo, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import {setParams} from '../../app/router';
import {ui} from '../../app/ui';
import {ErrorState, LoadingRows} from '../../components/common';
import {fmtNumber} from '../../lib/dates';
import {isSubmitEnter} from '../../lib/ime';
import {TYPE_ORDER, dedupeByPath, distinct, fromItem, fromRecall, nextOffset, typeLabel} from './logic';
import {MemoryRowView} from './shared';

const PAGE = 50;

export function ListTab({type, q, client}: {type: string; q: string; client: string}) {
  const list = useInfiniteQuery({
    queryKey: ['memories', {type, q, client}],
    queryFn: ({pageParam}) => api.memories({type: type || undefined, q: q || undefined, client: client || undefined, limit: PAGE, offset: pageParam}),
    initialPageParam: 0,
    getNextPageParam: (_last, pages) => nextOffset(pages),
    placeholderData: keepPreviousData,
  });
  const legacy = list.error instanceof ApiError && list.error.unavailable;
  const clients = useQuery({queryKey: ['clients', 30], queryFn: () => api.clients(30), enabled: !legacy});

  const pages = list.data?.pages ?? [];
  const first = pages[0];
  const rows = useMemo(() => dedupeByPath(pages.flatMap((p) => p.items ?? []).map(fromItem)), [pages]);
  const total = first?.total ?? 0;
  const counts = first?.types ?? {};
  const allCount = Object.values(counts).reduce<number>((n, v) => n + (v ?? 0), 0);

  const clientOptions = useMemo(
    () => distinct([...(clients.data ?? []).map((c) => c.client), ...rows.map((r) => r.client), client || null]),
    [clients.data, rows, client],
  );

  const filtered = Boolean(type || q || client);

  return (
    <div className="lm-memory-list">
      <div className="lm-memory-filters">
        <SearchBox q={q} />
        {!legacy ? (
          <div className="lm-memory-clientfilter">
            <Selector
              label="쓴 클라이언트"
              isLabelHidden
              options={clientOptions}
              value={client || null}
              hasClear
              onChange={(v) => setParams({client: v ?? null})}
              placeholder="모든 클라이언트"
              emptyText="아직 기록된 클라이언트가 없어요"
              searchPlaceholder="클라이언트 찾기"
              size="md"
              width="100%"
            />
          </div>
        ) : null}
      </div>

      <div className="lm-chips lm-memory-types" role="group" aria-label="종류로 거르기">
        <TypeChip label="전체" count={legacy || !first ? null : allCount} on={!type} onClick={() => setParams({type: null})} />
        {TYPE_ORDER.map((t) => (
          <TypeChip key={t} label={typeLabel(t)} count={legacy || !first ? null : (counts[t] ?? 0)} on={type === t} onClick={() => setParams({type: type === t ? null : t})} type={t} />
        ))}
      </div>

      {legacy ? (
        <LegacyList type={type} q={q} />
      ) : list.isPending ? (
        <LoadingRows rows={6} height={64} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={() => void list.refetch()} feature="기억 목록" />
      ) : rows.length === 0 ? (
        filtered ? (
          <EmptyState
            icon={<Icon icon={SearchX} size="lg" />}
            title="조건에 맞는 기억이 없어요"
            description="다른 종류를 고르거나 검색어를 바꿔 보세요."
            actions={<Button label="필터 지우기" onClick={() => setParams({type: null, q: null, client: null})} />}
            headingLevel={2}
          />
        ) : (
          <NoMemories />
        )
      ) : (
        <>
          <p className="lm-small lm-muted lm-memory-total" aria-live="polite">
            {q ? `‘${q}’ 관련 ` : ''}기억 {fmtNumber(total)}개{rows.length < total ? ` 중 ${fmtNumber(rows.length)}개` : ''}
          </p>
          <div className={`lm-rows${list.isPlaceholderData ? ' lm-memory-stale' : ''}`}>
            {rows.map((r) => (
              <MemoryRowView key={r.path} row={r} />
            ))}
          </div>
          {list.hasNextPage ? (
            <div className="lm-memory-more">
              <Button label="더 보기" onClick={() => void list.fetchNextPage()} isLoading={list.isFetchingNextPage} />
            </div>
          ) : null}
        </>
      )}
    </div>
  );
}

function NoMemories() {
  return (
    <EmptyState
      icon={<Icon icon={Brain} size="lg" />}
      title="아직 기억이 없어요"
      description="Claude Code나 Cursor 같은 에이전트를 연결하면, 에이전트가 remember 도구로 남긴 기억이 여기에 모여요."
      actions={<Button label="에이전트 연결하기" onClick={() => ui.open('onboarding')} />}
      headingLevel={2}
    />
  );
}

function TypeChip({label, count, on, onClick, type}: {label: string; count: number | null; on: boolean; onClick: () => void; type?: string}) {
  return (
    <button type="button" className={`lm-chip lm-memory-chip${on ? ' is-on' : ''}`} aria-pressed={on} onClick={onClick} data-type={type}>
      {label}
      {count !== null ? <span className="lm-memory-chip-n">{fmtNumber(count)}</span> : null}
    </button>
  );
}

/** Local text state (IME-safe), pushed to `?q=` after a pause or on Enter. */
export function SearchBox({q, placeholder = '기억 검색 · 비워 두면 최신순'}: {q: string; placeholder?: string}) {
  const [text, setText] = useState(q);
  const sent = useRef(q);

  // follow outside changes (back button, 필터 지우기)
  useEffect(() => {
    if (q !== sent.current) {
      sent.current = q;
      setText(q);
    }
  }, [q]);

  useEffect(() => {
    const v = text.trim();
    if (v === sent.current) return;
    const id = window.setTimeout(() => {
      sent.current = v;
      setParams({q: v || null});
    }, 350);
    return () => window.clearTimeout(id);
  }, [text]);

  const flush = () => {
    const v = text.trim();
    sent.current = v;
    setParams({q: v || null});
  };

  return (
    <div className="lm-memory-search">
      <TextInput
        type="search"
        label="기억 검색"
        isLabelHidden
        value={text}
        onChange={(v) => setText(v)}
        onKeyDown={(e) => {
          if (isSubmitEnter(e)) {
            e.preventDefault();
            flush();
          }
        }}
        placeholder={placeholder}
        startIcon="search"
        hasClear
        width="100%"
        enterKeyHint="search"
        autoComplete="off"
      />
    </div>
  );
}

/** Older servers: no /api/memories, so show the legacy recall results. */
function LegacyList({type, q}: {type: string; q: string}) {
  const r = useQuery({queryKey: ['recall', {q, type, k: 20}], queryFn: () => api.recall({q, type: type || undefined, k: 20})});
  const rows = useMemo(() => dedupeByPath((r.data?.results ?? []).map(fromRecall)), [r.data]);
  return (
    <>
      <p className="lm-small lm-muted lm-memory-quiet">이 서버는 기억 목록을 아직 지원하지 않아서, 회상 결과 20개를 보여 드려요.</p>
      {r.isPending ? (
        <LoadingRows rows={5} height={64} />
      ) : r.isError ? (
        <ErrorState error={r.error} onRetry={() => void r.refetch()} feature="기억 회상" />
      ) : rows.length === 0 ? (
        q || type ? (
          <EmptyState icon={<Icon icon={SearchX} size="lg" />} title="조건에 맞는 기억이 없어요" description="다른 종류를 고르거나 검색어를 바꿔 보세요." headingLevel={2} />
        ) : (
          <NoMemories />
        )
      ) : (
        <div className="lm-rows">
          {rows.map((row) => (
            <MemoryRowView key={row.path} row={row} />
          ))}
        </div>
      )}
    </>
  );
}

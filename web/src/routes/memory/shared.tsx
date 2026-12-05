/** Building blocks shared by the 기억 tabs: rows, the forget flow, cache refresh. */
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Icon} from '@astryxdesign/core/Icon';
import {Token} from '@astryxdesign/core/Token';
import {useMutation, useQueryClient, type QueryClient} from '@tanstack/react-query';
import {Pin} from 'lucide-react';
import {useCallback, useState, type ReactNode} from 'react';
import {api} from '../../api/client';
import {setParams} from '../../app/router';
import {Highlighted, RelTime, errorText, useNotify} from '../../components/common';
import {josa} from '../../lib/hangul';
import {confidenceLabel, forgetErrorText, trashName, typeColor, typeLabel, type MemRow} from './logic';

const MEMORY_KEYS = ['memories', 'memory', 'memory-raw', 'memory-note','anchors', 'recall', 'events', 'clients', 'persona', 'scenes', 'cases', 'case', 'skills', 'overview', 'today', 'notes', 'review'];

/** Everything a memory write can change, refreshed in one go. */
export function invalidateMemory(qc: QueryClient): Promise<unknown> {
  return Promise.all(MEMORY_KEYS.map((k) => qc.invalidateQueries({queryKey: [k]})));
}

/** Open the inspector drawer for a path (keeps the rest of the URL). */
export function openDetail(path: string): void {
  setParams({path});
}

export function TypeToken({type}: {type: string | null | undefined}) {
  if (!type) return null;
  return <Token size="sm" label={typeLabel(type)} color={typeColor(type)} />;
}

export function AnchorMark() {
  return (
    <span className="lm-memory-pin" title="앵커로 고정된 기억">
      <Icon icon={Pin} size="xsm" label="앵커" />
    </span>
  );
}

/** One memory as a divided row; click opens the inspector. */
export function MemoryRowView({row, extra}: {row: MemRow; extra?: ReactNode}) {
  const conf = confidenceLabel(row.confidence);
  return (
    <button type="button" className="lm-row lm-memory-row" onClick={() => openDetail(row.path)}>
      <span className="lm-memory-row-head">
        {row.anchor ? <AnchorMark /> : null}
        <span className="lm-row-title">{row.title}</span>
        <TypeToken type={row.type} />
      </span>
      {row.snippet ? <Highlighted className="lm-row-sub" text={row.snippet} /> : null}
      <span className="lm-row-meta">
        {row.client ? <span className="lm-memory-client">{row.client}</span> : null}
        {row.case ? <span>케이스 {row.case}</span> : null}
        {row.status ? <span className={`lm-memory-status is-${row.status}`}>{row.status === 'open' ? '미해결' : row.status}</span> : null}
        {conf ? <span>{conf}</span> : null}
        {row.revisions && row.revisions > 1 ? <span>변천 {row.revisions}</span> : null}
        {row.hits ? <span>조회 {row.hits}</span> : null}
        {extra}
        {row.mtime ? <RelTime ts={row.mtime} /> : null}
      </span>
    </button>
  );
}

/**
 * The 잊기 flow: confirm → `/memory/trash` → toast with 되돌리기 (restores
 * from the vault trash by its bare file name). Render `element` once.
 */
export function useForget(onForgotten?: (path: string) => void) {
  const qc = useQueryClient();
  const notify = useNotify();
  const [target, setTarget] = useState<{path: string; title: string} | null>(null);

  const restore = useCallback(
    async (movedTo: string) => {
      try {
        const r = await api.restore(trashName(movedTo));
        notify.ok(`되살렸어요 · ${r.restored}`);
      } catch (e) {
        notify.error(e, '되살리지 못했어요');
      }
      await invalidateMemory(qc);
    },
    [notify, qc],
  );

  const m = useMutation({
    mutationFn: (path: string) => api.aiTrash(path),
    onSuccess: async (r, path) => {
      onForgotten?.(path);
      notify.ok('잊었어요 · 볼트 휴지통으로 옮겼어요', {label: '되돌리기', run: () => void restore(r.moved_to)});
      void invalidateMemory(qc);
    },
    onError: (e) => notify.error(new Error(forgetErrorText(errorText(e))), '잊지 못했어요'),
  });

  const element = (
    <AlertDialog
      isOpen={target !== null}
      onOpenChange={(open) => {
        if (!open && !m.isPending) setTarget(null);
      }}
      title="이 기억을 잊을까요?"
      description={
        target
          ? `‘${target.title}’${josa(target.title, '을/를').slice(target.title.length)} 볼트의 휴지통(.trash)으로 옮겨요. AI가 다시 찾지 못하게 되고, 휴지통에서 언제든 되살릴 수 있어요.`
          : ''
      }
      actionLabel="잊기"
      cancelLabel="취소"
      isActionLoading={m.isPending}
      onAction={async () => {
        if (!target) return;
        try {
          await m.mutateAsync(target.path);
        } catch {
          /* toast already shown */
        }
        setTarget(null);
      }}
    />
  );

  return {ask: (path: string, title: string) => setTarget({path, title}), element, isPending: m.isPending};
}

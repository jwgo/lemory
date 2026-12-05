/** 승인: AI-written notes waiting in memory_approval mode. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {Inbox} from 'lucide-react';
import {useMemo, useRef, useState} from 'react';
import {api} from '../../api/client';
import type {PendingNote} from '../../api/types';
import {href, navigate, noteHref} from '../../app/router';
import {ErrorState, RelTime, useNotify} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {splitFrontmatter} from '../../lib/obsidian';
import {REVIEW_KEY, focusRow, useQueueKeys} from './data';
import {rejectMessage, trashName, type Section} from './model';

function Preview({path}: {path: string}) {
  const q = useQuery({queryKey: ['review', 'raw', path], queryFn: () => api.raw(path), staleTime: 30_000, retry: false});
  if (q.isPending) return <div className="lm-review-preview is-loading" aria-busy="true" aria-label="미리보기 불러오는 중" />;
  if (q.isError) return <p className="lm-review-preview lm-muted lm-small">미리보기를 불러오지 못했어요.</p>;
  const body = splitFrontmatter(q.data.content).body.trim();
  return (
    <div className="lm-review-preview">
      {body ? <NoteMarkdown source={body} density="compact" headingLevelStart={3} /> : <p className="lm-muted lm-small">본문이 비어 있어요.</p>}
    </div>
  );
}

export function ApprovalsTab({section, active, onRetry}: {section: Section<PendingNote[]>; active: boolean; onRetry: () => void}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const listRef = useRef<HTMLUListElement>(null);
  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [cursor, setCursor] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);

  const rows = useMemo(() => (section.ok ? section.data.filter((r) => !hidden.has(r.path)) : []), [section, hidden]);
  const at = Math.min(cursor, Math.max(0, rows.length - 1));
  const current = rows[at];

  const refresh = () => {
    void qc.invalidateQueries({queryKey: REVIEW_KEY});
    void qc.invalidateQueries({queryKey: ['today']});
  };
  const hide = (path: string, on: boolean) =>
    setHidden((s) => {
      const n = new Set(s);
      if (on) n.add(path);
      else n.delete(path);
      return n;
    });

  const approve = async (r: PendingNote) => {
    if (busy) return;
    setBusy(r.path);
    try {
      await api.approve(r.path);
      hide(r.path, true);
      notify.ok(`승인했어요 · ${r.title}`);
      void qc.invalidateQueries({queryKey: ['notes']});
      refresh();
    } catch (e) {
      notify.error(rejectMessage(e) ?? e, '승인하지 못했어요');
    } finally {
      setBusy(null);
    }
  };

  const reject = async (r: PendingNote) => {
    if (busy) return;
    setBusy(r.path);
    try {
      const res = await api.aiTrash(r.path);
      hide(r.path, true);
      refresh();
      notify.ok(`거절해서 휴지통으로 옮겼어요 · ${r.title}`, {
        label: '되돌리기',
        run: () => {
          void api
            .restore(trashName(res.moved_to))
            .then(() => {
              hide(r.path, false);
              refresh();
              notify.ok('되돌렸어요 · 다시 승인을 기다려요');
            })
            .catch((e: unknown) => notify.error(e, '되돌리지 못했어요'));
        },
      });
    } catch (e) {
      notify.error(rejectMessage(e) ?? e, '거절하지 못했어요');
    } finally {
      setBusy(null);
    }
  };

  const move = (d: number) => {
    const n = Math.min(rows.length - 1, Math.max(0, at + d));
    setCursor(n);
    focusRow(listRef.current, n);
  };

  useQueueKeys(active && rows.length > 0, (e, letter) => {
    const inList = e.target instanceof Node && !!listRef.current?.contains(e.target);
    if (letter === 'j' || (inList && e.key === 'ArrowDown')) {
      move(1);
      return true;
    }
    if (letter === 'k' || (inList && e.key === 'ArrowUp')) {
      move(-1);
      return true;
    }
    if (!current || e.repeat || busy || e.shiftKey) return false;
    if (letter === 'a') void approve(current);
    else if (letter === 'x') void reject(current);
    else if (letter === 'o') navigate(noteHref(current.path));
    else return false;
    return true;
  });

  if (!section.ok) return <ErrorState error={section.error} onRetry={onRetry} feature="승인" />;

  if (rows.length === 0)
    return (
      <div className="lm-review-empty">
        <EmptyState
          icon={<Icon icon={Inbox} size="lg" />}
          title="승인할 기록이 없어요"
          description="설정에서 memory_approval을 켜면 AI가 쓴 기록이 여기서 기다려요."
          actions={<Button label="설정 열기" onClick={() => navigate(href('settings'))} />}
          headingLevel={2}
        />
      </div>
    );

  return (
    <div className="lm-review-queue">
      <div className="lm-review-toolbar">
        <span className="lm-review-progress-num" aria-live="polite">
          {at + 1} / {rows.length}
        </span>
        <span className="lm-muted lm-small">AI가 쓴 기록을 읽어 보고 남길지 정해요</span>
      </div>
      <ul className="lm-rows lm-review-list" ref={listRef} aria-label="승인 대기">
        {rows.map((r, i) => {
          const on = i === at;
          const mtime = typeof r.mtime === 'number' ? r.mtime : null;
          return (
            <li
              key={r.path}
              data-row={i}
              tabIndex={on ? 0 : -1}
              className={`lm-row lm-review-row${on ? ' is-active' : ''}`}
              aria-current={on ? 'true' : undefined}
              aria-label={r.title}
              onFocus={() => setCursor(i)}
              onClick={() => setCursor(i)}
            >
              <div className="lm-review-row-head">
                <div className="lm-review-row-text">
                  <Link href={noteHref(r.path)} color="primary" weight="medium" maxLines={1}>
                    {r.title}
                  </Link>
                  <div className="lm-row-meta">
                    <span className="lm-mono">{r.path}</span>
                    {mtime ? <RelTime ts={mtime} /> : null}
                  </div>
                </div>
                <div className="lm-review-actions">
                  <Button label="승인" size="sm" variant={on ? 'primary' : 'secondary'} isLoading={busy === r.path} onClick={() => void approve(r)} />
                  <Button label="거절" size="sm" variant="ghost" isDisabled={busy === r.path} onClick={() => void reject(r)} />
                </div>
              </div>
              {on ? <Preview path={r.path} /> : null}
            </li>
          );
        })}
      </ul>
      <p className="lm-review-hint lm-muted lm-small">J · K 이동 · A 승인 · X 거절 · O 노트 열기</p>
    </div>
  );
}

/** 끊긴 연결: link suggestions (unlinked mentions) plus the drift scan. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {useQueryClient, type UseQueryResult} from '@tanstack/react-query';
import {Link2} from 'lucide-react';
import {useMemo, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import type {Drift, LinkSuggestion} from '../../api/types';
import {navigate, noteHref} from '../../app/router';
import {ErrorState, LoadingRows, SectionTitle, useNotify} from '../../components/common';
import {fmtNumber} from '../../lib/dates';
import {LINKS_KEY, focusRow, useQueueKeys, type Dismissed} from './data';
import {insertWikilink} from './linkify';
import {driftTotal, fileTitle, suggestionKey, type Section} from './model';

const DRIFT_PAGE = 30;

/** The snippet with the mention marked. */
function Mention({text, title}: {text: string; title: string}) {
  const i = title ? text.toLowerCase().indexOf(title.toLowerCase()) : -1;
  if (i < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, i)}
      <mark className="lm-hit">{text.slice(i, i + title.length)}</mark>
      {text.slice(i + title.length)}
    </>
  );
}

function DriftGroup({
  title,
  rows,
  describe,
}: {
  title: string;
  rows: Array<{note: string; target?: string; duplicate_of?: string}>;
  describe: (r: {note: string; target?: string; duplicate_of?: string}) => string;
}) {
  const [all, setAll] = useState(false);
  if (!rows.length) return null;
  const shown = all ? rows : rows.slice(0, DRIFT_PAGE);
  return (
    <section className="lm-review-group">
      <SectionTitle count={rows.length}>{title}</SectionTitle>
      <ul className="lm-rows">
        {shown.map((r, i) => (
          <li key={`${r.note}\u0002${r.target ?? r.duplicate_of ?? ''}\u0002${i}`}>
            <a className="lm-row" href={noteHref(r.note, 'edit')} aria-label={`${fileTitle(r.note)} 열어서 고치기`}>
              <span className="lm-row-title">{fileTitle(r.note)}</span>
              <span className="lm-row-sub">{describe(r)}</span>
              <span className="lm-row-meta lm-mono">{r.note}</span>
            </a>
          </li>
        ))}
      </ul>
      {rows.length > DRIFT_PAGE ? (
        <Button label={all ? '접기' : `모두 보기 (${rows.length})`} size="sm" variant="ghost" onClick={() => setAll((v) => !v)} />
      ) : null}
    </section>
  );
}

export function LinksTab({
  drift,
  links,
  dismissed: ignoredKeys,
  active,
  onRetry,
}: {
  drift: Section<Drift>;
  links: UseQueryResult<LinkSuggestion[]>;
  dismissed: Dismissed;
  active: boolean;
  onRetry: () => void;
}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const listRef = useRef<HTMLUListElement>(null);
  const dismissed = ignoredKeys.set;
  const [done, setDone] = useState<Set<string>>(() => new Set());
  const [cursor, setCursor] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);

  const rows = useMemo(
    () => (links.data ?? []).filter((s) => !dismissed.has(suggestionKey(s)) && !done.has(suggestionKey(s))),
    [links.data, dismissed, done],
  );
  const at = Math.min(cursor, Math.max(0, rows.length - 1));
  const current = rows[at];

  const markDone = (key: string, on: boolean) =>
    setDone((s) => {
      const n = new Set(s);
      if (on) n.add(key);
      else n.delete(key);
      return n;
    });

  const refresh = (path: string) => {
    void qc.invalidateQueries({queryKey: LINKS_KEY});
    void qc.invalidateQueries({queryKey: ['review', 'data']});
    void qc.invalidateQueries({queryKey: ['raw', path]});
    void qc.invalidateQueries({queryKey: ['notes']});
  };

  const insert = async (s: LinkSuggestion) => {
    if (busy) return;
    const key = suggestionKey(s);
    setBusy(key);
    try {
      const raw = await api.raw(s.from_path);
      const res = insertWikilink(raw.content, s.to_title);
      if (!res) {
        notify.ok(`본문에서 ‘${s.to_title}’ 언급을 찾지 못했어요. 노트에서 직접 넣어 주세요`, {
          label: '노트 열기',
          run: () => navigate(noteHref(s.from_path, 'edit')),
        });
        return;
      }
      const saved = await api.save(s.from_path, res.content, raw.mtime);
      markDone(key, true);
      refresh(s.from_path);
      notify.ok(`${res.link} 링크를 넣었어요 · ${s.from_title}`, {
        label: '되돌리기',
        run: () => {
          void api
            .save(s.from_path, raw.content, saved.mtime)
            .then(() => {
              markDone(key, false);
              refresh(s.from_path);
              notify.ok('링크를 뺐어요');
            })
            .catch((e: unknown) => notify.error(e, '되돌리지 못했어요'));
        },
      });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) {
        notify.error('노트가 그사이 바뀌었어요. 제안을 새로 불러올게요');
        refresh(s.from_path);
      } else notify.error(e, '링크를 넣지 못했어요');
    } finally {
      setBusy(null);
    }
  };

  const ignore = (s: LinkSuggestion) => {
    ignoredKeys.add(suggestionKey(s));
    requestAnimationFrame(() => focusRow(listRef.current, at));
  };
  const showIgnored = ignoredKeys.clear;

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
    if (letter === 'a') void insert(current);
    else if (letter === 'x') ignore(current);
    else if (letter === 'o') navigate(noteHref(current.from_path));
    else return false;
    return true;
  });

  const ignoredCount = (links.data ?? []).filter((s) => dismissed.has(suggestionKey(s))).length;
  const d = drift.ok ? drift.data : null;
  const nothing = links.isSuccess && rows.length === 0 && !!d && driftTotal(d) === 0;

  return (
    <div className="lm-review-queue">
      {nothing ? (
        <div className="lm-review-empty">
          <EmptyState
            icon={<Icon icon={Link2} size="lg" />}
            title="끊긴 연결이 없어요"
            description={`노트 ${fmtNumber(d?.notes_scanned ?? 0)}개를 살펴봤어요. 깨진 링크도, 이어 줄 만한 언급도 없어요.`}
            actions={ignoredCount ? <Button label={`무시한 제안 ${ignoredCount}건 다시 보기`} onClick={showIgnored} /> : undefined}
            headingLevel={2}
          />
        </div>
      ) : null}

      {!nothing ? (
        <section className="lm-review-group">
          <SectionTitle
            count={links.isSuccess ? rows.length : undefined}
            action={ignoredCount ? <Button label={`무시한 ${ignoredCount}건 다시 보기`} size="sm" variant="ghost" onClick={showIgnored} /> : undefined}
          >
            이어 줄 만한 언급
          </SectionTitle>
          {links.isPending ? (
            <LoadingRows rows={3} height={56} />
          ) : links.isError ? (
            <ErrorState error={links.error} onRetry={() => void links.refetch()} feature="링크 제안" compact />
          ) : rows.length === 0 ? (
            <p className="lm-muted lm-small lm-review-none">본문에서 다른 노트 제목을 말하는데 링크가 없는 곳이 없어요.</p>
          ) : (
            <>
              <div className="lm-review-toolbar">
                <span className="lm-review-progress-num" aria-live="polite">
                  {at + 1} / {rows.length}
                </span>
                <span className="lm-muted lm-small">링크 넣기는 노트 본문의 첫 언급을 [[링크]]로 바꿔요</span>
              </div>
              <ul className="lm-rows lm-review-list" ref={listRef} aria-label="링크 제안">
                {rows.map((s, i) => {
                  const on = i === at;
                  const key = suggestionKey(s);
                  return (
                    <li
                      key={key}
                      data-row={i}
                      tabIndex={on ? 0 : -1}
                      className={`lm-row lm-review-row${on ? ' is-active' : ''}`}
                      aria-current={on ? 'true' : undefined}
                      aria-label={`${s.from_title}에 ${s.to_title} 링크 제안`}
                      onFocus={() => setCursor(i)}
                      onClick={() => setCursor(i)}
                    >
                      <div className="lm-review-row-head">
                        <div className="lm-review-row-text">
                          <div className="lm-review-linkline">
                            <Link href={noteHref(s.from_path)} color="primary" weight="medium" maxLines={1}>
                              {s.from_title}
                            </Link>
                            <span className="lm-muted" aria-hidden="true">
                              →
                            </span>
                            <Link href={noteHref(s.to_path)} color="secondary" maxLines={1}>
                              {s.suggestion || `[[${s.to_title}]]`}
                            </Link>
                          </div>
                          {s.snippet ? (
                            <p className="lm-review-snippet-line">
                              <Mention text={s.snippet} title={s.to_title} />
                            </p>
                          ) : null}
                        </div>
                        <div className="lm-review-actions">
                          <Button label="링크 넣기" size="sm" isLoading={busy === key} onClick={() => void insert(s)} />
                          <Button label="무시" size="sm" variant="ghost" onClick={() => ignore(s)} />
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ul>
              <p className="lm-review-hint lm-muted lm-small">J · K 이동 · A 링크 넣기 · X 무시 · O 노트 열기</p>
            </>
          )}
        </section>
      ) : null}

      {!drift.ok ? (
        <section className="lm-review-group">
          <SectionTitle>끊긴 링크</SectionTitle>
          <ErrorState error={drift.error} onRetry={onRetry} feature="끊긴 링크 검사" compact />
        </section>
      ) : d && !nothing ? (
        <>
          <DriftGroup title="깨진 위키링크" rows={d.broken_wikilinks} describe={(r) => `[[${r.target ?? ''}]] 노트가 없어요`} />
          <DriftGroup title="없는 파일 링크" rows={d.missing_file_links} describe={(r) => `${r.target ?? ''} 파일을 찾을 수 없어요`} />
          <DriftGroup
            title="정리되지 않은 중복 표시"
            rows={d.unresolved_duplicates}
            describe={(r) => `[[${r.duplicate_of ?? r.target ?? ''}]]와 중복일 수 있다고 표시돼 있어요`}
          />
          <p className="lm-muted lm-small lm-review-scanned">
            {driftTotal(d) ? '항목을 누르면 노트를 편집 모드로 열어요 · ' : '깨진 링크가 없어요 · '}노트 {fmtNumber(d.notes_scanned)}개를 검사했어요
          </p>
        </>
      ) : null}
    </div>
  );
}

/** Centre pane without an open note: the filtered list, a calm landing, or the trash. */
import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Selector} from '@astryxdesign/core/Selector';
import {useQuery} from '@tanstack/react-query';
import {FilePlus2, FileSearch, Flame, FolderTree, Link2, Sparkles, Trash2} from 'lucide-react';
import {useEffect, useMemo, useRef, useState} from 'react';
import {api} from '../../api/client';
import type {NoteRow, TrashEntry} from '../../api/types';
import {useIndexProgress} from '../../app/server';
import {href, noteHref} from '../../app/router';
import {ui} from '../../app/ui';
import {ErrorState, LoadingRows, RelTime} from '../../components/common';
import {fmtBytes, fmtNumber} from '../../lib/dates';
import {startNoteDrag, useNoteMutations} from './hooks';
import {folderOf, hotNotes, SORT_LABEL, SORTS, type ListFilter, type SortKey} from './logic';

const PAGE = 200;

interface Props {
  notes: NoteRow[] | undefined;
  notesError: unknown;
  onRetry: () => void;
  rows: NoteRow[];
  filter: ListFilter;
  sort: SortKey;
  onSort: (s: SortKey) => void;
  cursor: number;
  onCursor: (i: number) => void;
  onSaveView: () => void;
  onNew: () => void;
  /** Small screens: open the folder/tag drawer. */
  onOpenNav?: () => void;
  onClearQuery: () => void;
}

function NoteRowLink({n, active, showFolder}: {n: NoteRow; active: boolean; showFolder: boolean}) {
  const folder = folderOf(n.path);
  return (
    <a
      className={`lm-row lm-notes-row${active ? ' is-cursor' : ''}`}
      href={noteHref(n.path)}
      draggable
      onDragStart={(e) => startNoteDrag(e, n.path)}
      data-path={n.path}
    >
      <span className="lm-row-title">{n.title}</span>
      {n.snippet ? <span className="lm-row-sub">{n.snippet}</span> : null}
      <span className="lm-row-meta">
        {showFolder && folder ? <span className="lm-notes-folder">{folder}</span> : null}
        <RelTime ts={n.mtime} />
        {n.links_in + n.links_out ? (
          <span title={`나가는 링크 ${n.links_out}개 · 들어오는 링크 ${n.links_in}개`}>
            ↗{n.links_out} ↘{n.links_in}
          </span>
        ) : null}
        <span title="색인된 조각 수">{n.chunks}조각</span>
        {n.hits ? <span title="검색·질문 결과에 오른 횟수">참조 {n.hits}회</span> : null}
        {n.tags.slice(0, 3).map((t) => (
          <span key={t} className="lm-notes-tagtext">
            #{t}
          </span>
        ))}
      </span>
    </a>
  );
}

function MiniList({title, icon, rows, note}: {title: string; icon: typeof Flame; rows: NoteRow[]; note?: (n: NoteRow) => string}) {
  if (!rows.length) return null;
  return (
    <section className="lm-notes-mini" aria-label={title}>
      <h2 className="lm-notes-mini-h">
        <Icon icon={icon} size="sm" />
        {title}
      </h2>
      <ul>
        {rows.map((n) => (
          <li key={n.path}>
            <a href={noteHref(n.path)} className="lm-notes-mini-row">
              <span className="lm-notes-mini-title">{n.title}</span>
              <span className="lm-notes-mini-meta">{note ? note(n) : <RelTime ts={n.mtime} />}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}

function EmptyVault() {
  const progress = useIndexProgress();
  if (progress?.state === 'indexing') {
    return (
      <EmptyState
        icon={<Icon icon={Sparkles} size="lg" />}
        title="노트를 읽어 들이는 중이에요"
        description={progress.message ?? `색인 ${fmtNumber(progress.done)}/${fmtNumber(progress.total)}`}
        headingLevel={2}
      />
    );
  }
  return (
    <EmptyState
      icon={<Icon icon={FilePlus2} size="lg" />}
      title="아직 노트가 없어요"
      description="새 노트를 만들거나 빠른 기록으로 한 줄 남겨 보세요. 카카오톡 대화나 HWP 문서도 가져올 수 있고, 볼트 폴더에 .md 파일을 넣으면 바로 여기에 나타나요."
      headingLevel={2}
      actions={
        <>
          <Button label="새 노트" variant="primary" onClick={() => ui.open('newNote')} />
          <Button label="빠른 기록" onClick={() => ui.open('capture')} />
          <Button label="가져오기 안내" variant="ghost" onClick={() => ui.open('onboarding')} />
        </>
      }
    />
  );
}

export function NoteList(p: Props) {
  const [limit, setLimit] = useState(PAGE);
  const listRef = useRef<HTMLDivElement>(null);
  const filtered = !!(p.filter.folder || p.filter.tag || p.filter.q.trim());
  useEffect(() => setLimit(PAGE), [p.filter.folder, p.filter.tag, p.filter.q, p.sort]);

  // keep the keyboard cursor visible
  useEffect(() => {
    if (p.cursor < 0) return;
    if (p.cursor >= limit) setLimit(Math.ceil((p.cursor + 1) / PAGE) * PAGE);
    const el = listRef.current?.querySelector<HTMLElement>(`.lm-notes-row-wrap:nth-child(${p.cursor + 1})`);
    el?.scrollIntoView({block: 'nearest'});
  }, [p.cursor, limit]);

  const landing = useMemo(() => {
    if (filtered || !p.notes?.length) return null;
    const recent = [...p.notes].sort((a, b) => b.mtime - a.mtime).slice(0, 6);
    return {recent, hot: hotNotes(p.notes)};
  }, [filtered, p.notes]);

  const title = p.filter.tag ? `#${p.filter.tag}` : p.filter.folder ? p.filter.folder.split('/').pop() : '모든 노트';
  const crumbs = p.filter.folder && !p.filter.tag ? p.filter.folder.split('/') : [];

  if (p.notesError) {
    return (
      <div className="lm-notes-listpane">
        <ErrorState error={p.notesError} onRetry={p.onRetry} feature="노트 목록" />
      </div>
    );
  }
  if (p.notes && p.notes.length === 0) {
    return (
      <div className="lm-notes-listpane">
        <EmptyVault />
      </div>
    );
  }

  return (
    <div className="lm-notes-listpane">
      <header className="lm-notes-listhead">
        <div className="lm-notes-listhead-text">
          {crumbs.length > 1 ? (
            <nav className="lm-notes-crumbs" aria-label="상위 폴더">
              {crumbs.slice(0, -1).map((c, i) => (
                <span key={i}>
                  <a href={href('notes', '', {folder: crumbs.slice(0, i + 1).join('/')})}>{c}</a>
                  <span aria-hidden> › </span>
                </span>
              ))}
            </nav>
          ) : null}
          <h1 className="lm-notes-listtitle">{title}</h1>
          <p className="lm-muted lm-small">
            {p.notes ? `노트 ${fmtNumber(p.rows.length)}개` : '불러오는 중…'}
            {p.filter.q.trim() ? ` · ‘${p.filter.q.trim()}’로 거름` : ''}
          </p>
        </div>
        <div className="lm-notes-listhead-actions">
          {p.onOpenNav ? <Button label="폴더·태그" icon={<Icon icon={FolderTree} />} size="sm" onClick={p.onOpenNav} /> : null}
          <Selector
            label="정렬"
            isLabelHidden
            size="sm"
            variant="ghost"
            value={p.sort}
            onChange={(v) => v && p.onSort(v as SortKey)}
            options={SORTS.map((s) => ({value: s, label: SORT_LABEL[s]}))}
          />
          <Button label="보기 저장" size="sm" variant="ghost" onClick={p.onSaveView} tooltip="지금 폴더·태그·거르기·정렬을 왼쪽에 저장해 둬요" />
          <Button label="새 노트" size="sm" variant="primary" icon={<Icon icon={FilePlus2} />} onClick={p.onNew} />
        </div>
      </header>

      {landing ? (
        <div className="lm-notes-landing">
          <MiniList title="최근 고친 노트" icon={Sparkles} rows={landing.recent} />
          <MiniList
            title={landing.hot.by === 'hits' ? '자주 찾은 노트' : '많이 연결된 노트'}
            icon={landing.hot.by === 'hits' ? Flame : Link2}
            rows={landing.hot.rows}
            note={(n) => (landing.hot.by === 'hits' ? `참조 ${n.hits}회` : `백링크 ${n.links_in}개`)}
          />
        </div>
      ) : null}

      {!p.notes ? (
        <LoadingRows rows={8} height={56} />
      ) : p.rows.length === 0 ? (
        <EmptyState
          icon={<Icon icon={FileSearch} size="lg" />}
          title="맞는 노트가 없어요"
          description={p.filter.q.trim() ? '거르는 말을 줄이거나 초성으로 찾아보세요.' : '이 폴더나 태그에는 아직 노트가 없어요.'}
          headingLevel={2}
          actions={p.filter.q.trim() ? <Button label="거르기 지우기" onClick={p.onClearQuery} /> : <Button label="이 폴더에 새 노트" onClick={p.onNew} />}
        />
      ) : (
        <>
          {landing ? <h2 className="lm-notes-allh">모든 노트</h2> : null}
          <div className="lm-rows lm-notes-rows" ref={listRef} aria-label="노트 목록" role="list">
            {p.rows.slice(0, limit).map((n, i) => (
              <div role="listitem" key={n.path} className="lm-notes-row-wrap" onMouseDown={() => p.onCursor(i)}>
                <NoteRowLink n={n} active={i === p.cursor} showFolder={!p.filter.folder || !!p.filter.tag} />
              </div>
            ))}
          </div>
          {p.rows.length > limit ? (
            <div className="lm-notes-more">
              <Button label={`${fmtNumber(p.rows.length - limit)}개 더 보기`} variant="ghost" onClick={() => setLimit(limit + PAGE)} />
            </div>
          ) : null}
          <p className="lm-notes-hint lm-muted lm-small">
            <kbd>j</kbd>/<kbd>k</kbd> 로 고르고 <kbd>Enter</kbd> 로 열어요. 노트를 왼쪽 폴더로 끌어다 놓으면 옮겨져요.
          </p>
        </>
      )}
    </div>
  );
}

export function TrashList({onRestored, onOpenNav}: {onRestored: (path: string) => void; onOpenNav?: () => void}) {
  const q = useQuery({queryKey: ['trash'], queryFn: api.trash});
  const {restore} = useNoteMutations();
  const [purging, setPurging] = useState<TrashEntry | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  return (
    <div className="lm-notes-listpane">
      <header className="lm-notes-listhead">
        <div className="lm-notes-listhead-text">
          <h1 className="lm-notes-listtitle">휴지통</h1>
          <p className="lm-muted lm-small">지운 노트는 볼트의 .trash 폴더에 있어요. 되살리면 원래 폴더로 돌아가요.</p>
        </div>
        {onOpenNav ? (
          <div className="lm-notes-listhead-actions">
            <Button label="폴더·태그" icon={<Icon icon={FolderTree} />} size="sm" onClick={onOpenNav} />
          </div>
        ) : null}
      </header>
      {q.isPending ? (
        <LoadingRows rows={4} />
      ) : q.isError ? (
        <ErrorState error={q.error} onRetry={() => void q.refetch()} feature="휴지통" />
      ) : !q.data.length ? (
        <EmptyState icon={<Icon icon={Trash2} size="lg" />} title="휴지통이 비어 있어요" description="지운 노트는 여기 모였다가 원래 폴더로 되살릴 수 있어요." headingLevel={2} />
      ) : (
        <div className="lm-rows" role="list" aria-label="휴지통의 노트">
          {q.data.map((t) => (
            <div key={t.name} className="lm-row lm-notes-trashrow" role="listitem">
              <span className="lm-row-title">{t.name.replace(/\.md$/i, '')}</span>
              <span className="lm-row-sub">원래 위치: {t.original || '기록 없음 (볼트 맨 위로 되살려요)'}</span>
              <span className="lm-row-meta">
                <RelTime ts={t.mtime} />
                <span>{fmtBytes(t.size)}</span>
                <span className="lm-notes-spacer" />
                <Button
                  label="되살리기"
                  size="sm"
                  isLoading={busy === t.name}
                  clickAction={async () => {
                    setBusy(t.name);
                    try {
                      const r = await restore(t.name);
                      if (r) onRestored(r);
                    } finally {
                      setBusy(null);
                    }
                  }}
                />
                <Button label="완전히 지우기" size="sm" variant="ghost" onClick={() => setPurging(t)} />
              </span>
            </div>
          ))}
        </div>
      )}
      <PurgeDialog entry={purging} onClose={() => setPurging(null)} />
    </div>
  );
}

function PurgeDialog({entry, onClose}: {entry: TrashEntry | null; onClose: () => void}) {
  const [busy, setBusy] = useState(false);
  const {purge} = useNoteMutations();
  return (
    <AlertDialog
      isOpen={entry !== null}
      onOpenChange={(o) => !o && onClose()}
      title="완전히 지울까요?"
      description={entry ? `‘${entry.name.replace(/\.md$/i, '')}’ 노트를 휴지통에서도 지워요. 되돌릴 수 없어요.` : ''}
      actionLabel="완전히 지우기"
      cancelLabel="그대로 두기"
      isActionLoading={busy}
      onAction={async () => {
        if (!entry) return;
        setBusy(true);
        await purge(entry.name);
        setBusy(false);
        onClose();
      }}
    />
  );
}

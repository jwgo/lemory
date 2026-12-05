/** Left pane: filter box, saved views, folder tree (with notes), tags, trash. */
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Bookmark, ChevronRight, FileText, Folder, FolderOpen, Hash, Library, Plus, Trash2} from 'lucide-react';
import {useDeferredValue, useMemo, useState, type ReactNode} from 'react';
import type {NoteRow, TagCount} from '../../api/types';
import {href, noteHref} from '../../app/router';
import {ErrorState, LoadingRows} from '../../components/common';
import {DRAG_TYPE, startNoteDrag} from './hooks';
import {buildTree, filterNotes, sameView, type FolderNode, type ListFilter, type SavedView, type SortKey} from './logic';

const NOTE_CAP = 60;

interface Props {
  notes: NoteRow[] | undefined;
  notesError: unknown;
  onRetry: () => void;
  tags: TagCount[] | undefined;
  trashCount: number | null;
  filter: ListFilter;
  sort: SortKey;
  isTrash: boolean;
  openPath: string | null;
  q: string;
  onQ: (q: string) => void;
  views: SavedView[];
  onApplyView: (v: SavedView) => void;
  onDeleteView: (i: number) => void;
  expanded: Set<string>;
  onToggle: (folder: string) => void;
  onMove: (src: string, folder: string) => void;
  onNew: () => void;
  /** Called after any navigation (closes the drawer on small screens). */
  onNavigate?: () => void;
}

function DropTarget({folder, onMove, className, depth = 0, children}: {folder: string; onMove: Props['onMove']; className: string; depth?: number; children: ReactNode}) {
  const [over, setOver] = useState(false);
  return (
    <div
      className={`${className}${over ? ' is-drop' : ''}`}
      style={{['--depth' as string]: depth}}
      onDragOver={(e) => {
        if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = 'move';
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        setOver(false);
        const src = e.dataTransfer.getData(DRAG_TYPE);
        if (!src) return;
        e.preventDefault();
        onMove(src, folder);
      }}
    >
      {children}
    </div>
  );
}

export function Navigator(p: Props) {
  const dq = useDeferredValue(p.q);
  const searching = dq.trim().length > 0;
  const tree = useMemo(() => {
    if (!p.notes) return null;
    const rows = searching ? filterNotes(p.notes, {folder: '', tag: null, q: dq}) : p.notes;
    return buildTree(rows);
  }, [p.notes, dq, searching]);
  const [allTags, setAllTags] = useState(false);
  const unfiltered = !p.isTrash && !p.filter.folder && !p.filter.tag;

  const noteRow = (n: NoteRow, depth: number) => (
    <li key={n.path}>
      <a
        className={`lm-notes-tree-row is-note${p.openPath === n.path ? ' is-active' : ''}`}
        style={{['--depth' as string]: depth}}
        href={noteHref(n.path)}
        draggable
        onDragStart={(e) => startNoteDrag(e, n.path)}
        onClick={p.onNavigate}
        aria-current={p.openPath === n.path ? 'page' : undefined}
        title={n.path}
      >
        <Icon icon={FileText} size="sm" className="lm-notes-tree-icon" />
        <span className="lm-notes-tree-name">{n.title}</span>
      </a>
    </li>
  );

  const folderRows = (node: FolderNode, depth: number): ReactNode => (
    <>
      {node.folders.map((f) => {
        const open = searching || p.expanded.has(f.full);
        const active = !p.isTrash && !p.filter.tag && p.filter.folder === f.full && !p.openPath;
        return (
          <li key={f.full}>
            <DropTarget folder={f.full} onMove={p.onMove} depth={depth} className={`lm-notes-tree-row is-folder${active ? ' is-active' : ''}`}>
              <button
                type="button"
                className="lm-notes-twisty"
                aria-expanded={open}
                aria-label={`${f.name} ${open ? '접기' : '펼치기'}`}
                onClick={() => p.onToggle(f.full)}
                disabled={searching}
              >
                <ChevronRight size={14} aria-hidden className={open ? 'is-open' : undefined} />
              </button>
              <a className="lm-notes-tree-link" href={href('notes', '', {folder: f.full})} onClick={p.onNavigate} aria-current={active ? 'page' : undefined}>
                <Icon icon={open ? FolderOpen : Folder} size="sm" className="lm-notes-tree-icon" />
                <span className="lm-notes-tree-name">{f.name}</span>
                <span className="lm-notes-tree-count">{f.count}</span>
              </a>
            </DropTarget>
            {open ? (
              <ul>
                {folderRows(f, depth + 1)}
                {f.notes.slice(0, NOTE_CAP).map((n) => noteRow(n, depth + 1))}
                {f.notes.length > NOTE_CAP ? (
                  <li>
                    <a className="lm-notes-tree-more" style={{['--depth' as string]: depth + 1}} href={href('notes', '', {folder: f.full})} onClick={p.onNavigate}>
                      {f.notes.length - NOTE_CAP}개 더 보기
                    </a>
                  </li>
                ) : null}
              </ul>
            ) : null}
          </li>
        );
      })}
    </>
  );

  const tags = p.tags ?? [];
  const shownTags = allTags ? tags : tags.slice(0, 30);

  return (
    <nav className="lm-notes-nav" aria-label="노트 탐색">
      <div className="lm-notes-nav-head">
        <h2 className="lm-notes-nav-title">노트</h2>
        <IconButton label="새 노트" tooltip="새 노트 (지금 고른 폴더에)" icon={<Icon icon={Plus} />} variant="ghost" size="sm" onClick={p.onNew} />
      </div>
      <div className="lm-notes-nav-search">
        <TextInput
          label="노트 거르기"
          isLabelHidden
          value={p.q}
          onChange={(v) => p.onQ(v)}
          placeholder="제목·경로로 거르기 (초성도 돼요)"
          startIcon="search"
          hasClear
          size="sm"
          autoComplete="off"
          enterKeyHint="search"
        />
      </div>
      <div className="lm-notes-nav-scroll">
        {p.views.length ? (
          <section aria-label="저장한 보기">
            <h3 className="lm-notes-sec">저장한 보기</h3>
            <ul className="lm-notes-tree">
              {p.views.map((v, i) => {
                const on = !p.isTrash && !p.openPath && sameView(v, {folder: p.filter.folder, tag: p.filter.tag, q: p.q}, p.sort);
                return (
                  <li key={`${v.name}-${i}`} className="lm-notes-view">
                    <button type="button" className={`lm-notes-tree-row is-view${on ? ' is-active' : ''}`} onClick={() => p.onApplyView(v)} aria-pressed={on}>
                      <Icon icon={Bookmark} size="sm" className="lm-notes-tree-icon" />
                      <span className="lm-notes-tree-name">{v.name}</span>
                    </button>
                    <IconButton label={`‘${v.name}’ 보기 지우기`} icon={<Icon icon="close" />} variant="ghost" size="sm" onClick={() => p.onDeleteView(i)} />
                  </li>
                );
              })}
            </ul>
          </section>
        ) : null}

        <section aria-label="폴더">
          <h3 className="lm-notes-sec">{searching ? `찾은 노트 ${tree?.count ?? 0}개` : '폴더'}</h3>
          {p.notesError ? (
            <ErrorState error={p.notesError} onRetry={p.onRetry} compact />
          ) : !tree ? (
            <LoadingRows rows={6} height={28} />
          ) : (
            <ul className="lm-notes-tree">
              <li>
                <DropTarget folder="" onMove={p.onMove} className={`lm-notes-tree-row is-folder is-root${unfiltered && !p.openPath ? ' is-active' : ''}`}>
                  <a className="lm-notes-tree-link" href={href('notes')} onClick={p.onNavigate}>
                    <Icon icon={Library} size="sm" className="lm-notes-tree-icon" />
                    <span className="lm-notes-tree-name">모든 노트</span>
                    <span className="lm-notes-tree-count">{p.notes?.length ?? 0}</span>
                  </a>
                </DropTarget>
              </li>
              {folderRows(tree, 0)}
              {tree.notes.slice(0, searching ? 200 : NOTE_CAP).map((n) => noteRow(n, 0))}
            </ul>
          )}
        </section>

        {tags.length ? (
          <section aria-label="태그">
            <h3 className="lm-notes-sec">태그</h3>
            <ul className="lm-notes-tree">
              {shownTags.map((t) => {
                const on = !p.isTrash && !p.openPath && p.filter.tag === t.tag;
                return (
                  <li key={t.tag}>
                    <a className={`lm-notes-tree-row is-tag${on ? ' is-active' : ''}`} href={href('notes', '', {tag: t.tag})} onClick={p.onNavigate} aria-current={on ? 'page' : undefined}>
                      <Icon icon={Hash} size="sm" className="lm-notes-tree-icon" />
                      <span className="lm-notes-tree-name">{t.tag}</span>
                      <span className="lm-notes-tree-count">{t.count}</span>
                    </a>
                  </li>
                );
              })}
            </ul>
            {tags.length > 30 ? (
              <button type="button" className="lm-notes-linkbtn" onClick={() => setAllTags(!allTags)}>
                {allTags ? '접기' : `태그 ${tags.length - 30}개 더 보기`}
              </button>
            ) : null}
          </section>
        ) : null}

        <section aria-label="휴지통">
          <ul className="lm-notes-tree lm-notes-tree-foot">
            <li>
              <a className={`lm-notes-tree-row is-trash${p.isTrash ? ' is-active' : ''}`} href={href('notes', '', {trash: '1'})} onClick={p.onNavigate} aria-current={p.isTrash ? 'page' : undefined}>
                <Icon icon={Trash2} size="sm" className="lm-notes-tree-icon" />
                <span className="lm-notes-tree-name">휴지통</span>
                {p.trashCount ? <span className="lm-notes-tree-count">{p.trashCount}</span> : null}
              </a>
            </li>
          </ul>
        </section>
      </div>
    </nav>
  );
}

/** Centre pane with an open note: header, properties, reader with TOC, or editor. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {MoreMenu} from '@astryxdesign/core/MoreMenu';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Switch} from '@astryxdesign/core/Switch';
import {ArrowLeft, ExternalLink, FileQuestion, ListTree, PanelRightClose, PanelRightOpen, PenLine} from 'lucide-react';
import {useDeferredValue, useEffect, useMemo, useRef, useState, type RefObject} from 'react';
import type {NoteDetail} from '../../api/types';
import {readJSON, writeJSON} from '../../app/prefs';
import {href} from '../../app/router';
import {ErrorState, RelTime} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {DraftProblems, SaveIndicator} from '../../components/editor/DraftStatus';
import {NoteEditor} from '../../components/editor/NoteEditor';
import type {NoteDraft} from '../../components/editor/useNoteDraft';
import {basename, obsidianUrl, replaceFrontmatter, splitFrontmatter, toggleTaskLine} from '../../lib/obsidian';
import {PropsPanel} from './PropsPanel';

export type Mode = 'read' | 'edit';

const PREVIEW_KEY = 'lemory.notes.preview';

interface Props {
  path: string;
  draft: NoteDraft;
  mode: Mode;
  onMode: (m: Mode) => void;
  detail: NoteDetail | undefined;
  resolve: (target: string) => string | null;
  vaultPath: string | null;
  narrow: boolean;
  backHref: string;
  railOpen: boolean;
  onRail: () => void;
  onRename: () => void;
  onMove: () => void;
  onDelete: () => void;
  onTrack: () => void;
  /** undefined on older servers: the menu only offers 복습에 넣기 */
  tracked?: boolean;
  onCopyPath: () => void;
  onCreate: () => void;
  /** /api/raw said 404: offer to create it. */
  missing: boolean;
  loadError: unknown;
  onRetryLoad: () => void;
}

interface TocItem {
  el: HTMLElement;
  text: string;
  level: number;
}

const reduceMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function useToc(articleRef: RefObject<HTMLElement | null>, scrollerRef: RefObject<HTMLElement | null>, source: string) {
  const [items, setItems] = useState<TocItem[]>([]);
  const [active, setActive] = useState(-1);
  useEffect(() => {
    const root = articleRef.current;
    if (!root) return;
    const hs = [...root.querySelectorAll<HTMLElement>('.lm-prose h1, .lm-prose h2, .lm-prose h3, .lm-prose h4')];
    setItems(hs.map((el) => ({el, text: el.textContent?.trim() ?? '', level: Number(el.tagName[1])})).filter((h) => h.text));
  }, [articleRef, source]);
  useEffect(() => {
    if (items.length < 3 || typeof IntersectionObserver === 'undefined') return;
    const io = new IntersectionObserver(
      (entries) => {
        for (const en of entries) {
          if (!en.isIntersecting) continue;
          const i = items.findIndex((h) => h.el === en.target);
          if (i !== -1) setActive(i);
        }
      },
      {root: scrollerRef.current, rootMargin: '0px 0px -75% 0px'},
    );
    items.forEach((h) => io.observe(h.el));
    return () => io.disconnect();
  }, [items, scrollerRef]);
  return {items, active};
}

function Toc({items, active}: {items: TocItem[]; active: number}) {
  const [open, setOpen] = useState(false);
  const minLevel = Math.min(...items.map((h) => h.level));
  return (
    <nav className={`lm-notes-toc${open ? ' is-open' : ''}`} aria-label="목차">
      <button type="button" className="lm-notes-toc-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <ListTree size={16} aria-hidden /> 목차 <span className="lm-muted">{items.length}</span>
      </button>
      <div className="lm-notes-toc-h" aria-hidden>
        목차
      </div>
      <ol className="lm-notes-toc-list">
        {items.map((h, i) => (
          <li key={i} style={{['--lvl' as string]: h.level - minLevel}}>
            <button
              type="button"
              className={i === active ? 'is-active' : undefined}
              aria-current={i === active ? 'location' : undefined}
              onClick={() => {
                h.el.scrollIntoView({behavior: reduceMotion() ? 'auto' : 'smooth', block: 'start'});
                setOpen(false);
              }}
            >
              {h.text}
            </button>
          </li>
        ))}
      </ol>
    </nav>
  );
}

function ReadBody({draft, title, resolve, onMode, scrollerRef}: {draft: NoteDraft; title: string; resolve: Props['resolve']; onMode: Props['onMode']; scrollerRef: RefObject<HTMLElement | null>}) {
  const fm = useMemo(() => splitFrontmatter(draft.content), [draft.content]);
  // the page header already shows the title: drop a leading H1 that repeats it
  const shown = useMemo(() => {
    const m = /^\s*#\s+(.+?)[ \t]*#*[ \t]*(?:\n|$)/.exec(fm.body);
    return m && m[1].trim() === title.trim() ? fm.body.slice(m[0].length) : fm.body;
  }, [fm.body, title]);
  const articleRef = useRef<HTMLElement>(null);
  const {items, active} = useToc(articleRef, scrollerRef, shown);
  const writable = draft.status !== 'loading' && draft.status !== 'missing';
  const content = draft.content;
  const setContent = draft.setContent;
  const onProps = useMemo(
    () => (writable ? (props: Parameters<typeof replaceFrontmatter>[1]) => setContent(replaceFrontmatter(content, props)) : null),
    [writable, content, setContent],
  );
  // a task checkbox in the reader edits the note through the same draft
  // (autosave with the mtime check, so a newer copy on disk parks in conflict)
  const onToggleTask = useMemo(() => {
    if (!writable || draft.status === 'conflict') return undefined;
    // `shown` is the last lines of the note: line i of it is line (skip + i)
    const skip = content.split('\n').length - shown.split('\n').length;
    return (line: number) => {
      const next = toggleTaskLine(content, skip + line);
      if (next != null) setContent(next);
    };
  }, [writable, draft.status, content, shown, setContent]);
  const hasToc = items.length >= 3;
  return (
    <div className={`lm-notes-readwrap${hasToc ? ' has-toc' : ''}`}>
      <article className="lm-notes-article" ref={articleRef}>
        <PropsPanel fm={fm} onChange={onProps} />
        {shown.trim() ? (
          <NoteMarkdown source={shown} resolve={resolve} onToggleTask={onToggleTask} />
        ) : (
          <div className="lm-notes-blank">
            <p className="lm-muted">아직 비어 있는 노트예요.</p>
            <Button label="쓰기 시작" icon={<Icon icon={PenLine} />} onClick={() => onMode('edit')} />
          </div>
        )}
      </article>
      {hasToc ? <Toc items={items} active={active} /> : null}
    </div>
  );
}

function EditBody({draft, resolve, onMode, title}: {draft: NoteDraft; resolve: Props['resolve']; onMode: Props['onMode']; title: string}) {
  const [preview, setPreview] = useState(() => readJSON<unknown>(PREVIEW_KEY, false) === true);
  const deferred = useDeferredValue(draft.content);
  const body = useMemo(() => (preview ? splitFrontmatter(deferred).body : ''), [preview, deferred]);
  return (
    <div className={`lm-notes-editwrap${preview ? ' with-preview' : ''}`}>
      <div className="lm-notes-edittools">
        <span className="lm-muted lm-small">
          <kbd>[[</kbd> 로 노트 잇기 · <kbd>Esc</kbd> 로 읽기 · 1.5초 뒤 저절로 저장돼요
        </span>
        <span className="lm-notes-previewswitch">
          <Switch
            label="미리보기 나란히"
            size="sm"
            value={preview}
            onChange={(v) => {
              setPreview(v);
              writeJSON(PREVIEW_KEY, v);
            }}
          />
        </span>
      </div>
      <div className="lm-notes-editgrid">
        <div className="lm-notes-editcol">
          <NoteEditor
            value={draft.content}
            revision={draft.revision}
            onChange={draft.setContent}
            onSave={() => void draft.saveNow()}
            onEscape={() => onMode('read')}
            autoFocus
            label={`${title} 편집`}
          />
        </div>
        {preview ? (
          <div className="lm-notes-previewcol" aria-label="미리보기">
            {body.trim() ? <NoteMarkdown source={body} resolve={resolve} density="compact" /> : <p className="lm-muted">쓰는 내용이 여기에 보여요.</p>}
          </div>
        ) : null}
      </div>
    </div>
  );
}

export function NoteView(p: Props) {
  const scrollerRef = useRef<HTMLDivElement>(null);
  const {draft, path} = p;
  const ready = draft.path === path && draft.status !== 'loading';
  const title = p.detail?.title || basename(path);
  const segs = path.split('/').slice(0, -1);

  // a new note starts at the top
  useEffect(() => {
    scrollerRef.current?.scrollTo({top: 0});
  }, [path]);

  const menu = [
    {label: '이름 바꾸기', onClick: p.onRename},
    {label: '다른 폴더로 옮기기', onClick: p.onMove},
    {label: '경로 복사', onClick: p.onCopyPath},
    {label: p.tracked ? '복습에서 빼기' : '복습에 넣기', onClick: p.onTrack},
    {type: 'divider' as const},
    {label: '휴지통으로 옮기기', onClick: p.onDelete, variant: 'destructive' as const},
  ];

  const loadError = p.loadError ?? (draft.path === path ? draft.loadError : null);
  if (loadError) {
    return (
      <div className="lm-notes-note" ref={scrollerRef}>
        <ErrorState error={loadError} onRetry={p.onRetryLoad} feature="노트 읽기" />
      </div>
    );
  }

  if (p.missing) {
    return (
      <div className="lm-notes-note" ref={scrollerRef}>
        <div className="lm-notes-notfound">
          <EmptyState
            icon={<Icon icon={FileQuestion} size="lg" />}
            title="이 노트는 아직 없어요"
            description={`‘${path.replace(/\.md$/i, '')}’ 노트를 찾지 못했어요. 이름이 바뀌었거나 휴지통으로 갔을 수 있어요. 지금 이 이름으로 새로 만들 수도 있어요.`}
            headingLevel={1}
            actions={
              <>
                <Button label="이 제목으로 만들기" variant="primary" onClick={p.onCreate} />
                <Button label="목록으로" href={p.backHref} />
              </>
            }
          />
        </div>
      </div>
    );
  }

  return (
    <div className="lm-notes-note" ref={scrollerRef}>
      <header className="lm-notes-notehead">
        <div className="lm-notes-notebar">
          {p.narrow ? <IconButton label="목록으로" icon={<Icon icon={ArrowLeft} />} variant="ghost" size="sm" href={p.backHref} /> : null}
          <nav className="lm-notes-crumbs" aria-label="폴더 경로">
            {segs.length ? (
              segs.map((s, i) => (
                <span key={i}>
                  <a href={href('notes', '', {folder: segs.slice(0, i + 1).join('/')})}>{s}</a>
                  <span aria-hidden> › </span>
                </span>
              ))
            ) : (
              <a href={href('notes')}>볼트 맨 위</a>
            )}
          </nav>
          <span className="lm-notes-spacer" />
          {ready ? <SaveIndicator draft={draft} /> : null}
          <SegmentedControl label="보기 방식" size="sm" value={p.mode} onChange={(v) => p.onMode(v as Mode)}>
            <SegmentedControlItem value="read" label="읽기" />
            <SegmentedControlItem value="edit" label="편집" />
          </SegmentedControl>
          <Button
            label="Obsidian에서 열기"
            icon={<Icon icon={ExternalLink} />}
            isIconOnly={p.narrow}
            variant="ghost"
            size="sm"
            href={obsidianUrl(p.vaultPath, path)}
            tooltip={p.narrow ? 'Obsidian에서 열기' : undefined}
          />
          <IconButton
            label={p.narrow ? '연결과 정보 보기' : p.railOpen ? '오른쪽 패널 닫기' : '오른쪽 패널 열기'}
            tooltip={p.narrow ? '연결·정보' : p.railOpen ? '패널 닫기' : '연결·그래프·정보'}
            icon={<Icon icon={p.railOpen && !p.narrow ? PanelRightClose : PanelRightOpen} />}
            variant="ghost"
            size="sm"
            onClick={p.onRail}
          />
          <MoreMenu items={menu} label="노트 메뉴" size="sm" alignment="end" />
        </div>
        <h1 className="lm-notes-title">{title}</h1>
        <div className="lm-notes-notemeta">
          {p.detail?.tags.map((t) => (
            <a key={t} className="lm-tag" href={href('notes', '', {tag: t})}>
              #{t}
            </a>
          ))}
          {draft.mtime || p.detail?.mtime ? (
            <span>
              고침 <RelTime ts={draft.mtime ?? p.detail?.mtime} />
            </span>
          ) : null}
          {p.detail ? <span>조각 {p.detail.chunks.length}개</span> : null}
          {p.detail?.hits ? (
            <span title="검색·질문 결과에 오른 횟수">
              참조 {p.detail.hits}회 · 마지막 <RelTime ts={p.detail.last_hit} />
            </span>
          ) : null}
        </div>
      </header>
      {ready ? <DraftProblems draft={draft} /> : null}
      {!ready ? (
        <div className="lm-notes-loading" aria-busy="true" aria-label="노트를 불러오는 중">
          <Skeleton height={18} width="60%" radius={2} />
          <Skeleton height={18} width="90%" radius={2} index={1} />
          <Skeleton height={18} width="80%" radius={2} index={2} />
        </div>
      ) : p.mode === 'edit' ? (
        <EditBody key={path} draft={draft} resolve={p.resolve} onMode={p.onMode} title={title} />
      ) : (
        <ReadBody key={path} draft={draft} title={title} resolve={p.resolve} onMode={p.onMode} scrollerRef={scrollerRef} />
      )}
    </div>
  );
}

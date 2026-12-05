/**
 * 노트: navigator (filter, views, folder tree, tags, trash) · the list or the
 * open note (read ⇄ edit on one draft buffer) · a rail of links, graph, info
 * and the agent's-eye view. Three resizable panes on desktop, one at a time
 * on small screens.
 */
import {Drawer, DrawerHeader} from '@astryxdesign/core/Drawer';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useCallback, useDeferredValue, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent} from 'react';
import {api, ApiError} from '../../api/client';
import type {NoteRow, RawNote} from '../../api/types';
import {usePageKeys} from '../../app/keys';
import {readJSON, writeJSON} from '../../app/prefs';
import {href, navigate, noteHref, setParams, useRoute} from '../../app/router';
import {useSystem} from '../../app/server';
import {ui} from '../../app/ui';
import {useNotify} from '../../components/common';
import {copyText} from '../../components/CopyBlock';
import {useNoteDraft} from '../../components/editor/useNoteDraft';
import {josa} from '../../lib/hangul';
import {basename, dirname} from '../../lib/obsidian';
import {SaveViewDialog, MoveDialog} from './dialogs';
import {LEFT_W, notIndexed, RIGHT_W, useMediaQuery, useNoteMutations, usePanes, useSavedViews} from './hooks';
import {allFolders, ancestors, buildResolver, clampWidth, defaultViewName, filterNotes, isSortKey, moveTarget, sortNotes, type SavedView, type SortKey} from './logic';
import {Navigator} from './Navigator';
import {NoteList, TrashList} from './NoteList';
import {NoteView, type Mode} from './NoteView';
import {Rail} from './Rail';
import './notes.css';

const SORT_KEY = 'lemory.notes.sort';

function Gutter({label, value, range, onChange, onCommit, side}: {label: string; value: number; range: readonly [number, number, number]; onChange: (w: number) => void; onCommit: (w: number) => void; side: 'left' | 'right'}) {
  const drag = useRef<{x: number; w: number; last: number} | null>(null);
  const dir = side === 'left' ? 1 : -1;
  return (
    <div
      className="lm-notes-gutter"
      role="separator"
      aria-orientation="vertical"
      aria-label={label}
      aria-valuenow={value}
      aria-valuemin={range[1]}
      aria-valuemax={range[2]}
      tabIndex={0}
      title="끌어서 폭 조절 · 두 번 눌러 처음 폭으로"
      onPointerDown={(e: PointerEvent<HTMLDivElement>) => {
        if (e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = {x: e.clientX, w: value, last: value};
        document.body.classList.add('lm-notes-resizing');
      }}
      onPointerMove={(e) => {
        const d = drag.current;
        if (!d) return;
        d.last = clampWidth(d.w + dir * (e.clientX - d.x), range);
        onChange(d.last);
      }}
      onPointerUp={(e) => {
        const d = drag.current;
        drag.current = null;
        document.body.classList.remove('lm-notes-resizing');
        if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId);
        if (d) onCommit(d.last);
      }}
      onDoubleClick={() => onCommit(range[0])}
      onKeyDown={(e: KeyboardEvent<HTMLDivElement>) => {
        const step = e.shiftKey ? 48 : 16;
        if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
          e.preventDefault();
          onCommit(clampWidth(value + (e.key === 'ArrowRight' ? step : -step) * dir, range));
        } else if (e.key === 'Home' || e.key === 'Enter') {
          e.preventDefault();
          onCommit(range[0]);
        }
      }}
    />
  );
}

export default function NotesPage() {
  const route = useRoute();
  const qc = useQueryClient();
  const notify = useNotify();
  const narrow = useMediaQuery('(max-width: 899px)');
  const medium = useMediaQuery('(max-width: 1199px)');
  const [panes, setPanes] = usePanes();
  const [views, setViews] = useSavedViews();
  const mut = useNoteMutations();

  // ------------------------------------------------------------ route state
  const rest = route.rest.replace(/^\/+|\/+$/g, '');
  const notePath = rest ? (/\.md$/i.test(rest) ? rest : `${rest}.md`) : null;
  const folder = route.params.get('folder') ?? '';
  const tag = route.params.get('tag') || null;
  const isTrash = !notePath && route.params.get('trash') === '1';
  const mode: Mode = route.params.get('mode') === 'edit' ? 'edit' : 'read';
  const setMode = useCallback((m: Mode) => setParams({mode: m === 'edit' ? 'edit' : null}), []);

  const [q, setQ] = useState('');
  const [sort, setSortState] = useState<SortKey>(() => {
    const v = readJSON<unknown>(SORT_KEY, null) ?? 'mtime';
    return isSortKey(v) ? v : 'mtime';
  });
  const setSort = useCallback((s: SortKey) => {
    setSortState(s);
    writeJSON(SORT_KEY, s);
  }, []);
  const [cursor, setCursor] = useState(-1);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [navOpen, setNavOpen] = useState(false);
  const [railDrawer, setRailDrawer] = useState(false);
  const [moveFor, setMoveFor] = useState<{path: string; focus: 'title' | 'folder'} | null>(null);
  const [saveViewOpen, setSaveViewOpen] = useState(false);

  // the list to come back to from a note
  const lastList = useRef(href('notes'));
  useEffect(() => {
    if (notePath) return;
    const params: Record<string, string> = {};
    route.params.forEach((v, k) => {
      if (k !== 'mode') params[k] = v;
    });
    lastList.current = href('notes', '', params);
  }, [notePath, route.params]);

  // ------------------------------------------------------------ data
  const notes = useQuery({queryKey: ['notes'], queryFn: api.notes});
  const tags = useQuery({queryKey: ['tags'], queryFn: api.tags, staleTime: 60_000});
  const trashQ = useQuery({queryKey: ['trash'], queryFn: api.trash, staleTime: 30_000});
  const titles = useQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000});
  const sys = useSystem();
  const detail = useQuery({queryKey: ['note', notePath], queryFn: () => api.note(notePath as string), enabled: !!notePath, staleTime: 15_000});
  // The draft only gets a path once the file is loaded: useNoteDraft's leave-flush
  // would otherwise PUT its empty, unseeded buffer over the note when the path
  // changes (or StrictMode re-runs effects) before /api/raw answered.
  const rawQ = useQuery({
    queryKey: ['raw', notePath],
    queryFn: () => api.raw(notePath as string),
    enabled: !!notePath,
    staleTime: 5_000,
    retry: (n, e) => !(e instanceof ApiError && e.status >= 400) && n < 2,
  });
  const loaded = !!notePath && rawQ.data?.path === notePath;
  const missing = !!notePath && !loaded && rawQ.isError && notIndexed(rawQ.error);
  const loadError = !!notePath && !loaded && rawQ.isError && !missing ? rawQ.error : null;
  const draft = useNoteDraft(loaded ? notePath : null);
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const notePathRef = useRef(notePath);
  notePathRef.current = notePath;

  const dq = useDeferredValue(q);
  const filter = useMemo(() => ({folder, tag, q: dq}), [folder, tag, dq]);
  const rows = useMemo(() => sortNotes(filterNotes(notes.data ?? [], filter), sort), [notes.data, filter, sort]);
  // /api/titles is the source; the notes list only stands in until it loads (keeps resolve stable across autosaves)
  const titleSource = titles.data?.titles ?? notes.data;
  const resolve = useMemo(() => buildResolver(titleSource ?? []), [titleSource]);
  const folders = useMemo(() => allFolders(notes.data ?? []), [notes.data]);
  const vaultPath = sys.data?.vault ?? null;

  useEffect(() => setCursor(-1), [folder, tag, q, sort, isTrash]);

  // reveal the branch of the folder / note in view
  useEffect(() => {
    const want = [...ancestors(folder), ...ancestors(notePath ? dirname(notePath) : '')];
    if (!want.length) return;
    setExpanded((s) => (want.every((f) => s.has(f)) ? s : new Set([...s, ...want])));
  }, [folder, notePath]);

  // keep the list's 고친 때 fresh after an autosave without refetching everything
  useEffect(() => {
    if (draft.status !== 'saved' || !draft.path || !draft.mtime) return;
    const p = draft.path;
    const m = draft.mtime;
    qc.setQueryData<NoteRow[]>(['notes'], (old) => old?.map((r) => (r.path === p ? {...r, mtime: m} : r)));
  }, [draft.status, draft.path, draft.mtime, qc]);

  // close drawers when the screen grows
  useEffect(() => {
    if (!narrow) setNavOpen(false);
    if (!medium) setRailDrawer(false);
  }, [narrow, medium]);

  // ------------------------------------------------------------ actions
  /** Make sure the open buffer is on disk before its file moves. */
  const settle = useCallback(
    async (path: string): Promise<boolean> => {
      // saveNow() may resolve with an older save while a follow-up is still queued,
      // so check what the hook last wrote (it mirrors every save into ['raw', path])
      for (let i = 0; i < 4; i++) {
        const d = draftRef.current;
        if (d.path !== path) return true;
        if (qc.getQueryData<RawNote>(['raw', path])?.content === d.content) return true;
        if (d.status === 'conflict' || d.status === 'error' || d.status === 'offline') break;
        await d.saveNow();
        await new Promise((r) => setTimeout(r, 30));
      }
      notify.error('아직 저장되지 않은 내용이 있어서 멈췄어요. 위의 저장 안내를 먼저 해결해 주세요');
      return false;
    },
    [notify, qc],
  );

  const doMove = useCallback(
    async (src: string, dst: string, failMsg: string): Promise<boolean> => {
      if (`${dst}.md` === src || dst === src) return true;
      if (!(await settle(src))) return false;
      const moved = await mut.move(src, dst, failMsg);
      if (!moved) return false;
      if (notePathRef.current === src) navigate(noteHref(moved, mode === 'edit' ? 'edit' : undefined), true);
      const where = dirname(moved) || '볼트 맨 위';
      notify.ok(dirname(moved) === dirname(src) ? `이름을 ‘${basename(moved)}’${josa(basename(moved), '으로/로').slice(basename(moved).length)} 바꿨어요` : `‘${basename(moved)}’ 노트를 ${josa(where, '으로/로')} 옮겼어요`, {
        label: '되돌리기',
        run: () =>
          void (async () => {
            if (!(await settle(moved))) return;
            const back = await mut.move(moved, src.replace(/\.md$/i, ''), '되돌리지 못했어요');
            if (back && notePathRef.current === moved) navigate(noteHref(back), true);
          })(),
      });
      return true;
    },
    [settle, mut, mode, notify],
  );

  const onDropMove = useCallback(
    (src: string, toFolder: string) => {
      const dst = moveTarget(src, toFolder);
      if (`${dst}.md` === src) return;
      void doMove(src, dst, '옮기지 못했어요');
    },
    [doMove],
  );

  const doDelete = useCallback(
    async (path: string) => {
      if (!(await settle(path))) return;
      const ok = await mut.trash(path, (restored) => navigate(noteHref(restored)));
      if (ok && notePathRef.current === path) navigate(lastList.current, true);
    },
    [settle, mut],
  );

  const doCreate = useCallback(async () => {
    if (!notePath) return;
    try {
      await api.save(notePath, `# ${basename(notePath)}\n\n`);
    } catch (e) {
      notify.error(e, '노트를 만들지 못했어요');
      return;
    }
    await qc.invalidateQueries({queryKey: ['raw', notePath]});
    for (const k of ['notes', 'titles', 'graph', 'overview', 'note']) void qc.invalidateQueries({queryKey: [k]});
    notify.ok(`‘${basename(notePath)}’ 노트를 만들었어요`);
    setMode('edit');
  }, [notePath, qc, setMode, notify]);

  const applyView = useCallback(
    (v: SavedView) => {
      setQ(v.filter);
      setSort(v.sort);
      navigate(href('notes', '', {folder: v.tag ? null : v.folder || null, tag: v.tag}));
      setNavOpen(false);
    },
    [setSort],
  );

  const deleteView = useCallback(
    (i: number) => {
      const before = views;
      const gone = views[i];
      setViews(views.filter((_, j) => j !== i));
      notify.ok(`‘${gone?.name}’ 보기를 지웠어요`, {label: '되돌리기', run: () => setViews(before)});
    },
    [views, setViews, notify],
  );

  const saveView = useCallback(
    (name: string) => {
      setViews([...views, {name, folder: tag ? '' : folder, tag, filter: q, sort}]);
      notify.ok(`‘${name}’ 보기를 저장했어요`);
    },
    [views, setViews, folder, tag, q, sort, notify],
  );

  const toggleFolder = useCallback((f: string) => {
    setExpanded((s) => {
      const n = new Set(s);
      if (n.has(f)) n.delete(f);
      else n.add(f);
      return n;
    });
  }, []);

  // ------------------------------------------------------------ keys
  usePageKeys(true, (letter, e) => {
    if (notePath) {
      if (letter === 'e' && !e.shiftKey && loaded) {
        setMode(mode === 'edit' ? 'read' : 'edit');
        return true;
      }
      return false;
    }
    if (isTrash || !rows.length) return false;
    const down = letter === 'j' || e.key === 'ArrowDown';
    const up = letter === 'k' || e.key === 'ArrowUp';
    if (down || up) {
      setCursor((c) => (c < 0 ? (down ? 0 : rows.length - 1) : (c + (down ? 1 : -1) + rows.length) % rows.length));
      return true;
    }
    if ((e.key === 'Enter' || letter === 'o') && cursor >= 0 && rows[cursor]) {
      const t = e.target as Element | null;
      if (e.key === 'Enter' && t?.closest?.('a, button, [role="button"], [role="tab"], summary')) return false;
      navigate(noteHref(rows[cursor].path));
      return true;
    }
    return false;
  });

  // ------------------------------------------------------------ panes
  const navigator = (
    <Navigator
      notes={notes.data}
      notesError={notes.error}
      onRetry={() => void notes.refetch()}
      tags={tags.data}
      trashCount={trashQ.data?.length ?? null}
      filter={filter}
      sort={sort}
      isTrash={isTrash}
      openPath={notePath}
      q={q}
      onQ={setQ}
      views={views}
      onApplyView={applyView}
      onDeleteView={deleteView}
      expanded={expanded}
      onToggle={toggleFolder}
      onMove={onDropMove}
      onNew={() => {
        setNavOpen(false);
        ui.open('newNote');
      }}
      onNavigate={narrow ? () => setNavOpen(false) : undefined}
    />
  );

  const railDocked = !!notePath && !medium && panes.rail;
  const rail = notePath ? (
    <Rail path={notePath} content={draft.path === notePath && draft.status !== 'loading' ? draft.content : ''} detail={detail.data} detailError={detail.error} onTrack={() => mut.track(notePath, !detail.data?.tracked)} />
  ) : null;

  const centre = notePath ? (
    <NoteView
      key={notePath}
      path={notePath}
      draft={draft}
      mode={mode}
      onMode={setMode}
      detail={detail.data}
      resolve={resolve}
      vaultPath={vaultPath}
      narrow={narrow}
      backHref={lastList.current}
      railOpen={medium ? railDrawer : panes.rail}
      onRail={() => (medium ? setRailDrawer(true) : setPanes({rail: !panes.rail}))}
      onRename={() => setMoveFor({path: notePath, focus: 'title'})}
      onMove={() => setMoveFor({path: notePath, focus: 'folder'})}
      onDelete={() => void doDelete(notePath)}
      tracked={detail.data?.tracked}
      onTrack={() => void mut.track(notePath, !detail.data?.tracked)}
      onCopyPath={() => void copyText(notePath).then(() => notify.ok('경로를 복사했어요'))}
      onCreate={() => void doCreate()}
      missing={missing}
      loadError={loadError}
      onRetryLoad={() => void rawQ.refetch()}
    />
  ) : isTrash ? (
    <TrashList onRestored={(p) => navigate(noteHref(p))} onOpenNav={narrow ? () => setNavOpen(true) : undefined} />
  ) : (
    <NoteList
      notes={notes.data}
      notesError={notes.error}
      onRetry={() => void notes.refetch()}
      rows={rows}
      filter={filter}
      sort={sort}
      onSort={setSort}
      cursor={cursor}
      onCursor={setCursor}
      onSaveView={() => setSaveViewOpen(true)}
      onNew={() => ui.open('newNote')}
      onOpenNav={narrow ? () => setNavOpen(true) : undefined}
      onClearQuery={() => setQ('')}
    />
  );

  const style = {'--lm-notes-left': `${panes.left}px`, '--lm-notes-right': `${panes.right}px`} as CSSProperties;

  return (
    <div className={`lm-page is-flush lm-notes${narrow ? ' is-narrow' : ''}${railDocked ? ' has-rail' : ''}`} style={style}>
      {!narrow ? (
        <>
          <aside className="lm-notes-left">{navigator}</aside>
          <Gutter
            side="left"
            label="왼쪽 패널 폭"
            value={panes.left}
            range={LEFT_W}
            onChange={(w) => setPanes({left: w}, false)}
            onCommit={(w) => setPanes({left: w})}
          />
        </>
      ) : null}
      <div className="lm-notes-centre">{centre}</div>
      {railDocked ? (
        <>
          <Gutter
            side="right"
            label="오른쪽 패널 폭"
            value={panes.right}
            range={RIGHT_W}
            onChange={(w) => setPanes({right: w}, false)}
            onCommit={(w) => setPanes({right: w})}
          />
          <aside className="lm-notes-right" aria-label="노트의 연결과 정보">
            {rail}
          </aside>
        </>
      ) : null}

      {narrow ? (
        <Drawer isOpen={navOpen} onOpenChange={setNavOpen} label="노트 탐색" side="start" width={340} padding={0}>
          <Layout header={<DrawerHeader title="폴더 · 태그" onOpenChange={setNavOpen} />} content={<LayoutContent padding={0}>{navigator}</LayoutContent>} />
        </Drawer>
      ) : null}
      {medium && notePath ? (
        <Drawer isOpen={railDrawer} onOpenChange={setRailDrawer} label="노트의 연결과 정보" side="end" width={400} padding={0}>
          <Layout header={<DrawerHeader title={basename(notePath)} subtitle="연결 · 그래프 · 정보" onOpenChange={setRailDrawer} />} content={<LayoutContent padding={0}>{rail}</LayoutContent>} />
        </Drawer>
      ) : null}

      <MoveDialog
        path={moveFor?.path ?? null}
        focus={moveFor?.focus ?? 'title'}
        folders={folders}
        onClose={() => setMoveFor(null)}
        onSubmit={(dst) => (moveFor ? doMove(moveFor.path, dst, moveFor.focus === 'folder' ? '옮기지 못했어요' : '이름을 바꾸지 못했어요') : Promise.resolve(false))}
      />
      <SaveViewDialog isOpen={saveViewOpen} initial={defaultViewName(filter)} onClose={() => setSaveViewOpen(false)} onSave={saveView} />
    </div>
  );
}

/**
 * 받은함: capture anything (text, a link, a file), then triage what landed —
 * file it where the zero-LLM suggestion says (or after fixing it), or discard.
 */
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Text} from '@astryxdesign/core/Text';
import {TextArea} from '@astryxdesign/core/TextArea';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {FileUp, Inbox, MessageCircle, PenLine} from 'lucide-react';
import {useCallback, useEffect, useMemo, useRef, useState, type ReactNode} from 'react';
import {ApiError, api} from '../../api/client';
import type {InboxItem} from '../../api/types';
import {usePageKeys} from '../../app/keys';
import {captureText} from '../../app/QuickCapture';
import {navigate, noteHref, setParams, useRoute} from '../../app/router';
import {ui} from '../../app/ui';
import {ErrorState, LoadingRows, PageHeader, useNotify} from '../../components/common';
import {fmtNumber} from '../../lib/dates';
import {isComposing, isMod, MOD} from '../../lib/ime';
import {InboxRow} from './InboxRow';
import {KakaoDialog, type KakaoResult} from './KakaoDialog';
import {
  buildFileRequest,
  clampIndex,
  decodeHead,
  folderOptions,
  importErrorText,
  IMPORT_ACCEPT,
  initialDraft,
  isUrlOnly,
  itemKey,
  MAX_IMPORT_BYTES,
  needsSniff,
  routeFile,
  suggestOf,
  trashName,
  type Draft,
} from './logic';
import './inbox.css';

const SUPPORTED_HINT = '카카오톡 대화(.txt, .csv), 한글 문서(.hwpx, .hwp), 텍스트(.txt, .md)를 가져올 수 있어요';

function focusRow(container: HTMLElement | null, index: number) {
  const el = container?.querySelector<HTMLElement>(`[data-row="${index}"]`);
  if (!el) return;
  el.focus({preventScroll: true});
  const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
  el.scrollIntoView({block: 'nearest', behavior: reduce ? 'auto' : 'smooth'});
}

function OpenLink({path, children}: {path: string; children: ReactNode}) {
  return (
    <span>
      {children}{' '}
      <a className="lm-inbox-toast-link" href={noteHref(path)}>
        열기
      </a>
    </span>
  );
}

export default function InboxPage() {
  const qc = useQueryClient();
  const notify = useNotify();
  const route = useRoute();
  const listRef = useRef<HTMLUListElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const fileButton = useRef<HTMLButtonElement>(null);

  const inbox = useQuery({queryKey: ['inbox'], queryFn: api.inbox});
  const notes = useQuery({queryKey: ['notes'], queryFn: api.notes, staleTime: 60_000, retry: false});
  const inboxFolder = inbox.data?.folder || '받은함';

  const [hidden, setHidden] = useState<Set<string>>(() => new Set());
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [selected, setSelected] = useState<string | null>(null);
  /** Where the cursor stays when the selected item leaves the list (the next one slides in). */
  const [fallback, setFallback] = useState(0);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [busy, setBusy] = useState<{path: string; kind: 'file' | 'discard'} | null>(null);

  const [text, setText] = useState('');
  const [capturing, setCapturing] = useState(false);
  const [importing, setImporting] = useState<string | null>(null);
  const [problem, setProblem] = useState<{title: string; description: string} | null>(null);
  const [kakao, setKakao] = useState<{open: boolean; file: File | null}>({open: false, file: null});
  const [dragging, setDragging] = useState(false);
  const [attention, setAttention] = useState(false);

  const rows = useMemo<InboxItem[]>(() => (inbox.data?.items ?? []).filter((r) => !hidden.has(itemKey(r))), [inbox.data, hidden]);
  const found = selected ? rows.findIndex((r) => r.path === selected) : -1;
  const at = found >= 0 ? found : clampIndex(fallback, rows.length);
  const current = rows[at];

  const folders = useMemo(() => {
    const paths = (notes.data ?? []).map((n) => n.path);
    return folderOptions(paths, inboxFolder, rows.map((r) => suggestOf(r).folder));
  }, [notes.data, inboxFolder, rows]);

  const draftOf = useCallback((item: InboxItem): Draft => drafts[itemKey(item)] ?? initialDraft(item), [drafts]);
  const setDraft = (item: InboxItem, d: Draft) => setDrafts((m) => ({...m, [itemKey(item)]: d}));
  const hide = (item: InboxItem, on: boolean) => {
    const key = itemKey(item);
    if (on) {
      const i = rows.findIndex((r) => itemKey(r) === key);
      if (i >= 0) setFallback(i);
      setSelected((s) => (s === item.path ? null : s));
    }
    setHidden((s) => {
      const n = new Set(s);
      if (on) n.add(key);
      else n.delete(key);
      return n;
    });
  };

  const refresh = useCallback(
    (alsoNotes = true) => {
      void qc.invalidateQueries({queryKey: ['inbox']});
      void qc.invalidateQueries({queryKey: ['today']});
      void qc.invalidateQueries({queryKey: ['overview']});
      if (alsoNotes) {
        void qc.invalidateQueries({queryKey: ['notes']});
        void qc.invalidateQueries({queryKey: ['titles']});
        void qc.invalidateQueries({queryKey: ['tags']});
      }
    },
    [qc],
  );

  // ------------------------------------------------------------- triage

  const focusEditor = (index: number, which: 'title' | 'folder') => {
    window.requestAnimationFrame(() => {
      const row = listRef.current?.querySelector<HTMLElement>(`[data-row="${index}"]`);
      const el =
        which === 'folder'
          ? (row?.querySelector<HTMLElement>('.lm-inbox-folder button, .lm-inbox-folder input') ?? null)
          : (row?.querySelector<HTMLInputElement>('.lm-inbox-title input') ?? null);
      el?.focus();
      if (el instanceof HTMLInputElement) el.select();
    });
  };

  const fileItem = async (item: InboxItem, index: number) => {
    if (busy) return;
    const r = buildFileRequest(item, draftOf(item), inboxFolder);
    if (!r.ok) {
      setSelected(item.path);
      notify.ok(r.message);
      focusEditor(index, r.reason === 'title' ? 'title' : 'folder');
      return;
    }
    setBusy({path: item.path, kind: 'file'});
    try {
      // the snapshot makes a real undo possible (move back + original content)
      const before = await api.raw(item.path).catch(() => null);
      const body: Parameters<typeof api.inboxFile>[0] & {expect_mtime?: number} = {...r.body};
      if (before) body.expect_mtime = before.mtime;
      const res = await api.inboxFile(body);
      hide(item, true);
      refresh();
      const done = <OpenLink path={res.path}>정리했어요 · {res.path.replace(/\.md$/i, '')}</OpenLink>;
      // undo = move back + the original content; without the snapshot a move alone would not be a real undo
      if (!before) notify.ok(done);
      else
        notify.ok(done, {
          label: '되돌리기',
          run: () => {
            void (async () => {
              try {
                await api.rename(res.path, item.path);
                await api.save(item.path, before.content, null);
                hide(item, false);
                setSelected(item.path);
                refresh();
                notify.ok('되돌렸어요 · 받은함으로 돌아왔어요');
              } catch (e) {
                refresh();
                notify.error(e, '되돌리지 못했어요');
              }
            })();
          },
        });
    } catch (e) {
      notify.error(e, '정리하지 못했어요');
      if (e instanceof ApiError && e.status === 409) {
        // a stale expect_mtime says "conflict: …"; anything else is a name clash at the target
        if (typeof e.detail === 'string' && /^conflict/i.test(e.detail)) {
          void qc.invalidateQueries({queryKey: ['inbox']});
        } else {
          setSelected(item.path);
          focusEditor(index, 'title');
        }
      }
      if (e instanceof ApiError && e.status === 404) refresh(false);
    } finally {
      setBusy(null);
    }
  };

  const discardItem = async (item: InboxItem) => {
    if (busy) return;
    setBusy({path: item.path, kind: 'discard'});
    try {
      const res = await api.inboxDiscard(item.path);
      hide(item, true);
      refresh();
      notify.ok(`버렸어요 · ${item.title}`, {
        label: '되돌리기',
        run: () => {
          void api
            .restore(trashName(res.moved_to))
            .then(() => {
              hide(item, false);
              setSelected(item.path);
              refresh();
              notify.ok('되돌렸어요 · 받은함으로 돌아왔어요');
            })
            .catch((e: unknown) => notify.error(e, '되돌리지 못했어요'));
        },
      });
    } catch (e) {
      notify.error(e, '버리지 못했어요');
      if (e instanceof ApiError && e.status === 404) refresh(false);
    } finally {
      setBusy(null);
    }
  };

  const move = (d: number) => {
    if (!rows.length) return;
    const n = clampIndex(at + d, rows.length);
    setSelected(rows[n].path);
    focusRow(listRef.current, n);
  };

  usePageKeys(rows.length > 0, (letter, e) => {
    const inList = e.target instanceof Node && !!listRef.current?.contains(e.target);
    if (letter === 'j' || (inList && e.key === 'ArrowDown')) {
      move(1);
      return true;
    }
    if (letter === 'k' || (inList && e.key === 'ArrowUp')) {
      move(-1);
      return true;
    }
    if (!current || e.repeat || e.shiftKey) return false;
    if (letter === 'a') {
      if (!busy) void fileItem(current, at);
      return true;
    }
    if (letter === 'e') {
      setSelected(current.path);
      focusEditor(at, draftOf(current).folder === null ? 'folder' : 'title');
      return true;
    }
    if (letter === 'x') {
      if (!busy) void discardItem(current);
      return true;
    }
    if (letter === 'o') {
      navigate(noteHref(current.path));
      return true;
    }
    return false;
  });

  // ------------------------------------------------------------- capture

  const submit = async () => {
    const t = text.trim();
    if (!t || capturing) return;
    setCapturing(true);
    try {
      const r = await captureText(t);
      setText('');
      setSelected(r.path);
      refresh();
      notify.ok(
        <OpenLink path={r.path}>{isUrlOnly(t) && r.fetched === false ? '링크를 가져오지 못해 북마크로 담았어요' : `받은함에 담았어요 · ${r.title}`}</OpenLink>,
      );
    } catch (e) {
      notify.error(e, '담지 못했어요');
    } finally {
      setCapturing(false);
    }
  };

  // ------------------------------------------------------------- imports

  const importDocument = useCallback(
    async (f: File) => {
      if (f.size > MAX_IMPORT_BYTES) {
        notify.error(`파일이 너무 커요 · ${f.name} (50MB까지 가져올 수 있어요)`);
        return;
      }
      setImporting(f.name);
      setProblem(null);
      try {
        const r = await api.importFile(f, f.name);
        setSelected(r.path);
        refresh();
        notify.ok(<OpenLink path={r.path}>가져왔어요 · {r.title}</OpenLink>);
      } catch (e) {
        if (e instanceof ApiError && !e.unavailable && e.status >= 400 && e.status < 500) {
          setProblem({title: `‘${f.name}’을(를) 가져오지 못했어요`, description: importErrorText(f.name, e.status, e.message)});
        } else if (e instanceof ApiError && e.unavailable) {
          notify.error('이 서버는 파일 가져오기를 아직 지원하지 않아요. lemory를 최신 버전으로 업데이트해 주세요.');
        } else notify.error(e, `‘${f.name}’을(를) 가져오지 못했어요`);
      } finally {
        setImporting(null);
      }
    },
    [notify, refresh],
  );

  const handleFiles = useCallback(
    async (files: File[]) => {
      let kakaoTaken = false;
      for (const f of files) {
        let head: string | null = null;
        if (needsSniff(f.name)) {
          try {
            head = decodeHead(new Uint8Array(await f.slice(0, 64 * 1024).arrayBuffer()));
          } catch {
            head = null;
          }
        }
        const where = routeFile(f.name, head);
        if (where === 'kakao') {
          if (kakaoTaken) {
            notify.ok(`카카오톡 대화는 하나씩 가져와요 · ${f.name}은(는) 다음에 다시 올려 주세요`);
            continue;
          }
          kakaoTaken = true;
          setKakao({open: true, file: f});
        } else if (where === 'unsupported') {
          notify.ok(`지원하지 않는 파일이에요 · ${f.name}. ${SUPPORTED_HINT}.`);
        } else {
          await importDocument(f);
        }
      }
    },
    [importDocument, notify],
  );

  const onKakaoImported = (r: KakaoResult) => {
    setKakao({open: false, file: null});
    refresh();
    const last = r.notes[r.notes.length - 1]?.path;
    const skipped = r.skipped ? ` · 직접 고친 ${fmtNumber(r.skipped)}일은 그대로 뒀어요` : '';
    const msg = r.written
      ? `카카오톡 대화를 가져왔어요 · ${r.room} ${fmtNumber(r.written)}일${skipped}`
      : `이미 가져온 대화예요 · 바뀐 날이 없어요${skipped}`;
    if (last) notify.ok(<OpenLink path={last}>{msg}</OpenLink>);
    else notify.ok(msg);
  };

  // whole-page drop zone
  const filesRef = useRef(handleFiles);
  useEffect(() => {
    filesRef.current = handleFiles;
  });
  useEffect(() => {
    let depth = 0;
    const hasFiles = (e: DragEvent) => !!e.dataTransfer && Array.from(e.dataTransfer.types).includes('Files');
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth++;
      setDragging(true);
    };
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = 'copy';
    };
    const leave = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const files = Array.from(e.dataTransfer?.files ?? []);
      if (files.length) void filesRef.current(files);
    };
    window.addEventListener('dragenter', enter);
    window.addEventListener('dragover', over);
    window.addEventListener('dragleave', leave);
    window.addEventListener('drop', drop);
    return () => {
      window.removeEventListener('dragenter', enter);
      window.removeEventListener('dragover', over);
      window.removeEventListener('dragleave', leave);
      window.removeEventListener('drop', drop);
    };
  }, []);

  // ?import=kakao|file from onboarding and 오늘
  const want = route.params.get('import');
  const handled = useRef<string | null>(null);
  useEffect(() => {
    if (!want) {
      handled.current = null;
      return;
    }
    if (handled.current === want) return;
    handled.current = want;
    if (want === 'kakao') setKakao({open: true, file: null});
    else if (want === 'file') {
      fileButton.current?.focus();
      setAttention(true);
      // may be ignored without a fresh user gesture; the highlighted button stays as the way in
      try {
        fileInput.current?.click();
      } catch {
        /* picker blocked */
      }
    }
    setParams({import: null});
  }, [want]);
  useEffect(() => {
    if (!attention) return;
    const t = window.setTimeout(() => setAttention(false), 2400);
    return () => window.clearTimeout(t);
  }, [attention]);

  // ------------------------------------------------------------- render

  const count = rows.length;
  const pickFile = () => fileInput.current?.click();

  let list: ReactNode;
  if (inbox.isPending) list = <LoadingRows rows={3} height={96} />;
  else if (inbox.isError) list = <ErrorState error={inbox.error} onRetry={() => void inbox.refetch()} feature="받은함" />;
  else if (!count)
    list = (
      <div className="lm-inbox-empty">
        <EmptyState
          icon={<Icon icon={Inbox} size="lg" />}
          title="받은함이 비었어요"
          description={`다 정리했어요. 떠오른 생각은 어디서든 ${MOD}+J로 바로 담을 수 있어요. 링크를 담으면 본문까지 가져오고, 파일을 이 화면에 끌어다 놓으면 노트로 바꿔 둬요.`}
          actions={
            <>
              <Button label="빠른 기록" icon={<Icon icon={PenLine} />} onClick={() => ui.open('capture')} />
              <Button label="카카오톡 대화 가져오기" variant="ghost" icon={<Icon icon={MessageCircle} />} onClick={() => setKakao({open: true, file: null})} />
              <Button label="파일 가져오기" variant="ghost" icon={<Icon icon={FileUp} />} onClick={pickFile} />
            </>
          }
          headingLevel={2}
        />
      </div>
    );
  else
    list = (
      <>
        <p className="lm-inbox-hint lm-small lm-muted" aria-hidden="true">
          <kbd>J</kbd> <kbd>K</kbd> 이동 · <kbd>A</kbd> 제안대로 정리 · <kbd>E</kbd> 고쳐서 정리 · <kbd>X</kbd> 버리기 · <kbd>O</kbd> 노트 열기
        </p>
        <ul className="lm-inbox-list" ref={listRef} aria-label="받은함 기록">
          {rows.map((item, i) => (
            <InboxRow
              key={item.path}
              item={item}
              index={i}
              isActive={i === at}
              draft={draftOf(item)}
              onDraft={(d) => setDraft(item, d)}
              folders={folders}
              busy={busy?.path === item.path ? busy.kind : null}
              isExpanded={expanded.has(item.path)}
              onToggleExpand={() =>
                setExpanded((s) => {
                  const n = new Set(s);
                  if (n.has(item.path)) n.delete(item.path);
                  else n.add(item.path);
                  return n;
                })
              }
              onSelect={() => {
                if (selected !== item.path) setSelected(item.path);
              }}
              onFile={() => void fileItem(item, i)}
              onDiscard={() => void discardItem(item)}
              onEscape={() => focusRow(listRef.current, i)}
            />
          ))}
        </ul>
      </>
    );

  return (
    <div className="lm-page lm-inbox">
      <PageHeader
        title="받은함"
        subtitle={count ? `정리할 기록 ${fmtNumber(count)}개 · 제안을 확인하고 제자리로 옮겨 주세요` : '생각, 링크, 파일을 일단 담아 두고 나중에 정리해요'}
      />

      <section className="lm-inbox-capture" aria-label="기록 담기">
        <div
          onKeyDown={(e) => {
            // TextArea has no IME-aware submit; guard composition ourselves
            if (e.key === 'Enter' && isMod(e) && !isComposing(e)) {
              e.preventDefault();
              void submit();
            }
          }}
        >
          <TextArea
            label="받은함에 담기"
            isLabelHidden
            value={text}
            onChange={setText}
            rows={3}
            placeholder="떠오른 생각을 적거나 https:// 링크를 붙여 넣으세요"
          />
        </div>
        <div className="lm-inbox-capture-bar">
          <Text type="supporting" color="secondary">
            {MOD}+Enter로 담기 · 링크만 넣으면 본문을 가져와요 · 파일은 끌어다 놓아도 돼요
          </Text>
          <div className="lm-inbox-capture-buttons">
            <Button label="카카오톡" size="sm" variant="ghost" icon={<Icon icon={MessageCircle} />} onClick={() => setKakao({open: true, file: null})} />
            <span className={`lm-inbox-filebtn${attention ? ' is-attention' : ''}`}>
              <Button
                ref={fileButton}
                label={importing ? '가져오는 중' : '파일 가져오기'}
                size="sm"
                variant="ghost"
                icon={<Icon icon={FileUp} />}
                isLoading={!!importing}
                tooltip={SUPPORTED_HINT}
                onClick={pickFile}
              />
            </span>
            <Button label="담기" size="sm" isLoading={capturing} isDisabled={!text.trim()} onClick={() => void submit()} />
          </div>
        </div>
        <input
          ref={fileInput}
          type="file"
          multiple
          accept={IMPORT_ACCEPT}
          hidden
          onChange={(e) => {
            const files = Array.from(e.currentTarget.files ?? []);
            e.currentTarget.value = '';
            if (files.length) void handleFiles(files);
          }}
        />
      </section>

      {problem ? (
        <div className="lm-inbox-problem">
          <Banner status="warning" title={problem.title} description={problem.description} isDismissable dismissLabel="닫기" onDismiss={() => setProblem(null)} collapsible={false} />
        </div>
      ) : null}

      <section className="lm-inbox-queue" aria-label="정리할 기록">
        {list}
      </section>

      <KakaoDialog
        isOpen={kakao.open}
        file={kakao.file}
        onOpenChange={(o) => setKakao((k) => (o ? {...k, open: true} : {open: false, file: null}))}
        onChooseFile={(f) => setKakao({open: true, file: f})}
        onImported={onKakaoImported}
        onImportAsDocument={(f) => {
          setKakao({open: false, file: null});
          void importDocument(f);
        }}
      />

      {dragging ? (
        <div className="lm-inbox-drop" aria-hidden="true">
          <div className="lm-inbox-drop-card">
            <Icon icon={FileUp} size="lg" />
            <div className="lm-inbox-drop-title">놓으면 받은함으로 가져와요</div>
            <div className="lm-small lm-muted">{SUPPORTED_HINT}</div>
          </div>
        </div>
      ) : null}
    </div>
  );
}

/**
 * 묻기: one calm input. Typing shows instant results; Enter asks and streams an
 * answer with citation chips, its 근거 and save actions. Sources open in a side
 * pane, so the conversation never goes away. Replaces the legacy 검색 and 비서.
 */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Kbd} from '@astryxdesign/core/Kbd';
import {keepPreviousData, useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {FolderOpen, MessageSquarePlus, Sparkles} from 'lucide-react';
import {useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent} from 'react';
import {ApiError, api} from '../../api/client';
import type {AskSource, SearchHit, SearchScope} from '../../api/types';
import {readJSON, writeJSON} from '../../app/prefs';
import {navigate, noteHref, setParams, useRoute} from '../../app/router';
import {useIndexProgress, useSystem} from '../../app/server';
import {ui} from '../../app/ui';
import {copyText} from '../../components/CopyBlock';
import {PageHeader, RelTime, errorText, useNotify} from '../../components/common';
import {isComposing, isEditableTarget, MOD} from '../../lib/ime';
import {resolveWikilink} from '../../lib/obsidian';
import {Composer, type InstantMode} from './Composer';
import {InstantResults} from './Instant';
import {
  THREAD_KEY,
  threadKey,
  VOICE_KEY,
  buildHistory,
  cleanScope,
  failTurn,
  finishTurn,
  foldersFromNotes,
  hitId,
  fragmentFromTurn,
  isLive,
  newTurn,
  noteFromTurn,
  parseCommand,
  parseThread,
  readVoice,
  reduceFrame,
  sameScope,
  scopeFromParams,
  scopeToParams,
  serializeThread,
  shouldInstant,
  speechText,
  stopTurn,
  stripCitations,
  suggestQuestions,
  titleFromQuestion,
  type ScopeKey,
  type Turn,
} from './logic';
import {DockedPane, DrawerPane, type PaneTarget} from './NotePane';
import {TurnView, type TurnActions} from './TurnView';
import {canRecord, useDictation, useSpeaker} from './voice';
import './ask.css';

const PREFS_KEY = 'lemory.ask.prefs';
const WIDE = '(min-width: 1280px)';
/** warm-up runs once per page load, and only when an on-device model exists */
let warmed = false;

function useMedia(q: string): boolean {
  const [m, setM] = useState(() => typeof window !== 'undefined' && window.matchMedia(q).matches);
  useEffect(() => {
    const mq = window.matchMedia(q);
    const on = () => setM(mq.matches);
    on();
    mq.addEventListener('change', on);
    return () => mq.removeEventListener('change', on);
  }, [q]);
  return m;
}

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = window.setTimeout(() => setV(value), ms);
    return () => window.clearTimeout(t);
  }, [value, ms]);
  return v;
}

function loadThread(key: string | null): Turn[] {
  if (!key) return [];
  try {
    // the unkeyed thread of older builds cannot be tied to a vault: drop it
    sessionStorage.removeItem(THREAD_KEY);
    return parseThread(sessionStorage.getItem(key));
  } catch {
    return [];
  }
}

function requestErrorText(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 0) return '서버에 연결할 수 없어요. lemory 서버가 실행 중인지 확인해 주세요.';
    if (e.unavailable) return '이 서버에는 묻기 기능이 없어요. Lemory를 최신 버전으로 업데이트해 주세요.';
  }
  return `답변하지 못했어요: ${errorText(e)}`;
}

export default function AskPage() {
  const route = useRoute();
  const qc = useQueryClient();
  const notify = useNotify();
  const system = useSystem();
  const progress = useIndexProgress();
  const wide = useMedia(WIDE);
  const listId = `lm-ask-hits-${useId().replace(/[^a-zA-Z0-9_-]/g, '')}`;

  // ---------------------------------------------------------------- prefs
  const [prefs, setPrefs] = useState(() => {
    const p = readJSON<{k?: number; mode?: InstantMode}>(PREFS_KEY, {});
    return {k: [4, 8, 16].includes(p.k ?? 0) ? (p.k as number) : 8, mode: (['fast', 'hybrid', 'vector', 'bm25'] as const).includes(p.mode as InstantMode) ? (p.mode as InstantMode) : 'fast'};
  });
  const updatePrefs = (patch: Partial<typeof prefs>) =>
    setPrefs((p) => {
      const next = {...p, ...patch};
      writeJSON(PREFS_KEY, next);
      return next;
    });

  // ---------------------------------------------------------------- scope (lives in the URL)
  const scopeKey = route.params.toString();
  const scope = useMemo(() => scopeFromParams(new URLSearchParams(scopeKey)), [scopeKey]);
  const [panelOpen, setPanelOpen] = useState(false);
  const patchScope = useCallback((patch: Partial<Record<ScopeKey, string | null>>) => {
    const next: SearchScope = {...scopeFromParams(new URLSearchParams(location.hash.split('?')[1] ?? ''))};
    for (const [k, v] of Object.entries(patch) as Array<[ScopeKey, string | null]>) {
      if (v) next[k] = v;
      else delete next[k];
    }
    setParams(scopeToParams(next));
  }, []);

  // ---------------------------------------------------------------- data for scope + empty state
  const notes = useQuery({queryKey: ['notes'], queryFn: api.notes, staleTime: 30_000});
  const tags = useQuery({queryKey: ['tags'], queryFn: api.tags, staleTime: 60_000});
  const titles = useQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000, retry: false});
  const assistant = useQuery({queryKey: ['assistant'], queryFn: api.assistant, retry: false, staleTime: 60_000});
  const folders = useMemo(() => foldersFromNotes(notes.data ?? []), [notes.data]);
  const suggestions = useMemo(() => suggestQuestions(notes.data ?? [], tags.data ?? []), [notes.data, tags.data]);
  const topTags = useMemo(() => (tags.data ?? []).slice(0, 8), [tags.data]);
  const recent = useMemo(() => (notes.data ?? []).slice().sort((a, b) => b.mtime - a.mtime).slice(0, 5), [notes.data]);
  const titleList = useMemo(() => titles.data?.titles ?? [], [titles.data]);
  const resolve = useCallback((t: string) => resolveWikilink(t, titleList)?.path ?? null, [titleList]);

  // ---------------------------------------------------------------- input + instant results
  const [input, setInput] = useState('');
  const [active, setActive] = useState(-1);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const lastAsked = useRef<string>('');
  const debounced = useDebounced(input.trim(), 200);
  const instantOn = shouldInstant(debounced) && debounced !== lastAsked.current && input.trim() === debounced;
  const instant = useQuery({
    queryKey: ['ask-instant', debounced, prefs.mode, JSON.stringify(scope)],
    queryFn: ({signal}) => api.search(debounced, {k: 8, mode: prefs.mode, ...scope}, signal),
    enabled: instantOn,
    placeholderData: keepPreviousData,
    retry: false,
    staleTime: 10_000,
  });
  const showInstant = shouldInstant(input) && input.trim() !== lastAsked.current;
  const hits = showInstant ? (instant.data?.hits ?? []) : [];

  // keep the highlighted result in view
  useEffect(() => {
    if (active >= 0) document.getElementById(hitId(listId, active))?.scrollIntoView({block: 'nearest'});
  }, [active, listId]);

  const setInputText = (v: string) => {
    setInput(v);
    setActive(-1);
  };

  // ---------------------------------------------------------------- the thread
  // kept per vault (/api/system.vault); until the vault is known nothing is loaded or saved
  const storeKey = threadKey(system.data?.vault);
  const [turns, setTurns] = useState<Turn[]>(() => loadThread(storeKey));
  const loadedFor = useRef(storeKey);
  const turnsRef = useRef(turns);
  turnsRef.current = turns;
  const ctrl = useRef<AbortController | null>(null);
  const streaming = turns.some(isLive);

  // persist: immediately when idle, at most twice a second while streaming
  const saveTimer = useRef<number | undefined>(undefined);
  useEffect(() => {
    if (loadedFor.current === storeKey) return;
    // the vault became known, or the server now serves another vault: show that vault's thread
    loadedFor.current = storeKey;
    ctrl.current?.abort();
    setTurns(loadThread(storeKey));
  }, [storeKey]);
  useEffect(() => {
    const write = () => {
      saveTimer.current = undefined;
      const key = loadedFor.current;
      if (!key) return;
      try {
        if (turnsRef.current.length) sessionStorage.setItem(key, serializeThread(turnsRef.current));
        else sessionStorage.removeItem(key);
      } catch {
        /* storage full or blocked: the thread just will not survive a reload */
      }
    };
    if (!streaming) {
      window.clearTimeout(saveTimer.current);
      write();
    } else if (saveTimer.current === undefined) saveTimer.current = window.setTimeout(write, 500);
  }, [turns, streaming]);

  // stop the stream when leaving the page (deferred so StrictMode's re-mount does not abort)
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      window.setTimeout(() => {
        if (!alive.current) ctrl.current?.abort();
      }, 0);
    };
  }, []);

  const patchTurn = useCallback((id: string, fn: (t: Turn) => Turn) => setTurns((ts) => ts.map((t) => (t.id === id ? fn(t) : t))), []);

  const run = useCallback(
    async (question: string, opts: {replace?: Turn; fresh?: boolean} = {}) => {
      ctrl.current?.abort();
      const ac = new AbortController();
      ctrl.current = ac;
      const current = turnsRef.current;
      const idx = opts.replace ? current.findIndex((t) => t.id === opts.replace?.id) : -1;
      const before = idx >= 0 ? current.slice(0, idx) : current;
      const useScope = cleanScope(opts.replace ? opts.replace.scope : scopeFromParams(new URLSearchParams(location.hash.split('?')[1] ?? '')));
      const turn = newTurn(question, useScope);
      setTurns((ts) => {
        const i = opts.replace ? ts.findIndex((t) => t.id === opts.replace?.id) : -1;
        return i >= 0 ? [...ts.slice(0, i), turn, ...ts.slice(i + 1)] : [...ts, turn];
      });
      lastAsked.current = question;
      // reveal the new turn once it is on screen
      window.requestAnimationFrame(() =>
        window.requestAnimationFrame(() => {
          document
            .querySelector(`[data-turn="${turn.id}"]`)
            ?.scrollIntoView({block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
        }),
      );
      try {
        // the thread's first turn names its session note in chats/ (server-side, assistant_log_sessions)
        const session = (before[0] ?? turn).id;
        await api.askStream({question, k: prefs.k, scope: useScope, history: opts.fresh ? [] : buildHistory(before), session},(f) => patchTurn(turn.id, (t) => reduceFrame(t, f)), ac.signal);
        patchTurn(turn.id, finishTurn);
      } catch (e) {
        if ((e as Error)?.name === 'AbortError' || ac.signal.aborted) patchTurn(turn.id, stopTurn);
        else patchTurn(turn.id, (t) => failTurn(t, requestErrorText(e), e instanceof ApiError && e.unavailable ? 'unavailable' : e instanceof ApiError && e.status === 0 ? 'offline' : undefined));
      } finally {
        if (ctrl.current === ac) ctrl.current = null;
      }
    },
    [patchTurn, prefs.k],
  );

  const stop = useCallback(() => {
    ctrl.current?.abort();
    setTurns((ts) => ts.map(stopTurn));
  }, []);

  // ---------------------------------------------------------------- ?q= from the palette / onboarding / reload
  const urlQ = route.params.get('q') ?? '';
  const handledQ = useRef<string | null>(null);
  useEffect(() => {
    if (!urlQ || urlQ === handledQ.current) return;
    handledQ.current = urlQ;
    const last = turnsRef.current[turnsRef.current.length - 1];
    if (last && last.question === urlQ) {
      // a reload: the thread already has this answer
      lastAsked.current = urlQ;
      return;
    }
    setInputText('');
    // from the palette or onboarding: a new topic, so no follow-up history is sent
    void run(urlQ, {fresh: true});
  }, [urlQ, run]);

  // ---------------------------------------------------------------- commands + submit
  const remember = useMutation({
    mutationFn: (b: {content: string; title?: string}) => api.remember(b),
    onSuccess: async (r) => {
      notify.ok('노트로 저장했어요', {label: '열기', run: () => navigate(noteHref(r.saved))});
      await Promise.all([qc.invalidateQueries({queryKey: ['notes']}), qc.invalidateQueries({queryKey: ['titles']}), qc.invalidateQueries({queryKey: ['overview']})]);
    },
    onError: (e) => notify.error(e, '노트로 저장하지 못했어요'),
  });
  const fragment = useMutation({
    mutationFn: (b: {content: string; title?: string}) => api.rememberFragment({content: b.content, title: b.title, type: 'fact'}),
    onSuccess: async (r) => {
      notify.ok('기억으로 저장했어요', {label: '열기', run: () => navigate(noteHref(r.saved))});
      await Promise.all([qc.invalidateQueries({queryKey: ['memories']}), qc.invalidateQueries({queryKey: ['notes']}), qc.invalidateQueries({queryKey: ['titles']})]);
    },
    onError: (e) => notify.error(e, '기억으로 저장하지 못했어요'),
  });
  const [savingId, setSavingId] = useState<{note?: string; frag?: string}>({});

  const submit = useCallback(
    (raw?: string) => {
      const text = (raw ?? input).trim();
      if (!text) return;
      const cmd = parseCommand(text);
      if (cmd?.kind === 'search') {
        setInputText(cmd.q);
        inputRef.current?.focus();
        return;
      }
      if (cmd?.kind === 'remember') {
        remember.mutate({content: cmd.text});
        setInputText('');
        return;
      }
      if (cmd?.kind === 'help') {
        notify.ok('명령: /검색 질의 · /기억 남길 내용');
        return;
      }
      setInputText('');
      handledQ.current = text;
      setParams({q: text});
      void run(text);
    },
    [input, notify, remember, run],
  );

  const newConversation = () => {
    ctrl.current?.abort();
    setTurns([]);
    setPane(null);
    lastAsked.current = '';
    handledQ.current = null;
    setParams({q: null});
    setInputText('');
    inputRef.current?.focus();
  };

  // ---------------------------------------------------------------- side pane
  const [pane, setPane] = useState<PaneTarget | null>(null);
  const nonce = useRef(0);
  const openPane = useCallback((t: Omit<PaneTarget, 'nonce'>) => setPane({...t, nonce: ++nonce.current}), []);
  const openSource = useCallback((s: AskSource) => openPane({path: s.path, title: s.title, heading: s.heading, snippet: s.snippet}), [openPane]);
  const openNote = useCallback((path: string, heading: string | null) => openPane({path, heading}), [openPane]);
  const pickHit = (h: SearchHit, e?: MouseEvent) => {
    if (e && (e.metaKey || e.ctrlKey)) {
      navigate(noteHref(h.path));
      return;
    }
    openPane({path: h.path, title: h.title, heading: h.heading, snippet: h.snippet});
  };

  // ---------------------------------------------------------------- voice
  const features = system.data?.features;
  const st = assistant.data;
  const sttOn = Boolean(features?.stt || st?.stt) && canRecord();
  const ttsOn = Boolean(features?.tts || st?.tts) && typeof Audio !== 'undefined';
  const dictation = useDictation(
    (text) => {
      setInput((v) => (v.trim() ? `${v.trimEnd()} ${text}` : text));
      inputRef.current?.focus();
    },
    (msg) => notify.error(msg),
  );
  const speaker = useSpeaker((msg) => notify.error(msg));
  const voice = readVoice(typeof localStorage !== 'undefined' ? localStorage.getItem(VOICE_KEY) : null, st?.voices, st?.tts_voice);

  // ---------------------------------------------------------------- legacy warm-up of the on-device model
  const [warmMsg, setWarmMsg] = useState<string | null>(null);
  useEffect(() => {
    if (!st?.available || warmed) return;
    // not aborted on unmount: it is a short one-off stream, and the model stays loaded
    warmed = true;
    api
      .warmup((f) => {
        if (f.stage === 'done') setWarmMsg(null);
        else if (f.status === 'loading') setWarmMsg(f.msg || '모델을 불러오는 중');
      })
      .catch(() => {
        warmed = false;
      })
      .finally(() => setWarmMsg(null));
  }, [st?.available]);

  // ---------------------------------------------------------------- actions for turns
  const actions = useMemo<TurnActions>(
    () => ({
      onOpenSource: openSource,
      onOpenNote: openNote,
      resolve,
      onRetry: (t) => void run(t.question, {replace: t}),
      onCopy: async (t) => {
        const ok = await copyText(t.answer);
        if (ok) notify.ok('답변을 복사했어요');
        else notify.error('클립보드에 접근하지 못했어요');
      },
      onSaveNote: (t) => {
        setSavingId((s) => ({...s, note: t.id}));
        remember.mutate({content: noteFromTurn(t), title: titleFromQuestion(t.question)}, {onSettled: () => setSavingId((s) => ({...s, note: undefined}))});
      },
      onSaveFragment: (t) => {
        setSavingId((s) => ({...s, frag: t.id}));
        fragment.mutate(
          {content: fragmentFromTurn(t), title: titleFromQuestion(stripCitations(t.question))},
          {onSettled: () => setSavingId((s) => ({...s, frag: undefined}))},
        );
      },
      onSpeak: ttsOn ? (t) => void speaker.speak(t.id, speechText(t.answer), voice) : undefined,
    }),
    // remember/fragment are stable objects per render of useMutation; their mutate is what we use
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [openSource, openNote, resolve, run, notify, ttsOn, speaker.speak, voice],
  );

  // ---------------------------------------------------------------- keyboard
  const onInputKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.target !== inputRef.current || isComposing(e)) return;
    const n = hits.length;
    if (e.key === 'ArrowDown' && n && (active >= 0 || !input.includes('\n'))) {
      e.preventDefault();
      setActive((a) => (a + 1 >= n ? 0 : a + 1));
      return;
    }
    if (e.key === 'ArrowUp' && n && active >= 0) {
      e.preventDefault();
      setActive((a) => a - 1);
      return;
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      if (active >= 0 && hits[active]) pickHit(hits[active]);
      else if (!streaming) submit();
      return;
    }
    if (e.key === 'Escape') {
      if (streaming) {
        e.preventDefault();
        stop();
      } else if (active >= 0) {
        e.preventDefault();
        setActive(-1);
      } else if (pane && wide) {
        e.preventDefault();
        setPane(null);
      } else if (input) {
        e.preventDefault();
        setInputText('');
      }
    }
  };

  // `/` focuses the input here (the global `/` would navigate and drop ?q=); Esc stops a stream anywhere
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (isComposing(e) || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.querySelector('dialog[open], [role="dialog"][aria-modal="true"]')) return;
      const editable = isEditableTarget(e.target);
      if (!editable && (e.key === '/' || (!e.shiftKey && e.code === 'Slash'))) {
        e.preventDefault();
        inputRef.current?.focus();
        return;
      }
      if (!editable && e.key === 'Escape') {
        if (turnsRef.current.some(isLive)) {
          e.preventDefault();
          stop();
        } else if (paneRef.current && wideRef.current) {
          e.preventDefault();
          setPane(null);
        }
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [stop]);
  const paneRef = useRef(pane);
  paneRef.current = pane;
  const wideRef = useRef(wide);
  wideRef.current = wide;

  // ---------------------------------------------------------------- render
  const llmHint = system.data?.onboarding?.llm_hint ?? null;
  const vaultEmpty = system.data?.onboarding?.vault_empty === true || (notes.isSuccess && notes.data.length === 0);
  const indexing = progress?.state === 'indexing';
  const placeholder = turns.length ? '이어서 물어보세요' : '무엇이든 물어보세요. 내 노트에서 찾아 답해요';
  const scopeActive = !sameScope(scope, {});
  const docked = wide && pane;

  return (
    <div className={`lm-page lm-ask${docked ? ' has-pane' : ''}`}>
      <div className="lm-ask-main">
        <PageHeader
          title="묻기"
          subtitle="입력하는 동안 바로 찾고, Enter로 물으면 출처를 달아 답해요"
          actions={
            turns.length ? <Button label="새 대화" icon={<Icon icon={MessageSquarePlus} />} variant="ghost" size="sm" onClick={newConversation} /> : undefined
          }
        />

        <div className="lm-ask-top">
          <Composer
            value={input}
            onChange={setInputText}
            onKeyDown={onInputKey}
            onSubmit={() => submit()}
            onStop={stop}
            streaming={streaming}
            inputRef={inputRef}
            placeholder={placeholder}
            scope={scope}
            onScope={patchScope}
            panelOpen={panelOpen}
            onPanel={setPanelOpen}
            folders={folders}
            tags={tags.data ?? []}
            k={prefs.k}
            onK={(k) => updatePrefs({k})}
            mode={prefs.mode}
            onMode={(mode) => updatePrefs({mode})}
            mic={sttOn ? dictation : null}
            activeId={active >= 0 && hits[active] ? hitId(listId, active) : null}
            listId={listId}
            hasList={hits.length > 0}
          />

          {warmMsg ? (
            <p className="lm-ask-quiet lm-small lm-muted" role="status">
              답변 모델을 준비하고 있어요 · {warmMsg} (처음에는 내려받느라 몇 분 걸릴 수 있어요)
            </p>
          ) : null}
          {indexing ? (
            <p className="lm-ask-quiet lm-small lm-muted" role="status">
              색인하는 중이라 아직 일부 노트만 찾을 수 있어요{progress?.message ? ` · ${progress.message}` : ''}
            </p>
          ) : null}

          {showInstant ? (
            <InstantResults
              listId={listId}
              data={instant.data}
              fetching={instant.isFetching}
              error={instant.error}
              active={active}
              onPick={(h, e) => pickHit(h, e)}
              onRetry={() => void instant.refetch()}
            />
          ) : null}
        </div>

        {turns.length ? (
          <section className="lm-ask-thread" aria-label="대화">
            {turns.map((t, i) => (
              <TurnView
                key={t.id}
                turn={t}
                actions={actions}
                isLast={i === turns.length - 1}
                speaking={speaker.playing === t.id}
                speakLoading={speaker.loading === t.id}
                savingNote={savingId.note === t.id}
                savingFragment={savingId.frag === t.id}
                llmHint={llmHint}
              />
            ))}
          </section>
        ) : !showInstant ? (
          vaultEmpty ? (
            <EmptyState
              icon={<Icon icon={FolderOpen} size="lg" />}
              title="볼트가 아직 비어 있어요"
              description="노트가 생기면 여기서 물어볼 수 있어요. 한 줄 기록부터 시작해 보세요."
              actions={<Button label="빠른 기록" onClick={() => ui.open('capture')} />}
              headingLevel={2}
            />
          ) : (
            <div className="lm-ask-empty">
              {suggestions.length ? (
                <>
                  <h2 className="lm-section-title lm-ask-empty-h">
                    <Sparkles size={16} aria-hidden /> 이렇게 물어보세요
                  </h2>
                  <div className="lm-chips">
                    {suggestions.map((q) => (
                      <button key={q} type="button" className="lm-chip" onClick={() => submit(q)}>
                        {q}
                      </button>
                    ))}
                  </div>
                </>
              ) : null}
              {topTags.length ? (
                <>
                  <h2 className="lm-section-title lm-ask-empty-h">태그로 좁히기</h2>
                  <div className="lm-chips">
                    {topTags.map((t) => (
                      <button
                        key={t.tag}
                        type="button"
                        className={`lm-chip${scope.tag === t.tag ? ' is-on' : ''}`}
                        aria-pressed={scope.tag === t.tag}
                        onClick={() => {
                          patchScope({tag: scope.tag === t.tag ? null : t.tag});
                          inputRef.current?.focus();
                        }}
                      >
                        #{t.tag} <span className="lm-muted">{t.count}</span>
                      </button>
                    ))}
                  </div>
                </>
              ) : null}
              {recent.length ? (
                <>
                  <h2 className="lm-section-title lm-ask-empty-h">최근 노트</h2>
                  <ul className="lm-rows lm-ask-recent">
                    {recent.map((n) => (
                      <li key={n.path}>
                        <button type="button" className="lm-row lm-ask-recent-row" onClick={() => openPane({path: n.path, title: n.title})}>
                          <span className="lm-row-title">{n.title}</span>
                          <RelTime ts={n.mtime} />
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
              <ul className="lm-ask-tips lm-small lm-muted">
                <li>
                  {scopeActive ? '지금 정한 범위 안에서만 찾아요. ' : ''}‘범위’로 폴더·태그·종류·기간을 좁힐 수 있어요.
                </li>
                <li>
                  어디서든 <Kbd keys="/" /> 를 누르면 여기로 와요. 노트로 바로 가려면 <Kbd keys={`${MOD}+K`} />.
                </li>
                <li>
                  <code>/기억 남길 내용</code>으로 바로 기록할 수 있어요.
                </li>
              </ul>
            </div>
          )
        ) : null}
      </div>

      {docked && pane ? <DockedPane target={pane} onClose={() => setPane(null)} onOpen={openNote} /> : null}
      {!wide ? <DrawerPane target={pane} onClose={() => setPane(null)} onOpen={openNote} /> : null}
    </div>
  );
}

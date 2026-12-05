import {CommandPalette, CommandPaletteFooter, CommandPaletteInput, useCommandPaletteContext} from '@astryxdesign/core/CommandPalette';
import {Icon} from '@astryxdesign/core/Icon';
import {Kbd} from '@astryxdesign/core/Kbd';
import type {SearchSource} from '@astryxdesign/core/Typeahead';
import {useQueryClient} from '@tanstack/react-query';
import {CalendarPlus, FilePlus2, FileText, Compass,
  Keyboard, PenLine, RefreshCw, Sparkles, SunMoon} from 'lucide-react';
import {useEffect, useMemo, useRef, type ComponentType, type KeyboardEvent} from 'react';
import {ApiError, api} from '../api/client';
import type {NoteRow} from '../api/types';
import {useNotify} from '../components/common';
import {hangulMatch, josa} from '../lib/hangul';
import {isComposing, MOD} from '../lib/ime';
import {dirname} from '../lib/obsidian';
import {cycleMode, getMode, MODE_LABEL} from './prefs';
import {href, navigate, noteHref} from './router';
import {pickEnterTarget} from './paletteEnter';
import {NAV} from './Shell';
import {ui} from './ui';

interface PalAux {
  group: string;
  sub?: string;
  icon: ComponentType;
  keywords?: string;
  hint?: string;
  run: () => void;
}
interface PalItem {
  id: string;
  label: string;
  auxiliaryData: PalAux;
}

/** The rows a typed query shows before the server answers (built synchronously). */
type Quick = (query: string) => string | null;

/**
 * The palette input, plus two fixes: the first result is highlighted as soon
 * as a typed query has rows (so Enter has something to run), and Enter right
 * after typing runs the first row for exactly what was typed, even while the
 * server suggestions are still loading. IME-safe: a composing Enter is left alone.
 */
function PaletteInput({quick, run}: {quick: Quick; run: (id: string) => void}) {
  const ctx = useCommandPaletteContext();
  const count = ctx?.selectableItems.length ?? 0;
  const search = ctx?.search ?? '';
  const hl = ctx?.highlightedIndex ?? -1;
  const setHl = ctx?.setHighlightedIndex;
  useEffect(() => {
    if (search.trim() && hl < 0 && count > 0) setHl?.(0);
  }, [search, count, hl, setHl]);
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter' || e.shiftKey || isComposing(e) || !ctx) return;
    const typed = e.currentTarget.value;
    // the search for this text may not even have started yet (the input
    // debounces): its instant rows are rebuilt here synchronously
    const first = quick(typed.trim());
    const id = pickEnterTarget({
      typed,
      committed: ctx.search,
      highlightedIndex: ctx.highlightedIndex,
      selectable: ctx.selectableItems,
      instant: first ? {query: typed.trim(), id: first} : null,
    });
    e.preventDefault(); // handled here (or nothing to run yet): the palette must not act on a stale row
    if (id) run(id);
  };
  return <CommandPaletteInput placeholder="노트, 메뉴, 동작 찾기… (초성도 돼요)" label="찾을 내용" onKeyDown={onKeyDown} />;
}

export function CommandPaletteHost({isOpen, onOpenChange}: {isOpen: boolean; onOpenChange: (o: boolean) => void}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const lastItems = useRef(new Map<string, PalItem>());

  const {source, quick} = useMemo<{source: SearchSource<PalItem>; quick: Quick}>(() => {
    const nav: PalItem[] = NAV.map((n, i) => ({
      id: `nav:${n.name}`,
      label: `${josa(n.label, '으로/로')} 이동`,
      auxiliaryData: {group: '이동', icon: n.icon, keywords: n.name, hint: `Alt ${i + 1}`, run: () => navigate(href(n.name))},
    }));
    const actions: PalItem[] = [
      {id: 'act:new', label: '새 노트', auxiliaryData: {group: '동작', icon: FilePlus2, keywords: 'new note 만들기 작성', run: () => ui.open('newNote')}},
      {id: 'act:capture', label: '빠른 기록', auxiliaryData: {group: '동작', icon: PenLine, keywords: 'capture memo 메모 받은함', hint: `${MOD} J`, run: () => ui.open('capture')}},
      {id: 'act:daily', label: '오늘의 데일리 노트', auxiliaryData: {group: '동작', icon: CalendarPlus, keywords: 'daily 일지 일기', run: () => navigate(href('today'))}},
      {
        id: 'act:sync',
        label: '색인 동기화',
        auxiliaryData: {
          group: '동작',
          icon: RefreshCw,
          keywords: 'index sync 재색인 업데이트',
          run: () => {
            notify.ok('색인을 동기화하고 있어요…');
            api
              .index(false)
              .then((r) => {
                notify.ok(`색인 완료 · 추가 ${r.added} · 수정 ${r.updated} · 삭제 ${r.removed} (${r.seconds.toFixed(1)}초)`);
                qc.invalidateQueries();
              })
              .catch((e) => notify.error(e, '색인 실패'));
          },
        },
      },
      {
        id: 'act:theme',
        label: '테마 전환',
        auxiliaryData: {
          group: '동작',
          icon: SunMoon,
          keywords: 'theme dark light 다크 라이트 화면 모드',
          hint: `⇧${MOD} L`,
          sub: `지금: ${MODE_LABEL[getMode()]}`,
          run: () => {
            const m = cycleMode();
            notify.ok(`화면 모드: ${MODE_LABEL[m]}`);
          },
        },
      },
      {id: 'act:onboarding', label: '처음 시작 안내', auxiliaryData: {group: '동작', icon: Compass, keywords: 'onboarding welcome 시작 안내 설정 mcp 가져오기', run: () => ui.open('onboarding')}},
      {id: 'act:keys', label: '단축키 보기', auxiliaryData: {group: '동작', icon: Keyboard, keywords: 'shortcuts help 도움말', hint: '?', run: () => ui.open('shortcuts')}},
    ];
    const local = [...nav, ...actions];
    const matchLocal = (q: string) =>
      local.filter((it) => hangulMatch(it.label, q) || (it.auxiliaryData.keywords && hangulMatch(it.auxiliaryData.keywords, q)));
    const noteItem = (path: string, title: string, sub?: string): PalItem => ({
      id: `note:${path}`,
      label: title,
      auxiliaryData: {group: '노트', icon: FileText, sub: sub ?? (dirname(path) || '볼트 루트'), run: () => navigate(noteHref(path))},
    });
    let ctl: AbortController | null = null;
    const remember = (items: PalItem[]) => {
      items.forEach((i) => lastItems.current.set(i.id, i));
      return items;
    };
    // commands that match go first, then 묻기: what Enter runs before the notes arrive
    const instantRows = (q: string) =>
      remember([
        ...matchLocal(q),
        {id: `ask:${q}`, label: `“${q}” 묻기`, auxiliaryData: {group: '동작', icon: Sparkles, sub: '볼트에서 찾아 답합니다', run: () => navigate(href('ask', '', {q}))}},
      ]);
    const source: SearchSource<PalItem> = {
      bootstrap: () => {
        const recent = ((qc.getQueryData(['notes']) as NoteRow[] | undefined) ?? [])
          .slice()
          .sort((a, b) => b.mtime - a.mtime)
          .slice(0, 5)
          .map((n) => noteItem(n.path, n.title, '최근 수정'));
        if (!qc.getQueryData(['notes'])) void qc.prefetchQuery({queryKey: ['notes'], queryFn: api.notes});
        return remember([...actions.slice(0, 2), ...recent, ...nav]);
      },
      search: async (raw, context) => {
        const q = raw.trim();
        if (!q) return remember([...actions.slice(0, 2), ...nav]);
        context?.update(instantRows(q));
        ctl?.abort();
        ctl = new AbortController();
        let notes: PalItem[] = [];
        try {
          const res = await api.suggest(q, 8, ctl.signal);
          notes = res.items.map((s) => noteItem(s.path, s.title, s.match === 'chosung' ? `초성 일치 · ${dirname(s.path) || '루트'}` : undefined));
        } catch (e) {
          if ((e as Error).name === 'AbortError') return [];
          // older server without /api/suggest: match titles locally
          if (e instanceof ApiError && e.unavailable) {
            const ts = await qc.fetchQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000});
            notes = ts.titles.filter((t) => hangulMatch(t.title, q)).slice(0, 8).map((t) => noteItem(t.path, t.title));
          }
        }
        const create: PalItem = {
          id: `new:${q}`,
          label: `새 노트 “${q}” 만들기`,
          auxiliaryData: {group: '동작', icon: FilePlus2, sub: '노트에 만들고 바로 편집합니다', run: () => ui.open('newNote', {title: q})},
        };
        const exact = notes.some((n) => n.label === q);
        return remember([...instantRows(q), ...notes, ...(exact ? [] : [create])]);
      },
      cancel: () => ctl?.abort(),
    };
    return {source, quick: (q: string) => (q ? instantRows(q)[0].id : null)};
  }, [qc, notify]);

  const lastRun = useRef({id: '', at: 0});
  const run = (id: string) => {
    const now = performance.now();
    if (lastRun.current.id === id && now - lastRun.current.at < 400) return;
    lastRun.current = {id, at: now};
    const it = lastItems.current.get(id);
    onOpenChange(false);
    if (it) setTimeout(() => it.auxiliaryData.run(), 0);
  };

  return (
    <CommandPalette<PalItem>
      isOpen={isOpen}
      onOpenChange={onOpenChange}
      searchSource={source}
      label="명령 팔레트"
      width={620}
      input={<PaletteInput quick={quick} run={run} />}
      footer={
        <CommandPaletteFooter>
          <span className="lm-pal-sub">
            <Kbd keys="↑ ↓" /> 이동 · <Kbd keys="Enter" /> 열기 · <Kbd keys="Esc" /> 닫기
          </span>
        </CommandPaletteFooter>
      }
      emptySearchText="일치하는 항목이 없어요"
      emptyBootstrapText="무엇이든 입력해 보세요"
      onValueChange={run}
      renderItem={(item) => (
        <span className="lm-pal-row" onClick={() => run(item.id)}>
          <Icon icon={item.auxiliaryData.icon} size="sm" className="lm-pal-icon" />
          <span className="lm-pal-text">
            <span>{item.label}</span>
            {item.auxiliaryData.sub ? <span className="lm-pal-sub">{item.auxiliaryData.sub}</span> : null}
          </span>
          {item.auxiliaryData.hint ? <Kbd keys={item.auxiliaryData.hint} /> : null}
        </span>
      )}
    />
  );
}

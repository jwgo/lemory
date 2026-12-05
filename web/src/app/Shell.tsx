import {AppShell} from '@astryxdesign/core/AppShell';
import {Banner} from '@astryxdesign/core/Banner';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Icon} from '@astryxdesign/core/Icon';
import {SideNav, SideNavHeading, SideNavItem, SideNavSection} from '@astryxdesign/core/SideNav';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {Tooltip} from '@astryxdesign/core/Tooltip';
import {useQuery} from '@tanstack/react-query';
import {
  BookOpenText,
  BrainCircuit,
  CalendarDays,
  Inbox,
  Monitor,
  Moon,
  Network,
  Repeat2,
  Search,
  Settings,
  Sparkles,
  Sun,
} from 'lucide-react';
import {Component, Suspense, useEffect, useRef, useState, type ComponentType, type ReactNode} from 'react';
import {lazyRetry, preloadChunks} from './lazy';
import {api} from '../api/client';
import {LoadingRows} from '../components/common';
import {fmtNumber, relTime} from '../lib/dates';
import {MOD} from '../lib/ime';
import {vaultName} from '../lib/obsidian';
import {LemonMark} from './LemonMark';
import {cycleMode, MODE_LABEL, useMode} from './prefs';
import {href, useRoute, type RouteName} from './router';
import {useGlobalKeys, ui, useUI} from './ui';
import {ErrorBoundary} from './ErrorBoundary';
import {useShouldOnboard} from './onboardingState';
import {useConnection, useIndexProgress} from './server';

const PAGES: Record<RouteName, React.LazyExoticComponent<ComponentType>> = {
  today: lazyRetry(() => import('../routes/today/TodayPage')),
  inbox: lazyRetry(() => import('../routes/inbox/InboxPage')),
  notes: lazyRetry(() => import('../routes/notes/NotesPage')),
  ask: lazyRetry(() => import('../routes/ask/AskPage')),
  review: lazyRetry(() => import('../routes/review/ReviewPage')),
  memory: lazyRetry(() => import('../routes/memory/MemoryPage')),
  graph: lazyRetry(() => import('../routes/graph/GraphPage')),
  settings: lazyRetry(() => import('../routes/settings/SettingsPage')),
};

export const NAV: Array<{name: RouteName; label: string; icon: ComponentType; key: string}> = [
  {name: 'today', label: '오늘', icon: CalendarDays, key: 't'},
  {name: 'inbox', label: '받은함', icon: Inbox, key: 'i'},
  {name: 'notes', label: '노트', icon: BookOpenText, key: 'n'},
  {name: 'ask', label: '묻기', icon: Sparkles, key: 'a'},
  {name: 'review', label: '복습', icon: Repeat2, key: 'r'},
  {name: 'memory', label: '기억', icon: BrainCircuit, key: 'm'},
  {name: 'graph', label: '그래프', icon: Network, key: 'g'},
  {name: 'settings', label: '설정', icon: Settings, key: 's'},
];

// overlays load on first use: they are not needed to paint the first screen
const CommandPaletteHost = lazyRetry(() => import('./Palette').then((m) => ({default: m.CommandPaletteHost})));
const QuickCapture = lazyRetry(() => import('./QuickCapture').then((m) => ({default: m.QuickCapture})));
const ShortcutSheet = lazyRetry(() => import('./Shortcuts').then((m) => ({default: m.ShortcutSheet})));
const NewNoteDialog = lazyRetry(() => import('./NewNote').then((m) => ({default: m.NewNoteDialog})));
const OnboardingDialog = lazyRetry(() => import('./Onboarding').then((m) => ({default: m.OnboardingDialog})));

/** Overlays fail quietly: a broken overlay must never take the page down with it. */
class Quiet extends Component<{children: ReactNode}, {failed: boolean}> {
  override state = {failed: false};
  static getDerivedStateFromError() {
    return {failed: true};
  }
  override render() {
    return this.state.failed ? null : this.props.children;
  }
}

/** True from the first time `flag` was true (keeps a lazily loaded overlay mounted for its close animation). */
function useOnce(flag: boolean): boolean {
  const seen = useRef(false);
  if (flag) seen.current = true;
  return seen.current;
}

const TITLES: Record<RouteName, string> = {
  today: '오늘', inbox: '받은함', notes: '노트', ask: '묻기', review: '복습', memory: '기억', graph: '그래프', settings: '설정',
};

function useCounts() {
  const today = useQuery({queryKey: ['today', 'counts'], queryFn: () => api.today(), refetchInterval: 60_000, retry: false});
  return today.data?.briefing.counts ?? null;
}

function StatusLine({online}: {online: boolean}) {
  const ov = useQuery({queryKey: ['overview'], queryFn: api.overview, refetchInterval: 30_000});
  const progress = useIndexProgress();
  const o = ov.data;
  if (!online)
    return (
      <div className="lm-statusline" role="status">
        <div className="lm-statusline-row">
          <StatusDot variant="error" label="서버 연결 안 됨" isPulsing />
          <span>다시 연결하는 중…</span>
        </div>
      </div>
    );
  return (
    <div className="lm-statusline" role="status" aria-live="polite">
      <div className="lm-statusline-row">
        <StatusDot
          variant={o?.watcher_alive ? 'success' : 'warning'}
          label={o?.watcher_alive ? '실시간 감시 중' : '감시 꺼짐'}
          tooltip={o?.watcher_alive ? '볼트 변경을 실시간으로 반영하고 있어요' : '볼트 감시가 꺼져 있어요. 설정에서 다시 색인할 수 있어요'}
        />
        <span>{o ? `노트 ${fmtNumber(o.documents)} · 연결 ${fmtNumber(o.links)}` : '연결 중…'}</span>
      </div>
      {progress?.state === 'indexing' ? (
        <div className="lm-statusline-progress">
          <ProgressBar label="색인 진행률" isLabelHidden value={progress.percent} isIndeterminate={!progress.total} />
          <span>{progress.message ?? `색인 중 · ${progress.done}/${progress.total}`}</span>
        </div>
      ) : o ? (
        <div className="lm-statusline-row">
          <span>
            색인 {relTime(Number(o.last_sync))} · {o.provider ?? 'local'}
          </span>
        </div>
      ) : null}
    </div>
  );
}

function ThemeButton() {
  const mode = useMode();
  const IconC = mode === 'light' ? Sun : mode === 'dark' ? Moon : Monitor;
  return (
    <IconButton
      label={`화면 모드: ${MODE_LABEL[mode]} (눌러서 바꾸기)`}
      tooltip={`화면: ${MODE_LABEL[mode]}`}
      icon={<Icon icon={IconC} />}
      variant="ghost"
      size="sm"
      onClick={() => cycleMode()}
    />
  );
}

export function Shell() {
  const route = useRoute();
  const counts = useCounts();
  const ov = useQuery({queryKey: ['overview'], queryFn: api.overview, refetchInterval: 30_000});
  const sys = useQuery({queryKey: ['system'], queryFn: api.system, staleTime: 5 * 60_000, retry: false});
  const state = useUI();
  const [navOpen, setNavOpen] = useState(false);
  const {online} = useConnection();
  const shouldOnboard = useShouldOnboard();
  useGlobalKeys();
  // once warm, the palette is mounted closed: the first ⌘K then opens in the same
  // render, so keys typed right after it reach the palette, not the open editor
  const [warm, setWarm] = useState(false);
  useEffect(() => preloadChunks(() => setWarm(true)), []);
  const seenPalette = useOnce(state.palette) || warm;
  const seenCapture = useOnce(state.capture);
  const seenShortcuts = useOnce(state.shortcuts);
  const seenOnboarding = useOnce(state.onboarding);
  const seenNewNote = useOnce(state.newNote);
  useEffect(() => {
    if (shouldOnboard) ui.open('onboarding');
  }, [shouldOnboard]);

  useEffect(() => {
    document.title = `${TITLES[route.name]} · Lemory`;
    setNavOpen(false);
  }, [route.name]);

  const Page = PAGES[route.name];
  const vault = sys.data?.vault_name ?? vaultName(ov.data?.vault);
  const badge = (n: number | undefined) => (n ? <span className="lm-count" aria-label={`${n}개`}>{n}</span> : undefined);

  const sideNav = (
    <SideNav
      collapsible={{hasButton: true, buttonLabel: '사이드바 접기'}}
      header={<SideNavHeading heading="Lemory" subheading={vault} icon={<LemonMark />} headingHref={href('today')} />}
      topContent={
        <Tooltip content={`검색과 이동 (${MOD}+K)`} placement="end">
          <button type="button" className="lm-search-trigger" onClick={() => ui.open('palette')} aria-keyshortcuts="Control+K Meta+K">
            <Icon icon={Search} size="sm" />
            <span>찾기 · 이동</span>
            <kbd className="lm-kbd-inline">{MOD} K</kbd>
          </button>
        </Tooltip>
      }
      footer={<StatusLine online={online} />}
      footerIcons={
        <>
          <ThemeButton />
          <IconButton label="단축키 보기" tooltip="단축키 (?)" icon={<Icon icon="info" />} variant="ghost" size="sm" onClick={() => ui.open('shortcuts')} />
        </>
      }
    >
      <SideNavSection title="기본" isHeaderHidden>
        {NAV.slice(0, 6).map((n) => (
          <SideNavItem
            key={n.name}
            label={n.label}
            icon={n.icon}
            href={href(n.name)}
            isSelected={route.name === n.name}
            endContent={n.name === 'inbox' ? badge(counts?.inbox) : n.name === 'review' ? badge((counts?.review_due ?? 0) + (counts?.pending ?? 0)) : undefined}
          />
        ))}
      </SideNavSection>
      <SideNavSection title="더 보기">
        {NAV.slice(6).map((n) => (
          <SideNavItem key={n.name} label={n.label} icon={n.icon} href={href(n.name)} isSelected={route.name === n.name} />
        ))}
      </SideNavSection>
    </SideNav>
  );

  return (
    <>
      <AppShell
        banner={
          online ? undefined : (
            <Banner status="warning" container="section" title="서버와 연결이 끊겼어요" description="lemory 서버가 다시 켜지면 자동으로 이어집니다. 지금까지 쓴 내용은 그대로 있어요." />
          )
        }
        sideNav={sideNav} mobileNav={{breakpoint: 'md', isOpen: navOpen, onOpenChange: setNavOpen}} contentPadding={0} variant="elevated">
        <Suspense fallback={<div className="lm-page"><LoadingRows rows={6} /></div>}>
          <ErrorBoundary resetKey={route.name + route.rest} compact>
            <Page key={route.name} />
          </ErrorBoundary>
        </Suspense>
      </AppShell>
      <Quiet>
      <Suspense fallback={null}>
        {seenPalette && <CommandPaletteHost isOpen={state.palette} onOpenChange={(o) => (o ? ui.open('palette') : ui.close('palette'))} />}
        {seenCapture && <QuickCapture isOpen={state.capture} onOpenChange={(o) => (o ? ui.open('capture') : ui.close('capture'))} />}
        {seenShortcuts && <ShortcutSheet isOpen={state.shortcuts} onOpenChange={(o) => (o ? ui.open('shortcuts') : ui.close('shortcuts'))} />}
        {seenOnboarding && <OnboardingDialog isOpen={state.onboarding} onOpenChange={(o) => (o ? ui.open('onboarding') : ui.close('onboarding'))} />}
        {seenNewNote && (
          <NewNoteDialog isOpen={state.newNote} initialTitle={state.newNoteTitle} onOpenChange={(o) => (o ? ui.open('newNote') : ui.close('newNote'))} />
        )}
      </Suspense>
      </Quiet>
    </>
  );
}

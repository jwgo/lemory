/**
 * The note side pane: opens a source without leaving the conversation. Docked
 * beside the column on wide screens, a Drawer on narrow ones. Scrolls to the
 * heading (or the snippet's paragraph) the source came from.
 */
import {Button} from '@astryxdesign/core/Button';
import {Drawer, DrawerHeader} from '@astryxdesign/core/Drawer';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {Layout, LayoutContent} from '@astryxdesign/core/Layout';
import {useQuery} from '@tanstack/react-query';
import {ExternalLink, FileQuestion, X} from 'lucide-react';
import {useCallback, useEffect, useMemo, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import {noteHref} from '../../app/router';
import {ErrorState, LoadingRows} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {resolveWikilink, splitFrontmatter} from '../../lib/obsidian';
import {baseTitle, headingTarget, snippetProbe} from './logic';

export interface PaneTarget {
  path: string;
  title?: string | null;
  heading?: string | null;
  snippet?: string | null;
  /** bumps on every open, so re-opening the same note scrolls again */
  nonce: number;
}

const isMissing = (e: unknown) => e instanceof ApiError && e.status === 404 && !e.unavailable;

function useTitles() {
  return useQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000, retry: false});
}

function PaneBody({target, onOpen}: {target: PaneTarget; onOpen: (path: string, heading: string | null) => void}) {
  const raw = useQuery({
    queryKey: ['raw', target.path],
    queryFn: () => api.raw(target.path),
    staleTime: 5_000,
    retry: (n, e) => !(e instanceof ApiError && e.status >= 400) && n < 2,
  });
  const titles = useTitles();
  const list = useMemo(() => titles.data?.titles ?? [], [titles.data]);
  const resolve = useCallback((t: string) => resolveWikilink(t, list)?.path ?? null, [list]);
  const body = useMemo(() => (raw.data ? splitFrontmatter(raw.data.content ?? '').body : ''), [raw.data]);
  const box = useRef<HTMLDivElement>(null);

  // scroll to where the source came from, and flash it briefly
  useEffect(() => {
    const root = box.current;
    if (!root || !body) return;
    const id = window.requestAnimationFrame(() => {
      const el = findAnchor(root, headingTarget(target.heading), snippetProbe(target.snippet));
      const scroller = scrollParent(root);
      if (!el) {
        if (scroller) scroller.scrollTop = 0;
        return;
      }
      if (scroller) {
        const top = el.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop - 16;
        scroller.scrollTo({top: Math.max(0, top), behavior: prefersReducedMotion() ? 'auto' : 'smooth'});
      }
      el.classList.add('lm-ask-flash');
      window.setTimeout(() => el.classList.remove('lm-ask-flash'), 1800);
    });
    return () => window.cancelAnimationFrame(id);
  }, [body, target.heading, target.snippet, target.nonce]);

  if (raw.isPending) return <LoadingRows rows={6} height={22} />;
  if (raw.error) {
    if (isMissing(raw.error))
      return (
        <EmptyState
          icon={<Icon icon={FileQuestion} size="lg" />}
          title="노트를 찾을 수 없어요"
          description="옮겨졌거나 지워진 것 같아요. 색인이 다시 돌면 근거도 바뀌어요."
          isCompact
          headingLevel={2}
        />
      );
    return <ErrorState error={raw.error} onRetry={() => void raw.refetch()} compact feature="노트 보기" />;
  }
  return (
    <div ref={box} className="lm-ask-pane-body">
      {body.trim() ? (
        <NoteMarkdown source={body} resolve={resolve} onOpenNote={onOpen} density="compact" headingLevelStart={2} className="is-compact" />
      ) : (
        <p className="lm-muted">본문이 비어 있어요.</p>
      )}
    </div>
  );
}

/** Docked (wide screens): an aside in the page grid. */
export function DockedPane({target, onClose, onOpen}: {target: PaneTarget; onClose: () => void; onOpen: (path: string, heading: string | null) => void}) {
  const title = target.title || baseTitle(target.path);
  return (
    <aside className="lm-ask-pane" aria-label={`노트 미리보기: ${title}`}>
      <header className="lm-ask-pane-head">
        <div className="lm-ask-pane-titles">
          <h2 className="lm-ask-pane-title">{title}</h2>
          <span className="lm-ask-pane-path lm-mono" title={target.path}>
            {target.path}
          </span>
        </div>
        <IconButton label="미리보기 닫기" icon={<Icon icon={X} />} variant="ghost" size="sm" onClick={onClose} tooltip="닫기 (Esc)" />
      </header>
      <div className="lm-ask-pane-actions">
        <Button label="노트에서 열기" icon={<Icon icon={ExternalLink} />} size="sm" variant="ghost" href={noteHref(target.path)} />
      </div>
      <div className="lm-ask-pane-scroll">
        <PaneBody key={target.path} target={target} onOpen={onOpen} />
      </div>
    </aside>
  );
}

/** Narrow screens: the same content in a Drawer. */
export function DrawerPane({target, onClose, onOpen}: {target: PaneTarget | null; onClose: () => void; onOpen: (path: string, heading: string | null) => void}) {
  // keep the last target so the content stays during the closing slide
  const [last, setLast] = useState(target);
  if (target && target !== last) setLast(target);
  const shown = target ?? last;
  const title = shown ? shown.title || baseTitle(shown.path) : '';
  return (
    <Drawer
      isOpen={Boolean(target)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      label="노트 미리보기"
      side="end"
      width={520}
      padding={5}
      experimental={{isFullWidthOnMobile: true}}
    >
      {shown ? (
        <Layout
          header={
            <DrawerHeader
              title={title}
              subtitle={<span className="lm-mono lm-small">{shown.path}</span>}
              endContent={<Button label="노트에서 열기" icon={<Icon icon={ExternalLink} />} size="sm" variant="ghost" href={noteHref(shown.path)} />}
              onOpenChange={(o) => !o && onClose()}
            />
          }
          content={
            <LayoutContent label="노트 내용">
              <PaneBody key={shown.path} target={shown} onOpen={onOpen} />
            </LayoutContent>
          }
        />
      ) : null}
    </Drawer>
  );
}

// ------------------------------------------------------------------ helpers

function prefersReducedMotion(): boolean {
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches === true;
}

function scrollParent(el: HTMLElement): HTMLElement | null {
  let n: HTMLElement | null = el.parentElement;
  while (n) {
    const s = getComputedStyle(n);
    if (/(auto|scroll)/.test(s.overflowY) && n.scrollHeight > n.clientHeight) return n;
    n = n.parentElement;
  }
  return null;
}

const norm = (s: string) => s.replace(/\s+/g, ' ').trim().toLowerCase();

/** The heading named `heading`, else the block whose text contains `probe`. */
function findAnchor(root: HTMLElement, heading: string | null, probe: string | null): HTMLElement | null {
  if (heading) {
    const want = norm(heading);
    const hs = Array.from(root.querySelectorAll<HTMLElement>('h1, h2, h3, h4, h5, h6'));
    const hit = hs.find((h) => norm(h.textContent ?? '') === want) ?? hs.find((h) => norm(h.textContent ?? '').includes(want));
    if (hit) return hit;
  }
  if (probe) {
    const want = norm(probe);
    const blocks = Array.from(root.querySelectorAll<HTMLElement>('p, li, blockquote, td, pre, aside'));
    const hit = blocks.find((b) => norm(b.textContent ?? '').replace(/[*_`#>=[\]]/g, '').includes(want));
    if (hit) return hit;
  }
  return null;
}

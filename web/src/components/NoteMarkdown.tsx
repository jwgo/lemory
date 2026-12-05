/**
 * Obsidian-flavoured Markdown reader on top of Astryx Markdown: callouts are
 * cut out by splitBlocks and rendered as panels around a nested reader;
 * wikilinks, #tags and ==highlights== are inline plugins.
 */
import {Markdown, type MarkdownInlinePlugin, type MarkdownSource} from '@astryxdesign/core/Markdown';
import {markdownSourceLinesPlugin} from '@astryxdesign/core/Markdown/plugins';
import {Icon} from '@astryxdesign/core/Icon';
import {AlertTriangle, BadgeInfo, CheckCircle2, ChevronRight, CircleHelp, Flame, Lightbulb, Quote, XCircle} from 'lucide-react';
import {memo, useMemo, useState, type ComponentType, type KeyboardEvent, type MouseEvent, type ReactNode} from 'react';
import {navigate, noteHref, href as routeHref} from '../app/router';
import {CALLOUT_META, MARK_RE, TAG_RE, parseWikilink, splitBlocks, wikilinkLabel} from '../lib/obsidian';

export interface NoteMarkdownProps {
  source: string;
  /** Resolve a wikilink target to a vault path (null = unresolved). */
  resolve?: (target: string) => string | null;
  /** Called when a wikilink is followed, instead of navigation. */
  onOpenNote?: (path: string, heading: string | null) => void;
  density?: 'default' | 'compact';
  headingLevelStart?: 1 | 2 | 3 | 4 | 5 | 6;
  sources?: Record<string, MarkdownSource>;
  isStreaming?: boolean;
  className?: string;
  /** Extra inline plugins (e.g. citation chips) run before the Obsidian ones. */
  extraPlugins?: MarkdownInlinePlugin[];
  /**
   * Makes task checkboxes clickable: called with the 0-based line of `source`
   * whose `[ ]`/`[x]` was clicked. Without it they stay read-only.
   */
  onToggleTask?: (line: number) => void;
}

const LINE_PLUGINS = [markdownSourceLinesPlugin] as const;

/** 0-based source line of the task whose checkbox an event hit, or null. */
function taskLineOf(target: EventTarget | null): number | null {
  const el = target as Element | null;
  const box = el?.closest?.('input[type="checkbox"], [role="checkbox"]');
  if (!box) return null;
  const item = box.closest('[data-source-line]');
  const block = box.closest('[data-line-offset]');
  if (!item || !block) return null;
  const start = Number(item.getAttribute('data-source-line'));
  const offset = Number(block.getAttribute('data-line-offset'));
  return Number.isFinite(start) && Number.isFinite(offset) ? offset + start - 1 : null;
}

function useObsidianPlugins(resolve?: NoteMarkdownProps['resolve'], onOpenNote?: NoteMarkdownProps['onOpenNote']): MarkdownInlinePlugin[] {
  return useMemo<MarkdownInlinePlugin[]>(
    () => [
      {
        pattern: /(!?)\[\[([^[\]\n]+?)\]\]/g,
        render: (m, key) => {
          const w = parseWikilink(m[2], m[1] === '!');
          const path = w.target ? (resolve?.(w.target) ?? null) : null;
          const label = wikilinkLabel(w);
          if (!path)
            return (
              <span key={key} className="lm-wikilink is-unresolved" title={`아직 없는 노트: ${w.target}`}>
                {label}
              </span>
            );
          return (
            <a
              key={key}
              className="lm-wikilink"
              href={noteHref(path)}
              title={path}
              onClick={(e) => {
                if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
                e.preventDefault();
                if (onOpenNote) onOpenNote(path, w.heading);
                else navigate(noteHref(path));
              }}
            >
              {label}
            </a>
          );
        },
      },
      {
        pattern: new RegExp(TAG_RE.source, 'gu'),
        getEndIndex: (_t, m) => (/^\d+$/.test(m[2]) ? false : (m.index ?? 0) + m[0].length),
        render: (m, key) => (
          <span key={key}>
            {m[1]}
            <a className="lm-tag" href={routeHref('notes', '', {tag: m[2]})}>
              #{m[2]}
            </a>
          </span>
        ),
      },
      {
        pattern: new RegExp(MARK_RE.source, 'g'),
        render: (m, key) => (
          <mark key={key} className="lm-mark">
            {m[1]}
          </mark>
        ),
      },
    ],
    [resolve, onOpenNote],
  );
}

const LinkRenderer = ({href, children}: {href: string; children: ReactNode}) => {
  if (/^https?:/i.test(href))
    return (
      <a className="lm-extlink" href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    );
  if (/^obsidian:/i.test(href)) return <a href={href}>{children}</a>;
  const path = decodeURIComponent(href.replace(/^\.?\//, ''));
  return (
    <a className="lm-wikilink" href={noteHref(path.endsWith('.md') ? path : `${path}.md`)}>
      {children}
    </a>
  );
};

const CALLOUT_ICON: Record<string, ComponentType> = {
  info: BadgeInfo,
  success: CheckCircle2,
  warning: AlertTriangle,
  error: XCircle,
  neutral: Quote,
  accent: CircleHelp,
};

function Callout({type, title, fold, body, render}: {type: string; title: string | null; fold: '+' | '-' | null; body: string; render: (s: string) => ReactNode}) {
  const meta = CALLOUT_META[type] ?? {title: type, tone: 'info' as const};
  const [open, setOpen] = useState(fold !== '-');
  const IconC = type === 'tip' || type === 'hint' ? Lightbulb : type === 'important' ? Flame : CALLOUT_ICON[meta.tone];
  const head = (
    <>
      <Icon icon={IconC} size="sm" />
      <span className="lm-callout-title">{title ?? meta.title}</span>
      {fold ? <ChevronRight className={`lm-callout-chev${open ? ' is-open' : ''}`} size={16} aria-hidden /> : null}
    </>
  );
  return (
    <aside className={`lm-callout tone-${meta.tone}`} data-callout={type}>
      {fold ? (
        <button type="button" className="lm-callout-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          {head}
        </button>
      ) : (
        <div className="lm-callout-head">{head}</div>
      )}
      {open && body.trim() ? <div className="lm-callout-body">{render(body)}</div> : null}
    </aside>
  );
}

export const NoteMarkdown = memo(function NoteMarkdown({
  source,
  resolve,
  onOpenNote,
  density = 'default',
  headingLevelStart = 1,
  sources,
  isStreaming,
  className,
  extraPlugins,
  onToggleTask,
}: NoteMarkdownProps) {
  const obsidian = useObsidianPlugins(resolve, onOpenNote);
  const plugins = useMemo(() => [...(extraPlugins ?? []), ...obsidian], [extraPlugins, obsidian]);
  const blocks = useMemo(() => splitBlocks(source), [source]);
  const tasks = !!onToggleTask;
  const renderMd = (text: string, key?: string | number, line?: number) => {
    const md = (
    <Markdown
      key={key}
      plugins={tasks ? LINE_PLUGINS : undefined}
      density={density}
      headingLevelStart={headingLevelStart}
      inlinePlugins={plugins}
      components={{link: LinkRenderer}}
      contentWidth="100%"
      autolink="gfm"
      sources={sources}
      citationStyle="number"
      isStreaming={isStreaming}
    >
      {text}
    </Markdown>
    );
    // the block's first line in `source`, read back by taskLineOf
    return tasks && line != null ? (
      <div key={key} data-line-offset={line} className="lm-prose-block">
        {md}
      </div>
    ) : (
      md
    );
  };
  // Astryx draws task checkboxes read-only; clicks (and Space on a focused
  // one) are caught here and turned into a source edit by the caller
  const onClick = (e: MouseEvent) => {
    const line = tasks ? taskLineOf(e.target) : null;
    if (line == null) return;
    e.preventDefault();
    onToggleTask?.(line);
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== ' ' || e.nativeEvent.isComposing) return;
    const line = tasks ? taskLineOf(e.target) : null;
    if (line == null) return;
    e.preventDefault();
    onToggleTask?.(line);
  };
  return (
    <div
      className={`lm-prose${tasks ? ' has-tasks' : ''}${className ? ` ${className}` : ''}`}
      onClickCapture={tasks ? onClick : undefined}
      onKeyDownCapture={tasks ? onKey : undefined}
    >
      {blocks.map((b, i) =>
        b.kind === 'md' ? (
          renderMd(b.text, i, b.line)
        ) : (
          <Callout key={i} type={b.type} title={b.title} fold={b.fold} body={b.body} render={(s) => renderMd(s, undefined, b.line)} />
        ),
      )}
    </div>
  );
});

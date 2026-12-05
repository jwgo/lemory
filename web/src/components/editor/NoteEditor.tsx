/**
 * CodeMirror 6 Markdown editor: soft wrap, Obsidian-style `[[` link completion
 * (chosung-aware via /api/suggest), list continuation, ⌘/Ctrl+S, Esc.
 * CodeMirror handles Hangul composition natively; our keymaps never act
 * during composition because CM6 suspends key handling while composing.
 */
import {autocompletion, closeBrackets, closeBracketsKeymap, completionKeymap, type CompletionContext, type CompletionResult} from '@codemirror/autocomplete';
import {defaultKeymap, history, historyKeymap, indentWithTab} from '@codemirror/commands';
import {deleteMarkupBackward, insertNewlineContinueMarkup} from '@codemirror/lang-markdown';
import {HighlightStyle, LanguageSupport, syntaxHighlighting} from '@codemirror/language';
import {frontmatterFold, lemoryMarkdown, taskCheckboxes} from './livePreview';
import {EditorState} from '@codemirror/state';
import {drawSelection, EditorView, keymap, placeholder as cmPlaceholder} from '@codemirror/view';
import {tags as t} from '@lezer/highlight';
import {useQueryClient, type QueryClient} from '@tanstack/react-query';
import {useEffect, useRef} from 'react';
import {suggestNotes} from '../../api/suggest';
import {dirname} from '../../lib/obsidian';

const highlight = HighlightStyle.define([
  {tag: t.heading1, class: 'lm-cm-h lm-cm-h1'},
  {tag: t.heading2, class: 'lm-cm-h lm-cm-h2'},
  {tag: [t.heading3, t.heading4, t.heading5, t.heading6], class: 'lm-cm-h'},
  {tag: t.strong, class: 'lm-cm-strong'},
  {tag: t.emphasis, class: 'lm-cm-em'},
  {tag: t.strikethrough, class: 'lm-cm-strike'},
  {tag: [t.link, t.url], class: 'lm-cm-link'},
  {tag: t.monospace, class: 'lm-cm-code'},
  {tag: t.quote, class: 'lm-cm-quote'},
  {tag: [t.processingInstruction, t.contentSeparator], class: 'lm-cm-meta'},
  {tag: t.meta, class: 'lm-cm-meta lm-cm-fm'},
  {tag: t.atom, class: 'lm-cm-meta'},
  {tag: t.list, class: 'lm-cm-list'},
]);

function wikiCompletion(qc: QueryClient) {
  return async (ctx: CompletionContext): Promise<CompletionResult | null> => {
    const m = ctx.matchBefore(/\[\[[^\]\n|#[]*$/);
    if (!m) return null;
    const q = m.text.slice(2);
    const ctl = new AbortController();
    ctx.addEventListener('abort', () => ctl.abort());
    let items;
    try {
      items = await suggestNotes(qc, q, 12, ctl.signal);
    } catch {
      return null;
    }
    const after = ctx.state.sliceDoc(ctx.pos, ctx.pos + 2);
    return {
      from: m.from + 2,
      filter: false,
      options: items.map((it) => ({
        label: it.title,
        detail: it.match === 'chosung' ? '초성' : dirname(it.path) || undefined,
        apply: (view: EditorView, _c: unknown, from: number, to: number) => {
          const closed = after === ']]';
          const insert = closed ? it.title : `${it.title}]]`;
          view.dispatch({changes: {from, to, insert}, selection: {anchor: from + insert.length + (closed ? 2 : 0)}});
        },
      })),
    };
  };
}

export interface NoteEditorProps {
  value: string;
  /** Bump to make the editor adopt `value` (buffer replaced from disk). */
  revision: number;
  onChange: (text: string) => void;
  onSave?: () => void;
  onEscape?: () => void;
  placeholder?: string;
  autoFocus?: boolean;
  label?: string;
  className?: string;
  /** 'fold' hides YAML frontmatter behind a chip row until the caret enters it. */
  frontmatter?: 'fold' | 'plain';
}

export function NoteEditor({value, revision, onChange, onSave, onEscape, placeholder, autoFocus, label = '노트 편집', className, frontmatter = 'plain'}: NoteEditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const qc = useQueryClient();
  const cb = useRef({onChange, onSave, onEscape});
  cb.current = {onChange, onSave, onEscape};

  useEffect(() => {
    if (!host.current) return;
    const v = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: value,
        extensions: [
          history(),
          drawSelection(),
          closeBrackets(),
          EditorView.lineWrapping,
          // markdownLanguage alone (not markdown()) keeps lang-html/css/js out of the bundle
          new LanguageSupport(lemoryMarkdown),
          taskCheckboxes,
          ...(frontmatter === 'fold' ? [frontmatterFold] : []),
          syntaxHighlighting(highlight),
          autocompletion({override: [wikiCompletion(qc)], icons: false, activateOnTyping: true}),
          cmPlaceholder(placeholder ?? '여기에 적어 보세요. [[ 를 치면 다른 노트를 연결할 수 있어요.'),
          EditorView.contentAttributes.of({'aria-label': label, lang: 'ko', spellcheck: 'false', autocapitalize: 'off'}),
          keymap.of([
            {key: 'Mod-s', preventDefault: true, run: () => (cb.current.onSave?.(), true)},
            {key: 'Escape', run: () => (cb.current.onEscape ? (cb.current.onEscape(), true) : false)},
            ...completionKeymap,
            {key: 'Enter', run: insertNewlineContinueMarkup},
            {key: 'Backspace', run: deleteMarkupBackward},
            ...closeBracketsKeymap,
            ...historyKeymap,
            indentWithTab,
            ...defaultKeymap,
          ]),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) cb.current.onChange(u.state.doc.toString());
          }),
        ],
      }),
    });
    view.current = v;
    if (autoFocus) v.focus();
    return () => {
      v.destroy();
      view.current = null;
    };
    // the editor is created once; value changes flow in through `revision`
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const v = view.current;
    if (!v) return;
    const cur = v.state.doc.toString();
    if (cur === value) return;
    // keep the caret inside the same text when the buffer grew around it (e.g. a template merged in)
    const at = cur ? value.indexOf(cur) : -1;
    const head = at >= 0 ? at + v.state.selection.main.head : Math.min(v.state.selection.main.head, value.length);
    v.dispatch({changes: {from: 0, to: cur.length, insert: value}, selection: {anchor: head}});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [revision]);

  return <div ref={host} className={`lm-editor ${className ?? ''}`} />;
}

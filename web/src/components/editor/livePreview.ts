/**
 * Quiet live-preview touches for the CodeMirror Markdown editor:
 * - YAML frontmatter is parsed as frontmatter (never as a setext heading) and
 *   styled as muted metadata, or folded behind a small 속성 chip row that opens
 *   when the cursor enters it.
 * - `- [ ]` / `- [x]` task markers render as real checkboxes (click toggles).
 */
import {Language, syntaxTree} from '@codemirror/language';
import {markdownLanguage} from '@codemirror/lang-markdown';
import {RangeSetBuilder, StateEffect, StateField, type EditorState, type Extension} from '@codemirror/state';
import {Decoration, EditorView, ViewPlugin, WidgetType, type DecorationSet, type ViewUpdate} from '@codemirror/view';
import type {MarkdownConfig, MarkdownParser} from '@lezer/markdown';
import {tags as t} from '@lezer/highlight';

const FENCE = /^(---|\.\.\.)[ \t]*$/;
const YAMLISH = /^(\s*$|\s+\S|-\s|#|[^\s:][^:]*:(\s|$))/;

/** Frontmatter block: `---` on the very first line up to the closing `---`. */
export const FrontmatterSyntax: MarkdownConfig = {
  defineNodes: [
    {name: 'Frontmatter', block: true, style: t.meta},
    {name: 'FrontmatterMark', style: t.processingInstruction},
  ],
  parseBlock: [
    {
      name: 'Frontmatter',
      before: 'HorizontalRule',
      parse(cx, line) {
        if (cx.lineStart !== 0 || !/^---[ \t]*$/.test(line.text)) return false;
        const start = 0;
        const marks = [cx.elt('FrontmatterMark', 0, 3)];
        let end = line.text.length;
        while (cx.nextLine()) {
          if (FENCE.test(line.text)) {
            marks.push(cx.elt('FrontmatterMark', cx.lineStart, cx.lineStart + 3));
            end = cx.lineStart + line.text.length;
            cx.nextLine();
            cx.addElement(cx.elt('Frontmatter', start, end, marks));
            return true;
          }
          // not YAML any more (unterminated block while typing): stop before this line
          if (!YAMLISH.test(line.text)) break;
          end = cx.lineStart + line.text.length;
        }
        cx.addElement(cx.elt('Frontmatter', start, end, marks));
        return true;
      },
    },
  ],
};

/** markdownLanguage + frontmatter, keeping its language data (so list continuation still recognises it). */
export const lemoryMarkdown = new Language(
  markdownLanguage.data,
  (markdownLanguage.parser as MarkdownParser).configure([FrontmatterSyntax]),
  [],
  'markdown',
);

// ------------------------------------------------------------ frontmatter fold

/** End offset of a closed frontmatter block at the top of the document, or -1. */
export function frontmatterEnd(text: string): number {
  const m = /^---[ \t]*\r?\n([\s\S]*?\r?\n)?(---|\.\.\.)[ \t]*(?=\r?\n|$)/.exec(text);
  return m ? m[0].length : -1;
}

/** `key: value` pairs from simple frontmatter, for the folded chip row. */
export function frontmatterChips(block: string): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  for (const line of block.split(/\r?\n/).slice(1, -1)) {
    const m = /^([^\s:#][^:]*):\s*(.*)$/.exec(line);
    if (m) out.push([m[1].trim(), m[2].replace(/^\[(.*)\]$/, '$1').replace(/^["']|["']$/g, '').trim()]);
    else if (/^\s*-\s+/.test(line) && out.length) {
      const last = out[out.length - 1];
      last[1] = [last[1], line.replace(/^\s*-\s+/, '').trim()].filter(Boolean).join(', ');
    }
  }
  return out;
}

class FrontmatterChips extends WidgetType {
  readonly chips: Array<[string, string]>;
  readonly end: number;
  constructor(chips: Array<[string, string]>, end: number) {
    super();
    this.chips = chips;
    this.end = end;
  }
  override eq(o: FrontmatterChips) {
    return o.end === this.end && JSON.stringify(o.chips) === JSON.stringify(this.chips);
  }
  toDOM(view: EditorView) {
    const row = document.createElement('div');
    row.className = 'lm-cm-fmrow';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'lm-cm-fmtoggle';
    btn.textContent = '속성';
    btn.title = '속성 펼쳐서 고치기';
    btn.setAttribute('aria-label', '속성 펼쳐서 고치기');
    row.appendChild(btn);
    for (const [k, v] of this.chips.slice(0, 6)) {
      const chip = document.createElement('span');
      chip.className = 'lm-cm-fmchip';
      const key = document.createElement('span');
      key.className = 'lm-cm-fmkey';
      key.textContent = k;
      chip.append(key, document.createTextNode(v || '—'));
      row.appendChild(chip);
    }
    const open = (e: Event) => {
      e.preventDefault();
      // put the caret inside the block: the fold opens while the cursor is there
      view.dispatch({selection: {anchor: Math.max(0, this.end - 3)}, effects: openFrontmatter.of(null), scrollIntoView: true});
      view.focus();
    };
    row.addEventListener('mousedown', open);
    btn.addEventListener('click', open);
    return row;
  }
  override ignoreEvent() {
    return true;
  }
}

const openFrontmatter = StateEffect.define<null>();

interface FoldState {
  open: boolean;
  deco: DecorationSet;
}

function foldDecorations(state: EditorState, open: boolean): DecorationSet {
  if (open) return Decoration.none;
  const text = state.doc.sliceString(0, Math.min(state.doc.length, 8_000));
  const end = frontmatterEnd(text);
  if (end < 0) return Decoration.none;
  const chips = frontmatterChips(text.slice(0, end));
  return Decoration.set([Decoration.replace({widget: new FrontmatterChips(chips, end), block: true}).range(0, end)]);
}

/**
 * Folds frontmatter into a chip row. It opens when the user moves the caret
 * into it (click on the chips, arrows, Ctrl+Home) and folds again when the
 * caret leaves; programmatic selections (load, merge) keep it folded.
 */
export const frontmatterFold: Extension = StateField.define<FoldState>({
  create: (state) => ({open: false, deco: foldDecorations(state, false)}),
  update(v, tr) {
    let open = v.open;
    const end = frontmatterEnd(tr.state.doc.sliceString(0, Math.min(tr.state.doc.length, 8_000)));
    if (tr.effects.some((e) => e.is(openFrontmatter))) open = true;
    else if (tr.selection && (tr.isUserEvent('select') || tr.isUserEvent('input') || tr.isUserEvent('delete'))) {
      open = end >= 0 && tr.state.selection.main.from <= end;
    }
    if (open === v.open && !tr.docChanged) return v;
    return {open, deco: foldDecorations(tr.state, open)};
  },
  provide: (f) => EditorView.decorations.from(f, (v) => v.deco),
});

// ------------------------------------------------------------ task checkboxes

class TaskBox extends WidgetType {
  readonly checked: boolean;
  readonly pos: number;
  constructor(checked: boolean, pos: number) {
    super();
    this.checked = checked;
    this.pos = pos;
  }
  override eq(o: TaskBox) {
    return o.checked === this.checked && o.pos === this.pos;
  }
  toDOM(view: EditorView) {
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.className = 'lm-cm-task';
    box.checked = this.checked;
    box.setAttribute('aria-label', this.checked ? '할 일 완료 취소' : '할 일 완료');
    box.addEventListener('mousedown', (e) => {
      e.preventDefault(); // keep the caret where it is
      const at = this.pos + 1;
      const cur = view.state.sliceDoc(at, at + 1);
      view.dispatch({changes: {from: at, to: at + 1, insert: cur === ' ' ? 'x' : ' '}, userEvent: 'input.toggle'});
    });
    box.addEventListener('click', (e) => e.preventDefault());
    return box;
  }
  override ignoreEvent() {
    return true;
  }
}

function taskDecorations(view: EditorView): DecorationSet {
  const b = new RangeSetBuilder<Decoration>();
  const sel = view.state.selection.main;
  for (const {from, to} of view.visibleRanges) {
    syntaxTree(view.state).iterate({
      from,
      to,
      enter: (n) => {
        if (n.name !== 'TaskMarker') return;
        // the box stands in for the list bullet too (`- [ ]` → ☐)
        const mark = n.node.parent?.parent?.firstChild;
        const from = mark?.name === 'ListMark' && mark.to <= n.from ? mark.from : n.from;
        // show the raw marker while the caret sits on it, so it stays editable
        if (sel.from <= n.to && sel.to >= from) return;
        const checked = /x/i.test(view.state.sliceDoc(n.from + 1, n.from + 2));
        b.add(from, n.to, Decoration.replace({widget: new TaskBox(checked, n.from)}));
      },
    });
  }
  return b.finish();
}

export const taskCheckboxes: Extension = ViewPlugin.fromClass(
  class {
    decorations: DecorationSet;
    constructor(view: EditorView) {
      this.decorations = taskDecorations(view);
    }
    update(u: ViewUpdate) {
      if (u.docChanged || u.viewportChanged || u.selectionSet || syntaxTree(u.startState) !== syntaxTree(u.state)) {
        this.decorations = taskDecorations(u.view);
      }
    }
  },
  {decorations: (v) => v.decorations},
);

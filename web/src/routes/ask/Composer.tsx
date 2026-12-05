/** The one calm input, its scope chips and the folding 범위·방식 panel. */
import {Button} from '@astryxdesign/core/Button';
import type {ISODateString} from '@astryxdesign/core/Calendar';
import {DateInput} from '@astryxdesign/core/DateInput';
import {Icon} from '@astryxdesign/core/Icon';
import {IconButton} from '@astryxdesign/core/IconButton';
import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {Selector} from '@astryxdesign/core/Selector';
import {TextArea} from '@astryxdesign/core/TextArea';
import {ArrowUp, Loader2, Mic, SlidersHorizontal, Square, X} from 'lucide-react';
import {useLayoutEffect, useRef, type KeyboardEvent, type RefObject} from 'react';
import {MEMORY_TYPES, type SearchScope, type TagCount} from '../../api/types';
import {MOD} from '../../lib/ime';
import {TYPE_LABEL, scopeChips, scopeCount, type ScopeKey} from './logic';
import type {RecState} from './voice';

/** DateInput only takes a full day; a `2026-11` range from the URL shows as a chip only. */
const isoDay = (v: string | undefined) => (v && /^\d{4}-\d{2}-\d{2}$/.test(v) ? (v as ISODateString) : undefined);

export type InstantMode = 'fast' | 'hybrid' | 'vector' | 'bm25';
const K_CHOICES = ['4', '8', '16'] as const;

export interface ComposerProps {
  value: string;
  onChange: (v: string) => void;
  onKeyDown: (e: KeyboardEvent<HTMLDivElement>) => void;
  onSubmit: () => void;
  onStop: () => void;
  streaming: boolean;
  inputRef: RefObject<HTMLTextAreaElement | null>;
  placeholder: string;
  scope: SearchScope;
  onScope: (patch: Partial<Record<ScopeKey, string | null>>) => void;
  panelOpen: boolean;
  onPanel: (open: boolean) => void;
  folders: string[];
  tags: TagCount[];
  k: number;
  onK: (k: number) => void;
  mode: InstantMode;
  onMode: (m: InstantMode) => void;
  mic: {state: RecState; start: () => void; stop: () => void} | null;
  /** id of the highlighted instant result (aria-activedescendant) */
  activeId: string | null;
  listId: string;
  hasList: boolean;
}

export function Composer(p: ComposerProps) {
  const chips = scopeChips(p.scope);
  const count = scopeCount(p.scope);

  // grow with the text, up to ~8 lines
  useLayoutEffect(() => {
    const el = p.inputRef.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 220)}px`;
  }, [p.value, p.inputRef]);

  // aria wiring for the instant list lives on the real textarea
  useLayoutEffect(() => {
    const el = p.inputRef.current;
    if (!el) return;
    if (p.hasList) {
      el.setAttribute('aria-controls', p.listId);
      el.setAttribute('aria-autocomplete', 'list');
    } else {
      el.removeAttribute('aria-controls');
      el.removeAttribute('aria-autocomplete');
    }
    if (p.activeId) el.setAttribute('aria-activedescendant', p.activeId);
    else el.removeAttribute('aria-activedescendant');
  }, [p.activeId, p.hasList, p.listId, p.inputRef]);

  return (
    <div className="lm-ask-composer">
      <div className="lm-ask-inputrow" onKeyDown={p.onKeyDown}>
        <TextArea
          ref={p.inputRef}
          label="무엇이 궁금한가요"
          isLabelHidden
          value={p.value}
          onChange={(v) => p.onChange(v)}
          placeholder={p.placeholder}
          rows={1}
          hasAutoFocus
          hasSpellCheck={false}
          enterKeyHint="send"
          autoComplete="off"
          width="100%"
          containerClassName="lm-ask-field"
          controlClassName="lm-ask-control"
        />
        <div className="lm-ask-inputbtns">
          {p.mic ? <MicButton mic={p.mic} /> : null}
          {p.streaming ? (
            <IconButton label="답변 멈추기" tooltip="멈추기 (Esc)" icon={<Icon icon={Square} />} onClick={p.onStop} />
          ) : (
            <IconButton label="묻기" tooltip="묻기 (Enter)" icon={<Icon icon={ArrowUp} />} variant="primary" isDisabled={!p.value.trim()} onClick={p.onSubmit} />
          )}
        </div>
      </div>

      <div className="lm-ask-scopebar">
        <button
          type="button"
          className={`lm-chip lm-ask-scopebtn${p.panelOpen || count ? ' is-on' : ''}`}
          aria-expanded={p.panelOpen}
          aria-controls="lm-ask-scope-panel"
          onClick={() => p.onPanel(!p.panelOpen)}
        >
          <SlidersHorizontal size={14} aria-hidden />
          범위{count ? ` ${count}` : ''}
        </button>
        {chips.map((c) => (
          <span key={c.key} className="lm-ask-scopechip">
            <span>{c.label}</span>
            <button type="button" aria-label={`${c.label} 조건 지우기`} onClick={() => p.onScope({[c.key]: null})}>
              <X size={12} aria-hidden />
            </button>
          </span>
        ))}
        <span className="lm-ask-hint lm-small lm-muted">
          Enter 묻기 · Shift+Enter 줄바꿈 · {MOD}+K 이동
        </span>
      </div>

      {p.panelOpen ? (
        <div id="lm-ask-scope-panel" className="lm-ask-panel" role="group" aria-label="범위와 검색 방식">
          <Selector
            label="폴더"
            size="sm"
            hasSearch
            searchPlaceholder="폴더 찾기"
            hasClear
            value={p.scope.folder ?? null}
            onChange={(v) => p.onScope({folder: v})}
            options={p.folders}
            placeholder="전체"
            emptyText="폴더가 없어요"
            emptySearchText="맞는 폴더가 없어요"
          />
          <Selector
            label="태그"
            size="sm"
            hasSearch
            searchPlaceholder="태그 찾기"
            hasClear
            value={p.scope.tag ?? null}
            onChange={(v) => p.onScope({tag: v})}
            options={p.tags.map((t) => ({value: t.tag, label: `#${t.tag}`, description: `노트 ${t.count}개`, layout: 'inline' as const}))}
            placeholder="전체"
            emptyText="태그가 없어요"
            emptySearchText="맞는 태그가 없어요"
          />
          <Selector
            label="종류"
            size="sm"
            hasClear
            value={p.scope.type ?? null}
            onChange={(v) => p.onScope({type: v})}
            options={MEMORY_TYPES.map((t) => ({value: t, label: TYPE_LABEL[t] ?? t}))}
            placeholder="전체"
          />
          <DateInput label="이후" size="sm" hasClear format="system_date" value={isoDay(p.scope.after)} onChange={(v) => p.onScope({after: v ?? null})} placeholder="날짜" />
          <DateInput label="이전" size="sm" hasClear format="system_date" value={isoDay(p.scope.before)} onChange={(v) => p.onScope({before: v ?? null})} placeholder="날짜" />
          <div className="lm-ask-panel-row">
            <span className="lm-small lm-muted">근거 수</span>
            <SegmentedControl label="근거 수" size="sm" value={String(p.k)} onChange={(v) => p.onK(Number(v))}>
              {K_CHOICES.map((k) => (
                <SegmentedControlItem key={k} value={k} label={k} />
              ))}
            </SegmentedControl>
          </div>
          <div className="lm-ask-panel-row">
            <span className="lm-small lm-muted">입력 중 찾기</span>
            <SegmentedControl label="입력 중 찾기 방식" size="sm" value={p.mode} onChange={(v) => p.onMode(v as InstantMode)}>
              <SegmentedControlItem value="fast" label="빠르게" />
              <SegmentedControlItem value="hybrid" label="하이브리드" />
              <SegmentedControlItem value="vector" label="의미" />
              <SegmentedControlItem value="bm25" label="키워드" />
            </SegmentedControl>
          </div>
          <div className="lm-ask-panel-foot">
            <span className="lm-small lm-muted">
              질문에 <code>tag:법</code> <code>folder:회의</code> <code>after:2026-01</code>처럼 써도 돼요.
            </span>
            {count ? <Button label="범위 모두 지우기" size="sm" variant="ghost" onClick={() => p.onScope({folder: null, tag: null, type: null, after: null, before: null})} /> : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}

/** Push-to-talk: hold to speak (release stops), or tap once to start and again to stop. */
function MicButton({mic}: {mic: {state: RecState; start: () => void; stop: () => void}}) {
  const pressAt = useRef(0);
  const fromPointer = useRef(false);
  const busy = mic.state === 'transcribing';
  const recording = mic.state === 'recording';
  return (
    <span
      className="lm-ask-mic"
      onPointerDown={(e) => {
        if (e.button !== 0 || busy) return;
        fromPointer.current = true;
        // releases outside the button still end a push-to-talk take
        e.currentTarget.setPointerCapture?.(e.pointerId);
        if (recording) {
          pressAt.current = 0;
          mic.stop();
        } else {
          pressAt.current = performance.now();
          mic.start();
        }
      }}
      onPointerUp={() => {
        // a long press is push-to-talk: releasing ends the take; a tap keeps listening
        if (pressAt.current && performance.now() - pressAt.current > 450) mic.stop();
        pressAt.current = 0;
        // the click (if any) follows in this task; forget the pointer after it
        window.setTimeout(() => (fromPointer.current = false), 0);
      }}
      onPointerCancel={() => {
        pressAt.current = 0;
        fromPointer.current = false;
      }}
      onClickCapture={(e) => {
        // pointer presses were handled above; only keyboard activation reaches onClick
        if (fromPointer.current) {
          fromPointer.current = false;
          e.stopPropagation();
        }
      }}
    >
      <IconButton
        label={recording ? '받아쓰기 멈추기' : busy ? '글로 옮기는 중' : '말로 묻기'}
        tooltip={recording ? '놓거나 다시 누르면 글로 옮겨요' : '누른 채 말하거나, 한 번 눌러 시작하세요'}
        icon={<Icon icon={busy ? Loader2 : recording ? Square : Mic} />}
        variant={recording ? 'destructive' : 'ghost'}
        isLoading={busy}
        onClick={() => (recording ? mic.stop() : mic.start())}
      />
    </span>
  );
}

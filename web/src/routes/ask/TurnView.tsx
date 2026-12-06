/** One exchange of the conversation: the question, the streamed answer, its 근거 and actions. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Collapsible} from '@astryxdesign/core/Collapsible';
import {HoverCard} from '@astryxdesign/core/HoverCard';
import {Icon} from '@astryxdesign/core/Icon';
import type {MarkdownInlinePlugin} from '@astryxdesign/core/Markdown';
import {Spinner} from '@astryxdesign/core/Spinner';
import {AlertCircle, BookmarkPlus, Brain, Copy, FilePlus2, RotateCcw, Settings, Square, Volume2} from 'lucide-react';
import {memo, useMemo, type ReactNode} from 'react';
import type {AskSource} from '../../api/types';
import {href} from '../../app/router';
import {Highlighted, NeedsServerUpdate, SignalBadges} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {CITE_PATTERN, citeNumbers, cleanHeading, relScore, scopeChips, visibleSources, type Turn} from './logic';

export interface TurnActions {
  onOpenSource: (s: AskSource) => void;
  onOpenNote: (path: string, heading: string | null) => void;
  onRetry: (t: Turn) => void;
  onCopy: (t: Turn) => void;
  onSaveNote: (t: Turn) => void;
  onSaveFragment: (t: Turn) => void;
  onSpeak?: (t: Turn) => void;
  resolve: (target: string) => string | null;
}

export interface TurnUi {
  speaking: boolean;
  speakLoading: boolean;
  savingNote: boolean;
  savingFragment: boolean;
  llmHint: string | null;
}

function citationPlugin(sources: AskSource[], onOpen: (s: AskSource) => void): MarkdownInlinePlugin {
  const byN = new Map(sources.map((s) => [s.n, s]));
  return {
    pattern: new RegExp(CITE_PATTERN.source, 'g'),
    render: (m, key) => {
      const hits = citeNumbers(m[1])
        .map((n) => byN.get(n))
        .filter((s): s is AskSource => Boolean(s));
      if (!hits.length) return <span key={key}>{m[0]}</span>;
      return (
        <span key={key} className="lm-ask-cites">
          {hits.map((s) => (
            <CiteChip key={s.n} source={s} onOpen={onOpen} />
          ))}
        </span>
      );
    },
  };
}

function CiteChip({source, onOpen}: {source: AskSource; onOpen: (s: AskSource) => void}) {
  const heading = cleanHeading(source.title, source.heading);
  return (
    <HoverCard
      placement="above"
      delay={200}
      hasHoverIndication={false}
      label={`근거 ${source.n}`}
      content={
        <div className="lm-ask-cite-card">
          <div className="lm-ask-cite-card-title">
            <span className="lm-ask-n">{source.n}</span>
            <span>{source.title}</span>
          </div>
          {heading ? <div className="lm-small lm-muted">{heading}</div> : null}
          {source.snippet ? <Highlighted className="lm-ask-cite-card-snip" text={source.snippet} /> : null}
          <div className="lm-small lm-muted">눌러서 노트를 옆에 열어요</div>
        </div>
      }
    >
      <button type="button" className="lm-ask-cite" aria-label={`근거 ${source.n}: ${source.title}`} onClick={() => onOpen(source)}>
        {source.n}
      </button>
    </HoverCard>
  );
}

function SourceRows({sources, cited, onOpen, showCited}: {sources: AskSource[]; cited: number[]; onOpen: (s: AskSource) => void; showCited: boolean}) {
  const scores = sources.map((s) => s.score);
  return (
    <ol className="lm-rows lm-ask-sources">
      {visibleSources(sources, cited).map((s) => {
        const heading = cleanHeading(s.title, s.heading);
        const isCited = cited.includes(s.n);
        return (
          <li key={`${s.n}-${s.path}`}>
            <button type="button" className="lm-row lm-ask-source" onClick={() => onOpen(s)}>
              <span className="lm-ask-source-top">
                <span className={`lm-ask-n${isCited ? ' is-cited' : ''}`}>{s.n}</span>
                <span className="lm-row-title">{s.title}</span>
                {heading ? <span className="lm-ask-heading">› {heading}</span> : null}
              </span>
              {s.snippet ? <Highlighted className="lm-row-sub" text={s.snippet} /> : null}
              <span className="lm-row-meta">
                {showCited && isCited ? <Badge variant="neutral" label="인용됨" /> : null}
                <SignalBadges signals={s.signals} />
                <span className="lm-ask-score" title={`점수 ${s.score.toFixed(4)}`} aria-label={`상대 점수 ${Math.round(relScore(s.score, scores) * 100)}`}>
                  <i style={{width: `${Math.max(6, relScore(s.score, scores) * 100)}%`}} />
                </span>
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}

export const TurnView = memo(function TurnView({turn, actions, isLast, ...ui}: {turn: Turn; actions: TurnActions; isLast: boolean} & TurnUi) {
  const plugins = useMemo(() => [citationPlugin(turn.sources, actions.onOpenSource)], [turn.sources, actions.onOpenSource]);
  const chips = scopeChips(turn.scope);
  const live = turn.status === 'searching' || turn.status === 'streaming';
  const hasAnswer = Boolean(turn.answer.trim());
  const citedCount = turn.cited.length;

  let body: ReactNode = null;
  if (turn.status === 'searching') {
    body = (
      <div className="lm-ask-wait" role="status">
        <Spinner size="sm" aria-label="찾는 중" />
        <span>볼트에서 찾는 중…</span>
      </div>
    );
  } else if (turn.status === 'no_llm') {
    body = turn.sources.length ? (
      <>
        <div className="lm-ask-nollm">
          <p>
            <strong>답변 모델이 없어 관련 노트만 보여드려요.</strong>{' '}
            {ui.llmHint ?? '설정에서 답변 모델을 연결하면 출처를 단 답변을 받을 수 있어요.'}
          </p>
          <a className="lm-ask-inline-link" href={href('settings', '', {section: 'model'})}>
            <Icon icon={Settings} size="xsm" /> 설정에서 연결하기
          </a>
        </div>
        <SourceRows sources={turn.sources} cited={[]} onOpen={actions.onOpenSource} showCited={false} />
      </>
    ) : (
      <div className="lm-ask-nollm">
        <p>
          <strong>관련 노트를 찾지 못했어요.</strong> 다른 말로 물어보거나 범위를 넓혀 보세요.
        </p>
      </div>
    );
  } else {
    body = (
      <>
        {hasAnswer ? (
          <NoteMarkdown
            source={turn.answer}
            isStreaming={live}
            extraPlugins={plugins}
            resolve={actions.resolve}
            onOpenNote={actions.onOpenNote}
            headingLevelStart={3}
            className="lm-ask-answer"
          />
        ) : live ? (
          <div className="lm-ask-wait" role="status">
            <Spinner size="sm" aria-label="답변 쓰는 중" />
            <span>근거 {turn.sources.length}개를 읽고 답을 쓰는 중…</span>
          </div>
        ) : turn.status === 'done' ? (
          <p className="lm-muted">답변 모델이 빈 답을 돌려줬어요. 아래 근거를 직접 살펴보거나 다시 물어보세요.</p>
        ) : null}
        {turn.status === 'error' && turn.errorKind === 'unavailable' ? (
          <NeedsServerUpdate feature="묻기" compact />
        ) : turn.status === 'error' ? (
          <div className="lm-ask-error" role="alert">
            <Icon icon={AlertCircle} size="sm" />
            <span>{turn.error || '답변하지 못했어요'}</span>
            <Button label="다시 시도" size="sm" icon={<Icon icon={RotateCcw} />} onClick={() => actions.onRetry(turn)} />
          </div>
        ) : null}
        {turn.status === 'stopped' ? (
          <div className="lm-ask-stopped">
            <span>{hasAnswer ? '여기서 멈췄어요.' : '답변을 멈췄어요.'}</span>
            <Button label="다시 시도" size="sm" variant="ghost" icon={<Icon icon={RotateCcw} />} onClick={() => actions.onRetry(turn)} />
          </div>
        ) : null}
      </>
    );
  }

  const showActions = turn.status === 'done' && hasAnswer;
  const showSources = turn.sources.length > 0 && turn.status !== 'no_llm';

  return (
    <article className={`lm-ask-turn${isLast ? ' is-last' : ''}`} aria-label={`질문: ${turn.question}`} data-turn={turn.id}>
      <div className="lm-ask-q">
        <p className="lm-ask-q-text">{turn.question}</p>
        {chips.length ? (
          <div className="lm-ask-q-scope" aria-label="이 질문의 범위">
            {chips.map((c) => (
              <span key={c.key} className="lm-ask-q-chip">
                {c.label}
              </span>
            ))}
          </div>
        ) : null}
      </div>

      <div className="lm-ask-a" aria-live={live ? 'polite' : undefined} aria-busy={live}>
        {body}

        {turn.status === 'done' && (turn.model || turn.seconds) ? (
          <div className="lm-ask-meta lm-small lm-muted">
            {turn.model ? <span>{turn.model}</span> : null}
            {turn.seconds ? <span>{turn.seconds.toFixed(1)}초</span> : null}
            {citedCount ? <span>근거 {citedCount}개 인용</span> : null}
          </div>
        ) : null}

        {showActions ? (
          <div className="lm-ask-actions" role="group" aria-label="답변으로 할 일">
            <Button label="복사" size="sm" variant="ghost" icon={<Icon icon={Copy} />} onClick={() => actions.onCopy(turn)} />
            <Button label="노트로 저장" size="sm" variant="ghost" icon={<Icon icon={FilePlus2} />} isLoading={ui.savingNote} onClick={() => actions.onSaveNote(turn)} />
            <Button label="기억으로 저장" size="sm" variant="ghost" icon={<Icon icon={Brain} />} isLoading={ui.savingFragment} onClick={() => actions.onSaveFragment(turn)} />
            {actions.onSpeak ? (
              <Button
                label={ui.speaking ? '그만 읽기' : '읽어 주기'}
                size="sm"
                variant="ghost"
                icon={<Icon icon={ui.speaking ? Square : Volume2} />}
                isLoading={ui.speakLoading}
                onClick={() => actions.onSpeak?.(turn)}
              />
            ) : null}
          </div>
        ) : null}

        {showSources ? (
          <Collapsible
            className="lm-ask-evidence"
            defaultIsOpen={false}
            chevronPosition="start"
            trigger={
              <span className="lm-ask-evidence-trigger">
                <BookmarkPlus size={14} aria-hidden />
                근거 {turn.sources.length}개{citedCount ? ` · 인용 ${citedCount}개` : ''}
              </span>
            }
          >
            <SourceRows sources={turn.sources} cited={turn.cited} onOpen={actions.onOpenSource} showCited />
          </Collapsible>
        ) : null}
      </div>
    </article>
  );
});

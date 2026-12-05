/** 되새기기: spaced-recall cards, one at a time. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Card} from '@astryxdesign/core/Card';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Kbd} from '@astryxdesign/core/Kbd';
import {Link} from '@astryxdesign/core/Link';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Leaf, Sparkles} from 'lucide-react';
import {useEffect, useRef} from 'react';
import type {RecallCard} from '../../api/types';
import {noteHref} from '../../app/router';
import {ErrorState} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {intervalLabel} from '../../lib/dates';
import {isActivatable, useQueueKeys} from './data';
import {TYPE_LABEL, type ReviewTab, type Section} from './model';
import {GRADES, type RecallSession} from './session';

function kindLabel(c: RecallCard): string {
  if (c.kind === 'memory') return c.type ? `기억 · ${TYPE_LABEL[c.type] ?? c.type}` : '기억';
  return '노트';
}

export function RecallTab({
  section,
  session,
  totalDue,
  active,
  others,
  onGoTab,
  onRetry,
}: {
  section: Section<RecallCard[]>;
  session: RecallSession;
  totalDue: number | null;
  active: boolean;
  others: Array<{tab: ReviewTab; label: string; count: number}>;
  onGoTab: (t: ReviewTab) => void;
  onRetry: () => void;
}) {
  const cardRef = useRef<HTMLDivElement>(null);
  const {queue, index, revealed, feedback, busy} = session;
  const total = queue?.length ?? 0;
  const card = queue && index < total ? queue[index] : null;

  useQueueKeys(active && !!card, (e, letter) => {
    if (!card) return false;
    if (e.key === ' ' || e.key === 'Enter') {
      if (isActivatable(e.target)) return false;
      if (!revealed && !e.repeat) session.reveal();
      return true; // never let Space scroll the page away from the card
    }
    if (e.repeat) return false;
    if (revealed && !feedback && !busy && letter && /^[1-4]$/.test(letter) && !e.shiftKey) {
      void session.grade(GRADES[Number(letter) - 1].grade);
      return true;
    }
    return false;
  });

  // the next card takes focus so Space keeps working; the first one leaves focus
  // where it is (e.g. on the tab strip while arrowing between tabs)
  const lastPath = useRef<string | null>(card?.path ?? null);
  useEffect(() => {
    const path = card?.path ?? null;
    if (path && lastPath.current && path !== lastPath.current && active) cardRef.current?.focus({preventScroll: true});
    lastPath.current = path;
  }, [active, card]);

  if (!section.ok && !queue) return <ErrorState error={section.error} onRetry={onRetry} feature="되새기기" />;
  if (!queue) return null;

  if (total === 0) {
    const next = others.find((o) => o.count > 0);
    return (
      <div className="lm-review-empty">
        <EmptyState
          icon={<Icon icon={Leaf} size="lg" />}
          title="오늘 복습할 카드가 없어요"
          description="노트의 연결 패널에서 복습을 켜면 여기로 와요. 고정한 기억은 저절로 복습 카드가 돼요."
          actions={next ? <Button label={`${next.label} ${next.count}건 보기`} onClick={() => onGoTab(next.tab)} /> : undefined}
          headingLevel={2}
        />
      </div>
    );
  }

  if (!card) return <RecallSummary session={session} totalDue={totalDue} others={others} onGoTab={onGoTab} />;

  return (
    <div className="lm-review-recall">
      <div className="lm-review-progress">
        <span className="lm-review-progress-num" aria-live="polite">
          {index + 1} / {total}
        </span>
        <ProgressBar label="복습 진행" isLabelHidden value={index} max={total} variant="neutral" />
      </div>

      <div ref={cardRef} tabIndex={-1} role="group" className="lm-review-cardwrap" aria-label={`복습 카드 ${index + 1} / ${total}: ${card.title}`}>
        <Card padding={6} elevation="low" maxWidth={640} width="100%">
          <div className="lm-review-card" key={card.path}>
            <div className="lm-review-card-meta">
              <Badge label={kindLabel(card)} variant={card.kind === 'memory' ? 'purple' : 'neutral'} />
              {card.reps > 0 ? (
                <span className="lm-muted lm-small">
                  {card.reps}번째 복습 · 지난 간격 {intervalLabel(card.interval_days || 0)}
                </span>
              ) : (
                <span className="lm-muted lm-small">처음 만나는 카드</span>
              )}
            </div>
            <h2 className="lm-review-card-title">{card.title}</h2>

            {!revealed ? (
              <div className="lm-review-card-ask">
                <p className="lm-muted">무슨 내용이었는지 먼저 떠올려 보세요.</p>
                <Button label="답 보기" variant="primary" onClick={session.reveal}>
                  <span className="lm-review-btn">
                    답 보기 <Kbd keys="Space" />
                  </span>
                </Button>
              </div>
            ) : (
              <div className="lm-review-card-answer lm-review-fade">
                <div className="lm-review-snippet">
                  {card.snippet?.trim() ? (
                    <NoteMarkdown source={card.snippet} density="compact" headingLevelStart={3} />
                  ) : (
                    <p className="lm-muted">미리보기가 없어요. 노트를 열어 확인해 보세요.</p>
                  )}
                </div>
                <Link href={noteHref(card.path)} type="supporting">
                  노트 열기
                </Link>

                {feedback ? (
                  <p className="lm-review-feedback" role="status">
                    <Icon icon={Sparkles} size="sm" /> {feedback}
                  </p>
                ) : (
                  <div className="lm-review-grades" role="group" aria-label="얼마나 잘 떠올렸나요?">
                    {GRADES.map((g) => (
                      <Button
                        key={g.grade}
                        label={`${g.label} (${g.key})`}
                        variant={g.grade === 'good' ? 'primary' : 'secondary'}
                        isDisabled={busy}
                        onClick={() => void session.grade(g.grade)}
                      >
                        <span className="lm-review-btn">
                          {g.label} <Kbd keys={g.key} />
                        </span>
                      </Button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </Card>
      </div>
      <p className="lm-review-hint lm-muted lm-small">
        Space 답 보기 · 1 다시 · 2 어려움 · 3 알맞음 · 4 쉬움
      </p>
    </div>
  );
}

function RecallSummary({
  session,
  totalDue,
  others,
  onGoTab,
}: {
  session: RecallSession;
  totalDue: number | null;
  others: Array<{tab: ReviewTab; label: string; count: number}>;
  onGoTab: (t: ReviewTab) => void;
}) {
  const g = session.graded;
  const done = g.again + g.hard + g.good + g.easy;
  // due on the server minus what is still waiting in this session's queue
  const left = Math.max(0, (totalDue ?? 0) - Math.max(0, (session.queue?.length ?? 0) - session.index));
  const next = others.find((o) => o.count > 0);
  return (
    <div className="lm-review-summary lm-review-fade">
      <Card padding={6} maxWidth={560} width="100%">
        <div className="lm-review-summary-body">
          <h2 className="lm-review-card-title">오늘 {done}장을 되새겼어요</h2>
          <dl className="lm-review-tally">
            {GRADES.map((x) => (
              <div key={x.grade}>
                <dt>{x.label}</dt>
                <dd>{g[x.grade]}</dd>
              </div>
            ))}
          </dl>
          <p className="lm-muted">
            {left > 0 ? `아직 기다리는 카드가 ${left}장 더 있어요.` : '자주 틀린 카드는 곧 다시 찾아와요.'}
          </p>
          <div className="lm-review-summary-actions">
            {left > 0 ? (
              <Button label="이어서 하기" variant="primary" isLoading={session.restarting} onClick={() => void session.restart()} />
            ) : (
              <Button label="새로 확인하기" isLoading={session.restarting} onClick={() => void session.restart()} />
            )}
            {next ? <Button label={`${next.label} ${next.count}건 보기`} variant="ghost" onClick={() => onGoTab(next.tab)} /> : null}
          </div>
        </div>
      </Card>
    </div>
  );
}

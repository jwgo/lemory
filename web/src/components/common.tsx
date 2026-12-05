/** Small shared building blocks: highlights, states, headers, badges. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Heading} from '@astryxdesign/core/Heading';
import {Icon} from '@astryxdesign/core/Icon';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Text} from '@astryxdesign/core/Text';
import {useToast} from '@astryxdesign/core/Toast';
import {CloudOff, RefreshCw, ServerCog} from 'lucide-react';
import {useCallback, type ReactNode} from 'react';
import {ApiError} from '../api/client';
import type {Signals} from '../api/types';
import {absTime, relTime} from '../lib/dates';
import {splitHighlights} from '../lib/highlight';

export function Highlighted({text, className}: {text: string | null | undefined; className?: string}) {
  const segs = splitHighlights(text);
  return (
    <span className={className}>
      {segs.map((s, i) => (s.hit ? <mark key={i} className="lm-hit">{s.text}</mark> : <span key={i}>{s.text}</span>))}
    </span>
  );
}

export function RelTime({ts}: {ts: number | null | undefined}) {
  return (
    <time className="lm-time" dateTime={ts ? new Date(ts * 1000).toISOString() : undefined} title={absTime(ts)}>
      {relTime(ts)}
    </time>
  );
}

export function PageHeader({title, subtitle, actions, eyebrow}: {title: ReactNode; subtitle?: ReactNode; actions?: ReactNode; eyebrow?: ReactNode}) {
  return (
    <header className="lm-pagehead">
      <div className="lm-pagehead-text">
        {eyebrow ? <div className="lm-eyebrow">{eyebrow}</div> : null}
        <Heading level={1} textWrap="balance">
          {title}
        </Heading>
        {subtitle ? (
          <Text color="secondary" display="block">
            {subtitle}
          </Text>
        ) : null}
      </div>
      {actions ? <div className="lm-pagehead-actions">{actions}</div> : null}
    </header>
  );
}

/** Rows of skeleton lines while a list loads. */
export function LoadingRows({rows = 5, height = 44}: {rows?: number; height?: number}) {
  return (
    <div className="lm-skeleton-rows" aria-busy="true" aria-label="불러오는 중">
      {Array.from({length: rows}, (_, i) => (
        <Skeleton key={i} index={i} height={height} radius={2} />
      ))}
    </div>
  );
}

/** The designed state for a route this server does not have yet. */
export function NeedsServerUpdate({feature, compact}: {feature: string; compact?: boolean}) {
  return (
    <EmptyState
      icon={<Icon icon={ServerCog} size="lg" />}
      title="이 기능은 서버 업데이트가 필요합니다"
      description={`${feature} 기능은 Lemory 0.4 서버에서 쓸 수 있어요. 터미널에서 lemory를 최신 버전으로 업데이트한 뒤 다시 시작해 주세요.`}
      isCompact={compact}
      headingLevel={2}
    />
  );
}

/** Error with a retry button; routes-not-found become NeedsServerUpdate. */
export function ErrorState({error, onRetry, feature, compact}: {error: unknown; onRetry?: () => void; feature?: string; compact?: boolean}) {
  if (error instanceof ApiError && error.unavailable && feature) return <NeedsServerUpdate feature={feature} compact={compact} />;
  const offline = error instanceof ApiError && error.status === 0;
  return (
    <EmptyState
      icon={<Icon icon={offline ? CloudOff : RefreshCw} size="lg" />}
      title={offline ? '서버에 연결할 수 없습니다' : '불러오지 못했습니다'}
      description={offline ? 'lemory 서버가 실행 중인지 확인해 주세요.' : errorText(error)}
      actions={onRetry ? <Button label="다시 시도" onClick={onRetry} /> : undefined}
      isCompact={compact}
      headingLevel={2}
    />
  );
}

export function errorText(e: unknown): string {
  if (e instanceof Error) return e.message;
  return String(e ?? '알 수 없는 오류');
}

const SIGNAL_LABEL: Array<[keyof Signals, string, 'blue' | 'orange' | 'purple' | 'teal' | 'green']> = [
  ['vector', '의미', 'blue'],
  ['bm25', '키워드', 'orange'],
  ['graph', '링크', 'purple'],
  ['temporal', '시간', 'teal'],
  ['rerank', '재정렬', 'green'],
];

export function SignalBadges({signals}: {signals?: Signals | null}) {
  if (!signals) return null;
  const on = SIGNAL_LABEL.filter(([k]) => signals[k]);
  if (!on.length) return null;
  return (
    <span className="lm-signals" aria-label={`찾은 근거: ${on.map(([, l]) => l).join(', ')}`}>
      {on.map(([k, label, color]) => (
        <Badge key={k} variant={color} label={label} />
      ))}
    </span>
  );
}

/** Toast helpers with Korean defaults and an optional undo action. */
export function useNotify() {
  const show = useToast();
  const ok = useCallback(
    (body: ReactNode, undo?: {label?: string; run: () => void}) => {
      let dismiss: (() => void) | null = null;
      dismiss = show({
        body,
        type: 'info',
        // a toast with something to click (undo, or a link in the body) stays longer
        autoHideDuration: undo || typeof body !== 'string' ? 7000 : 4000,
        endContent: undo ? (
          <Button
            label={undo.label ?? '되돌리기'}
            size="sm"
            variant="ghost"
            onClick={() => {
              undo.run();
              dismiss?.();
            }}
          />
        ) : undefined,
      });
      return dismiss;
    },
    [show],
  );
  const error = useCallback((e: unknown, prefix?: string) => show({body: prefix ? `${prefix}: ${errorText(e)}` : errorText(e), type: 'error'}), [show]);
  return {ok, error};
}

/** A quiet section heading used inside rails and cards. */
export function SectionTitle({children, count, action}: {children: ReactNode; count?: number; action?: ReactNode}) {
  return (
    <div className="lm-section-title">
      <Heading level={2} type={undefined} className="lm-section-h">
        {children}
        {typeof count === 'number' ? <span className="lm-count">{count}</span> : null}
      </Heading>
      {action}
    </div>
  );
}

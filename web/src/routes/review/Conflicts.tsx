/** 충돌: two notes that disagree (numbers, negation) or look duplicated. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {Scale} from 'lucide-react';
import {useMemo, useRef, useState} from 'react';
import type {Conflict} from '../../api/types';
import {navigate, noteHref} from '../../app/router';
import {ErrorState, RelTime} from '../../components/common';
import {focusRow, useQueueKeys, type Dismissed} from './data';
import {KIND_LABEL, conflictKey, type Section} from './model';

/** A date on the claim, if the server ever sends one (rows carry none today). */
function claimTime(side: Conflict['a']): number | null {
  const s = side as Conflict['a'] & {mtime?: unknown; updated?: unknown; ts?: unknown};
  for (const v of [s.mtime, s.updated, s.ts]) if (typeof v === 'number' && v > 0) return v;
  return null;
}

function Side({side, label}: {side: Conflict['a']; label: string}) {
  const ts = claimTime(side);
  return (
    <div className="lm-review-side">
      <span className="lm-review-side-label">{label}</span>
      <Link href={noteHref(side.path)} color="primary" weight="medium" maxLines={1}>
        {side.title || side.path}
      </Link>
      <blockquote className="lm-review-claim">{side.text}</blockquote>
      <div className="lm-row-meta">
        {ts ? <RelTime ts={ts} /> : null}
        <Button label={`${side.title || '노트'} 열기`} size="sm" variant="ghost" onClick={() => navigate(noteHref(side.path))}>
          노트 열기
        </Button>
      </div>
    </div>
  );
}

export function ConflictsTab({
  section,
  dismissed: hidden,
  active,
  onRetry,
}: {
  section: Section<Conflict[]>;
  dismissed: Dismissed;
  active: boolean;
  onRetry: () => void;
}) {
  const listRef = useRef<HTMLUListElement>(null);
  const dismissed = hidden.set;
  const [cursor, setCursor] = useState(0);

  const all = useMemo(() => (section.ok ? section.data : []), [section]);
  const rows = useMemo(() => all.filter((c) => !dismissed.has(conflictKey(c))), [all, dismissed]);
  const hiddenCount = all.length - rows.length;
  const at = Math.min(cursor, Math.max(0, rows.length - 1));
  const current = rows[at];

  const dismiss = (c: Conflict) => {
    hidden.add(conflictKey(c));
    requestAnimationFrame(() => focusRow(listRef.current, at));
  };
  const showAll = hidden.clear;

  const move = (d: number) => {
    const n = Math.min(rows.length - 1, Math.max(0, at + d));
    setCursor(n);
    focusRow(listRef.current, n);
  };

  useQueueKeys(active && rows.length > 0, (e, letter) => {
    const inList = e.target instanceof Node && !!listRef.current?.contains(e.target);
    if (letter === 'j' || (inList && e.key === 'ArrowDown')) {
      move(1);
      return true;
    }
    if (letter === 'k' || (inList && e.key === 'ArrowUp')) {
      move(-1);
      return true;
    }
    if (!current || e.repeat || e.shiftKey) return false;
    if (letter === 'x') dismiss(current);
    else if (letter === 'o') navigate(noteHref(current.a.path));
    else return false;
    return true;
  });

  if (!section.ok) return <ErrorState error={section.error} onRetry={onRetry} feature="충돌 찾기" />;

  if (rows.length === 0)
    return (
      <div className="lm-review-empty">
        <EmptyState
          icon={<Icon icon={Scale} size="lg" />}
          title={hiddenCount ? '남은 충돌이 없어요' : '충돌이 없어요'}
          description={hiddenCount ? `확인한 ${hiddenCount}건은 이번 세션 동안 숨겨 두었어요.` : '노트들이 서로 맞는 이야기를 하고 있어요. 숫자나 사실이 엇갈리면 여기에 모여요.'}
          actions={hiddenCount ? <Button label="숨긴 충돌 다시 보기" onClick={showAll} /> : undefined}
          headingLevel={2}
        />
      </div>
    );

  return (
    <div className="lm-review-queue">
      <div className="lm-review-toolbar">
        <span className="lm-review-progress-num" aria-live="polite">
          {at + 1} / {rows.length}
        </span>
        <span className="lm-muted lm-small">서로 엇갈리는 두 기록을 나란히 놓았어요</span>
        {hiddenCount ? <Button label={`숨긴 ${hiddenCount}건 다시 보기`} size="sm" variant="ghost" onClick={showAll} /> : null}
      </div>
      <ul className="lm-rows lm-review-list" ref={listRef} aria-label="충돌">
        {rows.map((c, i) => {
          const on = i === at;
          const label = KIND_LABEL[c.kind] ?? c.kind;
          return (
            <li
              key={conflictKey(c)}
              data-row={i}
              tabIndex={on ? 0 : -1}
              className={`lm-row lm-review-row${on ? ' is-active' : ''}`}
              aria-current={on ? 'true' : undefined}
              aria-label={`${label}: ${c.a.title} 와 ${c.b.title}`}
              onFocus={() => setCursor(i)}
              onClick={() => setCursor(i)}
            >
              <div className="lm-review-row-head">
                <div className="lm-row-meta">
                  <Badge label={label} variant={c.kind === 'duplicate' ? 'neutral' : 'warning'} />
                  <span>유사도 {Math.round((Number(c.similarity) || 0) * 100)}%</span>
                  {c.detail ? <span className="lm-review-detail">{c.detail}</span> : null}
                </div>
                <Button label="확인함" size="sm" variant="secondary" onClick={() => dismiss(c)} />
              </div>
              <div className="lm-review-pair">
                <Side side={c.a} label="A" />
                <Side side={c.b} label="B" />
              </div>
            </li>
          );
        })}
      </ul>
      <p className="lm-review-hint lm-muted lm-small">J · K 이동 · X 확인함 · O 첫 노트 열기 · 확인함은 이 세션 동안만 숨겨요</p>
    </div>
  );
}

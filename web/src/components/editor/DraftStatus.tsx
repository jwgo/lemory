import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {errorText, useNotify} from '../common';
import {copyText} from '../CopyBlock';
import {draftLabel, type NoteDraft} from './useNoteDraft';

/** Quiet save indicator: a dot and a few words, live-announced. */
export function SaveIndicator({draft}: {draft: NoteDraft}) {
  const s = draft.status;
  const variant = s === 'conflict' || s === 'error' ? 'error' : s === 'offline' ? 'warning' : s === 'dirty' || s === 'saving' ? 'neutral' : 'success';
  return (
    <span className="lm-save" role="status" aria-live="polite">
      <StatusDot variant={variant} label={draftLabel(s)} isPulsing={s === 'saving'} />
      <span>{draftLabel(s)}</span>
    </span>
  );
}

/** Shown above the editor when a save hit a conflict, failed, or is waiting for the server. */
export function DraftProblems({draft}: {draft: NoteDraft}) {
  const notify = useNotify();
  if (draft.status === 'conflict')
    return (
      <Banner
        status="warning"
        title="다른 곳에서 이 노트가 바뀌었어요"
        description="Obsidian이나 다른 창에서 고친 것 같아요. 디스크의 내용을 불러오거나, 지금 쓰고 있는 내용으로 덮어쓸 수 있어요."
        collapsible={false}
        endContent={
          <span className="lm-inline-actions">
            <Button
              label="내 내용 복사"
              variant="ghost"
              size="sm"
              onClick={() => void copyText(draft.content).then(() => notify.ok('지금 쓰던 내용을 복사했어요'))}
            />
            <Button label="다시 불러오기" variant="secondary" size="sm" onClick={() => void draft.reload().catch((e) => notify.error(e, '불러오지 못했어요'))} />
            <Button label="덮어쓰기" variant="secondary" size="sm" onClick={() => void draft.overwrite()} />
          </span>
        }
      />
    );
  if (draft.status === 'offline')
    return <Banner status="info" title="서버와 연결되면 바로 저장할게요" description="쓰던 내용은 이 창에 그대로 있어요. 창을 닫지만 말아 주세요." collapsible={false} />;
  if (draft.status === 'error')
    return (
      <Banner
        status="error"
        title="저장하지 못했어요"
        description={errorText(draft.saveError)}
        collapsible={false}
        endContent={<Button label="다시 저장" variant="secondary" size="sm" onClick={() => void draft.saveNow()} />}
      />
    );
  return null;
}

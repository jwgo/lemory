/**
 * The day's note, editable in place. Mounted once per path (keyed by the
 * page): the shared draft hook keeps per-path refs that must not leak from
 * one day into another.
 */
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {EditorView} from '@codemirror/view';
import {useQueryClient} from '@tanstack/react-query';
import {ExternalLink} from 'lucide-react';
import {useCallback, useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import {noteHref} from '../../app/router';
import {ErrorState, LoadingRows, useNotify} from '../../components/common';
import {DraftProblems, SaveIndicator} from '../../components/editor/DraftStatus';
import {NoteEditor} from '../../components/editor/NoteEditor';
import {useNoteDraft} from '../../components/editor/useNoteDraft';
import {dayLabel} from '../../lib/dates';
import {dailyTemplate, mapCaret, mergeDaily} from './logic';

export function DailyEditor({path, date}: {path: string; date: string}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const [creating, setCreating] = useState(false);
  const host = useRef<HTMLDivElement>(null);

  const refreshAround = useCallback(() => {
    void qc.invalidateQueries({queryKey: ['today', date]});
    void qc.invalidateQueries({queryKey: ['notes']});
    void qc.invalidateQueries({queryKey: ['system']}); // first note ends the first-run state
  }, [qc, date]);

  // first save of a missing day creates it from the server template
  // (older servers without /api/today/open: write the same template ourselves)
  const ensure = useCallback(async () => {
    let r: {path: string; mtime: number};
    try {
      r = await api.todayOpen(date);
    } catch (e) {
      if (!(e instanceof ApiError && e.unavailable)) throw e;
      const s = await api.save(path, dailyTemplate(date), null);
      r = {path: s.saved, mtime: s.mtime};
    }
    refreshAround();
    return r;
  }, [date, path, refreshAround]);

  const draft = useNoteDraft(path, {ensure, merge: mergeDaily});
  // not on disk yet: 'missing' until the first keystroke, then dirty/saving with no mtime
  const missing = draft.status !== 'loading' && !draft.loadError && draft.mtime === null;

  // The hook's leave-flush skips files that do not exist yet, so text typed
  // into a missing day and left within the autosave delay (date change,
  // route change) would vanish. Save it through ensure + merge on unmount.
  const pending = useRef({isDirty: false, saveNow: draft.saveNow});
  useEffect(() => {
    pending.current = {isDirty: draft.isDirty, saveNow: draft.saveNow};
  });
  useEffect(
    () => () => {
      if (pending.current.isDirty) void pending.current.saveNow();
    },
    [],
  );

  // NoteEditor keeps the numeric caret offset when the buffer is replaced, so
  // after the template merge the caret would land in the frontmatter. Remember
  // where the user was in what they typed and put the caret back there.
  const typedAt = useRef<{text: string; head: number} | null>(null);
  const onChange = useCallback(
    (text: string) => {
      if (missing) {
        const v = host.current ? EditorView.findFromDOM(host.current) : null;
        typedAt.current = v ? {text, head: v.state.selection.main.head} : null;
      }
      draft.setContent(text);
    },
    [missing, draft],
  );
  useEffect(() => {
    const t = typedAt.current;
    if (!t || missing) return;
    typedAt.current = null;
    if (draft.content === t.text) return;
    const v = host.current ? EditorView.findFromDOM(host.current) : null;
    const pos = mapCaret(draft.content, t.text, t.head);
    if (!v || pos === null || pos > v.state.doc.length) return;
    v.dispatch({selection: {anchor: pos}, scrollIntoView: true});
    // runs after NoteEditor's own revision effect (child effects run first)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draft.revision]);

  const label = dayLabel(date);

  const create = async () => {
    setCreating(true);
    try {
      if (draft.isDirty) {
        // typed text goes through ensure + merge, so nothing is overwritten
        await draft.saveNow();
      } else {
        await ensure();
        await qc.invalidateQueries({queryKey: ['raw', path]});
      }
    } catch (e) {
      notify.error(e, '노트를 만들지 못했어요');
    } finally {
      setCreating(false);
    }
  };

  if (draft.loadError) {
    return (
      <ErrorState
        error={draft.loadError}
        feature="일지"
        compact
        onRetry={() => void qc.invalidateQueries({queryKey: ['raw', path]})}
      />
    );
  }

  const placeholder =
    label === '오늘'
      ? '오늘 하루를 한 줄로 시작해 보세요. 쓰기 시작하면 일지가 만들어지고 메모 칸에 들어가요.'
      : label === '내일'
        ? '내일 할 일을 미리 적어 두세요. 쓰기 시작하면 일지가 만들어져요.'
        : '이날을 떠올리며 적어 보세요. 쓰기 시작하면 이날의 일지가 만들어져요.';

  return (
    <section className="lm-today-daily" aria-label="일지">
      <div className="lm-today-daily-bar">
        <span className="lm-today-daily-path lm-small lm-muted" title={path}>
          {path}
        </span>
        <span className="lm-today-daily-actions">
          {draft.status === 'loading' ? null : <SaveIndicator draft={draft} />}
          {missing ? (
            <Button
              label={`${label ?? '이날'} 노트 만들기`}
              size="sm"
              variant="secondary"
              isLoading={creating}
              onClick={() => void create()}
            />
          ) : draft.status !== 'loading' ? (
            <Button
              label="노트에서 열기"
              size="sm"
              variant="ghost"
              href={noteHref(path)}
              icon={<Icon icon={ExternalLink} />}
            />
          ) : null}
        </span>
      </div>
      <DraftProblems draft={draft} />
      {draft.status === 'loading' ? (
        <LoadingRows rows={4} height={22} />
      ) : (
        <div ref={host}>
          <NoteEditor
            value={draft.content}
            revision={draft.revision}
            onChange={onChange}
            onSave={() => void draft.saveNow()}
            placeholder={placeholder}
            label={`${label ?? date} 일지`}
            className="lm-today-editor"
            frontmatter="fold"
          />
        </div>
      )}
    </section>
  );
}

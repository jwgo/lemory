/** The spaced-recall session: a snapshot queue plus grading, kept by the page. */
import {useQueryClient} from '@tanstack/react-query';
import {useCallback, useEffect, useRef, useState} from 'react';
import {api} from '../../api/client';
import type {Grade, RecallCard} from '../../api/types';
import {useNotify} from '../../components/common';
import {intervalLabel} from '../../lib/dates';
import {REVIEW_KEY, loadReview} from './data';
import type {ReviewData, Section} from './model';

export const GRADES: Array<{grade: Grade; label: string; key: string}> = [
  {grade: 'again', label: '다시', key: '1'},
  {grade: 'hard', label: '어려움', key: '2'},
  {grade: 'good', label: '알맞음', key: '3'},
  {grade: 'easy', label: '쉬움', key: '4'},
];

const ZERO: Record<Grade, number> = {again: 0, hard: 0, good: 0, easy: 0};
const FEEDBACK_MS = 1100;

export interface RecallSession {
  queue: RecallCard[] | null;
  index: number;
  revealed: boolean;
  graded: Record<Grade, number>;
  feedback: string | null;
  busy: boolean;
  reveal: () => void;
  grade: (g: Grade) => Promise<void>;
  restart: () => Promise<void>;
  restarting: boolean;
}

/**
 * The session lives in the page, not the tab, so switching tabs keeps the
 * place. The queue is a snapshot: refetches never reshuffle cards under you.
 */
export function useRecallSession(section: Section<RecallCard[]> | undefined): RecallSession {
  const qc = useQueryClient();
  const notify = useNotify();
  const [queue, setQueue] = useState<RecallCard[] | null>(null);
  const [index, setIndex] = useState(0);
  const [revealed, setRevealed] = useState(false);
  const [graded, setGraded] = useState<Record<Grade, number>>(ZERO);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const timer = useRef<number | null>(null);

  // snapshot the first cards that arrive, or new ones after an empty start
  // (state set during render, not in an effect)
  if (section?.ok && (queue === null || (queue.length === 0 && section.data.length > 0))) setQueue(section.data);

  useEffect(
    () => () => {
      if (timer.current) window.clearTimeout(timer.current);
    },
    [],
  );

  const reveal = useCallback(() => setRevealed(true), []);

  const grade = useCallback(
    async (g: Grade) => {
      if (!queue || busy || feedback || index >= queue.length) return;
      const card = queue[index];
      setBusy(true);
      try {
        const res = await api.grade(card.path, g);
        setGraded((c) => ({...c, [g]: c[g] + 1}));
        setFeedback(`다음 복습: ${intervalLabel(Number(res.interval_days) || 0)} 뒤`);
        // the cached list must forget this card, or leaving and coming back re-serves it
        qc.setQueryData<ReviewData>(REVIEW_KEY, (d) =>
          d && d.recall.ok
            ? {
                ...d,
                recall: {ok: true, data: d.recall.data.filter((c) => c.path !== card.path)},
                counts: {...d.counts, recall: Math.max(0, (d.counts.recall ?? 1) - 1)},
              }
            : d,
        );
        void qc.invalidateQueries({queryKey: ['today']});
        timer.current = window.setTimeout(() => {
          timer.current = null;
          setFeedback(null);
          setRevealed(false);
          setIndex((i) => i + 1);
        }, FEEDBACK_MS);
      } catch (e) {
        notify.error(e, '평가를 저장하지 못했어요');
      } finally {
        setBusy(false);
      }
    },
    [queue, busy, feedback, index, qc, notify],
  );

  const restart = useCallback(async () => {
    setRestarting(true);
    try {
      const d = await qc.fetchQuery<ReviewData>({queryKey: REVIEW_KEY, queryFn: loadReview, staleTime: 0});
      void qc.invalidateQueries({queryKey: ['review', 'links']});
      setQueue(d.recall.ok ? d.recall.data : []);
      setIndex(0);
      setRevealed(false);
      setGraded(ZERO);
      setFeedback(null);
    } catch (e) {
      notify.error(e, '새 카드를 불러오지 못했어요');
    } finally {
      setRestarting(false);
    }
  }, [qc, notify]);

  return {queue, index, revealed, graded, feedback, busy, reveal, grade, restart, restarting};
}

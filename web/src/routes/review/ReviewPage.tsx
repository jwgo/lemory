/**
 * 복습 (#/review?tab=recall|approvals|conflicts|links): one calm place for
 * everything the vault asks of you — spaced recall, AI-write approvals,
 * conflicting claims, broken links and link suggestions.
 */
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {useQueryClient} from '@tanstack/react-query';
import {RefreshCw} from 'lucide-react';
import {useMemo, useState} from 'react';
import {setParams, useRoute} from '../../app/router';
import {ErrorState, LoadingRows, PageHeader} from '../../components/common';
import {ApprovalsTab} from './Approvals';
import {ConflictsTab} from './Conflicts';
import {CONFLICTS_STORE, LINKS_STORE, useDismissed, useLinkSuggestions, useReviewData} from './data';
import {LinksTab} from './Links';
import {conflictKey, defaultTab, driftTotal, isTab, suggestionKey, summaryLine, type ReviewTab} from './model';
import {RecallTab} from './Recall';
import {useRecallSession} from './session';
import './review.css';

const LABEL: Record<ReviewTab, string> = {recall: '되새기기', approvals: '승인', conflicts: '충돌', links: '끊긴 연결'};

export default function ReviewPage() {
  const route = useRoute();
  const qc = useQueryClient();
  const review = useReviewData();
  const links = useLinkSuggestions();
  const data = review.data;
  const session = useRecallSession(data?.recall);
  const hiddenConflicts = useDismissed(CONFLICTS_STORE);
  const ignoredLinks = useDismissed(LINKS_STORE);

  const paramTab = route.params.get('tab');
  const [pinned, setPinned] = useState<ReviewTab | null>(null);
  // resolve the default once, so finishing a queue never flips the tab under you
  if (!pinned && data) setPinned(isTab(paramTab) ? paramTab : defaultTab(data, links.data?.length ?? 0));
  const tab: ReviewTab = isTab(paramTab) ? paramTab : (pinned ?? 'recall');

  const counts = useMemo(() => {
    const out: Record<ReviewTab, number | null> = {recall: null, approvals: null, conflicts: null, links: null};
    if (!data) return out;
    if (session.queue) out.recall = Math.max(0, session.queue.length - session.index);
    else out.recall = data.counts.recall;
    out.approvals = data.counts.approvals;
    if (data.conflicts.ok) out.conflicts = data.conflicts.data.filter((c) => !hiddenConflicts.set.has(conflictKey(c))).length;
    if (data.drift.ok || links.data)
      out.links =
        (data.drift.ok ? driftTotal(data.drift.data) : 0) + (links.data ?? []).filter((s) => !ignoredLinks.set.has(suggestionKey(s))).length;
    return out;
  }, [data, links.data, session.queue, session.index, hiddenConflicts.set, ignoredLinks.set]);

  const goTab = (t: ReviewTab) => setParams({tab: t});
  const retry = () => void qc.invalidateQueries({queryKey: ['review']});

  const others = (['approvals', 'conflicts', 'links'] as const).map((t) => ({tab: t, label: LABEL[t], count: counts[t] ?? 0}));

  return (
    <div className="lm-page lm-review">
      <PageHeader
        title="복습"
        subtitle={data ? summaryLine(data.counts) : '살펴볼 것들을 모으는 중이에요'}
        actions={
          <Button
            label="새로 고침"
            variant="ghost"
            isIconOnly
            icon={<Icon icon={RefreshCw} />}
            isLoading={review.isFetching && !review.isPending}
            onClick={retry}
          />
        }
      />

      <TabList value={tab} onChange={(v) => isTab(v) && goTab(v)} hasDivider overflow="auto">
        {(Object.keys(LABEL) as ReviewTab[]).map((t) => (
          <Tab
            key={t}
            value={t}
            label={LABEL[t]}
            panelId={`lm-review-panel-${t}`}
            endContent={counts[t] ? <span className="lm-count">{counts[t]}</span> : undefined}
          />
        ))}
      </TabList>

      <div className="lm-review-panel" id={`lm-review-panel-${tab}`} role="tabpanel" aria-label={LABEL[tab]}>
        {review.isPending ? (
          <LoadingRows rows={4} height={64} />
        ) : review.isError ? (
          <ErrorState error={review.error} onRetry={retry} feature="복습" />
        ) : data ? (
          tab === 'recall' ? (
            <RecallTab
              section={data.recall}
              session={session}
              totalDue={data.counts.recall}
              active
              others={others}
              onGoTab={goTab}
              onRetry={retry}
            />
          ) : tab === 'approvals' ? (
            <ApprovalsTab section={data.approvals} active onRetry={retry} />
          ) : tab === 'conflicts' ? (
            <ConflictsTab section={data.conflicts} dismissed={hiddenConflicts} active onRetry={retry} />
          ) : (
            <LinksTab drift={data.drift} links={links} dismissed={ignoredLinks} active onRetry={retry} />
          )
        ) : null}
      </div>
    </div>
  );
}

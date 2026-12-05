import {AlertDialog} from '@astryxdesign/core/AlertDialog';
import {Badge} from '@astryxdesign/core/Badge';
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {useIsMutating, useMutation, useMutationState, useQuery, useQueryClient} from '@tanstack/react-query';
import {Compass, RefreshCw} from 'lucide-react';
import {useState} from 'react';
import {api} from '../../api/client';
import type {IndexPlan, IndexReport} from '../../api/types';
import {ErrorState, LoadingRows, RelTime, useNotify} from '../../components/common';
import {useIndexProgress, useSystem} from '../../app/server';
import {ui} from '../../app/ui';
import {duration, fmtBytes, fmtNumber} from '../../lib/dates';
import {ACTIVITY_KIND, planText, reportText, vectorIndexLabel} from './logic';
import {Group, KV, Path, SectionHead, StatusLine} from './parts';

const INDEX_KEY = ['settings', 'index'];

export function VaultSection() {
  const qc = useQueryClient();
  const notify = useNotify();
  const overview = useQuery({queryKey: ['overview'], queryFn: api.overview});
  const system = useSystem();
  const progress = useIndexProgress();

  const [busy, setBusy] = useState<null | 'plan-inc' | 'plan-full' | 'inc' | 'full'>(null);
  const [planNote, setPlanNote] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{plan: IndexPlan | null} | null>(null);

  // a mutation (not local state) so a run started here survives leaving and
  // re-entering this section: buttons stay locked and the last report stays visible
  const indexMut = useMutation({
    mutationKey: INDEX_KEY,
    mutationFn: (full: boolean) => api.index(full),
    onSuccess: (r) => {
      notify.ok(reportText(r));
      void qc.invalidateQueries();
    },
    onError: (e) => notify.error(e, '색인하지 못했어요'),
  });
  const running = useIsMutating({mutationKey: INDEX_KEY}) > 0;
  const reports = useMutationState({filters: {mutationKey: INDEX_KEY, status: 'success'}, select: (m) => m.state.data as IndexReport});
  const report = reports.length ? reports[reports.length - 1] : null;

  const indexing = progress?.state === 'indexing';
  const locked = busy !== null || indexing || running;

  async function runIndex(full: boolean) {
    setBusy(full ? 'full' : 'inc');
    try {
      const call = indexMut.mutateAsync(full);
      // the server-side progress state flips on at once; poll it now rather than in 20 s
      window.setTimeout(() => void qc.invalidateQueries({queryKey: ['index-progress']}), 400);
      await call;
    } catch {
      /* toasted in onError */
    } finally {
      setBusy(null);
      setPlanNote(null);
    }
  }

  async function incremental() {
    setBusy('plan-inc');
    setPlanNote(null);
    try {
      const p = await api.indexPlan(false);
      if (p.to_process > 0) setPlanNote(planText(p));
    } catch {
      /* the plan is best-effort; index regardless */
    }
    await runIndex(false);
  }

  async function full() {
    setBusy('plan-full');
    let plan: IndexPlan | null = null;
    try {
      plan = await api.indexPlan(true);
    } catch {
      /* confirm with a generic description */
    }
    setBusy(null);
    setConfirm({plan});
  }

  if (overview.isPending) {
    return (
      <>
        <SectionHead title="볼트" />
        <LoadingRows rows={6} />
      </>
    );
  }
  if (overview.isError && !system.data) {
    return (
      <>
        <SectionHead title="볼트" />
        <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />
      </>
    );
  }

  const o = overview.data;
  const vault = system.data?.vault ?? o?.vault ?? null;
  const lastSync = Number(o?.last_sync ?? 0);
  const activity = o?.activity ?? [];
  const errors = report?.errors ?? [];

  return (
    <>
      <SectionHead title="볼트" intro="색인 상태를 보고, 필요할 때 다시 색인해요. 노트 파일은 그대로 두고 검색용 색인만 다시 만들어요." />

      <Group title="이 볼트">
        <KV
          items={[
            ['경로', <Path value={vault} />],
            o ? ['DB', <Path value={o.db} />] : null,
            o
              ? [
                  '볼트 감시',
                  <StatusLine on={o.watcher_alive} label="실시간 동기화 중" offLabel="꺼짐 · 바뀐 노트는 증분 색인으로 반영해요" warn />,
                ]
              : null,
            ['마지막 동기화', lastSync > 0 ? <RelTime ts={lastSync} /> : <span className="lm-muted">아직 없어요</span>],
            o ? ['업타임', duration(o.uptime_s)] : null,
            o ? ['벡터 인덱스', vectorIndexLabel(o.vector_index)] : null,
          ]}
        />
        {o ? (
          <dl className="lm-settings-stats" aria-label="색인 통계">
            <Stat n={fmtNumber(o.documents)} label="노트" />
            <Stat n={fmtNumber(o.chunks)} label="청크" />
            <Stat n={fmtNumber(o.links)} label="링크" />
            <Stat n={fmtNumber(o.tags)} label="태그" />
            <Stat n={fmtNumber(o.cached_embeddings)} label="임베딩 캐시" />
            <Stat n={fmtBytes(o.db_bytes)} label="저장소" />
          </dl>
        ) : null}
      </Group>

      <Group title="색인">
        {progress?.state === 'indexing' ? (
          <div className="lm-settings-progress" aria-live="polite">
            <ProgressBar
              label="색인 진행"
              value={progress.total > 0 ? progress.percent : 0}
              isIndeterminate={!progress.total}
              hasValueLabel={progress.total > 0}
            />
            <div className="lm-settings-progress-meta">
              <span>{progress.message ?? '색인하는 중이에요'}</span>
              {progress.eta_seconds ? <span>남은 시간 약 {duration(progress.eta_seconds)}</span> : null}
            </div>
          </div>
        ) : null}
        {progress?.state === 'error' && progress.error ? (
          <Banner status="warning" title="마지막 색인이 중간에 멈췄어요" description={progress.error} />
        ) : null}

        <div className="lm-settings-actions">
          <Button
            variant="primary"
            label={busy === 'plan-inc' ? '변경 확인 중…' : '증분 색인'}
            icon={<Icon icon={RefreshCw} />}
            isLoading={busy === 'plan-inc' || busy === 'inc'}
            isDisabled={locked && busy !== 'plan-inc' && busy !== 'inc'}
            onClick={() => void incremental()}
          />
          <Button
            label="전체 재색인"
            isLoading={busy === 'plan-full' || busy === 'full'}
            isDisabled={locked && busy !== 'plan-full' && busy !== 'full'}
            onClick={() => void full()}
          />
        </div>
        <p className="lm-settings-help">
          {busy === 'inc' || busy === 'full'
            ? (planNote ?? '색인하는 중이에요. 다른 화면을 써도 괜찮아요.')
            : indexing || running
              ? '색인하고 있어요. 끝나면 다시 실행할 수 있어요.'
              : '증분 색인은 바뀐 노트만, 전체 재색인은 모든 노트를 처음부터 다시 읽어요.'}
        </p>

        {report && report.error_count > 0 ? (
          <Banner
            status="warning"
            title={`${fmtNumber(report.error_count)}개 파일을 색인하지 못했어요`}
            description="파일이 열려 있거나 형식이 맞지 않을 수 있어요."
            collapsible={false}
          >
            {errors.length ? (
              <ul className="lm-settings-errors">
                {errors.map((e, i) => (
                  <li key={i} className="lm-mono">
                    {e}
                  </li>
                ))}
              </ul>
            ) : null}
          </Banner>
        ) : null}
      </Group>

      <Group title="색인 활동" flush>
        {activity.length ? (
          <ul className="lm-rows lm-settings-activity">
            {activity.map((a, i) => (
              <li key={`${a.ts}-${i}`} className="lm-row lm-settings-actrow">
                <Badge variant={a.kind === 'manual' ? 'yellow' : a.kind === 'watch' ? 'teal' : 'neutral'} label={ACTIVITY_KIND[a.kind] ?? a.kind} />
                <span className="lm-settings-delta" aria-label={`추가 ${a.added}, 수정 ${a.updated}, 삭제 ${a.removed}`}>
                  +{a.added} ~{a.updated} −{a.removed}
                </span>
                <span className="lm-settings-actmeta">
                  {fmtNumber(a.chunks)}청크 · {fmtNumber(a.embedded)}임베딩 · {a.seconds}초
                </span>
                <RelTime ts={a.ts} />
              </li>
            ))}
          </ul>
        ) : (
          <p className="lm-settings-empty">아직 색인 활동이 없어요.</p>
        )}
      </Group>

      <div className="lm-settings-footlink">
        <Button variant="ghost" label="처음 시작 안내 다시 보기" icon={<Icon icon={Compass} />} onClick={() => ui.open('onboarding')} />
      </div>

      <AlertDialog
        isOpen={confirm !== null}
        onOpenChange={(open) => {
          if (!open) setConfirm(null);
        }}
        title="전체 재색인을 할까요?"
        description={
          confirm?.plan
            ? planText(confirm.plan)
            : '모든 노트를 처음부터 다시 색인해요. 노트가 많으면 시간이 걸릴 수 있어요.'
        }
        actionLabel="전체 재색인"
        cancelLabel="취소"
        actionVariant="primary"
        onAction={() => {
          setConfirm(null);
          void runIndex(true);
        }}
      />
    </>
  );
}

function Stat({n, label}: {n: string; label: string}) {
  return (
    <div className="lm-settings-stat">
      <dt>{label}</dt>
      <dd>{n}</dd>
    </div>
  );
}

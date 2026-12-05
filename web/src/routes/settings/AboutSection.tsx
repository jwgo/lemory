import {useQuery} from '@tanstack/react-query';
import {ApiError, api} from '../../api/client';
import type {SystemInfo} from '../../api/types';
import {ErrorState, LoadingRows} from '../../components/common';
import {useSystem} from '../../app/server';
import {duration} from '../../lib/dates';
import {Group, KV, Path, SectionHead, StatusLine} from './parts';

const FEATURES: Array<[keyof SystemInfo['features'], string]> = [
  ['llm', '답변 모델(LLM)'],
  ['kiwi', '한국어 형태소 분석(Kiwi)'],
  ['reranker', '리랭커'],
  ['stt', '음성 인식'],
  ['tts', '음성 합성'],
  ['hwp', 'HWP·HWPX 가져오기'],
  ['mcp_http', 'MCP HTTP 엔드포인트'],
];

export function AboutSection() {
  const health = useQuery({queryKey: ['health'], queryFn: api.health, retry: false});
  const system = useSystem();
  const overview = useQuery({queryKey: ['overview'], queryFn: api.overview});

  if (health.isPending && system.isPending) {
    return (
      <>
        <SectionHead title="정보" />
        <LoadingRows rows={6} height={24} />
      </>
    );
  }
  if (health.isError && system.isError && overview.isError) {
    return (
      <>
        <SectionHead title="정보" />
        <ErrorState error={health.error} onRetry={() => void health.refetch()} />
      </>
    );
  }

  const h = health.data;
  const s = system.data;
  const o = overview.data;
  const olderServer = system.isError && system.error instanceof ApiError && system.error.unavailable;
  const commit = h?.build_commit ? h.build_commit.slice(0, 7) : null;
  const uptime = h?.uptime_seconds ?? o?.uptime_s;

  return (
    <>
      <SectionHead title="정보" intro="이 Lemory 서버와 켜져 있는 기능이에요. 문제를 알릴 때 이 내용을 함께 보내 주세요." />

      <Group title="버전">
        <KV
          items={[
            ['Lemory', h?.version ?? s?.version ?? '—'],
            commit ? ['빌드', <span className="lm-mono" title={h?.build_commit ?? ''}>{commit}</span>] : null,
            s ? ['Python', <span className="lm-mono">{s.python}</span>] : null,
            s ? ['플랫폼', <span className="lm-mono">{s.platform}</span>] : null,
            typeof uptime === 'number' ? ['업타임', duration(uptime)] : null,
            ['볼트', <Path value={s?.vault ?? o?.vault} />],
            !s && o ? ['프로바이더', o.provider ?? '—'] : null,
            !s && o ? ['LLM', o.llm_model ? <span className="lm-mono">{o.llm_model}</span> : <span className="lm-muted">없음</span>] : null,
            !s && o ? ['임베딩', o.embed_model ? <span className="lm-mono">{o.embed_model}</span> : <span className="lm-muted">없음</span>] : null,
          ]}
        />
        {olderServer ? (
          <p className="lm-settings-help">이 서버는 이전 버전이라 Python·플랫폼·기능 목록을 보여 주지 못해요. lemory를 업데이트하면 더 자세히 볼 수 있어요.</p>
        ) : null}
      </Group>

      {s?.features ? (
        <Group title="기능">
          <div className="lm-settings-statuslist">
            {FEATURES.map(([k, label]) => (
              <StatusLine key={k} on={Boolean(s.features?.[k])} label={label} offLabel={`${label} · 꺼짐`} />
            ))}
          </div>
        </Group>
      ) : null}

      {s?.folders ? (
        <Group title="폴더">
          <KV
            items={[
              ['일지', <span className="lm-mono">{s.folders.daily || '—'}</span>],
              ['받은함', <span className="lm-mono">{s.folders.inbox || '—'}</span>],
              ['기억', <span className="lm-mono">{s.folders.memories || '—'}</span>],
            ]}
          />
        </Group>
      ) : null}

      {h?.services || o ? (
        <Group title="서비스">
          <div className="lm-settings-statuslist">
            <StatusLine on={Boolean(h?.services?.watcher ?? o?.watcher_alive)} label="볼트 감시" offLabel="볼트 감시 · 꺼짐" warn />
            {h?.services ? (
              <>
                <StatusLine on={Boolean(h.services.auto_consolidate)} label="기억 자동 통합" offLabel="기억 자동 통합 · 꺼짐" />
                <StatusLine on={Boolean(h.services.proxy)} label="메모리 프록시 (/v1)" offLabel="메모리 프록시 (/v1) · 꺼짐" />
              </>
            ) : null}
          </div>
        </Group>
      ) : null}
    </>
  );
}

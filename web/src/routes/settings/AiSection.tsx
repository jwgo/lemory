import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {useQuery} from '@tanstack/react-query';
import {Plug} from 'lucide-react';
import {api} from '../../api/client';
import {CopyBlock, mcpCommands} from '../../components/CopyBlock';
import {ErrorState, LoadingRows, RelTime} from '../../components/common';
import {href} from '../../app/router';
import {useSystem} from '../../app/server';
import {fmtNumber} from '../../lib/dates';
import {Group, SectionHead} from './parts';

const MCP_ID = 'lm-settings-mcp';

export function AiSection() {
  const clients = useQuery({queryKey: ['clients', 7], queryFn: () => api.clients(7)});
  const system = useSystem();
  const overview = useQuery({queryKey: ['overview'], queryFn: api.overview});
  const vault = system.data?.vault ?? overview.data?.vault ?? null;
  const rows = clients.data ?? [];

  return (
    <>
      <SectionHead title="연결된 AI" intro="Claude·Cursor 같은 AI 도구가 MCP로 이 볼트를 함께 써요." />

      <Group title="최근 7일" description="누가 이 메모리를 쓰고 있는지 보여 줘요." flush>
        {clients.isPending ? (
          <div className="lm-settings-pad">
            <LoadingRows rows={3} height={40} />
          </div>
        ) : clients.isError ? (
          <ErrorState error={clients.error} onRetry={() => void clients.refetch()} feature="연결된 AI" compact />
        ) : rows.length ? (
          <ul className="lm-rows lm-settings-clients">
            {rows.map((c) => (
              <li key={c.client} className="lm-row lm-settings-clientrow">
                <span className="lm-row-title">{c.client}</span>
                <span className="lm-settings-actmeta">
                  질의 {fmtNumber(c.queries || 0)} · 쓰기 {fmtNumber(c.writes || 0)}
                </span>
                <RelTime ts={c.last} />
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState
            icon={<Icon icon={Plug} size="lg" />}
            title="아직 연결된 AI가 없어요"
            description="아래 명령으로 Claude Code, Claude Desktop, Cursor를 연결하면 여기에 사용량이 보여요."
            actions={
              <Button
                label="연결 명령 보기"
                onClick={() => document.getElementById(MCP_ID)?.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start'})}
              />
            }
            isCompact
            headingLevel={4}
          />
        )}
      </Group>

      <Group id={MCP_ID} title="MCP로 연결하기" description="터미널에 붙여 넣거나 설정 파일에 넣으면 돼요. 볼트 경로는 이미 채워 두었어요.">
        <div className="lm-copylist">
          {mcpCommands(vault).map((c) => (
            <CopyBlock key={c.label} label={c.label} text={c.text} />
          ))}
        </div>
      </Group>

      <Group title="AI가 할 수 있는 일">
        <ul className="lm-settings-bullets">
          <li>볼트를 검색하고 노트를 읽어 답의 근거로 써요.</li>
          <li>
            새로 알게 된 사실·결정·오류를 <span className="lm-mono">memories/</span> 아래 마크다운 노트로 기억하거나, 기존 노트에 덧붙여요.
          </li>
          <li>
            AI가 쓴 내용은 모두 평범한 파일이라 <a href={href('review')}>복습</a>에서 승인하거나 <a href={href('memory')}>기억</a>에서 확인하고 지울 수 있어요.
          </li>
          <li>질의·쓰기 기록은 이 기기의 SQLite에만 남고 외부로 보내지 않아요.</li>
        </ul>
      </Group>
    </>
  );
}

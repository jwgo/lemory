/** 케이스 · 스킬: work threads with a brief, plus reusable skills. */
import {Button} from '@astryxdesign/core/Button';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Token} from '@astryxdesign/core/Token';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {FolderKanban, Wand2} from 'lucide-react';
import {useMemo} from 'react';
import {api} from '../../api/client';
import type {CaseBrief} from '../../api/types';
import {noteHref, setParams} from '../../app/router';
import {ErrorState, LoadingRows, SectionTitle, useNotify} from '../../components/common';
import {fmtNumber} from '../../lib/dates';
import {dedupeByPath, fromRecall, skillsMessage, typeLabel} from './logic';
import {SearchBox} from './ListTab';
import {MemoryRowView, invalidateMemory} from './shared';

export function CasesTab({selected, q, type}: {selected: string; q: string; type: string}) {
  return (
    <div className="lm-memory-cases">
      <div className="lm-memory-col">
        <CaseList selected={selected} />
        <Skills />
      </div>
      <div className="lm-memory-col lm-memory-case-main">
        {selected ? (
          <CaseDetail key={selected} name={selected} q={q} type={type} />
        ) : (
          <EmptyState
            icon={<Icon icon={FolderKanban} size="lg" />}
            title="케이스를 골라 보세요"
            description="에이전트가 이어서 하던 작업의 다음 단계, 미해결 항목, 결정을 한눈에 보여 드려요."
            isCompact
            headingLevel={2}
          />
        )}
      </div>
    </div>
  );
}

function CaseList({selected}: {selected: string}) {
  const c = useQuery({queryKey: ['cases'], queryFn: () => api.cases()});
  const rows = c.data?.cases ?? [];
  return (
    <section className="lm-memory-sec" aria-labelledby="lm-memory-cases-h">
      <SectionTitle count={c.data ? rows.length : undefined}>
        <span id="lm-memory-cases-h">케이스</span>
        <span className="lm-memory-level">진행 중인 작업</span>
      </SectionTitle>
      {c.isPending ? (
        <LoadingRows rows={4} height={44} />
      ) : c.isError ? (
        <ErrorState error={c.error} onRetry={() => void c.refetch()} feature="케이스" compact />
      ) : rows.length === 0 ? (
        <p className="lm-memory-empty">케이스가 아직 없어요 · 에이전트가 case를 붙여 기억하면 여기에 모여요</p>
      ) : (
        <div className="lm-rows">
          {rows.map((r) => {
            const on = r.case === selected;
            return (
              <button
                key={r.case}
                type="button"
                className={`lm-row lm-memory-row is-compact${on ? ' is-selected' : ''}`}
                aria-current={on ? 'true' : undefined}
                onClick={() => setParams({case: on ? null : r.case})}
              >
                <span className="lm-memory-row-head">
                  <span className="lm-row-title">{r.case}</span>
                  {r.open ? <Token size="sm" color="orange" label={`미해결 ${r.open}`} /> : null}
                  <span className="lm-small lm-muted" title="기록 수">
                    {fmtNumber(r.fragments)}
                  </span>
                </span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}

function CaseDetail({name, q, type}: {name: string; q: string; type: string}) {
  const brief = useQuery({queryKey: ['case', name], queryFn: () => api.caseBrief(name)});
  const frags = useQuery({
    queryKey: ['recall', {case: name, q, type, k: 20}],
    queryFn: () => api.recall({case: name, q: q || undefined, type: type || undefined, k: 20}),
  });
  const rows = useMemo(() => dedupeByPath((frags.data?.results ?? []).map(fromRecall)), [frags.data]);
  return (
    <>
      <section className="lm-memory-brief" aria-labelledby="lm-memory-brief-h">
        <div className="lm-memory-brief-head">
          <h2 id="lm-memory-brief-h" className="lm-memory-brief-title">
            {name}
          </h2>
          <Button label="선택 해제" size="sm" variant="ghost" onClick={() => setParams({case: null})} />
        </div>
        {brief.isPending ? (
          <LoadingRows rows={3} height={24} />
        ) : brief.isError ? (
          <ErrorState error={brief.error} onRetry={() => void brief.refetch()} feature="케이스 요약" compact />
        ) : (
          <Brief t={brief.data} />
        )}
      </section>

      <section className="lm-memory-sec" aria-labelledby="lm-memory-frags-h">
        <SectionTitle count={frags.data ? rows.length : undefined}>
          <span id="lm-memory-frags-h">이 케이스의 기억</span>
        </SectionTitle>
        <div className="lm-memory-case-filter">
          <SearchBox q={q} placeholder="이 케이스 안에서 찾기" />
          {type ? <Token size="sm" label={`종류: ${typeLabel(type)}`} onRemove={() => setParams({type: null})} /> : null}
        </div>
        {frags.isPending ? (
          <LoadingRows rows={4} height={64} />
        ) : frags.isError ? (
          <ErrorState error={frags.error} onRetry={() => void frags.refetch()} feature="기억 회상" compact />
        ) : rows.length === 0 ? (
          <p className="lm-memory-empty">{q || type ? '조건에 맞는 기억이 없어요' : '이 케이스에 남은 기억이 없어요'}</p>
        ) : (
          <div className="lm-rows">
            {rows.map((row) => (
              <MemoryRowView key={row.path} row={row} />
            ))}
          </div>
        )}
      </section>
    </>
  );
}

function Brief({t}: {t: CaseBrief}) {
  const phases = Array.isArray(t.phases) ? t.phases.filter(Boolean) : [];
  const next = Array.isArray(t.next_steps) ? t.next_steps.filter(Boolean) : [];
  const open = Array.isArray(t.open) ? t.open : [];
  const decisions = Array.isArray(t.decisions) ? t.decisions.filter(Boolean) : [];
  return (
    <div className="lm-memory-brief-body">
      <p className="lm-small lm-muted">
        기록 {fmtNumber(t.found ?? 0)}건{phases.length ? ` · ${phases.join(' → ')}` : ''}
      </p>
      {next.length ? <BriefList title="다음 단계" tone="next" items={next} /> : null}
      {open.length ? <BriefList title="미해결" tone="open" items={open.map((o) => `[${o?.status || 'open'}] ${o?.note ?? ''}`)} /> : null}
      {decisions.length ? <BriefList title="결정" items={decisions} /> : null}
      {!next.length && !open.length && !decisions.length ? <p className="lm-memory-empty">정리된 다음 단계나 결정은 아직 없어요</p> : null}
    </div>
  );
}

function BriefList({title, items, tone}: {title: string; items: string[]; tone?: 'next' | 'open'}) {
  return (
    <div className={`lm-memory-brief-sec${tone ? ` is-${tone}` : ''}`}>
      <h3 className="lm-memory-dsec-h">{title}</h3>
      <ul>
        {items.map((i, n) => (
          <li key={n}>{i}</li>
        ))}
      </ul>
    </div>
  );
}

function Skills() {
  const qc = useQueryClient();
  const notify = useNotify();
  const s = useQuery({queryKey: ['skills'], queryFn: () => api.skills()});
  const extract = useMutation({
    mutationFn: () => api.extractSkills(),
    onSuccess: async (r) => {
      notify.ok(skillsMessage(r.skills_written));
      await invalidateMemory(qc);
    },
    onError: (e) => notify.error(e, '스킬을 추출하지 못했어요'),
  });
  const rows = s.data?.skills ?? [];
  return (
    <section className="lm-memory-sec" aria-labelledby="lm-memory-skills-h">
      <SectionTitle
        count={s.data ? rows.length : undefined}
        action={
          <Button
            label="스킬 추출"
            size="sm"
            icon={<Icon icon={Wand2} />}
            isLoading={extract.isPending}
            onClick={() => extract.mutate()}
            tooltip="끝난 케이스에서 다시 쓸 절차를 뽑아요"
          />
        }
      >
        <span id="lm-memory-skills-h">스킬</span>
      </SectionTitle>
      {s.isPending ? (
        <LoadingRows rows={2} height={40} />
      ) : s.isError ? (
        <ErrorState error={s.error} onRetry={() => void s.refetch()} feature="스킬" compact />
      ) : rows.length === 0 ? (
        <p className="lm-memory-empty">스킬이 아직 없어요 · 끝난 케이스에서 추출돼요</p>
      ) : (
        <div className="lm-rows">
          {rows.map((r) => (
            <a key={r.path} className="lm-row lm-memory-row is-compact" href={noteHref(r.path)}>
              <span className="lm-memory-row-head">
                <span className="lm-row-title">{r.name || r.path}</span>
                {r.case ? <Token size="sm" label={r.case} /> : null}
              </span>
            </a>
          ))}
        </div>
      )}
    </section>
  );
}

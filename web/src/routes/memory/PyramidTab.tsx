/** 피라미드: persona (L3), scenes (L2), anchors, and the 통합하기 pass. */
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {ChevronRight, Flame, Layers} from 'lucide-react';
import {useMemo, useState} from 'react';
import {api} from '../../api/client';
import type {Scene} from '../../api/types';
import {navigate, noteHref} from '../../app/router';
import {ErrorState, LoadingRows, SectionTitle, useNotify} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {consolidateMessage, dedupeByPath, fromRecall, typeLabel} from './logic';
import {AnchorMark, MemoryRowView, invalidateMemory, openDetail} from './shared';

export function PyramidTab() {
  const qc = useQueryClient();
  const notify = useNotify();
  const consolidate = useMutation({
    mutationFn: () => api.consolidate(),
    onSuccess: async (r) => {
      notify.ok(consolidateMessage(r));
      await invalidateMemory(qc);
    },
    onError: (e) => notify.error(e, '통합하지 못했어요'),
  });

  return (
    <div className="lm-memory-pyramid">
      <div className="lm-memory-pyramid-head">
        <p className="lm-muted lm-memory-lede">
          에이전트가 남긴 낱기억(아톰)을 맥락별 장면으로 묶고, 장면에서 당신에 대한 요약(페르소나)을 만들어요. 페르소나와 앵커는 모든 세션 시작에 함께 전해져요.
        </p>
        <Button
          label={consolidate.isPending ? '통합하는 중…' : '통합하기'}
          variant="primary"
          icon={<Icon icon={Layers} />}
          isLoading={consolidate.isPending}
          onClick={() => consolidate.mutate()}
          tooltip="아톰 → 장면 → 페르소나로 승격해요"
        />
      </div>
      <div className="lm-memory-pyramid-grid">
        <div className="lm-memory-col">
          <Persona />
          <Anchors />
        </div>
        <div className="lm-memory-col">
          <Scenes />
        </div>
      </div>
    </div>
  );
}

function Persona() {
  const p = useQuery({queryKey: ['persona'], queryFn: () => api.persona()});
  const [open, setOpen] = useState(false);
  const body = p.data?.body ?? '';
  const long = body.length > 420;
  return (
    <section className="lm-memory-sec" aria-labelledby="lm-memory-persona-h">
      <SectionTitle>
        <span id="lm-memory-persona-h">페르소나</span>
        <span className="lm-memory-level">L3</span>
      </SectionTitle>
      {p.isPending ? (
        <LoadingRows rows={2} height={56} />
      ) : p.isError ? (
        <ErrorState error={p.error} onRetry={() => void p.refetch()} feature="페르소나" compact />
      ) : !p.data?.exists || !body.trim() ? (
        <p className="lm-memory-empty">아직 없어요 · ‘통합하기’로 만들 수 있어요</p>
      ) : (
        <div className="lm-memory-persona">
          <div className={`lm-memory-persona-body${long && !open ? ' is-clamped' : ''}`}>
            <NoteMarkdown source={body} density="compact" headingLevelStart={3} className="is-compact" />
          </div>
          <div className="lm-memory-persona-foot">
            {long ? <Button label={open ? '접기' : '전체 보기'} size="sm" variant="ghost" onClick={() => setOpen(!open)} /> : null}
            <Button label="노트로 열기" size="sm" variant="ghost" onClick={() => navigate(noteHref(p.data.path))} />
            <span className="lm-mono lm-small lm-muted lm-memory-path">{p.data.path}</span>
          </div>
        </div>
      )}
    </section>
  );
}

function Anchors() {
  const a = useQuery({queryKey: ['anchors'], queryFn: () => api.anchors()});
  const rows = a.data?.anchors ?? [];
  return (
    <section className="lm-memory-sec" aria-labelledby="lm-memory-anchors-h">
      <SectionTitle count={a.data ? rows.length : undefined}>
        <span id="lm-memory-anchors-h">앵커</span>
        <span className="lm-memory-level">고정 주입</span>
      </SectionTitle>
      {a.isPending ? (
        <LoadingRows rows={3} height={40} />
      ) : a.isError ? (
        <ErrorState error={a.error} onRetry={() => void a.refetch()} feature="앵커" compact />
      ) : rows.length === 0 ? (
        <p className="lm-memory-empty">고정된 기억이 없어요 · 기억을 열어 ‘앵커 고정’을 누르면 모든 세션에 함께 전해져요</p>
      ) : (
        <div className="lm-rows">
          {rows.map((r) => (
            <button key={r.path} type="button" className="lm-row lm-memory-row is-compact" onClick={() => openDetail(r.path)}>
              <span className="lm-memory-row-head">
                <AnchorMark />
                <span className="lm-row-title">{r.title || r.path}</span>
                {r.type ? <span className="lm-small lm-muted">{typeLabel(r.type)}</span> : null}
              </span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}

function Scenes() {
  const s = useQuery({queryKey: ['scenes'], queryFn: () => api.scenes()});
  const [sel, setSel] = useState<string | null>(null);
  const rows = s.data?.scenes ?? [];
  return (
    <section className="lm-memory-sec" aria-labelledby="lm-memory-scenes-h">
      <SectionTitle count={s.data ? rows.length : undefined}>
        <span id="lm-memory-scenes-h">장면</span>
        <span className="lm-memory-level">L2</span>
      </SectionTitle>
      {s.isPending ? (
        <LoadingRows rows={4} height={52} />
      ) : s.isError ? (
        <ErrorState error={s.error} onRetry={() => void s.refetch()} feature="장면" compact />
      ) : rows.length === 0 ? (
        <p className="lm-memory-empty">장면이 아직 없어요 · 기억이 쌓인 뒤 ‘통합하기’를 누르면 생겨요</p>
      ) : (
        <ul className="lm-rows lm-memory-ul lm-memory-scenes">
          {rows.map((sc) => (
            <SceneRow key={sc.path} scene={sc} open={sel === sc.path} onToggle={() => setSel(sel === sc.path ? null : sc.path)} />
          ))}
        </ul>
      )}
    </section>
  );
}

function SceneRow({scene, open, onToggle}: {scene: Scene; open: boolean; onToggle: () => void}) {
  const heat = typeof scene.heat === 'number' ? scene.heat : null;
  const id = `lm-memory-scene-${encodeURIComponent(scene.path)}`;
  return (
    <li className={`lm-memory-scene${open ? ' is-open' : ''}`}>
      <button type="button" className="lm-row lm-memory-row" aria-expanded={open} aria-controls={id} onClick={onToggle}>
        <span className="lm-memory-row-head">
          <ChevronRight className="lm-memory-chev" size={16} aria-hidden />
          <span className="lm-row-title">{scene.title}</span>
          {heat !== null ? (
            <span className={`lm-memory-heat${heat >= 5 ? ' is-hot' : ''}`} title={`최근 ${heat}번 다뤄졌어요`}>
              {heat >= 5 ? <Icon icon={Flame} size="xsm" /> : null}
              {heat}
            </span>
          ) : null}
        </span>
        {scene.summary ? <span className="lm-row-sub">{scene.summary}</span> : null}
      </button>
      {open ? <SceneAtoms id={id} scene={scene} /> : null}
    </li>
  );
}

/** Scenes carry no links to their atoms, so recall by the scene's title. */
function SceneAtoms({id, scene}: {id: string; scene: Scene}) {
  const r = useQuery({queryKey: ['recall', {q: scene.title, k: 20}], queryFn: () => api.recall({q: scene.title, k: 20})});
  const rows = useMemo(() => dedupeByPath((r.data?.results ?? []).map(fromRecall)).filter((x) => x.path !== scene.path), [r.data, scene.path]);
  return (
    <div id={id} className="lm-memory-scene-atoms">
      <div className="lm-memory-scene-bar">
        <span className="lm-small lm-muted">이 장면과 관련된 기억</span>
        <Button label="장면 노트 보기" size="sm" variant="ghost" onClick={() => openDetail(scene.path)} />
      </div>
      {r.isPending ? (
        <LoadingRows rows={3} height={48} />
      ) : r.isError ? (
        <ErrorState error={r.error} onRetry={() => void r.refetch()} feature="기억 회상" compact />
      ) : rows.length === 0 ? (
        <p className="lm-memory-empty">관련된 낱기억을 찾지 못했어요</p>
      ) : (
        <div className="lm-rows">
          {rows.map((row) => (
            <MemoryRowView key={row.path} row={row} />
          ))}
        </div>
      )}
    </div>
  );
}

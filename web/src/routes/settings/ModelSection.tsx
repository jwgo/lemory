import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Selector} from '@astryxdesign/core/Selector';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {Sparkles} from 'lucide-react';
import {useEffect, useRef, useState} from 'react';
import {ApiError, api} from '../../api/client';
import type {AssistantStatus} from '../../api/types';
import {CopyBlock} from '../../components/CopyBlock';
import {ErrorState, errorText, LoadingRows, useNotify} from '../../components/common';
import {useSystem} from '../../app/server';
import {ANSWER_MODELS, initialWarm, pickVoice, reduceWarm, VOICE_KEY, WARM_STAGES, type StageStatus, type WarmState} from './logic';
import {AnswerConnect} from './AnswerConnect';
import {Group, KV, SectionHead, StatusLine} from './parts';

const FALLBACK_SIZES = ['E4B', 'E2B'];

function readVoice(): string | null {
  try {
    return localStorage.getItem(VOICE_KEY);
  } catch {
    return null;
  }
}
function writeVoice(v: string) {
  try {
    localStorage.setItem(VOICE_KEY, v);
  } catch {
    /* private mode: keep it for this session only */
  }
}

export function ModelSection() {
  const qc = useQueryClient();
  const notify = useNotify();
  const config = useQuery({queryKey: ['config'], queryFn: api.config});
  const system = useSystem();
  const assistant = useQuery({queryKey: ['assistant'], queryFn: api.assistant, retry: false});

  const st: AssistantStatus | null = assistant.data ?? null;
  const unavailableReason = assistant.isError
    ? assistant.error instanceof ApiError && assistant.error.unavailable
      ? '이 서버에는 온디바이스 답변 기능이 없어요.'
      : errorText(assistant.error)
    : null;
  const available = Boolean(st?.available);
  const sizes = st?.sizes?.length ? st.sizes : FALLBACK_SIZES;
  const current = st?.size ?? 'E4B';
  const [switching, setSwitching] = useState<string | null>(null);

  async function switchModel(size: string) {
    if (!available || size === current || switching) return;
    setSwitching(size);
    try {
      await api.setModel(size);
      notify.ok(`답변 모델을 바꿨어요 · ${ANSWER_MODELS[size]?.name ?? size}`);
      await qc.invalidateQueries({queryKey: ['assistant']});
    } catch (e) {
      notify.error(e, '답변 모델을 바꾸지 못했어요');
    } finally {
      setSwitching(null);
    }
  }

  const ro = config.data?.readonly ?? {};
  const tun = config.data?.tunable ?? {};
  const sys = system.data;
  const provider = String(ro.provider ?? sys?.provider ?? tun.provider ?? '');
  const cloud = provider === 'gemini' || provider === 'openai';
  const llmModel = (ro.llm_model as string | null | undefined) ?? sys?.llm_model ?? null;
  const backend = String(tun.local_embed_backend ?? 'auto');
  const embedModel = String(ro.embed_model ?? sys?.embed_model ?? 'e5-small-ko-v2');
  const dim = Number(ro.embed_dim ?? sys?.embed_dim ?? 0) || (backend === 'llamacpp' ? 1024 : 384);
  const embedDetail = cloud ? `${dim}d · ${provider} 클라우드` : backend === 'llamacpp' ? `${dim}d · llama.cpp GPU` : `${dim}d · fastembed · 무컴파일`;
  const rerankOn = Boolean(ro.reranker ?? sys?.features?.reranker);
  const win = sys?.platform === 'win32';

  return (
    <>
      <SectionHead title="모델" intro="누가 답할지 고르고, 검색 모델을 확인해요. 임베딩·리랭커 설정은 검색 항목에서 바꿀 수 있어요." />

      <AnswerConnect />

      <Group title="온디바이스 답변 모델 (선택)" description="서버 없이 이 기기에서 바로 답하는 모델이에요. 바로 바뀌고 lemory.toml에 기록돼요.">
        {assistant.isPending ? (
          <LoadingRows rows={2} height={72} />
        ) : (
          <div className="lm-settings-picks" role="radiogroup" aria-label="답변 모델">
            {sizes.map((sz) => {
              const spec = ANSWER_MODELS[sz] ?? {name: sz, tag: '', specs: ''};
              const on = sz === current;
              return (
                <button
                  key={sz}
                  type="button"
                  role="radio"
                  aria-checked={on}
                  disabled={!available || switching !== null}
                  className={`lm-settings-pick${on ? ' is-on' : ''}`}
                  onClick={() => void switchModel(sz)}
                >
                  <span className="lm-settings-pick-top">
                    <span className="lm-settings-pick-name">{spec.name}</span>
                    {on ? <Badge variant="yellow" label="사용 중" /> : null}
                    {switching === sz ? <span className="lm-muted lm-small">바꾸는 중…</span> : null}
                  </span>
                  {spec.tag ? <span className="lm-settings-pick-tag">{spec.tag}</span> : null}
                  {spec.specs ? <span className="lm-settings-pick-specs">{spec.specs}</span> : null}
                </button>
              );
            })}
          </div>
        )}

        {assistant.isPending ? null : available ? (
          <StatusLine on label="llama.cpp GPU 준비됨" detail={st?.model ? <span className="lm-mono">{st.model}</span> : null} />
        ) : (
          <div className="lm-settings-install">
            <StatusLine on={false} warn label="미설치 · 검색·임베딩은 이것 없이도 동작해요" />
            {!win && (st?.reason || unavailableReason) ? <p className="lm-settings-help">{st?.reason || unavailableReason}</p> : null}
            {win ? (
              <p className="lm-settings-help">Windows에서는 이 설치에 C++ 컴파일러가 필요해요. 대신 위 '답변 연결'로 Ollama나 LM Studio를 쓰세요.</p>
            ) : (
              <div className="lm-copylist">
                <CopyBlock label="답변 모델 설치" text={'pip install "lemory[llama]"'} />
                <CopyBlock label="음성까지 쓰려면" text={'pip install "lemory[assistant]"'} />
              </div>
            )}
            <div>
              <Button size="sm" label="다시 확인" onClick={() => void assistant.refetch()} isLoading={assistant.isFetching} />
            </div>
          </div>
        )}

        {cloud ? (
          <p className="lm-settings-help">
            클라우드 키({provider})가 설정돼 있어 질문은 <b>{llmModel || provider}</b>로도 답할 수 있어요. 위 선택은 온디바이스(오프라인) 답변 모델이에요.
          </p>
        ) : null}
      </Group>

      <Group title="검색 모델" description="바꾸려면 검색 항목의 '임베딩 · 모델'을 조정하거나 .env / lemory.toml을 고친 뒤 다시 시작해요.">
        {config.isPending && system.isPending ? (
          <LoadingRows rows={4} height={22} />
        ) : !config.data && !sys ? (
          <ErrorState error={config.error ?? system.error} onRetry={() => void config.refetch()} compact />
        ) : (
          <KV
            items={[
              ['프로바이더', provider || '—'],
              ['LLM', llmModel ? <span className="lm-mono">{llmModel}</span> : <span className="lm-muted">없음</span>],
              [
                '임베딩',
                <span>
                  <span className="lm-mono">{embedModel}</span> <span className="lm-muted lm-small">{embedDetail}</span>
                </span>,
              ],
              [
                '리랭커',
                <span>
                  Qwen3-Reranker-0.6B{' '}
                  <span className={rerankOn ? 'lm-settings-on lm-small' : 'lm-muted lm-small'}>
                    {rerankOn ? '켜짐' : '꺼짐(기본) · 강한 임베더엔 측정상 도움 없음'}
                  </span>
                </span>,
              ],
            ]}
          />
        )}
      </Group>

      <VoiceGroup st={st} pending={assistant.isPending} />
    </>
  );
}

const STAGE_TEXT: Record<StageStatus, string> = {idle: '대기', loading: '준비 중', ready: '준비됨', skip: '건너뜀'};
const STAGE_DOT: Record<StageStatus, 'neutral' | 'accent' | 'success' | 'warning'> = {idle: 'neutral', loading: 'accent', ready: 'success', skip: 'warning'};

function VoiceGroup({st, pending}: {st: AssistantStatus | null; pending: boolean}) {
  const notify = useNotify();
  const voices = st?.voices ?? [];
  const [voice, setVoice] = useState<string>(() => readVoice() ?? '');
  const shown = pickVoice(voice || null, voices, st?.tts_voice ?? voices[0] ?? '');

  const [warm, setWarm] = useState<WarmState>(initialWarm);
  const [warming, setWarming] = useState(false);
  const [warmed, setWarmed] = useState(false);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);

  async function warmup() {
    const ac = new AbortController();
    abort.current?.abort();
    abort.current = ac;
    setWarming(true);
    setWarmed(false);
    setWarm(initialWarm());
    try {
      await api.warmup((f) => setWarm((s) => reduceWarm(s, f)), ac.signal);
      setWarmed(true);
    } catch (e) {
      if ((e as Error).name !== 'AbortError') notify.error(e, '모델을 준비하지 못했어요');
    } finally {
      if (abort.current === ac) setWarming(false);
    }
  }

  return (
    <Group title="음성" description="비서와 말로 대화할 때 쓰는 로컬 음성 인식(Whisper)과 음성 합성(Supertonic)이에요.">
      {pending ? (
        <LoadingRows rows={2} height={22} />
      ) : (
        <div className="lm-settings-statuslist">
          <StatusLine on={Boolean(st?.stt)} label="음성 인식 사용 가능" offLabel="음성 인식 없음" />
          <StatusLine on={Boolean(st?.tts)} label="음성 합성 사용 가능" offLabel="음성 합성 없음" />
        </div>
      )}

      {voices.length ? (
        <Selector
          label="목소리"
          description="질문 화면에서 답을 읽어 줄 때 이 목소리를 써요."
          options={voices}
          value={shown || undefined}
          placeholder="목소리 고르기"
          width={200}
          onChange={(v) => {
            if (!v) return;
            setVoice(v);
            writeVoice(v);
          }}
        />
      ) : null}

      <div className="lm-settings-warm">
        <div className="lm-settings-actions">
          <Button label="음성·답변 모델 준비" icon={<Icon icon={Sparkles} />} isLoading={warming} onClick={() => void warmup()} />
          {warming ? <Button variant="ghost" size="sm" label="그만두기" onClick={() => abort.current?.abort()} /> : null}
        </div>
        <p className="lm-settings-help">모델을 미리 불러와 첫 대화가 바로 시작되게 해요. 첫 실행은 모델 다운로드로 몇 분 걸릴 수 있어요.</p>
        {warming || warmed ? (
          <ul className="lm-settings-stages" aria-live="polite">
            {WARM_STAGES.map((s) => {
              const cur = warm[s.key] ?? {status: 'idle' as StageStatus};
              return (
                <li key={s.key}>
                  <StatusDot variant={STAGE_DOT[cur.status]} label={STAGE_TEXT[cur.status]} isPulsing={cur.status === 'loading'} />
                  <span className="lm-settings-stage-name">{s.label}</span>
                  <span className="lm-muted lm-small">{STAGE_TEXT[cur.status]}</span>
                  {cur.msg ? <span className="lm-settings-stage-msg">{cur.msg}</span> : null}
                </li>
              );
            })}
          </ul>
        ) : null}
      </div>
    </Group>
  );
}

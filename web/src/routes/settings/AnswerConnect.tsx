/**
 * 답변 연결: who answers 묻기. A keyless install shows search results only;
 * this connects an Ollama / LM Studio server (no key, no compiler) from the
 * console, tests it by listing its models (nothing is generated), and the
 * server applies it at once (PATCH /api/config rebuilds only the answer
 * client). API keys are never typed here: they go in the env file.
 */
import {Button} from '@astryxdesign/core/Button';
import {Selector} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {useState} from 'react';
import {api} from '../../api/client';
import type {AnswerProbe} from '../../api/types';
import {useSystem} from '../../app/server';
import {CopyBlock} from '../../components/CopyBlock';
import {useNotify} from '../../components/common';
import {Group, StatusLine} from './parts';

export const ANSWER_PRESETS = [
  {label: 'Ollama', url: 'http://127.0.0.1:11434/v1'},
  {label: 'LM Studio', url: 'http://127.0.0.1:1234/v1'},
] as const;

/** The model to preselect after a probe: the saved one when the server has it, else its first. */
export function pickModel(models: string[], saved: string | undefined): string {
  return saved && models.includes(saved) ? saved : (models[0] ?? '');
}

export function AnswerConnect() {
  const qc = useQueryClient();
  const notify = useNotify();
  const system = useSystem();
  const config = useQuery({queryKey: ['config'], queryFn: api.config});
  const tun = config.data?.tunable ?? {};
  const savedUrl = String(tun.openai_base_url ?? '');
  const savedModel = String(tun.openai_llm_model ?? '');

  const [url, setUrl] = useState<string | null>(null);
  const shownUrl = url ?? savedUrl;
  const [probe, setProbe] = useState<AnswerProbe | null>(null);
  const [testing, setTesting] = useState(false);
  const [model, setModel] = useState('');
  const [saving, setSaving] = useState(false);

  const sys = system.data;
  const answering = Boolean(sys?.features?.llm);
  const provider = sys?.llm_provider ?? '';
  const win = sys?.platform === 'win32';
  const envFile = win ? '%USERPROFILE%\\.lemory\\env' : '~/.lemory/env';

  async function test(target = shownUrl) {
    if (!target.trim()) return;
    setTesting(true);
    setProbe(null);
    try {
      const r = await api.probeAnswerServer(target.trim());
      setProbe(r);
      if (r.ok) setModel(pickModel(r.models, savedModel));
    } catch (e) {
      setProbe({ok: false, models: [], error: String((e as Error)?.message ?? e)});
    } finally {
      setTesting(false);
    }
  }

  async function save(patch: Record<string, string>, ok: string) {
    setSaving(true);
    try {
      const r = await api.patchConfig(patch);
      if (r.llm && !r.llm.available) notify.error(new Error(r.llm.detail ?? ''), '저장했지만 아직 답할 수 없어요');
      else notify.ok(ok);
      await Promise.all([qc.invalidateQueries({queryKey: ['system']}), qc.invalidateQueries({queryKey: ['config']})]);
    } catch (e) {
      notify.error(e, '저장하지 못했어요');
    } finally {
      setSaving(false);
    }
  }

  const connectedLocal = provider === 'openai' && Boolean(savedUrl);
  return (
    <Group
      title="답변 연결"
      description="묻기에 답할 모델이에요. 없으면 관련 노트만 보여 드려요. 키 없이 쓰려면 이 컴퓨터의 Ollama나 LM Studio를 연결하세요."
    >
      <StatusLine
        on={answering}
        label={`답변 켜짐 · ${(sys?.llm_model ?? provider).split(' @ ')[0]}`}
        offLabel="답변 모델 없음 · 지금은 검색 결과만 보여 드려요"
        warn={!answering}
      />

      <div className="lm-settings-connect">
        <TextInput
          label="로컬 서버 주소"
          description="OpenAI 호환 주소(끝이 /v1). 연결 시험은 모델 목록만 읽어요."
          value={shownUrl}
          placeholder={ANSWER_PRESETS[0].url}
          width="100%"
          onChange={(v) => {
            setUrl(v);
            setProbe(null);
          }}
          onEnter={() => void test()}
          status={probe ? (probe.ok ? {type: 'success', message: `연결됨 · 모델 ${probe.models.length}개`} : {type: 'error', message: probe.error ?? '연결하지 못했어요'}) : undefined}
        />
        <div className="lm-settings-actions">
          {ANSWER_PRESETS.map((p) => (
            <Button
              key={p.label}
              size="sm"
              variant="ghost"
              label={p.label}
              onClick={() => {
                setUrl(p.url);
                void test(p.url);
              }}
            />
          ))}
          <Button size="sm" label="연결 시험" isLoading={testing} isDisabled={!shownUrl.trim()} onClick={() => void test()} />
        </div>
        {probe?.ok ? (
          <div className="lm-settings-actions">
            <Selector label="모델" options={probe.models} value={model || undefined} width={260} onChange={(v) => v && setModel(v)} />
            <Button
              variant="primary"
              label="이 서버로 답하기"
              isLoading={saving}
              isDisabled={!model}
              onClick={() => void save({llm_provider: 'openai', openai_base_url: shownUrl.trim(), openai_llm_model: model}, `이제 ${model}이(가) 답해요`)}
            />
          </div>
        ) : null}
        {connectedLocal ? (
          <div>
            <Button size="sm" variant="ghost" label="로컬 서버 연결 끊기" isDisabled={saving} onClick={() => void save({llm_provider: 'auto', openai_base_url: ''}, '로컬 서버 연결을 끊었어요')} />
          </div>
        ) : null}
      </div>

      <p className="lm-settings-help">
        클라우드 모델(기본 Claude Haiku)을 쓰려면 키를 아래 파일에 넣고 서버를 다시 시작하세요. 키는 보안상 이 화면에 입력받지 않아요.
      </p>
      <div className="lm-copylist">
        <CopyBlock label={envFile} text="ANTHROPIC_API_KEY=여기에-키" />
      </div>
    </Group>
  );
}

/**
 * Guided first run (contract §5). Six short steps, skippable, remembered in
 * localStorage, re-openable from 설정 and the palette. Every step renders on
 * an empty vault, mid-index, without embeddings, without an LLM, and on an
 * older server that lacks the onboarding fields.
 */
import {Banner} from '@astryxdesign/core/Banner';
import {Button} from '@astryxdesign/core/Button';
import {Dialog} from '@astryxdesign/core/Dialog';
import {Heading} from '@astryxdesign/core/Heading';
import {Icon} from '@astryxdesign/core/Icon';
import {ProgressBar} from '@astryxdesign/core/ProgressBar';
import {Text} from '@astryxdesign/core/Text';
import {TextInput} from '@astryxdesign/core/TextInput';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {Check, FileUp, FolderOpen, MessageCircle, PenLine, Plug, Search, Sparkles} from 'lucide-react';
import {useEffect, useState, type ComponentType, type ReactNode} from 'react';
import {api} from '../api/client';
import type {Onboarding as OnboardingInfo} from '../api/types';
import {CopyBlock, mcpCommands} from '../components/CopyBlock';
import {useNotify} from '../components/common';
import {duration, fmtNumber} from '../lib/dates';
import {LemonMark} from './LemonMark';
import {captureText} from './QuickCapture';
import {href, navigate} from './router';
import {useIndexProgress, useSystem} from './server';
import {markOnboarded} from './onboardingState';

const STEPS: Array<{key: string; title: string; icon: ComponentType}> = [
  {key: 'vault', title: '볼트 확인', icon: FolderOpen},
  {key: 'index', title: '색인', icon: Sparkles},
  {key: 'model', title: '검색 모델', icon: Search},
  {key: 'import', title: '가져오기', icon: FileUp},
  {key: 'ai', title: 'AI 연결', icon: Plug},
  {key: 'ask', title: '첫 질문', icon: MessageCircle},
];

const EXAMPLES = ['이번 주에 정한 일은?', '전세 보증금 관련 메모', '최근에 읽은 책 정리해 줘'];

export function OnboardingDialog({isOpen, onOpenChange}: {isOpen: boolean; onOpenChange: (o: boolean) => void}) {
  const [step, setStep] = useState(0);
  const sys = useSystem();
  const ov = useQuery({queryKey: ['overview'], queryFn: api.overview, enabled: isOpen});
  const progress = useIndexProgress();
  const ob: OnboardingInfo | undefined = sys.data?.onboarding;
  useEffect(() => {
    if (isOpen) setStep(0);
  }, [isOpen]);

  const finish = (to?: string) => {
    markOnboarded();
    onOpenChange(false);
    if (to) navigate(to);
  };
  const last = step === STEPS.length - 1;
  const vault = sys.data?.vault ?? ov.data?.vault ?? null;
  const docs = ov.data?.documents ?? progress?.total ?? 0;

  let body: ReactNode = null;
  switch (STEPS[step].key) {
    case 'vault':
      body = (
        <>
          <Heading level={2}>안녕하세요. 이 볼트를 함께 기억할게요</Heading>
          <Text color="secondary" display="block">
            Lemory는 이 폴더의 마크다운 노트를 읽고, 찾고, 답할 수 있게 정리합니다. 파일은 그대로 두고 이 컴퓨터 안에서만 일해요.
          </Text>
          <dl className="lm-kv">
            <dt>볼트</dt>
            <dd className="lm-mono">{vault ?? '확인 중…'}</dd>
            <dt>노트</dt>
            <dd>{ov.data ? `${fmtNumber(docs)}개` : '세는 중…'}</dd>
          </dl>
          {ob?.vault_ok === false ? (
            <Banner status="warning" title="볼트 폴더를 읽을 수 없어요" description="경로가 맞는지, 폴더 권한이 있는지 확인한 뒤 lemory를 다시 시작해 주세요." />
          ) : ob?.vault_empty || (ov.data && ov.data.documents === 0) ? (
            <Banner status="info" title="아직 비어 있는 볼트예요" description="괜찮아요. 몇 단계 뒤에 카카오톡 대화나 한글 문서를 가져오거나, 한 줄 기록으로 시작할 수 있어요." />
          ) : null}
        </>
      );
      break;
    case 'index': {
      const indexing = progress?.state === 'indexing';
      body = (
        <>
          <Heading level={2}>{indexing ? '노트를 색인하는 중이에요' : progress?.state === 'error' ? '색인 중에 문제가 있었어요' : '색인이 준비됐어요'}</Heading>
          <Text color="secondary" display="block">
            색인은 뒤에서 조용히 진행돼요. 기다리지 않아도 지금 바로 다른 화면을 써도 됩니다.
          </Text>
          {indexing ? (
            <div className="lm-progress-block">
              <ProgressBar label="색인 진행률" value={progress?.percent ?? 0} hasValueLabel isIndeterminate={!progress?.total} />
              <Text type="supporting" color="secondary">
                {progress?.message ?? '준비 중…'}
                {progress?.eta_seconds ? ` · 약 ${duration(progress.eta_seconds)} 남음` : ''}
              </Text>
            </div>
          ) : progress?.state === 'error' ? (
            <Banner status="warning" title="일부 노트를 색인하지 못했어요" description={progress.error ?? '설정 › 볼트에서 다시 색인할 수 있어요.'} />
          ) : (
            <dl className="lm-kv">
              <dt>노트</dt>
              <dd>{fmtNumber(ov.data?.documents)}개</dd>
              <dt>조각</dt>
              <dd>{fmtNumber(ov.data?.chunks)}개</dd>
              <dt>연결</dt>
              <dd>{fmtNumber(ov.data?.links)}개</dd>
            </dl>
          )}
        </>
      );
      break;
    }
    case 'model': {
      const st = ob?.embeddings ?? 'ready';
      const copy: Record<string, [string, string, 'success' | 'info' | 'warning']> = {
        ready: ['의미 검색이 준비됐어요', '단어가 달라도 뜻이 비슷한 노트를 찾아요. 모든 계산은 이 컴퓨터에서 해요.', 'success'],
        downloading: ['검색 모델을 내려받는 중이에요', '처음 한 번만 받아요. 그동안에도 키워드·링크 검색은 바로 돼요. 다 받으면 의미 검색이 자동으로 켜져요.', 'info'],
        unavailable: ['검색 모델을 아직 받지 못했어요', '인터넷 연결이나 프록시 때문일 수 있어요. 키워드·링크 검색은 정상이고, 연결되면 자동으로 다시 시도해요.', 'warning'],
        disabled: ['의미 검색이 꺼져 있어요', '키워드·링크 검색으로 동작해요. 설정에서 언제든 켤 수 있어요.', 'info'],
      };
      const [title, desc, status] = copy[st] ?? copy.ready;
      body = (
        <>
          <Heading level={2}>검색은 이미 동작해요</Heading>
          <Banner status={status} title={title} description={ob?.embeddings_detail ? `${desc} (${ob.embeddings_detail})` : desc} />
          <Text color="secondary" display="block">
            답변 모델: {ob?.llm === 'ready' ? '연결됨 · 근거를 단 답변을 만들어요' : '없음 · 질문하면 관련 노트를 찾아 보여 드려요'}
          </Text>
          {ob?.llm === 'none' && ob.llm_hint ? <Text type="supporting" color="secondary">{ob.llm_hint}</Text> : null}
        </>
      );
      break;
    }
    case 'import':
      body = <ImportStep onDone={() => setStep(step + 1)} close={() => finish()} />;
      break;
    case 'ai':
      body = (
        <>
          <Heading level={2}>쓰는 AI에 기억을 연결하세요</Heading>
          <Text color="secondary" display="block">
            터미널에 붙여 넣으면 Claude·Cursor 같은 AI가 이 볼트를 기억으로 씁니다. 무엇을 읽고 썼는지는 기억 › 활동에서 볼 수 있어요.
          </Text>
          <div className="lm-copylist">
            {mcpCommands(vault).slice(0, 3).map((c) => (
              <CopyBlock key={c.label} label={c.label} text={c.text} />
            ))}
          </div>
        </>
      );
      break;
    case 'ask':
      body = <AskStep onAsk={(q) => finish(href('ask', '', {q}))} />;
      break;
  }

  return (
    <Dialog isOpen={isOpen} onOpenChange={(o) => (o ? onOpenChange(true) : finish())} width={720} purpose="form" padding={0}>
      <div className="lm-onb">
        <nav className="lm-onb-steps" aria-label="처음 설정 단계">
          <div className="lm-onb-brand">
            <LemonMark size={28} />
            <span>처음 시작하기</span>
          </div>
          <ol>
            {STEPS.map((s, i) => (
              <li key={s.key}>
                <button type="button" className={i === step ? 'is-current' : i < step ? 'is-done' : ''} aria-current={i === step ? 'step' : undefined} onClick={() => setStep(i)}>
                  <span className="lm-onb-dot">{i < step ? <Check size={14} aria-hidden /> : i + 1}</span>
                  {s.title}
                </button>
              </li>
            ))}
          </ol>
        </nav>
        <section className="lm-onb-body" aria-live="polite">
          <div className="lm-onb-content" key={step}>
            {body}
          </div>
          <footer className="lm-onb-foot">
            <Button label="건너뛰기" variant="ghost" onClick={() => finish()} />
            <div className="lm-onb-foot-end">
              {step > 0 ? <Button label="이전" onClick={() => setStep(step - 1)} /> : null}
              {last ? (
                <Button label="시작하기" variant="primary" onClick={() => finish(href('today'))} />
              ) : (
                <Button label="다음" variant="primary" onClick={() => setStep(step + 1)} />
              )}
            </div>
          </footer>
        </section>
      </div>
    </Dialog>
  );
}

function ImportStep({onDone, close}: {onDone: () => void; close: () => void}) {
  const [text, setText] = useState('');
  const [busy, setBusy] = useState(false);
  const notify = useNotify();
  const qc = useQueryClient();
  const save = async () => {
    if (!text.trim()) return;
    setBusy(true);
    try {
      const r = await captureText(text);
      setText('');
      qc.invalidateQueries();
      notify.ok(`첫 기록을 받은함에 담았어요 · ${r.title}`);
      onDone();
    } catch (e) {
      notify.error(e, '기록하지 못했어요');
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <Heading level={2}>가지고 있는 기록을 가져와요</Heading>
      <Text color="secondary" display="block">
        모두 받은함으로 들어와요. 정리는 나중에 천천히 해도 됩니다.
      </Text>
      <div className="lm-import-grid">
        <button type="button" className="lm-import-tile" onClick={() => { close(); navigate(href('inbox', '', {import: 'kakao'})); }}>
          <Icon icon={MessageCircle} />
          <strong>카카오톡 대화</strong>
          <span>내보낸 .txt · .csv 파일</span>
        </button>
        <button type="button" className="lm-import-tile" onClick={() => { close(); navigate(href('inbox', '', {import: 'file'})); }}>
          <Icon icon={FileUp} />
          <strong>한글 · 텍스트 문서</strong>
          <span>.hwpx · .hwp · .md · .txt</span>
        </button>
        <div className="lm-import-tile is-static">
          <Icon icon={FolderOpen} />
          <strong>옵시디언 볼트</strong>
          <span>이미 쓰던 볼트라면 그대로 두세요. 바뀌는 대로 실시간 반영돼요.</span>
        </div>
      </div>
      <div className="lm-inline-capture">
        <TextInput label="한 줄 기록해 보기" value={text} onChange={setText} onEnter={save} placeholder="예: 내일 10시 치과 예약" startIcon={PenLine} />
        <Button label="담기" onClick={save} isLoading={busy} isDisabled={!text.trim()} />
      </div>
    </>
  );
}

function AskStep({onAsk}: {onAsk: (q: string) => void}) {
  const [q, setQ] = useState('');
  return (
    <>
      <Heading level={2}>이제 물어보세요</Heading>
      <Text color="secondary" display="block">
        검색어도, 문장 그대로의 질문도 좋아요. 답변 모델이 없으면 관련 노트를 근거와 함께 보여 드려요.
      </Text>
      <TextInput label="첫 질문" isLabelHidden value={q} onChange={setQ} onEnter={() => q.trim() && onAsk(q.trim())} placeholder="무엇이 궁금하세요?" startIcon={Sparkles} hasAutoFocus />
      <div className="lm-chips">
        {EXAMPLES.map((e) => (
          <button key={e} type="button" className="lm-chip" onClick={() => onAsk(e)}>
            {e}
          </button>
        ))}
      </div>
    </>
  );
}

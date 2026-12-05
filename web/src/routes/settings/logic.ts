/** Pure helpers for the settings screen (tested in logic.test.ts). */
import type {IndexPlan, IndexReport, Tunables} from '../../api/types';

export const SECTIONS = [
  {key: 'vault', label: '볼트'},
  {key: 'model', label: '모델'},
  {key: 'search', label: '검색'},
  {key: 'ai', label: '연결된 AI'},
  {key: 'display', label: '화면'},
  {key: 'about', label: '정보'},
] as const;
export type SectionKey = (typeof SECTIONS)[number]['key'];

export function parseSection(v: string | null | undefined): SectionKey {
  return SECTIONS.some((s) => s.key === v) ? (v as SectionKey) : 'vault';
}

// ------------------------------------------------------------------ tunables

/** `num`: a number the metadata does not describe (int or float unknown; the server coerces). */
export type SettingType = 'bool' | 'select' | 'int' | 'float' | 'num' | 'str';
export interface SettingMeta {
  key: string;
  name: string;
  desc: string;
  type: SettingType;
  options?: string[];
}
export interface SettingGroup {
  title: string;
  /** A warning shown next to the group title. */
  flag?: string;
  note?: string;
  rows: SettingMeta[];
}

const row = (key: string, name: string, desc: string, type: SettingType, options?: string[]): SettingMeta => ({key, name, desc, type, options});

/** Mirrors SETTINGS_META in the legacy console (src/lemory/interfaces/console/app.js). */
export const SETTINGS_META: SettingGroup[] = [
  {
    title: '임베딩 · 모델',
    flag: '저장 후 재시작 + 재색인 필요',
    note: '벡터 공간이 바뀝니다',
    rows: [
      row('provider', '프로바이더', 'auto: 키 있으면 클라우드·없으면 로컬 / local: 로컬 임베딩(키 불필요) / gemini·openai: API 키 필요(.env)', 'select', ['auto', 'local', 'gemini', 'openai']),
      row('local_embed_backend', '로컬 임베더', 'auto: e5-small-ko-v2(384d, 측정상 최강·기본) / fastembed: 동일 e5-small-ko-v2 / llamacpp: 1024d Harrier 옵션 (lemory[llama])', 'select', ['auto', 'fastembed', 'llamacpp']),
    ],
  },
  {
    title: '검색 품질',
    rows: [
      row('graph_expansion', '그래프 확장', '위키링크·언급 그래프로 1-hop 확장해 멀티홉 질문에 답합니다', 'bool'),
      row('memory_approval', 'AI 쓰기 승인제', 'AI가 쓴 기억을 사람이 승인해야 검색에 편입됩니다 (복습 › 승인에서 확인)', 'bool'),
      row('auto_consolidate', '피라미드 자동 통합', '서버가 켜져 있는 동안, 새 기억이 몇 분 조용해지면 장면·페르소나로 자동 승격합니다 (LLM 호출 발생)', 'bool'),
      row('proxy_capture', '프록시 대화 캡처', '/v1 메모리 프록시를 지나간 대화를 chats/proxy/ 세션 노트로 저장합니다', 'bool'),
      row('git_autocommit', 'AI 쓰기 git 체크포인트', '볼트가 git 저장소면 AI가 쓴 노트마다 자동 커밋 · diff·되돌리기가 git 히스토리에 남아요', 'bool'),
      row('semantic_links', '시맨틱 폴백 링크', '링크 없는 노트에 유사도 엣지 부여 · 실측에서 이득 없음이 확인돼 기본 꺼짐 (BENCHMARKS §12c)', 'bool'),
      row('context_neighbors', '이웃 청크 복원', '랭킹 확정 후 앞뒤 청크의 꼬리/머리를 붙여 잘린 전제·주의를 복원 (Cerebras KB 방식) · 검색 지표엔 영향 없음', 'bool'),
      row('usage_prior', '사용 이력 부스트', '자주 인용/열람한 노트가 동점을 이깁니다 (0=끔, 0.05-0.15 권장)', 'float'),
      row('default_scope', '기본 검색 범위', '예: folder:프로젝트A tag:업무 · 명시 연산자 없는 모든 질의에 적용, scope:all 로 1회 해제, 비우면 전체', 'str'),
      row('answer_n_ctx', '답변 모델 컨텍스트(토큰)', '온디바이스 답변 창 크기. 작을수록 메모리·지연 절감(RAM 부족 시 낮추기), 클수록 근거 노트를 더 많이 담음. 기본 4096', 'int'),
      row('answer_gpu_layers', '답변 모델 GPU 레이어', '-1=전부 GPU(Metal/CUDA) · 0=CPU 전용 · N=부분 오프로드(통합메모리/VRAM 부족 시)', 'int'),
      row('event_log', '미들웨어 타임라인', '질의·AI 쓰기 기록 (이 기기 SQLite에만 저장, 외부 전송 없음)', 'bool'),
      row('graph_alpha', '그래프 강도', '이웃 노트 점수 계수 · 높을수록 연결 노트가 잘 올라옵니다', 'float'),
      row('graph_sim_floor', '그래프 유사도 하한', '질의와 이 유사도 미만인 이웃은 무시 (노이즈 차단)', 'float'),
      row('title_boost', '제목 부스트', '질의가 노트 제목과 겹치면 가산점', 'float'),
      row('per_doc_cap', '노트당 결과 상한', '한 노트가 결과를 독점하지 않게 다양성 확보', 'int'),
      row('k_vector', '벡터 후보 수', '융합 전 벡터 검색이 뽑는 후보 개수', 'int'),
      row('k_bm25', 'BM25 후보 수', '융합 전 키워드 검색이 뽑는 후보 개수', 'int'),
    ],
  },
  {
    title: '질의 처리',
    rows: [
      row('typo_correction', '오타 보정', '볼트 어휘 기반 로컬 did-you-mean (API 호출 없음)', 'bool'),
      row('query_expansion', '질의 확장', 'LLM으로 질의 변형 생성 · 질의당 LLM 1회 소모', 'bool'),
      row('rerank', 'LLM 리랭크', '상위 후보를 LLM으로 재채점 · 정밀도↑ 지연↑', 'bool'),
      row('recency_boost', '최신성 부스트', '시간성 질의("지난주 회의")에서 최근 노트 가중', 'float'),
      row('recency_half_life_days', '최신성 반감기(일)', '최신성 가중치가 절반이 되는 기간', 'float'),
    ],
  },
  {
    title: '답변 생성',
    rows: [
      row('context_style', '컨텍스트 스타일', 'full: 청크 원문 그대로 / compact: 팩트시트 압축', 'select', ['full', 'compact']),
      row('context_order', '증거 배열 순서', 'rank: 검색 점수순(기본) / curriculum: CDS식 매끄러운 궤적 순 · 실험적, KorQuAD A/B에서 이득 없음', 'select', ['rank', 'curriculum']),
      row('assistant_log_sessions', '비서 대화 기억', '비서와의 대화를 볼트의 세션 노트(chats/)로 자동 저장 · 오늘 말한 게 내일 검색됩니다. 노트는 직접 보고 지울 수 있어요', 'bool'),
    ],
  },
  {
    title: '색인',
    rows: [
      row('mention_links', '언급 링크', '위키링크가 없어도 제목 언급을 그래프 간선으로', 'bool'),
      row('enrich_entities', 'LLM 개체 추출', 'cognee식 개체 그래프 보강 · LLM 쿼터 소모', 'bool'),
      row('chunk_chars', '청크 크기(자)', '재색인 후 적용', 'int'),
      row('chunk_overlap', '청크 겹침(자)', '재색인 후 적용', 'int'),
      row('chat_burst_chunking', '대화 버스트 청킹', '채팅 노트를 화자 버스트 단위로 색인 · 재색인 후 적용', 'bool'),
      row('informativeness_prior', '정보량 prior', '어휘 변별력 0인 에피소드 질문에서만 벡터 레그를 희소 내용으로 재정렬 (필러 대신 진짜 팩트) · 0이면 끔 (BENCHMARKS §7e)', 'float'),
    ],
  },
  {
    title: '폴더 · 일지',
    note: '이미 있는 노트는 옮기지 않아요',
    rows: [
      row('daily_folder', '일지 폴더', '날마다 쓰는 일지 노트가 들어갈 볼트 안 폴더', 'str'),
      row('daily_format', '일지 파일 이름', 'strftime 형식 · 예: %Y-%m-%d → 2026-12-04, %Y/%m/%d → 2026/12/04 (하위 폴더)', 'str'),
      row('inbox_folder', '받은함 폴더', '빠른 기록·가져오기가 먼저 들어가는 볼트 안 폴더', 'str'),
    ],
  },
];

/** Infer a control for a tunable the metadata does not describe. */
export function inferType(v: unknown): SettingType {
  if (typeof v === 'boolean') return 'bool';
  // 1.0 arrives as 1, so an integer-looking value may still be a float field
  if (typeof v === 'number') return 'num';
  return 'str';
}

/**
 * Groups to render for the tunables the server actually returned: metadata rows
 * the server lacks are dropped, unknown server keys land in a final "기타" group.
 */
export function buildGroups(tunable: Tunables): SettingGroup[] {
  const known = new Set<string>();
  const out: SettingGroup[] = [];
  for (const g of SETTINGS_META) {
    const rows = g.rows.filter((r) => {
      known.add(r.key);
      return r.key in tunable;
    });
    if (rows.length) out.push({...g, rows});
  }
  const extra = Object.keys(tunable)
    .filter((k) => !known.has(k))
    .sort()
    .map((k) => row(k, k, '', inferType(tunable[k])));
  if (extra.length) out.push({title: '기타', rows: extra});
  return out;
}

/** Options for a select, keeping an unexpected server value selectable. */
export function selectOptions(meta: SettingMeta, value: unknown): string[] {
  const opts = meta.options ?? [];
  const v = value === undefined || value === null ? '' : String(value);
  return v && !opts.includes(v) ? [...opts, v] : opts;
}

/** Keys whose current value differs from the saved one (legacy semantics). */
export function dirtyKeys(orig: Tunables, edits: Partial<Tunables>): string[] {
  return Object.keys(edits).filter((k) => k in orig && String(edits[k]) !== String(orig[k]));
}

export function onlyDirty(orig: Tunables, edits: Partial<Tunables>): Tunables {
  const out: Tunables = {};
  for (const k of dirtyKeys(orig, edits)) out[k] = edits[k] as string | number | boolean;
  return out;
}

/** Strip float noise from stepping (0.1 + 0.05). */
export function roundFloat(n: number): number {
  return Math.round(n * 1e6) / 1e6;
}

// ------------------------------------------------------------------ index

export function vectorIndexLabel(v: string | null | undefined): string {
  return v === 'ivf-int8' ? 'IVF-int8 (대규모 자동 전환)' : '정확 검색 (소규모 볼트 기본)';
}

export function planText(p: IndexPlan): string {
  return (
    `노트 ${p.to_process}개 · 청크 ${p.chunks_total}개 (임베딩 필요 ${p.embeds_needed}개) · 예상 시간 ${p.eta}` +
    (p.rate_measured ? '' : ' (기본값 추정 · 첫 실행 후 실측치로 보정됩니다)')
  );
}

export function reportText(r: IndexReport): string {
  const secs = typeof r.seconds === 'number' ? r.seconds.toFixed(1) : '0.0';
  return `색인 완료 · 추가 ${r.added ?? 0} · 수정 ${r.updated ?? 0} · 삭제 ${r.removed ?? 0} (${secs}초)`;
}

export const ACTIVITY_KIND: Record<string, string> = {startup: '시작', watch: '자동', manual: '수동'};

// ------------------------------------------------------------------ models

export const ANSWER_MODELS: Record<string, {name: string; tag: string; specs: string}> = {
  E4B: {name: 'Gemma 4 · E4B', tag: '기본 · 품질 우선', specs: '~4B(효율) · Q4_K_M ≈ 4.2 GB · 8K 컨텍스트'},
  E2B: {name: 'Gemma 4 · E2B', tag: '가벼움 · 저사양/8GB↓', specs: '~2B(효율) · Q4 ≈ 1.7 GB · 8K 컨텍스트'},
};

export type StageStatus = 'idle' | 'loading' | 'ready' | 'skip';
export interface StageState {
  status: StageStatus;
  msg?: string;
}
export type WarmState = Record<string, StageState>;
export const WARM_STAGES = [
  {key: 'brain', label: '답변 모델'},
  {key: 'stt', label: '음성 인식'},
  {key: 'tts', label: '음성 합성'},
] as const;

export function initialWarm(): WarmState {
  return Object.fromEntries(WARM_STAGES.map((s) => [s.key, {status: 'idle' as StageStatus}]));
}

/** Fold one warm-up SSE frame into the per-stage state. The final `{stage:'done'}` is ignored. */
export function reduceWarm(s: WarmState, f: {stage?: string; status?: string; msg?: string}): WarmState {
  if (!f.stage || f.stage === 'done') return s;
  const st = f.status === 'loading' || f.status === 'ready' || f.status === 'skip' ? f.status : null;
  if (!st) return s;
  return {...s, [f.stage]: {status: st, msg: f.msg}};
}

// ------------------------------------------------------------------ voice

export const VOICE_KEY = 'lemory.voice';

/** Stored voice (raw string, or a JSON-quoted one) if it is still offered, else the server default. */
export function pickVoice(stored: string | null, voices: string[], fallback: string): string {
  let v = stored;
  if (v && v.startsWith('"')) {
    try {
      v = JSON.parse(v) as string;
    } catch {
      /* keep raw */
    }
  }
  const match = (x: string | null | undefined) => (x ? voices.find((o) => o.toLowerCase() === x.toLowerCase()) : undefined);
  return match(v) ?? match(fallback) ?? voices[0] ?? fallback;
}

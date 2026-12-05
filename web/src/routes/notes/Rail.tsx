/** Right rail of an open note: 연결 · 그래프 · 속성 · AI 시야. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Skeleton} from '@astryxdesign/core/Skeleton';
import {Switch} from '@astryxdesign/core/Switch';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {useQuery} from '@tanstack/react-query';
import {lazy, Suspense, useCallback, useMemo, useState, type ReactNode} from 'react';
import {api, ApiError} from '../../api/client';
import type {NoteDetail} from '../../api/types';
import {readJSON, writeJSON} from '../../app/prefs';
import {href, navigate, noteHref} from '../../app/router';
import {ErrorState, Highlighted, LoadingRows, RelTime, SectionTitle, useNotify} from '../../components/common';
import {copyText} from '../../components/CopyBlock';
import {absTime, fmtNumber, relTime} from '../../lib/dates';
import {splitFrontmatter, taskStats} from '../../lib/obsidian';
import {notIndexed} from './hooks';
import {folderOf, subHeading, textStats} from './logic';

const LocalGraph = lazy(() => import('../graph/LocalGraph'));

export type RailTab = 'links' | 'graph' | 'info' | 'agent';
const TAB_KEY = 'lemory.notes.railTab';
const TABS: Array<[RailTab, string]> = [
  ['links', '연결'],
  ['graph', '그래프'],
  ['info', '속성'],
  ['agent', 'AI 시야'],
];

function NotIndexed() {
  return <p className="lm-notes-quiet">아직 색인되지 않은 노트예요. 저장하고 잠시 뒤에 다시 보면 채워져요.</p>;
}

const KIND_LABEL: Record<string, string> = {wiki: '링크', mention: '언급', entity: '개체'};

function LinksTab({path, detail}: {path: string; detail: NoteDetail | undefined}) {
  const mentions = useQuery({queryKey: ['mentions', path], queryFn: () => api.mentions(path), staleTime: 30_000});
  const related = useQuery({queryKey: ['related', path], queryFn: () => api.related(path, 8), staleTime: 60_000});
  const out = detail?.links_out ?? [];

  let back: ReactNode;
  if (mentions.isPending) back = <LoadingRows rows={3} height={48} />;
  else if (mentions.isError) {
    // older server: fall back to the plain backlink list of /api/note
    if (mentions.error instanceof ApiError && mentions.error.unavailable && detail) {
      back = detail.links_in.length ? (
        <ul className="lm-notes-linklist">
          {detail.links_in.map((l) => (
            <li key={l.path}>
              <a href={noteHref(l.path)}>{l.title}</a> <span className="lm-muted lm-small">{KIND_LABEL[l.kind] ?? l.kind}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="lm-notes-quiet">이 노트를 가리키는 노트가 아직 없어요.</p>
      );
    } else if (notIndexed(mentions.error)) back = <NotIndexed />;
    else back = <ErrorState error={mentions.error} onRetry={() => void mentions.refetch()} feature="백링크" compact />;
  } else {
    const m = mentions.data;
    back = (
      <>
        <section className="lm-notes-railsec">
          <SectionTitle count={m.backlinks.length}>백링크</SectionTitle>
          {m.backlinks.length ? (
            <ul className="lm-notes-mentions">
              {m.backlinks.map((b) => (
                <li key={b.path}>
                  <a href={noteHref(b.path)} className="lm-notes-mention-title">
                    {b.title}
                  </a>
                  <span className="lm-muted lm-small"> · {b.kind === 'wiki' ? '링크' : '언급'}</span>
                  {b.snippets.map((s, i) => (
                    <Highlighted key={i} text={s} className="lm-notes-snippet" />
                  ))}
                </li>
              ))}
            </ul>
          ) : (
            <p className="lm-notes-quiet">이 노트를 [[링크]]한 노트가 아직 없어요.</p>
          )}
        </section>
        <section className="lm-notes-railsec">
          <SectionTitle count={m.unlinked.length}>링크 없이 언급한 곳</SectionTitle>
          {m.unlinked.length ? (
            <ul className="lm-notes-mentions">
              {m.unlinked.map((b) => (
                <li key={b.path}>
                  <a href={noteHref(b.path)} className="lm-notes-mention-title">
                    {b.title}
                  </a>
                  {b.snippets.map((s, i) => (
                    <Highlighted key={i} text={s} className="lm-notes-snippet" />
                  ))}
                </li>
              ))}
            </ul>
          ) : (
            <p className="lm-notes-quiet">제목이 링크 없이 나온 곳은 없어요.</p>
          )}
        </section>
      </>
    );
  }

  return (
    <div className="lm-notes-railbody">
      {back}
      <section className="lm-notes-railsec">
        <SectionTitle count={out.length}>나가는 링크</SectionTitle>
        {out.length ? (
          <ul className="lm-notes-linklist">
            {out.map((l) => (
              <li key={`${l.path}-${l.kind}`}>
                <a href={noteHref(l.path)}>{l.title}</a> <span className="lm-muted lm-small">{KIND_LABEL[l.kind] ?? l.kind}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="lm-notes-quiet">{detail ? '이 노트에서 나가는 링크가 없어요.' : '색인되면 보여요.'}</p>
        )}
      </section>
      <section className="lm-notes-railsec">
        <SectionTitle>비슷한 노트</SectionTitle>
        {related.isPending ? (
          <LoadingRows rows={3} height={24} />
        ) : related.isError ? (
          notIndexed(related.error) || (related.error instanceof ApiError && related.error.status === 400) ? (
            <NotIndexed />
          ) : (
            <ErrorState error={related.error} onRetry={() => void related.refetch()} feature="비슷한 노트" compact />
          )
        ) : related.data.length ? (
          <ul className="lm-notes-linklist">
            {related.data.map((r) => (
              <li key={r.path}>
                <a href={noteHref(r.path)}>{r.title}</a> <span className="lm-muted lm-small">{Math.round(r.score * 100)}%</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="lm-notes-quiet">내용이 비슷한 노트를 아직 못 찾았어요.</p>
        )}
      </section>
    </div>
  );
}

/** "다음 복습 3일 후" for a tracked note's due time (epoch seconds). */
function dueLabel(due: number | null | undefined): string {
  if (!due) return '복습 목록에 들어 있어요';
  return due * 1000 <= Date.now() ? '지금 복습할 차례예요' : `다음 복습 ${relTime(due)}`;
}

function InfoTab({path, content, detail, detailError, onTrack}: {path: string; content: string; detail: NoteDetail | undefined; detailError: unknown; onTrack: () => Promise<void>}) {
  const notify = useNotify();
  const body = useMemo(() => splitFrontmatter(content).body, [content]);
  const stats = useMemo(() => textStats(body), [body]);
  const tasks = useMemo(() => taskStats(body), [body]);
  const [chunksOpen, setChunksOpen] = useState(false);
  const folder = folderOf(path);
  return (
    <div className="lm-notes-railbody">
      <dl className="lm-kv lm-notes-kv">
        <dt>경로</dt>
        <dd>
          <button type="button" className="lm-notes-copy lm-mono" onClick={() => void copyText(path).then(() => notify.ok('경로를 복사했어요'))} title="눌러서 복사">
            {path}
          </button>
        </dd>
        <dt>폴더</dt>
        <dd>{folder ? <a href={href('notes', '', {folder})}>{folder}</a> : '볼트 맨 위'}</dd>
        {detail?.tags.length ? (
          <>
            <dt>태그</dt>
            <dd className="lm-notes-kv-tags">
              {detail.tags.map((t) => (
                <a key={t} className="lm-tag" href={href('notes', '', {tag: t})}>
                  #{t}
                </a>
              ))}
            </dd>
          </>
        ) : null}
        <dt>글자 수</dt>
        <dd>
          {fmtNumber(stats.chars)}자 · 낱말 {fmtNumber(stats.words)}개
        </dd>
        {tasks.open + tasks.done ? (
          <>
            <dt>할 일</dt>
            <dd>
              {tasks.done}/{tasks.open + tasks.done} 끝냄
            </dd>
          </>
        ) : null}
        {detail ? (
          <>
            <dt>고친 때</dt>
            <dd title={absTime(detail.mtime)}>
              <RelTime ts={detail.mtime} />
            </dd>
            <dt>색인한 때</dt>
            <dd title={absTime(detail.indexed_at)}>
              <RelTime ts={detail.indexed_at} />
            </dd>
            <dt>링크</dt>
            <dd>
              나감 {detail.links_out.length} · 들어옴 {detail.links_in.length}
            </dd>
            <dt>참조</dt>
            <dd>
              검색·질문에 {fmtNumber(detail.hits)}회
              {detail.hits ? (
                <>
                  {' '}
                  · 마지막 <RelTime ts={detail.last_hit} />
                </>
              ) : null}
            </dd>
          </>
        ) : null}
      </dl>
      {detailError && !notIndexed(detailError) ? <ErrorState error={detailError} compact /> : null}
      {!detail && notIndexed(detailError) ? <NotIndexed /> : null}
      <div className="lm-notes-railactions">
        {typeof detail?.tracked === 'boolean' ? (
          <Switch
            label="복습"
            size="sm"
            value={detail.tracked}
            description={detail.tracked ? dueLabel(detail.due) : '켜면 복습 화면에서 간격을 두고 다시 보여 드려요'}
            changeAction={() => onTrack()}
          />
        ) : (
          <Button label="복습에 넣기" size="sm" onClick={() => void onTrack()} tooltip="복습 화면에서 간격을 두고 다시 보여 드려요" />
        )}
      </div>
      {detail?.chunks.length ? (
        <section className="lm-notes-railsec">
          <SectionTitle count={detail.chunks.length}>색인된 조각</SectionTitle>
          <p className="lm-muted lm-small">검색과 질문은 노트를 이 조각 단위로 찾아요.</p>
          <ol className="lm-notes-chunks">
            {(chunksOpen ? detail.chunks : detail.chunks.slice(0, 3)).map((c, i) => {
              const h = subHeading(detail.title, c.heading);
              return (
                <li key={i}>
                  {h ? <span className="lm-notes-chunk-h">{h}</span> : null}
                  <span className="lm-notes-chunk-x">{c.text}</span>
                </li>
              );
            })}
          </ol>
          {detail.chunks.length > 3 ? (
            <button type="button" className="lm-notes-linkbtn" onClick={() => setChunksOpen(!chunksOpen)}>
              {chunksOpen ? '접기' : `${detail.chunks.length - 3}개 더 보기`}
            </button>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}

function AgentTab({path}: {path: string}) {
  const q = useQuery({queryKey: ['note_view', path], queryFn: () => api.noteView(path), staleTime: 30_000});
  if (q.isPending) return <div className="lm-notes-railbody"><LoadingRows rows={3} height={64} /></div>;
  if (q.isError)
    return <div className="lm-notes-railbody">{notIndexed(q.error) ? <NotIndexed /> : <ErrorState error={q.error} onRetry={() => void q.refetch()} feature="AI 시야" compact />}</div>;
  const lv = q.data.levels;
  const fullChars = (lv.full as {chars?: number}).chars;
  return (
    <div className="lm-notes-railbody">
      <p className="lm-muted lm-small">Claude 같은 AI가 MCP로 이 노트를 볼 때 단계마다 받는 내용이에요. 처음엔 짧게 훑고, 필요할 때만 더 깊이 읽어요.</p>
      <section className="lm-notes-level">
        <div className="lm-notes-level-h">
          <span>L0 · 한 줄 요약</span>
          <Badge label={`${fmtNumber(lv.abstract.tokens)} 토큰`} />
        </div>
        <p className="lm-notes-level-x">{lv.abstract.text || '비어 있어요'}</p>
      </section>
      <section className="lm-notes-level">
        <div className="lm-notes-level-h">
          <span>L1 · 개요</span>
          <Badge label={`${fmtNumber(lv.overview.tokens)} 토큰`} />
        </div>
        <p className="lm-notes-level-x">{lv.overview.text || '본문이 짧아서 개요 없이 바로 전문을 봐요.'}</p>
      </section>
      <section className="lm-notes-level">
        <div className="lm-notes-level-h">
          <span>L2 · 전문</span>
          <Badge label={`${fmtNumber(lv.full.tokens)} 토큰`} />
        </div>
        <p className="lm-muted lm-small">노트 전체{typeof fullChars === 'number' ? ` (${fmtNumber(fullChars)}자)` : ''}를 그대로 읽어요.</p>
      </section>
    </div>
  );
}

export function Rail({path, content, detail, detailError, onTrack}: {path: string; content: string; detail: NoteDetail | undefined; detailError: unknown; onTrack: () => Promise<void>}) {
  const [tab, setTabState] = useState<RailTab>(() => {
    const v = readJSON<unknown>(TAB_KEY, 'links');
    return TABS.some(([k]) => k === v) ? (v as RailTab) : 'links';
  });
  const setTab = (v: string) => {
    setTabState(v as RailTab);
    writeJSON(TAB_KEY, v);
  };
  const onOpen = useCallback((p: string) => navigate(noteHref(p)), []);
  return (
    <div className="lm-notes-rail-inner">
      <div className="lm-notes-railtabs">
        <TabList value={tab} onChange={setTab} size="sm" layout="fill" hasDivider>
          {TABS.map(([k, l]) => (
            <Tab key={k} value={k} label={l} panelId={`lm-notes-rail-${k}`} />
          ))}
        </TabList>
      </div>
      <div className="lm-notes-railpanel" role="tabpanel" id={`lm-notes-rail-${tab}`} aria-label={TABS.find(([k]) => k === tab)?.[1]}>
        {tab === 'links' ? <LinksTab path={path} detail={detail} /> : null}
        {tab === 'graph' ? (
          <div className="lm-notes-railbody">
            <Suspense fallback={<Skeleton height={280} radius={3} />}>
              <LocalGraph focus={path} onOpen={onOpen} height={280} />
            </Suspense>
          </div>
        ) : null}
        {tab === 'info' ? <InfoTab path={path} content={content} detail={detail} detailError={detailError} onTrack={onTrack} /> : null}
        {tab === 'agent' ? <AgentTab path={path} /> : null}
      </div>
    </div>
  );
}

/** The inspector drawer: one memory with its trail, provenance and links. */
import {Button} from '@astryxdesign/core/Button';
import {Drawer, DrawerHeader} from '@astryxdesign/core/Drawer';
import {EmptyState} from '@astryxdesign/core/EmptyState';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {useMutation, useQuery, useQueryClient} from '@tanstack/react-query';
import {ExternalLink, FileQuestion, Pin, PinOff, Trash2} from 'lucide-react';
import {useCallback, useMemo, useState, type ReactNode} from 'react';
import {ApiError, api} from '../../api/client';
import type {LinkRef} from '../../api/types';
import {navigate, noteHref} from '../../app/router';
import {ErrorState, LoadingRows, useNotify} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {formatDay} from '../../lib/dates';
import {firstHeading, resolveWikilink, splitFrontmatter} from '../../lib/obsidian';
import {basenameNoExt, fmDisplay, isTruthy, parseTrail, stripTitle, stripTrail, typeLabel} from './logic';
import {TypeToken, invalidateMemory, openDetail, useForget} from './shared';

interface View {
  path: string;
  title: string;
  type: string | null;
  frontmatter: Array<[string, unknown]>;
  body: string;
  revisions: Array<{date: string; text: string}>;
  provenance: {client: string | null; session: string | null; sources: Array<{path: string | null; title: string}>} | null;
  linksOut: LinkRef[];
  linksIn: LinkRef[];
  scenes: Array<{path: string; title: string}>;
  anchor: boolean;
  /** Why only the plain note is shown, if so. */
  degraded: 'not-memory' | 'old-server' | null;
}

export function MemoryDrawer({path, onClose}: {path: string | null; onClose: () => void}) {
  // keep the last path so the content stays during the closing slide
  const [last, setLast] = useState(path);
  if (path && path !== last) setLast(path);
  return (
    <Drawer
      isOpen={Boolean(path)}
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      label="기억 자세히 보기"
      side="end"
      width={480}
      padding={5}
      experimental={{isFullWidthOnMobile: true}}
    >
      {last ? <DrawerBody key={last} path={last} onClose={onClose} /> : null}
    </Drawer>
  );
}

function DrawerBody({path, onClose}: {path: string; onClose: () => void}) {
  const qc = useQueryClient();
  const notify = useNotify();
  const detail = useQuery({queryKey: ['memory', path], queryFn: () => api.memory(path)});
  const derr = detail.error;
  const wantRaw = derr instanceof ApiError && (derr.unavailable || derr.status === 404 || derr.status === 400);
  const raw = useQuery({queryKey: ['memory-raw', path], queryFn: () => api.raw(path), enabled: wantRaw});
  // links for notes that are not typed memories (scenes, skills, older servers)
  const note = useQuery({queryKey: ['memory-note', path], queryFn: () => api.note(path), enabled: wantRaw && raw.isSuccess, retry: false});

  const view = useMemo<View | null>(() => {
    if (detail.data) {
      const d = detail.data;
      const fm = d.frontmatter && typeof d.frontmatter === 'object' ? d.frontmatter : {};
      return {
        path: d.path || path,
        title: d.title || basenameNoExt(path),
        type: d.type || null,
        frontmatter: Object.entries(fm),
        body: stripTitle(typeof d.body === 'string' ? d.body : ''),
        revisions: Array.isArray(d.revisions) ? d.revisions : [],
        provenance: d.provenance ?? null,
        linksOut: Array.isArray(d.links_out) ? d.links_out : [],
        linksIn: Array.isArray(d.links_in) ? d.links_in : [],
        scenes: Array.isArray(d.scenes) ? d.scenes : [],
        anchor: isTruthy(fm.anchor),
        degraded: null,
      };
    }
    if (wantRaw && raw.data) {
      const fm = splitFrontmatter(raw.data.content ?? '');
      const props = fm.props ?? [];
      const get = (k: string) => props.find(([key]) => key === k)?.[1];
      const t = get('type');
      return {
        path,
        title: firstHeading(fm.body) ?? basenameNoExt(path),
        type: typeof t === 'string' && t ? t : null,
        frontmatter: props,
        body: stripTitle(fm.body),
        revisions: parseTrail(fm.body),
        provenance: null,
        linksOut: Array.isArray(note.data?.links_out) ? note.data.links_out : [],
        linksIn: Array.isArray(note.data?.links_in) ? note.data.links_in : [],
        scenes: [],
        anchor: isTruthy(get('anchor')),
        degraded: derr instanceof ApiError && derr.unavailable ? 'old-server' : 'not-memory',
      };
    }
    return null;
  }, [detail.data, raw.data, note.data, wantRaw, derr, path]);

  const anchor = useMutation({
    mutationFn: (on: boolean) => api.anchor(path, on),
    onSuccess: async (r) => {
      notify.ok(r.anchor ? '앵커로 고정했어요 · 모든 세션에 함께 전해져요' : '앵커 고정을 풀었어요');
      await invalidateMemory(qc);
    },
    onError: (e) => notify.error(e, '앵커를 바꾸지 못했어요'),
  });

  const forget = useForget(() => onClose());

  const known = useMemo(() => {
    if (!view) return [];
    return [...view.linksOut, ...(view.provenance?.sources ?? []), ...view.scenes]
      .filter((l): l is {path: string; title: string} => typeof l.path === 'string' && l.path !== '')
      .map((l) => ({path: l.path, title: l.title || basenameNoExt(l.path)}));
  }, [view]);
  const resolve = useCallback((target: string) => resolveWikilink(target, known)?.path ?? null, [known]);

  const close = <DrawerHeader title={view?.title ?? basenameNoExt(path)} subtitle={view ? <Subtitle view={view} /> : undefined} onOpenChange={(o) => !o && onClose()} />;

  let content: ReactNode;
  if (view) content = <DetailContent view={view} resolve={resolve} />;
  else if (detail.isPending || (wantRaw && raw.isPending)) content = <LoadingRows rows={6} height={28} />;
  else if (wantRaw && raw.error instanceof ApiError && raw.error.status === 404)
    content = (
      <EmptyState
        icon={<Icon icon={FileQuestion} size="lg" />}
        title="노트를 찾을 수 없어요"
        description="이미 잊었거나 다른 곳으로 옮겨진 것 같아요."
        actions={<Button label="닫기" onClick={onClose} />}
        isCompact
        headingLevel={2}
      />
    );
  else content = <ErrorState error={raw.error ?? detail.error} onRetry={() => void (wantRaw ? raw.refetch() : detail.refetch())} compact />;

  return (
    <>
      <Layout
        header={close}
        content={
          <LayoutContent label="기억 내용">
            <div className="lm-memory-drawer">{content}</div>
          </LayoutContent>
        }
        footer={
          view ? (
            <LayoutFooter hasDivider>
              <div className="lm-memory-drawer-actions">
                <Button
                  label={view.anchor ? '앵커 해제' : '앵커 고정'}
                  icon={<Icon icon={view.anchor ? PinOff : Pin} />}
                  size="sm"
                  isLoading={anchor.isPending}
                  onClick={() => anchor.mutate(!view.anchor)}
                  tooltip={view.anchor ? '모든 세션에 주입하던 것을 멈춰요' : '모든 세션 시작에 이 기억을 함께 전해요'}
                />
                <Button label="노트로 열기" icon={<Icon icon={ExternalLink} />} size="sm" variant="ghost" onClick={() => navigate(noteHref(path))} />
                <span className="lm-memory-spacer" />
                <Button label="잊기" icon={<Icon icon={Trash2} />} size="sm" variant="ghost" onClick={() => forget.ask(path, view.title)} />
              </div>
            </LayoutFooter>
          ) : undefined
        }
      />
      {forget.element}
    </>
  );
}

function Subtitle({view}: {view: View}) {
  return (
    <span className="lm-memory-drawer-sub">
      {view.type ? typeLabel(view.type) : '노트'}
      {view.provenance?.client ? ` · ${view.provenance.client}` : ''}
    </span>
  );
}

function DetailContent({view, resolve}: {view: View; resolve: (t: string) => string | null}) {
  const body = stripTrail(view.body).trim();
  return (
    <div className="lm-memory-detail">
      <div className="lm-memory-detail-tokens">
        <TypeToken type={view.type} />
        {view.anchor ? <span className="lm-memory-pinned"><Icon icon={Pin} size="xsm" /> 앵커</span> : null}
        <span className="lm-mono lm-small lm-muted lm-memory-path">{view.path}</span>
      </div>

      {view.degraded ? (
        <p className="lm-small lm-muted lm-memory-quiet">
          {view.degraded === 'old-server'
            ? '이 서버에서는 기억의 자세한 정보를 볼 수 없어 노트 본문만 보여 드려요.'
            : '기억 형식이 아닌 노트라서 본문만 보여 드려요.'}
        </p>
      ) : null}

      {body ? (
        <NoteMarkdown source={body} resolve={resolve} density="compact" headingLevelStart={3} className="is-compact" />
      ) : (
        <p className="lm-muted">본문이 비어 있어요.</p>
      )}

      {view.revisions.length ? (
        <DSection title="변천" count={view.revisions.length}>
          <ol className="lm-memory-trail">
            {view.revisions.map((r, i) => (
              <li key={`${r.date}-${i}`} className={i === 0 ? 'is-latest' : undefined}>
                <time dateTime={r.date}>{formatDay(r.date)}</time>
                <span>{r.text || '내용이 바뀌었어요'}</span>
              </li>
            ))}
          </ol>
        </DSection>
      ) : null}

      {view.provenance && (view.provenance.client || view.provenance.session || view.provenance.sources?.length) ? (
        <DSection title="출처">
          <dl className="lm-kv lm-small">
            {view.provenance.client ? (
              <>
                <dt>작성</dt>
                <dd>{view.provenance.client}</dd>
              </>
            ) : null}
            {view.provenance.session ? (
              <>
                <dt>세션</dt>
                <dd className="lm-mono">{view.provenance.session}</dd>
              </>
            ) : null}
            {view.provenance.sources?.length ? (
              <>
                <dt>참조한 노트</dt>
                <dd>
                  <LinkList links={view.provenance.sources} />
                </dd>
              </>
            ) : null}
          </dl>
        </DSection>
      ) : null}

      {view.scenes.length ? (
        <DSection title="속한 장면" count={view.scenes.length}>
          <ul className="lm-memory-links">
            {view.scenes.map((s) => (
              <li key={s.path}>
                <button type="button" className="lm-memory-linkbtn" onClick={() => openDetail(s.path)}>
                  {s.title || basenameNoExt(s.path)}
                </button>
              </li>
            ))}
          </ul>
        </DSection>
      ) : null}

      {view.linksOut.length ? (
        <DSection title="이 기억이 가리키는 노트" count={view.linksOut.length}>
          <LinkList links={view.linksOut} />
        </DSection>
      ) : null}
      {view.linksIn.length ? (
        <DSection title="이 기억을 가리키는 노트" count={view.linksIn.length}>
          <LinkList links={view.linksIn} />
        </DSection>
      ) : null}

      {view.frontmatter.length ? (
        <DSection title="속성">
          <dl className="lm-kv lm-small lm-memory-props">
            {view.frontmatter.map(([k, v]) => (
              <div key={k} className="lm-memory-prop">
                <dt className="lm-mono">{k}</dt>
                <dd>{fmDisplay(v)}</dd>
              </div>
            ))}
          </dl>
        </DSection>
      ) : null}
    </div>
  );
}

function DSection({title, count, children}: {title: string; count?: number; children: ReactNode}) {
  return (
    <section className="lm-memory-dsec">
      <h3 className="lm-memory-dsec-h">
        {title}
        {typeof count === 'number' ? <span className="lm-count">{count}</span> : null}
      </h3>
      {children}
    </section>
  );
}

function LinkList({links}: {links: Array<{path: string | null; title?: string | null}>}) {
  return (
    <ul className="lm-memory-links">
      {links.map((l, i) =>
        l.path ? (
          <li key={`${l.path}-${i}`}>
            <a className="lm-wikilink" href={noteHref(l.path)} title={l.path}>
              {l.title || basenameNoExt(l.path)}
            </a>
          </li>
        ) : (
          <li key={`unresolved-${i}`}>
            <span className="lm-wikilink is-unresolved" title="볼트에서 찾지 못한 노트">
              {l.title || '이름 없는 노트'}
            </span>
          </li>
        ),
      )}
    </ul>
  );
}

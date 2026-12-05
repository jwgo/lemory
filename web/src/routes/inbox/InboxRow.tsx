/** One inbox item: a calm card with its suggestion, editable when selected. */
import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {Icon} from '@astryxdesign/core/Icon';
import {Link} from '@astryxdesign/core/Link';
import {Selector} from '@astryxdesign/core/Selector';
import type {SelectorOptionType} from '@astryxdesign/core/Selector';
import {TextInput} from '@astryxdesign/core/TextInput';
import {Token} from '@astryxdesign/core/Token';
import {useQuery} from '@tanstack/react-query';
import {AlertTriangle, ArrowRight, Link2} from 'lucide-react';
import {useState, type KeyboardEvent} from 'react';
import {api} from '../../api/client';
import type {InboxItem} from '../../api/types';
import {navigate, noteHref} from '../../app/router';
import {RelTime} from '../../components/common';
import {NoteMarkdown} from '../../components/NoteMarkdown';
import {fmtNumber} from '../../lib/dates';
import {isComposing} from '../../lib/ime';
import {resolveWikilink, splitFrontmatter} from '../../lib/obsidian';
import {parseTagInput, sourceLabel, suggestOf, targetPath, type Draft} from './logic';

const ROOT = '__root__';
const NEW = '__new__';

const SOURCE_COLOR: Record<string, 'yellow' | 'blue' | 'teal' | 'purple' | 'orange'> = {
  quick: 'yellow',
  web: 'blue',
  share: 'teal',
  voice: 'purple',
  import: 'orange',
};

function hostOf(url: string): string {
  try {
    const u = new URL(url);
    return u.hostname.replace(/^www\./, '') + (u.pathname.length > 1 ? u.pathname : '');
  } catch {
    return url;
  }
}

function FullNote({path}: {path: string}) {
  const q = useQuery({queryKey: ['inbox', 'raw', path], queryFn: () => api.raw(path), staleTime: 30_000, retry: false});
  const titles = useQuery({queryKey: ['titles'], queryFn: api.titles, staleTime: 60_000});
  if (q.isPending) return <div className="lm-inbox-full is-loading" aria-busy="true" aria-label="본문 불러오는 중" />;
  if (q.isError) return <p className="lm-inbox-full lm-muted lm-small">본문을 불러오지 못했어요.</p>;
  const body = splitFrontmatter(q.data.content).body.trim();
  const list = titles.data?.titles ?? [];
  return (
    <div className="lm-inbox-full">
      {body ? (
        <NoteMarkdown
          source={body}
          density="compact"
          headingLevelStart={3}
          resolve={(t) => resolveWikilink(t, list)?.path ?? null}
          onOpenNote={(p) => navigate(noteHref(p))}
        />
      ) : (
        <p className="lm-muted lm-small">본문이 비어 있어요.</p>
      )}
    </div>
  );
}

export interface RowProps {
  item: InboxItem;
  index: number;
  isActive: boolean;
  draft: Draft;
  onDraft: (d: Draft) => void;
  folders: string[];
  busy: 'file' | 'discard' | null;
  isExpanded: boolean;
  onToggleExpand: () => void;
  onSelect: () => void;
  onFile: () => void;
  onDiscard: () => void;
  /** Escape inside an editor hands focus back to the row. */
  onEscape: () => void;
}

export function InboxRow({item, index, isActive, draft, onDraft, folders, busy, isExpanded, onToggleExpand, onSelect, onFile, onDiscard, onEscape}: RowProps) {
  const s = suggestOf(item);
  const [tagText, setTagText] = useState('');
  const [newFolder, setNewFolder] = useState(false);
  const target = targetPath(item, draft);

  const folderOpts: SelectorOptionType[] = [
    {value: ROOT, label: '맨 위 (폴더 없이)'},
    ...folders.map((f) => ({value: f, label: f, description: f === s.folder ? '제안' : undefined})),
  ];
  if (draft.folder && !folders.includes(draft.folder)) folderOpts.push({value: draft.folder, label: draft.folder, description: '새 폴더'});
  folderOpts.push({type: 'divider'}, {value: NEW, label: '새 폴더 만들기…'});

  const addTags = () => {
    const add = parseTagInput(tagText);
    if (add.length) onDraft({...draft, tags: [...draft.tags, ...add.filter((t) => !draft.tags.includes(t))]});
    setTagText('');
  };
  const toggleLink = (p: string) => onDraft({...draft, links: draft.links.includes(p) ? draft.links.filter((x) => x !== p) : [...draft.links, p]});

  const editorKeys = (e: KeyboardEvent) => {
    // a popover (folder list) closing on Escape marks the event handled; leave focus there
    if (e.key === 'Escape' && !e.defaultPrevented && !isComposing(e)) {
      e.stopPropagation();
      onEscape();
    }
  };

  const summary = (
    <div className="lm-inbox-summary lm-small">
      <span className={draft.folder === null ? 'lm-inbox-nofolder' : undefined}>
        <Icon icon={ArrowRight} size="sm" /> {draft.folder === null ? '폴더 미정' : draft.folder || '맨 위'}
      </span>
      {draft.tags.slice(0, 4).map((t) => (
        <span key={t} className="lm-inbox-tag">
          #{t}
        </span>
      ))}
      {draft.links.length ? (
        <span>
          <Icon icon={Link2} size="sm" /> 연결 {draft.links.length}
        </span>
      ) : null}
    </div>
  );

  return (
    <li
      data-row={index}
      tabIndex={isActive ? 0 : -1}
      className={`lm-inbox-item${isActive ? ' is-active' : ''}`}
      aria-current={isActive ? 'true' : undefined}
      aria-label={item.title}
      onFocus={onSelect}
      onClick={onSelect}
    >
      <div className="lm-inbox-item-meta">
        <Badge variant={SOURCE_COLOR[item.source ?? ''] ?? 'neutral'} label={sourceLabel(item.source)} />
        <RelTime ts={item.captured_at} />
        {typeof item.chars === 'number' ? <span className="lm-muted">{fmtNumber(item.chars)}자</span> : null}
        {s.duplicates.length ? <Badge variant="warning" label="비슷한 노트 있음" /> : null}
      </div>

      {isActive ? (
        <div className="lm-inbox-title" onKeyDown={editorKeys}>
          <TextInput label="제목" isLabelHidden value={draft.title} onChange={(v) => onDraft({...draft, title: v})} onEnter={onFile} size="lg" width="100%" />
        </div>
      ) : (
        <div className="lm-inbox-item-title">{draft.title || item.title}</div>
      )}

      {item.url ? (
        <div className="lm-inbox-url lm-small">
          <Link href={item.url} isExternalLink newTabLabel="(새 탭에서 열림)" maxLines={1} color="secondary">
            {hostOf(item.url)}
          </Link>
        </div>
      ) : null}

      {isActive && isExpanded ? <FullNote path={item.path} /> : item.snippet ? <p className="lm-inbox-snippet">{item.snippet}</p> : null}

      {!isActive ? (
        summary
      ) : (
        <div className="lm-inbox-editor" onKeyDown={editorKeys} onClick={(e) => e.stopPropagation()}>
          {s.duplicates.length ? (
            <div className="lm-inbox-dup lm-small" role="note">
              <Icon icon={AlertTriangle} size="sm" />
              <span>
                비슷한 노트가 이미 있어요:{' '}
                {s.duplicates.map((d, i) => (
                  <span key={d.path}>
                    {i ? ', ' : ''}
                    <Link href={noteHref(d.path)}>{d.title}</Link>
                    <span className="lm-muted"> ({Math.round(d.score * 100)}%)</span>
                  </span>
                ))}
              </span>
            </div>
          ) : null}

          <div className="lm-inbox-fields">
            <div className="lm-inbox-folder">
              {newFolder ? (
                <div className="lm-inbox-newfolder">
                  <TextInput
                    label="새 폴더"
                    value={draft.folder ?? ''}
                    onChange={(v) => onDraft({...draft, folder: v.trim() ? v : null})}
                    placeholder="예: 법/계약"
                    hasAutoFocus
                    size="sm"
                    width="100%"
                    onEnter={() => setNewFolder(false)}
                  />
                  <Button label="목록에서 고르기" size="sm" variant="ghost" onClick={() => setNewFolder(false)} />
                </div>
              ) : (
                <Selector
                  label="폴더"
                  options={folderOpts}
                  value={draft.folder === null ? undefined : draft.folder === '' ? ROOT : draft.folder}
                  onChange={(v: string) => {
                    if (v === NEW) {
                      setNewFolder(true);
                      onDraft({...draft, folder: null});
                    } else onDraft({...draft, folder: v === ROOT ? '' : v});
                  }}
                  hasSearch
                  searchPlaceholder="폴더 찾기"
                  emptySearchText="맞는 폴더가 없어요"
                  placeholder="폴더 고르기"
                  size="sm"
                  width="100%"
                  status={draft.folder === null ? {type: 'warning'} : undefined}
                />
              )}
            </div>
            <div className="lm-inbox-tags">
              <TextInput label="태그" value={tagText} onChange={setTagText} onEnter={addTags} placeholder="태그 적고 Enter" size="sm" width="100%" />
              {draft.tags.length ? (
                <div className="lm-chips">
                  {draft.tags.map((t) => (
                    <Token key={t} label={`#${t}`} size="sm" onRemove={() => onDraft({...draft, tags: draft.tags.filter((x) => x !== t)})} />
                  ))}
                </div>
              ) : null}
            </div>
          </div>

          {s.links.length ? (
            <div className="lm-inbox-links">
              <div className="lm-small lm-muted">연결할 노트 · 켜 둔 노트는 ‘관련’ 섹션에 링크로 남겨요</div>
              <div className="lm-chips" role="group" aria-label="연결할 노트">
                {s.links.map((l) => {
                  const on = draft.links.includes(l.path);
                  return (
                    <button
                      key={l.path}
                      type="button"
                      className={`lm-chip${on ? ' is-on' : ''}`}
                      aria-pressed={on}
                      title={`${l.path} · 관련도 ${Math.round(l.score * 100)}%`}
                      onClick={() => toggleLink(l.path)}
                    >
                      {on ? '✓ ' : '+ '}
                      {l.title}
                    </button>
                  );
                })}
              </div>
            </div>
          ) : null}

          <div className="lm-inbox-actions">
            <span className="lm-inbox-target lm-small lm-muted">
              {target ? (
                <>
                  <Icon icon={ArrowRight} size="sm" /> <span className="lm-mono">{target}</span>
                </>
              ) : (
                '폴더를 고르면 정리할 수 있어요'
              )}
            </span>
            <div className="lm-inbox-buttons">
              <Button label={isExpanded ? '접기' : '전체 보기'} size="sm" variant="ghost" onClick={onToggleExpand} />
              <Button label="열기" size="sm" variant="ghost" onClick={() => navigate(noteHref(item.path))} />
              <Button label="버리기" size="sm" variant="ghost" isLoading={busy === 'discard'} isDisabled={busy === 'file'} onClick={onDiscard} />
              <Button label="정리" size="sm" variant="primary" isLoading={busy === 'file'} isDisabled={busy === 'discard'} onClick={onFile} />
            </div>
          </div>
        </div>
      )}
    </li>
  );
}

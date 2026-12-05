/**
 * Frontmatter properties above the note body, editable in place like the
 * legacy inspector: click a value to edit, chips for lists, + 속성 to add.
 * Writes go into the shared draft (autosaved). Only flat YAML that
 * splitFrontmatter fully understands is editable; anything else is shown raw.
 */
import {useRef, useState, type KeyboardEvent} from 'react';
import {X} from 'lucide-react';
import {useNotify} from '../../components/common';
import {isComposing, isSubmitEnter} from '../../lib/ime';
import type {FmValue, Frontmatter} from '../../lib/obsidian';
import {href} from '../../app/router';

const KEY_RE = /^[A-Za-z0-9_ㄱ-ㆎ가-힣.-]+$/;

interface Props {
  fm: Frontmatter;
  /** Null while the note cannot be written (loading, missing). */
  onChange: ((props: Array<[string, FmValue]>) => void) | null;
}

function ScalarValue({value, onCommit, label}: {value: string; onCommit: ((v: string) => void) | null; label: string}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value);
  const done = useRef(false);
  if (!editing || !onCommit) {
    return (
      <button
        type="button"
        className={`lm-notes-prop-text${value === '' ? ' is-empty' : ''}`}
        onClick={() => {
          if (!onCommit) return;
          setDraft(value);
          done.current = false;
          setEditing(true);
        }}
        disabled={!onCommit}
        aria-label={`${label} 값 고치기: ${value || '비어 있음'}`}
      >
        {value === '' ? '비어 있음' : value}
      </button>
    );
  }
  const commit = () => {
    if (done.current) return;
    done.current = true;
    setEditing(false);
    if (draft !== value) onCommit(draft);
  };
  return (
    <input
      className="lm-notes-prop-input"
      autoFocus
      value={draft}
      aria-label={`${label} 값`}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={commit}
      onKeyDown={(e) => {
        if (isSubmitEnter(e)) {
          e.preventDefault();
          commit();
        } else if (e.key === 'Escape' && !isComposing(e)) {
          e.preventDefault();
          done.current = true;
          setEditing(false);
        }
      }}
    />
  );
}

export function PropsPanel({fm, onChange}: Props) {
  const notify = useNotify();
  const [adding, setAdding] = useState(false);
  const [nk, setNk] = useState('');
  const [nv, setNv] = useState('');
  const [listDrafts, setListDrafts] = useState<Record<string, string>>({});

  // YAML comments would be dropped by a rewrite: show those blocks read-only too
  const hasComments = fm.raw !== null && /^\s*#/m.test(fm.raw);
  if (fm.props && (!fm.simple || hasComments)) {
    return (
      <details className="lm-notes-props-raw">
        <summary>속성 (YAML)</summary>
        <pre>{fm.raw}</pre>
        <p className="lm-muted lm-small">이 노트의 속성은 여기서 고치기엔 복잡한 형식이에요. 편집 모드에서 직접 고쳐 주세요.</p>
      </details>
    );
  }

  const props = fm.props ?? [];
  const write = (next: Array<[string, FmValue]>) => onChange?.(next);
  const setAt = (i: number, v: FmValue) => write(props.map((p, j) => (j === i ? [p[0], v] : p)));

  const tryAdd = () => {
    const k = nk.trim();
    const v = nv.trim();
    if (!KEY_RE.test(k)) {
      notify.error('이름에는 글자, 숫자, _ - . 만 쓸 수 있어요');
      return;
    }
    if (props.some(([ek]) => ek === k)) {
      notify.error(`‘${k}’ 속성이 이미 있어요`);
      return;
    }
    write([...props, [k, v.includes(',') ? v.split(',').map((s) => s.trim()).filter(Boolean) : v]]);
    setNk('');
    setNv('');
    setAdding(false);
  };
  const addKeys = (e: KeyboardEvent<HTMLInputElement>) => {
    if (isSubmitEnter(e)) {
      e.preventDefault();
      tryAdd();
    } else if (e.key === 'Escape' && !isComposing(e)) {
      e.preventDefault();
      setAdding(false);
    }
  };

  if (!props.length && !adding) {
    return onChange ? (
      <div className="lm-notes-props is-empty">
        <button type="button" className="lm-notes-linkbtn" onClick={() => setAdding(true)}>
          + 속성 추가
        </button>
      </div>
    ) : null;
  }

  return (
    <section className="lm-notes-props" aria-label="속성">
      <dl className="lm-notes-props-list">
        {props.map(([k, v], i) => (
          <div className="lm-notes-prop" key={`${k}-${i}`}>
            <dt className="lm-notes-prop-key">{k}</dt>
            <dd className="lm-notes-prop-val">
              {Array.isArray(v) ? (
                <span className="lm-notes-prop-chips">
                  {v.map((x, j) => (
                    <span key={`${x}-${j}`} className="lm-notes-prop-chip">
                      {k === 'tags' || k === 'tag' ? <a href={href('notes', '', {tag: x.replace(/^#/, '')})}>{x}</a> : x}
                      {onChange ? (
                        <button type="button" aria-label={`${x} 빼기`} onClick={() => setAt(i, v.filter((_, m) => m !== j))}>
                          <X size={12} aria-hidden />
                        </button>
                      ) : null}
                    </span>
                  ))}
                  {onChange ? (
                    <input
                      className="lm-notes-prop-add"
                      placeholder="+ 추가"
                      aria-label={`${k}에 항목 추가`}
                      value={listDrafts[k] ?? ''}
                      onChange={(e) => setListDrafts({...listDrafts, [k]: e.target.value})}
                      onKeyDown={(e) => {
                        const val = (listDrafts[k] ?? '').trim();
                        if (!isSubmitEnter(e) || !val) return;
                        e.preventDefault();
                        setAt(i, [...v, val]);
                        setListDrafts({...listDrafts, [k]: ''});
                      }}
                    />
                  ) : null}
                </span>
              ) : (
                <ScalarValue value={v} label={k} onCommit={onChange ? (nv2) => setAt(i, nv2) : null} />
              )}
            </dd>
            {onChange ? (
              <button type="button" className="lm-notes-prop-del" aria-label={`${k} 속성 지우기`} onClick={() => write(props.filter((_, j) => j !== i))}>
                <X size={14} aria-hidden />
              </button>
            ) : null}
          </div>
        ))}
      </dl>
      {onChange ? (
        adding ? (
          <div className="lm-notes-prop-new">
            <input className="lm-notes-prop-input" autoFocus placeholder="이름" aria-label="새 속성 이름" value={nk} onChange={(e) => setNk(e.target.value)} onKeyDown={addKeys} />
            <input className="lm-notes-prop-input" placeholder="값 (쉼표로 나누면 목록)" aria-label="새 속성 값" value={nv} onChange={(e) => setNv(e.target.value)} onKeyDown={addKeys} />
            <button type="button" className="lm-notes-linkbtn" onClick={tryAdd}>
              추가
            </button>
            <button type="button" className="lm-notes-linkbtn" onClick={() => setAdding(false)}>
              취소
            </button>
          </div>
        ) : (
          <button type="button" className="lm-notes-linkbtn" onClick={() => setAdding(true)}>
            + 속성 추가
          </button>
        )
      ) : null}
    </section>
  );
}

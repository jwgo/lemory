import {Badge} from '@astryxdesign/core/Badge';
import {Button} from '@astryxdesign/core/Button';
import {NumberInput} from '@astryxdesign/core/NumberInput';
import {Selector} from '@astryxdesign/core/Selector';
import {Switch} from '@astryxdesign/core/Switch';
import {TextInput} from '@astryxdesign/core/TextInput';
import type {UseQueryResult} from '@tanstack/react-query';
import {useMemo} from 'react';
import type {ConfigResponse, Tunables} from '../../api/types';
import {ErrorState, LoadingRows} from '../../components/common';
import {buildGroups, dirtyKeys, roundFloat, selectOptions, type SettingMeta} from './logic';
import {Group, KV, SectionHead} from './parts';

type Value = string | number | boolean;

export function SearchSection({config, edits, setEdits, saving, onSave}: {
  config: UseQueryResult<ConfigResponse>;
  edits: Partial<Tunables>;
  setEdits: (fn: (e: Partial<Tunables>) => Partial<Tunables>) => void;
  saving: boolean;
  onSave: () => void;
}) {
  const orig = config.data?.tunable;
  const groups = useMemo(() => (orig ? buildGroups(orig) : []), [orig]);

  if (config.isPending) {
    return (
      <>
        <SectionHead title="검색" />
        <LoadingRows rows={8} height={52} />
      </>
    );
  }
  if (!orig) {
    return (
      <>
        <SectionHead title="검색" />
        <ErrorState error={config.error} onRetry={() => void config.refetch()} feature="설정" />
      </>
    );
  }

  const cur: Tunables = {...orig, ...(edits as Tunables)};
  const dirty = dirtyKeys(orig, edits);
  const dirtySet = new Set(dirty);
  const set = (k: string, v: Value) => setEdits((e) => ({...e, [k]: v}));

  const readonly = Object.entries(config.data?.readonly ?? {});

  return (
    <>
      <SectionHead title="검색" intro="검색과 답변이 어떻게 동작할지 정해요. 저장하면 바로 적용되고 볼트의 lemory.toml에 남아요." />

      {groups.map((g) => (
        <Group
          key={g.title}
          title={g.title}
          aside={g.flag ? <Badge variant="warning" label={g.flag} /> : null}
          description={g.note ?? (g.title === '기타' ? '이 서버가 알려 준 나머지 설정이에요.' : undefined)}
          flush
        >
          <ul className="lm-settings-rows">
            {g.rows.map((m) => (
              <li key={m.key} className={`lm-settings-row${dirtySet.has(m.key) ? ' is-dirty' : ''}`}>
                <div className="lm-settings-rowinfo">
                  <div className="lm-settings-rowname">
                    {m.name !== m.key ? <span>{m.name}</span> : null}
                    <code className="lm-settings-key">{m.key}</code>
                    {dirtySet.has(m.key) ? <span className="lm-settings-changed">변경됨</span> : null}
                  </div>
                  {m.desc ? <p className="lm-settings-rowdesc">{m.desc}</p> : null}
                </div>
                <div className="lm-settings-rowctl">
                  <Control meta={m} value={cur[m.key]} onChange={(v) => set(m.key, v)} />
                </div>
              </li>
            ))}
          </ul>
        </Group>
      ))}

      {readonly.length ? (
        <Group title="읽기 전용" description="변경은 .env / lemory.toml 수정 후 재시작">
          <KV items={readonly.map(([k, v]) => [<span className="lm-mono">{k}</span>, <span className="lm-mono">{v === null || v === undefined || v === '' ? '-' : String(v)}</span>])} />
        </Group>
      ) : null}

      {dirty.length ? (
        <div className="lm-settings-savebar" role="region" aria-label="저장하지 않은 변경">
          <div className="lm-settings-savemsg">
            <strong>{dirty.length}개 설정 변경됨</strong>
            <span className="lm-settings-savekeys lm-mono" title={dirty.join(', ')}>
              {dirty.join(', ')}
            </span>
          </div>
          <div className="lm-settings-savebtns">
            <Button variant="ghost" label="되돌리기" onClick={() => setEdits(() => ({}))} isDisabled={saving} />
            <Button variant="primary" label="변경사항 저장" isLoading={saving} onClick={onSave} />
          </div>
        </div>
      ) : null}
    </>
  );
}

function Control({meta, value, onChange}: {meta: SettingMeta; value: Value | undefined; onChange: (v: Value) => void}) {
  const label = meta.name;
  switch (meta.type) {
    case 'bool':
      return <Switch label={label} isLabelHidden value={Boolean(value)} onChange={(c) => onChange(c)} />;
    case 'select':
      return (
        <Selector
          label={label}
          isLabelHidden
          options={selectOptions(meta, value)}
          value={value === undefined ? undefined : String(value)}
          width={170}
          onChange={(v) => {
            if (v !== null) onChange(v);
          }}
        />
      );
    case 'int':
    case 'float':
    case 'num': {
      const n = typeof value === 'number' ? value : Number(value);
      return (
        <NumberInput
          label={label}
          isLabelHidden
          value={Number.isFinite(n) ? n : null}
          step={meta.type === 'float' ? 0.05 : 1}
          isIntegerOnly={meta.type === 'int'}
          isWheelEnabled={false}
          width={130}
          onChange={(v) => onChange(meta.type === 'int' ? Math.round(v) : roundFloat(v))}
        />
      );
    }
    default:
      return (
        <TextInput
          label={label}
          isLabelHidden
          value={value === undefined || value === null ? '' : String(value)}
          placeholder={meta.desc ? '비움 = 전체' : undefined}
          width={220}
          onChange={(v) => onChange(v)}
        />
      );
  }
}

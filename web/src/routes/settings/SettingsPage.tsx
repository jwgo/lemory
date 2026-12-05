/**
 * 설정: vault & index, models & voice, search tunables, connected AI,
 * display, and about. `#/settings?section=vault|model|search|ai|display|about`.
 */
import {Button} from '@astryxdesign/core/Button';
import {Dialog, DialogHeader} from '@astryxdesign/core/Dialog';
import {Icon} from '@astryxdesign/core/Icon';
import {Layout, LayoutContent, LayoutFooter} from '@astryxdesign/core/Layout';
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {useQuery, useQueryClient} from '@tanstack/react-query';
import {Cpu, FolderOpen, Info, Palette, Plug, SlidersHorizontal} from 'lucide-react';
import {useCallback, useEffect, useRef, useState, type ComponentType} from 'react';
import {api} from '../../api/client';
import type {Tunables} from '../../api/types';
import {PageHeader, useNotify} from '../../components/common';
import {addLeaveGuard, href, navigate, parseHash, setParams, useRoute} from '../../app/router';
import {AboutSection} from './AboutSection';
import {AiSection} from './AiSection';
import {DisplaySection} from './DisplaySection';
import {dirtyKeys, onlyDirty, parseSection, SECTIONS, type SectionKey} from './logic';
import {ModelSection} from './ModelSection';
import {SearchSection} from './SearchSection';
import {VaultSection} from './VaultSection';
import './settings.css';

const ICONS: Record<SectionKey, ComponentType> = {
  vault: FolderOpen,
  model: Cpu,
  search: SlidersHorizontal,
  ai: Plug,
  display: Palette,
  about: Info,
};

export default function SettingsPage() {
  const route = useRoute();
  const section = parseSection(route.params.get('section'));
  const config = useQuery({queryKey: ['config'], queryFn: api.config});
  // unsaved tunable edits live here (as overrides) so they survive section
  // switches and background refetches of the config
  const [edits, setEdits] = useState<Partial<Tunables>>({});
  const dirty = config.data ? dirtyKeys(config.data.tunable, edits).length : 0;

  // server settings save explicitly (save bar); leaving 설정 with unsaved
  // changes asks first. Browser-only prefs (화면, 목소리) apply at once.
  const qc = useQueryClient();
  const notify = useNotify();
  const [saving, setSaving] = useState(false);
  const save = useCallback(async (): Promise<boolean> => {
    const orig = config.data?.tunable;
    if (!orig) return false;
    setSaving(true);
    try {
      await api.patchConfig(onlyDirty(orig, edits));
      notify.ok('저장했어요 · 볼트의 lemory.toml에 기록했어요');
      setEdits({});
      await qc.invalidateQueries();
      return true;
    } catch (e) {
      notify.error(e, '설정을 저장하지 못했어요');
      return false;
    } finally {
      setSaving(false);
    }
  }, [config.data, edits, notify, qc]);

  const [leaveTo, setLeaveTo] = useState<string | null>(null);
  const dirtyRef = useRef(dirty);
  dirtyRef.current = dirty;
  useEffect(
    () =>
      addLeaveGuard((to) => {
        if (!dirtyRef.current || parseHash(to).name === 'settings') return false;
        setLeaveTo(to);
        return true;
      }),
    [],
  );
  useEffect(() => {
    if (!dirty) return;
    const onBefore = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBefore);
    return () => window.removeEventListener('beforeunload', onBefore);
  }, [dirty]);
  const leave = (to: string) => {
    setLeaveTo(null);
    navigate(to, false, true);
  };

  const go = (key: string) => setParams({section: key === 'vault' ? null : key});

  return (
    <div className="lm-page lm-settings-page">
      <PageHeader title="설정" subtitle="볼트와 모델, 검색 방식, 화면을 여기서 조정해요." />

      <div className="lm-settings">
        <nav className="lm-settings-nav" aria-label="설정 항목">
          <ul>
            {SECTIONS.map((s) => (
              <li key={s.key}>
                <a
                  href={href('settings', '', {section: s.key === 'vault' ? null : s.key})}
                  className={`lm-settings-navitem${s.key === section ? ' is-on' : ''}`}
                  aria-current={s.key === section ? 'page' : undefined}
                  onClick={(e) => {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.button !== 0) return;
                    e.preventDefault();
                    go(s.key);
                  }}
                >
                  <Icon icon={ICONS[s.key]} size="sm" />
                  <span className="lm-settings-navlabel">{s.label}</span>
                  {s.key === 'search' && dirty > 0 ? (
                    <span className="lm-count" title="저장하지 않은 변경">
                      {dirty}
                    </span>
                  ) : null}
                </a>
              </li>
            ))}
          </ul>
        </nav>

        <div className="lm-settings-tabs">
          <TabList value={section} onChange={go} size="sm" hasDivider>
            {SECTIONS.map((s) => (
              <Tab key={s.key} value={s.key} label={s.label} />
            ))}
          </TabList>
        </div>

        <div className="lm-settings-body" key={section}>
          {section === 'vault' ? <VaultSection /> : null}
          {section === 'model' ? <ModelSection /> : null}
          {section === 'search' ? <SearchSection config={config} edits={edits} setEdits={setEdits} saving={saving} onSave={() => void save()} /> : null}
          {section === 'ai' ? <AiSection /> : null}
          {section === 'display' ? <DisplaySection /> : null}
          {section === 'about' ? <AboutSection /> : null}
          {section !== 'search' && dirty > 0 ? (
            <p className="lm-settings-pending">
              검색 설정에 저장하지 않은 변경이 {dirty}개 있어요.{' '}
              <a
                href={href('settings', '', {section: 'search'})}
                onClick={(e) => {
                  e.preventDefault();
                  go('search');
                }}
              >
                검색으로 가기
              </a>
            </p>
          ) : null}
        </div>
      </div>

      <Dialog isOpen={leaveTo !== null} onOpenChange={(o) => !o && !saving && setLeaveTo(null)} width={440} purpose="form">
        <Layout
          height="auto"
          header={<DialogHeader title="저장하지 않은 설정이 있어요" onOpenChange={(o) => !o && !saving && setLeaveTo(null)} />}
          content={
            <LayoutContent>
              <p className="lm-settings-leave">검색 설정에서 바꾼 값 {dirty}개를 아직 저장하지 않았어요. 저장하고 이동할까요?</p>
            </LayoutContent>
          }
          footer={
            <LayoutFooter>
              <div className="lm-dialog-foot">
                <Button label="계속 편집" variant="ghost" isDisabled={saving} onClick={() => setLeaveTo(null)} />
                <span className="lm-settings-leavebtns">
                  <Button
                    label="버리고 이동"
                    isDisabled={saving}
                    onClick={() => {
                      const to = leaveTo;
                      setEdits({});
                      if (to) leave(to);
                    }}
                  />
                  <Button
                    label="저장하고 이동"
                    variant="primary"
                    isLoading={saving}
                    onClick={() => {
                      const to = leaveTo;
                      void save().then((ok) => ok && to && leave(to));
                    }}
                  />
                </span>
              </div>
            </LayoutFooter>
          }
        />
      </Dialog>
    </div>
  );
}

/**
 * 기억: the inspector for what AI agents remembered in the vault.
 * `#/memory?tab=list|pyramid|cases|activity&type=&q=&client=&path=&case=`
 */
import {Tab, TabList} from '@astryxdesign/core/TabList';
import {setParams, useRoute} from '../../app/router';
import {PageHeader} from '../../components/common';
import {ActivityTab} from './ActivityTab';
import {CasesTab} from './CasesTab';
import {ListTab} from './ListTab';
import {MemoryDrawer} from './MemoryDrawer';
import {PyramidTab} from './PyramidTab';
import './memory.css';

const TABS = [
  ['list', '목록'],
  ['pyramid', '피라미드'],
  ['cases', '케이스 · 스킬'],
  ['activity', '활동'],
] as const;
type TabName = (typeof TABS)[number][0];

function asTab(v: string | null): TabName {
  return (TABS.find(([k]) => k === v)?.[0] ?? 'list') as TabName;
}

export default function MemoryPage() {
  const {params} = useRoute();
  const tab = asTab(params.get('tab') ?? (params.get('case') ? 'cases' : null));
  const type = params.get('type') ?? '';
  const q = params.get('q') ?? '';
  const client = params.get('client') ?? '';
  const path = params.get('path');
  const selectedCase = params.get('case') ?? '';

  return (
    <div className="lm-page lm-memory">
      <PageHeader title="기억" subtitle="AI 에이전트가 볼트에 남긴 기억을 살펴보고, 고정하고, 잊게 할 수 있어요." />
      <div className="lm-memory-tabs">
        <TabList value={tab} onChange={(v) => setParams({tab: v === 'list' ? null : v})} hasDivider>
          {TABS.map(([v, label]) => (
            <Tab key={v} value={v} label={label} panelId={`lm-memory-panel-${v}`} />
          ))}
        </TabList>
      </div>
      <div id={`lm-memory-panel-${tab}`} role="tabpanel" aria-label={TABS.find(([k]) => k === tab)?.[1]} className="lm-memory-panel" key={tab}>
        {tab === 'list' ? <ListTab type={type} q={q} client={client} /> : null}
        {tab === 'pyramid' ? <PyramidTab /> : null}
        {tab === 'cases' ? <CasesTab selected={selectedCase} q={q} type={type} /> : null}
        {tab === 'activity' ? <ActivityTab client={client} /> : null}
      </div>
      <MemoryDrawer path={path} onClose={() => setParams({path: null})} />
    </div>
  );
}

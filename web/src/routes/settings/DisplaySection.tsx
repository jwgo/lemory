import {SegmentedControl, SegmentedControlItem} from '@astryxdesign/core/SegmentedControl';
import {setDensity, setMode, useDensity, useMode, useResolvedMode, type Density, type Mode} from '../../app/prefs';
import {Group, SectionHead} from './parts';

const MODES: Array<[Mode, string]> = [
  ['light', '밝게'],
  ['dark', '어둡게'],
  ['system', '시스템'],
];
const DENSITIES: Array<[Density, string]> = [
  ['comfortable', '편안하게'],
  ['compact', '촘촘하게'],
];

export function DisplaySection() {
  const mode = useMode();
  const resolved = useResolvedMode();
  const density = useDensity();

  return (
    <>
      <SectionHead title="화면" intro="이 브라우저에만 저장돼요. 다른 기기에는 영향을 주지 않아요." />

      <Group title="테마" description={mode === 'system' ? `지금은 기기 설정을 따라 ${resolved === 'dark' ? '어둡게' : '밝게'} 보여요.` : undefined}>
        <SegmentedControl label="테마" value={mode} onChange={(v) => setMode(v as Mode)}>
          {MODES.map(([v, l]) => (
            <SegmentedControlItem key={v} value={v} label={l} />
          ))}
        </SegmentedControl>
      </Group>

      <Group title="간격" description="촘촘하게는 목록과 여백을 줄여 한 화면에 더 많이 보여 줘요.">
        <SegmentedControl label="간격" value={density} onChange={(v) => setDensity(v as Density)}>
          {DENSITIES.map(([v, l]) => (
            <SegmentedControlItem key={v} value={v} label={l} />
          ))}
        </SegmentedControl>
      </Group>

      <div className={`lm-settings-preview is-${density}`} aria-hidden="true">
        <div className="lm-settings-preview-page">
          <div className="lm-settings-preview-title" />
          <div className="lm-settings-preview-card">
            {[0, 1, 2].map((i) => (
              <div key={i} className="lm-settings-preview-row">
                <span className="lm-settings-preview-line is-strong" />
                <span className="lm-settings-preview-line" />
              </div>
            ))}
          </div>
          <span className="lm-settings-preview-chip" />
        </div>
        <span className="lm-settings-preview-label">미리 보기</span>
      </div>
    </>
  );
}

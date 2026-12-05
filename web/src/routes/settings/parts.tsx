/** Small layout pieces shared by the settings sections. */
import {Heading} from '@astryxdesign/core/Heading';
import {Section} from '@astryxdesign/core/Section';
import {StatusDot} from '@astryxdesign/core/StatusDot';
import type {ReactNode} from 'react';

/** One settings group: an Astryx Section with a quiet heading. */
export function Group({title, aside, description, children, id, flush}: {
  title: ReactNode;
  aside?: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  id?: string;
  /** No inner padding: for divided rows that run edge to edge. */
  flush?: boolean;
}) {
  return (
    <Section className={`lm-settings-group${flush ? ' is-flush' : ''}`} padding={0} id={id}>
      <header className="lm-settings-grouphead">
        <div className="lm-settings-grouptitle">
          <Heading level={3}>{title}</Heading>
          {aside}
        </div>
        {description ? <p className="lm-settings-groupdesc">{description}</p> : null}
      </header>
      <div className="lm-settings-groupbody">{children}</div>
    </Section>
  );
}

/** The heading of the active section (h2) with a one-line intro. */
export function SectionHead({title, intro}: {title: string; intro?: ReactNode}) {
  return (
    <div className="lm-settings-head">
      <Heading level={2}>{title}</Heading>
      {intro ? <p className="lm-settings-intro">{intro}</p> : null}
    </div>
  );
}

/** A labelled on/off line: dot + text (colour never carries meaning alone). */
export function StatusLine({on, label, offLabel, warn, detail}: {on: boolean; label: string; offLabel?: string; warn?: boolean; detail?: ReactNode}) {
  const text = on ? label : (offLabel ?? label);
  return (
    <div className="lm-settings-status">
      <StatusDot variant={on ? 'success' : warn ? 'warning' : 'neutral'} label={on ? '켜짐' : '꺼짐'} />
      <span className={on ? undefined : 'lm-muted'}>{text}</span>
      {detail ? <span className="lm-settings-status-detail">{detail}</span> : null}
    </div>
  );
}

/** Key/value list using the global lm-kv grid. */
export function KV({items}: {items: Array<[ReactNode, ReactNode] | null | false>}) {
  const rows = items.filter(Boolean) as Array<[ReactNode, ReactNode]>;
  return (
    <dl className="lm-kv lm-settings-kv">
      {rows.map(([k, v], i) => (
        <div key={i} className="lm-settings-kvrow">
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Path({value}: {value: string | null | undefined}) {
  if (!value) return <span className="lm-muted">—</span>;
  return (
    <span className="lm-mono lm-settings-path" title={value}>
      {value}
    </span>
  );
}

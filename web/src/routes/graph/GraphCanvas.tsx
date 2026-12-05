/**
 * Thin React shell around GraphEngine: one container + one canvas. All
 * hover/drag/zoom state stays inside the engine; React only feeds it the
 * model, the selected path and the search matches.
 */
import {useEffect, useRef, type CSSProperties, type ReactNode, type RefObject} from 'react';
import {GraphEngine} from './engine';
import type {GNode, GraphModel} from './model';

export interface GraphCanvasProps {
  model: GraphModel;
  selected?: string | null;
  /** null = no search; [] = search with no hits. */
  matches?: string[] | null;
  compact?: boolean;
  onSelect?: (node: GNode | null) => void;
  engineRef?: RefObject<GraphEngine | null>;
  label: string;
  describedBy?: string;
  className?: string;
  style?: CSSProperties;
  children?: ReactNode;
}

export function GraphCanvas({model, selected = null, matches = null, compact, onSelect, engineRef, label, describedBy, className, style, children}: GraphCanvasProps) {
  const boxRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const engine = useRef<GraphEngine | null>(null);
  const onSelectRef = useRef(onSelect);
  useEffect(() => {
    onSelectRef.current = onSelect;
  });

  useEffect(() => {
    const box = boxRef.current;
    const canvas = canvasRef.current;
    if (!box || !canvas) return;
    const e = new GraphEngine(box, canvas, {compact, onSelect: (n) => onSelectRef.current?.(n)});
    engine.current = e;
    if (engineRef) engineRef.current = e;
    return () => {
      e.destroy();
      engine.current = null;
      if (engineRef) engineRef.current = null;
    };
  }, [compact, engineRef]);

  useEffect(() => {
    engine.current?.setData(model);
  }, [model, compact, engineRef]);

  useEffect(() => {
    engine.current?.setSelected(selected);
  }, [selected, model, compact, engineRef]);

  useEffect(() => {
    engine.current?.setMatches(matches);
  }, [matches, model, compact, engineRef]);

  return (
    <div ref={boxRef} className={['lm-graph-canvasbox', className].filter(Boolean).join(' ')} style={style}>
      <canvas ref={canvasRef} className="lm-graph-canvas" tabIndex={0} role="application" aria-roledescription="그래프" aria-label={label} aria-describedby={describedBy} />
      {children}
    </div>
  );
}

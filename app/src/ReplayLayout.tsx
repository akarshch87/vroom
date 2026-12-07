import { useRef, useState, type PointerEvent, type ReactNode } from 'react';
import { Grip, Maximize2, PanelsTopLeft } from 'lucide-react';

export const panels = { hud: 'Telemetry HUD', trace: 'Telemetry traces', route: 'Route map', moments: 'Drive moments' };
export type Panel = keyof typeof panels;
type Placement = 'main' | 'right' | 'overlay' | 'hidden';
export type Layout = Record<Panel, Placement>;
const defaults: Layout = { hud: 'overlay', trace: 'main', route: 'main', moments: 'main' };
const placements: Placement[] = ['main', 'right', 'overlay', 'hidden'];
export const panelKeys = Object.keys(panels) as Panel[];

export function readLayout(key: string): Layout {
  const layout = { ...defaults };
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? '{}');
    for (const panel of panelKeys) if (placements.includes(saved[panel])) layout[panel] = saved[panel];
  } catch { /* Use defaults if storage is unavailable. */ }
  return layout;
}

export function LayoutMenu({ layout, set, available, video }: {
  layout: Layout; set: (panel: Panel, placement: Placement) => void; available: (panel: Panel) => boolean; video: boolean;
}) {
  return <details className="replay-layout-menu">
    <summary><PanelsTopLeft size={15} /> Layout</summary>
    <div className="replay-layout-options">{panelKeys.filter(available).map(panel => <label key={panel}>{panels[panel]}
      <select value={layout[panel]} onChange={event => set(panel, event.target.value as Placement)}>
        <option value="main">In replay</option><option value="right">Pin right</option>
        <option value="overlay" disabled={!video}>On gameplay</option><option value="hidden">Hidden</option>
      </select>
    </label>)}</div>
  </details>;
}

type Box = { left: number; top: number; width: number; height: number };
const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

export function GameplayPanel({ panel, children, width, height, fullscreen }: {
  panel: Panel; children: ReactNode; width: number; height: number; fullscreen: boolean;
}) {
  const [boxes, setBoxes] = useState<Partial<Record<'full' | 'inline', Box>>>({});
  const gesture = useRef<{ box: Box; x: number; y: number; resize: boolean } | null>(null);
  const key = fullscreen ? 'full' : 'inline';
  const room = Math.max(0, height - (fullscreen ? 108 : 48));
  const desired = panel === 'hud' ? [280, 206] : panel === 'trace' ? [420, 285] : [320, 245];
  const rightAligned = panel === 'hud' || panel === 'moments';
  const initialWidth = Math.min(desired[0], Math.max(0, width - 20));
  const initialHeight = Math.min(desired[1], Math.max(0, room - 10));
  const initial = { width: initialWidth, height: initialHeight,
    left: rightAligned ? width - initialWidth - 10 : 10,
    top: panel === 'trace' || panel === 'moments' ? room - initialHeight : 10 };
  const minimumWidth = Math.min(185, width), minimumHeight = Math.min(85, room);
  function fit(box: Box): Box {
    const w = clamp(box.width, minimumWidth, width), h = clamp(box.height, minimumHeight, room);
    return { width: w, height: h, left: clamp(box.left, 0, width - w), top: clamp(box.top, 0, room - h) };
  }
  const box = fit(boxes[key] ?? initial);
  function move(before: Box, dx: number, dy: number, resize: boolean) {
    const maxWidth = rightAligned ? before.left + before.width : width - before.left;
    const nextWidth = clamp(before.width + (rightAligned ? -dx : dx), minimumWidth, maxWidth);
    const next = resize ? { ...before,
      left: rightAligned ? before.left + before.width - nextWidth : before.left,
      width: nextWidth,
      height: clamp(before.height + dy, minimumHeight, room - before.top) }
      : { ...before, left: before.left + dx, top: before.top + dy };
    setBoxes(previous => ({ ...previous, [key]: fit(next) }));
  }
  function handle(resize: boolean) {
    return {
      onPointerDown(event: PointerEvent<HTMLButtonElement>) {
        if (event.button !== 0) return;
        gesture.current = { box, x: event.clientX, y: event.clientY, resize };
        event.currentTarget.setPointerCapture(event.pointerId);
      },
      onPointerMove(event: PointerEvent<HTMLButtonElement>) {
        const active = gesture.current;
        if (active && event.currentTarget.hasPointerCapture(event.pointerId))
          move(active.box, event.clientX - active.x, event.clientY - active.y, active.resize);
      },
      onLostPointerCapture() { gesture.current = null; },
      onKeyDown(event: React.KeyboardEvent<HTMLButtonElement>) {
        const offset: Record<string, [number, number]> = { ArrowLeft: [-12, 0], ArrowRight: [12, 0], ArrowUp: [0, -12], ArrowDown: [0, 12] };
        if (!offset[event.key]) return;
        event.preventDefault();
        event.stopPropagation();
        move(box, ...offset[event.key], resize);
      }
    };
  }
  return <section className="gameplay-panel" aria-label={panels[panel] + ' overlay'} style={box}>
    <button type="button" className="gameplay-panel-grip" aria-label={'Move ' + panels[panel]} {...handle(false)}>
      <Grip size={14} />{panels[panel]}
    </button>
    <div className="gameplay-panel-content">{children}</div>
    <button type="button" className={'gameplay-panel-size' + (rightAligned ? ' resize-left' : '')}
      aria-label={'Resize ' + panels[panel]} {...handle(true)}><Maximize2 size={14} /></button>
  </section>;
}

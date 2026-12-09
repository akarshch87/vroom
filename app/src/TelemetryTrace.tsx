import { memo, useEffect, useMemo, useRef, useState, type PointerEvent } from 'react';
import { Activity, Crosshair, Hand, Minus, Plus, Scan } from 'lucide-react';
import { clock, indexAt, number, type Drive, type Point, type ReplayWindow, type Sample } from './model';
import { gear, recordedValueAt, slipStyle, wheels } from './Telemetry';

type Window = { start: number; end: number };
type Datum = { elapsed_seconds: number; value: number };
type Channel = { label: string; field: string; color: string; unit: string; scale?: number; signed?: boolean; fromPoints?: boolean; factor?: number };
type Series = Channel & { values: Datum[]; high: number; slipGain?: number };

const channels: Channel[] = [
  { label: 'Speed', field: 'speed_mph', color: '#1a98d1', unit: 'mph', fromPoints: true },
  { label: 'Throttle', field: 'throttle', color: '#a4d11a', unit: '%', scale: 100, factor: 100 / 255, fromPoints: true },
  { label: 'Brake', field: 'brake', color: '#d11a30', unit: '%', scale: 100, factor: 100 / 255, fromPoints: true },
  { label: 'RPM', field: 'rpm', color: '#471ad1', unit: 'rpm' },
  { label: 'Steering', field: 'steering', color: '#cc8b1f', unit: '%', scale: 100, factor: 100 / 127, signed: true },
  { label: 'Power', field: 'power_w', color: '#32b958', unit: 'hp', factor: 1 / 745.7, signed: true },
  { label: 'Slip', field: 'tire_combined_slip', color: '#c62568', unit: '', scale: 2 }
];

const defaultChannels = ['Speed', 'Throttle', 'Brake'];
const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));
const GRAPH_WIDTH = 1000;

function windowAt(bounds: Window, start: number, length: number): Window {
  const width = clamp(length, Math.min(2, bounds.end - bounds.start), bounds.end - bounds.start);
  const left = clamp(start, bounds.start, bounds.end - width);
  return { start: left, end: left + width };
}

function seriesFor(channel: Channel, points: Point[], telemetry: Sample[], wheel: string, slipGain: number): Series {
  let { field, factor = 1 } = channel;
  if (channel.label === 'Slip') field += '_' + wheel;
  const numeric = (row: Point | Sample, key: string) => (row as Sample)[key];
  let rows: (Point | Sample)[] = telemetry;
  if (channel.fromPoints && points.some(point => Number.isFinite(numeric(point, field)))) rows = points;
  else if (field === 'speed_mph') { field = 'speed_mps'; factor = 2.236936; }
  let high = 0;
  const values = rows.map(row => {
    const raw = numeric(row, field) * factor;
    const value = channel.label === 'Slip' ? Math.abs(raw) : raw;
    if (Number.isFinite(value)) high = Math.max(high, Math.abs(value));
    return { elapsed_seconds: row.elapsed_seconds, value };
  });
  return { ...channel, values: values.some(row => Number.isFinite(row.value)) ? values : [],
    high: channel.scale ?? Math.max(high, 1), slipGain: channel.label === 'Slip' ? slipGain : undefined };
}

function traceY(series: Series, value: number) {
  const ratio = series.slipGain ? Math.asinh(value * series.slipGain) / Math.asinh(series.high * series.slipGain) : value / series.high;
  const normalized = clamp(ratio, series.signed ? -1 : 0, 1);
  return series.signed ? 50 - normalized * 42 : 94 - normalized * 86;
}

function visiblePath(series: Series, view: Window) {
  const rows = series.values;
  const from = Math.max(0, indexAt(rows, view.start));
  const to = Math.min(rows.length - 1, indexAt(rows, view.end) + 1);
  if (rows.length === 0 || rows[0].elapsed_seconds > view.end || rows.at(-1)!.elapsed_seconds < view.start) return '';
  const stride = Math.max(1, Math.ceil((to - from + 1) / 480));
  const path: string[] = [];
  let previous = -1;
  let move = true;
  let bucketStart = -1;
  let low = -1;
  let high = -1;

  function append(index: number) {
    if (index === previous) return;
    const row = rows[index];
    const x = (row.elapsed_seconds - view.start) / (view.end - view.start) * GRAPH_WIDTH;
    const y = traceY(series, row.value);
    path.push((move ? 'M' : 'L') + x.toFixed(1) + ',' + y.toFixed(1));
    if (move) path.push('l0.01,0');
    move = false;
    previous = index;
  }

  function flush(last: number) {
    if (bucketStart < 0) return;
    append(bucketStart);
    append(Math.min(low, high));
    append(Math.max(low, high));
    append(last);
    bucketStart = -1;
  }

  for (let i = from; i <= to; i++) {
    const row = rows[i];
    if ((i > from && row.elapsed_seconds - rows[i - 1].elapsed_seconds > 2) || !Number.isFinite(row.value)) {
      flush(i - 1);
      move = true;
    }
    if (!Number.isFinite(row.value)) continue;
    if (bucketStart < 0) bucketStart = low = high = i;
    if (row.value < rows[low].value) low = i;
    if (row.value > rows[high].value) high = i;
    if (i - bucketStart + 1 >= stride) flush(i);
  }
  flush(to);
  return path.join('');
}

const TraceLines = memo(function TraceLines({ series, start, end }: { series: Series[]; start: number; end: number }) {
  const slip = series.find(channel => channel.slipGain);
  return <svg viewBox={'0 0 ' + GRAPH_WIDTH + ' 100'} preserveAspectRatio="none" aria-hidden="true">
    {slip && <line x1="0" x2={GRAPH_WIDTH} y1={traceY(slip, 1)} y2={traceY(slip, 1)} stroke="#c6256880"
      strokeDasharray="4 4" vectorEffect="non-scaling-stroke" />}
    {series.map(channel => <path key={channel.label} d={visiblePath(channel, { start, end })} fill="none" stroke={channel.color}
      strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />)}
  </svg>;
});

export function Trace({ drive, detail, time, start, end, seek, jump }: {
  drive: Drive; detail?: ReplayWindow; time: number; start: number; end: number; seek: (position: number) => void; jump: number;
}) {
  const bounds = { start, end };
  const node = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; start: number; length: number; x: number; pan: boolean } | null>(null);
  const lastJump = useRef(jump);
  const [range, setRange] = useState(() => windowAt(bounds, time - 30, 60));
  const [follow, setFollow] = useState(true);
  const [pan, setPan] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [enabled, setEnabled] = useState(defaultChannels);
  const [wheel, setWheel] = useState('front_left');
  const [slipGain, setSlipGain] = useState(12);
  const bounded = windowAt(bounds, range.start, range.end - range.start);
  const span = bounded.end - bounded.start;
  const scrub = dragging && drag.current && !drag.current.pan ? drag.current : null;
  const viewStart = scrub?.start ?? (follow ? time - span / 2 : bounded.start);
  const view = { start: viewStart, end: viewStart + span };
  const redrawStep = Math.min(.35, span / 16);
  const lineStart = follow ? Math.floor((view.start - start) / redrawStep) * redrawStep + start : view.start;
  const lineSpan = follow ? span + redrawStep : span;
  const overview = useMemo(() => channels.map(channel => seriesFor(channel, drive.points, drive.telemetry, wheel, slipGain)),
    [drive.points, drive.telemetry, wheel, slipGain]);
  const highResolution = useMemo(() => detail ? channels.map((channel, index) => {
    const series = seriesFor(channel, detail.points, detail.telemetry, wheel, slipGain);
    return { ...series, high: Math.max(series.high, overview[index].high) };
  }) : undefined, [detail, overview, wheel, slipGain]);
  const series = detail && highResolution && Math.max(start, lineStart) >= detail.start
    && Math.min(end, lineStart + lineSpan) <= detail.end ? highResolution : overview;
  const selected = useMemo(() => series.filter(channel => enabled.includes(channel.label)), [series, enabled]);
  // Judge the whole drive, not the detail window: a drive can start minutes before Forza sends anything.
  const hasData = overview.some(channel => channel.values.length);
  const inside = time >= view.start && time <= view.end;
  const scale = (end - start) / span;
  const canPan = scale > 1.001;
  const panActive = pan && canPan;
  const sample = recordedValueAt(detail?.telemetry ?? drive.telemetry, time);
  const point = recordedValueAt(detail?.points ?? drive.points, time);

  useEffect(() => {
    const jumped = lastJump.current !== jump;
    lastJump.current = jump;
    if (jumped && !follow && !inside) setRange(windowAt(bounds, time - span / 2, span));
  }, [jump, follow, inside, start, end, time, span]);

  function panBy(distance: number) {
    setFollow(false);
    setRange(windowAt(bounds, view.start + distance, span));
  }

  function zoom(factor: number, relative: number) {
    const newLength = clamp(span * factor, Math.min(2, end - start), end - start);
    setRange(windowAt(bounds, view.start + (span - newLength) * relative, newLength));
  }

  useEffect(() => {
    const element = node.current;
    if (!element || !hasData) return;
    const wheelZoom = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const pixelScale = event.deltaMode === 1 ? 18 : event.deltaMode === 2 ? rect.width : 1;
      if (event.shiftKey || Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
        panBy((event.deltaX || event.deltaY) * pixelScale / rect.width * span);
      } else {
        setFollow(false);
        zoom(Math.exp(clamp(event.deltaY * pixelScale, -200, 200) / 330), clamp((event.clientX - rect.left) / rect.width, 0, 1));
      }
    };
    element.addEventListener('wheel', wheelZoom, { passive: false });
    return () => element.removeEventListener('wheel', wheelZoom);
  }, [start, end, span, view.start, hasData]);

  function fromPointer(event: PointerEvent<HTMLDivElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    return clamp((event.clientX - left) / width, 0, 1);
  }

  function endDrag(event: PointerEvent<HTMLDivElement>) {
    if (drag.current?.id !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  }

  function focusPlayhead() {
    setFollow(true);
    setRange(windowAt(bounds, time - span / 2, span));
  }

  const relative = inside ? (time - view.start) / span : .5;
  const axis = span <= 12 ? (t: number) => clock(t, true).slice(0, -2) : (t: number) => clock(t);
  const graphEmpty = !selected.some(channel => channel.values[0]?.elapsed_seconds <= view.end &&
    (channel.values.at(-1)?.elapsed_seconds ?? -Infinity) >= view.start);

  return <section className="card trace-card interactive-trace">
    <div className="section-heading trace-heading"><h3><Activity size={16} /> Telemetry traces</h3>
      <div className="trace-tools">
        <button className="icon-button" aria-label="Zoom out of telemetry" title="Zoom out" disabled={!hasData || scale <= 1.001}
          onClick={() => zoom(1.7, relative)}><Minus size={15} /></button>
        <output aria-label="Telemetry window duration">{number(span, span < 10 ? 1 : 0)} s</output>
        <button className="icon-button" aria-label="Zoom into telemetry" title="Zoom in" disabled={!hasData || span <= 2.001}
          onClick={() => zoom(1 / 1.7, relative)}><Plus size={15} /></button>
        <button className="icon-button" aria-label="Fit full telemetry timeline" title="Fit full timeline" disabled={!hasData || scale <= 1.001}
          onClick={() => { setFollow(false); setRange(bounds); }}><Scan size={15} /></button>
        <button aria-label="Pan telemetry" title="Pan the timeline by dragging" aria-pressed={panActive} className={panActive ? 'active' : ''}
          disabled={!hasData || !canPan} onClick={() => setPan(!pan)}><Hand size={15} /><span>Pan</span></button>
        <button aria-label="Follow replay playhead" title={follow ? 'Stop centering the playhead' : 'Keep the playhead centered'} aria-pressed={follow}
          className={follow ? 'active' : ''} disabled={!hasData} onClick={() => {
            if (follow) { setRange(view); setFollow(false); } else focusPlayhead();
          }}><Crosshair size={15} /><span>Follow</span></button>
      </div>
    </div>
    <div className="trace-controls">
      <div className="chips">{series.map(channel => {
        const active = enabled.includes(channel.label);
        const colored = active && channel.label === 'Slip';
        const current = recordedValueAt(channel.values, time)?.value;
        const unit = channel.unit && channel.label !== 'RPM' ? (channel.unit === '%' ? '%': ' ' + channel.unit) : '';
        const legend = Number.isFinite(current) ? number(current, channel.label === 'Slip' ? 2 : 0) + unit : '–';
        return <button key={channel.label} className={colored ? 'active slip-color slip-chip' : active ? 'active' : ''}
          style={colored ? slipStyle(current) : undefined} aria-pressed={active}
          disabled={!overview.find(item => item.label === channel.label)?.values.length} onClick={() => setEnabled(previous => active
            ? previous.filter(name => name !== channel.label) : [...previous, channel.label])}>
          <i style={{ background: channel.color }} />{channel.label}{active && <b className={colored ? 'slip-value' : ''}>{legend}</b>}
        </button>;
      })}</div>
      {enabled.includes('Slip') && <><select aria-label="Slip trace wheel" value={wheel} onChange={event => setWheel(event.target.value)}>
        {wheels.map(([field, label]) => <option key={field} value={field}>{label} tire</option>)}
      </select><select aria-label="Slip vertical magnification" value={slipGain} onChange={event => setSlipGain(Number(event.target.value))}>
        <option value={4}>Slip zoom low</option><option value={12}>Slip zoom medium</option><option value={32}>Slip zoom high</option>
      </select></>}
    </div>
    <div ref={node} className={'scope trace-scope' + (panActive ? ' panning' : '') + (dragging ? ' dragging' : '')}
      role="slider" aria-label="Telemetry replay position" aria-valuemin={start} aria-valuemax={end} aria-valuenow={time}
      aria-valuetext={clock(time - start, true)} aria-disabled={!hasData} tabIndex={hasData ? 0 : -1}
      onKeyDown={event => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        event.stopPropagation();
        const direction = event.key === 'ArrowRight' ? 1 : -1;
        if (event.shiftKey || panActive) panBy(direction * span / 6);
        else {
          setFollow(true);
          seek(clamp(time + direction * Math.min(1, span / 12), start, end));
        }
      }}
      onPointerDown={event => {
        if (!hasData || drag.current || (event.button !== 0 && event.button !== 1)) return;
        event.preventDefault();
        const isPanning = panActive || event.shiftKey || event.button === 1;
        drag.current = { id: event.pointerId, start: view.start, length: span, x: event.clientX, pan: isPanning };
        event.currentTarget.focus({ preventScroll: true });
        event.currentTarget.setPointerCapture(event.pointerId);
        setDragging(true);
        if (isPanning) setFollow(false);
        else seek(view.start + fromPointer(event) * span);
      }}
      onPointerMove={event => {
        const active = drag.current;
        if (!active || active.id !== event.pointerId) return;
        if (active.pan) {
          const dx = (event.clientX - active.x) / event.currentTarget.getBoundingClientRect().width;
          setRange(windowAt(bounds, active.start - dx * active.length, active.length));
        } else seek(view.start + fromPointer(event) * span);
      }}
      onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag}>
      <div className="trace-lines" style={{ left: (lineStart - view.start) / span * 100 + '%', width: lineSpan / span * 100 + '%' }}>
        <TraceLines series={selected} start={lineStart} end={lineStart + lineSpan} />
      </div>
      {inside && hasData && <div className="trace-playhead" style={{ left: relative * 100 + '%' }} />}
      {graphEmpty && <div className="trace-empty">{!hasData ? 'No telemetry recorded' : !selected.length ? 'Choose a trace above' : 'Nothing recorded at this point of the drive'}</div>}
    </div>
    <div className="trace-axis">{Array.from({ length: 5 }, (_, i) => {
      const tick = view.start + span * i / 4;
      return <span key={i}>{tick >= start && tick <= end ? axis(tick - start) : ''}</span>;
    })}</div>
    <div className="trace-footer">
      <span>Playhead <b>{clock(time - start, true)}</b></span>
      <span>Gear <b>{gear(sample?.gear ?? point?.gear)}</b></span>
      {enabled.includes('Slip') && <span>Dashed line <b>1.0 slip</b></span>}
      {!!sample?.current_lap_s && <span>Lap time <b>{clock(sample.current_lap_s, true)}</b></span>}
      <span className="trace-hint">Drag to {panActive ? 'pan' : 'scrub'} · Scroll to zoom</span>
    </div>
  </section>;
}

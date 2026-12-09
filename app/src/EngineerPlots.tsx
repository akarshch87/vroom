import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import { delta, number, type Sample } from './model';
import { wheels } from './Telemetry';
import type { Analysis, Bend, Meter } from './RaceEngineer';

function steps(first: number, last: number, limit = 900) {
  const stride = Math.max(1, Math.ceil((last - first) / limit));
  const values = Array.from({ length: Math.floor((last - first) / stride) + 1 }, (_, i) => first + stride * i);
  if (values[values.length - 1] !== last) values.push(last);
  return values;
}
function coordinate(x: number, y: number, connected = false) {
  return `${connected ? 'L' : 'M'}${x.toFixed(2)},${y.toFixed(2)}`;
}

/** Time gap colours: grey when even, fading to green the further ahead and to red the further behind. No yellow in between. */
export function gapColor(shade: number) {
  const t = (shade - 15) / 15;
  if (Math.abs(t) < .07) return 'hsl(40 6% 55%)';
  return `hsl(${t > 0 ? 145 : 355} ${Math.round(35 + Math.abs(t) * 50)}% ${Math.round(48 - Math.abs(t) * 8)}%)`;
}

export function CourseMap({ data, cursor, corner, mode, select, marker, ghostClock, size = [720, 300], deltas, selected, labelOf }: { data: Analysis; cursor: number;
  corner?: Bend; mode: 'speed' | 'delta' | 'ideal'; select: (index: number) => void; marker: (bend: Bend) => void; ghostClock: number | null;
  /** Viewbox size; the course is fitted inside it. */
  size?: [number, number];
  /** When given, every corner is drawn as a label with its time gained or lost. */
  deltas?: Map<number, number | null>; selected?: number;
  /** How a corner's value is written on its label, and whether it reads as good or bad. Defaults to a signed time gap. */
  labelOf?: (value: number) => { text: string; tone: 'gain' | 'loss' | '' } }) {
  const { route, corners } = data.track;
  const [width, height] = size;
  const view = useMemo(() => {
    const first = corner ? Math.max(0, corner.start - 5) : 0;
    const last = corner ? Math.min(route.length - 1, corner.end + 5) : route.length - 1;
    const indices = steps(first, last);
    const xyz = indices.flatMap(i => {
      const a = data.current[i], b = data.reference[i];
      return [route[i], ...(a ? [[a[1], a[2]]] : []), ...(b ? [[b[1], b[2]]] : [])];
    });
    const xs = xyz.map(p => p[0]), zs = xyz.map(p => p[1]);
    const xmin = Math.min(...xs), xmax = Math.max(...xs), zmin = Math.min(...zs), zmax = Math.max(...zs);
    const pad = deltas ? 110 : 100;
    const scale = Math.min((width - pad) / Math.max(1, xmax - xmin), (height - (deltas ? 90 : 64)) / Math.max(1, zmax - zmin));
    const project = (x: number, z: number): [number, number] => [width / 2 + (x - (xmin + xmax) / 2) * scale, height / 2 - (z - (zmin + zmax) / 2) * scale];
    const trace = (points: (Meter | null)[]) => indices.map((i, j) => {
      const p = points[i];
      if (!p) return '';
      const [x, y] = project(p[1], p[2]);
      return coordinate(x, y, j > 0 && !!points[indices[j - 1]]);
    }).join('');
    const line = indices.map((i, j) => coordinate(...project(...route[i]), j > 0)).join('');
    const maxSpeed = Math.max(1, ...indices.map(i => data.current[i]?.[3] ?? 0));
    const maxDelta = Math.max(.15, ...indices.map(i => Math.abs(data.curve[i] ?? 0)));
    const bands = new Map<number, string>();
    indices.slice(1).forEach((i, j) => {
      const a = data.current[indices[j]], b = data.current[i];
      if (!a || !b) return;
      const value = mode === 'speed' ? b[3] / maxSpeed : .5 - (data.curve[i] ?? 0) / (2 * maxDelta);
      const shade = Math.round(Math.max(0, Math.min(1, value)) * 30);
      const color = mode === 'delta' && data.curve[i] == null ? -1 : shade;
      bands.set(color, (bands.get(color) ?? '') + coordinate(...project(a[1], a[2])) + coordinate(...project(b[1], b[2]), true));
    });
    const synthetic = mode === 'ideal' && data.ideal?.ghost.length ? data.ideal.ghost : null;
    const ghostLine = synthetic ? steps(0, synthetic.length - 1).map((i, j) =>
      coordinate(...project(synthetic[i][1], synthetic[i][2]), j > 0)).join('') : '';
    const timed = synthetic ? data.current.filter((point): point is Meter => point !== null) : [];
    // The ghost's own points in time order, so its dot shows where the ghost was at the same race time as you.
    const ghostTimed = data.reference.filter((point): point is Meter => point !== null);
    return { project, indices, line, reference: trace(data.reference), bands, synthetic, ghostLine, timed, ghostTimed };
  }, [data, route, corner, mode, width, height, deltas]);
  const active = data.current[cursor];
  const reference = data.reference[cursor];
  let dot = active ? view.project(active[1], active[2]) : null;
  let ghost = reference && mode !== 'ideal' ? view.project(reference[1], reference[2]) : null;
  if (active && mode !== 'ideal' && view.ghostTimed.length > 1) {
    const frames = view.ghostTimed, t = active[0];
    let low = 0, high = frames.length - 1;
    while (high - low > 1) { const center = (low + high) >>> 1; if (frames[center][0] <= t) low = center; else high = center; }
    const a = frames[low], b = frames[high];
    const w = Math.max(0, Math.min(1, (t - a[0]) / Math.max(.001, b[0] - a[0])));
    ghost = view.project(a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w);
  }
  if (view.synthetic) {
    const points = view.synthetic;
    const t = ghostClock ?? active?.[0] ?? 0;
    let low = 0, high = points.length - 1;
    while (high - low > 1) { const center = (low + high) >>> 1; if (points[center][0] <= t) low = center; else high = center; }
    const a = points[low], b = points[high];
    const weight = Math.max(0, Math.min(1, (t - a[0]) / Math.max(.001, b[0] - a[0])));
    ghost = view.project(a[1] + (b[1] - a[1]) * weight, a[2] + (b[2] - a[2]) * weight);
    if (ghostClock != null && view.timed.length) {
      const frames = view.timed;
      let left = 0, right = frames.length - 1;
      while (right - left > 1) {
        const index = (left + right) >>> 1;
        if (frames[index][0] <= t) left = index;
        else right = index;
      }
      const a = frames[left], b = frames[right];
      const w = Math.max(0, Math.min(1, (t - a[0]) / Math.max(.001, b[0] - a[0])));
      dot = view.project(a[1] + (b[1] - a[1]) * w, a[2] + (b[2] - a[2]) * w);
    }
  }
  // Zoom and drag: the course is scaled and moved; labels and dots are laid out again at the new scale so they stay sharp.
  const [zoom, setZoom] = useState({ k: 1, x: 0, y: 0 });
  useEffect(() => setZoom({ k: 1, x: 0, y: 0 }), [data, corner]);
  const fit = (k: number, x: number, y: number) => k <= 1.001 ? { k: 1, x: 0, y: 0 }
    : { k, x: Math.min(0, Math.max(width * (1 - k), x)), y: Math.min(0, Math.max(height * (1 - k), y)) };
  const zoomBy = (factor: number, px = width / 2, py = height / 2) => setZoom(z => {
    const k = Math.max(1, Math.min(8, z.k * factor));
    return fit(k, px - (px - z.x) * (k / z.k), py - (py - z.y) * (k / z.k));
  });
  const zp = ([x, y]: [number, number]): [number, number] => [x * zoom.k + zoom.x, y * zoom.k + zoom.y];
  const svgRef = useRef<SVGSVGElement>(null);
  const drag = useRef<{ cx: number; cy: number; x: number; y: number; moved: boolean } | null>(null);
  const toSvg = (clientX: number, clientY: number) => {
    const matrix = svgRef.current?.getScreenCTM();
    return matrix ? new DOMPoint(clientX, clientY).matrixTransform(matrix.inverse()) : null;
  };
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const wheel = (event: WheelEvent) => {
      const point = toSvg(event.clientX, event.clientY);
      if (!point) return;
      event.preventDefault();
      zoomBy(Math.exp(-event.deltaY * .0018), point.x, point.y);
    };
    svg.addEventListener('wheel', wheel, { passive: false });
    return () => svg.removeEventListener('wheel', wheel);
  });
  const badges = useMemo(() => {
    if (!deltas) return [];
    // Each label goes on the outside of its own bend, as close as it fits, without covering the track,
    // another label, or crossing another label's leader line. Turns that are off screen while zoomed get no label.
    const track = view.indices.filter((_, j) => j % 2 === 0).map(i => zp(view.project(...route[i])));
    const placed: [number, number][] = [], leads: [number, number, number, number][] = [];
    const halfW = 31, halfH = 13;
    const clear = (bx: number, by: number) => bx - halfW >= 4 && bx + halfW <= width - 4 && by - halfH >= 30 && by + halfH <= height - 4
      && !placed.some(([ox, oy]) => Math.abs(ox - bx) < 2 * halfW + 6 && Math.abs(oy - by) < 2 * halfH + 4);
    const overTrack = (bx: number, by: number) => track.reduce((count, [tx, ty]) =>
      count + (Math.abs(tx - bx) < halfW + 6 && Math.abs(ty - by) < halfH + 6 ? 1 : 0), 0);
    const cross = (a: number, b: number, c: number, d: number, e: number, f: number, g: number, h: number) => {
      const s = (px: number, py: number, qx: number, qy: number, rx: number, ry: number) => Math.sign((qx - px) * (ry - py) - (qy - py) * (rx - px));
      return s(a, b, c, d, e, f) * s(a, b, c, d, g, h) < 0 && s(e, f, g, h, a, b) * s(e, f, g, h, c, d) < 0;
    };
    const edge = (x: number, y: number, bx: number, by: number): [number, number] =>
      [Math.max(bx - halfW, Math.min(bx + halfW, x)), Math.max(by - halfH, Math.min(by + halfH, y))];
    const spots = corners.map(bend => {
      const [x, y] = zp(view.project(...route[bend.apex]));
      if (x < 0 || x > width || y < 0 || y > height) return null;
      // Outside of the bend: from the middle of the chord through the apex.
      const before = zp(view.project(...route[Math.max(0, bend.apex - 12)])), after = zp(view.project(...route[Math.min(route.length - 1, bend.apex + 12)]));
      let ox = x - (before[0] + after[0]) / 2, oy = y - (before[1] + after[1]) / 2;
      const norm = Math.hypot(ox, oy) || 1; ox /= norm; oy /= norm;
      let best: [number, number] | null = null, bestScore = Infinity;
      for (const reach of [30, 42, 56, 72, 90, 112, 136, 164]) {
        for (let k = 0; k < 24; k++) {
          const angle = k / 24 * Math.PI * 2, dx = Math.cos(angle), dy = Math.sin(angle);
          const bx = x + dx * reach * 1.5, by = y + dy * reach * .85;
          if (!clear(bx, by)) continue;
          const [ex, ey] = edge(x, y, bx, by);
          let crossings = leads.filter(([a, b, c, d]) => cross(a, b, c, d, x, y, ex, ey)).length;
          crossings += placed.filter(([px, py]) => cross(x, y, ex, ey, px - halfW, py, px + halfW, py) || cross(x, y, ex, ey, px, py - halfH, px, py + halfH)).length;
          let overRoad = 0;
          for (let t = 1; t < track.length; t++) if (cross(x + (ex - x) * .15, y + (ey - y) * .15, ex, ey, ...track[t - 1], ...track[t])) overRoad++;
          const score = reach + overTrack(bx, by) * 40 + crossings * 400 + overRoad * 70 + (1 - (dx * ox + dy * oy)) * 22;
          if (score < bestScore) { bestScore = score; best = [bx, by]; }
        }
      }
      const spot = best ?? [Math.max(halfW + 4, Math.min(width - halfW - 4, x)), Math.max(30 + halfH, Math.min(height - halfH - 4, y - 30))] as [number, number];
      placed.push(spot);
      leads.push([x, y, ...edge(x, y, spot[0], spot[1])]);
      return spot;
    });
    // Any two leader lines that still cross: swapping their labels always uncrosses them.
    const apexes = corners.map(bend => zp(view.project(...route[bend.apex])));
    for (let pass = 0; pass < 4; pass++) {
      let swapped = false;
      for (let i = 0; i < spots.length; i++) for (let j = i + 1; j < spots.length; j++) {
        const a = spots[i], b = spots[j];
        if (!a || !b) continue;
        const [ax, ay] = apexes[i], [bx, by] = apexes[j];
        if (Math.hypot(a[0] - ax, a[1] - ay) > 260 || Math.hypot(b[0] - bx, b[1] - by) > 260) continue;
        if (cross(ax, ay, ...edge(ax, ay, a[0], a[1]), bx, by, ...edge(bx, by, b[0], b[1]))) { spots[i] = b; spots[j] = a; swapped = true; }
      }
      if (!swapped) break;
    }
    return spots;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, route, corners, deltas, width, height, zoom]);
  return <svg ref={svgRef} viewBox={`0 0 ${width} ${height}`} className={'eng-course' + (deltas ? ' eng-course-wide' : '') + (zoom.k > 1 ? ' zoomed' : '')} aria-label="Interactive course map"
    onPointerDown={event => { if (event.button === 0) drag.current = { cx: event.clientX, cy: event.clientY, x: zoom.x, y: zoom.y, moved: false }; }}
    onPointerMove={event => {
      const d = drag.current;
      if (!d || !(event.buttons & 1) || zoom.k <= 1) return;
      const a = toSvg(d.cx, d.cy), b = toSvg(event.clientX, event.clientY);
      if (!a || !b) return;
      if (!d.moved && Math.hypot(b.x - a.x, b.y - a.y) < 4) return;
      d.moved = true;
      setZoom(z => fit(z.k, d.x + b.x - a.x, d.y + b.y - a.y));
    }}
    onPointerUp={() => { setTimeout(() => { drag.current = null; }, 0); }}
    onDoubleClick={() => setZoom({ k: 1, x: 0, y: 0 })}
    onClickCapture={event => { if (drag.current?.moved) { event.stopPropagation(); event.preventDefault(); } }}
    onClick={event => {
    const raw = toSvg(event.clientX, event.clientY);
    if (!raw) return;
    const point = { x: (raw.x - zoom.x) / zoom.k, y: (raw.y - zoom.y) / zoom.k };
    let index = 0, distance = Infinity;
    for (const i of view.indices) {
      const row = data.current[i];
      if (!row) continue;
      const [x, y] = view.project(row[1], row[2]);
      const difference = (point.x - x) ** 2 + (point.y - y) ** 2;
      if (difference < distance) { distance = difference; index = i; }
    }
    if (Number.isFinite(distance)) select(index);
  }}>
    <g className="eng-zoom-layer" transform={`translate(${zoom.x} ${zoom.y}) scale(${zoom.k})`}>
    <path className="eng-course-bed" d={view.line} />
    {[...view.bands].map(([shade, d]) => <path key={shade} className="eng-course-line" d={d}
      stroke={mode === 'ideal' || shade < 0 ? 'var(--eng-pink)' : mode === 'delta' ? gapColor(shade) : `hsl(${shade * 4} 72% 42%)`} />)}
    <path className={`eng-course-reference ${mode === 'ideal' ? 'synthetic' : ''}`} d={mode === 'ideal' ? view.ghostLine : view.reference} />
    </g>
    {deltas && corners.map((bend, index) => {
      const [x, y] = zp(view.project(...route[bend.apex]));
      const spot = badges[index];
      if (!spot) return null;
      const [bx, by] = spot;
      // Leader line from the apex to the nearest edge of its label.
      const ex = Math.max(bx - 31, Math.min(bx + 31, x)), ey = Math.max(by - 12, Math.min(by + 12, y));
      return <g key={'lead' + bend.number} className="eng-badge-lead"><line x1={x} y1={y} x2={ex} y2={ey} /><circle cx={x} cy={y} r="3" /></g>;
    })}
    {dot && <circle cx={zp(dot)[0]} cy={zp(dot)[1]} r="6" className="eng-active-dot" />}
    {ghost && <circle cx={zp(ghost)[0]} cy={zp(ghost)[1]} r={mode === 'ideal' ? 5 : 8} className={mode === 'ideal' ? 'eng-ghost-ideal' : 'eng-ghost-dot'} />}
    {ghost && mode !== 'ideal' && <text className="eng-ghost-tag" x={zp(ghost)[0]} y={zp(ghost)[1] - 13} textAnchor="middle">{data.comparison === 'ideal' ? 'best lap' : 'ghost'}</text>}
    {deltas && corners.map((bend, index) => {
      const [x, y] = zp(view.project(...route[bend.apex]));
      const spot = badges[index];
      if (!spot) return null;
      const [bx, by] = spot;
      const value = deltas.get(bend.number);
      const shown = value == null ? null : labelOf ? labelOf(value) : { text: (value < 0 ? '−' : '+') + Math.abs(value).toFixed(2), tone: value < 0 ? 'gain' : 'loss' };
      const label = shown?.text ?? '';
      return <g key={bend.number} className={'eng-badge' + (selected === bend.number ? ' selected' : '') + (shown?.tone ? ' ' + shown.tone : '')}
        role="button" tabIndex={0} aria-label={`Turn ${bend.number}${label ? ', ' + label + ' seconds' : ''}`} aria-pressed={selected === bend.number}
        onClick={event => { event.stopPropagation(); marker(bend); }}
        onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); marker(bend); } }}>
        {selected === bend.number && <circle cx={x} cy={y} r="17" className="eng-badge-ring" />}
        <rect x={bx - (label ? 30 : 15)} y={by - 12} width={label ? 60 : 30} height="24" rx="6" />
        <text x={label ? bx - 24 : bx} y={by + 5} textAnchor={label ? 'start' : 'middle'} className="eng-badge-turn">T{bend.number}</text>
        {label && <text x={bx + 25} y={by + 5} textAnchor="end" className="eng-badge-delta">{label}</text>}
      </g>;
    })}
    {!deltas && corners.filter(item => !corner || item.number === corner.number).map(bend => {
      const [x, y] = zp(view.project(...route[bend.apex]));
      return <g key={bend.number} className="eng-marker" role="button" tabIndex={0} aria-label={`Turn ${bend.number}`}
        transform={`translate(${x} ${y - 14})`} onClick={event => { event.stopPropagation(); marker(bend); }}
        onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); marker(bend); } }}>
        <circle r="9" /><text textAnchor="middle" y=".35em">{bend.number}</text></g>;
    })}
    <g className="eng-zoom-tools" onClick={event => event.stopPropagation()} onPointerDown={event => event.stopPropagation()}>
      {([['+', () => zoomBy(1.5)], ['−', () => zoomBy(1 / 1.5)], ...(zoom.k > 1 ? [['reset', () => setZoom({ k: 1, x: 0, y: 0 })]] : [])] as [string, () => void][]).map(([text, act], i) =>
        <g key={text} role="button" tabIndex={0} aria-label={text === '+' ? 'Zoom in' : text === '−' ? 'Zoom out' : 'Reset zoom'} className="eng-zoom-button"
          transform={`translate(${width - 46} ${height - 48 - i * 40})`} onClick={act}
          onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); act(); } }}>
          <rect x={text === 'reset' ? -18 : 0} width={text === 'reset' ? 54 : 36} height="34" rx="17" />
          <text x={text === 'reset' ? 9 : 18} y="22" textAnchor="middle" className={text === 'reset' ? 'small' : undefined}>{text}</text></g>)}
    </g>
  </svg>;
}

export function Traces({ data, cursor, corner, mode, ideal, select }: { data: Analysis; cursor: number; corner?: Bend;
  mode: 'pace' | 'inputs'; ideal: boolean; select: (index: number) => void }) {
  const distance = data.track.distance;
  const first = corner?.start ?? 0, last = corner?.end ?? distance.length - 1;
  const indices = steps(first, last, 650);
  const half = 49, width = 680, height = 98;
  const x = (i: number) => (distance[i] - distance[first]) / Math.max(1, distance[last] - distance[first]) * width;
  const series = (read: (i: number) => number | null, low: number, high: number) => {
    let connected = false;
    return indices.map(i => {
      const value = read(i);
      const segment = value == null ? '' : coordinate(x(i), 6 + (high - value) / (high - low) * (height - 12), connected);
      connected = value != null;
      return segment;
    }).join('');
  };
  // The theoretical best's ghost clock starts at 0, yours at the race clock: line them up at the first shared point,
  // so the gap reads 0 at the start line. Against the stitched lap itself, the backend's gap already does this.
  const ghostStart = data.current.findIndex((row, i) => row != null && data.ideal?.ghost[i] != null);
  const ghostShift = ideal && ghostStart >= 0 ? data.current[ghostStart]![0] - data.ideal!.ghost[ghostStart][0] : 0;
  const gap = (i: number) => {
    if (ideal && data.comparison === 'ideal') return data.curve[i] ?? null;
    const ghost = data.ideal?.ghost[i], current = data.current[i];
    return ideal && ghost && current ? current[0] - ghost[0] - ghostShift : data.curve[i] ?? null;
  };
  const max = Math.max(1, ...indices.map(i => Math.max(data.current[i]?.[3] ?? 0, data.reference[i]?.[3] ?? 0)));
  const extent = Math.max(.1, ...indices.map(i => Math.abs(gap(i) ?? 0)));
  // Every chart says what its colors are.
  const chart = (caption: string, value: string, paths: [string, string][], legend: [string, string][]) => <div className="eng-chart" key={caption}>
    <div><span>{caption}</span><span className="eng-chart-key">{legend.map(([style, label]) => <span key={label}><i className={style} />{label}</span>)}</span>
      <strong>{value}</strong></div><svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true"
      onClick={event => {
        const box = event.currentTarget.getBoundingClientRect();
        const px = (event.clientX - box.left) / box.width * width;
        let a = first, b = last;
        while (b - a > 1) { const mid = (a + b) >>> 1; if (x(mid) <= px) a = mid; else b = mid; }
        select(Math.abs(px - x(a)) < Math.abs(px - x(b)) ? a : b);
      }}>
      <line x1="0" x2={width} y1={half} y2={half} />
      {paths.map(([style, path]) => <path key={style} className={style} d={path} />)}
      <line x1={x(cursor)} x2={x(cursor)} y1="0" y2={height} className="eng-cursor" />
    </svg></div>;
  const here = data.current[cursor];
  const hereGap = gap(cursor);
  return <><div className="eng-charts">{mode === 'pace' ? <>
    {chart('Speed', here ? `${number(here[3] * 2.236936, 1)} mph` : '—', [
      ['eng-own', series(i => data.current[i]?.[3] ?? null, 0, max)], ['eng-ref', series(i => data.reference[i]?.[3] ?? null, 0, max)]],
      [['eng-own', 'You'], ...(data.comparison ? [['eng-ref', data.comparison === 'ideal' ? 'Theoretical best lap' : 'Ghost'] as [string, string]] : [])])}
    {(ideal ? !!data.ideal?.ghost.length : !!data.comparison) && chart(ideal ? 'Gap to your theoretical best lap' : 'Time gap, adding up along the lap', hereGap == null ? '—' : delta(hereGap), [
      ['eng-loss', series(i => gap(i) == null || gap(i)! < 0 ? null : gap(i), -extent, extent)],
      ['eng-gain', series(i => gap(i) == null || gap(i)! > 0 ? null : gap(i), -extent, extent)]],
      [['eng-loss', 'Behind (above the middle line)'], ['eng-gain', 'Ahead (below)']])}
  </> : chart('Brake · Throttle · Steering', `${number(distance[cursor] ?? 0)} m`, [
    ['eng-loss', series(i => data.current[i]?.[5] ?? null, -1, 1)], ['eng-gain', series(i => data.current[i]?.[6] ?? null, -1, 1)],
    ['eng-ref', series(i => data.current[i]?.[7] ?? null, -1, 1)], ['eng-loss dashed', series(i => data.reference[i]?.[5] ?? null, -1, 1)],
    ['eng-gain dashed', series(i => data.reference[i]?.[6] ?? null, -1, 1)], ['eng-ref dashed', series(i => data.reference[i]?.[7] ?? null, -1, 1)],
  ], [['eng-loss', 'Brake'], ['eng-gain', 'Throttle'], ['eng-ref', 'Steering'], ['eng-own dashed', 'Dashed: ghost']])}</div><input type="range" className="eng-range" min={first} max={last} value={cursor} aria-label="Seek by course distance" onChange={e => select(+e.target.value)} /></>;
}

export type Channel = 'speed' | 'throttle' | 'brake' | 'steering' | 'rpm' | 'gear' | 'power' | 'slip' | 'gap';
export const channelNames: Record<Channel, string> = { speed: 'Speed', throttle: 'Throttle', brake: 'Brake', steering: 'Steering',
  rpm: 'RPM', gear: 'Gear', power: 'Power', slip: 'Tire slip', gap: 'Time gap' };
export const channelOrder = Object.keys(channelNames) as Channel[];
/** Channels recorded for your attempt only: the ghost's full telemetry isn't loaded. */
const ownOnly: Channel[] = ['rpm', 'gear', 'power', 'slip'];
/** Older saved views used one combined inputs lane. */
export function readChannels(saved: unknown): Channel[] {
  if (!Array.isArray(saved)) return ['speed', 'throttle', 'brake', 'gap'];
  const names = saved.flatMap(item => item === 'inputs' ? ['throttle', 'brake'] : [item]);
  return channelOrder.filter(channel => names.includes(channel));
}

/** Zoom levels in metres of track shown around the cursor; 0 is the whole lap. */
export const traceSpans = [100, 200, 400, 800, 1600, 0];

function sampleAt(rows: Sample[], time: number) {
  let low = 0, high = rows.length - 1;
  if (high < 0 || time < rows[0].elapsed_seconds - 1 || time > rows[high].elapsed_seconds + 1) return undefined;
  while (high - low > 1) {
    const middle = (low + high) >>> 1;
    if (rows[middle].elapsed_seconds <= time) low = middle; else high = middle;
  }
  return Math.abs(rows[low].elapsed_seconds - time) <= Math.abs(rows[high].elapsed_seconds - time) ? rows[low] : rows[high];
}
const finite = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? value : null;
const slipOf = (row?: Sample) => {
  if (!row) return null;
  const values = wheels.map(([wheel]) => finite(row['tire_combined_slip_' + wheel])).filter((value): value is number => value != null);
  return values.length ? Math.max(...values.map(Math.abs)) : null;
};

/**
 * Stacked lanes plotted by course distance, you against the ghost, with every corner shaded.
 * With a span the view follows the replay: the cursor stays in the middle and the lap scrolls under it.
 */
export function LapTraces({ data, cursor, corner, channels, span, telemetry, select, selectCorner, setSpan }: { data: Analysis; cursor: number; corner?: Bend;
  channels: Channel[]; span: number; telemetry?: Sample[]; select: (index: number) => void; selectCorner: (bend: Bend) => void;
  /** Called with a new window width in metres (0 for the whole lap) when you pinch or ctrl-scroll. */
  setSpan?: (span: number) => void }) {
  const root = useRef<HTMLDivElement>(null);
  const drag = useRef<{ id: number; x: number; distance: number; moved: boolean; follow: boolean; from: number; to: number; width: number } | null>(null);
  const distance = data.track.distance;
  const total = distance.length - 1;
  const width = 1000;
  // Your own telemetry, looked up once per course point by the drive clock.
  const own = useMemo(() => telemetry?.length ? data.current.map(meter => meter ? sampleAt(telemetry, meter[4]) : undefined) : [],
    [data, telemetry]);
  const read: Record<Channel, (meters: (Meter | null)[], i: number) => number | null> = {
    speed: (rows, i) => rows[i]?.[3] ?? null,
    throttle: (rows, i) => rows[i]?.[6] ?? null,
    brake: (rows, i) => rows[i]?.[5] ?? null,
    steering: (rows, i) => rows[i]?.[7] ?? null,
    rpm: (rows, i) => rows === data.current ? finite(own[i]?.rpm) : null,
    gear: (rows, i) => rows === data.current ? finite(own[i]?.gear) : null,
    power: (rows, i) => rows === data.current ? (finite(own[i]?.power_w) == null ? null : own[i]!.power_w / 745.7) : null,
    slip: (rows, i) => rows === data.current ? slipOf(own[i]) : null,
    gap: (_rows, i) => data.comparison ? data.curve[i] ?? null : null,
  };
  // Scales come from the whole lap so lines don't jump as the view scrolls.
  const ranges = useMemo(() => {
    const extent = (channel: Channel, rows: (Meter | null)[][]) => {
      let low = Infinity, high = -Infinity;
      for (const meters of rows) for (let i = 0; i <= total; i++) {
        const value = read[channel](meters, i);
        if (value != null) { low = Math.min(low, value); high = Math.max(high, value); }
      }
      return Number.isFinite(low) ? [low, high] : null;
    };
    const both = [data.current, data.reference];
    const speed = extent('speed', both), rpm = extent('rpm', [data.current]), gear = extent('gear', [data.current]);
    const power = extent('power', [data.current]), slip = extent('slip', [data.current]), gap = extent('gap', [data.current]);
    const gapSize = Math.max(.1, Math.abs(gap?.[0] ?? 0), Math.abs(gap?.[1] ?? 0));
    return {
      speed: [0, Math.max(1, speed?.[1] ?? 1)], throttle: [0, 1], brake: [0, 1], steering: [-1, 1],
      rpm: rpm ? [0, Math.max(1, rpm[1])] : null, gear: gear ? [0, Math.max(1, gear[1]) + .5] : null,
      power: power ? [Math.min(0, power[0]), Math.max(1, power[1])] : null, slip: slip ? [0, Math.max(1, Math.min(3, slip[1]))] : null,
      gap: gap ? [-gapSize, gapSize] : null,
    } as Record<Channel, number[] | null>;
  }, [data, own]);

  // The window: a corner, the whole lap, or a stretch of track centred on the cursor.
  const follow = !corner && span > 0;
  const centre = distance[cursor] ?? 0;
  const from = corner ? distance[Math.max(0, corner.start - 8)] : follow ? centre - span / 2 : distance[0];
  const to = corner ? distance[Math.min(total, corner.end + 8)] : follow ? centre + span / 2 : distance[total];
  const indexAtDistance = (target: number) => {
    let low = 0, high = total;
    while (high - low > 1) { const middle = (low + high) >>> 1; if (distance[middle] <= target) low = middle; else high = middle; }
    return low;
  };
  const first = Math.max(0, indexAtDistance(from) - 1), last = Math.min(total, indexAtDistance(to) + 1);
  const indices = steps(first, last, 900);
  const x = (i: number) => (distance[i] - from) / Math.max(1, to - from) * width;
  const path = (channel: Channel, meters: (Meter | null)[], height: number) => {
    const [low, high] = ranges[channel]!;
    let connected = false;
    return indices.map(i => {
      const value = read[channel](meters, i);
      const segment = value == null ? '' : coordinate(x(i), 4 + (high - Math.max(low, Math.min(high, value))) / (high - low || 1) * (height - 8), connected);
      connected = value != null;
      return segment;
    }).join('');
  };
  const nearest = (target: number) => {
    const a = indexAtDistance(target), b = Math.min(total, a + 1);
    return Math.abs(distance[a] - target) <= Math.abs(distance[b] - target) ? a : b;
  };
  const moveTo = (target: number) => {
    const index = nearest(Math.max(distance[0], Math.min(distance[total], target)));
    if (index !== cursor) select(index);
  };
  // Video-editor style: drag scrubs. When the view follows the cursor, dragging slides the track under it instead.
  const down = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.button !== 0) return;
    const box = event.currentTarget.getBoundingClientRect();
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { id: event.pointerId, x: event.clientX, distance: distance[cursor] ?? 0, moved: false, follow, from, to, width: box.width };
    if (!follow) moveTo(from + (event.clientX - box.left) / box.width * (to - from));
  };
  const move = (event: ReactPointerEvent<SVGSVGElement>) => {
    const active = drag.current;
    if (!active || active.id !== event.pointerId) return;
    if (Math.abs(event.clientX - active.x) > 3) active.moved = true;
    if (!active.moved) return;
    if (active.follow) moveTo(active.distance - (event.clientX - active.x) / active.width * (active.to - active.from));
    else {
      const box = event.currentTarget.getBoundingClientRect();
      moveTo(active.from + (event.clientX - box.left) / box.width * (active.to - active.from));
    }
  };
  const up = (event: ReactPointerEvent<SVGSVGElement>) => {
    const active = drag.current;
    if (!active || active.id !== event.pointerId) return;
    drag.current = null;
    // A click without dragging jumps the replay to that spot.
    if (!active.moved && active.follow) {
      const box = event.currentTarget.getBoundingClientRect();
      moveTo(active.from + (event.clientX - box.left) / box.width * (active.to - active.from));
    }
  };
  // Two-finger swipe pans along the lap; pinch (or ctrl + scroll) zooms. Plain vertical scrolling still scrolls the page.
  const latest = useRef({ moveTo, span, setSpan, follow, from, to, cursorDistance: distance[cursor] ?? 0, lap: distance[total] - distance[0] });
  latest.current = { moveTo, span, setSpan, follow, from, to, cursorDistance: distance[cursor] ?? 0, lap: distance[total] - distance[0] };
  useEffect(() => {
    const element = root.current;
    if (!element) return;
    const wheel = (event: WheelEvent) => {
      const state = latest.current;
      const lanes = element.querySelector('.eng-lane svg')?.getBoundingClientRect();
      if (!lanes) return;
      const scale = event.deltaMode === 1 ? 18 : event.deltaMode === 2 ? lanes.width : 1;
      if (event.ctrlKey || event.metaKey) {
        if (!state.setSpan) return;
        event.preventDefault();
        const current = state.span || state.lap;
        const next = Math.max(50, Math.min(state.lap, current * Math.exp(event.deltaY * scale / 160)));
        state.setSpan(next >= state.lap * .97 ? 0 : Math.round(next));
        return;
      }
      const sideways = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.shiftKey ? event.deltaY : 0;
      if (!sideways) return;
      event.preventDefault();
      state.moveTo(state.cursorDistance + sideways * scale / lanes.width * (state.to - state.from));
    };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, []);
  const bends = data.track.corners.filter(bend => distance[bend.end] >= from && distance[bend.start] <= to);
  const bands = (height: number) => bends.map(bend => <rect key={bend.number} x={x(bend.start)} y="0"
    width={Math.max(1, x(bend.end) - x(bend.start))} height={height} className={'eng-band' + (corner?.number === bend.number ? ' selected' : '')} />);
  // Drop corner labels that would sit on top of the previous one.
  let lastLabel = -Infinity;
  const labels = bends.filter(bend => {
    const at = x(bend.apex);
    if (at < 0 || at > width || at - lastLabel < 34) return false;
    lastLabel = at;
    return true;
  });
  const here = data.current[cursor], there = data.reference[cursor];
  const pct = (value?: number | null) => value == null ? '—' : number(value * 100) + '%';
  const versus = (mine: string, ghost: string | null) => ghost == null ? mine : `${mine} · ${data.comparison === 'ideal' ? 'best lap' : 'ghost'} ${ghost}`;
  const value: Record<Channel, string> = {
    speed: here ? versus(`${number(here[3] * 2.236936)} mph`, there ? number(there[3] * 2.236936) : null) : '—',
    throttle: here ? versus(pct(here[6]), there ? pct(there[6]) : null) : '—',
    brake: here ? versus(pct(here[5]), there ? pct(there[5]) : null) : '—',
    steering: here ? versus(pct(here[7]), there ? pct(there[7]) : null) : '—',
    rpm: read.rpm(data.current, cursor) == null ? '—' : number(read.rpm(data.current, cursor)!) + ' rpm',
    gear: read.gear(data.current, cursor) == null ? '—' : String(read.gear(data.current, cursor)),
    power: read.power(data.current, cursor) == null ? '—' : number(read.power(data.current, cursor)!) + ' hp',
    slip: read.slip(data.current, cursor) == null ? '—' : number(read.slip(data.current, cursor)!, 2) + ' peak wheel',
    gap: data.curve[cursor] == null ? '—' : delta(data.curve[cursor]!),
  };
  const heights: Record<Channel, number> = { speed: 78, throttle: 40, brake: 40, steering: 52, rpm: 52, gear: 40, power: 52, slip: 48, gap: 56 };
  const style: Record<Channel, string> = { speed: 'eng-own', throttle: 'eng-throttle', brake: 'eng-brake', steering: 'eng-steer',
    rpm: 'eng-rpm', gear: 'eng-gear', power: 'eng-power', slip: 'eng-slip', gap: '' };
  const cursorX = x(cursor);
  return <div className="eng-lanes" ref={root}>
    <div className="eng-lane-labels" aria-hidden="true"><span />
      <div>{labels.map(bend => <button type="button" tabIndex={-1} key={bend.number} style={{ left: (x(bend.apex) / width * 100) + '%' }}
        className={corner?.number === bend.number ? 'selected' : ''} onClick={() => selectCorner(bend)}>T{bend.number}</button>)}</div></div>
    {channels.filter(channel => ranges[channel]).map(channel => {
      const height = heights[channel];
      return <div className="eng-lane" key={channel}>
        <div className="eng-lane-name"><span>{channelNames[channel]}{ownOnly.includes(channel) && <small> · you</small>}</span><strong>{value[channel]}</strong></div>
        <svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" style={{ height }} aria-hidden="true"
          onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { drag.current = null; }}>
          {bands(height)}
          {(channel === 'gap' || channel === 'steering') && <line x1="0" x2={width} y1={height / 2} y2={height / 2} className="eng-zero" />}
          {channel === 'gap' ? <>
            <path className="eng-loss" d={path('gap', data.current, height).replace(/,(-?[\d.]+)/g, (_, y) => ',' + Math.min(+y, height / 2).toFixed(2))} />
            <path className="eng-gain" d={path('gap', data.current, height).replace(/,(-?[\d.]+)/g, (_, y) => ',' + Math.max(+y, height / 2).toFixed(2))} />
          </> : <>
            {!ownOnly.includes(channel) && <path className={style[channel] + ' dashed' + (channel === 'speed' ? ' eng-ref' : '')} d={path(channel, data.reference, height)} />}
            <path className={style[channel]} d={path(channel, data.current, height)} />
          </>}
          {cursorX >= 0 && cursorX <= width && <line x1={cursorX} x2={cursorX} y1="0" y2={height} className="eng-cursor" />}
        </svg>
      </div>;
    })}
    <div className="eng-lane-axis"><span />
      <div><span>{number(Math.max(0, from))} m</span><span>{number(Math.min(distance[total], to))} m</span></div></div>
  </div>;
}

import { useMemo } from 'react';
import { delta, number } from './model';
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

export function CourseMap({ data, cursor, corner, mode, select, marker, ghostClock }: { data: Analysis; cursor: number;
  corner?: Bend; mode: 'speed' | 'delta' | 'ideal'; select: (index: number) => void; marker: (bend: Bend) => void; ghostClock: number | null }) {
  const { route, corners } = data.track;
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
    const scale = Math.min(620 / Math.max(1, xmax - xmin), 236 / Math.max(1, zmax - zmin));
    const project = (x: number, z: number): [number, number] => [360 + (x - (xmin + xmax) / 2) * scale, 150 - (z - (zmin + zmax) / 2) * scale];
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
    return { project, indices, line, reference: trace(data.reference), bands, synthetic, ghostLine, timed };
  }, [data, route, corner, mode]);
  const active = data.current[cursor];
  const reference = data.reference[cursor];
  let dot = active ? view.project(active[1], active[2]) : null;
  let ghost = reference && mode !== 'ideal' ? view.project(reference[1], reference[2]) : null;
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
  return <svg viewBox="0 0 720 300" className="eng-course" aria-label="Interactive course map" onClick={event => {
    const matrix = event.currentTarget.getScreenCTM();
    if (!matrix) return;
    const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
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
    <path className="eng-course-bed" d={view.line} />
    <path className={`eng-course-reference ${mode === 'ideal' ? 'synthetic' : ''}`} d={mode === 'ideal' ? view.ghostLine : view.reference} />
    {[...view.bands].map(([shade, d]) => <path key={shade} className="eng-course-line" d={d}
      stroke={mode === 'ideal' || shade < 0 ? 'var(--eng-pink)' : mode === 'delta' && shade === 15 ? '#b7aebf' : `hsl(${shade * 4} 78% 64%)`} />)}
    {corners.filter(item => !corner || item.number === corner.number).map(bend => {
      const [x, y] = view.project(...route[bend.apex]);
      return <g key={bend.number} className="eng-marker" role="button" tabIndex={0} aria-label={`Turn ${bend.number}`}
        transform={`translate(${x} ${y - 14})`} onClick={event => { event.stopPropagation(); marker(bend); }}
        onKeyDown={event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); marker(bend); } }}>
        <circle r="9" /><text textAnchor="middle" y=".35em">{bend.number}</text></g>;
    })}
    {ghost && <circle cx={ghost[0]} cy={ghost[1]} r="5" className={mode === 'ideal' ? 'eng-ghost-ideal' : 'eng-ghost-dot'} />}
    {dot && <circle cx={dot[0]} cy={dot[1]} r="5" className="eng-active-dot" />}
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
  const gap = (i: number) => {
    const ghost = data.ideal?.ghost[i], current = data.current[i];
    return ideal && ghost && current ? current[0] - ghost[0] : data.curve[i] ?? null;
  };
  const max = Math.max(1, ...indices.map(i => Math.max(data.current[i]?.[3] ?? 0, data.reference[i]?.[3] ?? 0)));
  const extent = Math.max(.1, ...indices.map(i => Math.abs(gap(i) ?? 0)));
  const chart = (caption: string, value: string, paths: [string, string][]) => <div className="eng-chart" key={caption}>
    <div><span>{caption}</span><strong>{value}</strong></div><svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" aria-hidden="true"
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
      ['eng-own', series(i => data.current[i]?.[3] ?? null, 0, max)], ['eng-ref', series(i => data.reference[i]?.[3] ?? null, 0, max)]])}
    {(ideal ? !!data.ideal?.ghost.length : !!data.comparison) && chart(ideal ? 'Gap to synthetic ghost' : 'Cumulative time gap', hereGap == null ? '—' : delta(hereGap), [
      ['eng-loss', series(i => gap(i) == null ? null : Math.max(0, gap(i)!), -extent, extent)],
      ['eng-gain', series(i => gap(i) == null ? null : Math.min(0, gap(i)!), -extent, extent)]])}
  </> : chart('Brake · Throttle · Steering', `${number(distance[cursor] ?? 0)} m`, [
    ['eng-loss', series(i => data.current[i]?.[5] ?? null, -1, 1)], ['eng-gain', series(i => data.current[i]?.[6] ?? null, -1, 1)],
    ['eng-ref', series(i => data.current[i]?.[7] ?? null, -1, 1)], ['eng-loss dashed', series(i => data.reference[i]?.[5] ?? null, -1, 1)],
    ['eng-gain dashed', series(i => data.reference[i]?.[6] ?? null, -1, 1)], ['eng-ref dashed', series(i => data.reference[i]?.[7] ?? null, -1, 1)],
  ])}</div><input type="range" className="eng-range" min={first} max={last} value={cursor} aria-label="Seek by course distance" onChange={e => select(+e.target.value)} /></>;
}

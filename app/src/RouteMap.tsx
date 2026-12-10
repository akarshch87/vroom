import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Crosshair, MapPin, Maximize, Minus, Plus } from 'lucide-react';
import { indexAt, type MapImage, type Point } from './model';

type XY = [number, number];
const world = (point: Point): XY => [
  2089486 + (point.x + 119.49154) * (-2601 / -6985.27796),
  2087415 + (point.z - 3888.595) * (2141 / -5751.675)
];
const tileUrl = 'https://tiles.mapgenie.io/games/forza-horizon-6/one/default-v2';
const speedPalette = [[200, 30, 50], [214, 92, 24], [196, 140, 0], [112, 150, 20], [22, 138, 74]];
const ownColor = '#e0357c', ghostColor = '#1f78b4';
const followMargin = 128;
const speedSteps = 40;

export function speedColor(mph: number, top: number) {
  const shade = Math.max(0, Math.min(1, (Number.isFinite(mph) ? mph : 0) / Math.max(1, top))) * (speedPalette.length - 1);
  const index = Math.min(speedPalette.length - 2, Math.floor(shade));
  const left = speedPalette[index], right = speedPalette[index + 1];
  return 'rgb(' + left.map((value, i) => Math.round(value + (right[i] - value) * (shade - index))).join(',') + ')';
}

function locationAt(path: Point[], seconds: number, resampled: boolean) {
  const index = Math.max(0, indexAt(path, seconds));
  const point = path[index];
  if (!point) return null;
  const next = path[index + 1];
  const gap = next ? next.elapsed_seconds - point.elapsed_seconds : 0;
  if (!next || gap <= 0 || (!resampled && (gap >= 2 || Math.hypot(next.x - point.x, next.z - point.z) > 250))) return point;
  const fraction = Math.max(0, Math.min(1, (seconds - point.elapsed_seconds) / gap));
  return { ...point, x: point.x + (next.x - point.x) * fraction, z: point.z + (next.z - point.z) * fraction };
}
type Props = { points: Point[]; cursorPoints?: Point[]; time: number; seek: (time: number) => void; custom?: MapImage | null;
  other?: Point[]; otherTime?: number; markers?: { index: number; label: string }[]; differences?: number[];
  resampled?: boolean; ghostMode?: 'clock' | 'distance'; setGhostMode?: (mode: 'clock' | 'distance') => void };

export function RouteMap({ points, cursorPoints = points, time, seek, custom, other, otherTime = time, markers, differences,
  resampled = false, ghostMode, setGhostMode }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const route = useRef<HTMLCanvasElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  const channelId = useId();
  const [camera, setCamera] = useState<{ center: XY | null; scale: number | null; mode: 'car' | 'fit' | 'free' }>({
    center: null, scale: null, mode: 'car'
  });
  const [loaded, setLoaded] = useState('');
  const [mode, setMode] = useState('speed');
  const margin = camera.mode === 'car' ? followMargin : 0;
  const dragging = useRef<{ x: number; y: number; initial: [number, number] } | null>(null);
  useEffect(() => {
    const element = frame.current!;
    const observer = new ResizeObserver(([entry]) => setSize([entry.contentRect.width, entry.contentRect.height]));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const bounds = useMemo(() => {
    if (!points.length) return null;
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity, high = 1;
    for (const point of [...points, ...(other || [])]) {
      const [x, y] = world(point);
      left = Math.min(left, x); right = Math.max(right, x);
      top = Math.min(top, y); bottom = Math.max(bottom, y);
      high = Math.max(high, point.speed_mph);
    }
    return { left, right, top, bottom, high };
  }, [points, other]);
  const projection = useMemo(() => {
    if (!bounds || !size[0] || !size[1]) return null;
    const { left, right, top, bottom, high } = bounds;
    const fit = Math.min(5, Math.max(1, size[0] - 48) / Math.max(20, right - left),
      Math.max(1, size[1] - 48) / Math.max(20, bottom - top));
    const scale = camera.mode === 'fit' ? fit : camera.scale ?? Math.max(1.25, fit);
    const center: XY = camera.mode === 'fit' ? [(left + right) / 2, (top + bottom) / 2]
      : camera.center ?? world(points[0]);
    const width = size[0] + margin * 2, height = size[1] + margin * 2;
    const origin = [center[0] - width / (2 * scale), center[1] - height / (2 * scale)];
    const project = (point: Point) => {
      const [x, y] = world(point);
      return [(x - origin[0]) * scale, (y - origin[1]) * scale];
    };
    const zoom = Math.max(10, Math.min(14, Math.round(14 + Math.log2(scale))));
    const unit = 256 * 2 ** (14 - zoom);
    const tiles: { url: string; x: number; y: number; side: number }[] = [];
    if (!custom && unit * scale >= 32) {
      for (let y = Math.floor(origin[1] / unit); y <= Math.floor((origin[1] + height / scale) / unit); y++) {
        for (let x = Math.floor(origin[0] / unit); x <= Math.floor((origin[0] + width / scale) / unit); x++) {
          tiles.push({ url: [tileUrl, zoom, y, x + '.jpg'].join('/'), x: (x * unit - origin[0]) * scale,
            y: (y * unit - origin[1]) * scale, side: unit * scale });
        }
      }
    }
    return { project, tiles, high, center, scale, width, height };
  }, [points, bounds, size, camera, custom, margin]);

  const currentPoint = locationAt(cursorPoints, time, resampled);
  const center = currentPoint && camera.mode === 'car' ? world(currentPoint) : projection?.center;
  const shift = projection && center ? (projection.center[0] - center[0]) * projection.scale : 0;
  const lift = projection && center ? (projection.center[1] - center[1]) * projection.scale : 0;
  useLayoutEffect(() => {
    if (!center || !projection || camera.mode !== 'car') return;
    if (Math.abs(shift) > margin / 2 || Math.abs(lift) > margin / 2) {
      setCamera({ center, scale: projection.scale, mode: 'car' });
    }
  }, [center, shift, lift, projection, margin, camera.mode]);

  const zoom = (factor: number, x = 0, y = 0) => {
    if (!projection || !center) return;
    const previous = projection.scale;
    const scale = Math.max(.025, Math.min(128, previous * factor));
    setCamera({ scale, mode: camera.mode === 'fit' || x || y ? 'free' : camera.mode,
      center: [center[0] + x * (1 / previous - 1 / scale), center[1] + y * (1 / previous - 1 / scale)] });
  };
  useEffect(() => {
    const element = frame.current;
    if (!element || !projection) return;
    const wheel = (event: WheelEvent) => {
      if (event.target !== canvas.current) return;
      event.preventDefault();
      const box = element.getBoundingClientRect();
      zoom(Math.exp(Math.max(-1, Math.min(1, -event.deltaY * (event.deltaMode === 1 ? .06 : .002)))),
        event.clientX - box.left - box.width / 2, event.clientY - box.top - box.height / 2);
    };
    element.addEventListener('wheel', wheel, { passive: false });
    return () => element.removeEventListener('wheel', wheel);
  }, [projection, camera.mode, center?.[0], center?.[1]]);

  const tileKey = projection?.tiles.map(tile => tile.url).join() || '';
  const tileReady = loaded === tileKey && !!tileKey;
  useEffect(() => {
    const view = route.current;
    if (!view || !projection) return;
    const ratio = window.devicePixelRatio || 1;
    // Resizing a canvas throws away its memory and makes the graphics card allocate a new one; only do it when the size changes.
    const pixelWidth = Math.round(projection.width * ratio), pixelHeight = Math.round(projection.height * ratio);
    if (view.width !== pixelWidth) view.width = pixelWidth;
    if (view.height !== pixelHeight) view.height = pixelHeight;
    const ctx = view.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, projection.width, projection.height);
    ctx.lineJoin = ctx.lineCap = 'round';

    function line(path: Point[], reference = false) {
      if (!ctx || !projection) return;
      const sections: { x: number; y: number; index: number }[][] = [];
      let section: typeof sections[number] = [];
      const disconnects = (a: Point, b: Point) => !resampled && !reference
        && (b.elapsed_seconds - a.elapsed_seconds > 3 || Math.hypot(b.x - a.x, b.z - a.z) > 250);
      path.forEach((point, index) => {
        const previous = path[index - 1], next = path[index + 1];
        if (!previous || disconnects(previous, point)) { section = []; sections.push(section); }
        const [x, y] = projection.project(point);
        const tail = section.at(-1);
        if (!tail || !next || disconnects(point, next) || Math.hypot(x - tail.x, y - tail.y) >= 1.4) section.push({ x, y, index });
      });
      ctx.beginPath();
      for (const points of sections) {
        ctx.moveTo(points[0].x, points[0].y);
        for (const point of points.slice(1)) ctx.lineTo(point.x, point.y);
      }
      ctx.strokeStyle = '#2b2721'; ctx.lineWidth = reference ? 7 : 9; ctx.stroke();
      if (reference) {
        ctx.setLineDash([6, 4]);
        ctx.strokeStyle = ghostColor; ctx.lineWidth = 3; ctx.stroke();
        ctx.setLineDash([]);
        return;
      }
      // Speed is shown in small colour steps so the whole route draws as a few strokes, one per colour.
      // Stroking every segment on its own (with its own blend) made the graphics card stall for a quarter
      // of a second whenever the map followed the car, which froze the gameplay video too.
      const top = projection.high;
      function color(index: number) {
        const point = path[index];
        const drift = differences?.[index] ?? 0;
        if (mode === 'delta' && differences) return drift < -.06 ? '#0f9a57' : drift > .06 ? '#d11a34' : '#312f2b';
        if (mode === 'drive') return (point.brake ?? 0) > 20 ? '#d11a34' : (point.throttle ?? 0) > 180 ? '#138a5e' : '#5f748c';
        const step = Math.round(Math.max(0, Math.min(1, (Number.isFinite(point.speed_mph) ? point.speed_mph : 0) / Math.max(1, top))) * speedSteps);
        return speedColor(step / speedSteps * Math.max(1, top), top);
      }
      const strokes = new Map<string, { x: number; y: number }[][]>();
      for (const points of sections) {
        let run: { x: number; y: number }[] | null = null, runColor = '';
        for (let i = 1; i < points.length; i++) {
          const a = points[i - 1], b = points[i];
          if (Math.max(a.x, b.x) < -5 || Math.min(a.x, b.x) > projection.width + 5 ||
            Math.max(a.y, b.y) < -5 || Math.min(a.y, b.y) > projection.height + 5) { run = null; continue; }
          const shade = color(b.index);
          if (run && shade === runColor) { run.push(b); continue; }
          run = [a, b]; runColor = shade;
          const list = strokes.get(shade);
          if (list) list.push(run); else strokes.set(shade, [run]);
        }
      }
      ctx.lineWidth = 4.5;
      for (const [shade, runs] of strokes) {
        ctx.beginPath();
        for (const run of runs) {
          ctx.moveTo(run[0].x, run[0].y);
          for (let i = 1; i < run.length; i++) ctx.lineTo(run[i].x, run[i].y);
        }
        ctx.strokeStyle = shade; ctx.stroke();
      }
    }
    function dot(point: Point | undefined, color: string, radius: number) {
      if (!ctx || !projection || !point) return;
      const [x, y] = projection.project(point);
      ctx.beginPath(); ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fillStyle = color; ctx.fill(); ctx.lineWidth = 2.5; ctx.strokeStyle = '#faf8f3'; ctx.stroke();
    }
    if (other) line(other, true);
    line(points);
    for (const marker of markers || []) {
      const point = points[marker.index];
      if (!point) continue;
      dot(point, '#cd881e', 9);
      const [x, y] = projection.project(point);
      ctx.fillStyle = '#faf8f3'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.font = '700 8px Segoe UI'; ctx.fillText(marker.label, x, y);
    }
    dot(points[0], '#6e6960', 4.5);
  }, [points, other, projection, size, mode, markers, differences, resampled]);
  useEffect(() => {
    const view = canvas.current;
    if (!view || !projection) return;
    const ratio = window.devicePixelRatio || 1;
    const width = Math.round(size[0] * ratio), height = Math.round(size[1] * ratio);
    if (view.width !== width) view.width = width;
    if (view.height !== height) view.height = height;
    const ctx = view.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.clearRect(0, 0, size[0], size[1]);

    function cursor(path: Point[], seconds: number, isGhost = false) {
      const point = locationAt(path, seconds, isGhost || resampled);
      if (!point || !ctx || !projection) return;
      const [projectedX, projectedY] = projection.project(point);
      const x = projectedX - margin + shift, y = projectedY - margin + lift;
      const inset = 14;
      const u = Math.max(inset, Math.min(size[0] - inset, x)), v = Math.max(inset, Math.min(size[1] - inset, y));
      const clipped = x < 0 || x > size[0] || y < 0 || y > size[1];
      if (isGhost && clipped) {
        ctx.save();
        ctx.translate(u, v);
        ctx.rotate(Math.atan2(y - v, x - u));
        ctx.beginPath(); ctx.moveTo(9, 0); ctx.lineTo(-6, -7); ctx.lineTo(-6, 7); ctx.closePath();
        ctx.fillStyle = ghostColor; ctx.fill(); ctx.strokeStyle = '#faf8f3'; ctx.lineWidth = 2; ctx.stroke();
        ctx.restore();
        return;
      }
      ctx.beginPath();
      if (isGhost) {
        ctx.moveTo(x, y - 13); ctx.lineTo(x + 13, y); ctx.lineTo(x, y + 13); ctx.lineTo(x - 13, y); ctx.closePath();
        ctx.strokeStyle = '#faf8f3'; ctx.lineWidth = 5; ctx.stroke();
        ctx.strokeStyle = ghostColor; ctx.lineWidth = 2.5;
      } else {
        ctx.arc(x, y, 6.5, 0, Math.PI * 2);
        ctx.fillStyle = ownColor; ctx.fill(); ctx.strokeStyle = '#faf8f3'; ctx.lineWidth = 2;
      }
      ctx.stroke();
    }
    cursor(cursorPoints, time);
    if (other) cursor(other, otherTime, true);
  }, [cursorPoints, other, projection, size, time, otherTime, margin, shift, lift, resampled]);

  const terrain = custom && projection && (() => {
    const [left, right, top, bottom] = custom.bounds;
    const [x1, y1] = projection.project({ x: left, z: top } as Point);
    const [x2, y2] = projection.project({ x: right, z: bottom } as Point);
    return <img alt="" className="map-image" src={custom.src} style={{ left: Math.min(x1, x2), top: Math.min(y1, y2),
      width: Math.abs(x1 - x2), height: Math.abs(y1 - y2), transform: 'scale(' + Math.sign(x2 - x1) + ',' + Math.sign(y2 - y1) + ')' }} />;
  })();
  return <div className="route-map" ref={frame} onPointerDown={event => {
    if (event.target !== canvas.current || !projection || !center || event.button !== 0) return;
    dragging.current = { x: event.clientX, y: event.clientY, initial: center };
    event.currentTarget.setPointerCapture(event.pointerId);
  }} onPointerMove={event => {
    const start = dragging.current;
    if (!start || !projection || Math.hypot(event.clientX - start.x, event.clientY - start.y) < 4) return;
    setCamera({ mode: 'free', scale: projection.scale, center: [
      start.initial[0] - (event.clientX - start.x) / projection.scale,
      start.initial[1] - (event.clientY - start.y) / projection.scale
    ] });
  }} onPointerCancel={() => { dragging.current = null; }} onPointerUp={event => {
    const start = dragging.current;
    dragging.current = null;
    if (!start || !projection || Math.hypot(event.clientX - start.x, event.clientY - start.y) >= 4) return;
    const box = event.currentTarget.getBoundingClientRect();
    let nearest = -1, smallest = 16;
    points.forEach((point, index) => {
      const [x, y] = projection.project(point);
      const distance = Math.hypot(x - margin + shift + box.left - event.clientX, y - margin + lift + box.top - event.clientY);
      if (distance < smallest) { nearest = index; smallest = distance; }
    });
    if (nearest >= 0) seek(points[nearest].elapsed_seconds);
  }}>
    {projection ? <>
      <div className="map-scene" style={{ left: -margin, top: -margin, width: projection.width, height: projection.height,
        transform: `translate3d(${shift}px,${lift}px,0)` }}>
        {terrain}
        {!custom && projection.tiles.map(tile => <img alt="" draggable={false} key={tile.url}
          src={tile.url} className="map-image" style={{ left: tile.x, top: tile.y, width: tile.side + 1, height: tile.side + 1 }}
          onLoad={() => setLoaded(tileKey)} onError={event => { event.currentTarget.style.visibility = 'hidden'; }} />)}
        <canvas ref={route} aria-hidden="true" />
      </div>
      {other && <div className="map-ghost-legend"><span className="own">You</span><span className="reference">Ghost</span>
        {setGhostMode && <select aria-label="Ghost alignment" value={ghostMode} onChange={event => setGhostMode(event.target.value as 'clock' | 'distance')}>
          <option value="clock">Race clock</option><option value="distance">Match position</option>
        </select>}
      </div>}
      <canvas ref={canvas} aria-label="Route map. Click a route point to seek." />
      <div className="map-tools">
        <button title="Zoom in" aria-label="Zoom in" disabled={projection.scale >= 128} onClick={() => zoom(1.6)}><Plus size={15} /></button>
        <button title="Zoom out" aria-label="Zoom out" disabled={projection.scale <= .025} onClick={() => zoom(1 / 1.6)}><Minus size={15} /></button>
        <button title="Keep the car centered at this zoom" aria-label="Follow car on map" aria-pressed={camera.mode === 'car'}
          className={camera.mode === 'car' ? 'active' : ''} onClick={() => setCamera({
          scale: projection.scale, center: center ?? null, mode: camera.mode === 'car' ? 'free' : 'car'
        })}><Crosshair size={15} /></button>
        <button title="Fit entire route" aria-label="Fit entire route" onClick={() => setCamera({ scale: null, center: null, mode: 'fit' })}><Maximize size={15} /></button>
      </div>
      <div className="map-legend">
        <label className="visually-hidden" htmlFor={channelId}>Route color</label>
        <select id={channelId} value={mode === 'delta' && !differences ? 'speed' : mode} onChange={event => setMode(event.target.value)}>
          <option value="speed">Speed</option><option value="drive">Pedals</option>
          {differences && <option value="delta">Time delta</option>}
        </select>
        <span className={'legend-gradient ' + (mode === 'delta' && !differences ? 'speed' : mode)} />
      </div>
      <span className="map-credit">{custom ? 'Calibrated map' : tileReady ? 'MapGenie · FH6' : 'Route view'}</span>
    </> : <div className="empty"><MapPin size={27} /><span>No route data</span></div>}
  </div>;
}

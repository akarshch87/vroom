import { useEffect, useMemo, useRef, useState } from 'react';
import { Crosshair, MapPin, Minus, Plus } from 'lucide-react';
import { indexAt, type MapImage, type Point } from './model';

const world = (point: Point) => [
  2089486 + (point.x + 119.49154) * (-2601 / -6985.27796),
  2087415 + (point.z - 3888.595) * (2141 / -5751.675)
];
const tileUrl = 'https://tiles.mapgenie.io/games/forza-horizon-6/one/default-v2';
const mapColors = ['#61cafa', '#50e2bc', '#d6f96a', '#f6b55a', '#ff647c'];
type Props = { points: Point[]; time: number; seek: (time: number) => void; custom?: MapImage | null;
  other?: Point[]; markers?: { index: number; label: string }[]; differences?: number[] };

export function RouteMap({ points, time, seek, custom, other, markers, differences }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const route = useRef<HTMLCanvasElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  const [level, setLevel] = useState(0);
  const [failed, setFailed] = useState('');
  const [loaded, setLoaded] = useState('');
  const [mode, setMode] = useState('speed');
  const dragging = useRef<{ x: number; y: number; initial: [number, number] } | null>(null);
  const [pan, setPan] = useState<[number, number]>([0, 0]);
  useEffect(() => {
    const element = frame.current!;
    const observer = new ResizeObserver(([entry]) => setSize([entry.contentRect.width, entry.contentRect.height]));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const projection = useMemo(() => {
    if (!points.length || !size[0] || !size[1]) return null;
    let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity, high = 1;
    for (const point of [...points, ...(other || [])]) {
      const [x, y] = world(point);
      left = Math.min(left, x); right = Math.max(right, x);
      top = Math.min(top, y); bottom = Math.max(bottom, y);
      high = Math.max(high, point.speed_mph);
    }
    const fit = Math.min(Math.max(1, size[0] - 75) / Math.max(50, right - left),
      Math.max(1, size[1] - 90) / Math.max(50, bottom - top));
    const scale = Math.min(fit, 5) * Math.pow(1.6, level);
    const origin = [(left + right) / 2 - (size[0] / 2 + pan[0]) / scale,
                    (top + bottom) / 2 - (size[1] / 2 + pan[1]) / scale];
    const project = (point: Point) => {
      const [x, y] = world(point);
      return [(x - origin[0]) * scale, (y - origin[1]) * scale];
    };
    const zoom = Math.max(10, Math.min(14, Math.round(14 + Math.log2(scale))));
    const unit = 256 * 2 ** (14 - zoom);
    const tiles: { url: string; x: number; y: number; side: number }[] = [];
    if (!custom) {
      for (let y = Math.floor(origin[1] / unit); y <= Math.floor((origin[1] + size[1] / scale) / unit); y++) {
        for (let x = Math.floor(origin[0] / unit); x <= Math.floor((origin[0] + size[0] / scale) / unit); x++) {
          tiles.push({ url: [tileUrl, zoom, y, x + '.jpg'].join('/'), x: (x * unit - origin[0]) * scale,
            y: (y * unit - origin[1]) * scale, side: unit * scale });
        }
      }
    }
    return { project, tiles, high };
  }, [points, other, size, level, pan, custom]);

  const tileKey = projection?.tiles.map(tile => tile.url).join() || '';
  const tileReady = loaded === tileKey && !!tileKey;
  useEffect(() => {
    const view = route.current;
    if (!view || !projection) return;
    const ratio = window.devicePixelRatio || 1;
    view.width = Math.round(size[0] * ratio);
    view.height = Math.round(size[1] * ratio);
    const ctx = view.getContext('2d');
    if (!ctx) return;
    ctx.scale(ratio, ratio);
    ctx.lineJoin = ctx.lineCap = 'round';

    function line(path: Point[], reference = false) {
      if (!ctx || !projection) return;
      for (let i = 1; i < path.length; i++) {
        const a = path[i - 1], b = path[i];
        if (b.elapsed_seconds - a.elapsed_seconds > 3 || Math.hypot(b.x - a.x, b.z - a.z) > 250) continue;
        const [x, y] = projection.project(a), [u, v] = projection.project(b);
        const speed = Math.round(b.speed_mph / projection.high * (mapColors.length - 1));
        const drift = differences?.[i] ?? 0;
        const shade = mode === 'delta' ? (drift < -0.06 ? '#4de8b1' : drift > 0.06 ? '#fb7487' : '#d6f96a')
          : mode === 'drive' ? ((b.brake ?? 0) > 20 ? '#fb7487' : (b.throttle ?? 0) > 180 ? '#6ce3be' : '#768da8')
          : mapColors[speed];
        ctx.beginPath();
        ctx.moveTo(x, y); ctx.lineTo(u, v);
        ctx.strokeStyle = '#0b1119d9'; ctx.lineWidth = reference ? 4 : 8; ctx.stroke();
        ctx.strokeStyle = reference ? '#aabaff' : shade; ctx.lineWidth = reference ? 2 : 3.5; ctx.stroke();
      }
    }
    function dot(point: Point | undefined, color: string, radius: number) {
      if (!ctx || !projection || !point) return;
      const [x, y] = projection.project(point);
      ctx.beginPath(); ctx.arc(x, y, radius, 0, Math.PI * 2);
      ctx.fillStyle = color; ctx.fill(); ctx.lineWidth = 2.5; ctx.strokeStyle = '#121820'; ctx.stroke();
    }
    line(points);
    if (other) line(other, true);
    for (const marker of markers || []) {
      const point = points[marker.index];
      if (!point) continue;
      dot(point, '#f5bc65', 9);
      const [x, y] = projection.project(point);
      ctx.fillStyle = '#161c23'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      ctx.font = '700 8px Segoe UI'; ctx.fillText(marker.label, x, y);
    }
    dot(points[0], '#95aaae', 4.5);
  }, [points, other, projection, size, mode, markers, differences]);
  useEffect(() => {
    const view = canvas.current;
    if (!view || !projection) return;
    const ratio = window.devicePixelRatio || 1;
    view.width = Math.round(size[0] * ratio);
    view.height = Math.round(size[1] * ratio);
    const ctx = view.getContext('2d');
    if (!ctx) return;
    ctx.scale(ratio, ratio);

    function cursor(path: Point[], color: string) {
      const current = indexAt(path, time);
      const point = path[Math.max(0, current)];
      if (!point || !ctx || !projection) return;
      const [x, y] = projection.project(point);
      const next = path[current + 1];
      const gap = next ? next.elapsed_seconds - point.elapsed_seconds : 0;
      const fraction = gap > 0 && gap < 3 && Math.hypot(next.x - point.x, next.z - point.z) <= 250
        ? Math.max(0, Math.min(1, (time - point.elapsed_seconds) / gap)) : 0;
      const [u, v] = fraction ? projection.project(next) : [x, y];
      ctx.beginPath();
      ctx.arc(x + (u - x) * fraction, y + (v - y) * fraction, 7, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.strokeStyle = '#121820';
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }
    if (other) cursor(other, '#aabaff');
    cursor(points, '#d9fb75');
  }, [points, other, projection, size, time]);

  const terrain = custom && projection && (() => {
    const [left, right, top, bottom] = custom.bounds;
    const [x1, y1] = projection.project({ x: left, z: top } as Point);
    const [x2, y2] = projection.project({ x: right, z: bottom } as Point);
    return <img alt="" className="map-image" src={custom.src} style={{ left: Math.min(x1, x2), top: Math.min(y1, y2),
      width: Math.abs(x1 - x2), height: Math.abs(y1 - y2), transform: 'scale(' + Math.sign(x2 - x1) + ',' + Math.sign(y2 - y1) + ')' }} />;
  })();
  const reset = () => { setLevel(0); setPan([0, 0]); };
  return <div className="route-map" ref={frame} onPointerDown={event => {
    if (event.target !== canvas.current) return;
    dragging.current = { x: event.clientX, y: event.clientY, initial: pan };
    event.currentTarget.setPointerCapture(event.pointerId);
  }} onPointerMove={event => {
    const start = dragging.current;
    if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) < 4) return;
    setPan([start.initial[0] + event.clientX - start.x, start.initial[1] + event.clientY - start.y]);
  }} onPointerCancel={() => { dragging.current = null; }} onPointerUp={event => {
    const start = dragging.current;
    dragging.current = null;
    if (!start || !projection || Math.hypot(event.clientX - start.x, event.clientY - start.y) >= 4) return;
    const box = event.currentTarget.getBoundingClientRect();
    let nearest = -1, smallest = 16;
    points.forEach((point, index) => {
      const [x, y] = projection.project(point);
      const distance = Math.hypot(x + box.left - event.clientX, y + box.top - event.clientY);
      if (distance < smallest) { nearest = index; smallest = distance; }
    });
    if (nearest >= 0) seek(points[nearest].elapsed_seconds);
  }}>
    {terrain}
    {failed !== tileKey && !custom && projection?.tiles.map(tile => <img alt="" draggable={false} key={tile.url}
      src={tile.url} className="map-image" style={{ left: tile.x, top: tile.y, width: tile.side + 1, height: tile.side + 1 }}
      onLoad={() => setLoaded(tileKey)} onError={() => setFailed(tileKey)} />)}
    {projection ? <>
      <canvas ref={route} aria-hidden="true" />
      <canvas ref={canvas} aria-label="Route map. Click a route point to seek." />
      <div className="map-tools">
        <button aria-label="Zoom in" onClick={() => setLevel(Math.min(level + 1, 4))}><Plus size={15} /></button>
        <button aria-label="Zoom out" onClick={() => setLevel(Math.max(level - 1, -2))}><Minus size={15} /></button>
        <button aria-label="Fit route" onClick={reset}><Crosshair size={15} /></button>
      </div>
      <div className="map-legend">
        <label className="visually-hidden" htmlFor="map-channel">Route color</label>
        <select id="map-channel" value={mode === 'delta' && !differences ? 'speed' : mode} onChange={event => setMode(event.target.value)}>
          <option value="speed">Speed</option><option value="drive">Pedals</option>
          {differences && <option value="delta">Time delta</option>}
        </select>
        <span className={'legend-gradient ' + mode} />
      </div>
      <span className="map-credit">{custom ? 'Calibrated map' : tileReady && failed !== tileKey ? 'MapGenie · FH6' : 'Route view'}</span>
    </> : <div className="empty"><MapPin size={27} /><span>No route data</span></div>}
  </div>;
}

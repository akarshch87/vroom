export type Session = { id: string; started_at: string; ended_at: string; duration_seconds: number;
  distance_miles: number; max_speed_mph: number; car_ordinal: number | null; car?: string; video?: boolean;
  name: string; note: string; favorite: boolean };
export type Timed = { elapsed_seconds: number };
export type Point = Timed & { x: number; z: number; speed_mph: number; gear?: number; throttle?: number; brake?: number };
export type Sample = Timed & Record<string, number>;
export type Song = Timed & { title: string; artist: string; state: string };
export type Drive = { session: Session; name: string; note: string; favorite: boolean;
  music: Song[]; points: Point[]; telemetry: Sample[]; clip: { offset: number; estimated: boolean } | null;
  summary: { average_mph: number | null; peak_hp: number | null; best_lap_s: number | null };
  laps: { lap: number; start: number; max_speed_mph: number; best_lap_s: number | null }[] };
export type State = { receiving: boolean; recording: boolean; session_id: string | null; port: number;
  receiver_error: string | null; forward_error: string | null; capture: string | null; saving: boolean;
  latest: Sample | null; ffmpeg: boolean; notice: string | null; spotify: string; phone_url: string | null;
  forward_port: number | null; export: { state: string; name?: string; message?: string } | null };
export type MapImage = { src: string; bounds: number[] };
export type Car = { car_ordinal: number; name: string; drives: number; distance_miles: number;
  duration_seconds: number; max_speed_mph: number };
export type RacePoint = { x: number; z: number; t: number; mph: number; throttle: number; brake: number; rpm: number; steering: number; slip: number };
export type Run = { key: string; session: string; date: string; car: number; car_name: string | null;
  elapsed: number; length: number; path: RacePoint[]; verdict: string; peak: number; inputs: number[] };
export type Race = { id: string; name: string; runs: Run[] };
export type Comparison = { corners: { number: number; start: number; turn: number; end: number; delta: number;
  apex_mph: number; best_apex_mph: number; exit_mph: number; best_exit_mph: number; brake_pct: number; best_brake_pct: number }[];
  sectors: [number, number, number][] };

declare global {
  interface Window {
    vroom: {
      call: <T>(method: string, ...args: unknown[]) => Promise<T>;
      login: (enabled?: boolean) => Promise<boolean>;
      importMap: (bounds: number[]) => Promise<MapImage | null>;
      exportRace: (title: string, attempt: string, reference: string) => Promise<void>;
    };
  }
}

export const call = <T,>(method: string, ...args: unknown[]) => window.vroom.call<T>(method, ...args);
export const clock = (seconds: number, decimal = false) => {
  const safe = Math.max(0, seconds || 0);
  const whole = Math.floor(safe);
  const text = Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
  return decimal ? text + '.' + String(Math.floor(safe * 1000) % 1000).padStart(3, '0') : text;
};
export const date = (value: string) => new Date(value).toLocaleDateString(undefined, {
  month: 'short', day: 'numeric', year: 'numeric'
});
export const displayName = (session: Session) => session.name || session.car || 'Drive · ' + date(session.started_at);
export const number = (value?: number | null, places = 0) => value == null || !Number.isFinite(value) ? '—'
  : value.toLocaleString(undefined, { maximumFractionDigits: places, minimumFractionDigits: places });
export const delta = (value: number) => (value >= 0 ? '+' : '−') + Math.abs(value).toFixed(2) + ' s';
export function indexAt<T extends Timed>(points: T[], time: number) {
  if (!points.length || time < points[0].elapsed_seconds) return -1;
  let start = 0, end = points.length;
  while (end - start > 1) {
    const mid = Math.floor((start + end) / 2);
    if (points[mid].elapsed_seconds <= time) start = mid;
    else end = mid;
  }
  return start;
}
export function valueAt<T extends Timed>(points: T[], time: number) {
  const index = indexAt(points, time);
  return index < 0 ? undefined : points[index];
}
export const racePoints = (run: Run): Point[] => run.path.map(p => ({
  x: p.x, z: p.z, elapsed_seconds: p.t - run.path[0].t, speed_mph: p.mph,
  throttle: p.throttle * 255, brake: p.brake * 255
}));

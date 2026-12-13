export type Session = { id: string; started_at: string; ended_at: string; duration_seconds: number; driving_seconds?: number;
  distance_miles: number; max_speed_mph: number; car_ordinal: number | null; car?: string; video?: boolean;
  name: string; note: string; favorite: boolean };
export type Timed = { elapsed_seconds: number };
export type Point = Timed & { x: number; z: number; speed_mph: number; gear?: number; throttle?: number; brake?: number };
export type Sample = Timed & Record<string, number>;
export type Song = Timed & { title: string; artist: string; state: string };
export type Drive = { session: Session; name: string; note: string; favorite: boolean;
  music: Song[]; points: Point[]; telemetry: Sample[]; clip: { offset: number; estimated: boolean } | null;
  summary: { average_mph: number | null; peak_hp: number | null; best_lap_s: number | null };
  detail_windowed?: boolean;
  moments?: { time: number; label: string; detail?: string }[];
  laps: { lap: number; start: number; max_speed_mph: number; best_lap_s: number | null }[] };
export type ReplayWindow = Pick<Drive, 'points' | 'telemetry'> & { start: number; end: number };
export type State = { receiving: boolean; recording: boolean; session_id: string | null; port: number; active_driving_seconds?: number;
  receiver_error: string | null; storage_error?: string | null; auto_paused?: boolean; forward_error: string | null; capture: string | null; saving: boolean;
  latest: Sample | null; ffmpeg: boolean; notice: string | null; spotify: string; phone_url: string | null;
  forward_port: number | null; export: { state: string; name?: string; message?: string } | null;
  archive: { state: 'running' | 'done'; phase?: 'queued' | 'copying' | 'verifying' | 'checking'; total: number;
    done: number; archived: number; waiting?: number; transferred?: number; size?: number; message?: string | null } | null };
export type MapImage = { src: string; bounds: number[] };
export type RecordingStorage = { folder: string | null; reachable: boolean; installed: boolean; mount: string | null;
  remote: string | null; automatic: boolean; verifier: boolean; drive_app?: boolean };
export type EngineerProvider = 'auto' | 'ollama' | 'gemini' | 'openai' | 'anthropic' | 'off';
export type EngineerAi = { settings: { provider: EngineerProvider; model: string; base_url: string; has_key: boolean };
  active: boolean; provider: Exclude<EngineerProvider, 'auto' | 'off'> | null; model: string | null; installed: string[];
  message: string | null; suggested: string };
export type Car = { car_ordinal: number; name: string; drives: number; distance_miles: number;
  duration_seconds: number; driving_seconds?: number; max_speed_mph: number };
export type RacePoint = { x: number; z: number; t: number; race_time?: number | null; mph: number; throttle: number; brake: number; rpm: number; steering: number; slip: number };
export type RaceStatus = 'finished' | 'restarted' | 'incomplete';
export type RaceCandidate = { key: string; race_id: string | null; started_at: string; ended_at: string;
  start_seconds: number; end_seconds: number; status: RaceStatus };
export type RaceCourse = { id: string; name: string };
export type RaceSelection = { raceId?: string; attempt?: string;
  /** overview: the race page's "All runs" view (hub is an old name for it). Absent: one attempt, "One run". */
  view?: 'hub' | 'overview'; seek?: number };
export type Run = Omit<RaceCandidate, 'race_id'> & { session: string; date: string; car: number | null; car_name: string | null;
  elapsed: number; length: number; path: RacePoint[]; verdict: string; peak: number; inputs: number[];
  number: number; video: boolean; telemetry: boolean; comparable: boolean; performance_index?: number | null; car_class?: number | null };
const forzaClasses = ['D', 'C', 'B', 'A', 'S1', 'S2', 'R', 'X'];
export function classPI(carClass?: number | null, pi?: number | null) {
  const label = carClass == null ? undefined : forzaClasses[carClass];
  const index = pi != null && pi >= 100 && pi <= 999 ? String(pi) : undefined;
  return [label, index].filter(Boolean).join(' ');
}
export type Race = { id: string; name: string; runs: Run[] };
export type HistoricalTime = { race_id: string; car: string; source: 'rivals' | 'race'; elapsed: number; date: string | null };
export type LapReference = { car: number | null; car_name: string | null; elapsed: number;
  path: Pick<RacePoint, 'x' | 'z' | 't' | 'race_time'>[] };
export type Comparison = { corners: { number: number; start: number; turn: number; end: number; delta: number;
  apex_mph: number; best_apex_mph: number; exit_mph: number; best_exit_mph: number; brake_pct: number; best_brake_pct: number;
  brake_delta_m?: number | null; throttle_delta_m?: number | null }[];
  sectors: [number, number, number][] };

declare global {
  interface Window {
    vroom: {
      call: <T>(method: string, ...args: unknown[]) => Promise<T>;
      login: (enabled?: boolean) => Promise<boolean>;
    keepInTray: (enabled?: boolean) => Promise<boolean>;
      phoneLink: (action: 'open' | 'copy') => Promise<void>;
      recordingFolder: (useLocal?: boolean) => Promise<RecordingStorage | null>;
      importMap: (bounds: number[]) => Promise<MapImage | null>;
      exportRace: (title: string, attempt: string, reference: string) => Promise<void>;
    };
  }
}

type PackedSeries = { fields: string[]; rows: number[][] };
type PackedReplay = { points: PackedSeries; telemetry: PackedSeries };
function unpackSeries<T extends Timed>({ fields, rows }: PackedSeries): T[] {
  return rows.map(row => {
    const record: Record<string, number> = {};
    for (let i = 0; i < fields.length; i++) record[fields[i]] = row[i];
    return record as T;
  });
}
export async function call<T>(method: string, ...args: unknown[]): Promise<T> {
  if (method !== 'drive') return window.vroom.call<T>(method, ...args);
  const drive = await window.vroom.call<Omit<Drive, 'points' | 'telemetry'> & PackedReplay>('drivePacked', ...args);
  return { ...drive, points: unpackSeries(drive.points), telemetry: unpackSeries(drive.telemetry) } as T;
}
export async function replayWindow(id: string, start: number, end: number): Promise<ReplayWindow> {
  const windowData = await call<Pick<ReplayWindow, 'start' | 'end'> & PackedReplay>('driveWindow', id, start, end);
  return { ...windowData, points: unpackSeries(windowData.points), telemetry: unpackSeries(windowData.telemetry) };
}
export const clock = (seconds: number, decimal = false) => {
  const safe = Math.max(0, seconds || 0);
  const whole = Math.floor(safe);
  const text = Math.floor(whole / 60) + ':' + String(whole % 60).padStart(2, '0');
  return decimal ? text + '.' + String(Math.floor(safe * 1000) % 1000).padStart(3, '0') : text;
};
export const date = (value: string) => new Date(value).toLocaleDateString(undefined, {
  month: 'short', day: 'numeric', year: 'numeric'
});
const attemptDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' });
export const raceDate = (value: string) => attemptDate.format(new Date(value));
export const raceStatus = { finished: 'Finished', restarted: 'Restarted', incomplete: 'Incomplete' } as const;
export const displayName = (session: Session) => session.name || session.car || 'Drive · ' + date(session.started_at);
// A value that rounds to zero is written "0", never "-0".
export const number = (value?: number | null, places = 0) => value == null || !Number.isFinite(value) ? '—'
  : (Math.abs(value) < .5 * 10 ** -places ? 0 : value).toLocaleString(undefined, { maximumFractionDigits: places, minimumFractionDigits: places });
export const drivingTime = (seconds: number) => seconds >= 3600 ? number(seconds / 3600, 1) + ' hr' : number(Math.floor(seconds / 60)) + ' min';
// Under half a hundredth shows as ±0.00 s, never "−0.00 s".
export const delta = (value: number) => (Math.abs(value) < .005 ? '±' : value > 0 ? '+' : '−') + Math.abs(value).toFixed(2) + ' s';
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
export function drivingSegmentStarts(rows: Timed[], start: number, end: number) {
  const starts: number[] = [];
  if (start > end) return starts;
  let segmentStart = rows[0]?.elapsed_seconds;
  for (let i = 0; i < rows.length && segmentStart <= end; i++) {
    const last = rows[i].elapsed_seconds;
    const next = rows[i + 1]?.elapsed_seconds;
    if (next != null && next - last <= 2) continue;
    if (last >= start) starts.push(Math.max(segmentStart, start));
    segmentStart = next;
  }
  return starts;
}
export const racePoints = (run: Run, gameClock = false): Point[] => run.path.map(p => ({
  x: p.x, z: p.z, elapsed_seconds: gameClock ? p.race_time ?? p.t - run.start_seconds : p.t - run.start_seconds, speed_mph: p.mph,
  throttle: p.throttle * 255, brake: p.brake * 255
}));

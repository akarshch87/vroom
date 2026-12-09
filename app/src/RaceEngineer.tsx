import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, ChevronRight, MapPin, Play, Pause } from 'lucide-react';
import { call, classPI, clock, delta, number, raceDate, type Drive, type Run, type Sample } from './model';
import { CourseMap, LapTraces, Traces, channelNames, channelOrder, traceSpans, type Channel } from './EngineerPlots';
import { cornerObservations, runDebrief, type RunDebrief } from './insights';
import { forSetup, noticed, splitStats, type Overview, type OverviewRow } from './RaceOverview';
import { Linked } from './links';
import { oops, praise, word } from './words';
import type { ReactNode } from 'react';
import './engineer.css';

export type Setup = [number, number, number];
type Vehicle = { drivetrain: number | null; cylinders: number | null; category: number | null; redline: number | null;
  idle: number | null; peak_rpm: number; peak_power: number; peak_torque: number; peak_boost: number; top_speed: number };
export type Meter = [number, number, number, number, number, number, number, number, number];
export type Bend = { number: number; start: number; end: number; apex: number; kind: string; angle: number };
export type Note = { label: string; change: number | null; unit: string; confidence: string };
export type Report = { text: string; provider: string; grounded?: boolean; tools?: string[];
  evidence: { label: string; time: number; detail: string; notes: Note[] }[] };
export type Metrics = Record<string, number | boolean | null> & { valid: boolean; start: number; seconds: number };
export type Split = { start: number; end: number; number: number; corner: number | null; current: Metrics | null; reference: Metrics | null;
  delta: number | null; evidence: Note[] };
type Source = { key: string; session: string; start: number; seconds: number; config: Setup };
export type Analysis = { status: null; track: { route: [number, number][]; distance: number[]; corners: Bend[] };
  current: (Meter | null)[]; reference: (Meter | null)[]; curve: (number | null)[]; comparison: string | null;
  coverage: number; finish: number | null; residual: number | null; elapsed: number; config: Setup | null; reference_config: Setup | null;
  vehicle: Vehicle | null; reference_vehicle: Vehicle | null;
  splits: Split[]; debrief: Report; ideal: { raw: number; estimate: number | null; best: number; eligible: number;
    ghost: [number, number, number, number][]; sectors: Source[]; raw_sectors: Source[] } | null;
  profile: { trends: { config: Setup; count: number; best: number; first: number; latest: number }[];
    patterns: { label: string; occurrences: number; turns?: { corner: number; runs: number; slower: number }[] }[]; corners?: number };
  models: { version: number; status: string; rows: number; runs: number; available: number; needed_runs?: number;
    validation: { count: number; model: { mae: number; rmse: number }; baseline: { mae: number; rmse: number } } | null;
    clusters: { score: number; clusters: { label: string; count: number }[] } | null;
    predictions: { corner: number; seconds: number; measured: number; start: number; largest_effect: string }[];
    anomalies: { corner: number; metric: string; value: number; median: number; start: number }[] } };
export const title = (row: Split) => row.corner ? `T${row.corner}` : `S${row.number}`;
const time = (seconds: number | null) => seconds == null ? '—' : clock(seconds, true);
const setup = (value: Setup | null) => value ? classPI(value[1], value[2]) || 'PI unavailable' : 'Setup unavailable';
const gap = (value: number | null) => <strong className={value == null || Math.abs(value) < .005 ? '' : value < 0 ? 'gain' : 'loss'}>
  {value == null ? '—' : delta(value)}</strong>;
const seconds = (value: number) => `${number(value, 2)} s`;
const groups: [string, string, string?][] = [
  ['entry_speed', 'Entry speed', 'mph'], ['min_speed', 'Minimum speed', 'mph'], ['exit_speed', 'Speed at end line', 'mph'], ['gas_speed', 'Exit speed (turn: back on gas, straight: end line)', 'mph'],
  ['brake_at', 'Brake onset from entry (− = before)', 'm'], ['brake_duration', 'Braking duration', 's'], ['brake_peak', 'Peak brake', '%'],
  ['throttle_at', 'Throttle pickup from entry', 'm'], ['throttle_peak', 'Peak throttle', '%'], ['gear', 'Most used gear'],
  ['start_rpm', 'Entry RPM'], ['end_rpm', 'Exit RPM'], ['steering_peak', 'Peak steering', '%'], ['corrections', 'Steering reversals'],
  ['slip_ratio', 'Peak slip ratio'], ['slip_angle', 'Peak slip angle'], ['lateral', 'Peak lateral acceleration', 'm/s²'],
  ['longitudinal', 'Peak longitudinal acceleration', 'm/s²'], ['suspension', 'Suspension travel range', 'cm'],
  ['line_error', 'Mean distance from course', 'm'], ['collision', 'Collision signal'],
];
function measurement(value: number | boolean | null | undefined, unit = '') {
  if (value == null) return '—';
  if (typeof value === 'boolean') return value ? 'Observed' : 'None observed';
  return number(value * (unit === 'mph' ? 2.236936 : unit === '%' || unit === 'cm' ? 100 : 1), 2) + (unit ? ` ${unit}` : '');
}
export function Evidence({ report, seek, turnAt }: { report: Report; seek: (time: number) => void; turnAt?: (corner: number) => number | undefined }) {
  const jump = (corner: number) => {
    const time = report.evidence.find(item => item.label === 'T' + corner)?.time ?? turnAt?.(corner);
    if (time != null) seek(time);
  };
  const straight = (number: number) => {
    const time = report.evidence.find(item => item.label === 'S' + number)?.time;
    if (time != null) seek(time);
  };
  return <div className="eng-debrief"><p><Linked text={report.text} to={{ turn: jump, straight }} /></p>{report.evidence.length > 0 && <details open>
    <summary>Supporting telemetry</summary>{report.evidence.map(item => <div key={item.label} className="eng-evidence">
      <button className="eng-row" onClick={() => seek(item.time)}><b>{item.label}</b><span>{item.detail}</span><ArrowUpRight size={14} /></button>
      {item.notes.map(note => <small key={note.label}>{note.label}{note.change != null ? ` · ${note.unit === 'm/s' ? number(note.change * 2.236936, 2) + ' mph' : number(note.change, 2) + ' ' + note.unit}` : ''} · {note.confidence} confidence</small>)}
    </div>)}</details>}</div>;
}

export type AnalysisPanels = { map: boolean; corner: boolean; traces: boolean; more: boolean };
const mph = (value: number | boolean | null | undefined) => typeof value === 'number' ? number(value * 2.236936) : '—';
const percent = (value: number | boolean | null | undefined) => typeof value === 'number' ? number(value * 100) + '%' : '—';
const metres = (value: number | boolean | null | undefined) => typeof value === 'number' ? number(value) + ' m' : '—';
const plain = (value: number | boolean | null | undefined, places = 0) => typeof value === 'number' ? number(value, places) : '—';
const pedal = (value?: number) => value == null || !Number.isFinite(value) ? '—' : number(Math.min(255, Math.max(0, value)) / 2.55) + '%';
const slipNow = (sample?: Sample) => {
  const values = ['front_left', 'front_right', 'rear_left', 'rear_right'].map(wheel => Math.abs(sample?.['tire_combined_slip_' + wheel] ?? NaN)).filter(Number.isFinite);
  return values.length ? number(Math.max(...values), 2) : '—';
};

/** One row per channel: what the car is doing right now, then how this corner went for you and for the ghost. */
function cornerRows(current: Metrics | null | undefined, reference: Metrics | null | undefined, now?: Sample) {
  const both = (read: (m: Metrics) => string) => [current ? read(current) : '—', reference ? read(reference) : '—'];
  return [
    ['Speed', now?.speed_mps == null ? '—' : number(now.speed_mps * 2.236936) + ' mph',
      ...both(m => [mph(m.entry_speed), mph(m.min_speed), mph(m.gas_speed)].join(' · '))],
    ['Brake', pedal(now?.brake), ...both(m => m.brake_carried === true ? 'carried from the turn before' : typeof m.brake_at === 'number' ? `on ${m.brake_at < -.5 ? metres(-m.brake_at) + ' before the turn' : 'at ' + metres(m.brake_at)} · ${percent(m.brake_peak)}` : 'none')],
    ['Throttle', pedal(now?.throttle), ...both(m => typeof m.throttle_at === 'number' ? `back on at ${metres(m.throttle_at)}` : percent(m.throttle_peak))],
    ['Gear', now?.gear == null ? '—' : now.gear === 0 ? 'R' : String(now.gear), ...both(m => plain(m.gear))],
    ['RPM', now?.rpm == null ? '—' : number(now.rpm), ...both(m => `${plain(m.start_rpm)} → ${plain(m.end_rpm)}`)],
    ['Steering', now?.steering == null ? '—' : number(Math.abs(now.steering) / 1.27) + '%', ...both(m => `peak ${percent(m.steering_peak)}`)],
    ['Tire slip', slipNow(now), ...both(m => `peak ${plain(m.slip_ratio, 2)}`)],
    ['Lateral g', now?.acceleration_x_mps2 == null ? '—' : number(Math.abs(now.acceleration_x_mps2) / 9.80665, 2),
      ...both(m => typeof m.lateral === 'number' ? 'peak ' + number(m.lateral / 9.80665, 2) : '—')],
    ['Time in corner', '', ...both(m => typeof m.seconds === 'number' ? seconds(m.seconds) : '—')],
  ];
}

/**
 * When the engineer can't build a course model (a restart, an unfinished attempt, a route it hasn't seen finished),
 * lay the attempt's own recorded points out by distance so the same map and traces still work, without a ghost or corners.
 */
export function ownAnalysis(drive: Pick<Drive, 'points' | 'telemetry'>, range: { start: number; end: number }): Analysis | undefined {
  const points = drive.points.filter(point => point.elapsed_seconds >= range.start && point.elapsed_seconds <= range.end
    && Number.isFinite(point.x) && Number.isFinite(point.z));
  if (points.length < 2) return undefined;
  const rows = drive.telemetry;
  const sampleAt = (time: number) => {
    let low = 0, high = rows.length - 1;
    if (high < 0) return undefined;
    while (high - low > 1) { const middle = (low + high) >>> 1; if (rows[middle].elapsed_seconds <= time) low = middle; else high = middle; }
    return Math.abs(rows[low].elapsed_seconds - time) <= Math.abs(rows[high].elapsed_seconds - time) ? rows[low] : rows[high];
  };
  const pedalAt = (value: number | undefined, fallback: number | undefined) => {
    const raw = value ?? fallback;
    return raw == null || !Number.isFinite(raw) ? 0 : Math.min(1, Math.max(0, raw / 255));
  };
  let travelled = 0;
  const distance = points.map((point, i) => {
    if (i) travelled += Math.hypot(point.x - points[i - 1].x, point.z - points[i - 1].z);
    return travelled;
  });
  const current = points.map((point): Meter => {
    const sample = sampleAt(point.elapsed_seconds);
    const steering = sample?.steering;
    return [point.elapsed_seconds - range.start, point.x, point.z, point.speed_mph / 2.236936, point.elapsed_seconds,
      pedalAt(point.brake, sample?.brake), pedalAt(point.throttle, sample?.throttle),
      steering == null || !Number.isFinite(steering) ? 0 : Math.max(-1, Math.min(1, steering / 127)), 0];
  });
  return { status: null, track: { route: points.map(point => [point.x, point.z]), distance, corners: [] },
    current, reference: points.map(() => null), curve: points.map(() => null), comparison: null, coverage: 1, finish: null, residual: null,
    elapsed: range.end - range.start, config: null, reference_config: null, vehicle: null, reference_vehicle: null, splits: [],
    debrief: { text: '', provider: '', evidence: [] }, ideal: null, profile: { trends: [], patterns: [] },
    models: { version: 0, status: '', rows: 0, runs: 0, available: 0, validation: null, clusters: null, predictions: [], anomalies: [] } };
}

/** Top speed, ignoring the odd one-packet spike. */
function topSpeed(data: Analysis) {
  const speeds = data.current.flatMap(row => row ? [row[3]] : []).sort((a, b) => a - b);
  return speeds.length ? speeds[Math.floor((speeds.length - 1) * .998)] : null;
}

export function RaceEngineer({ run, reference, runs, seek, openDrive, openAttempt, revision, replayTime, now, panels, onAnalysis, telemetry, setChannels, drive, range, bestCorners, overview: everything, between, focus, onTurn }: {
  run: Run; reference?: Run; runs: Run[]; seek: (time: number, scroll?: boolean) => void;
  /** Open another attempt of this race at a moment, e.g. the run your best corner came from. */
  openAttempt?: (key: string, time: number) => void;
  openDrive: (session: string, time: number) => void; revision: number; replayTime: number; now?: Sample;
  panels: AnalysisPanels & { channels: Channel[] };
  onAnalysis?: (analysis: Analysis | undefined, scope: string, status?: string) => void;
  /** Your drive's recorded telemetry, for the RPM, gear, power and slip traces. */
  telemetry?: Sample[];
  setChannels?: (channels: Channel[]) => void;
  /** The attempt's drive and time window, used to draw your own route when there's no course model. */
  drive?: Pick<Drive, 'points' | 'telemetry'>; range?: { start: number; end: number };
  /** Compare every corner with your fastest ever run through it, instead of one ghost. */
  bestCorners?: Overview | 'loading' | 'failed';
  /** Every attempt on this course, so a single run can show your best and typical time at each turn. */
  overview?: Overview;
  /** Shown right under the map, e.g. the video and the all-runs deep dive. */
  between?: ReactNode;
  /** A turn picked somewhere else on the page (e.g. "T9" in a sentence): select it and jump there. */
  focus?: { corner: number; at: number };
  /** Told whenever the selected turn changes. */
  onTurn?: (corner: number) => void;
}) {
  const [scope, setScope] = useState('car');
  const [cursor, setCursor] = useState(0);
  const [turn, setTurn] = useState(1);
  const [mapMode, setMapMode] = useState<'speed' | 'delta'>('speed');
  const [keyOpen, setKeyOpen] = useState(false);
  const [zoom, setZoom] = useState(false);
  const [span, setSpanState] = useState(() => {
    let stored: string | null = null;
    try { stored = localStorage.getItem('vroom.trace-span'); } catch { /* storage unavailable: use the default */ }
    const saved = stored == null ? NaN : Number(stored);
    return Number.isFinite(saved) && saved >= 0 ? saved : 400;
  });
  const setSpan = (next: number) => { setSpanState(next); setZoom(false); try { localStorage.setItem('vroom.trace-span', String(next)); } catch { /* not saved, still applied */ } };
  // − and + step to the next preset beyond the current width, which pinching can leave between presets.
  const wider = traceSpans.find(preset => preset > span && preset > 0) ?? 0;
  const narrower = [...traceSpans].reverse().find(preset => preset > 0 && (span === 0 || preset < span));
  const [section, setSection] = useState<string>();
  const [playing, setPlaying] = useState(false);
  const [ghostClock, setGhostClock] = useState<number | null>(null);
  const [loaded, setLoaded] = useState<{ key: string; result: Analysis | { status: string } }>();
  const key = `${run.key}|${reference?.key}|${scope}|${revision}`;
  const result = loaded?.key === key ? loaded.result : undefined;
  const modelled = result?.status === null ? result : undefined;
  const failure = result && result.status !== null ? result.status : undefined;
  const own = useMemo(() => failure && drive && range ? ownAnalysis(drive, range) : undefined, [failure, drive, range]);
  const data = modelled ?? own;
  const duration = data?.ideal?.estimate;
  useEffect(() => { onAnalysis?.(modelled, scope, failure); }, [modelled, scope, failure, onAnalysis]);
  const timed = useMemo(() => (data?.current ?? []).flatMap((sample, i) => sample ? [{ index: i, time: sample[4] }] : []), [data]);
  useEffect(() => {
    if (!timed.length) return;
    let low = 0, high = timed.length - 1;
    while (high - low > 1) {
      const middle = (low + high) >>> 1;
      if (timed[middle].time <= replayTime) low = middle;
      else high = middle;
    }
    setCursor(replayTime - timed[low].time < timed[high].time - replayTime ? timed[low].index : timed[high].index);
  }, [timed, replayTime]);
  useEffect(() => {
    let active = true;
    void call<Analysis | { status: string }>('raceEngineer', run.key, reference?.key ?? null, scope)
      .then(result => { if (active) setLoaded({ key, result }); })
      .catch(error => { if (active) setLoaded({ key, result: { status: String(error.message ?? error) } }); });
    return () => { active = false; };
  }, [key, run.key, reference?.key, scope]);
  useEffect(() => {
    if (!playing || duration == null || section !== 'ideal') return;
    let handle = 0;
    const start = performance.now() - ((ghostClock ?? 0) >= duration ? 0 : (ghostClock ?? 0) * 1000);
    function animate(now: number) {
      const next = Math.min(duration!, (now - start) / 1000);
      setGhostClock(next);
      if (next < duration!) handle = requestAnimationFrame(animate);
      else setPlaying(false);
    }
    handle = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(handle);
  }, [playing, duration, section]);
  // Follow the replay: when the car enters a corner, that corner becomes the selected one.
  // Back-to-back corners share their boundary point, so the later one wins: picking T14 at its start must not jump to T13.
  const inside = data?.track.corners.filter(bend => cursor >= bend.start && cursor <= bend.end).pop()?.number;
  useEffect(() => { if (inside != null) setTurn(inside); }, [inside]);
  useEffect(() => { onTurn?.(turn); }, [turn, onTurn]);
  // A restart has no finish, but every corner it fully drove can still be timed against the ghost.
  const partial = run.status === 'restarted';
  // "Your best ever at every corner": each corner is set against the fastest run you've ever had through it.
  // Only when both views split the track the same way; otherwise the corners wouldn't line up.
  const overview = typeof bestCorners === 'object' ? bestCorners : undefined;
  const bestMode = !!overview && !!data && (data.track as { id?: string }).id === overview.track.id;
  // Only runs in this car, class and PI, and never one that hit something, so "your best" is a time you can match.
  // Every attempt, from either source: also shown on a single run, next to that run's own time.
  const history = overview ?? everything;
  const sameTrack = !!history && !!data && (data.track as { id?: string }).id === history.track.id;
  const bestRuns = useMemo(() => {
    const out = new Map<number, { row: OverviewRow; run: number; key: string; typical: number; n: number }>();
    if (!history || !sameTrack || !data?.config) return out;
    for (const split of forSetup(history, data.config).splits) {
      const stats = splitStats({ ...split, rows: split.rows.filter(row => !row.collision) });
      if (stats) out.set(split.number, { row: stats.best, run: history.runs[stats.best.run].number, key: history.runs[stats.best.run].key,
        typical: stats.typical.seconds, n: stats.n });
    }
    return out;
  }, [history, sameTrack, data?.config]);
  // On All runs, "Here's what I noticed" (across every run) sits in the debrief's last column.
  const notes = useMemo(() => {
    if (!everything || !sameTrack || reference?.key !== 'ideal') return undefined;
    const mine = forSetup(everything, data?.config);
    return noticed(mine, mine.splits.map(splitStats));
  }, [everything, sameTrack, reference?.key, data?.config]);
  const splits = useMemo(() => !data ? [] : !bestMode ? data.splits : data.splits.map(row => {
    const best = bestRuns.get(row.number);
    return { ...row, reference: best ? { ...best.row, valid: true } as unknown as Metrics : null,
      delta: best && row.current?.valid ? row.current.seconds - best.row.seconds : null };
  }), [data, bestMode, bestRuns]);
  // reference 'ideal' is your best section of every part of the track, stitched into one lap.
  const stitched = reference?.key === 'ideal';
  // One finish (or no best lap could be built): there's nothing to compare this run with yet.
  const onlyFinish = !!data && (data.ideal?.sectors.length ? data.ideal.sectors.every(source => source.key === run.key)
    : true) || !!data && data.splits.every(row => row.delta == null);
  const who = bestMode ? 'your best' : stitched ? 'your best lap' : 'the ghost';
  const ghostName = bestMode ? 'Best' : stitched ? 'Best lap' : reference ? 'Ghost' : '';
  const cornerDelta = (row: Split) => (bestMode || data?.finish != null || partial) && row.current?.valid ? row.delta : null;
  const deltas = useMemo(() => new Map(splits.filter(row => row.corner != null)
    .map(row => [row.corner!, cornerDelta(row)])), [splits, partial, bestMode]);
  const debrief = useMemo(() => data ? runDebrief({ splits, deltas, finish: run.comparable ? run.elapsed : null,
    ghostFinish: run.comparable && reference && !bestMode ? stitched ? data.ideal?.estimate ?? null : reference.elapsed : null,
    topSpeed: topSpeed(data), ideal: data.ideal?.estimate ?? null, who, seed: run.key + '|' + (reference?.key ?? ''), limit: stitched ? Infinity : 3 })
    : null, [data, splits, deltas, reference, run, bestMode, who, stitched]);
  // A turn clicked elsewhere on the page: select it here and move the replay there.
  useEffect(() => {
    if (!focus || !data) return;
    const bend = data.track.corners.find(item => item.number === focus.corner);
    if (!bend) return;
    setTurn(bend.number);
    setCursor(bend.start);
    const packet = data.current[bend.start];
    if (packet) seek(packet[4]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focus, data]);
  const analysisTop = useRef<HTMLDivElement>(null);
  if (!data) return <section className="engineer eng-loading" aria-live="polite"><h2>Analysis</h2>
    <p>{failure ?? 'Mapping saved telemetry…'}</p></section>;

  const corners = data.track.corners;
  const corner = corners.find(item => item.number === turn) ?? corners[0];
  const split = corner && splits.find(row => row.corner === corner.number);
  const bestHere = split ? bestRuns.get(split.number) : undefined;
  const ideal = data.ideal;
  const point = (i: number) => {
    setCursor(i);
    const packet = data.current[i];
    if (packet) seek(packet[4]);
  };
  const marker = (bend: Bend) => { setTurn(bend.number); point(bend.start); };
  // Clicking a turn name in text jumps the map to it, so scroll the map into view too.
  const pickTurn = (number: number) => {
    const bend = corners.find(item => item.number === number);
    if (!bend) return;
    marker(bend);
    analysisTop.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };
  const links = { turn: pickTurn };
  const step = (direction: number) => {
    const index = corners.findIndex(item => item.number === corner?.number);
    const next = corners[(index + direction + corners.length) % corners.length];
    if (next) marker(next);
  };
  const rows = (splits: Split[]) => splits.map(row => <button type="button" className="eng-row" key={row.number}
    disabled={!row.current?.valid} onClick={() => {
      if (row.corner) setTurn(row.corner);
      point(row.start);
    }}><span>{title(row)}</span><span>{row.current?.valid ? seconds(row.current.seconds) : 'Incomplete data'}</span>{gap(cornerDelta(row))}<ChevronRight size={14} /></button>);
  const cornerGap = corner ? deltas.get(corner.number) : null;
  const note = split?.evidence[0];
  const story = cornerObservations(split?.current, reference || bestMode ? split?.reference : null, who).slice(0, 4);
  const compared = !!reference || bestMode;
  const toggle = (name: string) => () => { setSection(section === name ? undefined : name); setPlaying(false); setGhostClock(null); };
  const solo = !modelled;
  return <section className="analysis" aria-label="Race analysis">
    {solo && <p className="eng-notice">{run.status === 'restarted' ? 'Restarted before the finish' : run.comparable ? 'This finish couldn\'t be matched to the course' : 'No finish for this attempt'}, so
      there are no corners or ghost to compare. Showing your own telemetry along the route.</p>}
    {data.reference_config && data.config?.join() !== data.reference_config.join() && <p className="eng-notice">
      The ghost is a different car or PI: {setup(data.config)} / {setup(data.reference_config)}.</p>}
    {data.comparison && data.finish == null && <p className="eng-notice">{partial
      ? 'Restarted before the finish, so only the corners you drove all the way through are compared with the ghost.'
      : 'This attempt couldn\'t be lined up with the ghost over the whole route, so per-corner gaps are hidden.'}</p>}
    {bestCorners === 'loading' && <p className="eng-notice">Finding your best ever run through every corner…</p>}
    {bestCorners === 'failed' && <p className="eng-notice">Not enough data to find your best at every corner yet, so this compares with the ghost.</p>}
    {overview && !bestMode && modelled && <p className="eng-notice">This attempt doesn't line up with your other runs corner for corner, so this compares with the ghost.</p>}
    {bestMode && <p className="eng-notice">Every corner is compared with your fastest clean run through it in this car, class and PI. The ghost on the map and traces is still your best finish.</p>}
    {/* With one finish, the stitched best lap is just this run: say so instead of comparing it with itself. */}
    {stitched && onlyFinish && <p className="eng-notice">This is your only clean finish here, so your best lap is this run. Race it again to get something to compare against.</p>}
    {!solo && debrief && !(stitched && onlyFinish) && <Debrief report={debrief} pick={pickTurn} seed={run.key + '|' + (reference?.key ?? '')} who={who} notes={notes}
      openRun={number => { const item = history?.runs.find(other => other.number === number); if (item) openAttempt?.(item.key, item.start); }} />}
    {(panels.map || panels.corner) && <div ref={analysisTop} className={'analysis-top' + (panels.map && panels.corner && corner ? '' : ' single')}>
      {panels.map && <div className="analysis-map">
        <div className="analysis-map-tools">
          <div className="eng-toggle"><button aria-pressed={mapMode === 'speed' || !data.comparison} onClick={() => setMapMode('speed')}>Speed</button>
            <button disabled={!data.comparison} aria-pressed={mapMode === 'delta' && !!data.comparison} onClick={() => setMapMode('delta')}>Time gap</button></div>
          <span className="analysis-legend"><i className="you" />You{data.comparison && <><i className="ghost" />{stitched ? 'Best lap' : 'Ghost'}</>}</span>
          <button type="button" className="map-key-toggle" aria-expanded={keyOpen} onClick={() => setKeyOpen(!keyOpen)}>{keyOpen ? 'Hide key' : 'What do the colors mean?'}</button>
        </div>
        {keyOpen && <MapKey mode={data.comparison ? mapMode : 'speed'} data={data} badges={deltas.size > 0 && [...deltas.values()].some(value => value != null)} />}
        <CourseMap data={data} cursor={cursor} mode={data.comparison ? mapMode : 'speed'} size={[880, 560]} deltas={deltas}
          selected={corner?.number} select={point} marker={marker} ghostClock={null} />
      </div>}
      {panels.corner && corner && <aside className="corner-panel" aria-label={`T${corner.number}`}>
        <div className="corner-head">
          <button type="button" aria-label="Previous corner" onClick={() => step(-1)}>‹</button>
          <div><h3>T{corner.number}</h3><small>{corner.kind.charAt(0).toUpperCase() + corner.kind.slice(1)} · {number(Math.abs(corner.angle))}° · {corners.indexOf(corner) + 1} of {corners.length}</small></div>
          {cornerGap != null && <div className="corner-gap"><strong className={cornerGap < 0 ? 'gain' : 'loss'}>{delta(cornerGap).replace(' s', '')}</strong><small>{bestMode ? 'vs your best' : stitched ? 'vs best lap' : 'vs ghost'}</small></div>}
          <button type="button" aria-label="Next corner" onClick={() => step(1)}>›</button>
        </div>
        {bestHere && <p className="corner-best">{split?.current?.valid && !bestMode && <>This run <b>{split.current.seconds.toFixed(2)} s</b> · </>}
          Your best <b>{bestHere.row.seconds.toFixed(2)} s</b> in {openAttempt && bestHere.key !== run.key
          ? <button type="button" className="text-link" onClick={() => openAttempt(bestHere.key, bestHere.row.start)}>run {bestHere.run}</button>
          : bestHere.key === run.key ? 'this run' : `run ${bestHere.run}`}{bestHere.n >= 3 && <> · typical <b>{bestHere.typical.toFixed(2)} s</b></>}</p>}
        {story.length > 0 ? <ul className="corner-story" aria-label="What stood out in this corner">{story.map(item =>
          <li key={item.text} className={item.tone}><Linked text={item.text} to={links} /></li>)}</ul>
          : note && <p className="corner-note">{note.label}{note.change != null ? ` (${number(note.change, 2)} ${note.unit})` : ''}.</p>}
        {split?.current ? <table className="corner-table">
          <thead><tr><th /><th className="now">Now</th><th>You</th><th>{ghostName}</th></tr></thead>
          <tbody>{cornerRows(split.current, split.reference, now).map(([label, current, you, ghost]) =>
            <tr key={label}><th scope="row">{label}</th><td className="now">{current}</td><td>{you}</td><td>{compared ? ghost : ''}</td></tr>)}</tbody>
        </table> : <p className="eng-muted">No reliable telemetry for this corner.</p>}
        {split?.current && <small className="corner-caption"><b>Speed = entry · slowest · exit (back on gas), in mph</b></small>}
        {split?.current && <details className="corner-all"><summary>All measurements (for nerds)</summary>
          <table className="eng-table"><thead><tr><th>Measurement</th><th>You</th><th>{bestMode ? 'Your best' : stitched ? 'Best lap' : 'Ghost'}</th></tr></thead>
            <tbody>{groups.map(([key, label, unit]) => <tr key={key}><th scope="row">{label}</th><td>{measurement(split.current?.[key], unit)}</td>
              <td>{measurement(split.reference?.[key], unit)}</td></tr>)}</tbody></table></details>}
      </aside>}
    </div>}
    {between}
    {panels.traces && <section className="analysis-traces" aria-label="Traces by distance">
      <header><h2 className="rail-title">{data.comparison ? stitched ? 'You vs your theoretical best lap' : 'You vs ghost' : 'Your traces'}
        {stitched && <span className="not-ml" title="Built from your own fastest sections, not predicted by a model">not ML</span>}</h2>
        <div className="trace-zoom">
          <button type="button" className="quiet" aria-label="Show more track" disabled={zoom || span === 0}
            onClick={() => setSpan(wider)}>−</button>
          <output>{zoom ? `T${corner?.number}` : span ? `${number(span)} m` : 'Whole lap'}</output>
          <button type="button" className="quiet" aria-label="Zoom in" disabled={!zoom && narrower == null}
            onClick={() => setSpan(zoom ? span || traceSpans[2] : narrower ?? span)}>+</button>
          <div className="eng-toggle">
            <button aria-pressed={!zoom && span > 0} onClick={() => setSpan(span || traceSpans[2])}>Follow</button>
            <button aria-pressed={!zoom && span === 0} onClick={() => setSpan(0)}>Whole lap</button>
            {corner && <button aria-pressed={zoom} onClick={() => setZoom(true)}>T{corner.number}</button>}
          </div>
        </div></header>
      <div className="trace-channels" role="group" aria-label="Trace channels">{channelOrder.map(channel => <label key={channel}>
        <input type="checkbox" checked={panels.channels.includes(channel) && !(channel === 'gap' && !data.comparison)} disabled={!setChannels || (channel === 'gap' && !data.comparison)}
          onChange={() => setChannels?.(panels.channels.includes(channel) ? panels.channels.filter(item => item !== channel)
            : channelOrder.filter(item => item === channel || panels.channels.includes(item)))} />{channelNames[channel]}</label>)}</div>
      {panels.channels.length > 0 && <LapTraces data={data} cursor={cursor} corner={zoom ? corner : undefined} channels={panels.channels} span={span}
        telemetry={telemetry} select={point} selectCorner={marker} setSpan={setSpan} />}
      <p className="eng-muted">{data.comparison ? `Solid is you, dashed is ${stitched ? 'your best section of every turn, stitched into one lap' : 'the ghost'}. RPM, gear, power and tire slip are yours only. Shaded bands are corners. ` : ''}Drag to scrub, swipe sideways with two fingers to move along the lap, pinch or ctrl + scroll to zoom.</p>
    </section>}
    {panels.more && !solo && <div className="analysis-more">
      <details open={section === 'sectors'}><summary onClick={event => { event.preventDefault(); toggle('sectors')(); }}>
        <span>Corner by corner</span><small>Your time in every corner and straight, next to {stitched ? 'your theoretical best lap' : "the ghost's"}</small></summary>
        {section === 'sectors' && stitched && <p className="eng-muted">The theoretical best lap only joins sections whose speeds match, so it doesn't always use your single fastest time in a section. This run can be quicker in some sections, so the gaps don't add up to the total on their own.</p>}{section === 'sectors' && <div>{rows(splits)}</div>}</details>
      <details open={section === 'ideal'}><summary onClick={event => { event.preventDefault(); toggle('ideal')(); }}>
        <span>Theoretical best <span className="not-ml">not ML</span></span><small>{ideal?.estimate != null ? time(ideal.estimate) + ': your fastest section of the track from every run, joined where the speeds match' : 'Needs a few clean finishes first'}</small></summary>
        {section === 'ideal' && <div className="eng-grid"><div>
          <div className="eng-map"><div className="eng-toolbar"><span><MapPin size={15} /> Theoretical best lap</span>
            <button className="eng-action" disabled={!ideal?.ghost.length} onClick={() => setPlaying(!playing)}>
              {playing ? <Pause size={14} /> : <Play size={14} />}{playing ? 'Pause' : 'Play ghost'}</button></div>
            <CourseMap data={data} cursor={cursor} mode="ideal" select={point} marker={marker} ghostClock={ghostClock} /></div>
          <Traces data={data} cursor={cursor} mode="pace" ideal select={point} /></div>
          <div className="eng-side"><label className="eng-select">Eligible vehicles<select value={scope} onChange={e => { setPlaying(false); setGhostClock(null); setScope(e.target.value); }}>
            <option value="car">Current car</option><option value="class">Current class</option><option value="all">All cars</option></select></label>
            {ideal ? <><dl className="eng-total"><div><dt>Theoretical best (sections that join up)</dt><dd>{time(ideal.estimate)}</dd></div>
              <div><dt>Every fastest section added up</dt><dd>{time(ideal.raw)}</dd></div><div><dt>Your best finish</dt><dd>{time(ideal.best)}</dd></div></dl>
              <p className="eng-muted">Plain arithmetic on your own times, not ML. From {ideal.eligible} {ideal.eligible === 1 ? 'run' : 'runs'}. Click a section to watch it.</p>
              {(ideal.sectors.length ? ideal.sectors : ideal.raw_sectors).map((source, i) => {
                const attempt = runs.find(item => item.key === source.key);
                const numbered = history?.runs.find(item => item.key === source.key)?.number;
                const car = attempt ? attempt.car_name ?? (attempt.car == null ? 'Unknown car' : `Car ${attempt.car}`) : null;
                return <button className="eng-row" key={i} onClick={() => openDrive(source.session, source.start)}><b>{title(data.splits[i])}</b>
                  <span>{[numbered != null ? `Run ${numbered}` : null, car, setup(source.config)].filter(Boolean).join(' · ')}</span><strong>{seconds(source.seconds)}</strong><ArrowUpRight size={14} /></button>;
              })}</> : <p className="eng-muted">A complete set of clean, aligned sectors is needed.</p>}</div></div>}</details>
      <details open={section === 'profile'}><summary onClick={event => { event.preventDefault(); toggle('profile')(); }}>
        <span>Driver profile</span><small>Are you getting faster, what you keep doing, and the one ML model</small></summary>{section === 'profile' && <Profile data={data} seek={t => seek(t, true)} pickTurn={pickTurn} />}</details>
      {data.vehicle && <details open={section === 'car'}><summary onClick={event => { event.preventDefault(); toggle('car')(); }}>
        <span>Car details</span><small>{setup(data.config)} · {number(data.coverage * 100)}% route coverage</small></summary>
        {section === 'car' && <VehicleDetails data={data} reference={stitched ? undefined : reference} />}</details>}
    </div>}
  </section>;
}

/** What the map's colors and corner labels mean, with the real numbers behind the ends of the scale. */
function MapKey({ mode, data, badges }: { mode: 'speed' | 'delta'; data: Analysis; badges: boolean }) {
  const speeds = data.current.flatMap(row => row ? [row[3]] : []);
  const gaps = data.curve.filter((value): value is number => value != null);
  const top = speeds.length ? Math.max(...speeds) * 2.236936 : 0;
  const widest = Math.max(.15, ...gaps.map(Math.abs));
  return <div className="map-key">
    {mode === 'speed' ? <>
      <span className="map-key-bar speed" /><span className="map-key-ends"><small>Slow</small><small>Fast · {number(top)} mph</small></span>
      <p>Line color is your speed, compared with your own top speed on this lap.</p>
    </> : <>
      <span className="map-key-bar gap" /><span className="map-key-ends"><small>Ahead {number(widest, 2)} s</small><small>Even</small><small>Behind {number(widest, 2)} s</small></span>
      <p>Line color is your running total against the ghost at that point: green ahead, grey even, red behind.</p>
    </>}
    {data.comparison && <p>Pink dot is you. The blue ring labelled ghost is where the ghost was at that same moment.</p>}
    {badges && <p>Corner labels: time gained (−, green) or lost (+, red) in that corner alone.</p>}
  </div>;
}

const vehicleFields: [keyof Vehicle, string, (value: number) => string][] = [
  ['drivetrain', 'Drivetrain', value => ['FWD', 'RWD', 'AWD'][value] ?? '—'],
  ['cylinders', 'Cylinders', value => value > 0 ? number(value) : '—'],
  ['redline', 'Engine max RPM', value => value > 0 ? number(value) : '—'],
  ['idle', 'Engine idle RPM', value => value > 0 ? number(value) : '—'],
  ['peak_rpm', 'Peak observed RPM', value => number(value)],
  ['peak_power', 'Peak observed power', value => number(value / 745.699872, 1) + ' hp'],
  ['peak_torque', 'Peak observed torque', value => number(value, 1) + ' Nm'],
  ['peak_boost', 'Peak observed boost', value => number(value, 1) + ' psi'],
  ['top_speed', 'Peak observed speed', value => number(value * 2.236936, 1) + ' mph'],
  ['category', 'Forza car group ID', value => number(value)],
];

function VehicleDetails({ data, reference }: { data: Analysis; reference?: Run }) {
  if (!data.vehicle) return null;
  const cell = (vehicle: Vehicle | null, key: keyof Vehicle, format: (value: number) => string) => {
    const value = vehicle?.[key];
    return value == null ? '—' : format(value);
  };
  return <details className="eng-vehicle"><summary>Vehicle telemetry <span className="eng-class-pi">{setup(data.config)}</span></summary>
    {reference && <p className="eng-muted">Reference · {raceDate(reference.started_at)} · {reference.car_name ?? `Car ${reference.car ?? 'unknown'}`} · {setup(data.reference_config)}</p>}
    <table className="eng-table"><thead><tr><th>Vehicle spec</th><th>Attempt</th>{reference && <th>Reference</th>}</tr></thead><tbody>
      {vehicleFields.map(([key, label, format]) => <tr key={key}><th scope="row">{label}</th><td>{cell(data.vehicle, key, format)}</td>
        {reference && <td>{cell(data.reference_vehicle, key, format)}</td>}</tr>)}
    </tbody></table>
  </details>;
}

/** What an empty "took longer" list really means: checked and fine, or not switched on yet. */
export function modelState(models: Analysis['models']) {
  const needed = models.needed_runs ?? 8;
  if (models.status === 'training deferred during recording') return 'Updates after you stop recording.';
  if (models.status === 'validated') return 'Nothing out of the ordinary.';
  if (models.status === 'baseline retained') return 'Switched off: it isn\'t predicting your corner times better than a simple average yet.';
  if ((models.runs ?? 0) < needed) return `Not enough runs yet (${models.runs ?? 0} of ${needed} earlier runs on this course).`;
  return 'Not enough clean corners yet to check it fairly.';
}

function Profile({ data, seek, pickTurn }: { data: Analysis; seek: (time: number) => void; pickTurn?: (corner: number) => void }) {
  const { profile, models } = data;
  return <div className="eng-grid eng-profile"><div><h3>Are you getting faster?</h3>
    {profile.trends.map(item => {
      const change = item.latest - item.first;
      return <div className="eng-trend" key={item.config.join()}><b>{setup(item.config)} · {item.count} {item.count === 1 ? 'finish' : 'finishes'}</b>
        <span>Your best is {time(item.best)}. You started at {time(item.first)} and your latest was {time(item.latest)}
          {item.count > 1 ? (change < -.005 ? `, ${number(-change, 2)} s quicker.` : change > .005 ? `, ${number(change, 2)} s slower. Hm.` : ', exactly the same.') : '.'}</span></div>;
    })}
    {!profile.trends.length && <p className="eng-muted">Finish a recorded race and this fills in.</p>}
    <h3>Things you keep doing</h3>
    {profile.patterns.length > 0 && <p className="eng-muted">At each turn, your slower runs compared with your fastest clean run through that turn. Listed when most of the slower runs do it. Math, not ML.</p>}
    {profile.patterns.map(item => <p key={item.label} className="habit"><b>{item.label} than your fastest run</b> at {item.occurrences}{profile.corners ? ` of ${profile.corners}` : ''} turns:{' '}
      {(item.turns ?? []).map((turn, i) => <span key={turn.corner}>{i ? ', ' : ''}<button type="button" className="text-link" title={`${turn.runs} of ${turn.slower} slower runs`}
        onClick={() => pickTurn?.(turn.corner)}>T{turn.corner}</button></span>)}</p>)}
    {!profile.patterns.length && <p className="eng-muted">Needs a few more finishes on this route before habits show up.</p>}</div>
    <div><h3>Corners that took longer than usual <span className="not-ml is-ml" title="Machine learning: a small model trained on your earlier runs">ML</span></h3>
      {models.predictions.map(item => <button key={item.corner} className="eng-row" onClick={() => seek(item.start)}><b>T{item.corner}</b>
        <span>Expected about {seconds(item.seconds)}, took {seconds(item.measured)}.</span><ArrowUpRight size={14} /></button>)}
      {models.anomalies.map(item => <button key={`${item.corner}-${item.metric}`} className="eng-row" onClick={() => seek(item.start)}><b>T{item.corner}</b>
        <span>Unusually high {item.metric.replaceAll('_', ' ')}: {number(item.value, 2)} (normally {number(item.median, 2)})</span><ArrowUpRight size={14} /></button>)}
      {!models.predictions.length && !models.anomalies.length && <p className="eng-muted">{modelState(models)}</p>}
      {models.validation && <div className="ml-score" aria-label="How the ML is doing">
        <p className="eng-muted">Tested on your {models.validation.count} newest corner times it hadn't seen:</p>
        <dl>
          <div className={models.status === 'validated' ? 'winner' : ''}><dt>ML guess</dt><dd>off by {seconds(models.validation.model.mae)} on average</dd></div>
          <div className={models.status === 'validated' ? '' : 'winner'}><dt>Your typical time</dt><dd>off by {seconds(models.validation.baseline.mae)} on average</dd></div>
        </dl>
        <p className="eng-muted">Using: <b>{models.status === 'validated' ? 'the ML guess' : 'your typical time'}</b>. The ML switches on only when it's more accurate. Updates as you race more.</p>
      </div>}
      <details className="corner-all"><summary>How the model is doing (for nerds)</summary>
        <p>{models.status[0].toUpperCase() + models.status.slice(1)} · Version {models.version} · {models.available} measured corners · {models.rows} prior observations · {models.runs ?? 0} earlier runs</p>
        {models.validation && <table className="eng-table"><thead><tr><th>Holdout · {models.validation.count} corners</th><th>Model</th><th>Median</th></tr></thead>
          <tbody><tr><th>MAE</th><td>{seconds(models.validation.model.mae)}</td><td>{seconds(models.validation.baseline.mae)}</td></tr>
            <tr><th>RMSE</th><td>{seconds(models.validation.model.rmse)}</td><td>{seconds(models.validation.baseline.rmse)}</td></tr></tbody></table>}
        {models.clusters && <><h4>Driving style groups <span className="not-ml is-ml">ML</span> · silhouette {number(models.clusters.score, 2)}</h4>
          {models.clusters.clusters.map((item, i) => <p key={i}>{item.label} · {item.count} corners</p>)}</>}
      </details>
    </div></div>;
}

/** The run in a nutshell: corners that went best, ones to work on, and a few highlights. Rule-based, from the measurements. */
function Debrief({ report, pick, seed, who, notes, openRun }: { report: RunDebrief; pick: (corner: number) => void; seed: string; who: string;
  /** Across every run (All runs only). Replaces "Highlights" as the last column. */
  notes?: string[]; openRun?: (number: number) => void }) {
  const corner = (item: RunDebrief['best'][number], tone: 'gain' | 'loss') => <li key={item.corner}>
    <button type="button" onClick={() => pick(item.corner)}><b>T{item.corner}</b><strong className={tone}>{delta(item.delta).replace(' s', '')}</strong></button>
    {item.why && <span><Linked text={item.why} to={{ turn: pick }} /></span>}</li>;
  return <section className="run-debrief" aria-label="Run debrief">
    <header><h2 className="rail-title">Run debrief</h2>{report.headline && <p><Linked text={report.headline} to={{ turn: pick }} /></p>}</header>
    <div className="run-debrief-cols">
      <div><h3>{report.best.length ? word(praise, seed) : "hmm."}</h3>{report.best.length ? <ul>{report.best.map(item => corner(item, 'gain'))}</ul>
        : <p className="eng-muted">Nothing. {who.charAt(0).toUpperCase() + who.slice(1)} was quicker everywhere.</p>}</div>
      <div><h3>{word(oops, seed)}</h3>{report.improve.length ? <ul>{report.improve.map(item => corner(item, 'loss'))}</ul>
        : <p className="eng-muted">Nothing to fix. Suspicious.</p>}</div>
      {notes ? <div><h3>Here's what vroom noticed</h3><ul className="run-debrief-facts">{[...notes, ...report.highlights].map(text =>
        <li key={text}><Linked text={text} to={{ turn: pick, run: openRun }} /></li>)}</ul></div>
      : <div><h3>Highlights</h3><ul className="run-debrief-facts">{report.highlights.map(text => <li key={text}><Linked text={text} to={{ turn: pick }} /></li>)}</ul></div>}
    </div>
  </section>;
}
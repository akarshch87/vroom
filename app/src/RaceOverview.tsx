// The race overview: every attempt on one course at once. Where you're consistent, where you bleed time,
// your theoretical best and a per-corner deep dive. Rule-based, from the engineer's per-corner measurements.
import { useMemo, useState } from 'react';
import { clock, number, raceDate } from './model';
import { CourseMap } from './EngineerPlots';
import type { Analysis, Bend, Meter } from './RaceEngineer';

const MPH = 2.236936;
export type OverviewRow = { run: number; seconds: number; entry_speed: number; min_speed: number; exit_speed: number;
  brake_at: number | null; throttle_at: number | null; slip_ratio: number; slip_angle: number; corrections: number;
  collision: boolean; lockup: boolean; start: number };
export type OverviewSplit = { number: number; corner: number | null; start: number; end: number; rows: OverviewRow[] };
export type OverviewRun = { key: string; number: number; date: string; session: string; status: string; elapsed: number | null; start: number };
export type Overview = { status: null; track: Analysis['track'] & { id: string; sectors: { start: number; end: number; corner: number | null }[] };
  runs: OverviewRun[]; splits: OverviewSplit[]; restarted_after: Record<string, number>; best: string | null; route: (Meter | null)[] | null };

/** Fewer runs than this through a split and we say so instead of pretending to know. */
export const ENOUGH = 3;
export const splitName = (split: Pick<OverviewSplit, 'corner' | 'number'>, short = false) =>
  split.corner ? (short ? 'T' : 'Turn ') + split.corner : (short ? 'S' : 'Straight ') + split.number;
const sorted = (values: number[]) => [...values].sort((a, b) => a - b);
const quantile = (values: number[], q: number) => {
  const s = sorted(values);
  if (!s.length) return NaN;
  const position = (s.length - 1) * q, low = Math.floor(position), high = Math.ceil(position);
  return s[low] + (s[high] - s[low]) * (position - low);
};
/** The row sitting at the middle, so "typical" still points at a real run you can open. */
const medianRow = <T,>(rows: T[], value: (row: T) => number) => {
  const s = [...rows].sort((a, b) => value(a) - value(b));
  return s[Math.floor((s.length - 1) / 2)];
};

export type SplitStats = { split: OverviewSplit; n: number; best: OverviewRow; worst: OverviewRow; typical: OverviewRow;
  spread: number; room: number; lost: number; lockups: number };
export function splitStats(split: OverviewSplit): SplitStats | null {
  const rows = split.rows;
  if (!rows.length) return null;
  const times = rows.map(row => row.seconds);
  const best = rows.reduce((a, b) => b.seconds < a.seconds ? b : a);
  const worst = rows.reduce((a, b) => b.seconds > a.seconds ? b : a);
  const typical = medianRow(rows, row => row.seconds);
  const mean = times.reduce((a, b) => a + b, 0) / times.length;
  return { split, n: rows.length, best, worst, typical, spread: quantile(times, .9) - quantile(times, .1),
    room: typical.seconds - best.seconds, lost: mean - best.seconds, lockups: rows.filter(row => row.lockup).length };
}

/** Plain-English things worth knowing, across every attempt. */
export function noticed(data: Overview, stats: (SplitStats | null)[]) {
  const corners = stats.filter((item): item is SplitStats => !!item && item.split.corner != null && item.n >= ENOUGH);
  const notes: string[] = [];
  const runName = (row: OverviewRow) => 'run ' + data.runs[row.run].number;
  const costly = [...corners].sort((a, b) => b.room - a.room)[0];
  if (costly && costly.room >= .05) notes.push(`${splitName(costly.split)} is your most expensive corner. You're typically ${costly.room.toFixed(2)} s off your best there (${runName(costly.best)}).`);
  const locks = [...corners].filter(item => item.lockups >= 3 && item.lockups / item.n >= .25).sort((a, b) => b.lockups / b.n - a.lockups / a.n)[0];
  if (locks) notes.push(`You lock the brakes at ${splitName(locks.split, true)} in ${locks.lockups} of ${locks.n} runs.`);
  const swing = [...corners].sort((a, b) => b.spread - a.spread)[0];
  if (swing && swing.spread >= .1 && swing !== costly) notes.push(`Your ${splitName(swing.split, true)} times swing by ${swing.spread.toFixed(2)} s between a good run and a bad one.`);
  const late = corners.map(item => {
    const values = item.split.rows.flatMap(row => row.throttle_at == null ? [] : [row.throttle_at]);
    return { item, gap: item.best.throttle_at == null || values.length < ENOUGH ? 0 : quantile(values, .5) - item.best.throttle_at };
  }).sort((a, b) => b.gap - a.gap)[0];
  if (late && late.gap >= 12) notes.push(`At ${splitName(late.item.split, true)} you usually get back on the throttle ${late.gap.toFixed(0)} m later than in your fastest run through it.`);
  const quits = Object.values(data.restarted_after);
  if (quits.length >= 3) {
    const counts = new Map<number, number>();
    for (const done of quits) {
      const next = data.splits[done]; // The split you were in when you hit restart.
      if (next) counts.set(next.number, (counts.get(next.number) ?? 0) + 1);
    }
    const [where, count] = [...counts].sort((a, b) => b[1] - a[1])[0] ?? [];
    const split = data.splits.find(item => item.number === where);
    if (split && count >= 2) notes.push(`Most of your restarts happen at ${splitName(split)}: ${count} of ${quits.length}.`);
  }
  return notes;
}

type MapMode = 'consistency' | 'lost' | 'room' | 'speed';
const modes: [MapMode, string, string][] = [
  ['consistency', 'Consistency', 'Green: you drive it the same way every time. Red: it changes a lot from run to run. Labels: how much your time there swings.'],
  ['lost', 'Time lost', 'Average time you lose against your own best in each part of the track. Red costs the most.'],
  ['room', 'Room to improve', 'Your typical time minus your best, in each part. Red is where a normal run leaves the most on the table.'],
  ['speed', 'Speed', 'Your fastest finish, coloured by speed: red slow, green fast. Labels: your typical slowest speed in each corner.'],
];

export function RaceOverview({ data, open, finishes }: { data: Overview; open: (key: string, time: number) => void; finishes: number }) {
  const stats = useMemo(() => data.splits.map(splitStats), [data]);
  const [mode, setMode] = useState<MapMode>('room');
  const corners = stats.filter((item): item is SplitStats => !!item && item.split.corner != null);
  const worstCorner = [...corners].filter(item => item.n >= ENOUGH).sort((a, b) => b.room - a.room)[0];
  const [picked, setPicked] = useState<number>();
  const chosen = stats.find(item => item?.split.number === (picked ?? worstCorner?.split.number)) ?? null;
  const notes = useMemo(() => noticed(data, stats), [data, stats]);
  const runName = (row: OverviewRow) => 'run ' + data.runs[row.run].number;
  const go = (row: OverviewRow) => open(data.runs[row.run].key, row.start);

  // Theoretical best: your fastest version of every part of the track, wherever it came from.
  const complete = stats.every(item => item != null);
  const theory = complete ? stats.reduce((sum, item) => sum + item!.best.seconds, 0) : null;
  const realBest = Math.min(...data.runs.flatMap(run => run.elapsed == null ? [] : [run.elapsed]));
  const steady = [...corners].filter(item => item.n >= 4).sort((a, b) => a.spread - b.spread).slice(0, 3);
  const costly = [...corners].filter(item => item.n >= ENOUGH && item.room >= .03).sort((a, b) => b.room - a.room).slice(0, 3);

  const analysis = useMemo(() => {
    if (!data.route) return null;
    const value = (item: SplitStats | null) => !item || item.n < 2 ? null
      : mode === 'consistency' ? item.spread : mode === 'lost' ? item.lost : mode === 'room' ? item.room : null;
    const values = stats.map(value).filter((v): v is number => v != null);
    const low = Math.min(...values), high = Math.max(...values);
    const curve = data.route.map(() => null as number | null);
    stats.forEach((item, i) => {
      const v = value(item);
      const split = data.splits[i];
      for (let p = split.start; p <= split.end && p < curve.length; p++)
        curve[p] = v == null || high - low < 1e-6 ? 0 : (v - low) / (high - low) * 2 - 1;
    });
    const result: Analysis = { status: null, track: data.track, current: data.route, reference: data.route.map(() => null), curve,
      comparison: 'overview', coverage: 1, finish: null, residual: null, elapsed: 0, config: null, reference_config: null, vehicle: null,
      reference_vehicle: null, splits: [], debrief: { text: '', provider: '', evidence: [] }, ideal: null, profile: { trends: [], patterns: [] },
      models: { version: 0, status: '', rows: 0, sessions: 0, available: 0, validation: null, clusters: null, predictions: [], anomalies: [] } };
    return result;
  }, [data, stats, mode]);
  const labels = useMemo(() => new Map(corners.map(item => [item.split.corner!, item.n < 2 ? null
    : mode === 'consistency' ? item.spread : mode === 'lost' ? item.lost : mode === 'room' ? item.room
    : quantile(item.split.rows.map(row => row.min_speed), .5) * MPH])), [corners, mode]);
  const median = quantile([...labels.values()].filter((v): v is number => v != null), .5);

  if (data.runs.length < 2) return <p className="eng-muted overview-empty">Only one attempt on this course so far. Race it a few more times and this page fills in.</p>;
  return <div className="overview">
    <section className="overview-top">
      <div className="overview-theory">
        <h2 className="rail-title">Theoretical best</h2>
        {theory != null ? <>
          <strong>{clock(theory, true)}</strong>
          <p>{Number.isFinite(realBest) ? <>Your real best is {clock(realBest, true)}. <b>You left {(realBest - theory).toFixed(2)} s on the table.</b></> : 'No full finish yet to compare it with.'}</p>
          <small>Theoretical: your fastest version of every corner and straight, stitched together from different runs. The pieces might not chain into one real lap.</small>
          <details><summary>Where each piece comes from</summary>
            <div className="theory-pieces">{stats.map(item => item && <button type="button" key={item.split.number} onClick={() => go(item.best)}
              title={`${splitName(item.split)}: ${item.best.seconds.toFixed(2)} s in run ${data.runs[item.best.run].number} (${raceDate(data.runs[item.best.run].date)})`}>
              <b>{splitName(item.split, true)}</b><span>{runName(item.best)}</span></button>)}</div></details>
        </> : <p className="eng-muted">Not enough data yet: some part of the track hasn't been driven cleanly in any run.</p>}
      </div>
      <div className="overview-notes">
        <h2 className="rail-title">Here's what I noticed</h2>
        {notes.length ? <ul>{notes.map(note => <li key={note}>{note}</li>)}</ul>
          : <p className="eng-muted">Nothing stands out yet. A few more runs and patterns show up.</p>}
        <small className="eng-muted">From {data.runs.length} attempts ({finishes} finished). Restarts count up to where you quit.</small>
      </div>
    </section>

    <section className="run-debrief overview-verdict">
      <div className="run-debrief-cols two">
        <div><h3>You did great!</h3>{steady.length ? <ul>{steady.map(item => <li key={item.split.number}>
          <button type="button" onClick={() => setPicked(item.split.number)}><b>{splitName(item.split)}</b><strong className="gain">±{(item.spread / 2).toFixed(2)}</strong></button>
          <span>Basically the same every time across {item.n} runs.</span></li>)}</ul>
          : <p className="eng-muted">Not enough runs yet to call anything consistent.</p>}</div>
        <div><h3>No you didn't!</h3>{costly.length ? <ul>{costly.map(item => <li key={item.split.number}>
          <button type="button" onClick={() => setPicked(item.split.number)}><b>{splitName(item.split)}</b><strong className="loss">+{item.room.toFixed(2)}</strong></button>
          <span>A typical run here is {item.room.toFixed(2)} s slower than your best ({runName(item.best)}).</span></li>)}</ul>
          : <p className="eng-muted">Nothing expensive enough to roast. Yet.</p>}</div>
      </div>
    </section>

    {analysis && <section className="analysis-map overview-map">
      <div className="analysis-map-tools">
        <div className="eng-toggle">{modes.map(([value, label]) => <button key={value} aria-pressed={mode === value} onClick={() => setMode(value)}>{label}</button>)}</div>
      </div>
      <p className="overview-map-key">{modes.find(item => item[0] === mode)![2]}</p>
      <CourseMap data={analysis} cursor={-1} mode={mode === 'speed' ? 'speed' : 'delta'} size={[880, 520]} deltas={labels}
        selected={chosen?.split.corner ?? undefined} ghostClock={null}
        labelOf={value => mode === 'speed' ? { text: value.toFixed(0), tone: '' }
          : { text: (mode === 'consistency' ? '±' + (value / 2).toFixed(2) : '+' + value.toFixed(2)), tone: value <= median ? 'gain' : 'loss' }}
        select={index => { const split = data.splits.find(item => index >= item.start && index <= item.end); if (split) setPicked(split.number); }}
        marker={(bend: Bend) => { const split = data.splits.find(item => item.corner === bend.number); if (split) setPicked(split.number); }} />
    </section>}

    <DeepDive data={data} stats={stats} chosen={chosen} pick={setPicked} go={go} />
  </div>;
}

type Field = { label: string; read: (row: OverviewRow) => number | null; show: (value: number | null) => string };
const fields: Field[] = [
  { label: 'Time', read: row => row.seconds, show: value => value == null ? '—' : value.toFixed(2) + ' s' },
  { label: 'Entry speed', read: row => row.entry_speed * MPH, show: value => value == null ? '—' : number(value) + ' mph' },
  { label: 'Slowest speed', read: row => row.min_speed * MPH, show: value => value == null ? '—' : number(value) + ' mph' },
  { label: 'Exit speed', read: row => row.exit_speed * MPH, show: value => value == null ? '—' : number(value) + ' mph' },
  { label: 'Braking point', read: row => row.brake_at, show: value => value == null ? 'no brake' : number(value) + ' m in' },
  { label: 'Throttle pickup', read: row => row.throttle_at, show: value => value == null ? '—' : number(value) + ' m in' },
  { label: 'Tyre slip (peak)', read: row => row.slip_ratio, show: value => value == null ? '—' : value.toFixed(2) },
  { label: 'Lockup', read: row => row.lockup ? 1 : 0, show: value => value ? 'yes' : 'no' },
];

function DeepDive({ data, stats, chosen, pick, go }: { data: Overview; stats: (SplitStats | null)[]; chosen: SplitStats | null;
  pick: (number: number) => void; go: (row: OverviewRow) => void }) {
  const runName = (row: OverviewRow) => 'run ' + data.runs[row.run].number;
  return <section className="deep-dive">
    <header><h2 className="rail-title">Deep dive</h2>
      <select aria-label="Corner or straight" value={chosen?.split.number ?? ''} onChange={event => pick(Number(event.target.value))}>
        {data.splits.map(split => <option key={split.number} value={split.number}>{splitName(split)}{split.rows.length < ENOUGH ? ' (not enough runs)' : ''}</option>)}
      </select>
      <small className="eng-muted">Best run and worst run are your fastest and slowest times through here. Typical is the middle run. Click a value to watch that moment.</small>
    </header>
    {!chosen ? <p className="eng-muted">Nobody got cleanly through this part yet.</p>
      : chosen.n < ENOUGH ? <p className="eng-muted">Only {chosen.n} {chosen.n === 1 ? 'run' : 'runs'} got cleanly through {splitName(chosen.split)}. Need {ENOUGH} for a fair read.</p>
      : <table className="deep-table">
        <thead><tr><th /><th>Best run</th><th>Typical</th><th>Worst run</th><th>Every run</th></tr></thead>
        <tbody>{fields.map(field => {
          const cell = (row: OverviewRow) => <td><button type="button" onClick={() => go(row)}>{field.show(field.read(row))}<small>{runName(row)}</small></button></td>;
          const values = chosen.split.rows.map(field.read);
          const locks = field.label === 'Lockup';
          return <tr key={field.label}><th scope="row">{field.label}</th>{cell(chosen.best)}
            {locks ? <td><span className="deep-count">{chosen.lockups} of {chosen.n} runs</span></td> : cell(medianRow(chosen.split.rows, row => field.read(row) ?? Infinity))}
            {cell(chosen.worst)}<td>{locks ? null : <Strip values={values} best={field.read(chosen.best)} worst={field.read(chosen.worst)} />}</td></tr>;
        })}</tbody>
      </table>}
    <div className="deep-chips">{stats.map(item => item && item.split.corner != null && <button type="button" key={item.split.number}
      aria-pressed={chosen?.split.number === item.split.number} className={item.n < ENOUGH ? 'thin' : ''} onClick={() => pick(item.split.number)}>{splitName(item.split, true)}</button>)}</div>
  </section>;
}

/** Every run's value as a dot, so you can see the spread at a glance. The best run is green, the worst red. */
function Strip({ values, best, worst }: { values: (number | null)[]; best: number | null; worst: number | null }) {
  const present = values.filter((v): v is number => v != null);
  if (present.length < 2) return <span className="eng-muted">—</span>;
  const low = Math.min(...present), high = Math.max(...present), span = high - low || 1;
  const x = (v: number) => 6 + (v - low) / span * 128;
  return <svg className="deep-strip" viewBox="0 0 140 16" role="img" aria-label={`${present.length} runs from ${low.toFixed(2)} to ${high.toFixed(2)}`}>
    <line x1="6" x2="134" y1="8" y2="8" />
    {present.map((v, i) => <circle key={i} cx={x(v)} cy="8" r="2.6" />)}
    {worst != null && <circle className="worst" cx={x(worst)} cy="8" r="3.6" />}
    {best != null && <circle className="best" cx={x(best)} cy="8" r="3.6" />}
  </svg>;
}

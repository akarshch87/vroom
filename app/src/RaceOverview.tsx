// The race overview: all your attempts on one course. Where you're consistent, where you bleed time,
// your theoretical best and a per-corner deep dive. Rule-based, from the engineer's per-corner measurements.
import { useEffect, useMemo, useState } from 'react';
import { clock, number, raceDate } from './model';
import { CourseMap } from './EngineerPlots';
import { Linked } from './links';
import { oops, praise, word } from './words';
import type { Analysis, Bend, Meter, Setup } from './RaceEngineer';

const MPH = 2.236936;
export type OverviewRow = { run: number; seconds: number; entry_speed: number; min_speed: number; exit_speed: number; gas_speed?: number | null;
  brake_at: number | null; brake_carried?: boolean; throttle_at: number | null; flat_out?: boolean; slip_ratio: number; slip_angle: number; corrections: number;
  collision: boolean; lockup: boolean; start: number };
export type OverviewSplit = { number: number; corner: number | null; start: number; end: number; rows: OverviewRow[] };
export type OverviewRun = { key: string; number: number; date: string; session: string; status: string; elapsed: number | null; start: number;
  car?: number; config?: Setup | null };
export type Overview = { status: null; track: Analysis['track'] & { id: string; sectors: { start: number; end: number; corner: number | null }[] };
  runs: OverviewRun[]; splits: OverviewSplit[]; restarted_after: Record<string, number>; best: string | null; route: (Meter | null)[] | null };

/** Fewer runs than this through a split and we say so instead of pretending to know. */
export const ENOUGH = 3;
/** Corners are T1, T2…; the straights between them S1, S2… */
export const splitName = (split: Pick<OverviewSplit, 'corner' | 'number'>, _short = false) =>
  split.corner ? 'T' + split.corner : 'S' + split.number;
const sameSetup = (a?: Setup | null, b?: Setup | null) => !!a && !!b && a.join() === b.join();

/** Only the runs in one car, class and PI, so "your best" is something you can actually match. */
export function forSetup(data: Overview, setup: Setup | null | undefined): Overview {
  if (!setup || data.runs.every(run => sameSetup(run.config, setup))) return data;
  return { ...data, splits: data.splits.map(split => ({ ...split, rows: split.rows.filter(row => sameSetup(data.runs[row.run].config, setup)) })) };
}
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
  // A run that hit something can bounce through quicker than you could drive it, so it never counts as your best.
  const clean = rows.filter(row => !row.collision);
  const best = (clean.length ? clean : rows).reduce((a, b) => b.seconds < a.seconds ? b : a);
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
  ['consistency', 'Consistency', 'Green: the same every time. Red: changes a lot from run to run. Labels: how much your time swings.'],
  ['lost', 'Time lost', 'Average time lost against your own best in each part. Red costs the most.'],
  ['room', 'Room to improve', 'Your typical time minus your best. Red is where a normal run leaves the most on the table.'],
  ['speed', 'Speed', 'Your fastest finish, colored by speed: red slow, green fast. Labels: your typical slowest speed.'],
];

export function RaceOverview({ data: everything, open, finishes, carName, embedded, onTurn, seed = '', turn }: { data: Overview; open: (key: string, time: number) => void;
  finishes: number; carName?: (key: string) => string | undefined;
  /** On the race page, which already has the map: leave this one's map out. */
  embedded?: boolean;
  /** A turn was picked here: the page moves its map and video there too. */
  onTurn?: (corner: number) => void; seed?: string;
  /** The turn picked on the page's map, so the deep dive follows it. */
  turn?: number }) {
  // Compare like with like: only runs in the car, class and PI of your latest attempt.
  const latest = everything.runs[everything.runs.length - 1];
  const data = useMemo(() => forSetup(everything, latest?.config), [everything, latest]);
  const sameCar = everything.runs.filter(run => !latest?.config || sameSetup(run.config, latest.config)).length;
  const stats = useMemo(() => data.splits.map(splitStats), [data]);
  const [mode, setMode] = useState<MapMode>('room');
  const corners = stats.filter((item): item is SplitStats => !!item && item.split.corner != null);
  const worstCorner = [...corners].filter(item => item.n >= ENOUGH).sort((a, b) => b.room - a.room)[0];
  const [picked, setPickedState] = useState<number>();
  useEffect(() => {
    const split = turn == null ? undefined : data.splits.find(item => item.corner === turn);
    if (split) setPickedState(split.number);
  }, [turn, data]);
  const setPicked = (number: number) => {
    setPickedState(number);
    const corner = data.splits.find(item => item.number === number)?.corner;
    if (corner != null) onTurn?.(corner);
  };
  const chosen = stats.find(item => item?.split.number === (picked ?? worstCorner?.split.number)) ?? null;
  const notes = useMemo(() => noticed(data, stats), [data, stats]);
  const runName = (row: OverviewRow) => 'run ' + data.runs[row.run].number;
  const go = (row: OverviewRow) => open(data.runs[row.run].key, row.start);
  const links = {
    turn: (corner: number) => { const split = data.splits.find(item => item.corner === corner); if (split) setPicked(split.number); },
    straight: (number: number) => setPicked(number),
    run: (number: number) => { const run = data.runs.find(item => item.number === number); if (run) open(run.key, run.start); },
  };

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
      models: { version: 0, status: '', rows: 0, runs: 0, available: 0, validation: null, clusters: null, predictions: [], anomalies: [] } };
    return result;
  }, [data, stats, mode]);
  const labels = useMemo(() => new Map(corners.map(item => [item.split.corner!, item.n < 2 ? null
    : mode === 'consistency' ? item.spread : mode === 'lost' ? item.lost : mode === 'room' ? item.room
    : quantile(item.split.rows.map(row => row.min_speed), .5) * MPH])), [corners, mode]);
  const median = quantile([...labels.values()].filter((v): v is number => v != null), .5);

  if (data.runs.length < 2) return <p className="eng-muted overview-empty">Only one attempt on this course so far. Race it a few more times and this page fills in.</p>;
  const car = latest && carName?.(latest.key);
  return <div className="overview">
    {sameCar < everything.runs.length && <p className="eng-notice">Showing the {sameCar} attempts in your latest car{car ? ` (${car})` : ''}, same class and PI.
      The other {everything.runs.length - sameCar} were in a different car or setup.</p>}
    {!embedded && <section className="overview-top">
      <div className="overview-theory">
        <h2 className="rail-title">Theoretical best</h2>
        {theory != null ? <>
          <strong>{clock(theory, true)}</strong>
          <p>{Number.isFinite(realBest) ? <>Your real best is {clock(realBest, true)}. <b>You left {(realBest - theory).toFixed(2)} s on the table.</b></> : 'No full finish yet to compare it with.'}</p>
          <small>Your fastest clean run through every corner and straight, stitched together. The pieces might not chain into one real lap.</small>
          <details><summary>Where each piece comes from</summary>
            <div className="theory-pieces">{stats.map(item => item && <button type="button" key={item.split.number} onClick={() => go(item.best)}
              title={`${splitName(item.split)}: ${item.best.seconds.toFixed(2)} s in run ${data.runs[item.best.run].number} (${raceDate(data.runs[item.best.run].date)})`}>
              <b>{splitName(item.split)}</b><span>{runName(item.best)}</span></button>)}</div></details>
        </> : <p className="eng-muted">Not enough data yet: some part of the track hasn't been driven cleanly in any run.</p>}
      </div>
      <div className="overview-notes">
        <h2 className="rail-title">Here's what I noticed</h2>
        {notes.length ? <ul>{notes.map(note => <li key={note}><Linked text={note} to={links} /></li>)}</ul>
          : <p className="eng-muted">Nothing stands out yet.</p>}
        <small className="eng-muted">{data.runs.length} attempts, {finishes} finished. Restarts count up to where you quit.</small>
      </div>
    </section>}

    {!embedded && <section className="run-debrief overview-verdict">
      <div className="run-debrief-cols two">
        <div><h3>{word(praise, seed + '|steady')}</h3>{steady.length ? <ul>{steady.map(item => <li key={item.split.number}>
          <button type="button" onClick={() => setPicked(item.split.number)}><b>{splitName(item.split)}</b><strong className="gain">±{(item.spread / 2).toFixed(2)}</strong></button>
          <span>The same every time across {item.n} runs.</span></li>)}</ul>
          : <p className="eng-muted">Not enough runs yet to call anything consistent.</p>}</div>
        <div><h3>{word(oops, seed + '|costly')}</h3>{costly.length ? <ul>{costly.map(item => <li key={item.split.number}>
          <button type="button" onClick={() => setPicked(item.split.number)}><b>{splitName(item.split)}</b><strong className="loss">+{item.room.toFixed(2)}</strong></button>
          <span>Typically {item.room.toFixed(2)} s slower than your best (<button type="button" className="text-link" onClick={() => go(item.best)}>{runName(item.best)}</button>).</span></li>)}</ul>
          : <p className="eng-muted">Nothing expensive enough to roast. Yet.</p>}</div>
      </div>
    </section>}

    {analysis && !embedded && <section className="analysis-map overview-map">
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

/** A distance from the turn's start line, in words. */
const where = (value: number) => Math.round(value) < 0 ? number(-value) + ' m before' : number(value) + ' m in';

type Field = { label: string; unit: string; read: (row: OverviewRow) => number | null; show: (value: number | null, row?: OverviewRow) => string };
const fields: Field[] = [
  { label: 'Time', unit: 's', read: row => row.seconds, show: value => value == null ? '—' : value.toFixed(2) + ' s' },
  { label: 'Entry speed', unit: 'mph', read: row => row.entry_speed * MPH, show: value => value == null ? '—' : number(value) + ' mph' },
  { label: 'Slowest speed', unit: 'mph', read: row => row.min_speed * MPH, show: value => value == null ? '—' : number(value) + ' mph' },
  // Exit speed is taken where you got back on the gas: the turn's end line can come before you finish slowing down.
  { label: 'Exit speed', unit: 'mph', read: row => row.gas_speed == null ? null : row.gas_speed * MPH,
    show: value => value == null ? 'not back on gas' : number(value) + ' mph' },
  // Braking usually starts before the turn's start line, so negative means "before the turn".
  { label: 'Braking point', unit: 'm', read: row => row.brake_at,
    show: (value, row) => row?.brake_carried ? 'from turn before' : value == null ? 'no brake' : where(value) },
  // Flat out counts as picking up the throttle at the very start: you never lifted.
  { label: 'Throttle pickup', unit: 'm', read: row => row.flat_out ? 0 : row.throttle_at,
    show: (value, row) => row?.flat_out ? 'flat out' : value == null ? 'not within 150 m' : where(value) },
  { label: 'Tire slip (peak)', unit: '', read: row => row.slip_ratio, show: value => value == null ? '—' : value.toFixed(2) },
  { label: 'Lockup', unit: '', read: row => row.lockup ? 1 : 0, show: value => value ? 'yes' : 'no' },
];

function DeepDive({ data, stats, chosen, pick, go }: { data: Overview; stats: (SplitStats | null)[]; chosen: SplitStats | null;
  pick: (number: number) => void; go: (row: OverviewRow) => void }) {
  const runName = (row: OverviewRow) => 'run ' + data.runs[row.run].number;
  // How your best finish (the run All runs is built around) did here.
  const finish = chosen?.split.rows.find(row => data.runs[row.run].key === data.best);
  // The middle of the runs that have this measurement. When most runs don't (no braking, say), say that instead.
  const middle = (field: Field) => {
    const rows = chosen!.split.rows, measured = rows.filter(row => field.read(row) != null);
    if (measured.length * 2 < rows.length) {
      // Most runs have no value here: say why, using the most common reason (for example "from turn before").
      const counts = new Map<string, number>();
      for (const row of rows) if (field.read(row) == null) { const why = field.show(null, row); counts.set(why, (counts.get(why) ?? 0) + 1); }
      const [why, count] = [...counts].sort((a, b) => b[1] - a[1])[0];
      return <td><span className="deep-count">{why} in {count} of {rows.length} runs</span></td>;
    }
    const row = medianRow(measured, item => field.read(item)!);
    return <td><button type="button" onClick={() => go(row)}>{field.show(field.read(row), row)}<small>{runName(row)}</small></button></td>;
  };
  return <section className="deep-dive">
    <header><h2 className="rail-title">Deep dive</h2>
      <select aria-label="Corner or straight" value={chosen?.split.number ?? ''} onChange={event => pick(Number(event.target.value))}>
        {data.splits.map(split => <option key={split.number} value={split.number}>{splitName(split)}{split.rows.length < ENOUGH ? ' (not enough runs)' : ''}</option>)}
      </select>
      <small className="eng-muted">Fastest and slowest here are your quickest and slowest clean runs through {chosen ? splitName(chosen.split) : 'this part'}, by time. Every other row shows what that same run did, so it isn't always the highest or lowest number. Middle value is the middle of all your runs for that row alone, so its run can change row to row. Exit speed in a turn is where you got back on the gas; on a straight it's the end line. Click a value to watch it.</small>
      <span className="deep-key"><i className="box" />Middle half of your runs<i className="tick" />Middle value<i className="dot best" />Fastest run here<i className="dot worst" />Slowest run here<i className="dot finish" />Your best finish</span>
    </header>
    {!chosen ? <p className="eng-muted">Nobody got cleanly through this part yet.</p>
      : chosen.n < ENOUGH ? <p className="eng-muted">Only {chosen.n} {chosen.n === 1 ? 'run' : 'runs'} got cleanly through {splitName(chosen.split)}. Need {ENOUGH} for a fair read.</p>
      : <table className="deep-table">
        <thead><tr><th /><th>Your best finish{finish ? <small>{runName(finish)}</small> : null}</th><th>Fastest here<small>{runName(chosen.best)}</small></th>
          <th>Middle value</th><th>Slowest here<small>{runName(chosen.worst)}</small></th><th>Every run</th></tr></thead>
        <tbody>{fields.map(field => {
          const cell = (row: OverviewRow) => <td><button type="button" onClick={() => go(row)}>{field.show(field.read(row), row)}<small>{runName(row)}</small></button></td>;
          const values = chosen.split.rows.map(field.read);
          const locks = field.label === 'Lockup';
          return <tr key={field.label}><th scope="row">{field.label}</th>{finish ? cell(finish) : <td><span className="eng-muted">—</span></td>}{cell(chosen.best)}
            {locks ? <td><span className="deep-count">{chosen.lockups} of {chosen.n} runs</span></td> : middle(field)}
            {cell(chosen.worst)}<td>{locks ? null : <Strip values={values} total={chosen.n} best={field.read(chosen.best)} worst={field.read(chosen.worst)} finish={finish ? field.read(finish) : null} unit={field.unit} show={value => field.show(value)} />}</td></tr>;
        })}</tbody>
      </table>}
    <div className="deep-chips">{stats.map(item => item && item.split.corner != null && <button type="button" key={item.split.number}
      aria-pressed={chosen?.split.number === item.split.number} className={item.n < ENOUGH ? 'thin' : ''} onClick={() => pick(item.split.number)}>{splitName(item.split, true)}</button>)}</div>
  </section>;
}

/** Every run at a glance, as a box and whisker: whiskers reach your lowest and highest value, the box holds the middle half
 * of your runs and the tick is the typical (middle) run. Fastest run through here green, slowest red, your best finish a pink ring. */
function Strip({ values, total, best, worst, finish, unit, show }: { values: (number | null)[]; total: number; best: number | null; worst: number | null; finish: number | null; unit: string;
  /** Writes a value the same way the table does ("76 m before", not "−76 m"). */
  show?: (value: number) => string }) {
  const present = values.filter((v): v is number => v != null);
  if (present.length < 2) return <span className="eng-muted">—</span>;
  const low = Math.min(...present), high = Math.max(...present), span = high - low || 1;
  const x = (v: number) => 6 + (v - low) / span * 128;
  const places = unit === 's' || unit === '' ? 2 : 0;
  const label = (v: number) => show ? show(v) : number(v, places) + (unit ? ' ' + unit : '');
  const q1 = quantile(present, .25), mid = quantile(present, .5), q3 = quantile(present, .75);
  return <span className="deep-strip-scale">
    <small>{label(low)}</small>
    <svg className="deep-strip" viewBox="0 0 140 16" role="img"
      aria-label={`${present.length} runs from ${label(low)} to ${label(high)}, middle half ${label(q1)} to ${label(q3)}`}>
      <line x1="6" x2="134" y1="8" y2="8" />
      <line className="whisker" x1="6" x2="6" y1="4" y2="12" /><line className="whisker" x1="134" x2="134" y1="4" y2="12" />
      <rect className="box" x={x(q1)} y="3" width={Math.max(1.5, x(q3) - x(q1))} height="10" rx="2" />
      <line className="median" x1={x(mid)} x2={x(mid)} y1="3" y2="13" />
      {worst != null && <circle className="worst" cx={x(worst)} cy="8" r="3.4" />}
      {best != null && <circle className="best" cx={x(best)} cy="8" r="3.4" />}
      {finish != null && <circle className="finish" cx={x(finish)} cy="8" r="5" />}
    </svg>
    <small>{label(high)}</small>
    {present.length < total && <small className="deep-of">{present.length} of {total} runs</small>}
  </span>;
}

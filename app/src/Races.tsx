import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Download, Flag, MapPin, Timer } from 'lucide-react';
import { HistoricalResults } from './HistoricalResults';
import { RaceEngineer } from './RaceEngineer';
import { Replay } from './Replay';
import { RouteMap } from './RouteMap';
import { call, classPI, clock, delta, indexAt, number, raceDate, racePoints, raceStatus,
  type Comparison, type Drive, type HistoricalTime, type MapImage, type Race, type RaceCourse, type RaceSelection, type Run, type State } from './model';
import './races.css';

const carName = (run: Run) => run.car_name || (run.car == null ? 'Unknown car' : 'Car ' + run.car);
const attemptLabel = (run: Run) => [raceDate(run.started_at), raceStatus[run.status], clock(run.elapsed, true), carName(run), classPI(run.car_class, run.performance_index)].filter(Boolean).join(' · ');
const compareModes = { best: 'Best recorded', previous: 'Previous finish', slowest: 'Slowest', manual: 'Specific attempt' } as const;
type CompareMode = keyof typeof compareModes;
type Corner = Comparison['corners'][number];

function fastest(runs: Run[]) {
  return runs.reduce<Run | undefined>((best, run) => !best || run.elapsed < best.elapsed ? run : best, undefined);
}

export function chooseReference(attempt: Run, alternatives: Run[], mode: CompareMode, car: string) {
  const candidates = alternatives.filter(other => other.comparable && other.key !== attempt.key
    && (car === 'auto' || car === 'any' || String(other.car) === car)
    && (mode !== 'previous' || Date.parse(other.started_at) < Date.parse(attempt.started_at)));
  const exact = candidates.filter(other => other.car === attempt.car && other.performance_index === attempt.performance_index);
  const sameCar = candidates.filter(other => other.car === attempt.car);
  const eligible = car === 'auto' ? exact.length ? exact : sameCar.length ? sameCar : candidates : candidates;
  if (mode === 'previous') return eligible.filter(other => Date.parse(other.started_at) < Date.parse(attempt.started_at))
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
  if (mode === 'best') return fastest(eligible);
  return eligible.reduce<Run | undefined>((slowest, other) => !slowest || other.elapsed > slowest.elapsed ? other : slowest, undefined);
}

function cornerEvidence(corner: Corner) {
  const distance = (value: number | null | undefined, action: string) => value != null && Math.abs(value) >= 3
    ? action + ' ' + number(Math.abs(value)) + ' m ' + (value < 0 ? 'earlier' : 'later') : undefined;
  return [distance(corner.brake_delta_m, 'Braked'), distance(corner.throttle_delta_m, 'Back on throttle'),
    'Apex ' + number(corner.apex_mph) + ' / ' + number(corner.best_apex_mph) + ' mph',
    'Exit ' + number(corner.exit_mph) + ' / ' + number(corner.best_exit_mph) + ' mph'].filter(Boolean).join(' · ');
}

function cornerFocus(corner: Corner) {
  if ((corner.throttle_delta_m ?? 0) >= 6 && corner.exit_mph < corner.best_exit_mph - 2) return 'Compare throttle pickup through the exit.';
  if ((corner.brake_delta_m ?? 0) <= -6 && corner.apex_mph < corner.best_apex_mph - 2) return 'Compare brake release and speed into the apex.';
  return corner.exit_mph < corner.best_exit_mph - 2 ? 'Compare the line from the apex to the exit.' : 'Compare the entry and apex speed.';
}

function RaceReplay({ group, run, drive, custom, best, reference, compareMode, state, fail, openDrive, revision }: { group: Race; run: Run; drive: Drive;
  custom: MapImage | null; best?: Run; reference?: Run; compareMode: CompareMode; state: State | null; fail: (error: unknown) => void;
  openDrive: (session: string, time: number) => void; revision: number }) {
  const [requested, setRequested] = useState<{ time: number }>();
  const [replayTime, setReplayTime] = useState(run.start_seconds);
  const reportPosition = useCallback((time: number) => {
    setReplayTime(previous => Math.abs(time - previous) >= .08 ? time : previous);
  }, []);
  const [ghostMode, setGhostMode] = useState<'clock' | 'distance'>('clock');
  const [result, setResult] = useState<{ key: string; data?: Comparison }>();
  const replay = useRef<HTMLDivElement>(null);
  const comparisonKey = reference ? run.key + '|' + reference.key : '';
  const comparison = result?.key === comparisonKey ? result.data : undefined;
  const range = useMemo(() => ({ start: run.start_seconds, end: run.end_seconds }), [run.start_seconds, run.end_seconds]);
  const replayDrive = useMemo(() => !run.video && drive.clip ? { ...drive, clip: null } : drive, [drive, run.video]);
  const points = useMemo(() => racePoints(run), [run]);
  const recordedRoute = useMemo(() => drive.points.filter(point => point.elapsed_seconds >= range.start && point.elapsed_seconds <= range.end)
    .map(point => ({ ...point, elapsed_seconds: point.elapsed_seconds - range.start })), [drive.points, range]);
  const activePoints = useMemo(() => racePoints(run, true), [run]);
  const ghost = useMemo(() => reference ? racePoints(reference, true) : undefined, [reference]);
  const differences = useMemo(() => ghost?.length === activePoints.length
    ? activePoints.map((point, i) => point.elapsed_seconds - ghost[i].elapsed_seconds) : undefined, [activePoints, ghost]);
  const markers = useMemo(() => comparison?.corners.map(corner => ({ index: corner.turn, label: String(corner.number) })), [comparison]);
  const moments = useMemo(() => [
    { time: run.start_seconds, label: 'Race start' },
    { time: run.end_seconds, label: { finished: 'Finish', restarted: 'Restart', incomplete: 'Attempt ended' }[run.status] }
  ], [run.start_seconds, run.end_seconds, run.status]);

  useEffect(() => {
    if (!reference) return;
    let active = true;
    void call<Comparison>('compare', run.key, reference.key).then(data => {
      if (active) setResult({ key: comparisonKey, data });
    }).catch(error => {
      if (active) { setResult({ key: comparisonKey }); fail(error); }
    });
    return () => { active = false; };
  }, [run.key, reference?.key, comparisonKey, fail]);

  function ghostClock(wallTime: number) {
    const index = indexAt(points, wallTime);
    if (index < 0) return 0;
    const path = ghostMode === 'distance' && ghost?.length === points.length ? ghost : activePoints;
    const current = path[index].elapsed_seconds;
    const next = points[index + 1];
    if (!next || next.elapsed_seconds <= points[index].elapsed_seconds) return current;
    const fraction = (wallTime - points[index].elapsed_seconds) / (next.elapsed_seconds - points[index].elapsed_seconds);
    return current + (path[index + 1].elapsed_seconds - current) * fraction;
  }

  function jump(index: number) {
    const point = points[index];
    if (!point) return;
    setRequested({ time: range.start + point.elapsed_seconds });
    replay.current?.scrollIntoView({ block: 'start' });
  }

  const exportState = state?.export;
  const corners = comparison?.corners ?? [];
  const losses = corners.filter(corner => corner.delta > .015).sort((a, b) => b.delta - a.delta);
  const gains = corners.filter(corner => corner.delta < -.015).sort((a, b) => a.delta - b.delta);
  const cornerRow = (corner: Corner) => <button type="button" className="list-row corner-row" key={corner.number}
    onClick={() => jump(corner.start)}><div><b>Turn {corner.number}</b><span>{cornerEvidence(corner)}</span></div>
    <strong className={corner.delta < 0 ? 'gain' : 'loss'}>{delta(corner.delta)}</strong></button>;
  const finishGap = reference ? run.elapsed - reference.elapsed : 0;
  return <>
    {run.comparable && <section className="card race-compare-summary" aria-label="Finish time comparison">
      <div><span>Selected finish</span><strong>{clock(run.elapsed, true)}</strong><small>{carName(run)}</small></div>
      {best && <div><span>Best recorded</span><strong>{clock(best.elapsed, true)}</strong><small>{carName(best)}</small></div>}
      {reference && <><div><span>{compareModes[compareMode]} reference</span><strong>{clock(reference.elapsed, true)}</strong><small>{carName(reference)}</small></div>
      <div><span>Gap to reference</span><strong className={finishGap < 0 ? 'gain' : finishGap > 0 ? 'loss' : ''}>
        {delta(finishGap)}</strong><small>{raceDate(reference.started_at)}</small></div>
      <button className="race-export" disabled={!comparison || !state?.ffmpeg || exportState?.state === 'running'}
        onClick={() => { void window.vroom.exportRace(group.name, run.key, reference.key).catch(fail); }}><Download size={15} /> Export ghost</button>
      {exportState && <p className="export-state" role="status">{exportState.state === 'running' ? 'Exporting ghost replay.'
        : exportState.state === 'done' ? 'Saved ' + exportState.name : exportState.message}</p>}</>}
    </section>}
    <RaceEngineer run={run} reference={reference} runs={group.runs} openDrive={openDrive} revision={revision} replayTime={replayTime}
      seek={(time, scroll) => { setRequested({ time }); if (scroll) replay.current?.scrollIntoView({ block: 'start' }); }} />
    <div ref={replay}>
      <Replay drive={replayDrive} custom={custom} range={range} moments={moments} seekRequest={requested} onPositionChange={reportPosition}
        route={(time, seek) => <section className="card stage-card">
          <header className="panel-heading"><h3><MapPin size={16} /> Race route</h3><span>{number(run.length / 1609.344, 2)} mi</span></header>
          <RouteMap points={comparison || !recordedRoute.length ? points : recordedRoute} other={comparison ? ghost : undefined}
            differences={comparison ? differences : undefined} markers={markers} custom={custom} resampled={!!comparison || !recordedRoute.length}
            ghostMode={ghostMode} setGhostMode={setGhostMode}
            time={time - range.start} otherTime={ghostClock(time - range.start)} seek={offset => seek(range.start + offset)} />
        </section>} />
    </div>
    {reference && <div className="race-grid race-comparison">
      <section className="card list-panel">
        <h3><Timer size={17} /> Sector splits</h3>
        {comparison ? comparison.sectors.map(([start, , change], i) =>
          <button type="button" className="list-row" key={start} onClick={() => jump(start)}>
            <b>Sector {i + 1}</b><strong className={change < 0 ? 'gain' : 'loss'}>{delta(change)}</strong>
          </button>) : <p className="muted">{result?.key === comparisonKey ? 'Could not load comparison' : 'Loading comparison.'}</p>}
      </section>
      {comparison && <section className="card list-panel">
        <h3>Corner comparison</h3>
        <small>Selected attempt / reference. Select a corner to seek to its entry.</small>
        {losses.length > 0 && <p>Start with Turn {losses[0].number}. {cornerFocus(losses[0])}</p>}
        {losses.length > 0 && <><h4>Where you lost time</h4>{losses.map(cornerRow)}</>}
        {gains.length > 0 && <><h4>Where you gained time</h4>{gains.map(cornerRow)}</>}
        {!losses.length && !gains.length && <span className="muted">No meaningful corner differences detected.</span>}
      </section>}
    </div>}
  </>;
}

export function Races({ custom, state, fail, openDrive, selected, select, revision }: {
  custom: MapImage | null; state: State | null; fail: (error: unknown) => void;
  openDrive: (id: string, time: number) => void; selected: RaceSelection;
  select: (value: RaceSelection) => void; revision: number;
}) {
  const [recorded, setRecorded] = useState<Race[]>([]);
  const [catalog, setCatalog] = useState<RaceCourse[]>([]);
  const [historical, setHistorical] = useState<HistoricalTime[]>([]);
  const [compareMode, setCompareMode] = useState<CompareMode>('best');
  const [car, setCar] = useState('auto');
  const [manual, setManual] = useState('');
  const [loading, setLoading] = useState(true);
  const [references, setReferences] = useState<{ key: string; runs: string[] }>();
  const [driveResult, setDriveResult] = useState<{ session: string; drive?: Drive }>();
  const groups = useMemo(() => {
    const byId = new Map(recorded.map(group => [group.id, group]));
    for (const row of historical) {
      const course = catalog.find(item => item.id === row.race_id);
      if (course && !byId.has(course.id)) byId.set(course.id, { ...course, runs: [] });
    }
    return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
  }, [recorded, catalog, historical]);
  const group = groups.find(item => item.runs.some(run => run.key === selected.attempt))
    ?? groups.find(item => item.id === selected.raceId) ?? groups[0];
  const run = group?.runs.find(item => item.key === selected.attempt) ?? group?.runs[0];
  const session = run?.session;
  const video = run?.video;
  const drive = driveResult?.session === session ? driveResult?.drive : undefined;
  const matching = references?.key === run?.key ? references?.runs : undefined;
  const alternatives = group?.runs.filter(item => matching?.includes(item.key)) ?? [];
  const cars = [...new Map(group?.runs.filter(item => item.car != null).map(item => [String(item.car), carName(item)])).entries()]
    .sort((a, b) => a[1].localeCompare(b[1]));
  const selectedCar = car === 'any' || cars.some(([id]) => id === car) ? car : 'auto';
  const manualOptions = alternatives.filter(other => selectedCar === 'auto' || selectedCar === 'any' || String(other.car) === selectedCar);
  const reference = run && (compareMode === 'manual' ? manualOptions.find(item => item.key === manual)
    ?? chooseReference(run, manualOptions, 'best', selectedCar) : chooseReference(run, alternatives, compareMode, selectedCar));
  const finished = group?.runs.filter(item => item.comparable && (!run?.comparable || !matching || item.key === run.key
    || matching.includes(item.key))) ?? [];
  const best = fastest(finished);
  const previous = run && chooseReference(run, finished, 'previous', selectedCar);

  useEffect(() => {
    let active = true;
    void call<Race[]>('races').then(items => { if (active) setRecorded(items); })
      .catch(error => { if (active) fail(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [revision, fail]);

  useEffect(() => {
    let active = true;
    void Promise.all([call<RaceCourse[]>('raceCatalog'), call<HistoricalTime[]>('historicalTimes')]).then(([courses, rows]) => {
      if (active) { setCatalog(courses); setHistorical(rows); }
    }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [fail]);

  const attempt = run?.comparable ? run.key : undefined;
  useEffect(() => {
    if (!attempt) return;
    let active = true;
    void call<string[]>('raceReferences', attempt).then(runs => {
      if (active) setReferences({ key: attempt, runs });
    }).catch(error => { if (active) { setReferences({ key: attempt, runs: [] }); fail(error); } });
    return () => { active = false; };
  }, [attempt, revision, fail]);

  useEffect(() => {
    if (!session) return;
    let active = true;
    void call<Drive>('drive', session).then(data => {
      if (active) setDriveResult({ session, drive: data });
    }).catch(error => { if (active) { setDriveResult({ session }); fail(error); } });
    return () => { active = false; };
  }, [session, video, revision, fail]);

  const history = <HistoricalResults catalog={catalog} raceId={group?.id} rows={historical} fail={fail}
    saved={(rows, raceId) => {
      setHistorical(rows);
      if (raceId !== group?.id) select({ raceId });
    }} />;
  if (!group) return <div className="race-page">
    <div className="card empty roomy"><Flag size={35} /><strong>{loading ? 'Loading race history.' : 'No saved race attempts yet'}</strong>
      {!loading && <span>Complete a race in Forza with Data Out enabled.</span>}
    </div>
    {!loading && history}
  </div>;

  const unavailable = (selected.raceId && !groups.some(item => item.id === selected.raceId))
    || (selected.attempt && run?.key !== selected.attempt);
  return <div className="race-page race-review">
    <section className="card race-picker" aria-label="Race review selection">
      <label className="race-field">Race
        <select value={group.id} onChange={event => {
          const race = groups.find(item => item.id === event.target.value);
          if (race) { setCar('auto'); setManual(''); select({ raceId: race.id, attempt: race.runs[0]?.key }); }
        }}>
          {groups.map(item => <option key={item.id} value={item.id}>{item.name}{item.runs.length ? ' · ' + item.runs.length : ''}</option>)}
        </select>
      </label>
      <label className="race-field">Attempt
        <select value={run?.key ?? ''} disabled={!run} onChange={event => select({ raceId: group.id, attempt: event.target.value })}>
          {!run && <option value="">No telemetry recorded</option>}
          {group.runs.map(item => {
            const tags = [item.key === best?.key && 'Best recorded', item.key === previous?.key && 'Previous finish'].filter(Boolean);
            return <option key={item.key} value={item.key}>{attemptLabel(item)}{tags.length ? ' * ' + tags.join(', ') : ''}</option>;
          })}
        </select>
      </label>
      <label className="race-field">Compare with
        <select value={compareMode} disabled={!run?.comparable} onChange={event => setCompareMode(event.target.value as CompareMode)}>
          {Object.entries(compareModes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
      </label>
      <label className="race-field">Reference car
        <select value={selectedCar} disabled={!cars.length} onChange={event => setCar(event.target.value)}>
          <option value="auto">Prefer matching setup</option>
          <option value="any">Any car</option>
          {cars.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
        </select>
      </label>
      {compareMode === 'manual' && <label className="race-field">Reference attempt
        <select value={reference?.key ?? ''} disabled={!manualOptions.length} onChange={event => setManual(event.target.value)}>
          {!manualOptions.length && <option value="">No comparable attempt</option>}
          {manualOptions.map(item => <option key={item.key} value={item.key}>{attemptLabel(item)}</option>)}
        </select>
      </label>}
      {run && <div className="race-selection-meta">
        <strong>{carName(run)}</strong>{classPI(run.car_class, run.performance_index) &&
          <span className="eng-class-pi">{classPI(run.car_class, run.performance_index)}</span>}<span>{run.video ? 'Gameplay and telemetry' : 'Telemetry recorded'}</span>
        {run.comparable && !reference && <span role="status">{!matching ? 'Finding comparable finishes…' : compareMode === 'previous' && alternatives.length
          ? 'No earlier matching finish for this car filter.' : alternatives.length ? 'No matching finish for this car filter.'
            : 'A second matching finish is needed for comparison.'}</span>}
        {!run.comparable && <span>Finish required for comparison</span>}
        <button type="button" className="race-open-drive" onClick={() => openDrive(run.session, run.start_seconds)}>
          <ArrowUpRight size={16} /> Open full drive
        </button>
      </div>}
    </section>
    {unavailable && <p className="notice" role="status">That race or attempt is no longer available. Select an attempt to review it.</p>}
    {run && (drive ? <RaceReplay key={run.key} group={group} run={run} drive={drive} custom={custom} best={best} reference={reference}
      compareMode={compareMode} state={state} fail={fail} openDrive={openDrive} revision={revision} />
      : <div className="card empty roomy"><Flag size={35} /><strong>
        {driveResult?.session === session ? 'Could not load race replay' : 'Loading race replay.'}
      </strong></div>)}
    {history}
  </div>;
}

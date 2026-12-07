import { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, Download, Flag, MapPin, Timer } from 'lucide-react';
import { Replay } from './Replay';
import { RouteMap } from './RouteMap';
import { call, clock, delta, indexAt, number, raceDate, racePoints, raceStatus, valueAt,
  type Comparison, type Drive, type MapImage, type Race, type RaceSelection, type Run, type State } from './model';
import './races.css';

const carName = (run: Run) => run.car_name || (run.car == null ? 'Unknown car' : `Car ${run.car}`);
const attemptLabel = (run: Run) => `${raceDate(run.started_at)} · ${raceStatus[run.status]} · ${clock(run.elapsed, true)}`;

function RaceReplay({ group, run, drive, custom, state, fail }: { group: Race; run: Run; drive: Drive;
  custom: MapImage | null; state: State | null; fail: (error: unknown) => void }) {
  const [referenceId, setReferenceId] = useState('');
  const [requested, setRequested] = useState<{ time: number }>();
  const [position, setPosition] = useState(run.start_seconds);
  const [result, setResult] = useState<{ key: string; data?: Comparison }>();
  const alternatives = run.comparable ? group.runs.filter(item => item.comparable && item.key !== run.key) : [];
  const ranked = [...alternatives].sort((a, b) => Number(b.car === run.car) - Number(a.car === run.car) || a.elapsed - b.elapsed);
  const reference = alternatives.find(item => item.key === referenceId) ?? ranked[0];
  const comparisonKey = reference ? `${run.key}|${reference.key}` : '';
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

  const gameClock = (wallTime: number) => {
    const index = indexAt(points, wallTime);
    if (index < 0) return 0;
    const current = activePoints[index].elapsed_seconds;
    const next = points[index + 1];
    if (!next || next.elapsed_seconds <= points[index].elapsed_seconds) return current;
    const fraction = (wallTime - points[index].elapsed_seconds) / (next.elapsed_seconds - points[index].elapsed_seconds);
    return current + (activePoints[index + 1].elapsed_seconds - current) * fraction;
  };
  const jump = (index: number) => {
    const point = points[index];
    if (point) setRequested({ time: range.start + point.elapsed_seconds });
  };
  const exportState = state?.export;
  return <>
    <Replay drive={replayDrive} custom={custom} range={range} moments={moments} seekRequest={requested}
      onPositionChange={reference ? setPosition : undefined}
      route={(time: number, seek: (seconds: number) => void) => <section className="card stage-card">
        <header className="panel-heading"><h3><MapPin size={16} /> Race route</h3><span>{number(run.length / 1609.344, 2)} mi</span></header>
        <RouteMap points={comparison || !recordedRoute.length ? points : recordedRoute} other={comparison ? ghost : undefined}
          differences={comparison ? differences : undefined} markers={markers} custom={custom}
          time={time - range.start} otherTime={gameClock(time - range.start)} seek={offset => seek(range.start + offset)} />
      </section>} />
    {reference && <div className="race-grid race-comparison">
      <section className="card list-panel timing">
        <h3><Timer size={17} /> Compare finished attempts</h3>
        <label className="race-field">Reference attempt
          <select value={reference.key} onChange={event => setReferenceId(event.target.value)}>
            {alternatives.map(item => <option key={item.key} value={item.key}>{attemptLabel(item)} · {carName(item)}</option>)}
          </select>
        </label>
        <div className="timing-row"><i /><div><strong>{carName(run)}</strong><span>Selected attempt</span></div>
          <b>{number(valueAt(points, position - range.start)?.speed_mph)} mph</b></div>
        <div className="timing-row ghost"><i /><div><strong>{carName(reference)}</strong><span>Reference attempt</span></div>
          <b>{number(ghost && valueAt(ghost, gameClock(position - range.start))?.speed_mph)} mph</b></div>
        <button className="race-export" disabled={!comparison || !state?.ffmpeg || exportState?.state === 'running'}
          onClick={() => { void window.vroom.exportRace(group.name, run.key, reference.key).catch(fail); }}><Download size={15} /> Export ghost</button>
        {exportState && <p className="export-state" role="status">{exportState.state === 'running' ? 'Exporting ghost replay.'
          : exportState.state === 'done' ? 'Saved ' + exportState.name : exportState.message}</p>}
      </section>
      <section className="card list-panel">
        <h3>Sector and corner deltas</h3>
        {comparison ? <>
          {comparison.sectors.map(([start, , change], i) => <button type="button" className="list-row" key={start} onClick={() => jump(start)}>
            <b>Sector {i + 1}</b><strong className={change < 0 ? 'gain' : 'loss'}>{delta(change)}</strong></button>)}
          {comparison.corners.map(corner => <button type="button" className="list-row" key={corner.number} onClick={() => jump(corner.turn)}>
            <b>Turn {corner.number}</b><span>Apex {number(corner.apex_mph)} / {number(corner.best_apex_mph)} mph</span>
            <strong className={corner.delta < 0 ? 'gain' : 'loss'}>{delta(corner.delta)}</strong></button>)}
        </> : <p className="muted">{result?.key === comparisonKey ? 'Could not load comparison' : 'Loading comparison…'}</p>}
      </section>
    </div>}
  </>;
}

export function Races({ custom, state, fail, openDrive, selected, select, revision }: {
  custom: MapImage | null; state: State | null; fail: (error: unknown) => void;
  openDrive: (id: string, time: number) => void; selected: RaceSelection;
  select: (value: RaceSelection) => void; revision: number;
}) {
  const [groups, setGroups] = useState<Race[]>([]);
  const [loading, setLoading] = useState(true);
  const [driveResult, setDriveResult] = useState<{ session: string; drive?: Drive }>();
  const group = groups.find(item => item.runs.some(run => run.key === selected.attempt))
    ?? groups.find(item => item.id === selected.raceId) ?? groups[0];
  const run = group?.runs.find(item => item.key === selected.attempt) ?? group?.runs[0];
  const session = run?.session;
  const video = run?.video;
  const drive = driveResult?.session === session ? driveResult?.drive : undefined;

  useEffect(() => {
    let active = true;
    void call<Race[]>('races').then(items => {
      if (active) setGroups(items.filter(item => item.runs.length).sort((a, b) => a.name.localeCompare(b.name)));
    }).catch(error => { if (active) fail(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [revision, fail]);

  useEffect(() => {
    if (!session) return;
    let active = true;
    void call<Drive>('drive', session).then(data => {
      if (active) setDriveResult({ session, drive: data });
    }).catch(error => {
      if (active) { setDriveResult({ session }); fail(error); }
    });
    return () => { active = false; };
  }, [session, video, revision, fail]);

  if (!group || !run) return <div className="card empty roomy"><Flag size={35} />
    <strong>{loading ? 'Loading race history…' : 'No named race attempts yet'}</strong>
    {!loading && <span>Start an official race in Forza with Data Out enabled.</span>}
  </div>;

  const unavailable = (selected.raceId && !groups.some(item => item.id === selected.raceId))
    || (selected.attempt && run.key !== selected.attempt);
  return <div className="race-page race-review">
    <section className="card race-picker" aria-label="Race review selection">
      <label className="race-field">Race
        <select value={group.id} onChange={event => {
          const race = groups.find(item => item.id === event.target.value);
          if (race) select({ raceId: race.id, attempt: race.runs[0]?.key });
        }}>
          {groups.map(item => <option key={item.id} value={item.id}>{item.name} · {item.runs.length} {item.runs.length === 1 ? 'attempt' : 'attempts'}</option>)}
        </select>
      </label>
      <label className="race-field">Attempt
        <select value={run.key} onChange={event => select({ raceId: group.id, attempt: event.target.value })}>
          {group.runs.map(item => <option key={item.key} value={item.key}>{attemptLabel(item)}</option>)}
        </select>
      </label>
      <button type="button" className="race-open-drive" onClick={() => openDrive(run.session, run.start_seconds)}>
        <ArrowUpRight size={16} /> Open full drive
      </button>
      <div className="race-selection-meta">
        <strong>{carName(run)}</strong><span>{run.video ? 'Gameplay and telemetry' : 'Telemetry recorded'}</span>
      </div>
    </section>
    {unavailable && <p className="notice" role="status">That race or attempt is no longer available. Select an attempt to review it.</p>}
    {drive ? <RaceReplay key={run.key} group={group} run={run} drive={drive} custom={custom} state={state} fail={fail} />
      : <div className="card empty roomy"><Flag size={35} /><strong>
        {driveResult?.session === session ? 'Could not load race replay' : 'Loading race replay…'}
      </strong></div>}
  </div>;
}

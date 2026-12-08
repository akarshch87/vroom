import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Download } from 'lucide-react';
import { EngineerChat } from './EngineerChat';
import { HistoricalResults } from './HistoricalResults';
import { RaceEngineer, title as splitTitle, type Analysis } from './RaceEngineer';
import { Replay } from './Replay';
import { RouteMap } from './RouteMap';
import { call, classPI, clock, delta, indexAt, number, raceDate, racePoints,
  type Comparison, type Drive, type HistoricalTime, type MapImage, type Race, type RaceCourse, type RaceSelection, type Run, type State } from './model';
import './races.css';

const carName = (run: Run) => run.car_name || (run.car == null ? 'Unknown car' : 'Car ' + run.car);
const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
const attemptLabel = (run: Run) => [clock(run.elapsed, true), carName(run), raceDate(run.started_at)].join(' · ');
type CompareMode = 'best' | 'previous' | 'manual';
type Corner = Comparison['corners'][number];
type Difference = { key: string; label: string; detail: string; delta: number; time: number };

function fastest(runs: Run[]) {
  return runs.reduce<Run | undefined>((best, run) => !best || run.elapsed < best.elapsed ? run : best, undefined);
}

export function chooseReference(attempt: Run, alternatives: Run[], mode: CompareMode | 'slowest', car: string) {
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
  return [distance(corner.brake_delta_m, 'Braked'), distance(corner.throttle_delta_m, 'Throttle'),
    'apex ' + number(corner.apex_mph) + ' / ' + number(corner.best_apex_mph) + ' mph'].filter(Boolean).join(', ');
}

/** One compact line per notable split, largest effect first. Engineer splits reconcile to the finish gap, so prefer them. */
function differences(analysis: Analysis | undefined, comparison: Comparison | undefined, points: { elapsed_seconds: number }[], start: number): Difference[] {
  // Without a reliable full-route alignment the engineer's splits don't add up to the finish gap; use the corner comparison then.
  if (analysis?.comparison && analysis.finish != null) return analysis.splits.filter(row => row.delta != null && Math.abs(row.delta) > .04 && row.current?.valid)
    .sort((a, b) => Math.abs(b.delta!) - Math.abs(a.delta!)).map(row => ({
      key: 'split' + row.number, label: row.corner ? 'T' + row.corner : 'S' + row.number, time: row.current!.start,
      detail: [splitTitle(row), ...row.evidence.slice(0, 1).map(note => note.label.toLowerCase())].join(' · '), delta: row.delta! }));
  return (comparison?.corners ?? []).filter(corner => Math.abs(corner.delta) > .015).sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta))
    .map(corner => ({ key: 'corner' + corner.number, label: 'T' + corner.number, detail: cornerEvidence(corner), delta: corner.delta,
      time: start + (points[corner.start]?.elapsed_seconds ?? 0) }));
}

function Trend({ runs }: { runs: Run[] }) {
  const times = runs.filter(run => run.comparable).sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at)).map(run => run.elapsed);
  if (times.length < 2) return <span className="muted">{times.length ? 'One finish' : 'No finishes'}</span>;
  const low = Math.min(...times), high = Math.max(...times), span = high - low || 1;
  const points = times.map((value, i) => `${(i / (times.length - 1)) * 116 + 2},${((value - low) / span) * 24 + 3}`).join(' ');
  const faster = times[times.length - 1] <= times[0];
  return <svg className="race-trend" viewBox="0 0 120 30" role="img" aria-label={faster ? 'Finish times getting faster' : 'Finish times getting slower'}>
    <polyline points={points} /></svg>;
}

function RaceIndex({ groups, historical, catalog, loading, select, fail, saved }: { groups: Race[]; historical: HistoricalTime[];
  catalog: RaceCourse[]; loading: boolean; select: (value: RaceSelection) => void; fail: (error: unknown) => void;
  saved: (rows: HistoricalTime[]) => void }) {
  const rows = groups.map(group => {
    const best = fastest(group.runs.filter(run => run.comparable));
    const manual = historical.filter(row => row.race_id === group.id).sort((a, b) => a.elapsed - b.elapsed)[0];
    const last = group.runs.reduce((latest, run) => Math.max(latest, Date.parse(run.started_at)), 0);
    return { group, best, manual, last };
  }).sort((a, b) => b.last - a.last || a.group.name.localeCompare(b.group.name));
  return <div className="race-page">
    <header className="page-header"><div className="page-title"><h1>Races</h1>
      <p>Every race you have recorded, with your best time. Pick one to review it.</p></div></header>
    {!rows.length ? <div className="empty roomy"><strong>{loading ? 'Loading races…' : 'No races yet'}</strong>
      {!loading && <span>Finish a race in Forza with Data Out on and it shows up here.</span>}</div>
      : <div className="race-table" role="table" aria-label="Recorded races">
        <div className="race-row race-row-head" role="row"><span role="columnheader">Race</span><span role="columnheader">Your best</span>
          <span role="columnheader">Car</span><span role="columnheader">Attempts</span><span role="columnheader">Progress</span><span role="columnheader">Last raced</span></div>
        {rows.map(({ group, best, manual, last }) => <button type="button" role="row" key={group.id} className="race-row"
          onClick={() => select({ raceId: group.id, attempt: (best ?? group.runs[0])?.key })}>
          <span role="cell" className="race-name">{group.name}</span>
          <span role="cell" className="race-time">{best ? clock(best.elapsed, true) : manual ? clock(manual.elapsed, true) : '—'}</span>
          <span role="cell">{best ? [carName(best), classPI(best.car_class, best.performance_index)].filter(Boolean).join(' · ')
            : manual ? (manual.source === 'rivals' ? 'Rivals time' : 'Entered by hand') + (manual.car ? ' · ' + manual.car : '') : 'No finish yet'}</span>
          <span role="cell">{group.runs.length || '—'}</span>
          <span role="cell"><Trend runs={group.runs} /></span>
          <span role="cell">{last ? shortDate.format(last) : '—'}</span>
        </button>)}
      </div>}
    <p className="muted race-footnote">Restarts and unfinished attempts are kept inside each race. To name a race that wasn't recognised, open the drive and choose Edit.</p>
    <HistoricalResults catalog={catalog} rows={historical} fail={fail} saved={rows => saved(rows)} />
  </div>;
}

function RaceReview({ group, run, drive, custom, reference, references, ghost, setGhost, best, state, fail, openDrive, select, revision }: {
  group: Race; run: Run; drive?: Drive; custom: MapImage | null; reference?: Run; references?: Run[]; ghost: string; setGhost: (value: string) => void;
  best?: Run; state: State | null; fail: (error: unknown) => void; openDrive: (session: string, time: number) => void;
  select: (value: RaceSelection) => void; revision: number }) {
  const [requested, setRequested] = useState<{ time: number }>();
  const [replayTime, setReplayTime] = useState(run.start_seconds);
  const [ghostMode, setGhostMode] = useState<'clock' | 'distance'>('clock');
  const [result, setResult] = useState<{ key: string; data?: Comparison }>();
  const [analysis, setAnalysis] = useState<{ data?: Analysis; scope: string }>({ scope: 'car' });
  const [showAll, setShowAll] = useState(false);
  const top = useRef<HTMLDivElement>(null);
  const reportPosition = useCallback((time: number) => {
    setReplayTime(previous => Math.abs(time - previous) >= .08 ? time : previous);
  }, []);
  const onAnalysis = useCallback((data: Analysis | undefined, scope: string) => setAnalysis({ data, scope }), []);
  const comparisonKey = reference ? run.key + '|' + reference.key : '';
  const comparison = result?.key === comparisonKey ? result.data : undefined;
  const range = useMemo(() => ({ start: run.start_seconds, end: run.end_seconds }), [run.start_seconds, run.end_seconds]);
  const replayDrive = useMemo(() => drive && !run.video && drive.clip ? { ...drive, clip: null } : drive, [drive, run.video]);
  const points = useMemo(() => racePoints(run), [run]);
  const recordedRoute = useMemo(() => (drive?.points ?? []).filter(point => point.elapsed_seconds >= range.start && point.elapsed_seconds <= range.end)
    .map(point => ({ ...point, elapsed_seconds: point.elapsed_seconds - range.start })), [drive?.points, range]);
  const activePoints = useMemo(() => racePoints(run, true), [run]);
  const ghostPath = useMemo(() => reference ? racePoints(reference, true) : undefined, [reference]);
  const gaps = useMemo(() => ghostPath?.length === activePoints.length
    ? activePoints.map((point, i) => point.elapsed_seconds - ghostPath[i].elapsed_seconds) : undefined, [activePoints, ghostPath]);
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
    const path = ghostMode === 'distance' && ghostPath?.length === points.length ? ghostPath : activePoints;
    const current = path[index].elapsed_seconds;
    const next = points[index + 1];
    if (!next || next.elapsed_seconds <= points[index].elapsed_seconds) return current;
    const fraction = (wallTime - points[index].elapsed_seconds) / (next.elapsed_seconds - points[index].elapsed_seconds);
    return current + (path[index + 1].elapsed_seconds - current) * fraction;
  }
  const seek = (time: number, scroll = false) => {
    setRequested({ time });
    if (scroll) top.current?.scrollIntoView({ block: 'start', behavior: 'smooth' });
  };

  const exportState = state?.export;
  const finishGap = reference && run.comparable ? run.elapsed - reference.elapsed : undefined;
  const personalBest = run.comparable && best?.key === run.key && (references?.length ?? 0) > 0;
  const rows = differences(analysis.data, comparison, points, range.start);
  const shown = showAll ? rows : rows.slice(0, 5);
  const ordered = [...group.runs].sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
  const status = !run.comparable ? run.status === 'restarted' ? 'Restarted, so there is no finish to compare.' : 'No finish was detected for this attempt.'
    : !references ? 'Finding comparable finishes…' : !reference ? 'Finish this race again to get a ghost to compare against.' : undefined;
  return <div className="race-page race-review" ref={top}>
    <header className="race-head">
      <div className="page-title">
        <button type="button" className="crumb" onClick={() => select({})}>Races /</button>
        <h1>{group.name}</h1>
        <p>{[carName(run), classPI(run.car_class, run.performance_index), raceDate(run.started_at)].filter(Boolean).join(' · ')}
          <button type="button" className="link" onClick={() => openDrive(run.session, run.start_seconds)}>Open full drive <ArrowUpRight size={14} /></button></p>
      </div>
      <div className="race-figures">
        <div><span>{run.comparable ? 'Finish' : run.status === 'restarted' ? 'Restarted at' : 'Ended at'}</span><strong>{clock(run.elapsed, true)}</strong></div>
        {finishGap != null && <div><span>vs ghost</span><strong className={finishGap < 0 ? 'gain' : finishGap > 0 ? 'loss' : ''}>{delta(finishGap).replace(' s', '')}</strong></div>}
        {personalBest && <span className="pb-badge">Personal best</span>}
      </div>
    </header>

    <div className="attempt-bar">
      <span className="attempt-label">Attempts</span>
      <div className="attempt-chips">{ordered.map(item => <button type="button" key={item.key} aria-pressed={item.key === run.key}
        className={item.comparable ? '' : 'dnf'} title={attemptLabel(item)} onClick={() => select({ raceId: group.id, attempt: item.key })}>
        <b>{item.comparable ? clock(item.elapsed, true) : item.status === 'restarted' ? 'Restart' : 'DNF'}</b>
        <small>{shortDate.format(new Date(item.started_at))}{item.car !== run.car ? ' · ' + carName(item).replace(/^\d{4} /, '') : ''}</small>
      </button>)}</div>
      {run.comparable && <label className="ghost-select">Ghost<select value={ghost} disabled={!references?.length} onChange={event => setGhost(event.target.value)}>
        <option value="best">Best finish</option>
        <option value="previous">Previous finish</option>
        {(references ?? []).map(item => <option key={item.key} value={'run:' + item.key}>{attemptLabel(item)}</option>)}
      </select></label>}
      {reference && <button type="button" className="quiet" disabled={!comparison || !state?.ffmpeg || exportState?.state === 'running'}
        onClick={() => { void window.vroom.exportRace(group.name, run.key, reference.key).catch(fail); }}><Download size={15} /> Export</button>}
    </div>
    {(status || exportState) && <p className="race-status" role="status">{status}{exportState && ' ' + (exportState.state === 'running' ? 'Exporting ghost replay…'
      : exportState.state === 'done' ? 'Saved ' + exportState.name : exportState.message)}</p>}

    <div className="race-body">
      <div className="race-stage">{replayDrive ? <Replay compact drive={replayDrive} custom={custom} range={range} moments={moments} seekRequest={requested}
        onPositionChange={reportPosition}
        route={(time, seekTo) => <section className="stage-card">
          <RouteMap points={comparison || !recordedRoute.length ? points : recordedRoute} other={comparison ? ghostPath : undefined}
            differences={comparison ? gaps : undefined} markers={markers} custom={custom} resampled={!!comparison || !recordedRoute.length}
            ghostMode={ghostMode} setGhostMode={setGhostMode}
            time={time - range.start} otherTime={ghostClock(time - range.start)} seek={offset => seekTo(range.start + offset)} />
        </section>} /> : <div className="empty roomy"><strong>Loading race replay…</strong></div>}</div>
      <aside className="race-rail">
        {reference && <section aria-labelledby="race-differences">
          <h2 id="race-differences" className="rail-title">Biggest differences</h2>
          {rows.length ? <><p className="muted rail-hint">Select one to jump the replay there.</p>
            {shown.map(row => <button type="button" className="difference" key={row.key} onClick={() => seek(row.time, true)}>
              <b>{row.label}</b><span>{row.detail}</span><strong className={row.delta < 0 ? 'gain' : 'loss'}>{delta(row.delta).replace(' s', '')}</strong></button>)}
            {rows.length > 5 && <button type="button" className="link" onClick={() => setShowAll(!showAll)}>{showAll ? 'Show fewer' : `Show all ${rows.length}`}</button>}</>
            : <p className="muted">{comparison || analysis.data ? 'No meaningful differences.' : 'Comparing with the ghost…'}</p>}
        </section>}
        <EngineerChat run={run} reference={reference} scope={analysis.scope} revision={revision} debrief={analysis.data?.debrief} seek={time => seek(time, true)} />
        {analysis.data?.ideal?.estimate != null && <dl className="rail-facts">
          <div><dt>Theoretical best</dt><dd>{clock(analysis.data.ideal.estimate, true)}</dd></div>
          <div><dt>Top speed</dt><dd>{number(run.peak)} mph</dd></div>
        </dl>}
      </aside>
    </div>
    <RaceEngineer run={run} reference={reference} runs={group.runs} openDrive={openDrive} revision={revision} replayTime={replayTime}
      onAnalysis={onAnalysis} seek={seek} />
  </div>;
}

export function Races({ custom, state, fail, openDrive, selected, select, revision }: {
  custom: MapImage | null; state: State | null; fail: (error: unknown) => void;
  openDrive: (id: string, time: number) => void; selected: RaceSelection;
  select: (value: RaceSelection) => void; revision: number;
}) {
  const [recorded, setRecorded] = useState<Race[]>([]);
  const [catalog, setCatalog] = useState<RaceCourse[]>([]);
  const [historical, setHistorical] = useState<HistoricalTime[]>([]);
  const [ghost, setGhost] = useState('best');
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
  const browsing = !selected.raceId && !selected.attempt;
  const group = browsing ? undefined : groups.find(item => item.runs.some(run => run.key === selected.attempt))
    ?? groups.find(item => item.id === selected.raceId);
  const run = group?.runs.find(item => item.key === selected.attempt) ?? group?.runs[0];
  const session = run?.session;
  const video = run?.video;
  const drive = driveResult?.session === session ? driveResult?.drive : undefined;
  const matching = references?.key === run?.key ? references?.runs : undefined;
  const alternatives = useMemo(() => group?.runs.filter(item => matching?.includes(item.key)) ?? [], [group, matching]);
  const manual = ghost.startsWith('run:') ? alternatives.find(item => item.key === ghost.slice(4)) : undefined;
  const reference = run && (manual ?? chooseReference(run, alternatives, ghost === 'previous' ? 'previous' : 'best', 'auto'));
  const finished = group?.runs.filter(item => item.comparable && (!run?.comparable || !matching || item.key === run.key
    || matching.includes(item.key))) ?? [];
  const best = fastest(finished);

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

  if (browsing || !group) return <>
    {!browsing && !loading && <p className="notice" role="status">That race is no longer available.</p>}
    <RaceIndex groups={groups} historical={historical} catalog={catalog} loading={loading} select={value => { setGhost('best'); select(value); }}
      fail={fail} saved={setHistorical} />
  </>;
  if (!run) return <div className="race-page">
    <header className="race-head"><div className="page-title"><button type="button" className="crumb" onClick={() => select({})}>Races /</button>
      <h1>{group.name}</h1><p>No recorded attempts. Only times entered by hand.</p></div></header>
    <HistoricalResults catalog={catalog} raceId={group.id} rows={historical} fail={fail} saved={setHistorical} />
  </div>;
  return <RaceReview key={run.key} group={group} run={run} drive={drive} custom={custom} reference={reference}
    references={matching ? alternatives.filter(item => item.comparable) : undefined} ghost={ghost} setGhost={setGhost} best={best}
    state={state} fail={fail} openDrive={openDrive} select={select} revision={revision} />;
}

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowUpRight, Download } from 'lucide-react';
import { EngineerChat } from './EngineerChat';
import { HistoricalResults } from './HistoricalResults';
import { RaceEngineer, type Analysis } from './RaceEngineer';
import { readChannels, type Channel } from './EngineerPlots';
import { Replay } from './Replay';
import { RaceOverview, type Overview } from './RaceOverview';
import { call, classPI, clock, delta, indexAt, number, raceDate, racePoints,
  type Comparison, type Drive, type HistoricalTime, type MapImage, type Race, type RaceCourse, type RaceSelection, type Run, type Sample, type State } from './model';
import './races.css';

const carName = (run: Run) => run.car_name || (run.car == null ? 'Unknown car' : 'Car ' + run.car);
const shortDate = new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' });
const attemptLabel = (run: Run) => [clock(run.elapsed, true), carName(run), raceDate(run.started_at)].join(' · ');
type CompareMode = 'best' | 'previous' | 'manual';

type ViewMode = 'auto' | 'stacked' | 'split';
type View = { mode: ViewMode; map: boolean; corner: boolean; traces: boolean; engineer: boolean; more: boolean; channels: Channel[] };
const viewKey = 'vroom.race-view';
const defaultView: View = { mode: 'auto', map: true, corner: true, traces: true, engineer: true, more: true, channels: readChannels(undefined) };
function readView(): View {
  try {
    const saved = JSON.parse(localStorage.getItem(viewKey) ?? '{}');
    return { ...defaultView, ...saved, channels: readChannels(saved.channels) };
  } catch { return defaultView; }
}
function useWide() {
  const query = '(min-width: 1400px)';
  const [wide, setWide] = useState(() => window.matchMedia(query).matches);
  useEffect(() => {
    const media = window.matchMedia(query);
    const change = () => setWide(media.matches);
    media.addEventListener('change', change);
    return () => media.removeEventListener('change', change);
  }, []);
  return wide;
}
const panelNames = { map: 'Track map', corner: 'Corner details', traces: 'Traces', engineer: 'vroomie (AI chat)', more: 'Corner by corner, best and profile' } as const;

function ViewMenu({ view, set, video }: { view: View; set: (next: View) => void; video: boolean }) {
  return <details className="view-menu">
    <summary>Panels</summary>
    <div className="view-options">
      {video && <fieldset><legend>Video and analysis</legend>
        {([['auto', 'Fit to window'], ['stacked', 'Video on top'], ['split', 'Side by side']] as const).map(([mode, label]) =>
          <label key={mode}><input type="radio" name="race-view-mode" checked={view.mode === mode} onChange={() => set({ ...view, mode })} />{label}</label>)}
      </fieldset>}
      <fieldset><legend>Show</legend>
        {(Object.keys(panelNames) as (keyof typeof panelNames)[]).map(panel => <label key={panel}>
          <input type="checkbox" checked={view[panel]} onChange={() => set({ ...view, [panel]: !view[panel] })} />{panelNames[panel]}</label>)}
      </fieldset>
    </div>
  </details>;
}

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

/** Finish times oldest to newest. Lower on the chart is faster, so improvement runs downhill. */
function Trend({ runs }: { runs: Run[] }) {
  const times = runs.filter(run => run.comparable).sort((a, b) => Date.parse(a.started_at) - Date.parse(b.started_at)).map(run => run.elapsed);
  if (times.length < 2) return <span className="muted">{times.length ? 'One finish' : 'No finishes'}</span>;
  const low = Math.min(...times), high = Math.max(...times), span = high - low || 1;
  const y = (value: number) => 3 + (value - low) / span * 24;
  const coords = times.map((value, i) => [(i / (times.length - 1)) * 112 + 4, high === low ? 15 : 27 - (y(value) - 3)] as const);
  const change = times[times.length - 1] - times[0];
  const faster = change <= 0;
  const [lastX, lastY] = coords[coords.length - 1];
  return <span className="race-trend-cell" title={`${times.length} finishes, oldest to newest. Lower is faster.`}>
    <svg className={'race-trend ' + (faster ? 'faster' : 'slower')} viewBox="0 0 120 30" role="img"
      aria-label={`${faster ? 'Faster' : 'Slower'} by ${number(Math.abs(change), 1)} seconds from your first finish to your latest`}>
      <polyline points={coords.map(([px, py]) => `${px},${py}`).join(' ')} /><circle cx={lastX} cy={lastY} r="2.6" /></svg>
    <small className={faster ? 'gain' : 'loss'}>{delta(change)}</small>
  </span>;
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
          onClick={() => select({ raceId: group.id, view: 'hub' })}>
          <span role="cell" className="race-name">{group.name}</span>
          <span role="cell" className="race-time">{best ? clock(best.elapsed, true) : manual ? clock(manual.elapsed, true) : '—'}</span>
          <span role="cell">{best ? [carName(best), classPI(best.car_class, best.performance_index)].filter(Boolean).join(' · ')
            : manual ? (manual.source === 'rivals' ? 'Rivals time' : 'Entered by hand') + (manual.car ? ' · ' + manual.car : '') : 'No finish yet'}</span>
          <span role="cell">{group.runs.length || '—'}</span>
          <span role="cell"><Trend runs={group.runs} /></span>
          <span role="cell">{last ? shortDate.format(last) : '—'}</span>
        </button>)}
      </div>}
    <p className="muted race-footnote">Restarts and unfinished attempts are kept inside each race. To name a race that wasn't recognized, open the drive and choose Edit.</p>
    <HistoricalResults catalog={catalog} rows={historical} fail={fail} saved={rows => saved(rows)} />
  </div>;
}

/** The page a race opens on: pick the big picture or the attempts one by one. */
function RaceHub({ group, best, select }: { group: Race; best?: Run; select: (value: RaceSelection) => void }) {
  const finished = group.runs.filter(run => run.comparable).length;
  const latest = [...group.runs].sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at))[0];
  return <div className="race-page race-hub">
    <header className="race-head"><div className="page-title">
      <button type="button" className="crumb" onClick={() => select({})}>Races /</button>
      <h1>{group.name}</h1>
      <p>{group.runs.length} {group.runs.length === 1 ? 'attempt' : 'attempts'}, {finished} finished{best ? ` · best ${clock(best.elapsed, true)} in the ${carName(best)}` : ''}</p>
    </div></header>
    <div className="hub-choices">
      <button type="button" className="hub-choice" onClick={() => select({ raceId: group.id, view: 'overview' })}>
        <strong>Overview</strong>
        <span>Your theoretical best, the corners you nail, the ones that cost you, and every turn up close.</span>
      </button>
      <button type="button" className="hub-choice" onClick={() => select({ raceId: group.id, attempt: (best ?? latest)?.key })}>
        <strong>Let's see the attempts myself</strong>
        <span>One attempt at a time, with video, map and traces, against a ghost or your best at every corner.</span>
      </button>
    </div>
  </div>;
}

type OverviewResult = { raceId: string; data?: Overview; status?: string };

function OverviewPage({ group, result, select }: { group: Race; result?: OverviewResult; select: (value: RaceSelection) => void }) {
  const finishes = group.runs.filter(run => run.comparable).length;
  return <div className="race-page race-overview">
    <header className="race-head"><div className="page-title">
      <span className="crumbs"><button type="button" className="crumb" onClick={() => select({})}>Races /</button>
        <button type="button" className="crumb" onClick={() => select({ raceId: group.id, view: 'hub' })}>{group.name} /</button></span>
      <h1>Overview</h1>
    </div></header>
    {!result ? <div className="empty roomy"><strong>Loading the overview…</strong></div>
      : result.data ? <RaceOverview data={result.data} finishes={finishes} carName={key => { const run = group.runs.find(item => item.key === key); return run ? carName(run) : undefined; }}
        open={(key, time) => select({ raceId: group.id, attempt: key, seek: time })} />
      : <div className="empty roomy"><strong>Not enough data for an overview yet.</strong><span>{result.status}</span></div>}
  </div>;
}

function RaceReview({ group, run, drive, custom, reference, references, ghost, setGhost, ghostLabels, best, state, fail, openDrive, select, revision, renamed, initialSeek, bestCorners }: {
  group: Race; run: Run; drive?: Drive; custom: MapImage | null; reference?: Run; references?: Run[]; ghost: string; setGhost: (value: string) => void; ghostLabels: { best: string; previous: string };
  best?: Run; state: State | null; fail: (error: unknown) => void; openDrive: (session: string, time: number) => void;
  select: (value: RaceSelection) => void; revision: number; renamed: () => void; initialSeek?: number; bestCorners?: Overview | 'failed' }) {
  const [naming, setNaming] = useState<string>();
  const [requested, setRequested] = useState<{ time: number } | undefined>(() => initialSeek != null ? { time: initialSeek } : undefined);
  const [replayTime, setReplayTime] = useState(initialSeek ?? run.start_seconds);
  const [now, setNow] = useState<Sample>();
  const [result, setResult] = useState<{ key: string; data?: Comparison }>();
  const [analysis, setAnalysis] = useState<{ data?: Analysis; scope: string; failed?: string }>({ scope: 'car' });
  const [view, setViewState] = useState(readView);
  const wide = useWide();
  const top = useRef<HTMLDivElement>(null);
  const setView = (next: View) => {
    setViewState(next);
    try { localStorage.setItem(viewKey, JSON.stringify(next)); } catch { /* Keep the choice for this session. */ }
  };
  const reportPosition = useCallback((time: number) => {
    setReplayTime(previous => Math.abs(time - previous) >= .08 ? time : previous);
  }, []);
  const onAnalysis = useCallback((data: Analysis | undefined, scope: string, failed?: string) => setAnalysis({ data, scope, failed }), []);
  const comparisonKey = reference ? run.key + '|' + reference.key : '';
  const comparison = result?.key === comparisonKey ? result.data : undefined;
  const range = useMemo(() => ({ start: run.start_seconds, end: run.end_seconds }), [run.start_seconds, run.end_seconds]);
  const replayDrive = useMemo(() => drive && !run.video && drive.clip ? { ...drive, clip: null } : drive, [drive, run.video]);
  const moments = useMemo(() => [
    { time: run.start_seconds, label: 'Race start' },
    { time: run.end_seconds, label: { finished: 'Finish', restarted: 'Restart', incomplete: 'Attempt ended' }[run.status] }
  ], [run.start_seconds, run.end_seconds, run.status]);

  // The legacy comparison only feeds the ghost export now.
  useEffect(() => {
    if (!reference) return;
    let active = true;
    void call<Comparison>('compare', run.key, reference.key).then(data => {
      if (active) setResult({ key: comparisonKey, data });
    }).catch(() => { if (active) setResult({ key: comparisonKey }); });
    return () => { active = false; };
  }, [run.key, reference?.key, comparisonKey]);

  const seek = (time: number, scroll = false) => {
    setRequested({ time });
    if (scroll) top.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  };

  const exportState = state?.export;
  const finishGap = reference && run.comparable ? run.elapsed - reference.elapsed : undefined;
  const personalBest = run.comparable && best?.key === run.key && (references?.length ?? 0) > 0;
  const ordered = [...group.runs].sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
  const hasVideo = Boolean(run.video && drive?.clip);
  // Side by side, the engineer sits under the video; stacked, it follows the analysis.
  const side = hasVideo && (view.mode === 'split' || view.mode === 'auto' && wide);
  const turnAt = (corner: number) => { const data = analysis.data; const bend = data?.track.corners.find(item => item.number === corner); return bend ? data?.current[bend.start]?.[4] : undefined; };
  const chat = <EngineerChat run={run} reference={reference} scope={analysis.scope} revision={revision} debrief={analysis.data?.debrief} seek={time => seek(time, true)} turnAt={turnAt} />;
  const status = !run.comparable ? run.status === 'restarted'
      ? reference ? undefined : 'Restarted before the finish. Finish this race once to get a ghost for the corners you reached.'
      : 'No finish was detected for this attempt.'
    : !references ? 'Finding comparable finishes…' : !reference ? 'Finish this race again to get a ghost to compare against.' : undefined;
  return <div className="race-page race-review">
    <header className="race-head">
      <div className="page-title">
        <span className="crumbs"><button type="button" className="crumb" onClick={() => select({})}>Races /</button>
          <button type="button" className="crumb" onClick={() => select({ raceId: group.id, view: 'hub' })}>Race hub /</button></span>
        <h1>{group.name}</h1>
        {naming != null && run.car != null ? <form className="car-naming" onSubmit={event => {
          event.preventDefault();
          void call('carName', run.car, naming).then(() => { setNaming(undefined); renamed(); }).catch(fail);
        }}><input autoFocus value={naming} maxLength={150} placeholder="e.g. 2018 Ferrari 488 Pista" aria-label="Car name"
            onChange={event => setNaming(event.target.value)} onKeyDown={event => { if (event.key === 'Escape') setNaming(undefined); }} />
          <button className="primary">Save</button><button type="button" className="quiet" onClick={() => setNaming(undefined)}>Cancel</button></form>
        : <p>{run.car != null && <button type="button" className="car-name" title="Rename this car"
            onClick={() => setNaming(run.car_name ?? '')}>{carName(run)}{!run.car_name && <small> · name this car</small>}</button>}{run.car != null && '\u00a0· '}
          {[run.car == null ? carName(run) : '', classPI(run.car_class, run.performance_index), raceDate(run.started_at)].filter(Boolean).join(' · ')}
          <button type="button" className="link" onClick={() => openDrive(run.session, run.start_seconds)}>Open full drive <ArrowUpRight size={14} /></button></p>}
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
      {(run.comparable || run.status === 'restarted') && <label className="ghost-select">Ghost<select value={ghost} disabled={!references?.length} onChange={event => setGhost(event.target.value)}>
        <option value="best">{ghostLabels.best}</option>
        <option value="previous">{ghostLabels.previous}</option>
        <option value="corners">Your best ever at every corner</option>
        {(references ?? []).map(item => <option key={item.key} value={'run:' + item.key}>{attemptLabel(item)}</option>)}
      </select></label>}
      {reference && <button type="button" className="quiet" disabled={!comparison || !state?.ffmpeg || exportState?.state === 'running'}
        onClick={() => { void window.vroom.exportRace(group.name, run.key, reference.key).catch(fail); }}><Download size={15} /> Export</button>}
      <ViewMenu view={view} set={setView} video={hasVideo} />
    </div>
    {(status || exportState) && <p className="race-status" role="status">{status}{exportState && ' ' + (exportState.state === 'running' ? 'Exporting ghost replay…'
      : exportState.state === 'done' ? 'Saved ' + exportState.name : exportState.message)}</p>}

    <div ref={top} className={'race-workspace mode-' + (hasVideo ? view.mode : 'stacked') + (hasVideo ? ' has-video' : '') + (side ? ' side' : '')}>
      <div className="race-video">{replayDrive ? <Replay compact stageOnly drive={replayDrive} custom={custom} range={range} moments={moments}
        seekRequest={requested} onPositionChange={reportPosition} onSample={setNow} /> : <div className="empty roomy"><strong>Loading race replay…</strong></div>}
        {view.engineer && side && chat}</div>
      <div className="race-analysis">
        <RaceEngineer run={run} reference={reference} runs={group.runs} openDrive={openDrive} revision={revision} replayTime={replayTime}
          openAttempt={(key, time) => select({ raceId: group.id, attempt: key, seek: time })}
          now={now} panels={view} onAnalysis={onAnalysis} seek={seek} telemetry={drive?.telemetry} drive={drive} range={range}
          bestCorners={ghost === 'corners' ? bestCorners ?? 'loading' : undefined}
          setChannels={channels => setView({ ...view, channels })} />
        {view.engineer && !side && chat}
      </div>
    </div>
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
  const [reload, setReload] = useState(0);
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
  // Say exactly which finish each ghost choice is, so "best finish" on your best run isn't a mystery.
  const bestGhost = run && chooseReference(run, alternatives, 'best', 'auto');
  const previousGhost = run && chooseReference(run, alternatives, 'previous', 'auto');
  const ghostLabels = {
    best: bestGhost ? `Your ${run?.key === best?.key ? '2nd-best' : 'best'} finish · ${clock(bestGhost.elapsed, true)}` : 'Your best finish',
    previous: previousGhost ? `Your previous finish · ${clock(previousGhost.elapsed, true)}` : 'Your previous finish',
  };

  useEffect(() => {
    let active = true;
    void call<Race[]>('races').then(items => { if (active) setRecorded(items); })
      .catch(error => { if (active) fail(error); }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [revision, reload, fail]);

  useEffect(() => {
    let active = true;
    void Promise.all([call<RaceCourse[]>('raceCatalog'), call<HistoricalTime[]>('historicalTimes')]).then(([courses, rows]) => {
      if (active) { setCatalog(courses); setHistorical(rows); }
    }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [fail]);

  // Restarts get the finished attempts on the same course as ghosts, for the corners they reached.
  const attempt = run?.comparable || run?.status === 'restarted' ? run.key : undefined;
  useEffect(() => {
    if (!attempt) return;
    let active = true;
    void call<string[]>('raceReferences', attempt).then(runs => {
      if (active) setReferences({ key: attempt, runs });
    }).catch(error => { if (active) { setReferences({ key: attempt, runs: [] }); fail(error); } });
    return () => { active = false; };
  }, [attempt, revision, fail]);

  // All attempts on the course, for the overview and for racing your best ever at every corner.
  const [overview, setOverview] = useState<OverviewResult>();
  const wantOverview = group && group.runs.length && (selected.view === 'overview' || !selected.view && ghost === 'corners') ? group : undefined;
  useEffect(() => {
    if (!wantOverview) return;
    let active = true;
    const raceId = wantOverview.id;
    void call<Overview | { status: string }>('raceOverview', wantOverview.runs[0].key).then(data => {
      if (active) setOverview(data.status === null ? { raceId, data: data as Overview } : { raceId, status: data.status });
    }).catch(error => { if (active) setOverview({ raceId, status: String(error?.message ?? error) }); });
    return () => { active = false; };
  }, [wantOverview?.id, wantOverview?.runs.length, revision]);
  const overviewHere = overview?.raceId === group?.id ? overview : undefined;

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
  if (selected.view === 'hub') return <RaceHub group={group} best={fastest(group.runs.filter(item => item.comparable))} select={select} />;
  if (selected.view === 'overview') return <OverviewPage group={group} result={overviewHere} select={select} />;
  return <RaceReview key={run.key + '|' + (selected.seek ?? '')} initialSeek={selected.seek}
    bestCorners={overviewHere ? overviewHere.data ?? 'failed' : undefined} group={group} run={run} drive={drive} custom={custom} reference={reference}
    references={matching ? alternatives.filter(item => item.comparable) : undefined} ghost={ghost} setGhost={setGhost} ghostLabels={ghostLabels} best={best}
    state={state} fail={fail} openDrive={openDrive} select={select} revision={revision} renamed={() => setReload(value => value + 1)} />;
}

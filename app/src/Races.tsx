import { useEffect, useMemo, useState } from 'react';
import { Download, Flag, Pencil, Play, Pause } from 'lucide-react';
import { call, clock, date, delta, number, racePoints, valueAt, type Comparison, type MapImage, type Race, type Run, type State } from './model';
import { RouteMap } from './RouteMap';

export function Races({ custom, state, fail, openDrive }: { custom: MapImage | null; state: State | null;
  fail: (error: unknown) => void; openDrive: (id: string) => void }) {
  const [groups, setGroups] = useState<Race[]>([]);
  const [groupId, setGroupId] = useState('');
  const [runId, setRunId] = useState('');
  const [refId, setRefId] = useState('');
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [rename, setRename] = useState(false);
  const [name, setName] = useState('');
  const [finishedLoading, setFinishedLoading] = useState(false);
  const group = groups.find(item => item.id === groupId) ?? groups[0];
  const run = group?.runs.find(item => item.key === runId) ?? group?.runs[0];
  const timed = (item: Run) => item.verdict === 'Timed lap' || item.verdict === 'Finish detected';
  const fastest = (runs: Run[]) => runs.filter(timed).sort((a, b) => a.elapsed - b.elapsed)[0];
  const alternatives = group?.runs.filter(item => item.key !== run?.key) ?? [];
  const reference = alternatives.find(item => item.key === refId) ?? fastest(alternatives.filter(item => item.car === run?.car))
    ?? fastest(alternatives) ?? alternatives[0];
  const bests = new Map<number, Run>();
  for (const attempt of group?.runs ?? []) {
    const old = bests.get(attempt.car);
    if (timed(attempt) && (!old || old.elapsed > attempt.elapsed)) bests.set(attempt.car, attempt);
  }
  const points = useMemo(() => run ? racePoints(run) : [], [run]);
  const ghost = useMemo(() => reference ? racePoints(reference) : undefined, [reference]);
  const differences = useMemo(() => ghost?.length === points.length ? points.map((p, i) => p.elapsed_seconds - ghost[i].elapsed_seconds) : undefined, [points, ghost]);
  const markers = useMemo(() => comparison?.corners.map(corner => ({ index: corner.turn, label: String(corner.number) })), [comparison]);
  const end = Math.max(.01, points.at(-1)?.elapsed_seconds ?? 0, ghost?.at(-1)?.elapsed_seconds ?? 0);

  const reload = () => call<Race[]>('races').then(setGroups).catch(fail).finally(() => setFinishedLoading(true));
  useEffect(() => { void reload(); }, []);
  useEffect(() => {
    if (!run || !reference) return;
    let active = true;
    call<Comparison>('compare', run.key, reference.key).then(data => { if (active) setComparison(data); }).catch(fail);
    return () => { active = false; };
  }, [run, reference]);
  useEffect(() => {
    if (!playing) return;
    let frame: number;
    let last = performance.now(), elapsed = 0;
    const step = (now: number) => {
      if (now - last >= 45) {
        elapsed = (now - last) / 1000;
        last = now;
        const increment = elapsed;
        setTime(prev => Math.min(end, prev + increment));
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, end]);
  useEffect(() => { if (time >= end) setPlaying(false); }, [time, end]);
  const reset = () => { setTime(0); setPlaying(false); setComparison(null); };
  if (!group || !run) return <div className="card empty roomy"><Flag size={35} /><strong>{finishedLoading ? 'No race attempts yet' : 'Loading race history…'}</strong>
    {finishedLoading && <span>Play a race with Data Out on, or add a saved drive from its replay.</span>}</div>;

  return <div className="race-page">
    <div className="race-toolbar">
      <select aria-label="Race or route" value={group.id} onChange={e => { reset(); setGroupId(e.target.value); setRunId(''); setRefId(''); }}>
        {groups.map(item => <option key={item.id} value={item.id}>{item.name} · {item.runs.length}</option>)}
      </select>
      {rename ? <form onSubmit={event => {
        event.preventDefault();
        void call('raceName', run.key, name).then(() => { setRename(false); return reload(); }).catch(fail);
      }} className="inline-form"><input aria-label="Race name" value={name} onChange={e => setName(e.target.value)} maxLength={80} />
        <button className="primary">Save</button><button type="button" onClick={() => setRename(false)}>Cancel</button></form>
        : <button onClick={() => { setName(group.name); setRename(true); }}><Pencil size={15} /> Rename route</button>}
      <button disabled={!reference || !state?.ffmpeg || state.export?.state === 'running'}
        onClick={() => reference && window.vroom.exportRace(group.name, run.key, reference.key).catch(fail)}><Download size={15} /> Export ghost</button>
    </div>
    {state?.export && <p className="export-state">{state.export.state === 'running' ? 'Exporting ghost replay…'
      : state.export.state === 'done' ? 'Saved ' + state.export.name : state.export.message}</p>}
    <div className="race-grid">
      <section className="card race-map">
        <header className="panel-heading"><h3><Flag size={16} /> {group.name}</h3><span>{number(run.length / 1609.344, 2)} mi</span></header>
        <RouteMap key={group.id} points={points} other={ghost} differences={differences}
          markers={reference ? markers : undefined} time={time} seek={setTime} custom={custom} />
        <div className="transport race-controls">
          <button className="primary" onClick={() => { if (time >= end) setTime(0); setPlaying(!playing); }}>
            {playing ? <Pause size={16} /> : <Play size={16} />}{playing ? 'Pause' : 'Play ghost'}
          </button>
          <input type="range" aria-label="Ghost position" min={0} max={end} step={0.01} value={time}
            onChange={e => setTime(Number(e.target.value))} />
          <output>{clock(time, true)}</output>
        </div>
      </section>
      <section className="card list-panel timing">
        <h3>Timing tower</h3>
        <div className="timing-row"><i /><div><strong>{run.car_name || 'Car ' + run.car}</strong><span>Selected run · {run.verdict}</span></div>
          <b>{number(valueAt(points, time)?.speed_mph)} mph</b></div>
        <div className="timing-row ghost"><i /><div><strong>{reference?.car_name || (reference ? 'Car ' + reference.car : 'Reference run')}</strong>
          <span>{reference ? date(reference.date) : 'Record another attempt to compare'}</span></div><b>{number(ghost && valueAt(ghost, time)?.speed_mph)} mph</b></div>
        {!!alternatives.length && <select aria-label="Reference run" value={reference?.key ?? ''} onChange={e => { reset(); setRefId(e.target.value); }}>
          {alternatives.map(item => <option key={item.key} value={item.key}>{clock(item.elapsed, true)} · {item.car_name || 'Car ' + item.car} · {date(item.date)}</option>)}
        </select>}
        <button onClick={() => openDrive(run.session)}>Open full drive</button>
        <div className="mini-metrics"><span>Top speed <b>{number(run.peak)} mph</b></span>
          <span>Full throttle <b>{number(run.inputs[0] * 100)}%</b></span><span>Braking <b>{number(run.inputs[1] * 100)}%</b></span></div>
      </section>
    </div>
    <div className="race-grid">
      <section className="card list-panel">
        <h3>Attempts</h3>
        {group.runs.map(item => <button className={'list-row ' + (item.key === run.key ? 'selected' : '')} key={item.key}
          onClick={() => { reset(); setRunId(item.key); setRefId(''); }}>
          <b>{clock(item.elapsed, true)}</b><span>{item.car_name || 'Car ' + item.car}</span>
          <span>{bests.get(item.car)?.key === item.key ? 'Car best' : item.verdict}</span><time>{date(item.date)}</time>
        </button>)}
      </section>
      <section className="card list-panel">
        <h3>Sector & corner deltas</h3>
        {reference && comparison ? <>
          {comparison.sectors.map(([start, , change], i) => <button className="list-row" key={start} onClick={() => setTime(points[start]?.elapsed_seconds ?? 0)}>
            <b>Sector {i + 1}</b><strong className={change < 0 ? 'gain' : 'loss'}>{delta(change)}</strong></button>)}
          {comparison.corners.map(corner => <button className="list-row corner" key={corner.number} onClick={() => setTime(points[corner.turn]?.elapsed_seconds ?? 0)}>
            <b>Turn {corner.number}</b><span>Apex {number(corner.apex_mph)} / {number(corner.best_apex_mph)} mph</span>
            <strong className={corner.delta < 0 ? 'gain' : 'loss'}>{delta(corner.delta)}</strong></button>)}
        </> : <p className="muted">Two attempts are needed to calculate deltas.</p>}
      </section>
    </div>
  </div>;
}

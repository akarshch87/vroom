import { useCallback, useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Activity, CarFront, ChartNoAxesColumn, Clapperboard, Ellipsis, Flag, Gauge, LibraryBig, Radio, Search, Settings as SettingsIcon, Star, X } from 'lucide-react';
import { Replay } from './Replay';
import { Cockpit } from './Telemetry';
import { Races } from './Races';
import { Settings } from './Settings';
import { call, clock, date, delta, displayName, number, type Car, type Drive, type MapImage, type Race, type Run, type Sample, type Session, type State } from './model';
import './style.css';

type Page = 'Replay' | 'Live HUD' | 'Race log' | 'Garage' | 'Lifetime stats' | 'Settings';
const nav = [
  { name: 'Replay', icon: Clapperboard }, { name: 'Live HUD', icon: Gauge },
  { name: 'Race log', icon: Flag }, { name: 'Garage', icon: CarFront },
  { name: 'Lifetime stats', icon: ChartNoAxesColumn }, { name: 'Settings', icon: SettingsIcon }
] as const;

function Modal({ title, close, children }: { title: string; close: () => void; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog ref={ref} onCancel={close}>
    <div className="dialog-head"><h2>{title}</h2><button className="icon-button" aria-label="Close" onClick={close}><X size={20} /></button></div>
    {children}
  </dialog>;
}

function DriveSettings({ drive, close, update, fail, toRaces }: { drive: Drive; close: () => void;
  update: () => Promise<void>; fail: (error: unknown) => void; toRaces: () => void }) {
  const [name, setName] = useState(drive.name);
  const [note, setNote] = useState(drive.note);
  const [offset, setOffset] = useState(String(drive.clip?.offset ?? 0));
  const [busy, setBusy] = useState(false);
  return <Modal title="Drive details" close={close}>
    <form className="dialog-form" onSubmit={event => {
      event.preventDefault();
      setBusy(true);
      void (async () => {
        await call('memory', drive.session.id, { name, note });
        if (drive.clip && Number(offset) !== drive.clip.offset) await call('sync', drive.session.id, Number(offset));
        await update();
        close();
      })().catch(fail).finally(() => setBusy(false));
    }}>
      <label>Name<input value={name} maxLength={80} placeholder="Name this drive" onChange={e => setName(e.target.value)} /></label>
      <label>Notes<textarea value={note} maxLength={4000} rows={3} placeholder="What do you want to remember?" onChange={e => setNote(e.target.value)} /></label>
      {drive.clip && <label>Video starts at (drive seconds)<input type="number" required step=".01" value={offset} onChange={e => setOffset(e.target.value)} />
        {drive.clip.estimated && <small>Estimated from the saved recording.</small>}</label>}
      <div className="dialog-actions">
        <button type="button" disabled={busy || drive.points.length < 5} onClick={() => call('raceAdd', drive.session.id)
          .then(() => { close(); toRaces(); }).catch(fail)}><Flag size={16} /> Add to race log</button>
        <button className="primary" disabled={busy}>Save drive</button>
      </div>
    </form>
  </Modal>;
}

function Garage({ fail }: { fail: (error: unknown) => void }) {
  const [cars, setCars] = useState<Car[]>([]);
  const [editing, setEditing] = useState<Car | null>(null);
  const [name, setName] = useState('');
  const refresh = () => call<Car[]>('garage').then(setCars).catch(fail);
  useEffect(() => { void refresh(); }, []);
  return <><div className="garage-grid">
    {cars.map(car => <section className="card garage-card" key={car.car_ordinal}>
      <CarFront size={24} /><h2>{car.name}</h2>
      <div className="mini-metrics"><span>Drives <b>{car.drives}</b></span><span>Distance <b>{number(car.distance_miles, 1)} mi</b></span>
        <span>Top speed <b>{number(car.max_speed_mph)} mph</b></span></div>
      <button onClick={() => { setName(car.name); setEditing(car); }}>Edit car name</button>
    </section>)}
    {!cars.length && <section className="card empty roomy"><CarFront size={32} /><strong>No cars recorded yet</strong></section>}
  </div>
  {editing && <Modal title="Edit car name" close={() => setEditing(null)}>
    <form className="dialog-form" onSubmit={e => { e.preventDefault(); void call('carName', editing.car_ordinal, name)
      .then(() => { setEditing(null); return refresh(); }).catch(fail); }}>
      <label>Car name<input value={name} maxLength={150} onChange={e => setName(e.target.value)} /></label><button className="primary">Save name</button>
    </form>
  </Modal>}</>;
}

function Stats({ drives }: { drives: Session[] }) {
  const total = drives.reduce((sum, drive) => sum + drive.duration_seconds, 0);
  const miles = drives.reduce((sum, drive) => sum + drive.distance_miles, 0);
  const fastest = Math.max(0, ...drives.map(drive => drive.max_speed_mph));
  const cars = new Set(drives.flatMap(drive => drive.car_ordinal == null ? [] : [drive.car_ordinal])).size;
  return <div className="stat-grid">
    {[['Recorded drives', number(drives.length)], ['Distance', number(miles, 1) + ' mi'], ['Time driving', clock(total)],
      ['Top speed', number(fastest) + ' mph'], ['Cars driven', cars], ['Favorites', drives.filter(d => d.favorite).length]].map(([label, value]) =>
      <section className="card big-stat" key={label}><span>{label}</span><strong>{value}</strong></section>)}
  </div>;
}

function Live({ state, trail, fail }: { state: State | null; trail: Sample[]; fail: (error: unknown) => void }) {
  const reference = useRef<{ run?: Run; index: number; last: number }>({ index: 0, last: 0 });
  const [history, setHistory] = useState<Run[]>([]);
  const [pace, setPace] = useState<number | null>(null);
  const point = state?.latest;
  useEffect(() => { void call<Race[]>('races').then(groups => {
    setHistory(groups.flatMap(group => group.runs.filter(run => run.verdict === 'Timed lap')));
  }).catch(fail); }, [fail]);
  useEffect(() => {
    let match = reference.current;
    const lap = point?.current_lap_s ?? 0;
    if (!point || !lap) {
      reference.current = { index: 0, last: 0 };
      setPace(null);
      return;
    }
    const distance = (p: { x: number; z: number }) => Math.hypot(p.x - point.x, p.z - point.z);
    if (lap < 2.5 && (!match.run || lap < match.last)) {
      const run = history.filter(run => run.car === point.car_ordinal && distance(run.path[0]) < 65)
        .sort((a, b) => a.elapsed - b.elapsed)[0];
      match = reference.current = { run, index: 0, last: lap };
    }
    match.last = lap;
    const path = match.run?.path;
    if (!path) { setPace(null); return; }
    let closest = 45;
    let index = match.index;
    for (let i = Math.max(0, match.index - 4); i < Math.min(path.length, match.index + 10); i++) {
      const gap = distance(path[i]);
      if (gap < closest) { closest = gap; index = i; }
    }
    match.index = index;
    setPace(closest < 45 ? lap - (path[index].t - path[0].t) : null);
  }, [point, history]);
  return <div className="live-page">
    {!state?.receiving && <div className="notice"><Activity size={18} /> Waiting for data on 127.0.0.1:{state?.port ?? 5301}</div>}
    <Cockpit sample={point} trail={trail} />
    {state?.receiving && <section className="card pace-card">
      <div><h3>Best lap delta</h3><span className="muted">{reference.current.run?.car_name || 'Same car and route'}</span></div>
      <div className="pace-track">{pace !== null && <i style={{
        left: (pace < 0 ? 50 - Math.min(Math.abs(pace) * 12, 50) : 50) + '%',
        width: Math.min(Math.abs(pace) * 12, 50) + '%', background: pace < 0 ? 'var(--mint)' : '#fb7787'
      }} />}</div>
      <strong className={pace === null ? 'muted' : pace < 0 ? 'gain' : 'loss'}>{pace === null ? 'Waiting for a matching timed lap' : delta(pace)}</strong>
    </section>}
  </div>;
}

function App() {
  const [page, setPage] = useState<Page>('Replay');
  const [sessions, setSessions] = useState<Session[]>([]);
  const [selection, setSelection] = useState('');
  const [drive, setDrive] = useState<Drive | null>(null);
  const [state, setState] = useState<State | null>(null);
  const [custom, setCustom] = useState<MapImage | null>(null);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState(false);
  const [edit, setEdit] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [revision, setRevision] = useState(0);
  const [libraryLoaded, setLibraryLoaded] = useState(false);
  const [trail, setTrail] = useState<Sample[]>([]);
  const fail = useCallback((error: unknown) => {
    const message = error instanceof Error ? error.message : String(error);
    setError(message.replace(/^Error invoking remote method '[^']+': Error: /, ''));
  }, []);
  const reload = useCallback(async () => {
    const rows = await call<Session[]>('sessions');
    setSessions(rows);
    setSelection(current => rows.some(item => item.id === current) ? current : rows[0]?.id ?? '');
    setLibraryLoaded(true);
  }, []);
  useEffect(() => {
    void reload().catch(fail);
    void call<MapImage | null>('map').then(setCustom).catch(fail);
  }, [reload, fail]);
  useEffect(() => {
    let active = true;
    let done: ReturnType<typeof setTimeout>;
    let previous = '';
    let disconnected = false;
    async function poll() {
      try {
        const next = await call<State>('state');
        if (!active) return;
        setState(next);
        if (disconnected) {
          disconnected = false;
          setError('');
          await reload();
          void call<MapImage | null>('map').then(setCustom).catch(fail);
        }
        if (page === 'Live HUD') setTrail(items => next.latest ? [...items.slice(-20), next.latest] : []);
        const stamp = [next.session_id, next.capture, next.saving].join('/');
        if (previous && stamp !== previous) await reload();
        previous = stamp;
        if (active) done = setTimeout(poll, page === 'Live HUD' ? 110 : 800);
      } catch (error) {
        if (active) {
          disconnected = true;
          fail(error);
          done = setTimeout(poll, 2000);
        }
      }
    }
    void poll();
    return () => { active = false; clearTimeout(done); };
  }, [page, reload, fail]);
  const active = sessions.find(s => s.id === selection);
  const hasVideo = active?.video;
  useEffect(() => {
    if (!selection) { setDrive(null); return; }
    let active = true;
    call<Drive>('drive', selection).then(next => { if (active) setDrive(next); }).catch(error => { if (active) fail(error); });
    return () => { active = false; };
  }, [selection, revision, hasVideo, fail]);

  const shown = drive?.session.id === selection ? drive : null;
  const filtered = sessions.filter(s => (!filter || s.favorite) &&
    (displayName(s) + ' ' + (s.car || '') + ' ' + date(s.started_at)).toLowerCase().includes(search.toLowerCase()));
  const connection = state?.receiver_error ? 'Port unavailable' : state?.receiving ? 'Forza connected' : 'Waiting for Forza';
  const selectDrive = (id: string) => { setSelection(id); setPage('Replay'); };
  const command = async (method: string) => {
    setBusy(true);
    try {
      const id = await call<string | null>(method);
      setState(await call<State>('state'));
      await reload();
      if (id && method === 'record') selectDrive(id);
    } catch (error) { fail(error); }
    finally { setBusy(false); }
  };
  const note = error || state?.notice;
  return <>
    <div className="titlebar"><strong className="wordmark"><span>v</span>vroom</strong>
      <div className={'status ' + (state?.receiving ? 'online' : state?.receiver_error ? 'offline' : '')}>
        <i />{connection}</div>
      {state?.recording && <span className="record-badge"><i /> Recording drive</span>}
    </div>
    <div className="layout">
      <aside className="sidebar">
        <nav aria-label="Vroom screens">{nav.map(({ name, icon: Icon }) => <button key={name} className={page === name ? 'nav-active' : ''}
          aria-current={page === name ? 'page' : undefined} onClick={() => setPage(name)}><Icon size={18} strokeWidth={1.9} />{name}</button>)}</nav>
        <div className="library-head"><h2><LibraryBig size={17} /> Drives</h2><button className={'icon-button ' + (filter ? 'active' : '')} type="button"
          aria-label="Show favorites only" aria-pressed={filter} title="Favorites" onClick={() => setFilter(!filter)}><Star size={16} fill={filter ? 'currentColor' : 'none'} /></button></div>
        <label className="drive-search"><Search size={15} /><input aria-label="Search drives" placeholder="Search drives" value={search} onChange={e => setSearch(e.target.value)} /></label>
        <div className="drive-list" aria-label="Saved drives">
          {filtered.map(s => <button key={s.id} className={'drive-item ' + (selection === s.id && page === 'Replay' ? 'selected' : '')} onClick={() => selectDrive(s.id)}>
            <div className="drive-icon">{s.video ? <Clapperboard size={16} /> : <CarFront size={16} />}</div>
            <span><b>{displayName(s)}</b><small>{date(s.started_at)} · {clock(s.duration_seconds)}</small></span>
            {s.favorite && <Star size={12} className="drive-star" fill="currentColor" />}
          </button>)}
          {!filtered.length && <p className="muted">{!libraryLoaded ? 'Loading drives…' : filter ? 'No favorite drives' : search ? 'No matching drives' : 'No saved drives'}</p>}
        </div>
        <div className="sidebar-footer"><Radio size={15} /> Data Out <code>{state?.port || 5301}</code></div>
      </aside>
      <main className="workspace">
        <header className="page-header">
          <div className="page-title"><div className="breadcrumb">{page === 'Replay' && active ? 'Replay / ' + (active.video ? 'Gameplay & telemetry' : 'Route & telemetry') : 'vroom'}</div>
            <h1>{page === 'Replay' && active ? displayName(active) : page}</h1>
            {page === 'Replay' && active && <p>{[date(active.started_at), active.car && active.name ? active.car : '', clock(active.duration_seconds)].filter(Boolean).join('  ·  ')}</p>}
          </div>
          <div className="page-actions">
            <button disabled={busy || !state?.ffmpeg || state.saving} onClick={() => command('video')}><span className={'rec-dot ' + (state?.capture ? 'on' : '')} />
              {state?.saving ? 'Saving video…' : state?.capture ? 'Stop video' : 'Record video'}</button>
            <button className="primary" disabled={busy || !state || !!state.receiver_error} onClick={() => command('record')}>
              {state?.recording ? <><i className="stop-square" />Stop drive</> : <><Flag size={16} />Start drive</>}</button>
          </div>
        </header>
        {note && <div role="status" className="notice"><span>{note}</span>{error && <button className="icon-button" aria-label="Dismiss" onClick={() => setError('')}><X size={17} /></button>}</div>}
        {page === 'Replay' && (shown ? <>
          <div className="drive-tools">
            <button onClick={() => { void call('memory', selection, { favorite: !shown.favorite }).then(() => {
              setDrive(current => current?.session.id === selection ? { ...current, favorite: !shown.favorite } : current);
              return reload();
            }).catch(fail); }} aria-pressed={shown.favorite}><Star size={16} fill={shown.favorite ? 'currentColor' : 'none'} />{shown.favorite ? 'Favorited' : 'Favorite'}</button>
            <button onClick={() => setEdit(true)}><Ellipsis size={17} /> Drive details</button>
          </div>
          <Replay key={selection + ':' + revision} drive={shown} custom={custom} />
        </> : <section className="card empty roomy empty-replay">
          <div className="empty-emblem"><Clapperboard size={40} strokeWidth={1.35} /></div>
          <strong>{!libraryLoaded || selection ? 'Loading replay…' : 'Your drives appear here'}</strong>
          {libraryLoaded && !selection && <span>Start a drive in Forza with Data Out enabled.</span>}
          {state?.receiving && <button onClick={() => setPage('Live HUD')}>Open live HUD</button>}
        </section>)}
        {page === 'Live HUD' && <Live state={state} trail={trail} fail={fail} />}
        {page === 'Race log' && <Races state={state} fail={fail} custom={custom} openDrive={selectDrive} />}
        {page === 'Garage' && <Garage fail={fail} />}
        {page === 'Lifetime stats' && <Stats drives={sessions} />}
        {page === 'Settings' && <Settings fail={fail} custom={custom} setCustom={setCustom} state={state} />}
      </main>
    </div>
    {edit && shown && <DriveSettings drive={shown} close={() => setEdit(false)} fail={fail} toRaces={() => setPage('Race log')}
      update={async () => { await reload(); setRevision(prev => prev + 1); }} />}
  </>;
}

createRoot(document.getElementById('root')!).render(<App />);

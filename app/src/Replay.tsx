import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react';
import { Activity, ChevronDown, Flag, MapPin, Music2, Pause, Play, RotateCcw, SkipForward } from 'lucide-react';
import { clock, drivingSegmentStarts, number, indexAt, replayWindow, type Drive, type MapImage, type ReplayWindow, type Sample } from './model';
import { Cockpit, gear, interpolatedHudSample, recordedValueAt, RecordingHud, WheelDetails } from './Telemetry';
import { Trace } from './TelemetryTrace';
import { Recording } from './Recording';
import { RouteMap } from './RouteMap';
import { LayoutMenu, panelKeys, readLayout, type Layout, type Panel } from './ReplayLayout';
import './replay.css';

export type ReplayMoment = { time: number; label: string; detail?: string };

type Props = {
  drive: Drive;
  custom: MapImage | null;
  range?: { start: number; end: number };
  startAt?: number;
  moments?: ReplayMoment[];
  actions?: ReactNode;
  /** Race review: only the stage, transport and traces; the page around it shows the rest. */
  compact?: boolean;
  /** Only the video and the transport: the race analysis draws its own map and traces. */
  stageOnly?: boolean;
  /** Reports the telemetry sample at the playhead, about ten times a second. */
  onSample?: (sample: Sample | undefined) => void;
  onPositionChange?: (time: number) => void;
  seekRequest?: { time: number };
  route?: ReactNode | ((time: number, seek: (time: number) => void) => ReactNode);
  hideRoute?: boolean;
};

const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(value, high));
const REPLAY_PAINT_INTERVAL = 1000 / 60;

function setMediaTime(media: HTMLVideoElement | null, relative: number) {
  if (media && Number.isFinite(media.duration)) {
    const target = clamp(relative, 0, media.duration);
    if (Math.abs(media.currentTime - target) > .002) media.currentTime = target;
  }
}

export function Replay({ drive, custom, range, startAt, moments, actions, onPositionChange, seekRequest, route, hideRoute, compact: compactProp, stageOnly, onSample }: Props) {
  const compact = compactProp || stageOnly;
  const video = useRef<HTMLVideoElement>(null);
  const offset = drive.clip?.offset ?? 0;
  const start = Math.max(0, range?.start ?? 0);
  const dataEnd = Math.max(start + .01, offset, drive.session.duration_seconds, drive.points.at(-1)?.elapsed_seconds ?? 0,
    drive.telemetry.at(-1)?.elapsed_seconds ?? 0);
  const [length, setLength] = useState(0);
  const end = Math.max(start + .01, range?.end ?? Math.max(dataEnd, offset + length));
  // Without a video, open where telemetry begins rather than on an empty stretch before it.
  const firstRecorded = drive.clip ? 0 : Math.min(drive.points[0]?.elapsed_seconds ?? 0, drive.telemetry[0]?.elapsed_seconds ?? Infinity);
  const initial = clamp(startAt ?? (range ? start : Math.max(0, offset, firstRecorded)), start, end);
  const position = useRef(initial);
  const mediaStarted = useRef(false);
  const previousRequest = useRef<Props['seekRequest']>(undefined);
  const [time, setTime] = useState(initial);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [fault, setFault] = useState(false);
  const [details, setDetails] = useState(false);
  const [jump, setJump] = useState(0);
  const [precision, setPrecision] = useState<ReplayWindow>();
  const windowAnchor = Math.floor(time / 25) * 25;
  const layoutKey = range ? 'vroom.race-layout' : 'vroom.replay-layout';
  const [layout, setLayout] = useState(() => readLayout(layoutKey));
  function place(panel: Panel, placement: Layout[Panel]) {
    const next = { ...layout, [panel]: placement };
    setLayout(next);
    try { localStorage.setItem(layoutKey, JSON.stringify(next)); } catch { /* Keep the current layout. */ }
  }
  const synced = Boolean(drive.clip && !fault && length > 0);
  const visibleVideo = synced && time >= offset && time <= offset + length;

  useEffect(() => {
    if (!drive.detail_windowed) return;
    let active = true;
    void replayWindow(drive.session.id, Math.max(0, windowAnchor - 35), windowAnchor + 60).then(result => {
      if (active) setPrecision(result);
    }).catch(() => { /* Playback can continue from the overview while the worker reconnects. */ });
    return () => { active = false; };
  }, [drive.session.id, drive.detail_windowed, windowAnchor]);

  const seek = useCallback((seconds: number, reveal = true) => {
    if (!Number.isFinite(seconds)) return;
    const next = clamp(seconds, start, end);
    position.current = next;
    setTime(next);
    const media = video.current;
    if (media && (next < offset || next >= offset + media.duration)) media.pause();
    setMediaTime(media, next - offset);
    mediaStarted.current = false;
    if (reveal) setJump(previous => previous + 1);
  }, [start, end, offset]);

  const toggle = useCallback(() => {
    const media = video.current;
    if (playing && mediaStarted.current && media && !media.seeking && !media.ended) {
      const next = clamp(offset + media.currentTime, start, end);
      media.pause();
      position.current = next;
      setTime(next);
    }
    if (!playing && position.current >= end - .01) seek(start);
    setPlaying(!playing);
  }, [playing, start, end, offset, seek]);

  useEffect(() => {
    if (!seekRequest || previousRequest.current === seekRequest) return;
    previousRequest.current = seekRequest;
    seek(seekRequest.time);
  }, [seekRequest, seek]);

  useEffect(() => { onPositionChange?.(time); }, [onPositionChange, time]);

  useEffect(() => {
    const media = video.current;
    if (media) media.playbackRate = speed;
    if (!playing) {
      media?.pause();
      mediaStarted.current = false;
      return;
    }
    let frame = 0, last = performance.now(), render = 0;
    const step = (now: number) => {
      const elapsed = Math.min(.25, (now - last) / 1000) * speed;
      last = now;
      const current = position.current;
      const clipEnd = offset + length;
      const inRecording = synced && media && current >= offset && current < clipEnd;
      if (inRecording) {
        if (mediaStarted.current && media.ended) {
          position.current = Math.min(end, clipEnd);
        } else {
          if (!mediaStarted.current) {
            mediaStarted.current = true;
            const target = current - offset;
            if (Math.abs(media.currentTime - target) > .04) setMediaTime(media, target);
            void media.play().catch(error => { if (error.name !== 'AbortError') setFault(true); });
          }
          if (!media.seeking && media.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA) {
            position.current = clamp(offset + media.currentTime, start, end);
          }
        }
      } else {
        if (mediaStarted.current) { media?.pause(); mediaStarted.current = false; }
        let next = current + elapsed;
        if (synced && current < offset && next >= offset) next = offset;
        position.current = Math.min(end, next);
      }
      if (now - render >= REPLAY_PAINT_INTERVAL || position.current >= end) {
        setTime(position.current);
        render = now - (now - render) % REPLAY_PAINT_INTERVAL;
      }
      if (position.current >= end) {
        media?.pause();
        if (inRecording) setMediaTime(media, end - offset);
        setPlaying(false);
      } else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [playing, offset, speed, start, end, length, synced]);

  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if (event.defaultPrevented || event.repeat && event.code === 'Space' || event.ctrlKey || event.metaKey || event.altKey
        || (event.target instanceof HTMLElement && event.target.closest('button, input, select, textarea, [contenteditable], [role="slider"]'))) return;
      if (event.code === 'Space') { event.preventDefault(); toggle(); }
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault();
        seek(position.current + (event.key === 'ArrowRight' ? 5 : -5));
      }
    }
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, [toggle, seek]);

  const cues = useMemo(() => {
    const entries: ReplayMoment[] = [...(range ? [] : drive.moments ?? []), ...(moments ?? [])];
    if (!range) {
      if (drive.clip) entries.push({ time: Math.max(start, offset), label: 'Recording starts' });
      let fastest = drive.points[0];
      for (const point of drive.points) {
        if (point.speed_mph > fastest.speed_mph) fastest = point;
      }
      if (fastest?.speed_mph > 0) {
        entries.push({ time: fastest.elapsed_seconds, label: 'Top speed', detail: number(fastest.speed_mph) + ' mph' });
      }
    }
    for (const lap of drive.laps) {
      entries.push({ time: lap.start, label: 'Lap ' + (lap.lap + 1), detail: number(lap.max_speed_mph) + ' mph' });
    }
    return entries.filter((cue, index) => Number.isFinite(cue.time) && cue.time >= start && cue.time <= end &&
      entries.findIndex(entry => entry.time === cue.time && entry.label === cue.label) === index)
      .sort((a, b) => a.time - b.time);
  }, [drive, start, end, moments, offset, range != null]);
  const cueGroups = useMemo(() => {
    const groups: ReplayMoment[][] = [];
    for (const cue of cues) {
      const previous = groups.at(-1);
      if (previous && cue.time - previous[0].time < (end - start) * .025) previous.push(cue);
      else groups.push([cue]);
    }
    return groups;
  }, [cues, start, end]);
  const songs = useMemo(() => drive.music.filter(song => song.title && song.elapsed_seconds >= start && song.elapsed_seconds <= end),
    [drive.music, start, end]);
  const detailed = precision && time >= precision.start && time <= precision.end ? precision : undefined;
  const cursorPoints = detailed?.points.length ? detailed.points : drive.points;
  const telemetry = detailed?.telemetry.length ? detailed.telemetry : drive.telemetry;
  const current = recordedValueAt(cursorPoints, time);
  const sample = recordedValueAt(telemetry, time);
  const recentIndex = indexAt(telemetry, time);
  const song = drive.music[indexAt(drive.music, time)];
  const showVideo = Boolean(drive.clip);
  const drivingStarts = useMemo(() => {
    const rows = drive.points.length ? drive.points : drive.telemetry;
    const firstVisible = Math.max(start, drive.clip ? offset : start);
    const lastVisible = Math.min(end, drive.clip && length > 0 ? offset + length : end);
    return !rows.length && drive.clip && firstVisible <= lastVisible ? [firstVisible] : drivingSegmentStarts(rows, firstVisible, lastVisible);
  }, [drive.points, drive.telemetry, drive.clip, offset, start, end, length]);
  const nextGameplay = drivingStarts.find(seconds => seconds > time + .04);
  const routePoints = useMemo(() => range ? drive.points.filter(p => p.elapsed_seconds >= start && p.elapsed_seconds <= end)
    : drive.points, [drive.points, start, end, range != null]);
  const map = typeof route === 'function' ? route(time, seek) : route ?? (hideRoute ? null : <section className="card stage-card">
    <header className="panel-heading"><h3><MapPin size={16} /> {range ? 'Race route' : 'Route map'}</h3>{!range && <span>{number(drive.session.distance_miles, 1)} mi</span>}</header>
    <RouteMap points={routePoints} cursorPoints={detailed?.points.length ? cursorPoints : undefined} time={time} seek={seek} custom={custom} />
  </section>);
  const transport = (fullscreen = false) => <section className={fullscreen ? 'transport' : 'card transport'} aria-label="Replay playback">
    <button className="primary play" aria-label={playing ? 'Pause replay' : 'Play replay'} onClick={toggle}
      disabled={!drive.points.length && !drive.telemetry.length && !drive.clip} title={!drive.points.length && !drive.telemetry.length && !drive.clip ? 'Nothing was recorded in this drive' : undefined}>
      {playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
      <span>{playing ? 'Pause' : 'Play replay'}</span>
    </button>
    <button aria-label="Restart replay" title="Restart replay" className="icon-button restart" onClick={() => seek(start)}><RotateCcw size={16} /></button>
    <button aria-label="Next gameplay" title="Jump to the next driving segment" className="icon-button" disabled={nextGameplay == null}
      onClick={() => { if (nextGameplay != null) seek(nextGameplay); }}><SkipForward size={17} /></button>
    <div className="timeline">
      <input type="range" aria-label="Replay position" min={start} max={end} step="any" value={time}
        aria-valuetext={clock(time - start, true)}
        style={{ '--progress': ((time - start) / (end - start) * 100) + '%' } as CSSProperties}
        onChange={event => seek(Number(event.target.value))} />
      <div className="song-markers" aria-hidden="true">{songs.map((entry, i) =>
        <i key={i} title={'Song: ' + entry.title + (entry.artist ? ' · ' + entry.artist : '')}
          style={{ left: ((entry.elapsed_seconds - start) / (end - start) * 100) + '%' }} />)}</div>
      <div className="song-markers moment-markers">{cueGroups.map((group, i) => {
        const cue = group[0];
        const left = (cue.time - start) / (end - start) * 100;
        if (group.length === 1) return <button key={i} type="button" className="moment-pin"
          title={cue.label + ' · ' + clock(cue.time - start)} aria-label={'Seek to ' + cue.label + ' at ' + clock(cue.time - start)}
          style={{ left: left + '%' }} onClick={() => seek(cue.time)} />;
        return <details key={i} className={'moment-group' + (left > 55 ? ' align-right' : '')} style={{ left: left + '%' }}>
          <summary className="moment-pin" title={group.map(item => item.label).join(', ')}
            aria-label={`${group.length} moments near ${clock(cue.time - start)}`}>
            {group.length}
          </summary>
          <div className="moment-options">{group.map((item, index) => <button type="button" key={index}
            onClick={event => {
              const menu = event.currentTarget.closest('details');
              if (menu) { menu.open = false; menu.querySelector('summary')?.focus(); }
              seek(item.time);
            }}><span>{item.label}</span><time>{clock(item.time - start, true)}</time></button>)}</div>
        </details>;
      })}</div>
    </div>
    {(cues.length > 0 || songs.length > 0) && <details className="timeline-key">
      <summary aria-label="What the timeline marks mean">Key</summary>
      <dl>
        {cues.length > 0 && <div><dt><i className="key-diamond" /></dt><dd>A moment: race start or end, a new lap, top speed, recording start. Click to jump there.</dd></div>}
        {cueGroups.some(group => group.length > 1) && <div><dt><i className="key-count">3</i></dt><dd>Several moments close together. The number is how many; click to pick one.</dd></div>}
        {songs.length > 0 && <div><dt><i className="key-tick" /></dt><dd>A new song started on the radio. Hover for the title.</dd></div>}
      </dl>
    </details>}
    <output>{clock(time - start)} <span>/ {clock(end - start)}</span></output>
    <select aria-label="Playback speed" value={speed} onChange={event => setSpeed(Number(event.target.value))}>
      {[0.25, 0.5, 1, 1.5, 2].map(value => <option key={value} value={value}>{value}x</option>)}
    </select>
  </section>;

  const hudSample = interpolatedHudSample(telemetry, time);
  const tick = Math.round(time * 10);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { onSample?.(hudSample ?? sample); }, [tick, onSample]);
  const hud = <RecordingHud point={current} sample={hudSample} />;
  const momentsPanel = cues.length > 0 ? <section className="card soundtrack">
    <div className="panel-heading"><h3><Flag size={16} /> Drive moments</h3><span>{cues.length}</span></div>
    <div className="songs drive-moments" tabIndex={0} aria-label="Drive moments">
      {cues.map((cue, i) => <button key={i} className={Math.abs(cue.time - time) < .25 ? 'current-song' : ''}
        onClick={() => seek(cue.time)}><Flag size={14} /><span><b>{cue.label}</b>{cue.detail && <small>{cue.detail}</small>}</span>
        <time>{clock(cue.time - start, true)}</time></button>)}
    </div>
  </section> : null;
  const contents = { hud: <div className="hud-panel">{hud}</div>, route: stageOnly ? null : map, moments: momentsPanel,
    trace: stageOnly ? null : <Trace drive={drive} detail={detailed} time={time} start={start} end={end} seek={seconds => seek(seconds, false)} jump={jump} /> };
  const available = (panel: Panel) => Boolean(contents[panel]);
  const placement = (panel: Panel) => !showVideo && layout[panel] === 'overlay' ? 'main' : layout[panel];
  const pinned = panelKeys.filter(panel => available(panel) && placement(panel) === 'right');
  const overlays = panelKeys.filter(panel => available(panel) && placement(panel) === 'overlay')
    .map(panel => ({ panel, content: contents[panel] }));
  const menu = <LayoutMenu layout={layout} set={place} available={available} video={showVideo} />;
  const inlineMap = !stageOnly && placement('route') === 'main' && map;
  const inlineMoments = !compact && placement('moments') === 'main' && momentsPanel;
  return <>
    {(actions || !stageOnly) && <div className="drive-tools">{actions}{!stageOnly && menu}</div>}
    <div className={'replay-layout' + (pinned.length ? ' has-pins' : '')}>
    <div className="replay">
    {(showVideo || inlineMap) && <div className={'stage' + (!showVideo || !inlineMap ? ' map-only' : '')}>
      {showVideo && <Recording video={video} source={'vroom-media://clip/' + drive.session.id + '.mp4'}
        visible={visibleVideo} fault={fault} ready={length > 0} offset={offset} overlays={overlays} layoutMenu={menu} headerMenu={stageOnly}
        onReady={media => {
          if (!Number.isFinite(media.duration) || media.duration <= 0) { setFault(true); return; }
          setLength(media.duration);
          setMediaTime(media, position.current - offset);
        }} onFault={() => setFault(true)} transport={transport(true)} />}
      {inlineMap}
    </div>}
    {transport()}
    {placement('trace') === 'main' && contents.trace}
    {!compact && placement('hud') === 'main' && contents.hud}
    {!compact && <section className="card session-telemetry">
      <div className="panel-heading"><h3><Activity size={16} /> Cockpit</h3>
        <button className={'subtle ' + (details ? 'active' : '')} aria-expanded={details} onClick={() => setDetails(!details)}>
          {details ? 'Hide details' : 'Open cockpit'} <ChevronDown size={15} className={details ? 'flipped' : ''} /></button></div>
      <div className="readouts">
        <div><span>Speed</span><strong>{number(current?.speed_mph ?? (sample?.speed_mps == null ? undefined : sample.speed_mps * 2.236936))} <small>mph</small></strong></div>
        <div><span>Gear</span><strong>{gear(sample?.gear ?? current?.gear)}</strong></div>
        <div><span>Engine</span><strong>{number(sample?.rpm)} <small>rpm</small></strong></div>
        {!range && <div><span>Top speed</span><strong>{number(drive.session.max_speed_mph)} <small>mph</small></strong></div>}
        {!range && <div><span>Peak power</span><strong>{number(drive.summary.peak_hp)} <small>hp</small></strong></div>}
      </div>
    </section>}
    {!compact && details && <div className="replay-cockpit">
      <Cockpit point={current} sample={sample} trail={sample ? telemetry.slice(Math.max(0, recentIndex - 18), recentIndex)
        .filter(entry => time - entry.elapsed_seconds <= 2) : []} />
      <WheelDetails current={hudSample ?? sample} />
    </div>}
    {(inlineMoments || songs.length > 0 || !range) && <div className={'replay-bottom' + (!inlineMoments || range && !songs.length ? ' replay-bottom-single' : '')}>
      {inlineMoments}
      {(songs.length > 0 || !range) && <section className="card soundtrack">
        <div className="panel-heading"><h3><Music2 size={16} /> Soundtrack</h3><span>{songs.length}</span></div>
        <div className="songs" tabIndex={0} aria-label="Soundtrack songs">
          {songs.length ? songs.map((entry, i) => <button key={i} className={song === entry ? 'current-song' : ''}
            onClick={() => seek(entry.elapsed_seconds)} title={entry.artist ? entry.title + ' – ' + entry.artist : entry.title}>
            <Music2 size={14} /><span><b>{entry.title}</b><small>{entry.artist || entry.state}</small></span>
            <time>{clock(entry.elapsed_seconds - start)}</time>
          </button>) : <div className="empty small">No songs logged on this drive.</div>}
        </div>
      </section>}
    </div>}
    </div>
    {pinned.length > 0 && <aside className="replay-pins" aria-label="Pinned replay panels">
      {pinned.map(panel => <div key={panel}>{contents[panel]}</div>)}
    </aside>}
    </div>
  </>;
}

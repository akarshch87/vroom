import { useEffect, useRef, useState } from 'react';
import { Activity, ChevronUp, Clapperboard, Film, Flag, MapPin, Music2, Pause, Play, RotateCcw, Volume2, VolumeX } from 'lucide-react';
import { clock, number, indexAt, valueAt, type Drive, type MapImage } from './model';
import { Cockpit, Trace, gear } from './Telemetry';
import { RouteMap } from './RouteMap';

export function Replay({ drive, custom }: { drive: Drive; custom: MapImage | null }) {
  const video = useRef<HTMLVideoElement>(null);
  const initial = Math.max(0, drive.clip?.offset ?? 0);
  const position = useRef(initial);
  const mediaStarted = useRef(false);
  const [time, setTime] = useState(initial);
  const [length, setLength] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [muted, setMuted] = useState(false);
  const [fault, setFault] = useState(false);
  const [telemetry, setTelemetry] = useState(false);
  const [hud, setHud] = useState(true);
  const offset = drive.clip?.offset ?? 0;
  const full = Math.max(drive.session.duration_seconds, offset + length, 0.01);
  const synced = drive.clip && !fault;
  const visibleVideo = synced && time >= offset && (!length || time < offset + length);

  const seek = (seconds: number) => {
    const next = Math.max(0, Math.min(seconds, full));
    position.current = next;
    setTime(next);
    const media = video.current;
    if (media && Number.isFinite(media.duration)) media.currentTime = Math.max(0, Math.min(next - offset, media.duration));
    mediaStarted.current = false;
  };
  const toggle = () => {
    if (!playing && position.current >= full - 0.03) seek(0);
    setPlaying(!playing);
  };

  useEffect(() => {
    const media = video.current;
    if (media) media.playbackRate = speed;
    if (!playing) { media?.pause(); mediaStarted.current = false; return; }
    let frame = 0, last = performance.now(), render = 0;
    const step = (now: number) => {
      const elapsed = Math.min(.2, (now - last) / 1000) * speed;
      last = now;
      const current = position.current;
      const inClip = synced && media && Number.isFinite(media.duration) && current >= offset && current < offset + media.duration - .04;
      if (inClip) {
        if (!mediaStarted.current) {
          mediaStarted.current = true;
          if (Math.abs(media.currentTime - (current - offset)) > .06) media.currentTime = current - offset;
          void media.play().catch(error => { if (error.name !== 'AbortError') setFault(true); });
        }
        if (!media.seeking && !media.ended) position.current = Math.min(full, offset + media.currentTime);
        if (media.ended) position.current = Math.min(full, offset + media.duration);
      } else {
        if (mediaStarted.current) { media?.pause(); mediaStarted.current = false; }
        position.current = Math.min(full, current + elapsed);
      }
      if (now - render > 75 || position.current >= full) { setTime(position.current); render = now; }
      if (position.current >= full) setPlaying(false);
      else frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => { cancelAnimationFrame(frame); };
  }, [playing, offset, speed, full, synced]);

  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey || (event.target instanceof HTMLElement &&
          event.target.closest('button, input, select, textarea, [contenteditable]'))) return;
      if (event.code === 'Space') { event.preventDefault(); toggle(); }
      if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
        event.preventDefault(); seek(position.current + (event.key === 'ArrowRight' ? 5 : -5));
      }
    }
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  });

  const current = valueAt(drive.points, time);
  const sample = valueAt(drive.telemetry, time);
  const recentIndex = indexAt(drive.telemetry, time);
  const songIndex = indexAt(drive.music, time);
  const showVideo = !!drive.clip;
  return <div className="replay">
    <div className={'stage ' + (!showVideo ? 'map-only' : '')}>
      {showVideo && <section className="card stage-card">
        <header className="panel-heading"><h3><Film size={16} /> Gameplay</h3>
          <div className="chips"><button aria-pressed={hud} className={hud ? 'active' : ''} onClick={() => setHud(!hud)}>HUD</button></div>
        </header>
        <div className="video-shell">
          <video ref={video} src={'vroom-media://clip/' + drive.session.id + '.mp4'}
            muted={muted} preload="auto" playsInline onLoadedMetadata={event => {
              const media = event.currentTarget;
              setLength(media.duration);
              media.currentTime = Math.max(0, Math.min(position.current - offset, media.duration));
            }}
            onError={() => setFault(true)} style={{ visibility: visibleVideo ? 'visible' : 'hidden' }} />
          {!visibleVideo && <div className="empty"><Clapperboard size={33} /><strong>{fault ? 'Video could not load' : 'Outside the recorded clip'}</strong>
            {!fault && <span>Gameplay starts at {clock(offset)}</span>}</div>}
          {visibleVideo && hud && current && <div className="video-hud"><div><strong>{number(current.speed_mph)}</strong><span>MPH</span></div>
            <div><strong>{gear(current.gear)}</strong><span>GEAR</span></div>
            <div><strong>{number(sample?.rpm)}</strong><span>RPM</span></div></div>}
          <button aria-label={muted ? 'Unmute' : 'Mute'} className="volume icon-button" onClick={() => setMuted(!muted)}>
            {muted ? <VolumeX size={17} /> : <Volume2 size={17} />}</button>
        </div>
      </section>}
      <section className="card stage-card">
        <header className="panel-heading"><h3><MapPin size={16} /> Route map</h3><span>{number(drive.session.distance_miles, 1)} mi</span></header>
        <RouteMap points={drive.points} time={time} seek={seek} custom={custom} />
      </section>
    </div>
    <section className="card transport">
      <button className="primary play" aria-label={playing ? 'Pause replay' : 'Play replay'} onClick={toggle}>
        {playing ? <Pause size={17} fill="currentColor" /> : <Play size={17} fill="currentColor" />}
        <span>{playing ? 'Pause' : 'Play replay'}</span>
      </button>
      <button aria-label="Restart replay" className="icon-button restart" onClick={() => seek(0)}><RotateCcw size={16} /></button>
      <div className="timeline">
        <input type="range" aria-label="Replay position" min={0} max={full} step={0.01} value={time}
          style={{ '--progress': (time / full * 100) + '%' } as React.CSSProperties}
          onChange={event => seek(Number(event.target.value))} />
        <div className="song-markers" aria-hidden="true">{drive.music.filter(s => s.title).map((s, i) =>
          <i key={i} style={{ left: Math.min(100, s.elapsed_seconds / full * 100) + '%' }} />)}</div>
      </div>
      <output>{clock(time)} <span>/ {clock(full)}</span></output>
      <select aria-label="Playback speed" value={speed} onChange={event => setSpeed(Number(event.target.value))}>
        {[0.25, 0.5, 1, 1.5, 2].map(value => <option key={value} value={value}>{value}×</option>)}
      </select>
    </section>
    <div className="replay-bottom">
      <section className="card session-telemetry">
        <div className="panel-heading"><h3><Activity size={16} /> Telemetry</h3>
          <button className={'subtle ' + (telemetry ? 'active' : '')} aria-expanded={telemetry} onClick={() => setTelemetry(!telemetry)}>
            {telemetry ? 'Hide details' : 'Open cockpit'} <ChevronUp size={15} className={telemetry ? 'flipped' : ''} /></button></div>
        <div className="readouts">
          <div><span>Speed</span><strong>{number(current?.speed_mph)} <small>mph</small></strong></div>
          <div><span>Gear</span><strong>{gear(current?.gear)}</strong></div>
          <div><span>Engine</span><strong>{number(sample?.rpm)} <small>rpm</small></strong></div>
          <div><span>Top speed</span><strong>{number(drive.session.max_speed_mph)} <small>mph</small></strong></div>
          <div><span>Peak power</span><strong>{number(drive.summary.peak_hp)} <small>hp</small></strong></div>
        </div>
      </section>
      <section className="card soundtrack">
        <div className="panel-heading"><h3><Music2 size={16} /> Soundtrack</h3><span>{drive.music.filter(s => s.title).length}</span></div>
        <div className="songs" tabIndex={0} aria-label="Soundtrack songs">
          {drive.music.some(s => s.title) ? drive.music.map((song, i) => song.title && <button key={i}
            className={songIndex === i ? 'current-song' : ''} onClick={() => seek(song.elapsed_seconds)}
            title={song.title + ' · ' + song.artist}>
            <Music2 size={14} /><span><b>{song.title}</b><small>{song.artist || song.state}</small></span><time>{clock(song.elapsed_seconds)}</time>
          </button>) : <div className="empty small">No songs logged on this drive.</div>}
        </div>
      </section>
    </div>
    {telemetry && <>
      <Cockpit point={current} sample={sample} trail={drive.telemetry.slice(Math.max(0, recentIndex - 18), Math.max(0, recentIndex))} />
      <Trace drive={drive} time={time} end={full} seek={seek} />
      {!!drive.laps.length && <section className="card list-panel"><h3><Flag size={17} /> Lap markers</h3>
        {drive.laps.map(lap => <button className="list-row" key={lap.lap} onClick={() => seek(lap.start)}>
          <b>Lap {lap.lap + 1}</b><span>{number(lap.max_speed_mph)} mph</span><time>{clock(lap.start)}</time>
        </button>)}</section>}
    </>}
  </div>;
}

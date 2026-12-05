import { useId, useMemo, useState } from 'react';
import { Activity, Gauge } from 'lucide-react';
import { clock, number, valueAt, type Drive, type Point, type Sample } from './model';

const clamp = (value: number) => Math.max(0, Math.min(1, value));
const wheelKeys = ['front_left', 'front_right', 'rear_left', 'rear_right'];
const wheelLabels = ['FL', 'FR', 'RL', 'RR'];
export const gear = (value?: number) => value === 0 ? 'R' : value === 255 ? 'N' : value ?? '—';

function Meter({ label, value, hue, center = false }: { label: string; value?: number; hue: string; center?: boolean }) {
  const width = center ? Math.min(Math.abs(value ?? 0), 100) / 2 : Math.min(value ?? 0, 100);
  return <div className="meter">
    <div><span>{label}</span><strong>{value == null ? '—' : Math.round(value) + '%'}</strong></div>
    <div className={'meter-track ' + (center ? 'center' : '')}>
      <i style={{ background: hue, width: width + '%', left: center ? (value ?? 0) >= 0 ? '50%' : (50 - width) + '%' : 0 }} />
    </div>
  </div>;
}

export function Cockpit({ sample, point, trail = [] }: { sample?: Sample | null; point?: Point; trail?: Sample[] }) {
  const id = useId();
  const rpm = sample?.rpm;
  const ratio = rpm == null ? 0 : clamp(rpm / (sample?.rpm_max || 9000));
  const speed = point?.speed_mph ?? (sample?.speed_mps == null ? undefined : sample.speed_mps * 2.236936);
  const value = (field: string, listPoint?: number) => (sample?.[field] ?? listPoint) == null
    ? undefined : (sample?.[field] ?? listPoint ?? 0) / 2.55;
  return <div className="cockpit">
    <section className="card gauge-card">
      <h3><Gauge size={17} /> Engine</h3>
      <div className="shift-strip" aria-label="Shift lights">{Array.from({ length: 12 }, (_, i) =>
        <i key={i} style={{ '--lamp': i > 9 ? '#fb7787' : i > 6 ? '#f3c468' : '#dafa77' } as React.CSSProperties}
          className={(i + 1) / 12 <= ratio ? 'lit' : ''} />)}</div>
      <div className="tach">
        <svg viewBox="0 0 220 184" aria-hidden="true">
          <defs><linearGradient id={id}><stop stopColor="#8ae8b0" /><stop offset="0.7" stopColor="#ddfa78" /><stop offset="1" stopColor="#fb7a91" /></linearGradient></defs>
          <path className="tach-track" d="M 49 155 A 86 86 0 1 1 171 155" pathLength="100" />
          <path className="tach-progress" d="M 49 155 A 86 86 0 1 1 171 155" pathLength="100"
            stroke={'url(#' + id + ')'} strokeDasharray={(ratio * 100) + ' 100'} />
        </svg>
        <div><strong>{number(speed)}</strong><span>MPH</span><b>{gear(sample?.gear ?? point?.gear)}</b><span>GEAR</span></div>
      </div>
      <div className="gauge-rpm">{number(rpm)} <span>RPM</span></div>
    </section>
    <section className="card controls-card">
      <h3>Driver inputs</h3>
      <Meter label="Throttle" value={value('throttle', point?.throttle)} hue="#dafa77" />
      <Meter label="Brake" value={value('brake', point?.brake)} hue="#fb7787" />
      <Meter label="Clutch" value={value('clutch')} hue="#83bef4" />
      <Meter label="Steering" center value={sample?.steering == null ? undefined : sample.steering / 1.27} hue="#6de1c3" />
      <div className="mini-metrics"><span>Power <b>{number(sample && sample.power_w / 745.7)} hp</b></span>
        <span>Torque <b>{number(sample?.torque_nm)} Nm</b></span></div>
    </section>
    <section className="card grip-card">
      <h3>G-force</h3>
      <svg viewBox="0 0 140 140" role="img" aria-label="Friction circle and recent G-force trail">
        <circle cx="70" cy="70" r="58" /><circle cx="70" cy="70" r="29" />
        <path d="M12 70 H128 M70 12 V128" />
        {[...trail, ...(sample ? [sample] : [])].map((entry, i, list) => {
          const axis = (val: number) => Math.max(-57, Math.min(57, (val || 0) / 9.80665 * 29));
          return <circle key={i} className="g-dot" cx={70 + axis(entry.acceleration_x_mps2)}
            cy={70 - axis(entry.acceleration_z_mps2)} r={i === list.length - 1 ? 5 : 2.5}
            opacity={0.1 + 0.9 * (i + 1) / list.length} />;
        })}
      </svg>
      <div className="gauge-rpm">{number(sample && Math.hypot(sample.acceleration_x_mps2, sample.acceleration_z_mps2) / 9.80665, 2)} <span>G</span></div>
    </section>
  </div>;
}

const channels = [
  { name: 'Speed', field: 'speed_mph', hue: '#78d5ff', point: true, scale: 0 },
  { name: 'Throttle', field: 'throttle', hue: '#dafa77', point: true, scale: 255 },
  { name: 'Brake', field: 'brake', hue: '#fb7787', point: true, scale: 255 },
  { name: 'RPM', field: 'rpm', hue: '#bba5ff', point: false, scale: 0 },
  { name: 'Steering', field: 'steering', hue: '#f4bf67', point: false, scale: 127 },
  { name: 'Slip', field: 'tire_slip_ratio', hue: '#6de1c3', point: false, scale: 1 }
];

export function Trace({ drive, time, end, seek }: { drive: Drive; time: number; end: number; seek: (s: number) => void }) {
  const [enabled, setEnabled] = useState(['Speed', 'Throttle', 'Brake']);
  const [wheel, setWheel] = useState('front_left');
  const current = valueAt(drive.telemetry, time);
  const sample = valueAt(drive.points, time);
  const graphs = useMemo(() => channels.filter(channel => enabled.includes(channel.name)).map(channel => {
    const points = channel.point ? drive.points : drive.telemetry;
    const field = channel.name === 'Slip' ? channel.field + '_' + wheel : channel.field;
    const read = (p: Point | Sample) => (p as Sample)[field] ?? 0;
    const max = channel.scale || points.reduce((max, p) => Math.max(max, Math.abs(read(p))), 1);
    const step = Math.max(1, Math.floor(points.length / 1300));
    const path = points.filter((_, i) => i % step === 0 || i === points.length - 1).map(p =>
      (p.elapsed_seconds / end * 1000).toFixed(1) + ',' + (100 - Math.min(1, Math.abs(read(p)) / max) * 92).toFixed(1)).join(' ');
    return { ...channel, path };
  }), [drive, end, enabled, wheel]);
  return <div className="detail-grid">
    <section className="card trace-card">
      <div className="section-heading"><h3><Activity size={16} /> Telemetry traces</h3><span>{clock(time, true)}</span></div>
      <div className="chips">{channels.map(channel => <button key={channel.name} className={enabled.includes(channel.name) ? 'active' : ''}
        aria-pressed={enabled.includes(channel.name)} onClick={() => setEnabled(prev => prev.includes(channel.name)
          ? prev.filter(n => n !== channel.name) : [...prev, channel.name])}><i style={{ background: channel.hue }} />{channel.name}</button>)}</div>
      <div className="scope" onPointerDown={event => {
        const rect = event.currentTarget.getBoundingClientRect();
        seek((event.clientX - rect.left) / rect.width * end);
      }}>
        <svg viewBox="0 0 1000 105" preserveAspectRatio="none" aria-label="Telemetry traces">
          {graphs.map(g => <polyline key={g.name} points={g.path} stroke={g.hue} vectorEffect="non-scaling-stroke" />)}
          <line x1={1000 * time / end} x2={1000 * time / end} y1="0" y2="105" stroke="#eef4e5" />
        </svg>
      </div>
      <div className="trace-axis"><span>0:00</span><span>{clock(end / 2)}</span><span>{clock(end)}</span></div>
      <div className="mini-metrics"><span>Speed <b>{number(sample?.speed_mph)} mph</b></span>
        <span>Gear <b>{gear(sample?.gear)}</b></span><span>Lap time <b>{current?.current_lap_s ? clock(current.current_lap_s, true) : '—'}</b></span></div>
    </section>
    <section className="card wheel-card">
      <div className="section-heading"><h3>Tires & suspension</h3>
        <select aria-label="Slip trace wheel" value={wheel} onChange={e => setWheel(e.target.value)}>
          {wheelKeys.map((w, i) => <option key={w} value={w}>{wheelLabels[i]} trace</option>)}
        </select>
      </div>
      <div className="wheels">{wheelKeys.map((wheel, i) => <div key={wheel}>
        <small>{wheelLabels[i]}</small><strong>{number(current?.['tire_temperature_' + wheel])}°</strong>
        <span>Slip {number(current?.['tire_slip_ratio_' + wheel], 2)} · Angle {number(current?.['tire_slip_angle_' + wheel], 2)}</span>
        <span>Travel {number(current && current['suspension_travel_m_' + wheel] * 1000)} mm</span>
      </div>)}</div>
    </section>
  </div>;
}

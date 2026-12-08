import { useEffect, useRef, useState, type PointerEvent, type RefObject } from 'react';
import { Clapperboard, Expand, Film, Minus, Plus, Scan, Shrink, Volume2, VolumeX } from 'lucide-react';
import { clock } from './model';
import { GameplayPanel, type Panel } from './ReplayLayout';

const clamp = (value: number, min: number, max: number) => Math.max(min, Math.min(max, value));
const MAX_ZOOM = 4;
type View = { scale: number; x: number; y: number };
const fitView: View = { scale: 1, x: 0, y: 0 };

type Props = {
  video: RefObject<HTMLVideoElement | null>;
  source: string;
  visible: boolean;
  fault: boolean;
  ready: boolean;
  offset: number;
  overlays: { panel: Panel; content: React.ReactNode }[];
  layoutMenu: React.ReactNode;
  headerMenu?: boolean;
  onReady: (media: HTMLVideoElement) => void;
  onFault: () => void;
  transport: React.ReactNode;
};

export function Recording({ video, source, visible, fault, ready, offset, overlays, layoutMenu, headerMenu, onReady, onFault, transport }: Props) {
  const shell = useRef<HTMLDivElement>(null);
  const drag = useRef<{ pointer: number; x: number; y: number; view: View } | null>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [dimensions, setDimensions] = useState({ width: 0, height: 0 });
  const [view, setView] = useState(fitView);
  const [dragging, setDragging] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [fullscreenFault, setFullscreenFault] = useState(false);
  const [muted, setMuted] = useState(false);
  const ratio = dimensions.width && dimensions.height ? dimensions.width / dimensions.height : 16 / 9;
  const width = Math.min(size.width, size.height * ratio);
  const height = width / ratio;

  useEffect(() => {
    const node = shell.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) => {
      setSize({ width: entry.contentRect.width, height: entry.contentRect.height });
    });
    observer.observe(node);
    const syncFullscreen = () => setFullscreen(document.fullscreenElement === node);
    document.addEventListener('fullscreenchange', syncFullscreen);
    return () => {
      observer.disconnect();
      document.removeEventListener('fullscreenchange', syncFullscreen);
    };
  }, []);

  const limits = (scale: number) => ({
    x: Math.max(0, (width * scale - size.width) / 2),
    y: Math.max(0, (height * scale - size.height) / 2)
  });
  const bounded = (scale: number, x: number, y: number) => {
    const max = limits(scale);
    return { scale, x: clamp(x, -max.x, max.x), y: clamp(y, -max.y, max.y) };
  };
  const shown = bounded(view.scale, view.x, view.y);

  function zoom(factor: number, atX = 0, atY = 0) {
    setView(previous => {
      const current = bounded(previous.scale, previous.x, previous.y);
      const scale = clamp(current.scale * factor, 1, MAX_ZOOM);
      const ratio = scale / current.scale;
      return bounded(scale, atX - (atX - current.x) * ratio, atY - (atY - current.y) * ratio);
    });
  }

  useEffect(() => {
    const node = shell.current;
    if (!node || !visible) return;
    const wheel = (event: WheelEvent) => {
      if ((event.target as HTMLElement).closest('.gameplay-panel, button, input, select, summary')) return;
      event.preventDefault();
      const rect = node.getBoundingClientRect();
      const factor = Math.exp(-clamp(event.deltaY * (event.deltaMode === 1 ? 18 : 1), -200, 200) / 430);
      zoom(factor, event.clientX - rect.left - rect.width / 2, event.clientY - rect.top - rect.height / 2);
    };
    node.addEventListener('wheel', wheel, { passive: false });
    return () => node.removeEventListener('wheel', wheel);
  }, [visible, width, height, size.width, size.height]);

  const endDrag = (event: PointerEvent<HTMLDivElement>) => {
    if (drag.current?.pointer !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  };

  const toggleFullscreen = () => {
    if (!shell.current) return;
    setFullscreenFault(false);
    const operation = fullscreen ? document.exitFullscreen() : shell.current.requestFullscreen();
    void operation.catch(() => setFullscreenFault(true));
  };

  return <section className="card stage-card recording-card">
    <header className="panel-heading"><h3><Film size={16} /> Gameplay</h3>
      {headerMenu && !fullscreen && layoutMenu}
    </header>
    <div ref={shell} className={'video-shell recording-shell' + (dragging ? ' dragging' : '')}
      data-zoomed={visible && view.scale > 1} tabIndex={0} aria-label="Gameplay recording"
      aria-description="Drag or use the arrow keys to pan when zoomed."
      onKeyDown={event => {
        if (event.target !== event.currentTarget || !visible) return;
        const vectors: Record<string, [number, number]> = { ArrowLeft: [40, 0], ArrowRight: [-40, 0], ArrowUp: [0, 40], ArrowDown: [0, -40] };
        const pan = vectors[event.key];
        if (pan && view.scale > 1) {
          event.preventDefault();
          event.stopPropagation();
          setView(bounded(shown.scale, shown.x + pan[0], shown.y + pan[1]));
        }
      }}
      onPointerDown={event => {
        if (!visible || view.scale === 1 || event.button !== 0 || (event.target as HTMLElement).closest('.gameplay-panel, button, input, select, summary')) return;
        event.preventDefault();
        event.currentTarget.focus({ preventScroll: true });
        event.currentTarget.setPointerCapture(event.pointerId);
        drag.current = { pointer: event.pointerId, x: event.clientX, y: event.clientY, view: shown };
        setDragging(true);
      }}
      onPointerMove={event => {
        const active = drag.current;
        if (!active || active.pointer !== event.pointerId) return;
        setView(bounded(active.view.scale, active.view.x + event.clientX - active.x, active.view.y + event.clientY - active.y));
      }}
      onPointerUp={endDrag} onPointerCancel={endDrag} onLostPointerCapture={endDrag}>
      <video ref={video} src={source} muted={muted} preload="auto" playsInline draggable={false}
        onLoadedMetadata={event => {
          const media = event.currentTarget;
          setDimensions({ width: media.videoWidth, height: media.videoHeight });
          onReady(media);
        }}
        onError={onFault}
        style={{ visibility: visible ? 'visible' : 'hidden', width: width || '100%', height: height || '100%',
          transform: 'translate(-50%, -50%) translate3d(' + shown.x + 'px, ' + shown.y + 'px, 0) scale(' + shown.scale + ')' }} />
      {!visible && <div className="empty"><Clapperboard size={32} />
        <strong>{fault ? 'Video could not load' : ready ? 'Outside the recorded clip' : 'Loading recording'}</strong>
        {ready && !fault && offset > 0 && <span>Gameplay starts at {clock(offset)}</span>}
      </div>}
      {overlays.map(({ panel, content }) => <GameplayPanel key={panel} panel={panel} width={size.width} height={size.height}
        fullscreen={fullscreen}>{content}</GameplayPanel>)}
      {fullscreen && <div className="recording-full-transport">{transport}</div>}
      <div className="recording-tools" aria-label="Recording controls">
        {fullscreen && layoutMenu}
        <button className="icon-button" aria-label="Zoom out of recording" title="Zoom out" disabled={!visible || view.scale === 1}
          onClick={() => zoom(1 / 1.5)}><Minus size={16} /></button>
        <output aria-label="Recording magnification">{Math.round(view.scale * 100)}%</output>
        <button className="icon-button" aria-label="Zoom into recording" title="Zoom in" disabled={!visible || view.scale === MAX_ZOOM}
          onClick={() => zoom(1.5)}><Plus size={16} /></button>
        <button className="icon-button" aria-label="Fit recording to player" title="Fit recording" disabled={view.scale === 1}
          onClick={() => setView(fitView)}><Scan size={15} /></button>
        <span className="recording-tool-divider" />
        <button aria-label={muted ? 'Unmute recording' : 'Mute recording'} title={muted ? 'Unmute' : 'Mute'} className="icon-button"
          onClick={() => setMuted(!muted)}>{muted ? <VolumeX size={16} /> : <Volume2 size={16} />}</button>
        <button aria-label={fullscreen ? 'Exit fullscreen' : 'Fullscreen recording'} title={fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
          className="icon-button" onClick={toggleFullscreen}>{fullscreen ? <Shrink size={16} /> : <Expand size={16} />}</button>
      </div>
      {fullscreenFault && <p className="recording-status" role="status">Fullscreen is unavailable.</p>}
    </div>
  </section>;
}

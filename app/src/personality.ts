// vroom's personality: Akarsh's hover lines on the logo, tabs and buttons, and a few easter eggs.
// Everything here is decoration. It never changes data or what a button does.

const text = (el: HTMLElement) => (el.textContent || '').trim().toLowerCase();

const nav = (el: HTMLElement, name: string) => el.closest('.topbar nav') != null && text(el) === name;
const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function toast(message: string) {
  const el = document.createElement('div');
  el.className = 'egg-toast'; el.setAttribute('role', 'status'); el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.classList.add('gone'), 3200);
  setTimeout(() => el.remove(), 3800);
}

// Hovering the logo and the top tabs turns their words into little animations.
// The animated word is drawn over the button from a data attribute, so React's own text is never touched.
type Morph = (set: (text: string) => void, done: () => boolean) => void;
const frames = (list: string[], every: number): Morph => (set, done) => {
  list.forEach((frame, i) => setTimeout(() => { if (!done()) set(frame); }, i * every));
};
const scramble = (word: string): Morph => (set, done) => {
  const glyphs = '0123456789%+.:';
  for (let step = 0; step <= word.length * 3; step++) setTimeout(() => {
    if (done()) return;
    const fixed = Math.floor(step / 3);
    set(word.split('').map((c, i) => i < fixed ? c : glyphs[Math.floor(Math.random() * glyphs.length)]).join(''));
  }, step * 28);
};
const typed = (word: string): Morph => frames(Array.from({ length: word.length }, (_, k) => word.slice(0, k + 1)), Math.min(45, 900 / word.length));
const roll = (start: string, letter: string, end: string, count = 10): Morph =>
  frames(Array.from({ length: count }, (_, k) => start + letter.repeat(k + 1) + end), 34);
// Akarsh's own lines (2026-12-10). The old ones are gone.
const say = (...lines: string[]) => lines.map(typed);
// Live says "slow" 90% of the time; the other 10% is split between "fast" and "just play the game dude".
const liveLine: Morph = (set, done) => {
  const roll = Math.random();
  typed(roll < .9 ? 'slow' : roll < .95 ? 'fast' : 'just play the game dude')(set, done);
};
const morphs: [(el: HTMLElement) => boolean, Morph[]][] = [
  [el => el.classList.contains('wordmark'), [roll('vr', 'o', 'm', 10)]],
  [el => nav(el, 'races'), say('black', 'white', 'brown', 'really?', 'don\u2019t click', 'no need really')],
  [el => nav(el, 'live'), [liveLine]],
  [el => nav(el, 'stats'), say('nerd', 'dork')],
  [el => nav(el, 'garage'), say('yeah see your made up garage', 'not real at all btw', 'what about your cars irl')],
  [el => text(el) === 'start drive', say('don\u2019t', 'for the sake of the pedestrians no', 'you\u2019re a danger', 'dude', 'oh god no',
    'stop raising rates for everyone else', 'awww that\u2019s cute')],
  [el => text(el) === 'record video', say('no we believe you', 'no need', 'really not necessary')],
];
// A different version each hover, never the same one twice in a row.
const lastPick = new WeakMap<object, number>();
function choose<T>(list: T[]): T {
  if (list.length < 2) return list[0];
  const before = lastPick.get(list) ?? -1;
  let index = Math.floor(Math.random() * (list.length - (before >= 0 ? 1 : 0)));
  if (before >= 0 && index >= before) index++;
  lastPick.set(list, index);
  return list[index];
}
function hoverMorphs() {
  let active: HTMLElement | null = null, covered: HTMLElement | null = null, hover = 0;
  const ruler = document.createElement('canvas').getContext('2d');
  const neighbour = (el: HTMLElement) => (el.classList.contains('wordmark')
    ? el.parentElement?.querySelector<HTMLElement>('nav button')
    : el.closest('.topbar-status') ? el.previousElementSibling as HTMLElement | null : el.nextElementSibling as HTMLElement | null) ?? null;
  const uncover = () => { covered?.classList.remove('morph-covered'); covered = null; };
  const stop = () => { hover++; if (active) { delete active.dataset.morph; delete active.dataset.morphing; } active = null; uncover(); };
  // While the word is wider than its own button, the button next to it is hidden and can't be clicked.
  const show = (el: HTMLElement, word: string) => {
    el.dataset.morph = word;
    if (!ruler) return;
    const style = getComputedStyle(el, '::before');
    ruler.font = `${style.fontStyle} ${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const wide = ruler.measureText(word).width + parseFloat(style.paddingLeft || '0') > el.clientWidth;
    const next = wide ? neighbour(el) : null;
    if (next !== covered) { uncover(); if (next) { next.classList.add('morph-covered'); covered = next; } }
  };
  document.addEventListener('pointerover', event => {
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('button');
    if (target === active || (target && target === covered)) return;
    stop();
    if (!target || (target as HTMLButtonElement).disabled) return;
    const found = morphs.find(([match]) => match(target));
    if (!found) return;
    active = target; target.dataset.morphing = '1';
    // Each hover gets its own number, so timers left over from an earlier hover of the same button do nothing.
    const mine = target, ticket = hover;
    const morph = choose(found[1]);
    const done = () => ticket !== hover;
    if (reduced()) { morph(word => show(mine, word), () => false); return; }
    morph(word => { if (!done()) show(mine, word); }, done);
  });
  document.addEventListener('pointerout', event => {
    if (active && !active.contains(event.relatedTarget as Node | null)) stop();
  });
  window.addEventListener('blur', stop);
}

// Up up down down left right left right B A: drift mode.
function konami() {
  const code = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a'];
  let at = 0;
  document.addEventListener('keydown', event => {
    const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
    at = key === code[at] ? at + 1 : key === code[0] ? 1 : 0;
    if (at < code.length) return;
    at = 0;
    const on = document.documentElement.classList.toggle('drift-mode');
    toast(on ? 'drift mode: on. you absolute menace.' : 'drift mode: off. boring, but fine.');
  });
}

// Type "vroom" anywhere outside a text box and the top bar revs.
function rev() {
  let typed = '';
  document.addEventListener('keydown', event => {
    const el = event.target as HTMLElement;
    if (el.closest('input, textarea, select, [contenteditable]')) return;
    typed = (typed + event.key.toLowerCase()).slice(-5);
    if (typed !== 'vroom') return;
    typed = '';
    const bar = document.querySelector('.topbar');
    if (!bar || reduced()) { toast('VROOM VROOM.'); return; }
    bar.classList.remove('revving'); void (bar as HTMLElement).offsetWidth; bar.classList.add('revving');
    setTimeout(() => bar.classList.remove('revving'), 900);
  });
}

// Click the wordmark seven times quickly and a car drives across the top bar.
function wordmarkCar() {
  let clicks: number[] = [];
  document.addEventListener('click', event => {
    if (!(event.target as HTMLElement).closest('.wordmark')) return;
    const now = Date.now();
    clicks = [...clicks.filter(time => now - time < 2500), now];
    if (clicks.length < 7) return;
    clicks = [];
    toast('ok ok, we get it, you like cars.');
    if (reduced()) return;
    const car = document.createElement('div');
    car.className = 'egg-car'; car.setAttribute('aria-hidden', 'true');
    car.innerHTML = '<svg viewBox="0 0 64 24" width="64" height="24"><path d="M4 17h56v-4c0-2-1-3-3-3l-9-1-8-5H22l-8 5-8 1c-1 0-2 1-2 3z" fill="currentColor"/><circle cx="17" cy="18" r="4.5" fill="#16140f"/><circle cx="48" cy="18" r="4.5" fill="#16140f"/></svg>';
    document.body.appendChild(car);
    setTimeout(() => car.remove(), 2200);
  });
}

// Late-night driving gets one comment per session.
function lateNight() {
  const hour = new Date().getHours();
  if (hour >= 1 && hour < 5 && !sessionStorage.getItem('vroom.late')) {
    sessionStorage.setItem('vroom.late', '1');
    setTimeout(() => toast(`it’s ${hour} am. go to bed. or set a PB. your call.`), 2500);
  }
}

export function startPersonality() {
  hoverMorphs(); konami(); rev(); wordmarkCar(); lateNight();
}

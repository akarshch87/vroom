// vroom's personality: the occasional margin note on hover, and a few easter eggs.
// Everything here is decoration. It never changes data or what a button does.

type Rule = { match: (el: HTMLElement) => boolean; lines: string[] };

const text = (el: HTMLElement) => (el.textContent || '').trim().toLowerCase();
const label = (el: HTMLElement) => (el.getAttribute('aria-label') || '').toLowerCase();

const nav = (el: HTMLElement, name: string) => el.closest('.topbar nav') != null && text(el) === name;
const rules: Rule[] = [
  { match: el => el.classList.contains('wordmark'), lines: [
    'beep beep.', 'the scrapbook of your driving sins.', 'est. the first time you hit a wall.', 'home. where the laps are.'] },
  { match: el => label(el) === 'settings', lines: [
    'the boring room.', 'warranty void if touched.', 'where the knobs live.', 'one wrong toggle and the app becomes sentient.'] },
  { match: el => !!el.querySelector('.rec-dot'), lines: [
    'lights, camera, understeer.', 'for the highlight reel. or the blooper reel.', 'evidence.'] },
  { match: el => text(el) === 'start drive', lines: ['send it.', 'brake later. no, later than that.', 'mirrors are optional, apparently.', 'fuck it, we ball.'] },
  { match: el => text(el) === 'stop drive', lines: ['park it, Schumacher.', 'and\u2026 scene.'] },
  { match: el => text(el).startsWith('play'), lines: [
    'roll the tape.', 'let\u2019s see what the stewards think.', 'instant regret, now in replay.'] },
  { match: el => label(el) === 'restart replay', lines: ['from the top, maestro.', 'rewind. pretend that didn\u2019t happen.'] },
  { match: el => label(el) === 'show favorites only', lines: ['only the bangers.', 'the fridge door of drives.'] },
  { match: el => /delete/.test(text(el)) || el.classList.contains('danger-quiet'), lines: [
    'witness protection for bad laps.', 'it never happened. officially.', 'into the sun with it.'] },
  { match: el => el.classList.contains('pb-badge'), lines: ['look at you go.', 'frame this one.', 'mom\u2019s putting this on the fridge.'] },
  { match: el => el.classList.contains('dnf'), lines: ['we don\u2019t talk about this one.', 'the wall came out of nowhere. sure.'] },
  { match: el => el.closest('.attempt-chips') != null, lines: ['a lap. a memory.', 'pick a run, any run.'] },
  { match: el => /zoom in|zoom into/.test(label(el)), lines: ['enhance.', 'ENHANCE.'] },
  { match: el => /zoom out/.test(label(el)), lines: ['the big picture.', 'zoom out, philosophically.'] },
  { match: el => /follow/.test(label(el)) || text(el) === 'follow', lines: ['keeping an eye on you.', 'clingy mode.'] },
  { match: el => text(el) === 'whole lap', lines: ['all of it. the good and the bad.'] },
  { match: el => label(el) === 'next corner', lines: ['onward.', 'next victim.'] },
  { match: el => label(el) === 'previous corner', lines: ['back we go.'] },
  { match: el => el.closest('.scope-switch') != null && text(el) === 'all runs', lines: ['the whole saga.'] },
  { match: el => el.closest('.scope-switch') != null && text(el) === 'one run', lines: ['just the one. focus.'] },
  { match: el => text(el) === 'panels', lines: ['interior decorating.'] },
  { match: el => /what do the colou?rs mean/.test(text(el)), lines: ['colour theory for racers.'] },
  { match: el => /open full drive/.test(text(el)), lines: ['the director\u2019s cut.'] },
  { match: el => /car name|rename/.test(text(el) + label(el) + (el.title || '').toLowerCase()), lines: ['give it a name. not \u201ccar\u201d.', 'naming it makes it faster. probably.'] },
  { match: el => /customi[sz]e/.test(text(el)), lines: ['make it yours.', 'redecorate the cockpit.'] },
  { match: el => /add stat/.test(text(el)), lines: ['more numbers. more power.'] },
  { match: el => /check again/.test(text(el)), lines: ['have you tried turning it off and on again?'] },
  { match: el => nav(el, 'races'), lines: ['the hall of fame. and shame.'] },
  { match: el => nav(el, 'live'), lines: ['real-time judgement.'] },
  { match: el => nav(el, 'garage'), lines: ['your toys.', 'the stable.'] },
  { match: el => nav(el, 'stats'), lines: ['numbers don\u2019t lie. sadly.'] },
  { match: el => el.classList.contains('ghost-select'), lines: ['race your past self. they\u2019re slower. probably.'] },
  { match: el => /export/.test(text(el)), lines: ['post it. flex responsibly.'] },
  { match: el => text(el) === 'ask', lines: ['ask away. vroomie has opinions.'] },
];

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const pick = <T,>(items: T[]) => items[Math.floor(Math.random() * items.length)];

function note(): HTMLDivElement {
  let el = document.querySelector<HTMLDivElement>('.margin-note');
  if (!el) { el = document.createElement('div'); el.className = 'margin-note'; el.setAttribute('aria-hidden', 'true'); document.body.appendChild(el); }
  return el;
}

function toast(message: string) {
  const el = document.createElement('div');
  el.className = 'egg-toast'; el.setAttribute('role', 'status'); el.textContent = message;
  document.body.appendChild(el);
  setTimeout(() => el.classList.add('gone'), 3200);
  setTimeout(() => el.remove(), 3800);
}

function marginNotes() {
  let timer = 0, lastShown = 0, current: HTMLElement | null = null;
  const hide = () => {
    clearTimeout(timer);
    if (current?.dataset.vroomTitle != null) { current.title = current.dataset.vroomTitle; delete current.dataset.vroomTitle; }
    current = null; note().classList.remove('shown');
  };
  document.addEventListener('pointerover', event => {
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('button, .pb-badge, .ghost-select');
    if (target === current) return;
    hide();
    if (!target || (target as HTMLButtonElement).disabled) return;
    if (morphs.some(([match]) => match(target))) return;
    const rule = rules.find(r => r.match(target));
    if (!rule || Date.now() - lastShown < 5000 || Math.random() > 0.65) return;
    current = target;
    timer = window.setTimeout(() => {
      if (current !== target || !target.isConnected) return;
      if (target.title) { target.dataset.vroomTitle = target.title; target.title = ''; }
      const el = note(), box = target.getBoundingClientRect();
      el.textContent = pick(rule.lines);
      el.style.left = Math.min(window.innerWidth - 260, Math.max(8, box.left + box.width / 2 - 60)) + 'px';
      el.style.top = (box.bottom + 10 > window.innerHeight - 60 ? box.top - 44 : box.bottom + 10) + 'px';
      el.style.setProperty('--tilt', (Math.random() * 4 - 2).toFixed(1) + 'deg');
      el.classList.add('shown'); lastShown = Date.now();
    }, 550);
  });
  document.addEventListener('pointerdown', hide, true);
  window.addEventListener('blur', hide);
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
const typed = (word: string): Morph => frames(Array.from({ length: word.length }, (_, k) => word.slice(0, k + 1)), 45);
const morphs: [(el: HTMLElement) => boolean, Morph][] = [
  [el => el.classList.contains('wordmark'), frames(['beep', 'beep beep', 'beep beep!'], 110)],
  [el => nav(el, 'races'), frames(Array.from({ length: 10 }, (_, k) => 'vr' + 'o'.repeat(k + 1) + 'm'), 34)],
  [el => nav(el, 'live'), frames(['l', 'li', 'liv', 'live', 'live!', 'on air'], 55)],
  [el => nav(el, 'garage'), frames(['gara', 'garaa', 'garaaa', 'garaaaahj'], 70)],
  [el => nav(el, 'stats'), scramble('stats')],
  [el => text(el) === 'start drive', frames(['send', 'send it'], 110)],
  [el => text(el) === 'stop drive', frames(['brakes!', 'brakes!!'], 120)],
  [el => text(el) === 'record video', typed('roll camera')],
  [el => text(el) === 'stop video', typed('cut!')],
  [el => text(el).startsWith('play replay'), typed('roll tape')],
  [el => text(el) === 'panels', typed('decor')],
  [el => el.closest('.scope-switch') != null && text(el) === 'all runs', typed('the saga')],
  [el => el.closest('.scope-switch') != null && text(el) === 'one run', typed('just one')],
  [el => text(el) === 'customize' || text(el) === 'customise', typed('pimp it')],
  [el => text(el) === 'export', typed('flex it')],
  [el => text(el) === 'whole lap', typed('all of it')],
  [el => text(el) === 'follow', typed('stalk')],
  [el => text(el) === 'favorite', typed('fave')],
  [el => text(el) === 'edit', typed('tweak')],
  [el => text(el) === 'ask', typed('spill')],
  [el => text(el) === 'check again', typed('again?!')],
  [el => text(el) === 'edit car name', typed('name it')],
];
function hoverMorphs() {
  let active: HTMLElement | null = null;
  const stop = () => { if (active) { delete active.dataset.morph; delete active.dataset.morphing; } active = null; };
  document.addEventListener('pointerover', event => {
    const target = (event.target as HTMLElement | null)?.closest<HTMLElement>('button');
    if (target === active) return;
    stop();
    if (!target || (target as HTMLButtonElement).disabled) return;
    const found = morphs.find(([match]) => match(target));
    if (!found) return;
    active = target; target.dataset.morphing = '1';
    const mine = target;
    if (reduced()) { found[1](text => { mine.dataset.morph = text; }, () => false); return; }
    found[1](text => { if (active === mine) mine.dataset.morph = text; }, () => active !== mine);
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
  marginNotes(); hoverMorphs(); konami(); rev(); wordmarkCar(); lateNight();
}

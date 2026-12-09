// vroom's personality: the occasional margin note on hover, and a few easter eggs.
// Everything here is decoration. It never changes data or what a button does.

type Rule = { match: (el: HTMLElement) => boolean; lines: string[] };

const text = (el: HTMLElement) => (el.textContent || '').trim().toLowerCase();
const label = (el: HTMLElement) => (el.getAttribute('aria-label') || '').toLowerCase();

const nav = (el: HTMLElement, name: string) => el.closest('.topbar nav') != null && text(el) === name;
const rules: Rule[] = [
  { match: el => label(el) === 'settings', lines: ['the boring room.', 'warranty void if touched.', 'where the knobs live.',
    'one wrong toggle and the app becomes sentient.', 'here be dropdowns.'] },
  { match: el => label(el) === 'restart replay', lines: ['from the top, maestro.', 'rewind. pretend that didn\u2019t happen.',
    'take two.', 'again, with feeling.'] },
  { match: el => label(el) === 'show favorites only', lines: ['only the bangers.', 'the fridge door of drives.', 'greatest hits.', 'the good ones. allegedly.'] },
  { match: el => /delete/.test(text(el)) || el.classList.contains('danger-quiet'), lines: [
    'witness protection for bad laps.', 'it never happened. officially.', 'into the sun with it.', 'no evidence, no crime.'] },
  { match: el => el.classList.contains('pb-badge'), lines: ['look at you go.', 'frame this one.', 'mom\u2019s putting this on the fridge.', 'certified not slow.'] },
  { match: el => el.classList.contains('dnf'), lines: ['we don\u2019t talk about this one.', 'the wall came out of nowhere. sure.',
    'a learning experience.', 'the barrier sends its regards.'] },
  { match: el => el.closest('.attempt-chips') != null, lines: ['a lap. a memory.', 'pick a run, any run.', 'the archives.', 'that one was spicy.'] },
  { match: el => /zoom in|zoom into/.test(label(el)), lines: ['enhance.', 'ENHANCE.', 'closer\u2026', 'squint mode.'] },
  { match: el => /zoom out/.test(label(el)), lines: ['the big picture.', 'zoom out, philosophically.', 'bird\u2019s eye.', 'perspective.'] },
  { match: el => /follow/.test(label(el)), lines: ['keeping an eye on you.', 'clingy mode.', 'right behind you.', 'stalker cam.'] },
  { match: el => label(el) === 'next corner', lines: ['onward.', 'next victim.', 'next one\u2019s worse.', 'keep going.'] },
  { match: el => label(el) === 'previous corner', lines: ['back we go.', 'one more look.', 'reverse gear.', 'wait, that one.'] },
  { match: el => /what do the colou?rs mean/.test(text(el)), lines: ['colour theory for racers.', 'the legend.', 'decoder ring.', 'paint by numbers.'] },
  { match: el => /open full drive/.test(text(el)), lines: ['the director\u2019s cut.', 'extended edition.', 'the whole tape.', 'uncut.'] },
  { match: el => /add stat/.test(text(el)), lines: ['more numbers. more power.', 'one more gauge.', 'nerd it up.', 'feed the dashboard.'] },
  { match: el => el.classList.contains('ghost-select'), lines: ['race your past self. they\u2019re slower. probably.',
    'pick your rival.', 'who are we beating today?', 'the ghost of laps past.'] },
  { match: el => el.classList.contains('drive-item'), lines: ['ah, the memories.', 'a classic.', 'this one again?', 'good times. probably.'] },
  { match: el => el.closest('.chips') != null || el.closest('.corner-chips') != null, lines: ['pick a turn.', 'that one\u2019s tricky.', 'corner shopping.', 'eeny meeny miny turn.'] },
];

const reduced = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;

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
      el.textContent = choose(rule.lines);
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
const roll = (start: string, letter: string, end: string, count = 10): Morph =>
  frames(Array.from({ length: count }, (_, k) => start + letter.repeat(k + 1) + end), 34);
const morphs: [(el: HTMLElement) => boolean, Morph[]][] = [
  [el => el.classList.contains('wordmark'), [frames(['beep', 'beep beep', 'beep beep!'], 110), frames(['meep', 'meep meep!'], 130),
    frames(['honk', 'honk honk'], 130), typed('vroom vroom'), roll('ny', 'o', 'm', 6)]],
  [el => nav(el, 'races'), [roll('vr', 'o', 'm'), roll('br', 'r', 'm', 8), roll('ny', 'o', 'm', 8), typed('zoom zoom'), roll('w', 'e', 'e!', 8)]],
  [el => nav(el, 'live'), [typed('on air'), typed('live!!'), typed('rolling'), typed('watching'), scramble('live')]],
  [el => nav(el, 'garage'), [roll('gar', 'a', 'hj', 5), typed('the stable'), typed('toy box'), typed('car hoard'), typed('man cave')]],
  [el => nav(el, 'stats'), [scramble('stats'), scramble('numbers'), typed('receipts'), typed('the math'), scramble('data!')]],
  [el => text(el) === 'start drive', [typed('send it'), typed('floor it'), typed('lets go'), typed('full send'), typed('gas gas gas')]],
  [el => text(el) === 'stop drive', [typed('brakes!'), typed('pit in'), typed('box box'), typed('park it')]],
  [el => text(el) === 'record video', [typed('roll camera'), typed('action!'), typed('clip it'), typed('film me')]],
  [el => text(el) === 'stop video', [typed('cut!'), typed('thats a wrap'), typed('end scene'), typed('cut cut')]],
  [el => text(el).startsWith('play replay'), [typed('roll tape'), typed('watch it'), typed('again!'), typed('replay me')]],
  [el => text(el) === 'panels', [typed('decor'), typed('layout'), typed('rearrange'), typed('feng shui')]],
  [el => el.closest('.scope-switch') != null && text(el) === 'all runs', [typed('the saga'), typed('everything'), typed('all of em'), typed('the lot')]],
  [el => el.closest('.scope-switch') != null && text(el) === 'one run', [typed('just one'), typed('this one'), typed('solo'), typed('focus')]],
  [el => text(el) === 'customize' || text(el) === 'customise', [typed('pimp it'), typed('remix'), typed('tune it'), typed('make it yours')]],
  [el => text(el) === 'export', [typed('flex it'), typed('post it'), typed('share it'), typed('send it out')]],
  [el => text(el) === 'whole lap', [typed('all of it'), typed('the lot'), typed('full lap'), typed('everything')]],
  [el => text(el) === 'follow', [typed('stalk'), typed('chase'), typed('tail it'), typed('track')]],
  [el => text(el) === 'favorite', [typed('fave'), typed('love it'), typed('banger'), typed('keeper')]],
  [el => text(el) === 'edit', [typed('tweak'), typed('fix it'), typed('rename'), typed('fiddle')]],
  [el => text(el) === 'ask', [typed('spill'), typed('tell me'), typed('go on'), typed('dish')]],
  [el => text(el) === 'check again', [typed('again?!'), typed('retry'), typed('once more'), typed('poke it')]],
  [el => text(el) === 'edit car name', [typed('name it'), typed('christen'), typed('baptise'), typed('call it')]],
];
// A different version each hover, never the same one twice in a row.
const lastPick = new WeakMap<object, number>();
function choose<T>(list: T[]): T {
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
    ? el.parentElement?.querySelector<HTMLElement>('nav button') : el.nextElementSibling as HTMLElement | null) ?? null;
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
  marginNotes(); hoverMorphs(); konami(); rev(); wordmarkCar(); lateNight();
}

/* Prices are real, from CheapShark on 2026-12-24. Taste, picks and budget are invented for the preview. */
const DEALS = [
  { id: 548430, name: 'Deep Rock Galactic', now: '$7.83', was: '$29.99', off: 74, store: 'Green Man Gaming', score: 99, word: 'Grab it', thing: 'gem', why: 'Cheapest it has ever been, and co-op is your thing.' },
  { id: 1868140, name: 'Dave the Diver', now: '$6.99', was: '$19.99', off: 65, store: 'IndieGala', score: 95, word: 'Grab it', thing: 'key', why: 'Matches its lowest price ever.' },
  { id: 753640, name: 'Outer Wilds', now: '$9.75', was: '$24.99', off: 61, store: 'GameBillet', score: 93, word: 'Grab it', thing: 'ring', why: 'One cent above its lowest price ever.' },
];
const PICKS = [
  { id: 962130, name: 'Grounded', price: '$15.99', act: 'Buy now', why: 'Because you like co-op survival and base building.', but: 'There are a lot of spiders.' },
  { id: 648800, name: 'Raft', price: '$13.39', act: 'Wait for a sale', why: 'Because you like building something out of nothing.', but: 'It has been $9.99 before.' },
  { id: 427410, name: 'Abiotic Factor', price: '$22.91', act: 'Wait for a sale', why: 'Because you like survival with friends.', but: 'Solo, it can feel slow.' },
];
const NEAR = { id: 892970, name: 'Valheim', now: '$20.87', was: '$29.99', off: 30, store: 'Green Man Gaming', score: 44, word: 'Wait', why: 'It has been $9.99 before. Worth holding out for.' };
const LEFT = '$42', BUDGET = '$60';
const NOTE = 'Prices are real, from 24 December 2026. Taste, picks and budget are made up for this preview.';

/* Preview controls only: these would not be in the finished app. */
function preview(draw) {
  const bar = document.createElement('div');
  bar.className = 'preview';
  bar.innerHTML = `<button data-day="good">Good day</button><button data-day="quiet">Quiet day</button><button data-look="light">Light</button><button data-look="dark">Dark</button>`;
  document.body.append(bar);
  const root = document.documentElement, dark = matchMedia('(prefers-color-scheme: dark)').matches;
  let day = 'good', look = root.dataset.theme || (dark ? 'dark' : 'light');
  const go = () => {
    root.dataset.theme = look; root.dataset.day = day; draw(day === 'good', look === 'dark');
    bar.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.day === day || b.dataset.look === look));
  };
  bar.onclick = e => { const b = e.target.closest('button'); if (b) { day = b.dataset.day || day; look = b.dataset.look || look; go(); } };
  go();
}
/* Pointing at a deal lights up its find in the nest, and the other way round. */
function link(root) {
  const set = (id, on) => root.querySelectorAll(`[data-id="${id}"]`).forEach(e => e.classList.toggle('lit', on));
  for (const [a, b] of [['pointerover', 'pointerout'], ['focusin', 'focusout']]) {
    root.addEventListener(a, e => { const t = e.target.closest('[data-id]'); if (t) set(t.dataset.id, true); });
    root.addEventListener(b, e => { const t = e.target.closest('[data-id]'); if (t) set(t.dataset.id, false); });
  }
}

/* Original artwork shared by the three previews: a magpie, a woven nest and small shiny things.
   Everything is drawn in code, so it scales and recolours. */
const rng = s => () => (s = (s * 16807) % 2147483647) / 2147483647;

/* Bird parts, facing right, inside a 520 x 380 box. Each direction paints them its own way. */
const BIRD = {
  tail: 'M236 214C176 246 92 292 14 356C10 362 16 368 24 366C96 352 170 318 222 288C250 270 268 250 270 236Z',
  tailLines: ['M250 226C182 266 100 314 24 362', 'M258 236C196 280 122 324 44 360', 'M264 244C214 288 160 316 96 344'],
  body: 'M398 62C372 50 338 60 322 90C300 128 252 158 228 200C212 230 222 262 256 276C308 294 372 274 404 226C426 192 440 150 440 110C440 86 422 68 398 62Z',
  belly: 'M262 266C300 284 366 270 398 222C410 204 418 186 422 172C396 178 372 176 350 192C318 216 280 224 258 236C246 246 250 260 262 266Z',
  wing: 'M340 118C300 122 240 162 176 236C172 244 180 248 190 244C250 236 312 220 346 188C368 166 368 122 340 118Z',
  patch: 'M344 120C316 124 286 144 264 170C292 176 330 170 350 150C360 138 356 120 344 120Z',
  feathers: ['M336 192C290 214 240 230 194 238', 'M322 188C284 204 244 218 212 224', 'M304 184C276 194 250 204 230 208'],
  beak: 'M434 84C456 84 484 94 504 110C482 116 456 118 436 116Z',
  beakLine: 'M438 101C460 101 482 104 502 110',
  legs: ['M318 274L312 330M312 330l-18 8M312 330l20 8M312 330l-2 12', 'M346 266L348 328M348 328l-18 8M348 328l20 8M348 328l0 12'],
  eye: [408, 92],
};

/* Woven nest, centred on 0,0 at the rim. Returns back and front halves so finds can sit between. */
function nest(seed, colours, width = 5) {
  const r = rng(seed), pick = a => a[Math.floor(r() * a.length)];
  const half = v => 232 * Math.sqrt(1 - (v * .86) ** 2);
  const twig = (x1, y1, x2, y2, bend, w, c) =>
    `<path d="M${x1.toFixed(1)} ${y1.toFixed(1)}Q${((x1 + x2) / 2).toFixed(1)} ${((y1 + y2) / 2 + bend).toFixed(1)} ${x2.toFixed(1)} ${y2.toFixed(1)}" stroke="${c}" stroke-width="${w.toFixed(1)}"/>`;
  let back = '', front = '';
  for (let i = 0; i < 46; i++) {
    const a = -1 + 2 * r(), len = .16 + r() * .22, y = x => -44 * Math.sqrt(Math.max(0, 1 - x * x)) + r() * 16;
    const b = Math.min(1, a + len);
    back += twig(a * 226, y(a), b * 226, y(b), -5, width * (.6 + r() * .5), pick(colours.back));
  }
  for (let i = 0; i < 190; i++) {
    const v = Math.min(1, i / 178 + r() * .06), layer = 1 - v, w = half(layer);
    const len = 50 + r() * 110, x1 = -w + r() * Math.max(10, 2 * w - len * .7), x2 = Math.min(w + 8, x1 + len);
    const y = x => layer * 132 + 38 * Math.sqrt(Math.max(0, 1 - (x / (w + 9)) ** 2)) + (r() - .5) * 13;
    front += twig(x1, y(x1), x2, y(x2), 5, width * (.6 + r() * .7), pick(colours.front));
  }
  for (let i = 0; i < 16; i++) {           // loose ends that break the outline
    const side = i % 2 ? 1 : -1, y = -6 + r() * 78, x = side * half(y / 140) * .9, l = 34 + r() * 46;
    front += twig(x, y + 10, x + side * l, y - 22 + r() * 40, -4, width * .6, pick(colours.front));
  }
  const g = s => `<g fill="none" stroke-linecap="round">${s}</g>`;
  return { back: g(back), front: g(front) };
}

/* Shiny things, each about 60 units wide and centred on 0,0. p = {a: main, b: light, c: dark, l: outline} */
const SHINY = {
  gem: p => `<path d="M-26 -8L-14 -24H14L26 -8L0 28Z" fill="${p.a}"/><path d="M-26 -8L-14 -24L-8 -8Z" fill="${p.b}"/><path d="M-8 -8H8L0 28Z" fill="${p.b}" opacity=".6"/><path d="M8 -8H26L0 28Z" fill="${p.c}"/><path d="M-26 -8L-14 -24H14L26 -8L0 28ZM-26 -8H26M-14 -24L-8 -8L0 28L8 -8L14 -24" fill="none" stroke="${p.l}" stroke-width="2.4" stroke-linejoin="round"/>`,
  key: p => `<g transform="rotate(-32)"><path d="M-30 0a15 15 0 1 1 29 5H32v12h-8v-7h-6v10h-8V5H-1A15 15 0 0 1-30 0Zm9 0a6 6 0 1 0 12 0a6 6 0 1 0-12 0Z" fill="${p.a}" fill-rule="evenodd" stroke="${p.l}" stroke-width="2.4" stroke-linejoin="round"/><path d="M-26 -4a11 11 0 0 1 14-6" fill="none" stroke="${p.b}" stroke-width="3.4" stroke-linecap="round"/><path d="M4 1.500H28" stroke="${p.b}" stroke-width="2.600" stroke-linecap="round"/></g>`,
  ring: p => `<path d="M-24 8a24 24 0 1 0 48 0a24 24 0 1 0-48 0Zm8 0a16 16 0 1 0 32 0a16 16 0 1 0-32 0Z" fill="${p.a}" fill-rule="evenodd" stroke="${p.l}" stroke-width="2.400"/><path d="M-19 0a20 20 0 0 1 10-10" fill="none" stroke="${p.b}" stroke-width="3.400" stroke-linecap="round"/><path d="M-13 -20L-7 -30H7L13 -20L0 -8Z" fill="${p.b}" stroke="${p.l}" stroke-width="2.400" stroke-linejoin="round"/><path d="M4 -20H13L0 -8Z" fill="${p.c}"/>`,
  coin: p => `<ellipse rx="27" ry="26" cx="3" cy="3" fill="${p.c}" stroke="${p.l}" stroke-width="2.400"/><circle r="26" fill="${p.a}" stroke="${p.l}" stroke-width="2.400"/><circle r="19" fill="none" stroke="${p.c}" stroke-width="2.400"/><path d="M-10 6C-4 6 0 2 3 -4C5 -9 9 -10 13 -9L9 -6C9 2 4 8 -4 8L-13 13Z" fill="${p.l}"/><path d="M-21 -8a22 22 0 0 1 12-12" stroke="${p.b}" stroke-width="3.600" fill="none" stroke-linecap="round"/>`,
};
const KINDS = Object.keys(SHINY);

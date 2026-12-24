/* Weaves the nest used in the app: node docs/design/build-nest.js > magpie/web/templates/_twigs.html
   Twigs are grouped by layer and colour, so 250 of them fit in a few kilobytes. */
const fs = require('fs'), path = require('path');
eval(fs.readFileSync(path.join(__dirname, 'art.js'), 'utf8').replace(/const (rng|BIRD|SHINY|KINDS)/g, 'var $1') + ';globalThis.weave = nest');
const n = weave(41, { back: ['b1', 'b2'], front: ['f1', 'f2', 'f3', 'f4', 'f5'] }, 6);
const pack = (html, layers) => {
  const twigs = [...html.matchAll(/d="([^"]+)" stroke="(\w+)"/g)], per = Math.ceil(twigs.length / layers);
  let out = '';
  for (let l = 0; l < layers; l++) {
    const by = {};
    for (const [, d, c] of twigs.slice(l * per, (l + 1) * per)) (by[c] ??= []).push(d.replace(/-?\d+\.\d+/g, v => Math.round(v)));
    for (const c in by) out += `<path class="${c}" d="${by[c].join('')}"/>`;
  }
  return out;
};
console.log(`{% macro back() %}<g class="twigs">${pack(n.back, 2)}</g>{% endmacro %}\n{% macro front() %}<g class="twigs">${pack(n.front, 6)}</g>{% endmacro %}`);

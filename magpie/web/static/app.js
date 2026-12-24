/* Reads the price chart under the pointer. The table below the chart says the same without it. */
document.querySelectorAll('.plot').forEach(plot => {
  const spans = JSON.parse(plot.dataset.spans), width = +plot.dataset.width;
  const cross = plot.querySelector('.cross'), tip = document.createElement('div');
  const price = document.createElement('strong'), when = document.createElement('span');
  tip.className = 'tip'; tip.hidden = true; tip.append(price, when); plot.append(tip);
  const hide = () => { tip.hidden = true; cross.classList.remove('on'); };
  plot.addEventListener('pointermove', e => {
    const box = plot.getBoundingClientRect(), x = (e.clientX - box.left) * width / box.width;
    const span = spans.find(s => x >= s[0] && x <= s[1]);
    if (!span) return hide();
    price.textContent = span[2]; when.textContent = span[3]; tip.hidden = false;
    cross.setAttribute('transform', `translate(${x} 0)`); cross.classList.add('on');
    const left = Math.min(Math.max(0, e.clientX - box.left - tip.offsetWidth / 2), box.width - tip.offsetWidth);
    tip.style.left = `${left}px`;
  });
  plot.addEventListener('pointerleave', hide);
});

/* Pointing at a deal lights up its find in the nest, and the other way round. */
const light = (e, on) => {
  const from = e.target.closest('[data-id]');
  if (from) document.querySelectorAll(`[data-id="${from.dataset.id}"]`).forEach(x => x.classList.toggle('lit', on));
};
for (const [start, end] of [['pointerover', 'pointerout'], ['focusin', 'focusout']]) {
  document.addEventListener(start, e => light(e, true));
  document.addEventListener(end, e => light(e, false));
}

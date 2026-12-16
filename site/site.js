// Copy buttons: copy the command text, without the # comment lines, then say "Copied" for a moment.
const said = document.getElementById('copied');
document.querySelectorAll('[data-copy]').forEach(b => b.onclick = async () => {
  const text = b.dataset.text || document.getElementById(b.dataset.copy).textContent
    .split('\n').filter(l => !l.trim().startsWith('#')).join('\n').trim();
  const icon = b.querySelector('use'), label = b.querySelector('span');
  try { await navigator.clipboard.writeText(text); label.textContent = 'Copied'; icon.setAttribute('href', '#ic-check'); }
  catch { label.textContent = 'Select it to copy'; }
  b.classList.add('done'); said.textContent = label.textContent;
  clearTimeout(b.timer);
  b.timer = setTimeout(() => { b.classList.remove('done'); icon.setAttribute('href', '#ic-copy'); said.textContent = ''; }, 1600);
});

// Videos play on their own, unless you've asked for less motion.
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
document.querySelectorAll('video').forEach(v => {
  if (still) { v.controls = true; return; }
  new IntersectionObserver(([e]) => e.isIntersecting ? v.play().catch(() => v.controls = true) : v.pause())
    .observe(v);
});

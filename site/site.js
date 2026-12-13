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

// On a page whose nav has story bars: they fill up to the section you're reading, and the nav takes the colour
// of what's under it.
const segs = [...document.querySelectorAll('.segs a')];
if (segs.length) {
  const nav = document.querySelector('nav.top');
  const theme = document.querySelector('meta[name="theme-color"]');
  const marks = segs.map(a => document.querySelector(a.getAttribute('href')));
  const areas = [...document.querySelectorAll('#top, section[id], footer')];
  let under = null;
  const fill = () => {
    const y = innerHeight * 0.4;
    let at = -1;
    marks.forEach((s, i) => { if (s.getBoundingClientRect().top < y) at = i; });
    segs.forEach((a, i) => a.classList.toggle('on', i <= at));
    const mid = nav.offsetHeight / 2;
    const now = areas.find(s => { const r = s.getBoundingClientRect(); return r.top <= mid && r.bottom > mid; }) || areas[0];
    if (now === under) return;
    under = now;
    const bg = getComputedStyle(now).backgroundColor;
    const colour = bg === 'rgba(0, 0, 0, 0)' || bg === 'transparent' ? '#000000' : bg;
    nav.style.setProperty('--top-bg', colour);
    nav.classList.toggle('on-light', now.classList.contains('light'));
    theme.content = colour;
  };
  addEventListener('scroll', fill, {passive: true}); fill();
}

// Docs: the list on the left marks the section you're reading. On a narrow screen it starts closed, and closes
// again once you pick a section.
const side = document.querySelector('.side');
if (side) {
  const narrow = matchMedia('(max-width: 820px)');
  if (narrow.matches) side.open = false;
  const links = [...side.querySelectorAll('a[href^="#"]')];
  const heads = links.map(a => document.getElementById(a.hash.slice(1)));
  const mark = () => {
    let at = 0;
    heads.forEach((h, i) => { if (h.getBoundingClientRect().top < 140) at = i; });
    links.forEach((a, i) => a.classList.toggle('on', i === at));
  };
  addEventListener('scroll', mark, {passive: true}); mark();
  side.addEventListener('click', e => { if (narrow.matches && e.target.closest('a')) side.open = false; });
}

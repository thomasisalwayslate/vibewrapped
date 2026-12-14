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

// The opening frame plays like a session: it types each command, prints what the app prints, and starts again.
// It plays only while on screen, and stays as written (to scroll) when you've asked for less motion.
const tp = document.querySelector('.tp[data-play]');
if (tp && !still) {
  const box = tp.parentElement, lines = tp.innerHTML.split('\n');
  const wait = ms => new Promise(r => setTimeout(r, ms));
  let seen = false;
  new IntersectionObserver(([e]) => { seen = e.isIntersecting; }).observe(box);
  box.classList.add('playing');
  box.setAttribute('role', 'img');
  tp.setAttribute('aria-hidden', 'true');
  const row = html => { const r = document.createElement('span'); r.innerHTML = html; tp.append(r, '\n'); box.scrollTop = box.scrollHeight; return r; };
  (async () => {
    for (;;) {
      while (!seen) await wait(300);
      tp.textContent = ''; box.scrollTop = 0;
      for (const line of lines) {
        if (line.startsWith('<span class="d">$ </span>')) {
          const said = document.createElement('span'); said.innerHTML = line;
          const text = said.textContent.slice(2);
          const r = row('<span class="d">$ </span><span class="b"></span><span class="cur"></span>');
          await wait(tp.childElementCount > 1 ? 900 : 600);
          for (let i = 1; i <= text.length; i++) { r.children[1].textContent = text.slice(0, i); await wait(38 + Math.random() * 40); }
          await wait(420);
          r.lastChild.remove();
          await wait(260);
        } else {
          row(line);
          await wait(line ? 45 : 20);
        }
        if (line.includes('m81c04d7a2e')) await wait(2600);  // the results, read before the next command
      }
      await wait(6000);
    }
  })();
}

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

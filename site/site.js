// A block that holds one command gets the same copy button as the commands on the front page. It copies the
// command without its grey note. Blocks of several commands get none: pasted at once, they would all run.
document.querySelectorAll(':is(.doc,.prose) pre').forEach((pre, n) => {
  const bare = pre.cloneNode(true);
  bare.querySelectorAll('i').forEach(i => i.remove());
  const lines = bare.textContent.split('\n').map(l => l.trimEnd()).filter(Boolean);
  if (lines.length !== 1 || !/^(vibewrapped|uvx?|claude|codex|pipx) /.test(lines[0] + ' ')) return;
  const box = document.createElement('div'), b = document.createElement('button');
  box.className = 'sh';
  b.className = 'copy'; b.type = 'button'; b.dataset.copy = ''; b.dataset.text = lines[0];
  b.setAttribute('aria-label', 'Copy the command');
  b.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><use href="#ic-copy"/></svg><span>Copied</span>';
  pre.replaceWith(box); box.append(pre, b);
});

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

// A terminal on the page plays like a session: it types each command, prints what vibewrapped prints, and starts
// again. It plays only while on screen, and stays as written (to scroll) when you've asked for less motion.
document.querySelectorAll('.tp[data-play]').forEach(tp => {
  if (still) return;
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
          await wait(600);
          for (let i = 1; i <= text.length; i++) { r.children[1].textContent = text.slice(0, i); await wait(38 + Math.random() * 40); }
          await wait(420);
          r.lastChild.remove();
          await wait(260);
        } else {
          row(line);
          await wait(line ? 45 : 20);
        }
      }
      await wait(6000);
    }
  })();
});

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

# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13"]
# ///
"""Record the terminal demo: each command is typed, then its output prints line by line (demo data only).

    uv run scripts/terminal.py [OUT_DIR]      # default site/media

Writes terminal.mp4 and terminal.gif. Needs Chrome, Edge or Chromium, and ffmpeg for the GIF.
"""

import base64
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.text import Text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from vibewrapped.story import record_page  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from calm import BG, CHAR_W, LINE_H, X0, Y0, window  # noqa: E402

VIEWS = [[], ["limits"], ["friction"], ["profile"]]
COLS = 100

PAGE = """<!doctype html><meta charset="utf-8"><body style="margin:0;background:__BG__">
<canvas></canvas><script>
const SHOTS = __SHOTS__;
const G = {x: __X0__, y: __Y0__ + 1.5, line: __LINE__, col: __COL__, w: __CW__, h: __BODY__, prompt: 2};  // the window's text grid
const BG = '__BG__';
const load = s => { const i = new Image(); i.src = s.svg; return i.decode().then(() => (s.img = i, s)); };
// Per command: a moment with the cursor, the command typed, a beat, the output printing, then a pause.
const plan = SHOTS.map(s => ({...s, wait: 0.5, type: s.typed * 0.055, beat: 0.35, print: s.lines * 0.028, hold: 3.6}));
plan.forEach(p => p.dur = p.wait + p.type + p.beat + p.print + p.hold);
const total = plan.reduce((a, p) => a + p.dur, 0);
function draw(ctx, t) {
  let i = 0; while (i < plan.length - 1 && t >= plan[i].dur) { t -= plan[i].dur; i++; }
  const p = plan[i], c = G.col;
  ctx.drawImage(p.img, 0, 0, p.w, p.h);
  const typed = Math.max(0, Math.min(p.typed, Math.floor((t - p.wait) / 0.055)));
  const shown = t < p.wait + p.type + p.beat ? 0 : Math.min(p.lines, Math.ceil((t - p.wait - p.type - p.beat) / 0.028));
  ctx.fillStyle = BG;
  const px = G.x + (G.prompt + typed) * c;  // hide the untyped part of the command
  ctx.fillRect(px, G.y, G.w - px + G.x, G.line);
  ctx.fillRect(G.x, G.y + (1 + shown) * G.line, G.w, G.h);  // and the lines not printed yet
  if (shown === 0 && (t < p.wait || Math.floor(t * 2.4) % 2 === 0 || typed < p.typed)) {
    ctx.fillStyle = '#ECEEE6'; ctx.fillRect(px + 1, G.y + 3, c - 2, G.line - 5);  // the cursor
  }
}
(async () => {
  const shots = await Promise.all(plan.map(load));
  const cv = document.querySelector('canvas'); cv.width = shots[0].w; cv.height = shots[0].h;
  const ctx = cv.getContext('2d');
  const type = ['video/mp4;codecs=avc1.42E01E', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t));
  const rec = new MediaRecorder(cv.captureStream(30), {mimeType: type, videoBitsPerSecond: 8_000_000});
  const chunks = []; rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  const stopped = new Promise(r => rec.onstop = r);
  draw(ctx, 0); rec.start(250);
  const t0 = performance.now();
  await new Promise(done => { const tick = () => {
    const t = (performance.now() - t0) / 1000; draw(ctx, Math.min(t, total - 0.001));
    t < total ? setTimeout(tick, 1000 / 30) : done(); }; tick(); });
  await new Promise(r => setTimeout(r, 200)); rec.stop(); await stopped;
  await fetch('/video', {method: 'POST', headers: {'Content-Type': type}, body: new Blob(chunks, {type: type.split(';')[0]})});
})();
</script>"""


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site" / "media"
    out.mkdir(parents=True, exist_ok=True)
    runs = []
    with tempfile.TemporaryDirectory() as tmp:
        env = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": str(COLS), "XDG_DATA_HOME": tmp, "XDG_CONFIG_HOME": tmp,
               "PYTHONPATH": str(ROOT / "src")}
        env.pop("NO_COLOR", None)
        for args in VIEWS:
            cmd = [sys.executable, "-m", "vibewrapped", *args, "--demo"]
            text = subprocess.run(cmd, env=env, capture_output=True, text=True, check=True).stdout.rstrip("\n")
            runs.append((" ".join(["vibewrapped", *args]), text.split("\n")))
    rows = 1 + max(len(lines) for _, lines in runs)  # same window height for every command
    shots = []
    for command, lines in runs:
        prompt = f"\x1b[38;5;149m$\x1b[0m {command}"
        body = "\n".join([prompt, *lines] + [""] * (rows - 1 - len(lines)))
        console = Console(record=True, width=COLS, force_terminal=True, color_system="256", file=io.StringIO())
        console.print(Text.from_ansi(body))
        svg = window(console, "vibewrapped", rounded=False)  # a video frame can't have see-through corners
        w, h = (round(float(v)) for v in svg.split('viewBox="0 0 ', 1)[1].split('"', 1)[0].split())
        shots.append({"svg": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(),
                      "typed": len(command), "lines": len(lines), "w": w, "h": h})
    with tempfile.TemporaryDirectory() as tmp:
        page = PAGE.replace("__SHOTS__", json.dumps(shots)).replace("__BODY__", str(rows * LINE_H)).replace("__BG__", BG)
        for key, value in {"X0": X0, "Y0": Y0, "LINE": LINE_H, "COL": CHAR_W, "CW": COLS * CHAR_W}.items():
            page = page.replace(f"__{key}__", str(value))
        (Path(tmp) / "index.html").write_text(page, encoding="utf-8")
        video = record_page(Path(tmp), "index.html", out / "terminal.mp4", timeout=180)
    if not video:
        raise SystemExit("Couldn't record: needs Chrome, Edge or Chromium")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vf",
                    "fps=12,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out / "terminal.gif")], check=True)
    print("wrote", video, "and", out / "terminal.gif")


if __name__ == "__main__":
    main()

# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13"]
# ///
"""Record vibewrapped in a terminal, made-up data only: `vibewrapped` opens the menu, the arrow keys pick
Profile, which opens as its own page and scrolls; back to the menu, then Limits. Drawn frame by frame, as a
fixed-size terminal would show it.

    uv run scripts/terminal.py [OUT_DIR]      # default site/media

Writes terminal.mp4 and terminal.gif. Needs Chrome, Edge or Chromium, and ffmpeg for the GIF.
"""

import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.text import Text

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from vibewrapped import console as menu  # noqa: E402
from vibewrapped.render import Style  # noqa: E402
from vibewrapped.story import record_page  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from calm import BG, window  # noqa: E402

COLS, ROWS = 88, 26
SCALE = 1.5  # drawn larger than the terminal, so the text stays sharp on high-density screens
PROMPT = "\x1b[38;5;149m$\x1b[0m "
CURSOR = "\x1b[38;5;255m█\x1b[0m"

PAGE = """<!doctype html><meta charset="utf-8"><body style="margin:0;background:__BG__">
<canvas></canvas><script>
const FRAMES = __FRAMES__;  // [{svg, dur}], in order
const total = FRAMES.reduce((a, f) => a + f.dur, 0);
(async () => {
  const imgs = await Promise.all(FRAMES.map(f => { const i = new Image(); i.src = f.svg; return i.decode().then(() => i); }));
  const cv = document.querySelector('canvas'); cv.width = imgs[0].naturalWidth; cv.height = imgs[0].naturalHeight;
  const ctx = cv.getContext('2d');
  const draw = t => { let i = 0; while (i < FRAMES.length - 1 && t >= FRAMES[i].dur) { t -= FRAMES[i].dur; i++; }
    ctx.drawImage(imgs[i], 0, 0); };
  const type = ['video/mp4;codecs=avc1.42E01E', 'video/webm'].find(t => MediaRecorder.isTypeSupported(t));
  const rec = new MediaRecorder(cv.captureStream(30), {mimeType: type, videoBitsPerSecond: 8_000_000});
  const chunks = []; rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  const stopped = new Promise(r => rec.onstop = r);
  draw(0); rec.start(250);
  const t0 = performance.now();
  await new Promise(done => { const tick = () => {
    const t = (performance.now() - t0) / 1000; draw(Math.min(t, total - 0.001));
    t < total ? setTimeout(tick, 1000 / 30) : done(); }; tick(); });
  await new Promise(r => setTimeout(r, 200)); rec.stop(); await stopped;
  await fetch('/video', {method: 'POST', headers: {'Content-Type': type}, body: new Blob(chunks, {type: type.split(';')[0]})});
})();
</script>"""


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site" / "media"
    out.mkdir(parents=True, exist_ok=True)
    st = Style(True)
    frames: list[tuple[list[str], float]] = []  # (the lines on screen, seconds)

    def show(lines: list[str], dur: float):
        frames.append((lines[-ROWS:], dur))

    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, COLUMNS=str(COLS))
        os.environ.pop("NO_COLOR", None)
        pages = {label: menu.capture(["profile" if label == "How I work" else "limits", "--demo"], True)
                 for label in ("How I work", "Limits")}
        info = menu._info(Path(tmp) / "vibewrapped" / "demo.db")

    def screen(sel: int) -> list[str]:
        return menu.screen(st, menu.State(sel=sel), info, COLS).split("\n")

    def page(label: str, top: int) -> tuple[list[str], int]:
        body, frame = pages[label]
        text, top = menu.page(st, label, frame.get("subtitle", ""), body, top, COLS, ROWS)
        return text.split("\n"), top

    # The shell: a blinking cursor, then `vibewrapped` typed.
    for blink in range(3):
        show([PROMPT + (CURSOR if blink % 2 == 0 else "")], 0.4)
    word = "vibewrapped"
    for i in range(1, len(word) + 1):
        show([PROMPT + word[:i] + CURSOR], 0.07)
    show([PROMPT + word], 0.35)
    sel = 0
    show(screen(sel), 1.4)
    for label in ("How I work", "Limits"):
        target = next(i for i, m in enumerate(menu.MENU) if m[0] == label)
        while sel != target:  # the selection moves down, one key press at a time
            sel += 1
            show(screen(sel), 0.3)
        show(screen(sel), 0.6)
        lines, _ = page(label, 0)  # enter: the report opens as a page of its own
        show(lines, 2.6 if label == "How I work" else 4.6)
        if label == "How I work":  # scroll down through it, a line at a time, then a page
            top = 0
            for _ in range(14):
                lines, top = page(label, top + 1)
                show(lines, 0.09)
            show(lines, 1.2)
            lines, top = page(label, top + ROWS - 6)
            show(lines, 3.6)
            show(screen(sel), 0.7)  # back to the menu

    shots = []
    for lines, dur in frames:
        body = "\n".join(lines + [""] * (ROWS - len(lines)))
        con = Console(record=True, width=COLS, force_terminal=True, color_system="256", file=io.StringIO())
        con.print(Text.from_ansi(body), crop=True, overflow="crop", no_wrap=True)
        svg = window(con, "vibewrapped", rounded=False)  # a video frame can't have see-through corners
        w, h = (float(x) for x in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
        svg = svg.replace(f'width="{w:g}" height="{h:g}"', f'width="{w * SCALE:g}" height="{h * SCALE:g}"', 1)
        shots.append({"svg": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(), "dur": dur})
    with tempfile.TemporaryDirectory() as tmp:
        html = PAGE.replace("__FRAMES__", json.dumps(shots)).replace("__BG__", BG)
        (Path(tmp) / "index.html").write_text(html, encoding="utf-8")
        video = record_page(Path(tmp), "index.html", out / "terminal.mp4", timeout=240)
    if not video:
        raise SystemExit("Couldn't record: needs Chrome, Edge or Chromium")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vf",
                    "fps=12,scale=880:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out / "terminal.gif")], check=True)
    print(f"wrote {video} and {out / 'terminal.gif'} ({len(frames)} frames, {sum(d for _, d in frames):.0f}s)")


if __name__ == "__main__":
    main()

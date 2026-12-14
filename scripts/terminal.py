# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13"]
# ///
"""Record vibewrapped in a terminal, made-up data only, drawn frame by frame as a fixed-size terminal would
show it. One clip per part of the site:

    terminal      the app: the start screen, a search, the conversation at its message, then the overview
    keep          HUMAN.md: a line written in your own words, put in a section and saved
    cap-*         one screen each: how you work, voice, friction, limits, projects, the card
    wrapped-card  `vibewrapped wrapped` in the shell: the card it prints

    uv run scripts/terminal.py [OUT_DIR] [CLIP ...]      # default site/media, every clip

Writes CLIP.mp4 for each, and a GIF of `terminal` and `wrapped-card`. Needs Chrome, Edge or Chromium, and ffmpeg.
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
# every colour as the app means it, on a dark background, whatever this shell says: read when the app is imported
os.environ["COLORTERM"] = "truecolor"
for name in ("NO_COLOR", "COLORFGBG"):
    os.environ.pop(name, None)
from vibewrapped import console as menu  # noqa: E402
from vibewrapped.render import ACCENT, Style  # noqa: E402
from vibewrapped.story import record_page  # noqa: E402

sys.path.insert(0, str(ROOT / "scripts"))
from calm import BG, window  # noqa: E402

COLS, ROWS = 100, 30  # the app's clips; the screens in a grid use the smallest window it opens in, 80 × 24
SMALL = (80, 24)
SCALE = 1.5  # drawn larger than the terminal, so the text stays sharp on high-density screens
QUERY = "sqlite postgres"  # the made-up decision the site shows: garden-app, in Codex
MINE = "Three points at most, then ask."  # a line of HUMAN.md, as you would write it
PROMPT = "\x1b[38;2;115;239;247m$\x1b[0m "  # sky, like the command on the site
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


Frames = list[tuple[list[str], float]]  # (the lines on screen, seconds)
CAPS = {"cap-profile": "How I work", "cap-voice": "Voice", "cap-friction": "Friction", "cap-limits": "Limits",
        "cap-projects": "Projects", "cap-card": "Card"}


class Take:
    """The app on made-up data in a window of one size, and the frames kept of it."""

    def __init__(self, st: Style, db: Path, cols: int = COLS, rows: int = ROWS):
        self.st, self.cols, self.rows, self.frames = st, cols, rows, []
        self.app = menu.App(["--demo"], st, db)
        self.app.open_start()

    def show(self, lines: list[str], dur: float):
        self.frames.append((lines[-self.rows:], dur))

    def screen(self, dur: float, *keys: str):
        """Press the keys, let the app read what the screen needs, and keep the frame."""
        for key in keys:
            self.app.press(key)
        while todo := self.app.pending(self.cols, self.rows):
            self.app.fetch(todo)
        self.show(self.app.screen(self.cols, self.rows).split("\n"), dur)

    def ask(self, mode: str, prompt: str, said: str):
        """A line typed where the app asks for it: on the last line, over the screen."""
        lines = self.app.screen(self.cols, self.rows).split("\n")
        bar = self.st.on(ACCENT, 16, f" {mode} ", bold=True) + "  " + prompt
        for i in range(len(said) + 1):
            self.show(lines[:-1] + [bar + said[:i] + CURSOR], 0.5 if i == 0 else 0.07)
        self.show(lines[:-1] + [bar + said + CURSOR], 0.5)

    def type(self, word: str):
        """The shell: a blinking cursor, then the command typed."""
        for blink in range(3):
            self.show([PROMPT + (CURSOR if blink % 2 == 0 else "")], 0.4)
        for i in range(1, len(word) + 1):
            self.show([PROMPT + word[:i] + CURSOR], 0.07)
        self.show([PROMPT + word], 0.35)

    def to(self, item: str):
        """Quietly onto an item of the list on the left, before anything is kept."""
        self.app.press("enter")
        self.app.press("esc")
        while self.app.item()[0] != item:
            self.app.press("down")


def hero(t: Take):
    t.type("vibewrapped")
    t.screen(2.4)  # the app opens on its start screen
    t.screen(1.0, "enter")  # into Search: your recent conversations
    t.app.press("/")
    t.ask("SEARCH", "Search for (Enter alone: recent conversations): ", QUERY)
    t.app.find = menu.Find(query=QUERY, who=t.app.find.who, project=t.app.find.project)
    t.app.focus, t.app.top = "main", 0
    t.screen(2.8)  # what matched, newest first
    t.screen(5.0, "enter")  # the conversation, open at the decision and why
    t.screen(0.6, "esc")
    t.screen(0.5, "esc")
    while t.app.item()[0] != "Overview":  # down the list, one key press at a time
        t.screen(0.3, "down")
    t.screen(5.2)


def keep(t: Take):
    from vibewrapped import human

    t.to("HUMAN.md")
    t.screen(2.2)
    t.app.press("a")
    t.ask("HUMAN.MD", "Your line, in your own words: ", MINE)
    t.ask("HUMAN.MD", f"Section 1–{len(human.SECTIONS)} (Enter for “{human.OWN_WORDS}”): ", "1")
    assert t.app.rv is not None
    t.app.rv.add(human.SECTIONS[0], MINE)
    t.screen(2.6)
    t.screen(3.6, "w")  # saved: the file beside it
    t.screen(1.0)


def capability(item: str):
    def take(t: Take):
        t.to(item)
        t.screen(1.8)
        if item != "Card":  # into the pane, and down through it a line at a time
            t.screen(0.4, "enter")
            for _ in range(6):
                t.screen(0.15, "down")
        t.screen(3.0)
    return take


def wrapped_card(t: Take, tmp: str):
    """What `vibewrapped wrapped` prints in a terminal, from the command itself."""
    env = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": str(t.cols), "PYTHONPATH": str(ROOT / "src")}
    out = Path(tmp) / "slides"
    said = subprocess.run([sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--out",
                           str(out)], env=env, capture_output=True, text=True, check=True).stdout
    said = said.replace(str(out / "index.html"), "~/.local/share/vibewrapped/wrapped/2026/index.html")
    said = "\n".join(line for line in said.split("\n") if "starts on" not in line)  # the made-up year's first day
    t.type("vibewrapped wrapped")
    shown = [PROMPT + "vibewrapped wrapped"]
    for line in said.rstrip("\n").split("\n"):
        shown.append(line)
        t.show(list(shown), 0.06)
    t.show(shown + ["", PROMPT + CURSOR], 5.0)


def record(name: str, frames: Frames, cols: int, rows: int, out: Path, gif: bool):
    shots = []
    for lines, dur in frames:
        body = "\n".join(lines + [""] * (rows - len(lines)))
        con = Console(record=True, width=cols, force_terminal=True, color_system="truecolor", file=io.StringIO())
        con.print(Text.from_ansi(body), crop=True, overflow="crop", no_wrap=True)
        svg = window(con, "vibewrapped", rounded=False, soft=False)  # a video frame can't have see-through corners
        w, h = (float(x) for x in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', svg).groups())
        svg = svg.replace(f'width="{w:g}" height="{h:g}"', f'width="{w * SCALE:g}" height="{h * SCALE:g}"', 1)
        shots.append({"svg": "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode(), "dur": dur})
    with tempfile.TemporaryDirectory() as tmp:
        html = PAGE.replace("__FRAMES__", json.dumps(shots)).replace("__BG__", BG)
        (Path(tmp) / "index.html").write_text(html, encoding="utf-8")
        video = record_page(Path(tmp), "index.html", out / f"{name}.mp4", timeout=240)
    if not video:
        raise SystemExit("Couldn't record: needs Chrome, Edge or Chromium")
    if gif:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", video, "-vf",
                        "fps=12,scale=880:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
                        "[b][p]paletteuse=dither=none:diff_mode=rectangle", str(out / f"{name}.gif")], check=True)
    print(f"wrote {video}{' and a GIF' if gif else ''} ({len(frames)} frames, {sum(d for _, d in frames):.0f}s)")


def main() -> None:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "site" / "media"
    out.mkdir(parents=True, exist_ok=True)
    clips = {"terminal": (hero, (COLS, ROWS)), "keep": (keep, (COLS, ROWS)),
             **{name: (capability(item), SMALL) for name, item in CAPS.items()},
             "wrapped-card": (None, SMALL)}
    wanted = sys.argv[2:] or list(clips)
    st = Style(True)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(XDG_DATA_HOME=tmp, XDG_CONFIG_HOME=tmp, COLUMNS=str(COLS))
        db = Path(tmp) / "vibewrapped" / "demo.db"
        for name in wanted:
            take, (cols, rows) = clips[name]
            t = Take(st, db, cols, rows)
            wrapped_card(t, tmp) if take is None else take(t)
            record(name, t.frames, cols, rows, out, gif=name in ("terminal", "wrapped-card"))


if __name__ == "__main__":
    main()

"""Build the landing site's generated files from made-up data: videos, images, the logo and an example wrapped.

    uv run scripts/site.py

Writes site/media/, site/shots/, site/brand/ and site/wrapped/example/ (all git-ignored; deploy `site/` as it
is afterwards).
Needs Chrome, Edge or Chromium for the videos, and ffmpeg for the GIFs and stills.
"""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
sys.path.insert(0, str(ROOT / "src"))
from vibewrapped.story import find_chrome  # noqa: E402


def run(*args: str) -> None:
    subprocess.run(args, check=True, cwd=ROOT)


def main() -> None:
    media, shots, brand = SITE / "media", SITE / "shots", SITE / "brand"
    example = SITE / "wrapped" / "example"  # the page `vibewrapped wrapped` builds, to look at before installing anything
    for d in (SITE / "demo", SITE / "example", example, media, shots, brand):
        shutil.rmtree(d, ignore_errors=True)
    media.mkdir(parents=True)
    ff = ["ffmpeg", "-v", "error", "-y"]
    with tempfile.TemporaryDirectory() as tmp:
        run(sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--out", tmp)
        example.mkdir(parents=True)
        for f in ["index.html", *(p.name for p in Path(tmp).glob("slide-*.svg"))]:  # the slides: also on /wrapped
            shutil.copy(Path(tmp) / f, example / f)
    # The story as the page plays it: 9:16 on /wrapped, the wide carousel on the front page. Smaller than the
    # 12 Mbps the page records, and a poster on the ring of days while it loads.
    for fmt, name, width in (("story", "wrapped-story", 720), ("wide", "wrapped-wide", 1440)):
        with tempfile.TemporaryDirectory() as tmp:
            run(sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--video", fmt,
                "--out", tmp)
            recorded = next(Path(tmp).glob("*.mp4"))
            run(*ff, "-i", str(recorded), "-vf", f"scale={width}:-2", "-c:v", "libx264", "-crf", "26", "-preset",
                "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(media / f"{name}.mp4"))
        run(*ff, "-ss", "2", "-i", str(media / f"{name}.mp4"), "-frames:v", "1", "-q:v", "3",
            str(media / f"{name}.jpg"))
    # The link preview and the GitHub social preview (uploaded by hand in the repo settings), drawn at 2x
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("Needs Chrome, Edge or Chromium for the preview images")
    for name, size in (("og.png", "1200,630"), ("social.png", "1280,640")):
        run(chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
            f"--window-size={size}", f"--screenshot={media / name}", (ROOT / "scripts" / "og.html").as_uri())
    run("uv", "run", "scripts/terminal.py", str(media))  # the app in a terminal: the hero and a clip for each part
    run(*ff, "-ss", "3.5", "-i", str(media / "terminal.mp4"), "-frames:v", "1", "-q:v", "3",
        str(media / "terminal-poster.jpg"))  # the start screen, while the video loads
    for clip, at in [("keep", 2.2), ("wrapped-card", 8), *((f"cap-{c}", 2.2) for c in
                     ("profile", "voice", "friction", "limits", "projects", "card"))]:
        run(*ff, "-ss", str(at), "-i", str(media / f"{clip}.mp4"), "-frames:v", "1", "-q:v", "3",
            str(media / f"{clip}.jpg"))
    shutil.copytree(ROOT / "design" / "screenshots", shots)
    shutil.copytree(ROOT / "design" / "brand", brand)  # the logo, for the README
    print(f"built {', '.join(str(d.relative_to(ROOT)) for d in (media, shots, brand, example))}")


if __name__ == "__main__":
    main()

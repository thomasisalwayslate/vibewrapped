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
    with tempfile.TemporaryDirectory() as tmp:
        wrapped = [sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--out", tmp]
        for fmt in ("wide", "square", "story"):
            run(*wrapped, "--video", fmt)
            name = "vibewrapped.mp4" if fmt == "story" else f"vibewrapped-{fmt}.mp4"
            shutil.move(Path(tmp) / name, media / f"wrapped-{fmt}.mp4")
        example.mkdir(parents=True)
        shutil.copy(Path(tmp) / "index.html", example / "index.html")
    ff = ["ffmpeg", "-v", "error", "-y"]
    wide = str(media / "wrapped-wide.mp4")
    run(*ff, "-i", wide, "-vf", "fps=15,scale=960:-1:flags=lanczos,split[a][b];"
        "[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=none:diff_mode=rectangle",
        str(media / "wrapped-wide.gif"))
    run(*ff, "-ss", "6.6", "-i", wide, "-frames:v", "1", str(media / "poster.jpg"))
    run(*ff, "-ss", "2", "-i", str(media / "wrapped-story.mp4"), "-frames:v", "1", "-vf", "scale=640:-1", "-q:v", "3",
        str(media / "story-poster.jpg"))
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

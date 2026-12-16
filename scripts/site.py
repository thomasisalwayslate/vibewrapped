"""Build the landing site's generated files from made-up data: videos, images, the logo and an example wrapped.

    uv run scripts/site.py

Writes site/media/ (the video, a GIF for the README and previews), site/shots/, site/brand/ and
site/wrapped/example/ (all git-ignored; deploy `site/` as it is afterwards).
Needs Chrome, Edge or Chromium for the videos, and ffmpeg for the video and stills.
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
    for d in (example, media, shots, brand):
        shutil.rmtree(d, ignore_errors=True)
    media.mkdir(parents=True)
    example.mkdir(parents=True)
    ff = ["ffmpeg", "-v", "error", "-y"]
    video, still, gif = media / "wrapped-story.mp4", media / "wrapped-story.jpg", media / "wrapped-story.gif"
    with tempfile.TemporaryDirectory() as tmp:
        run(sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--video", "--out", tmp)
        for f in ["index.html", *(p.name for p in Path(tmp).glob("slide-*.svg"))]:  # the slides: also on the homepage
            shutil.copy(Path(tmp) / f, example / f)
        # The portrait animation for the homepage, at the story's 60 fps.
        run(*ff, "-i", str(Path(tmp) / "vibewrapped.mp4"), "-vf", "scale=720:-2", "-c:v", "libx264", "-crf", "26",
            "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(video))
        # The README can't play a video, so it shows this GIF from after the blank first second: 30 fps, and few
        # enough colours (the slides use a handful) that none need dithering, which keeps the text sharp.
        run(*ff, "-ss", "1.5", "-i", str(Path(tmp) / "vibewrapped.mp4"), "-vf",
            "fps=30,scale=480:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=64:stats_mode=diff[p];"
            "[b][p]paletteuse=dither=none:diff_mode=rectangle", "-loop", "0", str(gif))
    run(*ff, "-ss", "2", "-i", str(video), "-frames:v", "1", "-q:v", "3", str(still))
    # The link preview and the GitHub social preview (uploaded by hand in the repo settings), drawn at 2x
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("Needs Chrome, Edge or Chromium for the preview images")
    for name, size in (("og.png", "1200,630"), ("social.png", "1280,640")):
        run(chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
            f"--window-size={size}", f"--screenshot={media / name}", (ROOT / "scripts" / "og.html").as_uri())
    shutil.copytree(ROOT / "design" / "screenshots", shots)
    shutil.copytree(ROOT / "design" / "brand", brand)  # the logo, for the README
    print(f"built {', '.join(str(d.relative_to(ROOT)) for d in (media, shots, brand, example))}")


if __name__ == "__main__":
    main()

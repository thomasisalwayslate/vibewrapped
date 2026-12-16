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
    for d in (SITE / "demo", SITE / "example", example, media, shots, brand):
        shutil.rmtree(d, ignore_errors=True)
    media.mkdir(parents=True)
    ff = ["ffmpeg", "-v", "error", "-y"]
    with tempfile.TemporaryDirectory() as tmp:
        run(sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--out", tmp)
        example.mkdir(parents=True)
        for f in ["index.html", *(p.name for p in Path(tmp).glob("slide-*.svg"))]:  # the slides: also on the homepage
            shutil.copy(Path(tmp) / f, example / f)
    # The portrait animation for the homepage.
    for fmt, name, width in (("story", "wrapped-story", 720),):
        with tempfile.TemporaryDirectory() as tmp:
            run(sys.executable, "-m", "vibewrapped", "--demo", "wrapped", "--year", "--no-open", "--video", fmt,
                "--out", tmp)
            recorded = next(Path(tmp).glob("*.mp4"))
            run(*ff, "-i", str(recorded), "-vf", f"scale={width}:-2", "-c:v", "libx264", "-crf", "26", "-preset",
                "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an", str(media / f"{name}.mp4"))
        run(*ff, "-ss", "2", "-i", str(media / f"{name}.mp4"), "-frames:v", "1", "-q:v", "3",
            str(media / f"{name}.jpg"))
        # The README can't play a video, so it shows this GIF, starting after the blank first second.
        run(*ff, "-ss", "1.5", "-i", str(media / f"{name}.mp4"), "-vf",
            "fps=12,scale=360:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", "-loop", "0", str(media / f"{name}.gif"))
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

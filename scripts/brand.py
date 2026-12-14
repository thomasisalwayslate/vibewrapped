"""Write the logo files in the site's look: the name in bold, then the blue › the app prints after it.

    uv run scripts/brand.py

design/brand/: wordmark.svg (see-through, for light backgrounds), wordmark-on-black.svg (for the README, which
GitHub shows light or dark), icon.svg; .claude-plugin/icon.png (1024 px, needs Chrome, Edge or Chromium). The
website's favicon is the same icon, inlined in each page. The wordmark is text, drawn in the viewer's own
system font when Inter Tight isn't installed, as on the website; the app's own half-block wordmark is apart.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from vibewrapped.story import find_chrome  # noqa: E402

BLACK, WHITE, DEEP, BLUE = "#0A0A0A", "#FFFFFF", "#3B5DC9", "#41A6F6"
FONT = "'Inter Tight','Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"


def wordmark(ink: str, accent: str, bg: str | None = None) -> str:
    w, h, pad = (490, 140, 40) if bg else (420, 60, 0)
    back = f'<rect width="{w}" height="{h}" rx="24" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" role="img" '
            f'aria-label="vibewrapped">{back}<text x="{pad}" y="{h / 2 + 18:g}" font-family="{FONT}" font-size="64" '
            f'font-weight="700" letter-spacing="-2.9" fill="{ink}">vibewrapped<tspan dx="12" font-weight="500" '
            f'fill="{accent}">›</tspan></text></svg>')


def icon(size: int, radius: bool = True) -> str:
    rx = ' rx="14"' if radius else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}">'
            f'<rect width="64" height="64"{rx} fill="{BLACK}"/><path d="M25 19l13 13-13 13" fill="none" '
            f'stroke="{BLUE}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/></svg>')


def main() -> None:
    out = ROOT / "design" / "brand"
    out.mkdir(parents=True, exist_ok=True)
    (out / "wordmark.svg").write_text(wordmark(BLACK, DEEP) + "\n")
    (out / "wordmark-on-black.svg").write_text(wordmark(WHITE, BLUE, BLACK) + "\n")
    (out / "icon.svg").write_text(icon(512) + "\n")
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("wrote the SVGs; the plugin icon needs Chrome, Edge or Chromium")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "icon.html"
        page.write_text('<!doctype html><body style="margin:0;background:#000">' + icon(1024, radius=False))
        subprocess.run([chrome, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--window-size=1024,1024", f"--screenshot={ROOT / '.claude-plugin' / 'icon.png'}", page.as_uri()],
                       check=True, capture_output=True)
    print(f"wrote {out}/*.svg and .claude-plugin/icon.png")


if __name__ == "__main__":
    main()

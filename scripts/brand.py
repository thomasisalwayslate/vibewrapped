"""Write the logo files from the half-block letters in src/vibewrapped/brand.py.

    uv run scripts/brand.py

design/brand/: wordmark.svg (on black and see-through), icon.svg; .claude-plugin/icon.png (1024 px, needs
Chrome, Edge or Chromium). The website's favicon is the same icon, inlined in site/index.html.
"""

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from vibewrapped import brand  # noqa: E402
from vibewrapped.story import find_chrome  # noqa: E402


def main() -> None:
    out = ROOT / "design" / "brand"
    out.mkdir(parents=True, exist_ok=True)
    (out / "wordmark.svg").write_text(brand.svg(cw=12, ch=20) + "\n")
    (out / "wordmark-on-black.svg").write_text(brand.svg(cw=12, ch=20, pad=40, bg=brand.BLACK) + "\n")
    (out / "icon.svg").write_text(brand.icon(512) + "\n")
    chrome = find_chrome()
    if not chrome:
        raise SystemExit("wrote the SVGs; the plugin icon needs Chrome, Edge or Chromium")
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "icon.html"
        page.write_text('<!doctype html><body style="margin:0;background:#000">' + brand.icon(1024, radius=0))
        subprocess.run([chrome, "--headless=new", "--hide-scrollbars", "--force-device-scale-factor=1",
                        "--window-size=1024,1024", f"--screenshot={ROOT / '.claude-plugin' / 'icon.png'}", page.as_uri()],
                       check=True, capture_output=True)
    print(f"wrote {out}/*.svg and .claude-plugin/icon.png")


if __name__ == "__main__":
    main()

# /// script
# requires-python = ">=3.12"
# dependencies = ["rich>=13"]
# ///
"""Render the screenshots the README and the site use, from demo data (never real history).

    uv run scripts/screenshots.py
"""

import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.console import Console
from rich.text import Text

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "design" / "screenshots"
sys.path.insert(0, str(ROOT / "scripts"))
from calm import window  # noqa: E402

VIEWS = {"limits": ["limits", "--year"], "friction": ["friction"], "profile": ["profile"], "voice": ["voice"]}
VIEWS |= {f"card-{s}": ["card", "--style", s] for s in ("character", "receipt", "tiles", "heatmap")}

OUT.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory() as tmp:
    env = {**os.environ, "FORCE_COLOR": "1", "COLUMNS": "100", "XDG_DATA_HOME": tmp, "XDG_CONFIG_HOME": tmp}
    env.pop("NO_COLOR", None)
    for name, args in VIEWS.items():
        cmd = [sys.executable, "-m", "vibewrapped", *args, "--demo"]
        out = subprocess.run(cmd, env={**env, "PYTHONPATH": str(ROOT / "src")}, capture_output=True, text=True, check=True).stdout
        out = out.strip("\n")  # the report's own header names it: no prompt line, no title bar command
        w = 100 if not name.startswith("card") else max(len(Text.from_ansi(ln).plain) for ln in out.splitlines()) + 2
        console = Console(record=True, width=w, force_terminal=True, color_system="256", file=io.StringIO())
        console.print(Text.from_ansi(out))
        svg = window(console, "vibewrapped")
        (OUT / f"{name}.svg").write_text(svg, encoding="utf-8")
        print("wrote", OUT / f"{name}.svg")

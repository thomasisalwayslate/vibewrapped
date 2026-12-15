"""vibewrapped: see how you work with AI, from the logs your tools already keep."""

import os
import re
import shutil
import sys
from functools import cache

__version__ = "0.5.0"
NAME = "vibewrapped"
REPO = "github.com/thomasisalwayslate/vibewrapped"
SITE = "vibewrapped.alt8.app"  # what a shared card points to
CREDIT = "made by thomasisalwayslate · © 2026 · MIT licence"
COMMANDS = ("card", "doctor", "friction", "help", "human", "index", "limits", "profile", "projects", "search", "show",
            "skill", "sources", "sql", "stats", "voice", "wrapped")


@cache
def command() -> str:
    """What this person types to run the program again. Started through `uvx` and not installed, a bare
    `vibewrapped` would be "command not found", so the next step has to say `uvx vibewrapped`."""
    if not os.environ.get("UV"):  # uv sets this for what it runs; without it the program is on the PATH
        return NAME
    venv = os.environ.get("VIRTUAL_ENV")
    if venv and os.path.realpath(venv) == os.path.realpath(sys.prefix):
        return NAME  # `uv run` in a project, or an activated environment: the command is there to type
    here = os.path.realpath(os.path.dirname(sys.executable))  # uvx puts its throwaway copy first on the PATH
    rest = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep) if p and os.path.realpath(p) != here)
    return NAME if shutil.which(NAME, path=rest) else f"uvx {NAME}"


_TYPED = re.compile(rf"(?<![\w./@-])(?<!my ){NAME}(?= (?:{'|'.join(COMMANDS)})\b)")
_demo = False


def demo_mode(on: bool) -> None:
    """Set for a run on made-up data: every command it suggests then keeps `--demo`, so following one never reads,
    or indexes, the person's real history."""
    global _demo
    _demo = on


def prefix() -> str:
    """How a suggested command starts: the program as this person runs it, and `--demo` in a demo."""
    return command() + (" --demo" if _demo else "")


def typed(text: str) -> str:
    """`text` with each command it tells the person to run written the way they run this program."""
    how = prefix()
    return text if how == NAME else _TYPED.sub(how, text)

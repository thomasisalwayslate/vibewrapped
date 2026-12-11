"""The interactive console (`vibewrapped` on its own, in a terminal) and `vibewrapped help`.

The console is a menu you move through with the arrow keys: pick a report, change the period with
left and right, press enter to run it, then come back. It uses only the standard library (termios on
macOS and Linux, msvcrt on Windows). Piped or run by an agent, `vibewrapped` prints the overview instead.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from . import CREDIT, REPO, __version__
from .render import Style, fit

# The wordmark in half-block letters, three rows tall; each letter gets one of the soft colours.
LETTERS = {
    "v": ["▄  ▄", "█  █", "▀▄▄▀"], "i": ["▀", "█", "█"], "b": ["█▄▄▄", "█  █", "█▄▄█"],
    "e": ["▄▄▄▄", "█▄▄█", "█▄▄▄"], "w": ["▄   ▄", "█ ▄ █", "▀▄▀▄▀"], "r": ["▄▄▄", "█  ", "█  "],
    "a": ["▄▄▄▄", "▄▄▄█", "█▄▄█"], "p": ["▄▄▄▄", "█▄▄█", "█   "], "d": ["▄▄▄█", "█  █", "█▄▄█"],
}
SOFT = [151, 110, 183, 216]  # sage, mist, lilac, apricot in the 256-colour palette


def banner(st: Style, word: str = "vibewrapped") -> list[str]:
    rows = ["", "", ""]
    for i, ch in enumerate(word):
        for r in range(3):
            rows[r] += ("" if i == 0 else " ") + st.fg(SOFT[i % len(SOFT)], LETTERS[ch][r])
    return rows


HELP = [
    ("Start here", [
        ("vibewrapped", "open the menu and pick a report with the arrow keys"),
        ("vibewrapped profile", "how you work, how an AI should adapt, and what changed"),
        ("vibewrapped doctor", "which AI tools were found, and what to fix"),
    ]),
    ("For your agents", [
        ("vibewrapped profile --write", "save your profile for every agent to read"),
        ("vibewrapped voice --write", "how you write, so an AI can write in your name"),
        ("vibewrapped friction --project NAME", "what you keep correcting in one project"),
        ("vibewrapped skill install", "let your agents ask about your history"),
    ]),
    ("Reports", [
        ("vibewrapped stats", "your overview: activity, streaks, tools, models, tokens"),
        ("vibewrapped limits", "where usage limits, context and errors slow you down"),
        ("vibewrapped friction", "what you correct, interrupt and reject"),
        ("vibewrapped projects", "where your hours go"),
    ]),
    ("Share", [
        ("vibewrapped wrapped", "your story as slides; add --video for an MP4"),
        ("vibewrapped card", "a summary with no project names or prompts"),
    ]),
    ("Your history", [
        ("vibewrapped search QUERY", "find anything you or an AI said"),
        ("vibewrapped show SESSION", "read part of a past conversation"),
        ('vibewrapped sql "SELECT …"', "query the index directly, read-only"),
    ]),
    ("Setup", [
        ("vibewrapped sources", "which tools were found, and where"),
        ("vibewrapped index", "rebuild the index now"),
        ("vibewrapped help COMMAND", "every option of one command"),
    ]),
]


def help_text(st: Style) -> str:
    out = ["", f"  {st.accent('vibewrapped')} {st.dim(__version__)}  teach every AI how you work", ""]
    w = max(len(cmd) for _, rows in HELP for cmd, _ in rows) + 3
    for group, rows in HELP:
        out.append(f"  {st.bold(group)}")
        for cmd, what in rows:
            out.append(f"    {cmd.ljust(w)}{st.dim(what)}")
        out.append("")
    out += [f"  Every report takes {st.bold('--today')}, {st.bold('--week')}, {st.bold('--month')}, "
            f"{st.bold('--year')}, {st.bold('--days N')} or {st.bold('--all')}.",
            f"  Add {st.bold('--demo')} to try anything on made-up data, and {st.bold('--json')} for agents and scripts.",
            "  Everything stays on this computer: logs are only read, never changed or sent.", "",
            "  " + st.dim(f"{CREDIT} · {REPO}"), ""]
    return fit("\n".join(out))


# The menu: label, what it does, and the command it runs (None = quit). Reports take the period.
MENU = [
    ("Overview", "your activity, streaks, tools and tokens", ["stats"]),
    ("Profile", "how you work, and what changed since last month", ["profile"]),
    ("Save my profile", "write profile.md for your agents to read", ["profile", "--write"]),
    ("Friction", "what you keep correcting", ["friction"]),
    ("Limits", "where usage limits slow you down", ["limits"]),
    ("Projects", "where your hours go", ["projects"]),
    ("Voice", "how you write, so an AI can write like you", ["voice"]),
    ("Wrapped", "your story as slides to share", ["wrapped"]),
    ("Search", "find anything you or an AI said", ["search"]),
    ("Doctor", "which tools were found, and what to fix", ["doctor"]),
    ("Help", "every command", ["help"]),
    ("Quit", "", None),
]
REPORTS = {"stats", "profile", "friction", "limits", "projects", "voice", "wrapped"}
PERIODS = [(None, "each report's own period"), ("today", "today"), ("week", "the last 7 days"),
           ("month", "the last 30 days"), ("year", "the last 365 days"), ("all", "all time")]


@dataclass
class State:
    sel: int = 0
    period: int = 0


def step(s: State, key: str) -> tuple[State, str | None]:
    """One key press: the new state, and 'run' or 'quit' when something should happen."""
    n = len(MENU)
    if key in ("up", "k"):
        return State((s.sel - 1) % n, s.period), None
    if key in ("down", "j", "tab"):
        return State((s.sel + 1) % n, s.period), None
    if key in ("left", "h"):
        return State(s.sel, (s.period - 1) % len(PERIODS)), None
    if key in ("right", "l"):
        return State(s.sel, (s.period + 1) % len(PERIODS)), None
    if key in ("q", "esc", "ctrl-c", "ctrl-d"):
        return s, "quit"
    if key.isdigit() and 1 <= int(key) <= min(n, 9):
        s = State(int(key) - 1, s.period)
        key = "enter"
    if key in ("enter", " "):
        return s, "quit" if MENU[s.sel][2] is None else "run"
    return s, None


def argv_for(s: State, flags: list[str], query: str | None = None) -> list[str]:
    cmd = list(MENU[s.sel][2] or [])
    period = PERIODS[s.period][0]
    if cmd and cmd[0] in REPORTS and period:
        cmd.append(f"--{period}")
    if cmd and cmd[0] == "search" and query:
        cmd += query.split()
    return cmd + flags


def screen(st: Style, s: State, info: str, cols: int) -> str:
    out = [""]
    out += ["  " + r for r in banner(st)] if cols >= 56 else ["  " + st.bold("vibewrapped")]
    out += ["", "  " + st.dim(info), ""]
    w = max(len(label) for label, _, _ in MENU) + 3
    for i, (label, what, _) in enumerate(MENU):
        what = what if cols >= 64 else ""  # narrow terminals: labels only
        if i == s.sel:
            out.append(f"  {st.accent('❯')} {st.bold(label.ljust(w))}{what}")
        else:
            out.append(f"    {label.ljust(w)}{st.dim(what)}")
    out += ["", f"  {st.dim('period')}  {st.accent('◂')} {PERIODS[s.period][1]} {st.accent('▸')}", "",
            "  " + st.dim("↑↓ choose · ←→ period · enter run · q quit"), "",
            "  " + st.dim(CREDIT)]
    return fit("\n".join(out), cols)


def read_key() -> str:
    """One key press, as a name: up, down, left, right, enter, esc, ctrl-c, or the character."""
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down", "K": "left", "M": "right"}.get(msvcrt.getwch(), "")
        return {"\r": "enter", "\x1b": "esc", "\x03": "ctrl-c", "\t": "tab"}.get(ch, ch)
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = os.read(fd, 1).decode(errors="ignore")
        if ch == "\x1b":
            if not select.select([fd], [], [], 0.05)[0]:
                return "esc"
            seq = os.read(fd, 2).decode(errors="ignore")
            return {"[A": "up", "[B": "down", "[C": "right", "[D": "left",
                    "OA": "up", "OB": "down", "OC": "right", "OD": "left"}.get(seq, "")
        return {"\r": "enter", "\n": "enter", "\x03": "ctrl-c", "\x04": "ctrl-d", "\t": "tab"}.get(ch, ch)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def _info(db: Path, demo: bool) -> str:
    """The line under the wordmark: version, and how much is indexed."""
    import sqlite3

    if demo:
        return f"teach every AI how you work · {__version__} · demo data"
    if not db.exists():
        return f"teach every AI how you work · {__version__} · the first report reads your history (about a minute)"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        n, tools = con.execute("SELECT count(*), count(DISTINCT source) FROM sessions WHERE kind = 'main'").fetchone()
        con.close()
    except sqlite3.Error:
        return f"teach every AI how you work · {__version__}"
    return f"teach every AI how you work · {__version__} · {n:,} sessions from {tools} tool{'s' if tools != 1 else ''}"


def run(flags: list[str], st: Style, db: Path, demo: bool) -> None:
    """The menu loop. Reports print on the normal screen, so they stay in your scrollback."""
    from . import cli

    if os.name == "nt":
        os.system("")  # a constant empty command: the documented way to turn on escape codes in the Windows console
    out = sys.stdout
    s, info = State(), _info(db, demo)

    def enter():
        out.write("\x1b[?1049h\x1b[?25l")

    def leave():
        out.write("\x1b[?25h\x1b[?1049l")
        out.flush()

    enter()
    try:
        while True:
            cols = os.get_terminal_size().columns if out.isatty() else 80
            out.write("\x1b[H\x1b[2J" + screen(st, s, info, cols).replace("\n", "\r\n"))
            out.flush()
            s, action = step(s, read_key())
            if action == "quit":
                return
            if action != "run":
                continue
            leave()
            query = None
            if MENU[s.sel][2] == ["search"]:
                try:
                    query = input("\n  Search for: ").strip()
                except (EOFError, KeyboardInterrupt):
                    query = ""
            if MENU[s.sel][2] != ["search"] or query:
                argv = argv_for(s, flags, query)
                print("\n  " + st.dim("$ vibewrapped " + " ".join(argv)))
                try:
                    cli.main(argv)
                except SystemExit as e:
                    if e.code not in (None, 0):
                        print(f"  {e.code}")
                except KeyboardInterrupt:
                    print()
            out.write("\n  " + st.dim("enter: back to the menu · q: quit") + " ")
            out.flush()
            if read_key() in ("q", "esc", "ctrl-c", "ctrl-d"):
                print()
                return
            info = _info(db, demo)
            enter()
    finally:
        leave()

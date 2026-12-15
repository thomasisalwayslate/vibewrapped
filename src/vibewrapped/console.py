"""The interactive console (`vibewrapped` on its own, in a terminal) and `vibewrapped help`.

The console is one screen: a list on the left, what you chose beside it, and the keys that work on the last
line. Arrows move through the list, left and right change the period, enter or tab goes into the pane. Its
screens are drawn in panes.py; this module reads keys, reads the index and keeps what it read. It uses only
the standard library (termios on macOS and Linux, msvcrt on Windows). Piped or run by an agent,
`vibewrapped` prints the overview instead.
"""

from __future__ import annotations

import os
import signal
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import CREDIT, NAME, REPO, __version__, command, demo_mode, panes, prefix, render, typed
from .render import ACCENT, Style, vlen

if TYPE_CHECKING:
    from .human_ui import Draft


HELP = [
    ("Start here", [
        ("vibewrapped", "open the app and pick with the arrow keys"),
        ("vibewrapped --demo", "the same on made-up data, before it reads your history"),
        ("vibewrapped doctor", "which AI tools were found, and what to fix"),
    ]),
    ("Your history", [
        ("vibewrapped search WORDS", "find what you or an AI said; --me, --ai, --project, --week"),
        ("vibewrapped search", "with no words: your recent conversations"),
        ("vibewrapped show SESSION [MSG]", "read a conversation around one message; --full for all"),
        ('vibewrapped sql "SELECT …"', "query the index directly, read-only"),
    ]),
    ("What stays", [
        ("vibewrapped keep", "keep conversations after their tool deletes them; on, off"),
        ("vibewrapped forget SESSION", "remove one for good and never read it again; --dry-run"),
        ("vibewrapped exclude PROJECT", "leave a whole project out; --remove reads it again"),
    ]),
    ("How you work", [
        ("vibewrapped profile", "how you write, when you work and how you steer, counted"),
        ("vibewrapped friction", "what you correct, interrupt and reject, and where"),
        ("vibewrapped friction --project NAME", "the same for one project"),
        ("vibewrapped voice --write", "how you write, measured, for anything written in your name"),
        ("vibewrapped human", "your HUMAN.md: how to work with you, in your own words"),
        ("vibewrapped human --connect", "hand it to Claude Code, Codex, Cursor and others"),
    ]),
    ("Your activity", [
        ("vibewrapped stats", "your overview: activity, streaks, tools, models, tokens"),
        ("vibewrapped limits", "where usage limits, context and errors slow you down"),
        ("vibewrapped projects", "where your hours go, per project"),
    ]),
    ("Wrapped", [
        ("vibewrapped wrapped", "your year as slides to share; --year 2025, --video"),
        ("vibewrapped card", "the same as a card, with no project names or prompts"),
    ]),
    ("Setup", [
        ("vibewrapped skill install", "let your agents search and read your history"),
        ("vibewrapped sources", "which tools were found, and where"),
        ("vibewrapped index", "rebuild the index now"),
        ("vibewrapped help COMMAND", "every option of one command"),
    ]),
]


def help_text(st: Style) -> str:
    out = render.header(st, "help", f"{__version__} · find what you said to AI")
    how = prefix()  # `uvx vibewrapped` for someone who has not installed it; `--demo` kept in a demo
    w = max(len(cmd) for _, rows in HELP for cmd, _ in rows) + len(how) - len(NAME) + 3
    for group, rows in HELP:
        out += render.section(st, group)
        out += [f"    {(how + cmd[len(NAME):]).ljust(w)}{st.dim(what)}" for cmd, what in rows if cmd != f"{NAME} --demo"
                or how == command()]
    out += render.section(st, "Options")
    out += render.rows(st, [("Period", "--today, --week, --month, --year [YYYY], --days N or --all"),
                            ("One tool or project", "--source NAME, --project NAME"),
                            ("For agents", "--json"), ("No colour", "--no-color, or set NO_COLOR")], label_w=22)
    if how != NAME:
        out += ["", "  " + st.dim(f"To type `{NAME}` without uvx: uv tool install {NAME}")]
    out += ["", "  Everything stays on this computer: your logs are only read, never changed or sent.",
            "", "  " + st.dim(f"{CREDIT} · {REPO}")]
    return render.done(out)


# The list, in three groups: label, what it does, and the command it runs. Reports take the period.
# Search comes first: finding what was said is what everything else here is counted from.
GROUPS = [
    ("History", [
        ("Search", "find what you or an AI said, and read it where it was said", ["search"]),
    ]),
    ("You", [
        ("How I work", "how you write, when you work and how you steer, counted", ["profile"]),
        ("Friction", "what you keep correcting, with where each was said", ["friction"]),
        ("Voice", "how you write, measured, for anything written in your name", ["voice"]),
        ("HUMAN.md", "what every AI should know about you, in your own words", ["human"]),
    ]),
    ("Activity", [
        ("Overview", "your activity, streaks, tools and tokens", ["stats"]),
        ("Limits", "where usage limits slow you down", ["limits"]),
        ("Projects", "where your hours go, per project", ["projects"]),
        ("Your Wrapped", "your year with AI, as slides to share", ["wrapped"]),
        ("Card", "the same, as a card for your terminal", ["card", "--style", "character"]),
    ]),
]
MENU = [item for _, items in GROUPS for item in items]
KEYS = {"?": ("Help", ["help"]), "d": ("Doctor", ["doctor"])}  # not in the list: one key each
REPORTS = {"stats", "profile", "friction", "limits", "projects", "voice", "wrapped", "card"}
NEXT = {"profile", "friction"}  # reports you may want to write a line after: m opens HUMAN.md from the pane
# "default" is each report's own period (a year of activity, a month of limits, all of it for a search); the
# pane's title says which.
PERIODS = [(None, "default"), ("today", "today"), ("week", "last 7 days"), ("month", "last 30 days"),
           ("year", "this year"), ("all", "all time")]
WAITS = {"wrapped": ["Your year with AI, as slides to share.", "enter builds them and opens them in your browser.",
                     "No project names and no prompts are on them."]}
WHO = [("all", "you and the AI"), ("me", "only you"), ("ai", "only the AI")]  # whose words a search looks in


@dataclass
class Find:
    """The search screen: what was asked, how it is narrowed, the row you are on, and the conversation you
    opened from it."""
    query: str = ""  # nothing asked: your recent conversations
    who: int = 0
    project: str = ""
    at: int = 0
    open: tuple[str, int] | None = None  # the session and the message being read
    mark: bool = True  # whether that message is one you came for (a match), or just where reading starts
    before: int = 3  # how many messages around it are shown
    after: int = 8
    placed: bool = False  # whether the conversation was scrolled to its message yet
    note: str = ""  # what the last copy said


@dataclass
class State:
    sel: int = 0
    period: int = 0


def step(s: State, key: str) -> tuple[State, str | None]:
    """One key press: the new state, and what should happen: 'run' (the chosen item), 'help', 'doctor' or 'quit'."""
    n = len(MENU)
    if key in ("up", "k"):
        return State((s.sel - 1) % n, s.period), None
    if key in ("down", "j"):
        return State((s.sel + 1) % n, s.period), None
    if key in ("left", "h"):
        return State(s.sel, (s.period - 1) % len(PERIODS)), None
    if key in ("right", "l"):
        return State(s.sel, (s.period + 1) % len(PERIODS)), None
    if key in ("q", "esc", "ctrl-c", "ctrl-d"):
        return s, "quit"
    if key in KEYS:
        return s, KEYS[key][0].lower()
    if key.isdigit() and 1 <= int(key) <= min(n, 9):
        return State(int(key) - 1, s.period), "run"
    if key in ("enter", " ", "tab"):
        return s, "run"
    return s, None


def argv_for(s: State, flags: list[str], query: str | None = None, cmd: list[str] | None = None) -> list[str]:
    cmd = list(MENU[s.sel][2] if cmd is None else cmd)
    period = PERIODS[s.period][0]
    if cmd and cmd[0] in REPORTS and period:
        cmd.append(f"--{period}")
    if cmd and cmd[0] == "search" and query:
        cmd += query.split()
    return cmd + flags


MAX_COPY = 20_000  # characters of one message that `c` puts on the clipboard


def copy_text(text: str) -> bool:
    """Put text on the clipboard with what this computer has for it. False when there is nothing to do it with."""
    import shutil
    import subprocess

    tools = [["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"],
             ["clip.exe"], ["clip"]]
    env = {**os.environ, "LC_CTYPE": "UTF-8"}  # without a locale, pbcopy reads the bytes as Mac Roman
    for tool in tools:
        if shutil.which(tool[0]):
            try:
                subprocess.run(tool, input=text.encode(), check=True, timeout=3, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=env if tool[0] == "pbcopy" else None)
                return True
            except (OSError, subprocess.SubprocessError):
                continue
    return False


def _ends(left: str, right: str, cols: int) -> str:
    """One line with text at both ends; the right end goes when there's no room for it."""
    gap = cols - 2 - vlen(left) - vlen(right)
    return left + (" " * gap + right if right and gap >= 2 else "")


def keys(st: Style, pairs: list[tuple[str, str]]) -> str:
    """The keys at the foot of every screen: the key in the text colour, what it does in grey."""
    return st.dim(" · ").join(f"{k} {st.dim(what)}" for k, what in pairs)


SAYS = "Find what you said to AI. Pick up where you left off."


def start_choices(found: list[str] | None, year: int) -> list[tuple[str, str, str]]:
    """The ways in from the start screen: the label, what it is, and where it leads (a screen of the list, or
    'demo' or 'doctor'). `found` is the tools with history on a first run, and None after it."""
    if found is None:
        return [("Search", "find what you or an AI said", "Search"),
                ("How I work", "your habits with AI, counted", "How I work"),
                ("Overview", "activity, tools and limits", "Overview"),
                ("Your Wrapped", "your year, as slides to share", "Your Wrapped")]
    if found:
        return [("Search what I and my AI said", "", "Search"), ("See how I work with AI, in numbers", "", "How I work"),
                ("Explore with made-up data first", "", "demo"), (f"See my {year} Wrapped", "", "Your Wrapped")]
    return [("Explore with made-up data", "", "demo"), ("See where it looked", "", "doctor")]


def title(st: Style, name: str, sub: str, cols: int) -> list[str]:
    """The top of a screen that asks you things line by line: where you are, and what you are looking at."""
    return ["", _ends("  " + st.bold("vibewrapped") + st.dim("  ›  ") + st.bold(name), st.dim(sub), cols), ""]


class _Resized(Exception):
    pass


_waiting = False  # true only while read_key waits for a key: the one moment a resize may interrupt


def _on_resize(*_) -> None:
    if _waiting:
        raise _Resized


def read_key() -> str:
    """One key press, as a name: up, down, left, right, pgup, pgdn, home, end, enter, esc, backspace,
    ctrl-c, ctrl-d, tab, or the character itself. 'resize' when the window changed size while it waited."""
    global _waiting
    if os.name == "nt":
        import msvcrt

        ch = msvcrt.getwch()
        if ch in ("\x00", "\xe0"):
            return {"H": "up", "P": "down", "K": "left", "M": "right", "I": "pgup", "Q": "pgdn",
                    "G": "home", "O": "end"}.get(msvcrt.getwch(), "")
        return {"\r": "enter", "\x1b": "esc", "\x03": "ctrl-c", "\t": "tab", "\x08": "backspace"}.get(ch, ch)
    import select
    import termios
    import tty

    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        _waiting = True
        try:
            ch = os.read(fd, 1).decode(errors="ignore")
        finally:
            _waiting = False
        if ch == "\x1b":
            seq = ""
            while len(seq) < 6 and select.select([fd], [], [], 0.03)[0]:
                seq += os.read(fd, 1).decode(errors="ignore")
                if seq[-1:].isalpha() or seq[-1:] == "~":
                    break
            if not seq:
                return "esc"
            return {"[A": "up", "[B": "down", "[C": "right", "[D": "left", "OA": "up", "OB": "down", "OC": "right",
                    "OD": "left", "[5~": "pgup", "[6~": "pgdn", "[H": "home", "[F": "end", "OH": "home", "OF": "end",
                    "[1~": "home", "[4~": "end"}.get(seq, "")
        return {"\r": "enter", "\n": "enter", "\x03": "ctrl-c", "\x04": "ctrl-d", "\t": "tab",
                "\x7f": "backspace", "\x08": "backspace"}.get(ch, ch)
    except _Resized:
        return "resize"
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def scroll(top: int, key: str, view: int) -> int | str:
    """A key on a page: the new first line, or 'back' or 'quit'."""
    if key in ("q", "ctrl-c", "ctrl-d"):
        return "quit"
    if key in ("left", "h", "esc", "backspace", "enter"):
        return "back"
    step = {"up": -1, "k": -1, "down": 1, "j": 1, " ": view - 1, "pgdn": view - 1, "f": view - 1,
            "pgup": 1 - view, "b": 1 - view}
    if key in step:
        return top + step[key]
    if key in ("home", "g"):
        return 0
    if key in ("end", "G"):
        return 1 << 30
    return top


def capture(argv: list[str], color: bool, width: int | None = None) -> tuple[list[str], dict]:
    """Run one command and keep what it prints, for a pane `width` cells wide. The report leaves out its own
    header and hints, and nothing reaches the screen."""
    import contextlib
    import io

    from . import cli

    buf, frame = io.StringIO(), {}
    forced = os.environ.get("FORCE_COLOR")
    if color:
        os.environ["FORCE_COLOR"] = "1"
    render.FRAME, render.WIDTH = frame, width
    problem = None
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            cli.main(argv)
    except SystemExit as e:
        problem = None if e.code in (None, 0) else str(e.code)
    except KeyboardInterrupt:
        problem = "Stopped."
    finally:
        render.FRAME = render.WIDTH = None
        if forced is None:
            os.environ.pop("FORCE_COLOR", None)
        else:
            os.environ["FORCE_COLOR"] = forced
    lines = buf.getvalue().rstrip().split("\n")
    while lines and not lines[0].strip():
        lines.pop(0)
    if problem:
        lines += ["", "  " + problem]
    return lines, frame


def load(kind: str, flags: list[str], period: str | None = None) -> Any:
    """The numbers behind a pane or a badge, straight from the index: 'stats', 'limits', 'friction' and
    'projects' give {"data", "period"}."""
    import contextlib
    import io

    from . import cli, insights
    from .config import Config

    args = cli._parser().parse_args(cli._years([kind, *([f"--{period}"] if period and kind in REPORTS else []), *flags]))
    with contextlib.redirect_stderr(io.StringIO()):
        con = insights.open_db(cli._ensure_index(args, Config.load()))
    try:
        sc = cli._scope(args, con, "overview" if kind == "stats" else kind)
        fn = {"stats": insights.overview, "limits": insights.limits, "friction": insights.friction,
              "projects": insights.projects}[kind]
        return {"data": fn(sc), "period": cli._period(sc)}
    finally:
        con.close()


def _open(argv: list[str]):
    """The parsed arguments and the index, for something the app reads itself."""
    import contextlib
    import io

    from . import cli, insights
    from .config import Config

    args = cli._parser().parse_args(cli._years(argv))
    with contextlib.redirect_stderr(io.StringIO()):
        return args, insights.open_db(cli._ensure_index(args, Config.load()))


def find_rows(flags: list[str], f: Find, period: str | None, limit: int = 60) -> dict:
    """What the search screen lists: the matches for what was asked, or the recent conversations when nothing was.
    {"rows", "project", "period"}; the project is the one that was meant by what was typed."""
    import sqlite3

    from . import cli, insights

    args, con = _open(["search", *([f"--{period}"] if period else []), *flags])
    try:
        args.project = f.project or None
        cli._known_project(args, con)
        sc = cli._scope(args, con, "search")
        try:
            rows = (insights.search(con, f.query, limit, WHO[f.who][0], scope=sc) if f.query.strip()
                    else insights.recent(sc, limit))
        except sqlite3.Error:
            return {"error": "That search could not be read. Try plain words."}
        return {"rows": rows, "project": args.project, "period": cli._period(sc)}
    finally:
        con.close()


def talk_rows(flags: list[str], session_id: str, seq: int, before: int, after: int) -> dict:
    from . import insights, resume

    _, con = _open(["show", session_id, *flags])
    try:
        talk = insights.conversation(con, session_id, seq, before, after)
        if talk is None:
            return {"error": f"No session {session_id}."}
        # Whether its tool could continue it, looked up once here for the key hint. Made-up sessions are in no tool.
        talk["resume"] = None if "--demo" in flags else resume.of_session(con, session_id)
        return talk
    finally:
        con.close()


class App:
    """What the app shows and what it has read so far. screen() draws it, press() takes a key, and fetch()
    reads what the screen still needs; none of them touches the terminal, so each can be tested."""

    def __init__(self, flags: list[str], st: Style, db: Path):
        self.flags, self.st, self.db = list(flags), st, db
        self.s = State()
        self.focus = "side"  # which pane the keys go to: "side" or "main"
        self.over: tuple[str, list[str]] | None = None  # help or doctor, shown in place of the chosen screen
        self.top = 0  # the first line shown of a report
        self.more = False  # whether the report is longer than the pane
        self.find = Find()
        self.copy = copy_text  # how a source reference reaches the clipboard
        self.osc: str | None = None  # text for the terminal's own clipboard, when this computer has no tool for it
        self.built = False  # the slides were asked for
        self.show_file = False  # a narrow window: the file in place of what you can do with it
        self.sure = False  # q was pressed once with lines not yet saved
        self.rv: Draft | None = None  # HUMAN.md and the lines not saved yet, once read
        self.cache: dict[tuple, Any] = {}
        self.view, self.beside = 20, False  # set when drawn: the lines a pane shows, and whether the file has its own
        self.counted = ""  # how much is indexed, once it is
        self.home: list[tuple[str, str, str]] | None = None  # the start screen's choices, while it shows
        self.pick = 0
        self.found: list[str] | None = None  # the tools with history, on a first run

    # -- what is on screen

    @property
    def demo(self) -> bool:
        return "--demo" in self.flags

    def item(self) -> tuple[str, list[str]]:
        return self.over or (MENU[self.s.sel][0], MENU[self.s.sel][2])

    def period(self) -> str | None:
        return PERIODS[self.s.period][0]

    @staticmethod
    def sizes(cols: int, rows: int) -> tuple[int, int, int]:
        """The width used, the height of the panes, and the width of the list."""
        cols = min(cols, panes.MAX_COLS)
        return cols, rows - 1, 24 if cols >= 100 else 20

    def want(self, cols: int, rows: int) -> list[tuple]:
        """What the chosen screen is made from."""
        cols, _, sw = self.sizes(cols, rows)
        _, cmd = self.item()
        kind, p = cmd[0], self.period()
        if kind == "stats":
            return [("facts", "stats", p), ("facts", "limits", p)]
        if kind == "human":
            return [("review",)]
        if kind == "wrapped" and not self.built:
            return []
        if kind == "search":
            f = self.find
            asked = [("find", f.query, f.who, f.project, p)]
            return asked + ([("talk", *f.open, f.before, f.after)] if f.open else [])
        return [("view", tuple(cmd), p if kind in REPORTS else None, cols - sw - 2)]

    def pending(self, cols: int, rows: int) -> tuple | None:
        """The next thing to read: what the screen needs, then the numbers beside the list, one at a time.
        A first run reads nothing until you have chosen: the first read takes about a minute."""
        if cols < panes.MIN_COLS or rows < panes.MIN_ROWS or (self.home is not None and self.found is not None):
            return None
        badges = [("facts", k, self.period()) for k in ("stats", "limits", "friction", "projects")] + [("review",)]
        for key in self.want(cols, rows) + (badges if self.db.exists() else []):
            if key not in self.cache:
                return key
        return None

    def fetch(self, key: tuple) -> None:
        from .config import Config
        from .human_ui import Draft

        try:
            if key[0] == "facts":
                self.cache[key] = load(key[1], self.flags, key[2])
            elif key[0] == "find":
                self.cache[key] = find_rows(self.flags, self.find, key[4])
            elif key[0] == "talk":
                self.cache[key] = talk_rows(self.flags, *key[1:])
            elif key[0] == "review":
                self.rv = Draft.open(Config.load(), self.demo)
                self.cache[key] = True
            else:
                _, cmd, p, w = key
                argv = [*cmd, *([f"--{p}"] if p else []), *self.flags]
                self.cache[key] = capture(argv, self.st.color, w)
        except SystemExit as e:
            self.cache[key] = {"error": str(e.code or "Stopped.")}
        except KeyboardInterrupt:
            self.cache[key] = {"error": "Stopped."}

    def badges(self) -> dict[str, tuple[str, str, int | None]]:
        """The number beside a row of the list, once it has been read."""
        p, out = self.period(), {}

        def facts(kind: str):
            got = self.cache.get(("facts", kind, p))
            return got["data"] if isinstance(got, dict) and "data" in got else None

        if (d := facts("stats")) is not None:
            out["Overview"] = (f"{d['hours']:,.0f}h", "", render.MUTED)
            out["Your Wrapped"] = (d["period"]["end"][:4], "", render.MUTED) if not p else ("", "", None)
        if (d := facts("limits")) is not None and d["hits_total"]:
            n = d["hits_total"]
            out["Limits"] = (f"{n} hit{'s' if n != 1 else ''}", str(n), ACCENT)
        if (d := facts("friction")) is not None and d["prompts"]:
            out["Friction"] = (f"{d['pushback_rate']:.1%}", "", render.MUTED)
        if (d := facts("projects")) is not None and d:
            out["Projects"] = (str(len(d)), "", render.MUTED)
        if self.rv is not None:
            ready = len(self.rv.ready())
            if ready:
                out["HUMAN.md"] = (f"{ready} ready", str(ready), ACCENT)
        return out

    def _main(self, w: int, h: int, keys: list[tuple]) -> tuple[str, str, list[str]]:
        """The pane beside the list, for everything but the review: its title, what its title says on the
        right, and its lines. `keys` is what it is made from."""
        st = self.st
        label, cmd = self.item()
        kind = cmd[0]
        self.more = False
        got: list[Any] = [self.cache.get(k) for k in keys]
        problem = next((g["error"] for g in got if isinstance(g, dict) and "error" in g), None)
        if problem:
            return label, "", ["", *("  " + x for x in panes.wrap(problem, w - 4))]
        if any(g is None for g in got):
            first = "" if self.db.exists() else " The first time takes about a minute."
            return label, "", ["", "  " + st.dim("Reading your history…" + first)]
        if kind in WAITS and not got:
            return label, "", ["", *("  " + (x if i == 0 else st.dim(x)) for i, x in enumerate(WAITS[kind]))]
        if kind == "stats":
            d, lim = got[0], got[1]
            return label, render.period_label(d["period"]), panes.overview(st, d["data"], lim["data"], lim["period"], w, h)
        if kind == "search":
            return self._find(w, h, got)
        lines, frame = got[0]
        lines = ([""] if h >= 26 else []) + panes.fold(lines, w)
        self.more = len(lines) > h
        self.top = max(0, min(self.top, len(lines) - h))
        shown = lines[self.top:self.top + h]
        sub = frame.get("subtitle", "").split(" · ")[0] if kind in REPORTS else frame.get("subtitle", "")
        where = f"{self.top + 1}–{self.top + len(shown)} of {len(lines)}" if self.more else ""
        return label, " · ".join(x for x in (sub, where) if x), shown

    def rows(self) -> list[dict]:
        """What the search screen lists now, once it has been read."""
        f = self.find
        got = self.cache.get(("find", f.query, f.who, f.project, self.period()))
        return got.get("rows", []) if isinstance(got, dict) else []

    def _find(self, w: int, h: int, got: list[Any]) -> tuple[str, str, list[str]]:
        """The search screen: the list of matches (or recent conversations), or the conversation you opened."""
        st, f = self.st, self.find
        found, talk = got[0], (got[1] if len(got) > 1 else None)
        if talk is not None:
            if "error" in talk:
                return "Conversation", "", ["", *("  " + x for x in panes.wrap(talk["error"], w - 4))]
            lines, at = panes.conversation(st, {**talk, "mark": f.mark}, w)
            if not f.placed:  # the first time, start just above the message you came for
                self.top, f.placed = (0 if at < h // 2 else at - 1), True
            self.more = len(lines) > h
            self.top = max(0, min(self.top, len(lines) - h))
            shown = lines[self.top:self.top + h]
            if f.note:
                said = ["  " + x for x in panes.wrap(f.note, w - 4)[:5]]
                shown = [*shown[:h - len(said) - 1], *[""] * max(0, h - len(said) - 1 - len(shown)), "", *said]
            return "Conversation", f"{self.top + 1}–{self.top + len(shown)} of {len(lines)}" if self.more else "", shown
        rows = found["rows"]
        f.at = max(0, min(f.at, len(rows) - 1))
        narrow = [*([("f", WHO[f.who][1])] if f.query else []), ("p", found["project"] or "every project"),
                  ("t", render.period_label(found["period"]))]
        body = panes.results(st, rows, f.at, f.query, narrow, f.note, w, h)
        return "Search", f"{f.at + 1} of {len(rows)}" if rows else "", body

    def _resume(self, session_id: str) -> str:
        """Copy the command that continues this conversation in its tool, and say what happened. It is looked up
        again at this moment, and it is only ever copied: nothing here starts another program with it."""
        from . import insights, resume

        if self.demo or not self.db.exists():
            return "Made-up conversations exist in no tool, so there is nothing to resume."
        con = insights.open_db(self.db)
        try:
            again = resume.of_session(con, session_id)
        finally:
            con.close()
        if again is None:
            return "vibewrapped has no verified resume command for this tool yet."
        if not again["available"]:
            return "Cannot be resumed. " + again["why"]
        what = f"the command that continues this in {again['tool']}"
        where = f" Run it in {again['cwd']}." if os.name == "nt" else ""  # there the command does not change folder
        if self.copy(again["command"]):
            return f"Copied {what}. Paste it in a terminal: vibewrapped runs nothing itself.{where}"
        self.osc = again["command"]
        return typed(f"Sent to your terminal's clipboard: {what}. If it did not arrive, `vibewrapped show {session_id}` "
                     f"prints it.{where}")

    def reference(self) -> str:
        """One line that leads back to the row you are on, or to the message of the conversation you opened."""
        from .insights import reference

        f, rows = self.find, self.rows()
        r: dict = rows[f.at] if rows and f.at < len(rows) else {}
        when = r.get("timestamp") or r.get("ended_at")
        if f.open:  # a conversation: the message it was opened at, when it was opened at one
            return reference(f.open[0], r.get("ref") if f.mark else None, when, r.get("source"), r.get("project"),
                             r.get("title"))
        if not r:
            return ""
        return reference(r["session_id"], r.get("ref"), when, r.get("source"), r.get("project"), r.get("title"))

    def message(self) -> str:
        """The message you are on, whole, headed by who said it: a match in the list, or the one a conversation
        was opened at. Empty for a conversation as a whole."""
        from . import insights
        from .render import who_label

        f, rows = self.find, self.rows()
        r: dict = rows[f.at] if rows and f.at < len(rows) else {}
        sid, seq = f.open if f.open else (r.get("session_id"), r.get("seq"))
        if not sid or seq is None or (f.open and not f.mark) or not self.db.exists():
            return ""
        con = insights.open_db(self.db)
        try:
            m = con.execute("SELECT ref, role, author, kind, pasted, text FROM messages WHERE session_id = ? AND seq = ?",
                            (sid, seq)).fetchone()
        finally:
            con.close()
        if not m or not m["text"].strip():
            return ""
        who = who_label(Style(False), dict(m)).strip()
        who = {"you": "You", "ai": "AI", "···": "Not typed by you"}.get(who, who.replace("you (", "You (", 1))
        text = m["text"].strip()
        if len(text) > MAX_COPY:
            text = text[:MAX_COPY].rstrip() + typed(f"\n… (cut here; `vibewrapped show {sid} {m['ref']} --full` prints all of it)")
        return f"{who}:\n{text}"

    def keys(self, cols: int) -> list[tuple[str, str]]:
        """The keys that work now, for the last line."""
        _, cmd = self.item()
        kind = cmd[0]
        if self.home is not None:
            return [("↑↓", "move"), ("enter", "open"), ("?", "help"), ("d", "doctor"), ("q", "quit")]
        if self.focus == "side":
            return [("/", "search"), ("↑↓", "move"), ("enter", "open"), ("←→", "period"), ("?", "help"),
                    ("d", "doctor"), ("q", "quit")]
        if kind == "human" and self.rv is not None:
            wide = min(cols, panes.MAX_COLS) >= 100
            return [("a", "add a line"), *([("u", "undo")] if self.rv.lines else []), ("w", "save"), ("c", "connect"),
                    *([] if wide else [("p", "back" if self.show_file else "file")]), ("esc", "back")]
        opened = self.find.open
        if kind == "search" and opened:
            talk = self.cache.get(("talk", *opened, self.find.before, self.find.after))
            again = talk.get("resume") if isinstance(talk, dict) else None
            return [("↑↓", "scroll"), ("[ ]", "earlier · later"), ("c", "copy"),
                    *([("r", "resume")] if again and again["available"] else []), ("esc", "results")]
        if kind == "search":
            return [("/", "search"), ("enter", "read"), ("c", "copy"), ("f p t", "narrow"), ("↑↓", "move"),
                    ("esc", "back")]
        extra = {"voice": [("w", "save voice.md")]}.get(kind, [("m", "HUMAN.md")] if kind in NEXT else [])
        return [*([("↑↓", "scroll"), ("space", "page")] if self.more else []), *extra, ("esc", "back"), ("q", "quit")]

    def screen(self, cols: int, rows: int) -> str:
        st = self.st
        if cols < panes.MIN_COLS or rows < panes.MIN_ROWS:
            return panes.too_small(st, cols, rows)
        full = cols
        cols, h, sw = self.sizes(cols, rows)
        if self.home is not None:
            return "\n".join([*self._start(cols, h), panes.status(st, "START", self.keys(cols), cols)])
        label, cmd = self.item()
        mw, inside = cols - sw, self.focus == "main"
        if not self.counted and self.db.exists() and self.cache:
            self.counted = _info(self.db).split(" · ")[0]
        note = "made-up data" if self.demo else self.counted
        side = panes.sidebar(st, GROUPS, self.s.sel, not inside, sw, h, PERIODS[self.s.period][1], note, self.badges())
        self.view, self.beside = h - 2, cols >= 100
        if cmd[0] == "human" and self.rv is not None and self.cache.get(("review",)) is True:
            rv = self.rv
            if cols >= 100:
                rw = 46
                mains = [panes.frame(st, panes.human_pane(st, rv, rw - 2, h - 2, True), rw, h, "Your words", "", inside),
                         panes.frame(st, panes.file_pane(st, rv, mw - rw - 2, h - 2), mw - rw, h, "HUMAN.md")]
            elif self.show_file:
                mains = [panes.frame(st, panes.file_pane(st, rv, mw - 2, h - 2), mw, h, "HUMAN.md", focus=inside)]
            else:
                mains = [panes.frame(st, panes.human_pane(st, rv, mw - 2, h - 2, False), mw, h, "Your words", "", inside)]
        else:
            title, right, body = self._main(mw - 2, h - 2, self.want(full, rows))
            mains = [panes.frame(st, body, mw, h, title, right, inside)]
        lines = [side[i] + "".join(m[i] for m in mains) for i in range(h)]
        return "\n".join([*lines, panes.status(st, label.upper(), self.keys(cols), cols)])

    # -- the start screen

    def open_start(self, found: list[str] | None = None) -> None:
        """Show the start screen. `found` on a first run: the tools with history on this computer."""
        today = date.today()
        self.found, self.pick = found, 0
        self.home = start_choices(found, today.year - (1 if today.month == 1 else 0))
        if found is None:
            self.goto(self.home[0][2])

    def _start(self, w: int, h: int) -> list[str]:
        st, badges = self.st, self.badges()
        tools, facts = [], []
        if self.found is None:
            if not self.counted and self.db.exists():
                self.counted = " · ".join(_info(self.db).split(" · ")[:2])
            foot = [(self.counted, True), *([("made-up data", True)] if self.demo else [])]
            foot = [x for x in foot if x[0]]
        else:
            tools = self.found
            if not tools:
                facts = [("No AI tool history on this computer yet.", False),
                         ("It reads Claude Code, Codex, Cursor, OpenCode, Gemini CLI, Ollama and LM Studio.", True)]
            foot = [("Everything is analysed on this computer.", False),
                    ("Your logs are only read: never changed, never sent anywhere.", True)]
        choices = [(label, what, (badges.get(to, ("", "", None))[0], badges.get(to, ("", "", None))[2]))
                   for label, what, to in self.home or []]
        return panes.start(st, SAYS, tools, facts, foot, choices, self.pick, w, h)

    def _start_key(self, key: str, home: list[tuple[str, str, str]]) -> str | None:
        if key in ("q", "esc", "ctrl-c", "ctrl-d"):
            return "quit"
        if key in KEYS:
            self.home, self.over, self.focus, self.top = None, KEYS[key], "main", 0
            return None
        if key in ("up", "k", "down", "j", "tab"):
            self.pick = (self.pick + (-1 if key in ("up", "k") else 1)) % len(home)
            if self.found is None:
                self.goto(home[self.pick][2])  # so what it leads to is read while you look
            return None
        if key.isdigit() and 1 <= int(key) <= len(home):
            self.pick = int(key) - 1
        elif key not in ("enter", " "):
            return None
        to, first = home[self.pick][2], self.found is not None
        self.home, self.focus = None, "main"
        if to == "demo":
            from .config import data_dir

            self.flags.append("--demo")
            demo_mode(True)
            self.db, self.found, to = data_dir() / "demo.db", None, "Search"
        if to == "doctor":
            self.over = KEYS["d"]
            return None
        self.goto(to)
        if to == "Your Wrapped":  # a first run asked for its slides; after that, the pane says what enter does
            self.built, self.focus = first, "main" if first else "side"
        return None

    # -- keys

    def back(self) -> None:
        self.over, self.focus, self.top, self.show_file = None, "side", 0, False

    def goto(self, label: str) -> None:
        self.over, self.top = None, 0
        self.s = State(next(i for i, m in enumerate(MENU) if m[0] == label), self.s.period)

    def press(self, key: str) -> str | None:
        """One key. Returns what only the terminal can do next: 'quit', 'search' (ask what for), 'add' (ask
        for a line of yours), 'connect' (a line-by-line screen), or nothing."""
        if key == "resize" or not key:
            return None
        if self.home is not None:
            return self._start_key(key, self.home)
        _, cmd = self.item()
        kind = cmd[0]
        if key in ("q", "ctrl-c", "ctrl-d") and self.rv is not None and self.rv.ready() and not self.sure:
            n = len(self.rv.ready())
            self.sure = True
            self.goto("HUMAN.md")
            self.focus = "main"
            self.rv.note = f"{n} line{'s' if n != 1 else ''} not saved yet: w saves, q again leaves without saving."
            return None
        if key == "/":
            self.goto("Search")
            return "search"
        if self.focus == "side":
            was = (self.s.sel, self.s.period)
            self.s, action = step(self.s, key)
            if (self.s.sel, self.s.period) != was:
                self.top, self.built, self.show_file = 0, False, False
                self.cache = {k: v for k, v in self.cache.items() if not (isinstance(v, dict) and "error" in v)}
            if action == "quit":
                return "quit"
            if action in ("help", "doctor"):
                self.over, self.focus, self.top = KEYS["?" if action == "help" else "d"], "main", 0
            elif action == "run":
                now = MENU[self.s.sel][2][0]
                self.built = self.built or now == "wrapped"
                self.focus = "main"
            return None
        if key in ("q", "ctrl-c", "ctrl-d"):
            return "quit"
        if kind == "human" and self.rv is not None:
            return self._human_key(key, self.rv)
        if kind == "search" and self.over is None:
            return self._find_key(key)
        if key == "m" and kind in NEXT:
            self.goto("HUMAN.md")
            return None
        if key == "w" and kind == "voice":
            self.cache = {k: v for k, v in self.cache.items() if k[0] != "view" or k[1][0] != "voice"}
            self.over, self.top = ("Voice", ["voice", "--write"]), 0
            return None
        moved = scroll(self.top, key, max(1, self.view))
        if moved == "back":
            self.back()
        elif moved != "quit":
            self.top = int(moved)
        return None

    def _find_key(self, key: str) -> str | None:
        f, rows = self.find, self.rows()
        if key == "c":
            ref, said = self.reference(), self.message()
            text = f"{said}\n\n{ref}" if said and ref else ref  # the message, then the line that leads back to it
            if not ref:
                f.note = "Nothing to copy yet."
            elif self.copy(text):
                f.note = ("Copied the message and where it is: " if said else "Copied: ") + ref
            else:  # no clipboard tool (a server, a container): ask the terminal, and show it to select by hand
                self.osc, f.note = text, "Sent to your terminal's clipboard. If it did not arrive, here it is: " + ref
            return None
        f.note = ""
        if f.open and key == "r":
            f.note = self._resume(f.open[0])
            return None
        if f.open:  # reading a conversation
            if key in ("[", "]"):
                f.before, f.after = f.before + (8 if key == "[" else 0), f.after + (12 if key == "]" else 0)
                if key == "[":
                    f.placed = False  # the lines above grew: find the message again
                return None
            moved = scroll(self.top, key, max(1, self.view))
            if moved == "back":
                f.open, self.top = None, 0
            elif moved != "quit":
                self.top = int(moved)
            return None
        if key in ("esc", "left", "h", "backspace", "tab"):
            self.back()
        elif key in ("up", "k"):
            f.at = max(0, f.at - 1)
        elif key in ("down", "j"):
            f.at = min(max(0, len(rows) - 1), f.at + 1)
        elif key in ("pgdn", " "):
            f.at = min(max(0, len(rows) - 1), f.at + 5)
        elif key == "pgup":
            f.at = max(0, f.at - 5)
        elif key in ("enter", "right", "l") and rows:
            r = rows[f.at]
            seq = r.get("seq")
            f.open, f.mark = (r["session_id"], seq or 0), seq is not None
            f.before, f.after, f.placed, self.top = (3, 8, False, 0) if seq is not None else (0, 14, True, 0)
        elif key == "f":
            f.who, f.at = (f.who + 1) % len(WHO), 0
        elif key == "t":
            self.s, f.at = State(self.s.sel, (self.s.period + 1) % len(PERIODS)), 0
        elif key == "p":
            return "project"
        return None

    def _human_key(self, key: str, rv: Draft) -> str | None:
        if key in ("esc", "left", "h", "backspace", "tab"):
            if self.show_file:
                self.show_file = False
            else:
                self.back()
        elif key == "p":
            self.show_file = not self.show_file
        elif key == "u":
            rv.undo()
        elif key == "w":
            if rv.ready() and not self.show_file and not self.beside:
                self.show_file = True  # a narrow window: look at the file first, then w saves
            else:
                rv.save()
                self.sure = False
        elif key == "c":
            return "connect"
        elif key in ("a", "e", "i"):
            return "add"
        return None


def _info(db: Path) -> str:
    """The line under the wordmark: what it does, the version, and how much is indexed."""
    import sqlite3

    if not db.exists():
        return f"the first report reads your history (about a minute) · {__version__}"
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        n, tools = con.execute("SELECT count(*), count(DISTINCT source) FROM sessions WHERE kind = 'main'").fetchone()
        con.close()
    except sqlite3.Error:
        return __version__
    return f"{n:,} sessions · {tools} tool{'s' if tools != 1 else ''} · {__version__}"


def run(flags: list[str], st: Style, db: Path, found: list[str] | None = None) -> None:
    """The app, on the alternate screen like any other; q leaves it and puts your terminal back as it was.
    It opens on the start screen; on a first run (no index yet) that says what was found and what it does."""
    from . import cli

    if os.name == "nt":
        os.system("")  # a constant empty command: the documented way to turn on escape codes in the Windows console
    out = sys.stdout
    app = App(flags, st, db)

    def size() -> tuple[int, int]:
        try:
            t = os.get_terminal_size()
            return t.columns, t.lines
        except OSError:
            return 80, 24

    def draw(text: str):
        out.write("\x1b[H" + "\x1b[K\r\n".join(text.split("\n")) + "\x1b[K\x1b[J")
        out.flush()

    # Keys are read one at a time and never echoed, also while a report is being read, so a key pressed then
    # waits its turn. The line-by-line screens (the interview, a search) get the terminal back as it was.
    typing = None
    if os.name != "nt":
        import termios
        import tty

        typing = termios.tcgetattr(sys.stdin.fileno())

    def quiet(on: bool) -> None:
        if typing is not None:
            if on:
                tty.setcbreak(sys.stdin.fileno())
            else:
                termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, typing)

    def waiting(seconds: float) -> bool:
        """Whether a key is already there, looking for at most this long."""
        if os.name == "nt":
            import msvcrt

            return msvcrt.kbhit()
        import select

        return bool(select.select([sys.stdin.fileno()], [], [], seconds)[0])

    def talk(label: str, argv: list[str]) -> None:
        """A command that asks questions runs as typed, inside the app: its title stays at the top, the
        questions and answers scroll beneath it, and a key brings you back."""
        cols, rows = size()
        head = title(st, label, "made-up data" if app.demo else "", cols)
        hold = f"\x1b[{len(head) + 1};{rows}r" if rows > len(head) + 4 else ""  # only the lines below the title scroll
        out.write("\x1b[2J\x1b[H" + "\n".join(head) + hold + f"\x1b[{len(head) + 1};1H\x1b[?25h")
        out.flush()
        quiet(False)
        try:
            cli.main(argv)
        except SystemExit as e:
            if e.code not in (None, 0):
                print(f"\n  {e.code}")
        except KeyboardInterrupt:
            print()
        quiet(True)
        print("  " + keys(st, [("any key", "to go back")]), end="", flush=True)
        while read_key() == "resize":
            pass
        out.write("\x1b[r\x1b[?25l\x1b[2J")

    def ask(mode: str, prompt: str) -> str:
        """One line typed on the last line of the screen. Empty when you change your mind."""
        _, rows = size()
        out.write(f"\x1b[{rows};1H\x1b[K" + st.on(ACCENT, 16, f" {mode} ", bold=True) + f"  {prompt}\x1b[?25h")
        out.flush()
        quiet(False)
        try:
            return input().strip()
        except (EOFError, KeyboardInterrupt):
            return ""
        finally:
            quiet(True)
            out.write("\x1b[?25l\x1b[2J")

    resized = getattr(signal, "SIGWINCH", None)  # not on Windows: there the screen is redrawn on the next key
    before = signal.signal(resized, _on_resize) if resized else None
    out.write("\x1b[?1049h\x1b[?25l\x1b[2J")
    quiet(True)
    try:
        app.open_start(found if found is not None and not db.exists() and not app.demo else None)
        moved = False
        while True:
            cols, rows = size()
            draw(app.screen(cols, rows))
            todo = app.pending(cols, rows)
            if todo and not waiting(0.15 if moved else 0):  # moving through the list reads nothing until you pause
                app.fetch(todo)
                moved = False
                continue
            was = (app.s.sel, app.s.period)
            action = app.press(read_key())
            moved = (app.s.sel, app.s.period) != was
            if action == "quit":
                return
            if app.osc:  # OSC 52: the terminal's own clipboard, which also works over SSH
                import base64

                out.write(f"\x1b]52;c;{base64.b64encode(app.osc.encode()).decode()}\x07")
                out.flush()
                app.osc = None
            if action == "search":
                said = ask("SEARCH", "Search for (Enter alone: recent conversations): ")
                app.find = Find(query=said, who=app.find.who, project=app.find.project)
                app.focus, app.top = "main", 0
            elif action == "project":
                app.find.project = ask("SEARCH", "Only this project, or part of its name (Enter alone: all): ")
                app.find.at, app.find.open = 0, None
            elif action == "add" and app.rv is not None:
                from . import human

                mine = ask("HUMAN.MD", "Your line, in your own words: ")
                if mine:
                    draw(app.screen(*size()))  # the sections are on the screen: keep them there while you pick one
                    n = ask("HUMAN.MD", f"Section 1–{len(human.SECTIONS)} (Enter for “{human.OWN_WORDS}”): ")
                    at = int(n) - 1 if n.isdigit() and 1 <= int(n) <= len(human.SECTIONS) else len(human.SECTIONS) - 1
                    app.rv.add(human.SECTIONS[at], mine)
            elif action == "connect":
                talk("HUMAN.md", ["human", "--connect", *app.flags])
                app.cache.pop(("review",), None)  # the file may have changed: read it again
                app.rv = None
    finally:
        quiet(False)
        if resized:
            signal.signal(resized, before)
        out.write("\x1b[r\x1b[?25h\x1b[?1049l")
        out.flush()

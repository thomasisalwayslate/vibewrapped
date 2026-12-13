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

from . import CREDIT, NAME, REPO, __version__, command, panes, render
from .render import ACCENT, SKY, Style, vlen

if TYPE_CHECKING:
    from .human_ui import Review


HELP = [
    ("Start here", [
        ("vibewrapped", "open the app and pick with the arrow keys"),
        ("vibewrapped --demo", "the same on made-up data, before it reads your history"),
        ("vibewrapped doctor", "which AI tools were found, and what to fix"),
    ]),
    ("How you work", [
        ("vibewrapped profile", "how you work, what changed, and what an AI could do differently"),
        ("vibewrapped friction", "what you correct, interrupt and reject"),
        ("vibewrapped friction --project NAME", "the same for one project"),
        ("vibewrapped human", "your HUMAN.md: keep the suggestions you agree with, for every AI tool"),
        ("vibewrapped human --interview", "write it by answering a few questions, with or without history"),
        ("vibewrapped human --connect", "hand it to Claude Code, Codex, Cursor and others"),
    ]),
    ("Your activity", [
        ("vibewrapped stats", "your overview: activity, streaks, tools, models, tokens"),
        ("vibewrapped limits", "where usage limits, context and errors slow you down"),
        ("vibewrapped projects", "where your hours go, per project"),
        ("vibewrapped voice --write", "optional: how you write, so an AI can write in your name"),
    ]),
    ("Your history", [
        ("vibewrapped search QUERY", "find anything you or an AI said"),
        ("vibewrapped show SESSION", "read part of a past conversation"),
        ('vibewrapped sql "SELECT …"', "query the index directly, read-only"),
    ]),
    ("Wrapped", [
        ("vibewrapped wrapped", "your year as slides to share; --year 2025, --video for an MP4"),
        ("vibewrapped card", "the same as a card, with no project names or prompts"),
    ]),
    ("Setup", [
        ("vibewrapped skill install", "let your agents ask about your history"),
        ("vibewrapped sources", "which tools were found, and where"),
        ("vibewrapped index", "rebuild the index now"),
        ("vibewrapped help COMMAND", "every option of one command"),
    ]),
]


def help_text(st: Style) -> str:
    out = render.header(st, "help", f"{__version__} · teach AI how to work with you")
    how = command()  # `uvx vibewrapped` for someone who has not installed it
    w = max(len(cmd) for _, rows in HELP for cmd, _ in rows) + len(how) - len(NAME) + 3
    for group, rows in HELP:
        out += render.section(st, group)
        out += [f"    {(how + cmd[len(NAME):]).ljust(w)}{st.dim(what)}" for cmd, what in rows]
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
GROUPS = [
    ("You", [
        ("How I work", "your habits with AI, and what an AI could do differently", ["profile"]),
        ("HUMAN.md", "review the suggestions, keep the ones that are true", ["human"]),
        ("Friction", "what you keep correcting", ["friction"]),
    ]),
    ("Activity", [
        ("Overview", "your activity, streaks, tools and tokens", ["stats"]),
        ("Limits", "where usage limits slow you down", ["limits"]),
        ("Projects", "where your hours go, per project", ["projects"]),
        ("Search", "find anything you or an AI said", ["search"]),
        ("Voice", "optional: how you write, so an AI can write like you", ["voice"]),
    ]),
    ("Wrapped", [
        ("Your Wrapped", "your year with AI, as slides to share", ["wrapped"]),
        ("Card", "the same, as a card for your terminal", ["card", "--style", "character"]),
    ]),
]
MENU = [item for _, items in GROUPS for item in items]
KEYS = {"?": ("Help", ["help"]), "d": ("Doctor", ["doctor"])}  # not in the list: one key each
REPORTS = {"stats", "profile", "friction", "limits", "projects", "voice", "wrapped", "card"}
NEXT = {"profile", "friction", "wrapped", "card"}  # reports that lead to HUMAN.md: m opens it from the pane
# "default" is each report's own period (a year of activity, a month of limits); the pane's title says which.
PERIODS = [(None, "default"), ("today", "today"), ("week", "last 7 days"), ("month", "last 30 days"),
           ("year", "this year"), ("all", "all time")]
WAITS = {"wrapped": ["Your year with AI, as slides to share.", "enter builds them and opens them in your browser.",
                     "No project names and no prompts are on them."],
         "search": ["Find anything you or an AI said.", "enter or / , then type what you remember."]}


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


def _ends(left: str, right: str, cols: int) -> str:
    """One line with text at both ends; the right end goes when there's no room for it."""
    gap = cols - 2 - vlen(left) - vlen(right)
    return left + (" " * gap + right if right and gap >= 2 else "")


def keys(st: Style, pairs: list[tuple[str, str]]) -> str:
    """The keys at the foot of every screen: the key in the text colour, what it does in grey."""
    return st.dim(" · ").join(f"{k} {st.dim(what)}" for k, what in pairs)


SAYS = "Understand how you work with AI. Teach AI how to work with you."


def start_choices(found: list[str] | None, year: int) -> list[tuple[str, str, str]]:
    """The ways in from the start screen: the label, what it is, and where it leads (a screen of the list, or
    'interview', 'demo' or 'doctor'). `found` is the tools with history on a first run, and None after it.
    With no history there is still a way to start: the questions need none."""
    if found is None:
        return [("How I work", "your habits with AI", "How I work"),
                ("HUMAN.md", "what every AI tool should know about you", "HUMAN.md"),
                ("Overview", "activity, tools and limits", "Overview"),
                ("Your Wrapped", "your year, as slides to share", "Your Wrapped")]
    ask = ("Answer a few questions about how I like to work", "", "interview")
    if found:
        return [("Discover how I work, from my AI history", "", "How I work"), ask,
                ("Explore with made-up data first", "", "demo"), (f"See my {year} Wrapped", "", "Your Wrapped")]
    return [ask, ("Explore with made-up data", "", "demo"), ("See where it looked", "", "doctor")]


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
    'projects' give {"data", "period"}; 'human' gives (suggestions, questions)."""
    import contextlib
    import io

    from . import cli, insights, profile
    from .config import Config

    args = cli._parser().parse_args(cli._years([kind, *([f"--{period}"] if period and kind in REPORTS else []), *flags]))
    with contextlib.redirect_stderr(io.StringIO()):
        con = insights.open_db(cli._ensure_index(args, Config.load()))
    try:
        if kind == "human":
            return profile.suggestions(cli._scope(args, con, "profile"))
        sc = cli._scope(args, con, "overview" if kind == "stats" else kind)
        fn = {"stats": insights.overview, "limits": insights.limits, "friction": insights.friction,
              "projects": insights.projects}[kind]
        return {"data": fn(sc), "period": cli._period(sc)}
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
        self.query = ""
        self.built = False  # the slides were asked for
        self.show_file = False  # a narrow window: the file in place of the review
        self.sure = False  # q was pressed once with lines not yet saved
        self.rv: Review | None = None  # the HUMAN.md review, once read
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
            return [("view", ("search", *self.query.split()), None, cols - sw - 2)] if self.query else []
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
        from .human_ui import Review

        try:
            if key[0] == "facts":
                self.cache[key] = load(key[1], self.flags, key[2])
            elif key[0] == "review":
                self.rv = Review.open(Config.load(), self.demo, *load("human", self.flags))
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
            new = sum(1 for i, c in enumerate(self.rv.cards) if c["kind"] == "suggestion" and i not in self.rv.answers)
            if ready:
                out["HUMAN.md"] = (f"{ready} ready", str(ready), ACCENT)
            elif new:
                out["HUMAN.md"] = (f"{new} new", str(new), SKY)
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
        lines, frame = got[0]
        lines = ([""] if h >= 26 else []) + panes.fold(lines, w)
        self.more = len(lines) > h
        self.top = max(0, min(self.top, len(lines) - h))
        shown = lines[self.top:self.top + h]
        sub = frame.get("subtitle", "").split(" · ")[0] if kind in REPORTS else frame.get("subtitle", "")
        where = f"{self.top + 1}–{self.top + len(shown)} of {len(lines)}" if self.more else ""
        return label, " · ".join(x for x in (sub, where) if x), shown

    def keys(self, cols: int) -> list[tuple[str, str]]:
        """The keys that work now, for the last line."""
        _, cmd = self.item()
        kind = cmd[0]
        if self.home is not None:
            return [("↑↓", "move"), ("enter", "open"), ("?", "help"), ("d", "doctor"), ("q", "quit")]
        if self.focus == "side":
            return [("↑↓", "move"), ("enter", "open"), ("←→", "period"), ("/", "search"), ("?", "help"),
                    ("d", "doctor"), ("q", "quit")]
        if kind == "human" and self.rv is not None:
            wide = min(cols, panes.MAX_COLS) >= 100
            return [("a", "add"), ("e", "edit"), ("s", "skip"), ("n", "never"), ("w", "save"),
                    *([] if wide else [("p", "review" if self.show_file else "file")]), ("↑↓", "other"), ("esc", "back")]
        extra = {"voice": [("w", "save voice.md")], "search": [("/", "search again")]}.get(
            kind, [("m", "HUMAN.md")] if kind in NEXT else [])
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
            where = f"{min(rv.at + 1, len(rv.cards))} of {len(rv.cards)}" if rv.cards else ""
            if cols >= 100:
                rw = 46
                mains = [panes.frame(st, panes.review(st, rv, rw - 2, h - 2, True), rw, h, "Review", where, inside),
                         panes.frame(st, panes.file_pane(st, rv, mw - rw - 2, h - 2), mw - rw, h, "HUMAN.md")]
            elif self.show_file:
                mains = [panes.frame(st, panes.file_pane(st, rv, mw - 2, h - 2), mw, h, "HUMAN.md", focus=inside)]
            else:
                mains = [panes.frame(st, panes.review(st, rv, mw - 2, h - 2, False), mw, h, "Review", where, inside)]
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
            self.db, self.found, to = data_dir() / "demo.db", None, "How I work"
        if to == "doctor":
            self.over = KEYS["d"]
            return None
        if to == "interview":
            self.goto("HUMAN.md")
            return "interview"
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
        """One key. Returns what only the terminal can do next: 'quit', 'search' (ask what for), 'edit' (ask
        for a wording), 'interview' or 'connect' (line-by-line screens), or nothing."""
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
                if now == "search":
                    return "search"
                self.built = self.built or now == "wrapped"
                self.focus = "main"
            return None
        if key in ("q", "ctrl-c", "ctrl-d"):
            return "quit"
        if kind == "human" and self.rv is not None:
            return self._review_key(key, self.rv)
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

    def _review_key(self, key: str, rv: Review) -> str | None:
        card = rv.cards[rv.at] if rv.at < len(rv.cards) else None
        if key in ("esc", "left", "h", "backspace", "tab"):
            if self.show_file:
                self.show_file = False
            else:
                self.back()
        elif key == "p":
            self.show_file = not self.show_file
        elif key in ("up", "k"):
            rv.move(-1)
        elif key in ("down", "j"):
            rv.move(1)
        elif key == "w":
            if rv.ready() and not self.show_file and not self.beside:
                self.show_file = True  # a narrow window: look at the file first, then w saves
            else:
                rv.save()
                self.sure = False
        elif key in ("i", "c"):
            return "interview" if key == "i" else "connect"
        elif card and key == "e" or (card and key == "a" and card["kind"] != "suggestion"):
            return "edit"
        elif card and key in ("a", "s", "n"):
            rv.answer({"a": "add", "s": "skip", "n": "never"}[key])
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
            if action == "search":
                app.query = ask("SEARCH", "Search for: ")
                app.focus, app.top = ("main", 0) if app.query else ("side", 0)
            elif action == "edit" and app.rv is not None:
                card = app.rv.cards[app.rv.at]
                mine = ask("HUMAN.MD", "Your wording: " if card["kind"] == "suggestion" else "In your own words: ")
                if mine:
                    app.rv.answer("add", mine)
            elif action in ("interview", "connect"):
                talk("HUMAN.md", ["human", f"--{action}", *app.flags])
                app.cache.pop(("review",), None)  # the file may have changed: read it again
                app.rv = None
    finally:
        quiet(False)
        if resized:
            signal.signal(resized, before)
        out.write("\x1b[r\x1b[?25h\x1b[?1049l")
        out.flush()

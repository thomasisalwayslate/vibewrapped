"""The interactive console (`vibewrapped` on its own, in a terminal) and `vibewrapped help`.

The console is a menu you move through with the arrow keys: pick a report, change the period with
left and right, press enter to run it, then come back. It uses only the standard library (termios on
macOS and Linux, msvcrt on Windows). Piped or run by an agent, `vibewrapped` prints the overview instead.
"""

from __future__ import annotations

import os
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

from . import CREDIT, NAME, REPO, __version__, command, render
from .brand import LETTERS
from .render import Style, fit, vlen


def banner(st: Style, word: str = "vibewrapped") -> list[str]:
    rows = ["", "", ""]
    for i, ch in enumerate(word):
        for r in range(3):
            rows[r] += ("" if i == 0 else " ") + LETTERS[ch][r]
    return rows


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


# The menu, in three groups: label, what it does, and the command it runs. Reports take the period.
GROUPS = [
    ("Your profile", [
        ("How I work", "your habits with AI, and what an AI could do differently", ["profile"]),
        ("HUMAN.md", "review the suggestions, keep the ones that are true", ["human"]),
        ("Friction", "what you keep correcting", ["friction"]),
    ]),
    ("Your activity", [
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
TALKS = {"human"}  # asks you things, so it runs on the normal screen and not as a page
NEXT = {"profile", "friction", "wrapped", "card"}  # reports that lead to HUMAN.md: m opens it from the page
PERIODS = [(None, "each report's own period"), ("today", "today"), ("week", "the last 7 days"),
           ("month", "the last 30 days"), ("year", "this year"), ("all", "all time")]


@dataclass
class State:
    sel: int = 0
    period: int = 0


def step(s: State, key: str) -> tuple[State, str | None]:
    """One key press: the new state, and what should happen: 'run' (the chosen item), 'help', 'doctor' or 'quit'."""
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
    if key in KEYS:
        return s, KEYS[key][0].lower()
    if key.isdigit() and 1 <= int(key) <= min(n, 9):
        return State(int(key) - 1, s.period), "run"
    if key in ("enter", " "):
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


def _head(st: Style, cols: int, rows: int) -> list[str]:
    return ["  " + r for r in banner(st)] if cols >= 56 and rows >= 28 else ["  " + st.bold("vibewrapped")]


def keys(st: Style, pairs: list[tuple[str, str]]) -> str:
    """The keys at the foot of every screen: the key in the text colour, what it does in grey."""
    return st.dim(" · ").join(f"{k} {st.dim(what)}" for k, what in pairs)


def _row(st: Style, label: str, on: bool, w: int = 0, what: str = "") -> str:
    """One line you can choose. The one you are on is the only colour on the screen: black on orange."""
    if on:  # without colour, an arrow says where you are
        return f"  {' ' if st.color else '❯'}{st.chip(' ' + label + ' ')}{' ' * max(0, w - len(label) - 1)}{what}".rstrip()
    return f"    {label.ljust(w)}{st.dim(what)}".rstrip()


def screen(st: Style, s: State, info: str, cols: int, rows: int = 40) -> str:
    out = ["", *_head(st, cols, rows), "", "  " + st.dim(info)]
    w = max(len(label) for label, _, _ in MENU) + 3
    i = 0
    for group, items in GROUPS:
        out += ([""] if rows >= 26 else []) + ["  " + st.dim(group.upper())]
        for label, what, _ in items:
            what = what if cols >= 64 else ""  # narrow terminals: labels only
            out.append(_row(st, label, i == s.sel, w, what))
            i += 1
    foot = keys(st, [("↑↓", "choose"), ("←→", "period"), ("enter", "open"), ("?", "help"), ("d", "doctor"), ("q", "quit")])
    out += ["", f"  {st.dim('period')}  ◂ {PERIODS[s.period][1]} ▸", "", _ends("  " + foot, st.dim(CREDIT), cols)]
    return fit("\n".join(out), cols)


def welcome_choices(found: list[str], year: int) -> list[tuple[str, str]]:
    """What a first run offers: the label, and what it does ('profile', 'interview', 'demo', 'wrapped', 'doctor').
    With no history there is still a way to start: the questions need none."""
    ask = ("Answer a few questions about how I like to work", "interview")
    if found:
        return [("Discover how I work, from my AI history", "profile"), ask,
                ("Explore with made-up data first", "demo"), (f"See my {year} Wrapped", "wrapped")]
    return [ask, ("Explore with made-up data", "demo"), ("See where it looked", "doctor")]


def welcome(st: Style, sel: int, found: list[str], year: int, cols: int, rows: int = 40) -> str:
    """The first run: which tools it found, what it will and won't do, and the ways in."""
    out = ["", *_head(st, cols, rows), "", "  " + st.bold("Welcome to vibewrapped."), ""]
    if found:
        out += ["  " + st.dim("Found on this computer")]
        out += [f"  ● {name}" for name in found]
    else:
        out += ["  No AI tool history found on this computer yet.",
                "  " + st.dim("It reads Claude Code, Codex, Cursor, OpenCode, Gemini CLI, Ollama and LM Studio.")]
    out += ["", "  Everything is analysed on this computer.",
            "  " + st.dim("Your tools' logs are only read: never changed, never sent anywhere."), ""]
    for i, (label, _) in enumerate(welcome_choices(found, year)):
        out.append(_row(st, label, i == sel))
    out += ["", _ends("  " + keys(st, [("↑↓", "choose"), ("enter", "open"), ("q", "quit")]), st.dim(CREDIT), cols)]
    return fit("\n".join(out), cols)


def title(st: Style, name: str, sub: str, cols: int) -> list[str]:
    """The top of every screen but the menu: where you are, and what you are looking at."""
    return ["", _ends("  " + st.bold("vibewrapped") + st.dim("  ›  ") + st.bold(name), st.dim(sub), cols), ""]


def page(st: Style, name: str, sub: str, body: list[str], top: int, cols: int, rows: int,
         extra: tuple[str, str] | None = None) -> tuple[str, int]:
    """A report as a page of its own: the title at the top, the report in the middle, the keys at the bottom.
    Returns the screen and the first line shown (kept in range)."""
    head = title(st, name, sub, cols)
    view = max(1, rows - len(head) - 2)
    top = max(0, min(top, len(body) - view))
    shown = [render.cut(ln, cols - 1) if vlen(ln) >= cols else ln for ln in body[top:top + view]]
    more = len(body) > view
    foot = keys(st, [*([("↑↓", "scroll"), ("space", "next page")] if more else []), *([extra] if extra else []),
                     ("←", "back"), ("q", "quit")])
    where = f"{top + 1}–{top + len(shown)} of {len(body)}" if more else ""
    lines = head + shown + [""] * (view - len(shown)) + ["", _ends("  " + foot, st.dim(where), cols)]
    return "\n".join(lines), top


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


def capture(argv: list[str], color: bool) -> tuple[list[str], dict]:
    """Run one command and keep what it prints, for a page. The report leaves out its own header and hints."""
    import contextlib
    import io

    from . import cli

    buf, frame = io.StringIO(), {}
    forced = os.environ.get("FORCE_COLOR")
    if color:
        os.environ["FORCE_COLOR"] = "1"
    render.FRAME = frame
    problem = None
    try:
        with contextlib.redirect_stdout(buf):
            cli.main(argv)
    except SystemExit as e:
        problem = None if e.code in (None, 0) else str(e.code)
    except KeyboardInterrupt:
        problem = "Stopped."
    finally:
        render.FRAME = None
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
    """The menu, and a page for each report. Everything happens on the alternate screen, like any app;
    q leaves it and puts your terminal back as it was. A first run (no index yet) opens on a welcome."""
    from datetime import date

    from . import cli
    from .config import data_dir

    if os.name == "nt":
        os.system("")  # a constant empty command: the documented way to turn on escape codes in the Windows console
    out = sys.stdout
    s = State()

    def size() -> tuple[int, int]:
        try:
            t = os.get_terminal_size()
            return t.columns, t.lines
        except OSError:
            return 80, 24

    def draw(text: str):
        out.write("\x1b[H" + "\x1b[K\r\n".join(text.split("\n")) + "\x1b[K\x1b[J")
        out.flush()

    def demo() -> str:
        return "made-up data · " if "--demo" in flags else ""

    def talk(label: str, argv: list[str]) -> None:
        """A command that asks questions runs as typed, inside the app: its title stays at the top, the
        questions and answers scroll beneath it, and a key brings you back."""
        cols, rows = size()
        head = title(st, label, demo().removesuffix(" · "), cols)
        hold = f"\x1b[{len(head) + 1};{rows}r" if rows > len(head) + 4 else ""  # only the lines below the title scroll
        out.write("\x1b[2J\x1b[H" + "\n".join(head) + hold + f"\x1b[{len(head) + 1};1H\x1b[?25h")
        out.flush()
        try:
            cli.main(argv)
        except SystemExit as e:
            if e.code not in (None, 0):
                print(f"\n  {e.code}")
        except KeyboardInterrupt:
            print()
        print("  " + keys(st, [("any key", "to go back")]), end="", flush=True)
        while read_key() == "resize":
            pass
        out.write("\x1b[r\x1b[?25l\x1b[2J")

    def ask(label: str, prompt: str) -> str:
        """One line typed on a page of its own, under the title. Empty when you change your mind."""
        cols, rows = size()
        head = title(st, label, demo().removesuffix(" · "), cols)
        foot = keys(st, [("enter", "search"), ("enter with nothing typed", "go back")])
        draw("\n".join([*head, "  " + prompt, *[""] * max(1, rows - len(head) - 2), "  " + foot]))
        out.write(f"\x1b[{len(head) + 1};{len(prompt) + 3}H\x1b[?25h")
        out.flush()
        try:
            return input().strip()
        except (EOFError, KeyboardInterrupt):
            return ""
        finally:
            out.write("\x1b[?25l")

    def show(label: str, cmd: list[str], query: str | None = None) -> str:
        """Run one command and show it as a page. Returns 'quit', 'back', or 'again' (search for something else)."""
        if cmd[0] in TALKS:
            talk(label, argv_for(s, flags, cmd=cmd))
            return "back"
        cols, rows = size()
        wait = "  Reading your history…" + (" The first time takes about a minute." if not db.exists() else "")
        draw(page(st, label, "", [st.dim(wait)], 0, cols, rows)[0])
        out.write("\x1b[6;1H")
        out.flush()
        argv = argv_for(s, flags, query, cmd)
        body, frame = capture(argv, st.color)
        extra = {"voice": ("w", "save voice.md"), "search": ("/", "search again")}.get(
            cmd[0], ("m", "HUMAN.md") if cmd[0] in NEXT else None)
        top = 0
        while True:
            cols, rows = size()
            text, top = page(st, label, (demo() + frame.get("subtitle", "")).removesuffix(" · "), body, top, cols, rows, extra)
            draw(text)
            key = read_key()
            if key == "m" and cmd[0] in NEXT:
                talk("HUMAN.md", ["human", *flags])
                continue
            if key == "/" and cmd[0] == "search":
                return "again"
            if key == "w" and cmd[0] == "voice":
                body, frame = capture([*argv, "--write"], st.color)
                top = 0
                continue
            moved = scroll(top, key, max(1, rows - 5))
            if moved in ("quit", "back"):
                return str(moved)
            top = int(moved)

    resized = getattr(signal, "SIGWINCH", None)  # not on Windows: there the screen is redrawn on the next key
    before = signal.signal(resized, _on_resize) if resized else None
    out.write("\x1b[?1049h\x1b[?25l\x1b[2J")
    try:
        if found is not None and not db.exists() and "--demo" not in flags:
            year = date.today().year - (1 if date.today().month == 1 else 0)
            choices, sel = welcome_choices(found, year), 0
            while True:
                cols, rows = size()
                draw(welcome(st, sel, found, year, cols, rows))
                key = read_key()
                if key in ("q", "esc", "ctrl-c", "ctrl-d"):
                    return
                if key in ("up", "k", "down", "j", "tab"):
                    sel = (sel + (-1 if key in ("up", "k") else 1)) % len(choices)
                if key in ("enter", " "):
                    break
            what = choices[sel][1]
            if what == "demo":
                flags = [*flags, "--demo"]
                db = data_dir() / "demo.db"
                what = "profile"
            first = {"wrapped": ("Your Wrapped", ["wrapped"]), "profile": ("How I work", ["profile"]),
                     "interview": ("HUMAN.md", ["human", "--interview"]), "doctor": ("Doctor", ["doctor"])}[what]
            if show(*first) == "quit":
                return
        while True:
            cols, rows = size()
            draw(screen(st, s, demo() + _info(db), cols, rows))
            s, action = step(s, read_key())
            if action == "quit":
                return
            if action in ("help", "doctor"):
                label, cmd = KEYS["?" if action == "help" else "d"]
                if show(label, cmd) == "quit":
                    return
                continue
            if action != "run":
                continue
            label, _, cmd = MENU[s.sel]
            query, done = None, "again"
            while done == "again":
                if cmd == ["search"]:
                    query = ask(label, "Search for: ")
                    if not query:
                        break
                done = show(label, cmd, query)
            if done == "quit":
                return
    finally:
        if resized:
            signal.signal(resized, before)
        out.write("\x1b[r\x1b[?25h\x1b[?1049l")
        out.flush()

"""vibewrapped: find what you and your AI tools said, read it in context, and measure how you work with them.

  vibewrapped                     in a terminal: the app, to pick with the arrow keys
  vibewrapped --demo              the same, on made-up data: try it before it reads your history
  vibewrapped search [WORDS]      find anything you or an AI said; with no words, your recent conversations
  vibewrapped show SESSION [MSG]  read part of a past conversation, around one message
  vibewrapped friction            what you correct, interrupt and reject, and where you said it
  vibewrapped profile             how you work, measured, and what changed
  vibewrapped voice [--write]     how you write, measured, for anything written in your name (--samples FOLDER)
  vibewrapped human               your HUMAN.md: a file in your own words that any AI tool can read (--add)
  vibewrapped stats               your overview: activity, streaks, tools, models, tokens
  vibewrapped limits              where usage limits, context and errors slow you down
  vibewrapped projects            where your hours go, per project
  vibewrapped wrapped             your year as slides and video to share (--year 2025, --month, --week, --today)
  vibewrapped card                the same as a card, with no project names or text
  vibewrapped keep [on|off]       keep conversations after their tool deletes them (off unless you turn it on)
  vibewrapped forget SESSION      remove a conversation for good, and never read it again
  vibewrapped exclude PROJECT     leave a whole project out
  vibewrapped doctor              which tools were found, how much is indexed, and what to fix
  vibewrapped sources             which tools were found, and where
  vibewrapped index               rebuild the index now
  vibewrapped skill install       install the agent skill for Claude Code, Codex and OpenCode
  vibewrapped sql "SELECT …"      query the index directly (read-only)
  vibewrapped help [COMMAND]      every command, grouped, or every option of one

Every report takes --today, --week, --month, --year [YYYY], --days N or --all.

Everything stays on this computer. Logs are only read; the index lives in
~/.local/share/vibewrapped/ and can be deleted at any time.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import webbrowser
from collections import Counter
from datetime import date
from importlib import resources
from pathlib import Path

from . import (
    CREDIT,
    __version__,
    cards,
    command,
    commits,
    console,
    demo_mode,
    doctor,
    human,
    human_ui,
    insights,
    keeping,
    profile,
    render,
    resume,
    story,
    typed,
    voice,
)
from .config import Config, config_path, data_dir, default_db, write_private
from .history import lock
from .index import build, is_stale, make_ctx, must_rebuild
from .sources import all_sources

PERIODS = {"today": 1, "week": 7, "month": 30}
WRAPS_A_YEAR = {"card", "wrapped"}  # with no period given, these cover the calendar year
DEFAULT_DAYS = {"overview": 365, "card": 365, "wrapped": 365, "limits": 30, "friction": 90, "projects": 30, "profile": 180,
                "voice": 365, "search": None}  # None: everything, unless a period is named


def _common(default=None) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, argument_default=default)
    g = common.add_argument_group("scope")
    g.add_argument("--days", type=int, help="look back this many days (default depends on the view)")
    for flag, n in PERIODS.items():
        g.add_argument(f"--{flag}", dest="period", action="store_const", const=flag,
                       help=f"{'just today' if n == 1 else f'the last {n} days'}")
    g.add_argument("--year", metavar="YYYY", help="a calendar year: this one so far, or the one you name (--year 2025)")
    g.add_argument("--all", action="store_true", help="all time")
    g.add_argument("--source", help="only one tool, e.g. claude-code, codex, opencode")
    g.add_argument("--project", help="only one project")
    o = common.add_argument_group("output")
    o.add_argument("--json", action="store_true", help="machine-readable output (for agents and scripts)")
    o.add_argument("--no-color", action="store_true")
    i = common.add_argument_group("index")
    i.add_argument("--db", type=Path, help="index location (default ~/.local/share/vibewrapped/vibewrapped.db)")
    i.add_argument("--refresh", action="store_true", help="rebuild the index first")
    i.add_argument("--no-refresh", action="store_true", help="never rebuild automatically")
    i.add_argument("--demo", action="store_true", help="try it on made-up data, without reading your history")
    return common


def _parser() -> argparse.ArgumentParser:
    # Flags work before or after the command; subcommands only set the ones given to them.
    top, common = _common(), _common(argparse.SUPPRESS)

    ap = argparse.ArgumentParser(prog=command(), description=typed(__doc__ or ""), parents=[top],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"vibewrapped {__version__}\n{CREDIT}")
    sub = ap.add_subparsers(dest="cmd", metavar="")
    for name, hlp in [("stats", "overview (same as no command)"), ("limits", "usage limits, context and errors"),
                      ("friction", "corrections, interrupts, failing commands"), ("projects", "time per project"),
                      ]:
        sub.add_parser(name, parents=[common], help=hlp)
    p = sub.add_parser("card", parents=[common], help="shareable summary", epilog=cards.FOR_FUN)
    p.add_argument("--style", choices=[*cards.STYLES, "all"], default=cards.STYLES[0],
                   help=f"look of the card (default {cards.STYLES[0]}; 'all' shows every style)")
    p = sub.add_parser("wrapped", parents=[common], help="story slides for any period, as images", epilog=cards.FOR_FUN)
    p.add_argument("--out", type=Path, help="folder to write to (default ~/.local/share/vibewrapped/wrapped/…)")
    p.add_argument("--png", action="store_true", help="also save PNGs (uses Chrome, Edge or Chromium if installed)")
    p.add_argument("--video", nargs="?", const="story", choices=["story", "square", "wide"],
                   help="also save the animated story as MP4: story (9:16, default), square or wide "
                        "(uses Chrome, Edge or Chromium; ffmpeg if installed)")
    p.add_argument("--no-open", action="store_true", help="don't open the slides in your browser")
    p = sub.add_parser("profile", parents=[common], help="working-style profile")
    p.add_argument("--write", nargs="?", const="", metavar="PATH",
                   help="save it as markdown (default ~/.local/share/vibewrapped/profile.md)")
    p = sub.add_parser("human", parents=[common], help="your HUMAN.md: how any AI should work with you")
    p.add_argument("--show", action="store_true", help="print the file")
    p.add_argument("--path", action="store_true", help="print where the file is")
    p.add_argument("--add", metavar="TEXT", help="add a line in your own words")
    p.add_argument("--section", metavar="NAME", help=f"where --add goes: {', '.join(human.SECTIONS)}")
    # Removed in 0.5 with the built-in suggestions; still accepted so an older skill gets told what to use instead.
    p.add_argument("--accept", nargs="+", metavar="ID", help=argparse.SUPPRESS)
    p.add_argument("--dismiss", nargs="+", metavar="ID", help=argparse.SUPPRESS)
    p.add_argument("--interview", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--connect", action="store_true", help="hand the file to your agents")
    p.add_argument("--export", metavar="PATH", help="copy the file somewhere")
    p.add_argument("--dry-run", action="store_true", help="show the change without saving it")
    p.add_argument("--yes", action="store_true", help="save without asking again (you have seen the change)")
    p = sub.add_parser("voice", parents=[common], help="how you write, measured, for anything written in your name")
    p.add_argument("--write", nargs="?", const="", metavar="PATH",
                   help="save it as markdown (default ~/.local/share/vibewrapped/voice.md)")
    p.add_argument("--samples", type=Path, metavar="FOLDER",
                   help="also read .txt and .md files you wrote yourself (only read, never stored)")
    p.add_argument("--examples", action="store_true",
                   help="add a few short sentences from --samples as examples (never from your prompts)")
    p = sub.add_parser("search", parents=[common], help="find what you or an AI said; with no words, recent conversations")
    p.add_argument("query", nargs="*", help="words to find (leave out to list your recent conversations)")
    p.add_argument("--me", action="store_true", help="only what you sent")
    p.add_argument("--ai", action="store_true", help="only what the AI answered")
    p.add_argument("--limit", type=int, default=15)
    p = sub.add_parser("show", parents=[common], help="read part of a conversation")
    p.add_argument("session", help="a session id from search, or the start of one")
    p.add_argument("message", nargs="?", default="", metavar="MESSAGE",
                   help="the message to read around: its reference from search (m3fa92c01bd), or a position "
                        "(default: from the start)")
    p.add_argument("--before", type=int, default=3, help="messages to show before it (default 3)")
    p.add_argument("--after", type=int, default=8, help="messages to show after it (default 8)")
    p.add_argument("--full", action="store_true", help="print every message whole, however long")
    p = sub.add_parser("keep", parents=[common], help="keep conversations after their tool deletes them (off by default)")
    p.add_argument("action", nargs="?", choices=["on", "off", "clear", "status"],
                   help="on: keep a copy of every conversation; off: stop, deleting nothing; clear: delete the copies")
    p.add_argument("--yes", action="store_true", help="do it without asking again (you have read what it does)")
    p = sub.add_parser("forget", parents=[common], help="remove a conversation for good, and never read it again")
    p.add_argument("sessions", nargs="*", metavar="SESSION", help="session ids from search, or the start of one")
    p.add_argument("--undo", metavar="ID", help="stop forgetting one conversation (its whole id)")
    p.add_argument("--dry-run", action="store_true", help="show what would be forgotten and change nothing")
    p.add_argument("--yes", action="store_true", help="do it without asking again (you have read what it does)")
    p = sub.add_parser("exclude", parents=[common], help="leave a whole project out of the index and the kept copies")
    p.add_argument("project_name", nargs="?", metavar="PROJECT", help="the project to leave out (none: list them)")
    p.add_argument("--remove", action="store_true", help="read the project again")
    p.add_argument("--dry-run", action="store_true", help="show what would go and change nothing")
    p.add_argument("--yes", action="store_true", help="do it without asking again (you have read what it does)")
    sub.add_parser("doctor", parents=[common], help="which tools were found, and what to fix")
    sub.add_parser("sources", parents=[common], help="list detected tools")
    sub.add_parser("index", parents=[common], help="rebuild the index")
    p = sub.add_parser("skill", parents=[common], help="install the agent skill")
    p.add_argument("action", choices=["install", "print"])
    p.add_argument("--target", action="append", choices=["claude", "codex", "opencode", "agents"],
                   help="where to install (default: every tool found)")
    p = sub.add_parser("sql", parents=[common], help="run a read-only SQL query")
    p.add_argument("query")
    p = sub.add_parser("help", parents=[common], help="every command, grouped")
    p.add_argument("topic", nargs="?", metavar="COMMAND", help="show every option of one command")
    return ap


def _wants_menu(args) -> bool:
    """`vibewrapped` alone, typed by a person in a terminal: open the menu. Agents and pipes get the overview."""
    scoped = args.period or args.days or args.year or args.all or args.source or args.project or args.json or args.refresh
    return (args.cmd is None and not scoped and sys.stdin.isatty() and sys.stdout.isatty()
            and os.environ.get("TERM") != "dumb")


def _db_path(args) -> Path:
    if args.demo:
        return data_dir() / "demo.db"
    return args.db or default_db()


def _unread_note(info: dict) -> str:
    n = int(info.get("unread_files", 0))
    return f"  {n:,} log{'s' if n != 1 else ''} could not be read this time: `vibewrapped doctor` says which\n" if n else ""


def _ensure_index(args, cfg: Config) -> Path:
    db = _db_path(args)
    if args.demo:
        if not db.exists() or is_stale(db, -1) or args.refresh:
            from .demo import demo_results

            build(db, cfg, results=demo_results(), quiet=True)
        return db
    # An index built before something was forgotten or left out is rebuilt before it is read, whatever was asked.
    def due() -> bool:
        return must_rebuild(db) or (not args.no_refresh and is_stale(db, cfg.max_age_minutes))

    if args.refresh or due():
        with lock():  # if another vibewrapped was building, wait for it, then see whether there is anything left to do
            if args.refresh or due():
                if sys.stderr.isatty() and not args.json:
                    sys.stderr.write("  indexing your AI history…\n")
                info = build(db, cfg, quiet=args.json)
                n = sum(int(v) for k, v in info.items() if k.startswith("sessions:"))
                if sys.stderr.isatty() and not args.json:
                    sys.stderr.write(f"  indexed {n:,} sessions in {float(info['seconds']):.0f}s\n" + _unread_note(info))
    elif not db.exists():
        raise SystemExit(f"No index at {db}. Run `vibewrapped index`.")
    return db


def _years(argv: list[str]) -> list[str]:
    """`--year` takes an optional year: `--year 2025` becomes `--year=2025`, and `--year` alone `--year=this`,
    so the word after it (a command, a search query) is never mistaken for one."""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--year":
            named = i + 1 < len(argv) and re.fullmatch(r"\d{4}", argv[i + 1])
            out.append(f"--year={argv[i + 1]}" if named else "--year=this")
            i += 2 if named else 1
        else:
            out.append(argv[i])
            i += 1
    return out


def _scope(args, con, view: str) -> insights.Scope:
    period = getattr(args, "period", None)
    today = None
    if args.demo:
        row = con.execute("SELECT max(timestamp) FROM messages").fetchone()
        today = date.fromisoformat(row[0][:10]) if row and row[0] else None
    now = today or date.today()
    year = args.year
    if not (year or args.all or args.days or period) and view in WRAPS_A_YEAR:
        year = str(now.year - 1 if now.month == 1 else now.year)  # in January the year to wrap is the one that just ended
    if year and not (args.all or args.days or period):
        if year != "this" and not re.fullmatch(r"\d{4}", year):
            raise SystemExit(f"--year takes a year, like --year {now.year}.")
        y = now.year if year == "this" else int(year)
        if y > now.year:
            raise SystemExit(f"{y} hasn't started yet.")
        return insights.for_year(con, y, today=now, source=args.source, project=args.project)
    days = None if args.all else (args.days or PERIODS.get(period or "") or DEFAULT_DAYS.get(view, 365))
    return insights.Scope(con, days=days, source=args.source, project=args.project, today=today)


def _known_project(args, con):
    """Search in a project by its name or a part of it. A name nobody has: say so and list the ones there are,
    instead of "no matches"."""
    if not args.project:
        return
    name, near = insights.resolve_project(con, args.project)
    if name is None:
        raise SystemExit(f"No project named {args.project!r} in your history. " +
                         (f"Did you mean: {', '.join(near)}?" if near else "No session has a project yet."))
    args.project = name


def _period(sc: insights.Scope) -> dict:
    return {"days": sc.days, "year": sc.year}


def _short(path: Path) -> str:
    """A path as people write it: ~ for the home folder."""
    try:
        return "~/" + str(path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def _default_voice(args) -> Path:
    return data_dir() / ("demo-voice.md" if args.demo else "voice.md")


# Raised when a key of --json output is renamed or removed; new keys don't raise it.
# 2: `profile` lost `adaptations` and `questions`, `friction` lost `rule_candidates`, `voice` lost `rules` and its
#    `feedback` items `short` and `rule` (nothing suggests rules now); `voice` also lost `commits`.
JSON_SCHEMA = 2


def _print_json(obj):
    if isinstance(obj, dict):
        obj = {"schema_version": JSON_SCHEMA, **obj}
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _skill_text() -> str:
    try:
        return (resources.files("vibewrapped") / "skill" / "SKILL.md").read_text()
    except (FileNotFoundError, ModuleNotFoundError, NotADirectoryError):
        return (Path(__file__).resolve().parents[2] / "skills" / "vibewrapped" / "SKILL.md").read_text()


def _skill_install(targets: list[str] | None) -> list[str]:
    home = Path.home()
    dirs = {"claude": home / ".claude" / "skills", "codex": home / ".codex" / "skills",
            "opencode": home / ".config" / "opencode" / "skills", "agents": home / ".agents" / "skills"}
    if not targets:
        targets = [t for t, parent in (("claude", home / ".claude"), ("codex", home / ".codex")) if parent.exists()]
        # OpenCode also reads ~/.claude/skills; only add its own folder when Claude Code isn't installed.
        if (home / ".config" / "opencode").exists() and "claude" not in targets:
            targets.append("opencode")
        targets = targets or ["agents"]
    text, done = _skill_text(), []
    for t in targets:
        dest = dirs[t] / "vibewrapped" / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        state = "unchanged" if dest.exists() and dest.read_text() == text else ("updated" if dest.exists() else "installed")
        if state != "unchanged":
            dest.write_text(text)
        done.append(f"{state:9} {dest}")
    return done


def main(argv: list[str] | None = None):
    try:
        _main(argv)
    except SystemExit as stop:  # a message that names a command names it the way this person runs it
        if isinstance(stop.code, str):
            raise SystemExit(typed(stop.code)) from None
        raise


def _main(argv: list[str] | None = None):
    args = _parser().parse_args(_years(sys.argv[1:] if argv is None else list(argv)))
    demo_mode(args.demo)  # every command this run suggests keeps --demo
    cmd = args.cmd or "stats"
    st = render.Style(False if args.no_color or args.json else None)
    cfg = Config.load()

    if _wants_menu(args):
        flags = [f for f, on in (("--demo", args.demo), ("--no-color", args.no_color), ("--no-refresh", args.no_refresh))
                 if on] + (["--db", str(args.db)] if args.db else [])
        ctx = make_ctx(cfg)
        found = [m.LABEL for m in all_sources() if m.NAME not in cfg.disabled and m.locations(ctx)]
        console.run(flags, st, _db_path(args), found)
        return
    if cmd == "help":
        if args.topic:
            _parser().parse_args([args.topic, "--help"])
        print(console.help_text(st))
        return
    if cmd == "doctor":
        d = doctor.checks(cfg, _db_path(args), _skill_text(), args.demo)
        if args.json:
            _print_json(d)
        else:
            print(doctor.render_text(st, d))
        return
    if cmd == "skill":
        if args.action == "print":
            print(_skill_text())
            return
        for line in _skill_install(args.target):
            print("  " + line)
        print("  Restart your agent, then ask it things like “what did we decide about auth last week?”")
        return
    if cmd == "human":
        human_ui.run(args, cfg, st)
        return
    if cmd == "sources":
        ctx = make_ctx(cfg)
        rows = []
        for mod in all_sources():
            locs = mod.locations(ctx)
            rows.append({"source": mod.NAME, "label": mod.LABEL, "found": bool(locs), "disabled": mod.NAME in cfg.disabled,
                         "locations": [str(p) for p in locs]})
        if args.json:
            _print_json(rows)
            return
        print()
        for r in rows:
            mark = "●" if r["found"] and not r["disabled"] else st.dim("○")
            where = ", ".join(r["locations"]) if r["found"] else "not found"
            print(f"  {mark} {r['label'].ljust(26)} {st.dim(where)}" + (st.dim("  (disabled)") if r["disabled"] else ""))
        print(st.dim(f"\n  index   {default_db()}\n  config  {config_path()}" + ("" if config_path().exists() else " (none)")))
        print(st.dim(f"  imports {data_dir() / 'imports'}/*.jsonl\n"))
        for mod in all_sources():
            note = getattr(mod, "retention_note", lambda _ctx: None)(ctx)
            if note:
                print(render.fit("  " + st.accent("!") + " " + note + "\n"))
        return
    if cmd == "index":
        db = _db_path(args)
        if args.demo:
            from .demo import demo_results

            info = build(db, cfg, results=demo_results(), quiet=True)
        else:
            info = build(db, cfg, quiet=args.json)
        if args.json:
            _print_json(info)
        else:
            counts = ", ".join(f"{k.split(':', 1)[1]} {int(v):,}" for k, v in info.items() if k.startswith("sessions:"))
            print(f"  indexed {counts or 'nothing'} in {float(info['seconds']):.0f}s → {db}")
            if int(info.get("secrets_redacted", 0)):
                print(st.dim(f"  masked {info['secrets_redacted']} key-like strings"))
            print(_unread_note(info), end="")
        return

    if cmd in ("keep", "forget", "exclude"):
        def emit(d: dict, text: str):
            _print_json(d) if args.json else print(text)

        if cmd == "keep":
            keeping.keep(args, cfg, st, _db_path(args), emit)
        else:
            getattr(keeping, cmd)(args, cfg, st, _db_path(args), emit)
        return

    db = _ensure_index(args, cfg)
    con = insights.open_db(db)
    try:
        _report(cmd, args, con, st)
    except BrokenPipeError:
        pass
    finally:
        con.close()


def _report(cmd: str, args, con: sqlite3.Connection, st: render.Style):
    if cmd == "stats":
        d = insights.overview(_scope(args, con, "overview"))
        _print_json(d) if args.json else print(render.overview(st, d))
    elif cmd == "limits":
        sc = _scope(args, con, "limits")
        d = insights.limits(sc)
        _print_json(d) if args.json else print(render.limits(st, d, _period(sc)))
    elif cmd == "friction":
        sc = _scope(args, con, "friction")
        d = insights.friction(sc)
        _print_json(d) if args.json else print(render.friction(st, d, _period(sc)))
    elif cmd == "projects":
        sc = _scope(args, con, "projects")
        d = insights.projects(sc)
        if args.demo:
            from .demo import demo_commits

            per = Counter(c["project"] for c in demo_commits() if not sc.start or c["date"] >= sc.start.isoformat())
        else:
            per = commits.counts(sc)
        for r in d if per else []:
            r["commits"] = per.get(r["project"])
        _print_json(d) if args.json else print(render.projects(st, d, _period(sc)))
    elif cmd == "profile":
        sc = _scope(args, con, "profile")
        sig = profile.signals(sc)
        moved = profile.changes(sc)
        if args.write is not None:
            path = Path(args.write).expanduser() if args.write else data_dir() / "profile.md"
            if args.demo and not args.write:
                path = data_dir() / "demo-profile.md"
            voice_md = _default_voice(args)
            mine = human.default_path(Config.load(), args.demo)
            if not args.write and mine.is_file():  # one place for instructions: never two files that disagree
                raise SystemExit(f"Your instructions for agents now live in {mine}; `vibewrapped human` adds to it. "
                                 f"{path} was left as it is. To save this report somewhere, name a file: --write PATH.")
            if why := profile.refusal(path, bool(sig.get("enough_data"))):
                raise SystemExit(why)
            write_private(path, profile.markdown(sig, profile.read_own_words(path), _short(voice_md)))
            if args.json:
                _print_json({"path": str(path), "signals": sig, "changes": moved})
            else:
                print(render.profile(st, sig, moved))
                print(f"  Saved to {path}. Fill in “In my own words”; it is kept when you run this again.")
                print(st.dim(typed("  Instructions for your agents go in your HUMAN.md, in your own words: "
                                   "`vibewrapped human`.")))
                print()
            return
        if args.json:
            _print_json({"signals": sig, "changes": moved})
        else:
            print(render.profile(st, sig, moved))
    elif cmd == "voice":
        if args.examples and not (args.samples or args.demo):
            raise SystemExit("--examples needs --samples: examples only ever come from files you choose, "
                             "never from your prompts.")
        sc = _scope(args, con, "voice")
        if args.samples:
            try:
                samples = voice.read_samples(args.samples)
            except FileNotFoundError as e:
                raise SystemExit(str(e)) from None
            where = _short(args.samples.expanduser().resolve())
        elif args.demo:
            from .demo import demo_samples

            samples, where = demo_samples(), "generated demo writing"
        else:
            samples, where = None, None
        v = voice.collect(sc, samples, where, examples=args.examples)
        if args.write is not None:
            path = Path(args.write).expanduser() if args.write else _default_voice(args)
            if why := profile.refusal(path, bool(v.get("enough_data")), "voice file"):
                raise SystemExit(why)
            write_private(path, voice.markdown(v, profile.read_own_words(path)))
            if args.json:
                _print_json({"path": str(path), "voice": v})
            else:
                print(render.voice(st, v))
                print(f"  Saved to {path}. Fill in “In my own words”; it is kept when you run this again.\n")
            return
        _print_json(v) if args.json else print(render.voice(st, v))
    elif cmd == "card":
        sc = _scope(args, con, "card")
        d, lim, fr = insights.overview(sc), insights.limits(sc), insights.friction(sc)
        sig = {**profile.signals(sc), "moments": insights.moments(sc)}  # the cards read both
        if args.json:
            _print_json({"hours": d["hours"], "active_days": d["active_days"], "sessions": d["sessions"],
                         "prompts": d["prompts"], "tokens": d["tokens"]["total"],
                         "sources": [{"source": s["source"], "share": s["share"]} for s in d["sources"]],
                         "longest_streak": d["longest_streak"], "limit_hits": lim["hits_total"],
                         "turns_stopped": fr["interrupts"]})
        else:
            for style in cards.STYLES if args.style == "all" else [args.style]:
                print(cards.render(style, st, d, lim, fr, sig))
    elif cmd == "wrapped":
        sc = _scope(args, con, "wrapped")
        if not insights.overview(sc)["sessions"]:  # never a story of zeros
            raise SystemExit("Nothing to wrap: no AI sessions in this period. Try a longer one (--year, --all), "
                             "or run `vibewrapped doctor` to see which tools were found.")
        sig = {**profile.signals(sc), "moments": insights.moments(sc)}  # the cards read both
        x = story.collect(insights.overview(sc), insights.limits(sc), insights.friction(sc), sig)
        tag = re.sub(r"[^a-z0-9]+", "-", x["period"]["tag"].lower()).strip("-")
        out = args.out or data_dir() / "wrapped" / f"{'demo-' if args.demo else ''}{tag}-{x['period']['end']}"
        paths = story.write(x, out, demo=args.demo)
        pngs = story.to_png(paths["slides"]) if args.png else []
        if args.video and not args.json:
            print(f"\n  {st.dim('Recording the story video (about 30 seconds)…')}")
        video = story.to_video(out, args.video) if args.video else None
        if args.json:
            _print_json({**paths, "pngs": pngs, "video": video, "story": x})
            return
        print(cards.render("character", st, insights.overview(sc), insights.limits(sc), insights.friction(sc), sig), end="")
        print(f"\n  {st.accent('✦')} {st.bold(x['period']['big'])} wrapped: {len(paths['slides'])} slides")
        print(f"  {st.dim(paths['page'])}")
        first = story.covered_from(x["period"])
        if first and first != x["period"]["start"]:
            day = date.fromisoformat(first)
            print("  " + st.dim(f"Your history on this computer starts on {day:%b} {day.day}, {day.year}, so the story "
                                "covers it from there."))
        if args.png:
            print(f"  {len(pngs)} PNGs saved next to it" if pngs else
                  "  No Chrome, Edge or Chromium found for PNGs; use “Save all as PNG” on the page instead.")
        if args.video:
            print(f"  Video: {st.dim(video)}" if video else
                  "  Couldn't record the video here (needs Chrome, Edge or Chromium); use “Save video” on the page.")
        print()
        if not args.no_open:
            webbrowser.open(Path(paths["page"]).as_uri())
    elif cmd == "search":
        who = "me" if args.me else "ai" if args.ai else "all"
        q = " ".join(args.query)
        _known_project(args, con)
        sc = _scope(args, con, "search")
        narrowed = " · ".join(x for x in (
            args.source, args.project, render.period_label(_period(sc)) if (sc.days or sc.year) else "") if x)
        if not q.strip():  # no words: the conversations themselves, most recent first
            rows = insights.recent(sc, args.limit)
            _print_json(rows) if args.json else print(render.recent(st, rows, narrowed))
            return
        rows = insights.search(con, q, args.limit, who, scope=sc)
        if args.json:
            for r in rows:
                r["hit"] = (r["hit"] or "").replace("\x01", "[").replace("\x02", "]")
            _print_json(rows)
        else:
            print(render.search(st, rows, q, narrowed))
    elif cmd == "show":
        sid = insights.find_session(con, args.session)
        at, lost = insights.find_message(con, sid, args.message) if sid else (None, None)
        rows = insights.session_excerpt(con, sid, at or 0, before=args.before, after=args.after) if sid and not lost else []
        meta = con.execute("SELECT id, source, project, title, started_at, source_path, kept, client FROM sessions"
                           " WHERE id = ?", (sid,)).fetchone()
        calls = insights.tool_calls_after(con, sid, rows) if sid else []
        again = None if args.demo or not sid else resume.of_session(con, sid)  # made-up sessions exist in no tool
        if args.json:
            _print_json({"session": dict(meta) if meta else None, "messages": rows, "tool_calls": calls,
                         "resume": again, **({"problem": lost} if lost else {})})
            return
        if not meta:
            raise SystemExit(f"No session {args.session}. Copy the id from `vibewrapped search`: "
                             "the whole id, or enough of its start to match only one.")
        if lost:
            raise SystemExit(typed(f"{lost}\nRead it from the start: vibewrapped show {sid}"))
        print(f"\n  {st.bold(meta['title'] or meta['id'])}  {st.dim(' · '.join(x for x in (meta['source'], meta['project'], (meta['started_at'] or '')[:10]) if x))}\n")
        for m in rows:
            who = render.who_label(st, m)
            text = m["text"] if args.full or len(m["text"]) < 1500 else (
                m["text"][:1500] + f" … [{len(m['text']) - 1500:,} more characters: --full]")
            mark = st.accent("▸") if at is not None and m["seq"] == at else " "
            print(f" {mark}{st.dim(str(m['seq']).rjust(4))} {who}  " + text.replace("\n", "\n            "))
            did = [c for c in calls if c["after_seq"] == m["seq"]]
            if did:
                print(st.dim("            " + render.tools_line(did, render.width() - 13)))
        here = next((m for m in rows if at is not None and m["seq"] == at), None)
        if here:  # the line that finds this message again, whatever a later rebuild does to its position
            print(st.dim(typed(f"\n  this message: vibewrapped show {sid} {here['ref']}")))
        if meta["kept"]:  # the path is where its log was; what is shown comes from vibewrapped's kept copy
            print(st.dim(f"\n  {render.kept_label(meta['kept'])} (it was {meta['source_path']})\n"))
        elif meta["client"] == "history-only":  # Claude Code keeps what you typed after it deletes the conversation
            print(st.dim(render.fit(f"\n  Only your prompts are left of this one, in {meta['source_path']}: Claude Code "
                                    "deleted its transcript, so the answers are gone and it cannot be resumed.\n")))
        else:
            print(st.dim(f"\n  full transcript: {meta['source_path']}"))
            if again and again["available"]:  # said, never run: the line is whole so it can be copied
                print(st.dim(f"\n  to continue it in {again['tool']}"
                             + (f", in {again['cwd']}" if os.name == "nt" else "") + ":") + f"\n    {again['command']}")
            print()
    elif cmd == "sql":
        cur = con.execute(args.query)
        cols = [c[0] for c in cur.description or []]
        rows = cur.fetchall()
        if args.json:
            _print_json([dict(zip(cols, r, strict=True)) for r in rows])
        else:
            print("\t".join(cols))
            for r in rows:
                print("\t".join("" if v is None else str(v) for v in r))


if __name__ == "__main__":
    main()

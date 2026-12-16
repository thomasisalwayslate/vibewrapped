"""Turn your local AI coding logs into a Wrapped. Run with --demo for a fictional year."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sqlite3
import sys
import webbrowser
from contextlib import closing
from datetime import date
from pathlib import Path

from . import CREDIT, __version__, cards, command, demo_mode, insights, profile, render, story, typed
from .config import Config, data_dir
from .demo import demo_results
from .index import populate

PERIODS = {"today": 1, "week": 7, "month": 30}


def _common(default=None) -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False, argument_default=default)
    g = common.add_argument_group("scope")
    g.add_argument("--days", type=int, help="look back this many days")
    for flag, n in PERIODS.items():
        g.add_argument(f"--{flag}", dest="period", action="store_const", const=flag,
                       help=f"{'just today' if n == 1 else f'the last {n} days'}")
    g.add_argument("--year", metavar="YYYY", help="a calendar year: this one so far, or the one you name (--year 2025)")
    g.add_argument("--all", action="store_true", help="all time")
    g.add_argument("--source", help="only one tool, e.g. claude-code, codex, cursor, hermes, copilot-cli")
    g.add_argument("--project", help="only one project")
    o = common.add_argument_group("output")
    o.add_argument("--json", action="store_true", help="machine-readable output (for agents and scripts)")
    o.add_argument("--no-color", action="store_true")
    common.add_argument("--demo", action="store_true", help="use made-up data without reading your logs")
    return common


def _slides(p: argparse.ArgumentParser) -> None:
    slides = p.add_argument_group("slides", argument_default=argparse.SUPPRESS)
    slides.add_argument("--out", type=Path, help="folder to write to (default ~/.local/share/vibewrapped/wrapped/…)")
    slides.add_argument("--png", action="store_true", help="also save PNGs (uses Chrome, Edge or Chromium if installed)")
    slides.add_argument("--video", nargs="?", const="story", choices=["story", "square", "wide"],
                        help="also save the animated story as a 60 fps MP4: story (9:16, default), square or wide "
                             "(uses Chrome, Edge or Chromium)")
    slides.add_argument("--gif", action="store_true", help="also save the story as a GIF (needs ffmpeg as well)")
    slides.add_argument("--no-open", action="store_true", help="don't open the slides in your browser")


def _parser() -> argparse.ArgumentParser:
    # Flags work before or after the command; subcommands only set the ones given to them.
    top, common = _common(), _common(argparse.SUPPRESS)

    ap = argparse.ArgumentParser(prog=command(), description=typed(__doc__ or ""), parents=[top],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"vibewrapped {__version__}\n{CREDIT}")
    ap.set_defaults(out=None, png=False, video=None, gif=False, no_open=False)
    _slides(ap)
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("card", parents=[common], help="shareable summary", epilog=cards.FOR_FUN)
    p.add_argument("--style", choices=[*cards.STYLES, "all"], default=cards.STYLES[0],
                   help=f"look of the card (default {cards.STYLES[0]}; 'all' shows every style)")
    p = sub.add_parser("wrapped", parents=[common], help="story slides for any period, as images", epilog=cards.FOR_FUN)
    _slides(p)
    sub.add_parser("help", parents=[common], help="show this help")
    return ap


def _years(argv: list[str]) -> list[str]:
    """`--year` takes an optional year: `--year 2025` becomes `--year=2025`, and `--year` alone `--year=this`,
    so the word after it (a command) is never mistaken for one."""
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


def _scope(args, con) -> insights.Scope:
    period = getattr(args, "period", None)
    today = None
    if args.demo:
        row = con.execute("SELECT max(timestamp) FROM messages").fetchone()
        today = date.fromisoformat(row[0][:10]) if row and row[0] else None
    now = today or date.today()
    year = args.year
    if not (year or args.all or args.days or period):
        year = str(now.year - 1 if now.month == 1 else now.year)  # in January the year to wrap is the one that just ended
    if year and not (args.all or args.days or period):
        if year != "this" and not re.fullmatch(r"\d{4}", year):
            raise SystemExit(f"--year takes a year, like --year {now.year}.")
        y = now.year if year == "this" else int(year)
        if y == 0:
            raise SystemExit("Use a calendar year from 0001 onwards.")
        if y > now.year:
            raise SystemExit(f"{y} hasn't started yet.")
        return insights.for_year(con, y, today=now, source=args.source, project=args.project)
    days = None if args.all else (args.days or PERIODS.get(period or "") or 365)
    return insights.Scope(con, days=days, source=args.source, project=args.project, today=today)


JSON_SCHEMA = 2


def _print_json(obj):
    if isinstance(obj, dict):
        obj = {"schema_version": JSON_SCHEMA, **obj}
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _utf8_out() -> None:
    """On Windows, output sent to a file or a pipe is written in the locale's code page, which has no room for the
    lines and dots of a report; write it in UTF-8, as on macOS and Linux. A console window is left as it is."""
    if os.name != "nt":
        return
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty() and stream.encoding.lower() not in ("utf-8", "utf8"):
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None):
    _utf8_out()
    try:
        _main(argv)
    except SystemExit as stop:  # a message that names a command names it the way this person runs it
        if isinstance(stop.code, str):
            raise SystemExit(typed(stop.code)) from None
        raise


def _main(argv: list[str] | None = None):
    args = _parser().parse_args(_years(sys.argv[1:] if argv is None else list(argv)))
    demo_mode(args.demo)  # every command this run suggests keeps --demo
    if args.cmd == "help":
        _parser().print_help()
        return
    if args.days is not None and args.days <= 0:
        raise SystemExit("--days must be positive.")
    if args.cmd == "card" and (args.out or args.png or args.video or args.gif or args.no_open):
        raise SystemExit("Slide export flags only apply to wrapped.")
    st = render.Style(False if args.no_color or args.json else None)
    with closing(sqlite3.connect(":memory:")) as con:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA temp_store=MEMORY")
        populate(con, Config() if args.demo else Config.load(), workers=max(1, (os.cpu_count() or 4) - 1),
                 quiet=args.json, results=demo_results() if args.demo else None)
        if con.execute("SELECT 1 FROM sources WHERE unread OR state='unreadable'").fetchone():
            print("Some logs could not be read. Your recap may be incomplete.", file=sys.stderr)
        sc = _scope(args, con)
        d = insights.overview(sc)
        if not d["sessions"]:
            raise SystemExit("Nothing to wrap: no AI sessions in this period. Try --all or --demo.")
        lim, fr = insights.limits(sc), insights.friction(sc)
        sig = {**profile.signals(sc), "moments": insights.moments(sc)}
        ai = insights.ai_side(sc)

    if args.cmd == "card":
        if args.json:
            _print_json({"hours": d["hours"], "active_days": d["active_days"], "sessions": d["sessions"],
                         "prompts": d["prompts"], "tokens": d["tokens"]["total"],
                         "sources": [{"source": s["source"], "share": s["share"]} for s in d["sources"]],
                         "longest_streak": d["longest_streak"], "limit_hits": lim["hits_total"],
                         "turns_stopped": fr["interrupts"]})
        else:
            for style in cards.STYLES if args.style == "all" else [args.style]:
                print(cards.render(style, st, d, lim, fr, sig))
    else:
        x = story.collect(d, lim, fr, sig, ai)
        tag = re.sub(r"[^a-z0-9]+", "-", x["period"]["tag"].lower()).strip("-")
        out = args.out or data_dir() / "wrapped" / f"{'demo-' if args.demo else ''}{tag}-{x['period']['end']}"
        paths = story.write(x, out, demo=args.demo)
        pngs = story.to_png(paths["slides"]) if args.png else []
        if (args.video or args.gif) and not args.json:
            print(f"\n  {st.dim('Making the story video (about 15 seconds)…')}")
        video = story.to_video(out, args.video or "story") if args.video or args.gif else None
        gif = story.to_gif(Path(video), Path(video).with_suffix(".gif")) if args.gif and video else None
        if args.json:
            _print_json({**paths, "pngs": pngs, "video": video, "gif": gif, "story": x})
            return
        print(cards.render("character", st, d, lim, fr, sig), end="")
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
        if args.video or args.gif:
            print(f"  Video: {st.dim(video)}" if video else
                  "  Couldn't make the video here (needs Chrome, Edge or Chromium); use “Save video” on the page.")
        if args.gif and video:
            print(f"  GIF: {st.dim(gif)}" if gif else "  Couldn't make the GIF (needs ffmpeg).")
        print()
        if not args.no_open:
            webbrowser.open(Path(paths["page"]).resolve().as_uri())

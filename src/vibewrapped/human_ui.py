"""`vibewrapped human`: the terminal side of HUMAN.md. Every change is shown before it is saved.

The file operations live in human.py; this module only asks, shows and prints. Without a terminal (an agent, a
pipe) nothing is asked: `--dry-run` shows the change, and the same command without it saves it.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import human, render, typed
from .config import Config, data_dir
from .render import Style


def _tty() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return "q"


def _wrap(text: str, indent: str = "    ", width: int = 92) -> list[str]:
    return render.wrap(text, min(width, shutil.get_terminal_size((100, 24)).columns - len(indent) - 2), indent)


def _bullet(text: str) -> list[str]:
    first, *rest = _wrap(text, "      ")
    return ["    • " + first.strip(), *rest]


def _old_profile(demo: bool) -> Path:
    return data_dir() / ("demo-profile.md" if demo else "profile.md")


def _carry(text: str, demo: bool) -> list[tuple[str, str]]:
    """Your own words from an older profile.md, only when there is no HUMAN.md yet."""
    return [] if text.strip() else human.migrate(human.read(_old_profile(demo)))


def _apply(st: Style, args, path: Path, old: str, new: str) -> bool:
    """Show what would be added, then save it if the person agrees. True when the file was written."""
    lines = human.added(old, new)
    if not lines:
        print("  Nothing to add: it is already in your HUMAN.md.")
        return False
    print(f"\n  {'This creates' if not old.strip() else 'This adds to'} {st.bold(human.tilde(path))}:\n")
    for x in lines:
        print(("    " + st.accent("+ ") + x).rstrip())
    print()
    if args.dry_run:
        print("  " + st.dim("Nothing was saved (--dry-run)."))
        return False
    if _tty() and not args.yes and _ask("  Save? [Y/n] ").lower() not in ("", "y", "yes"):
        print("  Nothing was saved.")
        return False
    try:
        human.save(path, old, new)
    except (human.Changed, ValueError) as e:
        raise SystemExit(str(e)) from None
    print(f"  Saved. {st.dim('It is yours: edit it in any editor.')}\n  "
          + st.dim("vibewrapped only ever adds lines you agree to."))
    return True


@dataclass
class Draft:
    """The HUMAN.md screen of the app: the file as it is, and the lines you typed that a save would add.
    Nothing is written until save(), and a save only ever adds."""
    path: Path
    old: str  # the file as it is on disk
    base: str  # and with the lines an older profile.md carries over
    lines: list[tuple[str, str]] = field(default_factory=list)  # (section, your line), not saved yet
    saved: int | None = None  # how many lines the last save added
    note: str = ""  # what the last save said

    @classmethod
    def open(cls, cfg: Config, demo: bool) -> Draft:
        path = human.default_path(cfg, demo)
        text = human.read(path)
        return cls(path, text, human.add_all(text, _carry(text, demo)))

    def new(self) -> str:
        """The file as it would be saved."""
        return human.add_all(self.base, self.lines)

    def ready(self) -> list[str]:
        """The lines of yours a save would add, without the bullet. (A first save also writes the file's opening.)"""
        return [x[2:] for x in human.added(self.old, self.new()) if x.startswith("- ")]

    def add(self, section: str, line: str) -> None:
        line = " ".join(line.split())
        if line:
            self.lines.append((section, line))
            self.note = ""

    def undo(self) -> None:
        if self.lines:
            self.lines.pop()
            self.note = ""

    def save(self) -> None:
        new, lines = self.new(), self.ready()
        try:
            if new != self.old:
                human.save(self.path, self.old, new)
        except (human.Changed, ValueError) as e:
            self.note = str(e)
            return
        self.saved, self.old, self.base, self.lines = len(lines), new, new, []
        self.note = (f"Saved {len(lines)} line{'s' if len(lines) != 1 else ''} to {human.tilde(self.path)}." if lines
                     else "Nothing to add.")


def _connect(st: Style, path: Path, demo: bool = False) -> None:
    rows = human.connections(path)
    how = {"import": "one line, loaded every session", "pointer": "one line; works when the agent opens the file",
           "paste": "copy the content in by hand; it will not update on its own"}
    print(f"\n  Handing {st.bold(human.tilde(path))} to your agents\n")
    for r in rows:
        mark = "●" if r["connected"] else st.dim("○")
        state = "connected" if r["connected"] else ("" if r["found"] else "not found on this computer")
        print(f"  {mark} {r['tool'].ljust(12)} {st.dim(how[r['how']])}" + (f"  {st.dim('· ' + state)}" if state else ""))
        if not r["connected"] and r["found"]:
            where = human.tilde(r["file"]) if r["file"] else ""
            print(f"      {st.dim('add to ' + where + ':' if where else 'paste into:')} {r['line']}")
    print("\n  " + st.dim(typed("With `vibewrapped skill install`, an agent can also read it with "
                                "`vibewrapped human --show`.")))
    print("  " + st.dim("A tool that runs in the cloud sends this file to its provider with your conversation, like any"))
    print("  " + st.dim("other instruction you give it. Write nothing in it you would not type into that tool."))
    claude = rows[0]
    if demo:
        print("\n  " + st.dim("This is the demo file: nothing is connected to your agents from here."))
    elif claude["found"] and not claude["connected"] and _tty():
        old, new = human.connect(claude["file"], claude["line"])
        print(f"\n  vibewrapped can add this one line to {human.tilde(claude['file'])} for you:\n\n    "
              + st.accent("+ ") + claude["line"] + "\n")
        if _ask("  Add it? [y/N] ").lower() in ("y", "yes"):
            claude["file"].parent.mkdir(parents=True, exist_ok=True)
            if human.read(claude["file"]) != old:
                raise SystemExit("That file changed just now. Nothing was added; try again.")
            claude["file"].write_text(new, encoding="utf-8")
            print("  Added. New Claude Code sessions will read your HUMAN.md.")
        else:
            print("  Nothing was changed.")
        if "vibewrapped/profile.md" in old:
            print("  " + st.dim("That file also imports the older profile.md. Remove that line yourself once HUMAN.md "
                                "says what you want."))
    print()


def run(args, cfg: Config, st: Style) -> None:
    path = human.default_path(cfg, args.demo)
    text = human.read(path)

    if args.accept or args.dismiss or args.interview:  # released in 0.4: say what to do instead, change nothing
        raise SystemExit(human.MOVED)
    if args.path:
        print(path)
        return
    if args.show:
        if not text.strip():
            raise SystemExit(f"No HUMAN.md yet at {path}. Add a first line with `vibewrapped human --add \"TEXT\"`.")
        print(text, end="" if text.endswith("\n") else "\n")
        return
    if args.export:
        target = Path(args.export).expanduser()
        target = target / human.NAME if target.is_dir() else target
        if not text.strip():
            raise SystemExit(f"No HUMAN.md yet at {path}. Add a first line with `vibewrapped human --add \"TEXT\"`.")
        if target.exists():
            raise SystemExit(f"{target} already exists, so it was left as it is. Choose another name.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        print(f"  Copied to {target}. It is a copy: changes to one do not reach the other.")
        return
    if args.connect:
        _connect(st, path, args.demo)
        return

    carry = _carry(text, args.demo)
    base = human.add_all(text, carry)  # a first HUMAN.md starts with what you wrote in profile.md

    if args.add:
        section = next((s for s in human.SECTIONS if s.lower() == (args.section or human.OWN_WORDS).lower()), args.section)
        new = human.add(base, section or human.OWN_WORDS, args.add)
        saved = _apply(st, args, path, text, new) if not args.json else _quiet(args, path, text, new)
        if args.json:
            print(json.dumps({"schema_version": human.SCHEMA, "path": str(path), "saved": saved,
                              "added": human.added(text, new)}, indent=2, ensure_ascii=False))
        return

    if args.json:
        info = human.summary(path, text)
        info["carried_from_profile"] = [line for _, line in carry]
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return

    print(f"\n  {st.bold('HUMAN.md')}  {st.dim(human.tilde(path))}")
    print("\n".join(st.dim(x) for x in _wrap("One file that tells any AI how to work with you. Every line in it is "
                                             "yours: nothing is written for you, and nothing is added without a yes.", "  ")))
    if carry:
        print("\n".join(_wrap(f"Found your profile.md: the {len(carry)} line{'s' if len(carry) != 1 else ''} you wrote "
                              "yourself will be copied in, word for word, with your first line. profile.md stays "
                              "where it is.", "  ")))
    if not text.strip():
        print("\n  " + st.dim("No file yet. It is made when you add a first line."))
    for name, lines in human.sections(text).items():
        print(f"\n  {st.bold(name)}")
        print("\n".join(x for line in lines for x in _bullet(line)))
    print(f"\n  {st.bold('Add a line, in your own words')}")
    print("  " + st.dim(typed('vibewrapped human --add "TEXT" --section NAME')))
    print("\n".join(st.dim(x) for x in _wrap("Sections: " + ", ".join(human.SECTIONS) + ".", "  ")))
    print(f"\n  {st.bold('Find what to write')}")
    print("  " + st.dim(typed("vibewrapped friction") + "          what you keep correcting, with where each was said"))
    print("  " + st.dim(typed("vibewrapped search WORDS --me") + " what you said about something, in your own words"))
    print("  " + st.dim(typed("vibewrapped human --connect") + "   hand the file to your agents") + "\n")


def _quiet(args, path: Path, old: str, new: str) -> bool:
    """Save without printing, for --json. Still nothing with --dry-run."""
    if args.dry_run or new == old:
        return False
    try:
        human.save(path, old, new)
    except (human.Changed, ValueError) as e:
        raise SystemExit(str(e)) from None
    return True

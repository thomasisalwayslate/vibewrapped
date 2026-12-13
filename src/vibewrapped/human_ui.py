"""`vibewrapped human`: the terminal side of HUMAN.md. Every change is shown before it is saved.

The file operations live in human.py; this module only asks, shows and prints. Without a terminal (an agent, a
pipe) nothing is asked: `--dry-run` shows the change, and the same command without it saves it.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import human, render, typed
from .config import Config, data_dir
from .render import Style

Load = Callable[[], tuple[list[dict], list[dict]]]  # -> (suggestions, questions), read from the index when needed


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
    print(f"  Saved. {st.dim('It is yours: edit it in any editor. vibewrapped only ever adds lines you agree to.')}")
    return True


def _review(st: Style, pend: list[dict], questions: list[dict], text: str) -> tuple[list[tuple[str, str]], dict[str, str], list[str]]:
    """One suggestion at a time: add it, reword it, skip it for now, or never see it again."""
    items: list[tuple[str, str]] = []
    accepted: dict[str, str] = {}
    dismissed: list[str] = []
    cols = shutil.get_terminal_size((100, 24)).columns
    room = min(78, cols - 16)  # what is left beside the 14-column label, so a narrow terminal wraps cleanly
    for n, s in enumerate(pend, 1):
        print(f"\n  {st.dim(f'{n} of {len(pend)} · {s['section']}')}")
        seen = _wrap(s["why"], "", room)
        print("\n".join(st.dim(("  Observed    " if i == 0 else " " * 14) + x) for i, x in enumerate(seen)))
        for q in s.get("evidence", [])[:3]:
            print("\n".join(st.dim(x) for x in _wrap(f"“{q}”", " " * 14)))
        rule = _wrap(s["rule"], "", room)
        print("\n".join((st.dim("  Suggested   ") if i == 0 else " " * 14) + st.bold(x) for i, x in enumerate(rule)))
        keys = " · ".join(f"{st.bold(k)} {st.dim(what)}" for k, what in (("a", "add"), ("e", "edit"), ("s", "skip"),
                                                                    ("n", "never again"), ("q", "stop")))
        a = _ask(f"  {keys}{', then Enter' if cols >= 72 else ''}  > ").lower()[:1]
        if a == "q":
            break
        if a == "a":
            items.append((s["section"], s["rule"]))
            accepted[s["id"]] = s["rule"]
        elif a == "e":
            mine = _ask("  Your wording: ")
            if mine and mine != "q":
                items.append((s["section"], mine))
                accepted[s["id"]] = mine
        elif a == "n":
            dismissed.append(s["id"])
    else:
        have = {k.lower() for k, v in human.sections(text).items() if v}
        for q in [q for q in questions if q["section"].lower() not in have]:
            print(f"\n  {st.dim(q['section'] + ' · only you can decide this, so nothing is suggested')}")
            print("\n".join(st.dim(x) for x in _wrap("Seen in your history: " + q["observed"] + ".", "  ")))
            mine = _ask(f"  {q['question']}\n  In your own words (Enter to skip): ")
            if mine == "q":
                break
            if mine:
                items.append((q["section"], mine))
    return items, accepted, dismissed


@dataclass
class Review:
    """The review inside the app: one card at a time, nothing written until save(). A card is a suggestion
    (add it, reword it, skip it, or never see it again) or a question only you can answer, in your own words."""
    path: Path
    state_file: Path
    old: str  # the file as it is on disk
    base: str  # and with the lines an older profile.md carries over
    cards: list[dict]
    answers: dict[int, tuple[str, str]] = field(default_factory=dict)  # card -> ("add" | "skip" | "never", the line)
    at: int = 0
    saved: int | None = None  # how many lines the last save added
    note: str = ""  # what the last save said

    @classmethod
    def open(cls, cfg: Config, demo: bool, suggestions: list[dict], questions: list[dict]) -> Review:
        path = human.default_path(cfg, demo)
        text = human.read(path)
        state_file = human.state_path(demo)
        have = {k.lower() for k, v in human.sections(text).items() if v}
        cards = [{**s, "kind": "suggestion"} for s in human.pending(suggestions, human.load_state(state_file), text)]
        cards += [{**q, "kind": "question"} for q in questions if q["section"].lower() not in have]
        return cls(path, state_file, text, human.add_all(text, _carry(text, demo)), cards)

    def new(self) -> str:
        """The file as it would be saved."""
        return human.add_all(self.base, [(self.cards[i]["section"], line) for i, (what, line) in
                                         sorted(self.answers.items()) if what == "add"])

    def ready(self) -> list[str]:
        """The lines of yours a save would add, without the bullet. (A first save also writes the file's opening.)"""
        return [x[2:] for x in human.added(self.old, self.new()) if x.startswith("- ")]

    def answer(self, what: str, line: str = "") -> None:
        """Answer the card you are on, then go to the next one without an answer."""
        if self.at >= len(self.cards):
            return
        card = self.cards[self.at]
        if what == "add":
            line = " ".join((line or card.get("rule", "")).split())
            if not line:
                return
        if what == "never" and card["kind"] != "suggestion":
            what = "skip"  # a question is never dismissed for good: it is only yours to answer
        self.answers[self.at] = (what, line)
        self.note = ""
        later = [i for i in range(self.at + 1, len(self.cards)) if i not in self.answers]
        self.at = later[0] if later else len(self.cards)

    def move(self, by: int) -> None:
        self.at = max(0, min(len(self.cards), self.at + by))

    def save(self) -> None:
        """Write the previewed lines, and remember what was accepted and what should never come back."""
        new, lines = self.new(), self.ready()
        ids = {w: {self.cards[i]["id"]: line for i, (what, line) in self.answers.items()
                   if what == w and self.cards[i]["kind"] == "suggestion"} for w in ("add", "never")}
        try:
            if new != self.old:
                human.save(self.path, self.old, new)
        except (human.Changed, ValueError) as e:
            self.note = str(e)
            return
        state = human.load_state(self.state_file)
        human.mark(state, list(ids["add"]), "accepted", ids["add"])
        human.mark(state, list(ids["never"]), "dismissed")
        if ids["add"] or ids["never"]:
            human.save_state(self.state_file, state)
        self.saved, self.old, self.base = len(lines), new, new
        self.note = (f"Saved {len(lines)} line{'s' if len(lines) != 1 else ''} to {human.tilde(self.path)}." if lines
                     else "Nothing to add." if not ids["never"] else "Noted.")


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


def run(args, cfg: Config, st: Style, load: Load) -> None:
    path = human.default_path(cfg, args.demo)
    state_file = human.state_path(args.demo)
    text = human.read(path)

    if args.path:
        print(path)
        return
    if args.show:
        if not text.strip():
            raise SystemExit(f"No HUMAN.md yet at {path}. Run `vibewrapped human` to make one.")
        print(text, end="" if text.endswith("\n") else "\n")
        return
    if args.export:
        target = Path(args.export).expanduser()
        target = target / human.NAME if target.is_dir() else target
        if not text.strip():
            raise SystemExit(f"No HUMAN.md yet at {path}. Run `vibewrapped human` to make one.")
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
    if args.interview:
        if not _tty():
            raise SystemExit("The interview needs a terminal. An agent can ask the questions itself and save each "
                             "answer with `vibewrapped human --add TEXT --section NAME`.")
        print("\n  A few questions, one at a time. Press Enter to skip any of them; q stops.\n")
        items = []
        for q, section, fmt in human.INTERVIEW:
            mine = _ask(f"  {st.bold(q)}\n  > ")
            if mine == "q":
                break
            if mine:
                items.append((section, fmt.format(mine)))
            print()
        _apply(st, args, path, text, human.add_all(base, items))
        return

    suggestions, questions = load()
    state = human.load_state(state_file)
    by_id = {s["id"]: s for s in suggestions}

    if args.accept or args.dismiss:
        unknown = [i for i in [*(args.accept or []), *(args.dismiss or [])] if i not in by_id]
        if unknown:
            raise SystemExit(f"No suggestion called {', '.join(unknown)}. `vibewrapped human --json` lists them.")
        bad = [i for i in args.accept or [] if by_id[i]["section"] not in human.SUGGESTED]
        if bad:
            raise SystemExit(f"{', '.join(bad)} can only be written in your own words (--add).")
        new = human.add_all(base, [(by_id[i]["section"], by_id[i]["rule"]) for i in args.accept or []])
        saved = False
        if args.accept:
            saved = _quiet(args, path, text, new) if args.json else _apply(st, args, path, text, new)
        if not args.dry_run:
            if saved:
                human.mark(state, args.accept, "accepted", {i: by_id[i]["rule"] for i in args.accept})
            human.mark(state, args.dismiss or [], "dismissed")
            if saved or args.dismiss:
                human.save_state(state_file, state)
        if args.json:
            print(json.dumps({"schema_version": human.SCHEMA, "path": str(path), "saved": saved,
                              "added": human.added(text, new), "dismissed": args.dismiss or []}, indent=2, ensure_ascii=False))
        return

    info = human.summary(path, text, suggestions, questions, state)
    if args.json:
        info["carried_from_profile"] = [line for _, line in carry]
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return

    pend = human.pending(suggestions, state, text)
    print(f"\n  {st.bold('HUMAN.md')}  {st.dim(human.tilde(path))}")
    print("\n".join(st.dim(x) for x in _wrap("One file that tells any AI how to work with you. Yours to edit; nothing "
                                             "is added without a yes.", "  ")))
    if pend and _tty():
        seen = f" in {pend[0]['period']}" if pend[0].get("period") else ""
        print("\n".join(st.dim(x) for x in _wrap(f"A suggestion is a guess from what was observed{seen}. It is only "
                                                 "yours once you add it.", "  ")))
    if carry:
        print("\n".join(_wrap(f"Found your profile.md: the {len(carry)} line{'s' if len(carry) != 1 else ''} you wrote "
                              "yourself will be copied in, word for word. profile.md stays where it is.", "  ")))
    if not _tty():
        for name, lines in human.sections(text).items():
            print(f"\n  {st.bold(name)}")
            print("\n".join(x for line in lines for x in _bullet(line)))
        if pend:
            print(f"\n  {st.bold('Suggested, not in the file')}")
            for s in pend:
                print("\n".join(_bullet(f"[{s['id']}] {s['rule']}")))
                print("\n".join(st.dim(x) for x in _wrap("observed: " + s["why"], "      ")))
            print("\n  " + st.dim(typed("Add one with `vibewrapped human --accept ID`, or write your own with --add.")))
        print()
        return
    if not pend and not carry and not info["questions"]:
        print("\n  " + ("Nothing new to suggest." if suggestions or text.strip() else
                        "Not enough history yet to suggest anything. You can still write it yourself:"))
        print("  " + st.dim(typed("vibewrapped human --interview") + "   answer a few questions"))
        print("  " + st.dim(typed("vibewrapped human --connect") + "     hand it to your agents") + "\n")
        return
    items, accepted, dismissed = _review(st, pend, questions, text)
    new = human.add_all(base, items)
    saved = _apply(st, args, path, text, new) if (items or carry) else False
    if saved:
        human.mark(state, list(accepted), "accepted", accepted)
    human.mark(state, dismissed, "dismissed")
    if saved or dismissed:
        human.save_state(state_file, state)
    if saved:
        print("  " + st.dim(typed("Next: `vibewrapped human --connect` hands it to your agents.")) + "\n")


def _quiet(args, path: Path, old: str, new: str) -> bool:
    """Save without printing, for --json. Still nothing with --dry-run."""
    if args.dry_run or new == old:
        return False
    try:
        human.save(path, old, new)
    except (human.Changed, ValueError) as e:
        raise SystemExit(str(e)) from None
    return True

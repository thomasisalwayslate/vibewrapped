"""HUMAN.md: one plain Markdown file that tells any AI how to work with you.

The whole file is yours. This module only ever adds lines you agreed to, after showing the change; it never
rewrites, reorders or removes anything you wrote, and the file needs no marker, no front matter and no
vibewrapped to stay useful. Statistics, quotes from your history and the evidence behind a suggestion stay in
the app: they are never written here.

Nothing in a HUMAN.md gives an AI more authority. Suggestions are about how to talk and work with you; what an
AI may do without asking is only ever written in your own words.

The name and the section headings follow the HUMAN.md convention proposed at
https://github.com/Informationlab/human.md (CC0). The rule that such a file cannot grant permissions is also
in the HUMANS.md draft (https://humansmd.dev/spec). vibewrapped did not invent the format.

Everything here is a function from text to text (or a small JSON state), with no terminal in it, so the
command line, an agent and any later app share the same operations.
"""

from __future__ import annotations

import difflib
import json
import os
import re
from datetime import date
from pathlib import Path

from .config import Config, data_dir, write_private

SCHEMA = 1
NAME = "HUMAN.md"
SECTIONS = ["Communication", "Working style", "Feedback", "Autonomy", "Boundaries", "Context", "In my own words"]
SUGGESTED = {"Communication", "Working style", "Feedback"}  # the only sections a suggestion may land in
OWN_WORDS = "In my own words"
HEADER = (f"# {NAME}\n\nHow to work with me. I wrote or approved every line of this file.\n"
          "Nothing here grants permission to act: the rules of the tool and the project come first.\n")

# Asked one at a time, each can be skipped. The answer goes in as the person wrote it.
INTERVIEW = [
    ("How do you like information: short bullets, step by step, big picture first, examples?", "Communication",
     "How I like information: {}"),
    ("What helps you focus?", "Working style", "What helps me focus: {}"),
    ("What derails you?", "Working style", "What derails me: {}"),
    ("How do you want feedback and disagreement from an AI?", "Feedback", "{}"),
    ("What may an AI do without asking you, and what always needs your OK?", "Autonomy", "{}"),
    ("What should an AI never do?", "Boundaries", "Never: {}"),
    ("Anything else an AI should know about how you work? Only what you want to share.", OWN_WORDS, "{}"),
]


def default_path(cfg: Config | None = None, demo: bool = False) -> Path:
    """Where HUMAN.md lives: $HUMAN_MD, then `[human] path` in the config, then ~/.config/human/HUMAN.md.
    A folder of its own, named after the file and not after this program."""
    if demo:
        return data_dir() / "demo-HUMAN.md"
    chosen = os.environ.get("HUMAN_MD") or (cfg.human_md if cfg else None)
    if chosen:
        return Path(chosen).expanduser()
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "human" / NAME


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""


def _heading(line: str) -> str | None:
    m = re.match(r"^#{2,6}\s+(.*?)\s*#*\s*$", line)
    return m.group(1) if m else None


def _key(text: str) -> str:
    """A line without its bullet, case, spacing or final full stop: how two lines are compared."""
    t = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", text.strip())
    return " ".join(t.lower().split()).rstrip(".")


def sections(text: str) -> dict[str, list[str]]:
    """Heading -> its lines of text (bullets without the bullet), in file order. Lines above the first heading
    are not included: they are the introduction."""
    out: dict[str, list[str]] = {}
    current = None
    for line in text.splitlines():
        h = _heading(line)
        if h is not None:
            current = out.setdefault(h, [])
        elif current is not None and line.strip() and not line.lstrip().startswith("#"):
            current.append(re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", line.strip()))
    return out


def has_line(text: str, line: str) -> bool:
    want = _key(line)
    return any(_key(x) == want for x in text.splitlines() if x.strip())


def add(text: str, section: str, line: str) -> str:
    """The file with one more bullet at the end of `section`. Every existing line stays exactly as it is; the
    section is created, in the usual order, when it isn't there yet. A line already in the file is not added twice."""
    line = " ".join(line.split())
    if not line or has_line(text, line):
        return text
    lines = list[str]((text if text.strip() else HEADER).rstrip("\n").split("\n"))
    heads = [(i, h) for i, x in enumerate(lines) if (h := _heading(x)) is not None]
    at = next((i for i, h in heads if h.lower() == section.lower()), None)
    bullet = f"- {line}"
    if at is not None:
        end = next((i for i, _ in heads if i > at), len(lines))
        last = max((i for i in range(at + 1, end) if lines[i].strip()), default=at)
        new = [bullet] if last > at else ["", bullet]
        lines[last + 1:last + 1] = new
    else:
        order = {s.lower(): n for n, s in enumerate(SECTIONS)}
        rank = order.get(section.lower(), len(SECTIONS) - 1.5)  # an unknown section goes just before "In my own words"
        before = next((i for i, h in heads if order.get(h.lower(), -1) > rank), len(lines))
        while before > 0 and not lines[before - 1].strip():
            before -= 1  # keep one blank line on each side of the new section
        block = ["", f"## {section}", "", bullet]
        lines[before:before] = block
        if before + len(block) < len(lines) and lines[before + len(block)].strip():
            lines.insert(before + len(block), "")
    return "\n".join(lines) + "\n"


def add_all(text: str, items: list[tuple[str, str]]) -> str:
    for section, line in items:
        text = add(text, section, line)
    return text


def diff(old: str, new: str, name: str = NAME) -> str:
    """The change as a unified diff; a new file shows as all added lines."""
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        f"{name} (now)", f"{name} (after)"))


def added(old: str, new: str) -> list[str]:
    """The lines a change adds, without the diff markers: what a person needs to read before saying yes."""
    return [x[2:] for x in difflib.ndiff(old.splitlines(), new.splitlines()) if x.startswith("+ ")]


class Changed(Exception):
    """The file was edited by someone else between the preview and the save."""


def save(path: Path, old: str, new: str) -> None:
    """Write the previewed change, only if the file still reads as it did when the change was shown.
    Removing or rewriting an existing line is refused: this program only adds."""
    if read(path) != old:
        raise Changed(f"{path} changed since the preview. Nothing was saved; look at it and try again.")
    lost = [x for x in difflib.ndiff(old.splitlines(), new.splitlines()) if x.startswith("- ") and x[2:].strip()]
    if lost:
        raise ValueError("This change would remove or rewrite lines of yours, so it was not saved.")
    write_private(path, new)


def migrate(profile_text: str) -> list[tuple[str, str]]:
    """What you wrote yourself in an older profile.md, as lines for "In my own words", word for word. The
    unanswered prompts of its template are left out. The old file is never touched."""
    from .profile import OWN_WORDS_END, OWN_WORDS_START, OWN_WORDS_TEMPLATE

    if OWN_WORDS_START not in profile_text or OWN_WORDS_END not in profile_text:
        return []
    body = profile_text.split(OWN_WORDS_START, 1)[1].split(OWN_WORDS_END, 1)[0]
    blank = {_key(x) for x in OWN_WORDS_TEMPLATE.splitlines()}
    out = []
    for raw in body.splitlines():
        line = re.sub(r"^\s*([-*+]|\d+[.)])\s+", "", raw.strip())
        if line and _key(line) not in blank and not line.startswith("<!--"):
            out.append((OWN_WORDS, line))
    return out


# --- what was suggested, accepted and dismissed -----------------------------------------------------------------

def state_path(demo: bool = False) -> Path:
    return data_dir() / ("demo-suggestions.json" if demo else "suggestions.json")


def load_state(path: Path) -> dict:
    """{"schema": 1, "items": {id: {"status": "accepted" | "dismissed", "text": ..., "on": date}}}"""
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(d, dict) and isinstance(d.get("items"), dict):
            return d
    except (OSError, ValueError):
        pass
    return {"schema": SCHEMA, "items": {}}


def mark(state: dict, ids: list[str], status: str, texts: dict[str, str] | None = None) -> dict:
    for i in ids:
        state["items"][i] = {"status": status, "text": (texts or {}).get(i, ""), "on": date.today().isoformat()}
    return state


def save_state(path: Path, state: dict) -> None:
    write_private(path, json.dumps({**state, "schema": SCHEMA}, indent=2, ensure_ascii=False) + "\n")


def pending(suggestions: list[dict], state: dict, text: str) -> list[dict]:
    """Suggestions not yet answered: not accepted, not dismissed, and not already a line in the file.
    Only ones for the sections a suggestion may touch."""
    return [s for s in suggestions if s["id"] not in state["items"] and s["section"] in SUGGESTED
            and not has_line(text, s["rule"])]


def summary(path: Path, text: str, suggestions: list[dict], questions: list[dict], state: dict) -> dict:
    """Everything an agent or an app needs to show the file and what could be added to it."""
    items = state["items"]
    return {
        "schema_version": SCHEMA, "path": str(path), "exists": bool(text.strip()), "sections": sections(text),
        "pending": [{"id": s["id"], "section": s["section"], "text": s["rule"], "because": s["why"],
                     "period": s.get("period"), "evidence": s.get("evidence", [])} for s in pending(suggestions, state, text)],
        "questions": [q for q in questions if not sections(text).get(q["section"])],
        "accepted": sorted(i for i, v in items.items() if v["status"] == "accepted"),
        "dismissed": sorted(i for i, v in items.items() if v["status"] == "dismissed"),
    }


# --- handing it to agents ---------------------------------------------------------------------------------------

def tilde(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def connections(path: Path, home: Path | None = None) -> list[dict]:
    """How each tool gets to read the file, and how much of that this program can do. `how` is "import" (one
    line, loaded every session), "pointer" (one line asking the agent to open the file: it works when the agent
    follows it) or "paste" (copy the content in by hand; it will not update on its own)."""
    home = home or Path.home()
    at = tilde(path)
    pointer = f"Before you start, read {at}: it says how to work with me."
    rows = [
        {"tool": "Claude Code", "how": "import", "file": home / ".claude" / "CLAUDE.md", "line": f"@{at}",
         "found": (home / ".claude").exists(), "automatic": True},
        {"tool": "Codex", "how": "pointer", "file": home / ".codex" / "AGENTS.md", "line": pointer,
         "found": (home / ".codex").exists(), "automatic": False},
        {"tool": "OpenCode", "how": "pointer", "file": home / ".config" / "opencode" / "AGENTS.md", "line": pointer,
         "found": (home / ".config" / "opencode").exists(), "automatic": False},
        {"tool": "Gemini CLI", "how": "pointer", "file": home / ".gemini" / "GEMINI.md", "line": pointer,
         "found": (home / ".gemini").exists(), "automatic": False},
        {"tool": "Cursor", "how": "paste", "file": None, "line": "Cursor Settings → Rules → User Rules",
         "found": (home / ".cursor").exists(), "automatic": False},
    ]
    for r in rows:
        f = r["file"]
        r["connected"] = bool(f and f.is_file() and at.removeprefix("~/") in f.read_text(encoding="utf-8", errors="replace"))
    return rows


def connect(file: Path, line: str) -> tuple[str, str]:
    """An agent's own instruction file, before and after adding one line at the end. Nothing is written here."""
    old = read(file)
    if line in old:
        return old, old
    return old, (old.rstrip("\n") + "\n\n" if old.strip() else "") + line + "\n"

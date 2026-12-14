"""The command that continues a past conversation in the tool it came from.

vibewrapped only says it: it never runs it. And it says it only when there is evidence, at that moment, that the
tool still has the conversation and would open that one:

- the conversation was read from the tool's own log, not from a kept copy, and you drove it (not an agent);
- that log is there now, and is the conversation itself. Claude Code's `history.jsonl` keeps your prompts after
  the transcript is deleted: such a conversation can be read here and cannot be resumed there;
- its id has the exact shape the tool gives its sessions, so nothing else can ride along in the command;
- the folder it ran in is still there, since each of these tools resumes from the project's folder.

A tool is in this list only once its own help was read for the command. Others get no offer at all.
"""

from __future__ import annotations

import os
import re
import shlex
import sqlite3
import subprocess
from collections.abc import Mapping
from pathlib import Path

UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
OPENCODE_ID = re.compile(r"ses_[0-9A-Za-z]{8,64}")

AGENT_RUN = "An agent or an automatic review ran this one, not you, so there is nothing of yours to continue."


def _claude(s: Mapping, log: Path) -> list[str] | str:
    if s["client"] == "history-only" or log.name == "history.jsonl":
        return ("Claude Code deleted its transcript. Your prompts are still in Claude Code's history file, which is "
                "why you can read them here, but there is no session left to resume.")
    if not log.is_file():
        return "Claude Code no longer has its transcript."
    if not UUID.fullmatch(s["id"]) or log.stem != s["id"]:
        return "Its id is not one Claude Code would resume."
    # Claude Code files a transcript under the folder it was started in, spelled with dashes. When that is not the
    # folder the log names, where to resume it from cannot be told.
    if re.sub(r"[^A-Za-z0-9]", "-", s["cwd"] or "") != log.parent.name:
        return "The folder it was started in cannot be told from its log."
    return ["claude", "--resume", s["id"]]


def _codex(s: Mapping, log: Path) -> list[str] | str:
    if not log.is_file():
        return "Codex no longer has its log."
    if not UUID.fullmatch(s["id"]) or s["id"] not in log.name:
        return "Its id is not one Codex would resume."
    if "archived_sessions" in log.parts:
        return "It is archived in Codex. Unarchive it there first (`codex unarchive`)."
    return ["codex", "resume", s["id"]]


def _opencode(s: Mapping, log: Path) -> list[str] | str:
    if not OPENCODE_ID.fullmatch(s["id"]):
        return "Its id is not one OpenCode would resume."
    if not log.is_file():
        return "OpenCode's database is not where it was."
    # OpenCode starts a new session when it is given an id it does not have, so look before saying the command.
    try:
        con = sqlite3.connect(f"file:{log}?mode=ro", uri=True, timeout=1)
        try:
            there = con.execute("SELECT 1 FROM session WHERE id = ?", (s["id"],)).fetchone()
        finally:
            con.close()
    except sqlite3.Error:
        return "OpenCode's database could not be read just now, so whether it still has this one cannot be told."
    if not there:
        return "OpenCode no longer has it."
    return ["opencode", "--session", s["id"]]


TOOLS = {"claude-code": ("Claude Code", _claude), "codex": ("Codex", _codex), "opencode": ("OpenCode", _opencode)}


def _folder(cwd: str | None) -> str | None:
    """Why this folder cannot go in a command, or None when it can."""
    if not cwd:
        return "Its log does not say which folder it ran in."
    if any(ord(c) < 32 or ord(c) == 127 for c in cwd) or not os.path.isabs(cwd):
        return "The folder named in its log is not one to put in a command."
    if not Path(cwd).is_dir():
        return "The folder it ran in is no longer there."
    return None


def offer(s: Mapping) -> dict | None:
    """What to say about resuming one conversation, from its row in `sessions` (id, source, kind, client, cwd,
    source_path, kept). None for a tool whose resume command was not verified: nothing is said. Otherwise
    `available` and, when it is, `tool`, `cwd`, `argv` and `command`; when it is not, `why`."""
    known = TOOLS.get(s["source"])
    if not known:
        return None
    tool, check = known

    def no(why: str) -> dict:
        return {"available": False, "tool": tool, "why": why}

    if s["kind"] != "main":
        return no(AGENT_RUN)
    if s["kept"] == "only-copy":
        return no(f"{tool} no longer has it: what you read here is vibewrapped's kept copy.")
    if s["kept"]:
        return no(f"Its log was not found when the index was last built, so whether {tool} still has it cannot be told.")
    if not s["source_path"]:
        return no(f"Where {tool} keeps it is not known.")
    try:
        argv = check(s, Path(s["source_path"]))
        bad = _folder(s["cwd"]) if not isinstance(argv, str) else None
    except OSError:
        return no("Its log could not be looked at just now.")
    if isinstance(argv, str):
        return no(argv)
    if bad:
        return no(bad)
    cwd = str(s["cwd"])
    if os.name == "nt":  # no one way to quote a folder for both Windows shells: the folder is said beside the command
        command = subprocess.list2cmdline(argv)
    else:
        command = f"cd {shlex.quote(cwd)} && {shlex.join(argv)}"
    return {"available": True, "tool": tool, "cwd": cwd, "argv": argv, "command": command}


def of_session(con: sqlite3.Connection, session_id: str) -> dict | None:
    row = con.execute("SELECT id, source, kind, client, cwd, source_path, kept FROM sessions WHERE id = ?",
                      (session_id,)).fetchone()
    return offer(dict(row)) if row else None

"""Ollama desktop app chats: ~/Library/Application Support/Ollama/db.sqlite (macOS).

`ollama run` in a terminal keeps no conversation log. If you use Ollama models through OpenCode,
Codex (--oss) or another agent, they are indexed through that tool instead.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from ..core import Session, json_target
from . import Ctx

NAME = "ollama"
LABEL = "Ollama app"
WHERE = "~/Library/Application Support/Ollama/db.sqlite"  # where it looks, for `vibewrapped doctor`


def _db(ctx: Ctx) -> Path:
    default = ctx.home_path / "Library" / "Application Support" / "Ollama" / "db.sqlite"
    return ctx.path(NAME, default)


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_db(ctx),) if p.exists()]


def jobs(ctx: Ctx) -> list:
    return [(ctx, str(_db(ctx)))] if _db(ctx).exists() else []


def parse(job) -> list[dict]:
    ctx, db = job
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return _parse(ctx, db, con)
    finally:
        con.close()


def _parse(ctx: Ctx, db: str, con: sqlite3.Connection) -> list[dict]:
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"chats", "messages"} <= tables:
        return []
    projects = ctx.projects()
    sessions: dict[str, Session] = {}
    for cid, title, created in con.execute("SELECT id, title, created_at FROM chats"):
        s = Session(cid, NAME, db, projects)
        s.row.update(title=title or None, client="ollama-app", provider="ollama")
        s.tick(created)
        sessions[cid] = s
    calls: dict[int, list] = {}
    if "tool_calls" in tables:
        for mid, name, args, result in con.execute(
                "SELECT message_id, function_name, function_arguments, function_result FROM tool_calls"):
            calls.setdefault(mid, []).append((name, args, result))
    for mid, cid, role, content, model, created in con.execute(
            "SELECT id, chat_id, role, content, model_name, created_at FROM messages ORDER BY chat_id, created_at, id"):
        s = sessions.get(cid)
        if s is None:
            continue
        s.tick(created)
        if role == "user":
            s.add_message("user", "human", created, content)
        elif role == "assistant":
            s.add_model(model, "ollama")
            s.add_message("assistant", "model", created, content, model=model)
            for name, args, result in calls.get(mid, []):
                s.add_tool_call(tool=name or "?", command=None, target=json_target(args), timestamp=s.messages[-1]["timestamp"]
                                if s.messages else None, status="ok" if result is not None else "unknown",
                                denial_kind=None, exit_code=None, duration_s=None)
    return [s.finish() for s in sessions.values() if s.messages]

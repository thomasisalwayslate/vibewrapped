"""OpenCode: ~/.local/share/opencode/opencode.db (session, message and part tables).

OpenCode talks to any provider, so this is also where Ollama, LM Studio and other local models
show up when you drive them through OpenCode (message.providerID).
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from ..core import LIMIT_TEXT_RX, Session, as_dict, iso, json_target, limit_window, parse_ts
from . import Ctx

NAME = "opencode"
LABEL = "OpenCode"
WHERE = "~/.local/share/opencode/opencode.db"  # where it looks, for `vibewrapped doctor`
CONTEXT_RX = re.compile(r"context (length|window|size)|greater than the context|maximum context|too many tokens", re.I)


def _db(ctx: Ctx) -> Path:
    return ctx.path(NAME, ctx.home_path / ".local" / "share" / "opencode" / "opencode.db")


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_db(ctx),) if p.exists()]


def jobs(ctx: Ctx) -> list:
    return [(ctx, str(_db(ctx)))] if _db(ctx).exists() else []


def _loads(s):
    try:
        v = json.loads(s)
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


def parse(job) -> list[dict]:
    ctx, db = job
    # mode=ro without immutable: OpenCode may be running and writing to its WAL
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return _parse(ctx, db, con)
    finally:
        con.close()


def _parse(ctx: Ctx, db: str, con: sqlite3.Connection) -> list[dict]:
    projects = ctx.projects()
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"session", "message", "part"} <= tables:
        return []
    sessions: dict[str, Session] = {}
    for sid, parent, directory, title, created in con.execute(
            "SELECT id, parent_id, directory, title, time_created FROM session ORDER BY time_created"):
        s = Session(sid, NAME, db, projects)
        s.row.update(cwd=directory, title=title or None, parent_id=parent, client="opencode",
                     kind="subagent" if parent else "main")
        s.tick(created)
        sessions[sid] = s

    parts: dict[str, list[dict]] = {}
    for mid, data in con.execute("SELECT message_id, data FROM part ORDER BY message_id, id"):
        parts.setdefault(mid, []).append(_loads(data))

    for mid, sid, created, data in con.execute(
            "SELECT id, session_id, time_created, data FROM message ORDER BY session_id, time_created, id"):
        s = sessions.get(sid)
        if s is None:
            continue
        m = _loads(data)
        ts = (m.get("time") or {}).get("created") or created
        s.tick(ts)
        if (m.get("time") or {}).get("completed"):
            s.tick(m["time"]["completed"])
        role = m.get("role")
        if role == "user":
            _user(s, m, mid, parts.get(mid, []), ts)
        elif role == "assistant":
            _assistant(s, m, mid, parts.get(mid, []), ts)
    return [s.finish() for s in sessions.values()]


def _user(s: Session, m: dict, mid: str, ps: list[dict], ts):
    model = m.get("model") or {}
    s.add_model(model.get("modelID"), model.get("providerID"), weight=0)
    typed = [p.get("text") or "" for p in ps if p.get("type") == "text" and not p.get("synthetic")]
    text = "\n".join(t for t in typed if t.strip())
    if text:
        s.add_message("user", "agent" if s.row["kind"] != "main" else "human", ts, text, source_id=mid)


def _assistant(s: Session, m: dict, mid: str, ps: list[dict], ts):
    model, provider = m.get("modelID"), m.get("providerID")
    s.add_model(model, provider)
    tok = m.get("tokens") or {}
    cache = tok.get("cache") or {}
    s.add_usage(ts, model=model, provider=provider, input=tok.get("input") or 0, output=tok.get("output") or 0,
                cache_read=cache.get("read") or 0, cache_write=cache.get("write") or 0,
                reasoning=tok.get("reasoning") or 0, cost=m.get("cost") or None, key=mid)
    err = m.get("error")
    if isinstance(err, dict):
        name = err.get("name") or "error"
        data = as_dict(err.get("data"))
        msg = str(data.get("message") or name)
        if name == "MessageAbortedError":
            s.add_interrupt(ts)
        elif data.get("statusCode") == 429 or LIMIT_TEXT_RX.search(msg):
            s.add_limit(ts, "hit", window=limit_window(msg), message=msg)
        elif CONTEXT_RX.search(msg):
            s.add_limit(ts, "hit", window="context", message=msg)
        else:
            s.add_limit(ts, "api_error", window=str(data.get("statusCode") or name), message=msg)
    texts = []
    for p in ps:
        pt = p.get("type")
        if pt == "text" and not p.get("synthetic"):
            texts.append(p.get("text") or "")
        elif pt == "compaction":
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1
        elif pt == "tool":
            _tool(s, p, ts)
    text = "\n".join(t for t in texts if t.strip())
    if text:
        s.add_message("assistant", "model", ts, text, model=model, source_id=mid)


def _tool(s: Session, p: dict, ts):
    st = p.get("state") or {}
    inp = as_dict(st.get("input"))
    meta = as_dict(st.get("metadata"))
    tool = p.get("tool") or "?"
    cmd = inp.get("command") if isinstance(inp.get("command"), str) else None
    target = (inp.get("filePath") or inp.get("path") or inp.get("url") or inp.get("pattern") or inp.get("query")
              or inp.get("description"))
    status = {"completed": "ok", "error": "failed"}.get(str(st.get("status")), "unknown")
    exit_code = meta.get("exit") if isinstance(meta.get("exit"), int) else None
    if cmd is not None and status == "ok" and exit_code not in (None, 0):
        status = "failed"
    err = str(st.get("error") or "")
    if status == "failed" and re.search(r"rejected|denied|not allowed|permission", err, re.I):
        status = "denied"
    t = st.get("time") or {}
    t0, t1 = parse_ts(t.get("start")), parse_ts(t.get("end"))
    s.add_tool_call(tool=tool, command=cmd, target=json_target(target), timestamp=iso(t0 or parse_ts(ts)),
                    status=status, denial_kind="rejected" if status == "denied" else None, exit_code=exit_code,
                    duration_s=round(t1 - t0, 3) if t0 and t1 and t1 >= t0 else None, cwd=inp.get("workdir"))

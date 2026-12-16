"""Cursor: agent and chat conversations in Cursor's global state.vscdb.

    macOS    ~/Library/Application Support/Cursor/User/globalStorage/state.vscdb
    Linux    ~/.config/Cursor/User/globalStorage/state.vscdb
    Windows  %APPDATA%/Cursor/User/globalStorage/state.vscdb

Its cursorDiskKV table holds one `composerData:<conversation>` row per conversation (title, model,
folder, message order) and one `bubbleId:<conversation>:<message>` row per message (type 1 is you,
type 2 the AI, with tokens, model and tool calls). Folders also come from
workspaceStorage/<id>/workspace.json.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlparse

from ..core import WINDOWS, Session, as_dict, iso, json_target, parse_ts, slashed
from . import Ctx

NAME = "cursor"
LABEL = "Cursor"
WHERE = "Cursor/User/globalStorage/state.vscdb in your app data folder"  # where it looks, for `vibewrapped doctor`
STATUS = {"completed": "ok", "error": "failed", "cancelled": "denied", "rejected": "denied"}


def _user_dir(ctx: Ctx) -> Path:
    home = ctx.home_path
    for d in (home / "Library" / "Application Support" / "Cursor" / "User", home / ".config" / "Cursor" / "User",
              home / "AppData" / "Roaming" / "Cursor" / "User"):
        if d.is_dir():
            return d
    return home / ".config" / "Cursor" / "User"


def _db(ctx: Ctx) -> Path:
    return ctx.path(NAME, _user_dir(ctx) / "globalStorage" / "state.vscdb")


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_db(ctx),) if p.exists()]


def _workspaces(ctx: Ctx) -> dict[str, str]:
    """Workspace id -> its folder, from workspaceStorage/<id>/workspace.json."""
    out = {}
    for f in (_db(ctx).parent.parent / "workspaceStorage").glob("*/workspace.json"):
        try:
            uri = as_dict(json.loads(f.read_text(encoding="utf-8"))).get("folder")
        except (OSError, ValueError):
            continue
        if isinstance(uri, str) and uri.startswith("file:"):
            path = unquote(urlparse(uri).path)
            out[f.parent.name] = str(PureWindowsPath(slashed(path))) if WINDOWS else path  # /C:/x -> C:\x
    return out


def jobs(ctx: Ctx) -> list:
    return [(ctx, str(_db(ctx)), _workspaces(ctx))] if _db(ctx).exists() else []


def _loads(value) -> dict:
    try:
        return as_dict(json.loads(value))
    except (TypeError, ValueError):
        return {}


def parse(job) -> list[dict]:
    ctx, db, workspaces = job
    # mode=ro without immutable: Cursor may be running and writing to its WAL
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'cursorDiskKV'").fetchone():
            return []
        composers = {}
        for key, value in con.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'composerData:%'"):
            d = _loads(value)
            composers[d.get("composerId") or key.split(":", 1)[1]] = d
        bubbles: dict[str, dict[str, dict]] = {}
        for key, value in con.execute("SELECT key, value FROM cursorDiskKV WHERE key LIKE 'bubbleId:%'"):
            parts = key.split(":")
            if len(parts) >= 3:
                bubbles.setdefault(parts[1], {})[parts[2]] = _loads(value)
    finally:
        con.close()

    parents = {child: cid for cid, d in composers.items()
               for child in (d.get("subagentComposerIds") or []) + (d.get("subComposerIds") or []) if isinstance(child, str)}
    projects = ctx.projects()
    out = []
    for cid, d in composers.items():
        msgs = _ordered(d, bubbles.get(cid, {}))
        if not msgs:
            continue
        s = Session(cid, NAME, db, projects)
        wi = as_dict(d.get("workspaceIdentifier"))
        cwd = as_dict(wi.get("uri")).get("fsPath") or workspaces.get(str(wi.get("id")))
        s.row.update(cwd=cwd, title=d.get("name") or None, client="cursor",
                     kind="subagent" if cid in parents else "main", parent_id=parents.get(cid))
        s.tick(d.get("createdAt"))
        s.tick(d.get("lastUpdatedAt"))
        fallback = as_dict(d.get("modelConfig")).get("modelName")
        fallback = fallback if isinstance(fallback, str) and fallback not in ("default", "auto") else None
        s.add_model(fallback, weight=0)
        author = "human" if s.row["kind"] == "main" else "agent"
        for bid, b in msgs:
            ts = b.get("createdAt")
            s.tick(ts)
            text = b.get("text") if isinstance(b.get("text"), str) else ""
            if b.get("type") == 1:
                s.add_message("user", author, ts, text, source_id=bid)
                continue
            model = as_dict(b.get("modelInfo")).get("modelName") or fallback
            s.add_model(model)
            tok = as_dict(b.get("tokenCount"))
            s.add_usage(ts, model=model, input=int(tok.get("inputTokens") or 0),
                        output=int(tok.get("outputTokens") or 0), key=bid)
            tf = as_dict(b.get("toolFormerData"))
            if tf.get("name"):
                _tool(s, tf, ts)
            s.add_message("assistant", "model", ts, text, model=model, source_id=bid)
        out.append(s.finish())
    return out


def _ordered(d: dict, bubbles: dict[str, dict]) -> list[tuple[str, dict]]:
    """A conversation's messages in order: the header list when there is one, else by time."""
    inline = [b for b in d.get("conversation") or [] if isinstance(b, dict)]  # older versions keep them inline
    for b in inline:
        bubbles.setdefault(str(b.get("bubbleId")), b)
    order = [h.get("bubbleId") for h in d.get("fullConversationHeadersOnly") or [] if isinstance(h, dict)]
    if order:
        return [(bid, bubbles[bid]) for bid in order if bid in bubbles]
    return sorted(bubbles.items(), key=lambda kv: parse_ts(kv[1].get("createdAt")) or 0)


def _tool(s: Session, tf: dict, ts):
    params = _loads(tf.get("params")) or _loads(tf.get("rawArgs"))
    result = _loads(tf.get("result"))
    cmd = params.get("command") if isinstance(params.get("command"), str) else None
    target = (params.get("targetFile") or params.get("relativeWorkspacePath") or params.get("filePath")
              or params.get("path") or params.get("globPattern") or params.get("pattern") or params.get("query"))
    status = STATUS.get(str(tf.get("status")), "unknown")
    if result.get("rejected"):
        status = "denied"
    exit_code = result.get("exitCode") if isinstance(result.get("exitCode"), int) else None
    if cmd is not None and status == "ok" and exit_code not in (None, 0):
        status = "failed"
    s.add_tool_call(tool=str(tf["name"]), command=cmd, target=json_target(target), timestamp=iso(parse_ts(ts)),
                    status=status, denial_kind="rejected" if status == "denied" else None, exit_code=exit_code,
                    duration_s=None, cwd=params.get("cwd") if isinstance(params.get("cwd"), str) else None)

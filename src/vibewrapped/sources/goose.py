"""Goose (Block): ~/.local/share/goose/sessions/sessions.db on macOS and Linux,
%APPDATA%/Block/goose/data/sessions/sessions.db on Windows (GOOSE_PATH_ROOT moves it to <root>/data).

`sessions` holds the folder, name, type, provider and model of each session; `messages` one row per
message, its content_json a list of blocks (text, toolRequest, toolResponse, thinking, error, ...) and
its metadata_json who sees it; `usage_ledger` one row per model call. Columns arrive with migrations,
so they are probed. Schema: github.com/block/goose (crates/goose/src/session/session_manager.rs).
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from ..core import LIMIT_TEXT_RX, Session, as_dict, iso, json_target, limit_window, parse_ts
from . import Ctx

NAME = "goose"
LABEL = "Goose"
KIND = {"sub_agent": "subagent", "scheduled": "delegated"}
DECLINED = "declined to run this tool"


def _db(ctx: Ctx) -> Path:
    root = os.environ.get("GOOSE_PATH_ROOT")
    if root:
        data = Path(root) / "data"
    else:
        win = ctx.home_path / "AppData" / "Roaming" / "Block" / "goose" / "data"
        data = win if win.is_dir() else ctx.home_path / ".local" / "share" / "goose"
    return ctx.path(NAME, data / "sessions" / "sessions.db")


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_db(ctx),) if p.exists()]


def jobs(ctx: Ctx) -> list:
    return [(ctx, str(_db(ctx)))] if _db(ctx).exists() else []


def _loads(s):
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return None


def parse(job) -> list[dict]:
    ctx, db = job
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        return _parse(ctx, db, con)
    finally:
        con.close()


def _parse(ctx: Ctx, db: str, con: sqlite3.Connection) -> list[dict]:
    con.row_factory = sqlite3.Row
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"sessions", "messages"} <= tables:
        return []
    msgs: dict[str, list[sqlite3.Row]] = {}
    mcols = {r[1] for r in con.execute("PRAGMA table_info(messages)")}
    meta = "metadata_json" if "metadata_json" in mcols else "NULL AS metadata_json"
    for r in con.execute(f"SELECT id, session_id, role, content_json, created_timestamp, {meta} FROM messages "
                         "ORDER BY session_id, created_timestamp, id"):
        msgs.setdefault(r["session_id"], []).append(r)
    ledger: dict[str, list[sqlite3.Row]] = {}
    if "usage_ledger" in tables:
        for r in con.execute("SELECT * FROM usage_ledger ORDER BY session_id, id"):
            ledger.setdefault(r["session_id"], []).append(r)

    projects = ctx.projects()
    out = []
    for row in con.execute("SELECT * FROM sessions ORDER BY created_at"):
        sess = dict(row)
        if sess["id"] not in msgs:
            continue
        stype = sess.get("session_type") or "user"
        model = as_dict(_loads(sess.get("model_config_json"))).get("model_name")
        provider = sess.get("provider_name")
        s = Session(sess["id"], NAME, db, projects)
        s.row.update(cwd=sess.get("working_dir") or None, title=sess.get("name") or sess.get("description") or None,
                     parent_id=sess.get("parent_session_id"), kind=KIND.get(stype, "main"),
                     client=NAME if stype == "user" else f"{NAME}-{stype}")
        s.tick(sess.get("created_at"))
        s.add_model(model, provider, weight=0)
        _messages(s, msgs[sess["id"]], model, provider)
        _usage(s, sess, ledger.get(sess["id"], []), model, provider)
        out.append(s.finish())
    return out


def _messages(s: Session, rows: list[sqlite3.Row], model, provider):
    blocks = [(r, [b for b in _loads(r["content_json"]) or [] if isinstance(b, dict)]) for r in rows]
    results = {b.get("id"): as_dict(b.get("toolResult")) for _, bs in blocks for b in bs if b.get("type") == "toolResponse"}
    author = "human" if s.row["kind"] == "main" else "agent"
    for r, bs in blocks:
        ts = r["created_timestamp"]
        s.tick(ts)
        meta = as_dict(_loads(r["metadata_json"]))
        if meta.get("compactionSummary"):
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1
            continue
        # agent-only rows are context goose injects for the model (turn context, continuation prompts)
        seen = meta.get("userVisible", True) and not meta.get("turnContext")
        text = "\n".join(b.get("text") or "" for b in bs if b.get("type") == "text").strip()
        if r["role"] == "user":
            if seen and text:
                s.add_message("user", author, ts, text, kind="queued" if meta.get("steer") else None, source_id=r["id"])
            continue
        inf = as_dict(meta.get("inference"))
        m = inf.get("resolvedModel") or inf.get("requestedModel") or model
        s.add_model(m, inf.get("provider") or provider)
        if seen and text:
            s.add_message("assistant", "model", ts, text, model=m, source_id=r["id"])
        for b in bs:
            if b.get("type") == "toolRequest":
                _tool(s, b, results.get(b.get("id")), ts)
            elif b.get("type") == "error":
                _error(s, b, ts)


def _tool(s: Session, b: dict, res: dict | None, ts):
    call = as_dict(as_dict(b.get("toolCall")).get("value"))
    name = str(call.get("name") or "?")
    args = as_dict(call.get("arguments"))
    # tools are named <extension>__<tool>; "command" is a shell line only for the shell tool
    # (the older developer__text_editor used it for view/write/str_replace)
    shell = name.rsplit("__", 1)[-1] == "shell"
    cmd = args.get("command") if shell and isinstance(args.get("command"), str) else None
    target = args.get("path") or args.get("file_path") or args.get("url") or args.get("pattern") or args.get("query")
    value = as_dict((res or {}).get("value"))
    exit_code = as_dict(value.get("structuredContent")).get("exit_code")
    said = " ".join(str(c.get("text") or "") for c in value.get("content") or [] if isinstance(c, dict))
    if res is None:
        status = "unknown"
    elif DECLINED in said or DECLINED in str(res.get("error") or ""):
        status = "denied"
    elif res.get("status") == "error" or value.get("isError"):
        status = "failed"
    else:
        status = "ok"
    s.add_tool_call(tool=name, command=cmd, target=json_target(target), timestamp=iso(parse_ts(ts)), status=status,
                    denial_kind="rejected" if status == "denied" else None,
                    exit_code=exit_code if isinstance(exit_code, int) else None, duration_s=None, cwd=None)


def _error(s: Session, b: dict, ts):
    kind, msg = b.get("kind"), str(b.get("message") or "error")
    if kind == "contextLengthExceeded":
        s.add_limit(ts, "hit", window="context", message=msg)
    elif kind in ("resourceExhausted", "creditsExhausted") or LIMIT_TEXT_RX.search(msg):
        s.add_limit(ts, "hit", window=limit_window(msg), message=msg)
    else:
        s.add_limit(ts, "api_error", window=kind, message=msg)


def _usage(s: Session, sess: dict, ledger: list[sqlite3.Row], model, provider):
    """goose's input_tokens include cache reads and writes; vibewrapped counts them apart."""
    rows = [dict(r) for r in ledger] or [{
        "id": "session", "created_timestamp": sess.get("updated_at"), "model": model,
        **{k: sess.get(f"accumulated_{k}") or sess.get(k) for k in
           ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")},
        "cost": sess.get("accumulated_cost")}]
    for u in rows:
        read, write = u.get("cache_read_tokens") or 0, u.get("cache_write_tokens") or 0
        s.add_usage(u.get("created_timestamp"), model=u.get("model") or model, provider=provider,
                    input=max((u.get("input_tokens") or 0) - read - write, 0), output=u.get("output_tokens") or 0,
                    cache_read=read, cache_write=write, cost=u.get("cost"), key=f"ledger:{u['id']}")

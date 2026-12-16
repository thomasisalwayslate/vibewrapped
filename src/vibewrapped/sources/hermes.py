"""Hermes Agent (Nous Research): ~/.hermes/state.db, and ~/.hermes/profiles/<name>/state.db for named
agents (HERMES_HOME moves ~/.hermes). The per-session .jsonl files of early versions were imported into
state.db and are not read.

`sessions` holds each session's source (cli, desktop, telegram, subagent, cron, ...), folder, title,
model and token totals, `session_model_usage` the same totals per model, and `messages` one row per
turn: user and assistant text, assistant tool_calls (OpenAI-style JSON) and role=tool results.
Columns arrive with migrations, so they are probed. Schema: github.com/NousResearch/hermes-agent
(persistence/sqlite/_schema_ddl.py, apps/docs/content/en/developer-guide/session-storage.md).
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from ..core import Session, as_dict, iso, json_target, parse_ts
from . import Ctx

NAME = "hermes"
LABEL = "Hermes Agent"
KIND = {"subagent": "subagent", "cron": "delegated", "kanban": "delegated"}
SESSION_COLS = ("id", "source", "model", "model_config", "parent_session_id", "started_at", "ended_at", "title", "cwd",
                "billing_provider", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                "reasoning_tokens", "estimated_cost_usd", "actual_cost_usd")
MESSAGE_COLS = ("id", "session_id", "role", "content", "tool_call_id", "tool_calls", "timestamp", "observed",
                "_compressed_summary", "active", "compacted", "display_kind", "message_uid")
TOKENS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens")


def _root(ctx: Ctx) -> Path:
    home = os.environ.get("HERMES_HOME")
    return ctx.path(NAME, Path(home) if home else ctx.home_path / ".hermes")


def locations(ctx: Ctx) -> list[Path]:
    root = _root(ctx)
    return [p for p in (root / "state.db", *sorted(root.glob("profiles/*/state.db"))) if p.is_file()]


def jobs(ctx: Ctx) -> list:
    return [(ctx, str(p)) for p in locations(ctx)]


def _loads(s):
    try:
        return json.loads(s)
    except (TypeError, ValueError):
        return None


def _select(con: sqlite3.Connection, table: str, want: tuple[str, ...]) -> str:
    have = {r[1] for r in con.execute(f"PRAGMA table_info({table})")}
    return ", ".join(c if c in have else f"NULL AS {c}" for c in want)


def parse(job) -> list[dict]:
    ctx, db = job
    # mode=ro without immutable: Hermes may be running and writing to its WAL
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
    for r in con.execute(f"SELECT {_select(con, 'messages', MESSAGE_COLS)} FROM messages "
                         "ORDER BY session_id, timestamp, id"):
        msgs.setdefault(r["session_id"], []).append(r)
    per_model: dict[str, list[sqlite3.Row]] = {}
    if "session_model_usage" in tables:
        for r in con.execute("SELECT * FROM session_model_usage"):
            per_model.setdefault(r["session_id"], []).append(r)

    projects = ctx.projects()
    # Compaction keeps the old rows (active=0) beside the retained copies, and a compression continuation
    # starts as a copy of its parent: a copy keeps the original's message_uid, so each is read once.
    seen: set[str] = set()
    out = []
    for row in con.execute(f"SELECT {_select(con, 'sessions', SESSION_COLS)} FROM sessions ORDER BY started_at"):
        sess = dict(row)
        if sess["id"] not in msgs:
            continue
        source = sess["source"] or "cli"
        kind = KIND.get(source, "main")
        if "_delegate_from" in as_dict(_loads(sess["model_config"])):  # a subagent spawned under a gateway turn
            kind = "subagent"
        s = Session(sess["id"], NAME, db, projects)
        s.row.update(cwd=sess["cwd"] or None, title=sess["title"] or None, parent_id=sess["parent_session_id"],
                     kind=kind, client=f"{NAME}-{source}")
        s.tick(sess["started_at"])
        s.tick(sess["ended_at"])
        s.add_model(sess["model"], sess["billing_provider"], weight=0)
        _messages(s, msgs[sess["id"]], sess["model"], seen)
        _usage(s, sess, per_model.get(sess["id"], []))
        out.append(s.finish())
    return out


def _messages(s: Session, rows: list[sqlite3.Row], model, seen: set[str]):
    results = {r["tool_call_id"]: r["content"] for r in rows if r["role"] == "tool" and r["tool_call_id"]}
    author = "human" if s.row["kind"] == "main" else "agent"
    for r in rows:
        if r["active"] == 0 and not r["compacted"]:  # rewound: taken back with /undo or a rewind
            continue
        if r["message_uid"]:
            if r["message_uid"] in seen:
                continue
            seen.add(r["message_uid"])
        ts = r["timestamp"]
        s.tick(ts)
        if r["_compressed_summary"]:
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1
            continue
        # hidden rows are scaffolding for the model, observed rows chat lines not addressed to Hermes
        shown = not r["observed"] and r["display_kind"] not in ("hidden", "failed_turn")
        text = r["content"] if isinstance(r["content"], str) else None
        if r["role"] == "user" and shown:
            s.add_message("user", author, ts, text, source_id=r["message_uid"] or r["id"])
        elif r["role"] == "assistant":
            s.add_model(model)
            if shown:
                s.add_message("assistant", "model", ts, text, model=model, source_id=r["message_uid"] or r["id"])
            calls = _loads(r["tool_calls"])
            for c in calls if isinstance(calls, list) else []:
                if isinstance(c, dict):
                    _tool(s, c, results.get(c.get("id")), ts)


def _tool(s: Session, c: dict, result, ts):
    fn = as_dict(c.get("function"))
    tool = str(fn.get("name") or "?")
    args = fn.get("arguments")
    args = as_dict(_loads(args) if isinstance(args, str) else args)
    cmd = args.get("command") if tool == "terminal" and isinstance(args.get("command"), str) else None
    target = args.get("path") or args.get("file_path") or args.get("url") or args.get("urls") or args.get("pattern") \
        or args.get("query")
    res = as_dict(_loads(result)) if isinstance(result, str) else {}
    exit_code = res.get("exit_code") if isinstance(res.get("exit_code"), int) else None
    if result is None or res.get("status") == "pending_approval":
        status = "unknown"
    elif res.get("status") == "blocked":  # refused by the approval guard or by you
        status = "denied"
    elif res.get("error") or exit_code not in (None, 0):
        status = "failed"
    else:
        status = "ok"
    s.add_tool_call(tool=tool, command=cmd, target=json_target(target), timestamp=iso(parse_ts(ts)), status=status,
                    denial_kind="rejected" if status == "denied" else None, exit_code=exit_code, duration_s=None,
                    cwd=args.get("workdir"))


def _usage(s: Session, sess: dict, per_model: list[sqlite3.Row]):
    """Hermes's input_tokens already leave out cache reads and writes."""
    rows = [dict(r) for r in per_model] or [{**sess, "last_seen": sess["ended_at"]}]
    for u in rows:
        provider = u.get("billing_provider") or None
        s.add_model(u.get("model"), provider)
        s.add_usage(u.get("last_seen") or sess["started_at"], model=u.get("model"), provider=provider,
                    **{k.removesuffix("_tokens"): u.get(k) or 0 for k in TOKENS},
                    cost=u.get("actual_cost_usd") or u.get("estimated_cost_usd") or None,
                    key="|".join(str(u.get(k)) for k in ("model", "billing_provider", "billing_base_url", "billing_mode", "task")))

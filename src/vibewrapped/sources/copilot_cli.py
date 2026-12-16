"""GitHub Copilot CLI (`copilot`): ~/.copilot/session-state/<session>/events.jsonl, with the session's
folder and name in workspace.yaml beside it (COPILOT_HOME moves ~/.copilot). Before v1.0.11 a session
was one flat session-state/<session>.jsonl.

Each line is an event {type, data, id, timestamp, agentId?}: session.start (data.context.cwd,
selectedModel), session.model_change, user.message, assistant.message, tool.execution_start and
tool.execution_complete (paired by toolCallId), permission.completed, abort, session.error, and token
counts in session.usage_record (one per model call) or, in older logs, session.shutdown's cumulative
modelMetrics. Schema: github.com/microsoft/copilot-sdk (go/rpc/zsession_events.go).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from ..core import LIMIT_TEXT_RX, Session, as_dict, iso, json_target, limit_window, parse_ts
from . import Ctx

NAME = "copilot-cli"
LABEL = "Copilot CLI"
SHELLS = ("bash", "powershell")
TOKENS = ("inputTokens", "outputTokens", "cacheReadTokens", "cacheWriteTokens", "reasoningTokens")


def _root(ctx: Ctx) -> Path:
    home = os.environ.get("COPILOT_HOME")
    return ctx.path(NAME, Path(home) if home else ctx.home_path / ".copilot")


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_root(ctx) / "session-state",) if p.is_dir()]


def _yaml(path: Path) -> dict[str, str]:
    """workspace.yaml's top-level `key: value` lines (cwd, name, summary, client_name, ...)."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}
    out = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith((" ", "#")):
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            out[key.strip()] = "" if value in ("~", "null") else value
    return out


def jobs(ctx: Ctx) -> list:
    out = []
    for d in locations(ctx):
        for p in sorted(d.iterdir()):
            if (p / "events.jsonl").is_file():
                out.append((ctx, str(p / "events.jsonl"), _yaml(p / "workspace.yaml")))
            elif p.suffix == ".jsonl" and p.is_file():
                out.append((ctx, str(p), {}))
    return out


def parse(job) -> list[dict]:
    ctx, path, meta = job
    s = Session(meta.get("id") or (Path(path).parent.name if Path(path).name == "events.jsonl" else Path(path).stem),
                NAME, path, ctx.projects())
    s.row.update(cwd=meta.get("cwd") or None, title=meta.get("name") or meta.get("summary") or None,
                 client=meta.get("client_name") or "copilot-cli")
    model = None
    starts: dict[str, tuple[dict, object]] = {}
    denied: dict[str, str] = {}
    shutdowns: dict[str, dict] = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("checkpoint"):  # a replay copy of history already in the log
            continue
        typ, ts, data = e.get("type"), e.get("timestamp"), as_dict(e.get("data"))
        s.tick(ts)
        if typ in ("session.start", "session.resume"):
            if typ == "session.start" and data.get("sessionId"):
                s.row["id"] = data["sessionId"]
            s.row["cwd"] = s.row["cwd"] or as_dict(data.get("context")).get("cwd") or None
            model = data.get("selectedModel") or model
            s.add_model(model, "github", weight=0)
        elif typ == "session.model_change" and data.get("newModel") not in (None, "", "auto"):
            model = data["newModel"]
            s.add_model(model, "github", weight=0)
        elif typ == "user.message":
            source = str(data.get("source") or "")
            agent = e.get("agentId") or source.startswith(("agent-", "skill-")) or data.get("isAutopilotContinuation")
            s.add_message("user", "agent" if agent else "human", ts, data.get("content"),
                          kind="queued" if data.get("delivery") in ("queued", "steering") else None,
                          source_id=data.get("messageId") or e.get("id"))
        elif typ == "assistant.message":
            said = data.get("model") or model
            s.add_model(said, "github")
            s.add_message("assistant", "model", ts, data.get("content"), model=said,
                          source_id=data.get("messageId") or e.get("id"))
        elif typ == "tool.execution_start":
            starts[str(data.get("toolCallId"))] = (data, ts)
        elif typ == "permission.completed" and str(as_dict(data.get("result")).get("kind")).startswith("denied"):
            denied[str(data.get("toolCallId"))] = as_dict(data.get("result"))["kind"]
        elif typ == "tool.execution_complete":
            call_id = str(data.get("toolCallId"))
            start, began = starts.pop(call_id, ({}, ts))
            _tool(s, start, data, began, ts, denied.get(call_id))
        elif typ == "abort" and str(data.get("reason") or "user").startswith("user"):
            s.add_interrupt(ts)
        elif typ == "session.error":
            msg = str(data.get("message") or data.get("errorType") or "error")
            if data.get("errorType") in ("rate_limit", "quota") or LIMIT_TEXT_RX.search(msg):
                s.add_limit(ts, "hit", window=limit_window(msg), message=msg)
            else:
                s.add_limit(ts, "api_error", window=data.get("errorType"), message=msg)
        elif typ == "session.usage_record":
            u = as_dict(data.get("usage")) or data
            _usage(s, ts, u.get("model") or model, {k: u.get(k) for k in TOKENS}, key=e.get("id"))
        elif typ == "session.shutdown":
            # Each shutdown holds the session's running totals per model, so the largest count is the total.
            for m, metric in as_dict(data.get("modelMetrics")).items():
                u = as_dict(as_dict(metric).get("usage"))
                peak = shutdowns.setdefault(m, {})
                for k in TOKENS:
                    peak[k] = max(peak.get(k, 0), int(u.get(k) or 0))
                peak["at"] = ts
    for call_id, (start, began) in starts.items():
        _tool(s, start, {}, began, None, denied.get(call_id))
    if not s.usage:  # logs from before session.usage_record
        for m, peak in shutdowns.items():
            _usage(s, peak.pop("at"), model if m == "auto" else m, peak)
    if not s.messages:
        return []
    return [s.finish()]


def _usage(s: Session, ts, model, u: dict, key=None):
    # Copilot's inputTokens include the tokens read from and written to the prompt cache.
    cache_read, cache_write = int(u.get("cacheReadTokens") or 0), int(u.get("cacheWriteTokens") or 0)
    s.add_usage(ts, model=model, provider="github", input=max(int(u.get("inputTokens") or 0) - cache_read - cache_write, 0),
                output=int(u.get("outputTokens") or 0), cache_read=cache_read, cache_write=cache_write,
                reasoning=int(u.get("reasoningTokens") or 0), key=key)


def _tool(s: Session, start: dict, done: dict, began, ended, denial: str | None):
    name = str(start.get("toolName") or done.get("toolName") or "?")
    if start.get("mcpServerName"):
        name = f"mcp:{start['mcpServerName']}.{start.get('mcpToolName') or name}"
    args = as_dict(start.get("arguments"))
    cmd = args.get("command") if name in SHELLS and isinstance(args.get("command"), str) else None
    exit_code = as_dict(done.get("shellExecution")).get("exitCode")
    if denial:
        status = "denied"
    elif not done:
        status = "unknown"
    elif done.get("success") and exit_code in (None, 0):
        status = "ok"
    else:
        status = "failed"
    t0, t1 = parse_ts(began), parse_ts(ended)
    s.add_tool_call(tool=name, command=cmd, target=json_target(args.get("path") or args.get("url") or args.get("pattern")
                                                                or args.get("query")),
                    timestamp=iso(t0), status=status, denial_kind=denial, exit_code=exit_code,
                    duration_s=round(t1 - t0, 3) if t0 and t1 else None, cwd=None)

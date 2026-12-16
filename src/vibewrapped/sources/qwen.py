"""Qwen Code: ~/.qwen/projects/<sanitized-cwd>/chats/<session>.jsonl, archived chats in chats/archive/,
and subagent runs in subagents/<session>/agent-<id>.jsonl (QWEN_RUNTIME_DIR or QWEN_HOME moves ~/.qwen).

Qwen Code forked Gemini CLI but logs like Claude Code: one record per line {uuid, parentUuid, sessionId,
timestamp, type (user, assistant, tool_result, system), subtype, cwd, model, usageMetadata,
toolCallResult} with Gemini-style `message.parts` (text, functionCall, functionResponse). Schema:
github.com/QwenLM/qwen-code (packages/core/src/services/chatRecordingService.ts, agents/agent-transcript.ts).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from ..core import Session, as_dict, iso, json_target, parse_ts
from . import Ctx

NAME = "qwen-code"
LABEL = "Qwen Code"
SESSION_RX = re.compile(r"[0-9a-fA-F-]{32,36}\.jsonl")  # not the ledgers and archive metadata beside them
STATUS = {"success": "ok", "error": "failed", "cancelled": "denied"}
EXIT_RX = re.compile(r"Exit Code: (-?\d+)")
# User records with these subtypes are words you typed; the rest are notifications, cron runs and agent messages.
TYPED = {None: None, "mid_turn_user_message": "queued"}


def _projects(ctx: Ctx) -> Path:
    home = os.environ.get("QWEN_RUNTIME_DIR") or os.environ.get("QWEN_HOME")
    return ctx.path(NAME, Path(home).expanduser() if home else ctx.home_path / ".qwen") / "projects"


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_projects(ctx),) if p.is_dir()]


def jobs(ctx: Ctx) -> list:
    out = []
    for root in locations(ctx):
        for chats in sorted(root.glob("*/chats")):
            for f in [*sorted(chats.glob("*.jsonl")), *sorted(chats.glob("archive/*.jsonl"))]:
                if SESSION_RX.fullmatch(f.name):
                    out.append((ctx, str(f), None))
        for f in sorted(root.glob("*/subagents/*/agent-*.jsonl")):
            out.append((ctx, str(f), f.parent.name))
    return out


def _text(parts) -> str:
    return "\n".join(p["text"] for p in parts if isinstance(p, dict) and isinstance(p.get("text"), str)
                     and not p.get("thought"))


def parse(job) -> list[dict]:
    ctx, path, parent = job
    # A subagent's records carry its parent's sessionId, so it is named after its file.
    s = Session(f"{parent}:{Path(path).stem}" if parent else Path(path).stem, NAME, path, ctx.projects())
    s.row.update(client="qwen-code", kind="subagent" if parent else "main", parent_id=parent)
    pending: dict[str, dict] = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        typ, sub, ts = d.get("type"), d.get("subtype"), d.get("timestamp")
        parts = as_dict(d.get("message")).get("parts")
        parts = parts if isinstance(parts, list) else []
        s.tick(ts)
        if not parent and d.get("sessionId"):
            s.row["id"] = d["sessionId"]
        s.row["cwd"] = s.row["cwd"] or d.get("cwd") or None
        if typ == "user" and sub in TYPED and d.get("provenance") in (None, "real_user"):
            text = as_dict(d.get("systemPayload")).get("displayText") or _text(parts)
            s.add_message("user", "agent" if parent else "human", ts, text, kind=TYPED[sub], source_id=d.get("uuid"))
        elif typ == "assistant":
            model = d.get("model") if isinstance(d.get("model"), str) else None
            s.add_model(model, "qwen")
            u = as_dict(d.get("usageMetadata"))
            cached = int(u.get("cachedContentTokenCount") or 0)
            s.add_usage(ts, model=model, provider="qwen", input=max(int(u.get("promptTokenCount") or 0) - cached, 0),
                        output=int(u.get("candidatesTokenCount") or 0), cache_read=cached,
                        reasoning=int(u.get("thoughtsTokenCount") or 0), key=d.get("uuid"))
            s.add_message("assistant", "model", ts, _text(parts), model=model, source_id=d.get("uuid"))
            for p in parts:
                call = as_dict(as_dict(p).get("functionCall"))
                if call:
                    pending[str(call.get("id"))] = _call(s, call, ts)
        elif typ == "tool_result":
            res = as_dict(d.get("toolCallResult"))
            responses = [as_dict(as_dict(p).get("functionResponse")) for p in parts]
            call_id = str(res.get("callId") or next((r.get("id") for r in responses if r.get("id")), None))
            call = pending.pop(call_id, None)
            if call is not None:
                _result(s, call, res, [as_dict(r.get("response")) for r in responses])
        elif typ == "system" and sub == "custom_title":
            s.row["title"] = as_dict(d.get("systemPayload")).get("customTitle") or s.row["title"]
        elif typ == "system" and sub == "chat_compression":
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1
    for call in pending.values():  # calls that never got a result (the session ended)
        call.update(status="unknown", exit_code=None)
        s.add_tool_call(**call)
    if not s.messages:
        return []
    return [s.finish()]


def _call(s: Session, call: dict, ts) -> dict:
    args = as_dict(call.get("args"))
    cmd = args.get("command") if isinstance(args.get("command"), str) else None
    target = (args.get("file_path") or args.get("absolute_path") or args.get("path") or args.get("url")
              or args.get("pattern") or args.get("query") or args.get("description"))
    return {"tool": str(call.get("name") or "?"), "command": cmd, "target": json_target(target),
            "timestamp": iso(parse_ts(ts)), "denial_kind": None, "duration_s": None,
            "cwd": args.get("directory"), "after_seq": len(s.messages) - 1 if s.messages else None}


def _result(s: Session, call: dict, res: dict, responses: list[dict]):
    status = STATUS.get(str(res.get("status")))
    if status is None:  # a subagent's results only carry a status when they failed
        status = "failed" if any("error" in r for r in responses) else "ok"
    exit_code = None
    if call["command"] is not None:
        m = EXIT_RX.search(json.dumps(responses, ensure_ascii=False))
        exit_code = int(m.group(1)) if m else None
        if status == "ok" and exit_code not in (None, 0):
            status = "failed"
    call.update(status=status, exit_code=exit_code, denial_kind="rejected" if status == "denied" else None)
    s.add_tool_call(**call)

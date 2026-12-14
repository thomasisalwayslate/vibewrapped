"""Generic import: any *.jsonl file in ~/.local/share/vibewrapped/imports/.

One JSON object per message, for tools vibewrapped has no adapter for yet (or your own scripts
that call Ollama, LM Studio or any API). Only `session`, `role` and `text` are required:

    {"session": "chat-42", "role": "user", "text": "why is the build red?",
     "timestamp": "2026-12-01T09:30:00Z", "source": "my-ollama-script", "model": "qwen3:14b",
     "provider": "ollama", "cwd": "/home/me/code/atlas", "title": "CI debugging",
     "tokens_in": 812, "tokens_out": 240}

`role` is user, assistant or tool. A user message is counted as typed by you unless it has
"author": "agent". A tool line may add "command" and "status" (ok | failed | denied).
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core import Session, iso, json_target, parse_ts
from . import Ctx

NAME = "import"
LABEL = "JSONL imports"
WHERE = "~/.local/share/vibewrapped/imports/*.jsonl"  # where it looks, for `vibewrapped doctor`


def _dir(ctx: Ctx) -> Path:
    return Path(ctx.imports_dir) if ctx.imports_dir else ctx.home_path / ".local" / "share" / "vibewrapped" / "imports"


def locations(ctx: Ctx) -> list[Path]:
    d = _dir(ctx)
    return [d] if d.exists() and any(d.glob("*.jsonl")) else []


def jobs(ctx: Ctx) -> list:
    d = _dir(ctx)
    return [(ctx, str(p)) for p in sorted(d.glob("*.jsonl"))] if d.exists() else []


def parse(job) -> list[dict]:
    ctx, path = job
    projects = ctx.projects()
    sessions: dict[str, Session] = {}
    with open(path, "rb") as fh:
        for raw in fh:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(d, dict) or not d.get("session") or not d.get("role"):
                continue
            sid = f"{Path(path).stem}:{d['session']}"
            s = sessions.get(sid)
            if s is None:
                s = sessions[sid] = Session(sid, str(d.get("source") or NAME), path, projects)
                s.row.update(cwd=d.get("cwd"), project=d.get("project"), title=d.get("title"), client=d.get("source"))
                if d.get("project"):
                    s.row["project_source"] = "import"
            ts = d.get("timestamp")
            s.tick(ts)
            model, provider = d.get("model"), d.get("provider")
            role = d["role"]
            if role == "user":
                s.add_message("user", "agent" if d.get("author") == "agent" else "human", ts, d.get("text"),
                              source_id=d.get("id"))
            elif role == "assistant":
                s.add_model(model, provider)
                s.add_message("assistant", "model", ts, d.get("text"), model=model, source_id=d.get("id"))
                s.add_usage(ts, model=model, provider=provider, input=d.get("tokens_in") or 0,
                            output=d.get("tokens_out") or 0, cost=d.get("cost"))
            elif role == "tool":
                s.add_tool_call(tool=str(d.get("tool") or "tool"), command=d.get("command"),
                                target=json_target(d.get("target")), timestamp=iso(parse_ts(ts)), status=d.get("status") or "ok",
                                denial_kind=None, exit_code=d.get("exit_code"), duration_s=None)
    return [s.finish() for s in sessions.values()]

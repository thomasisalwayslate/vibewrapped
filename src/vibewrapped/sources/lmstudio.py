"""LM Studio chats: ~/.lmstudio/conversations/**/*.conversation.json (experimental).

The format is undocumented. Messages carry no timestamps, so a chat counts as one moment
(its createdAt) for activity and time estimates.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core import Session, as_dict, text_of, unread
from . import Ctx

NAME = "lmstudio"
LABEL = "LM Studio (experimental)"
WHERE = "~/.lmstudio/conversations"  # where it looks, for `vibewrapped doctor`


def _dir(ctx: Ctx) -> Path:
    return ctx.path(NAME, ctx.home_path / ".lmstudio" / "conversations")


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_dir(ctx),) if p.exists()]


def jobs(ctx: Ctx) -> list:
    d = _dir(ctx)
    return [(ctx, str(p)) for p in sorted(d.rglob("*.conversation.json"))] if d.exists() else []


def _version(msg: dict) -> dict:
    versions = msg.get("versions") or []
    i = msg.get("currentlySelected") or 0
    if isinstance(versions, list) and versions:
        v = versions[i] if 0 <= i < len(versions) else versions[-1]
        return v if isinstance(v, dict) else {}
    return msg


def parse(job) -> list[dict]:
    ctx, path = job
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return [unread(path, f"{type(e).__name__}: {e}")]
    if not isinstance(d, dict):
        return []
    s = Session(Path(path).name.removesuffix(".conversation.json"), NAME, path, ctx.projects())
    created = d.get("createdAt")
    last = as_dict(d.get("lastUsedModel"))
    s.row.update(title=d.get("name") or None, client="lmstudio", provider="lmstudio")
    s.tick(created)
    for msg in d.get("messages") or []:
        if not isinstance(msg, dict):
            continue
        v = _version(msg)
        role = v.get("role")
        if role == "user":
            s.add_message("user", "human", created, text_of(v.get("content")))
        elif role == "assistant":
            texts = []
            for step in v.get("steps") or [v]:
                if not isinstance(step, dict):
                    continue
                texts.append(text_of(step.get("content")))
                gen = as_dict(step.get("genInfo"))
                stats = as_dict(gen.get("stats"))
                model = gen.get("indexedModelIdentifier") or gen.get("identifier") or last.get("identifier")
                s.add_model(model, "lmstudio")
                s.add_usage(created, model=model, provider="lmstudio", input=stats.get("promptTokensCount") or 0,
                            output=stats.get("predictedTokensCount") or 0)
            s.add_message("assistant", "model", created, "\n".join(t for t in texts if t))
    if not s.messages:
        return []
    return [s.finish()]

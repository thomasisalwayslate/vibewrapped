"""Gemini CLI: ~/.gemini/tmp/<project>/chats/session-*.jsonl (and the older session-*.json).

The project folder is named after the project, with its path in a `.project_root` file (newer
versions, also listed in ~/.gemini/projects.json), or is the SHA-256 of the project's path (older
ones). A session file holds a metadata line, one line per message ({id, timestamp, type, content,
toolCalls, tokens, model}) and update lines ($set, $patch, $rewindTo); older files are one JSON object
with a `messages` list. Subagent sessions sit in a folder named after their parent session.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..core import DEFAULT_ROOTS, LIMIT_TEXT_RX, Session, as_dict, iso, json_target, limit_window, parse_ts
from . import Ctx

NAME = "gemini"
LABEL = "Gemini CLI"
WHERE = "~/.gemini/tmp/*/chats"  # where it looks, for `vibewrapped doctor`
EXIT_RX = re.compile(r"Exit Code: (-?\d+)")
STATUS = {"success": "ok", "error": "failed", "cancelled": "denied"}


def _tmp_dirs(ctx: Ctx) -> list[Path]:
    dirs = [ctx.path(NAME, ctx.home_path / ".gemini" / "tmp"), ctx.home_path / ".cache" / ".gemini" / "tmp"]
    return [d for d in dirs if d.is_dir()]


def locations(ctx: Ctx) -> list[Path]:
    return [d for d in _tmp_dirs(ctx) if any(d.glob("*/chats"))]


def _project_roots(ctx: Ctx) -> dict[str, str]:
    """Project folder name -> the project's path, from .project_root files, projects.json and path hashes."""
    known: dict[str, str] = {}
    registry = ctx.home_path / ".gemini" / "projects.json"
    try:
        projects = as_dict(json.loads(registry.read_text(encoding="utf-8")).get("projects"))
    except (OSError, ValueError, AttributeError):
        projects = {}
    for path, slug in projects.items():
        known[str(slug)] = str(path)
    # Older folders are named by the SHA-256 of the path: hash the folders that could be projects.
    candidates = set(projects)
    for root in [*DEFAULT_ROOTS, *ctx.roots]:
        base = Path(root).expanduser() if root.startswith(("~", "/")) else ctx.home_path / root
        if base.is_dir():
            candidates.update(str(p) for p in base.iterdir() if p.is_dir())
    for path in candidates:
        known.setdefault(hashlib.sha256(path.encode()).hexdigest(), path)
    return known


def jobs(ctx: Ctx) -> list:
    out = []
    known = None
    for tmp in _tmp_dirs(ctx):
        for chats in sorted(tmp.glob("*/chats")):
            marker = chats.parent / ".project_root"
            try:
                root = marker.read_text(encoding="utf-8").strip() or None
            except OSError:
                if known is None:
                    known = _project_roots(ctx)
                root = known.get(chats.parent.name)
            for f in sorted(chats.rglob("*.json*")):
                if f.suffix in (".json", ".jsonl") and f.is_file():
                    parent = f.parent.name if f.parent != chats else None
                    out.append((ctx, str(f), root, parent))
    return out


def _text(content) -> str:
    """Text from a PartListUnion: a string, a part, or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        text = content.get("text")
        return text if isinstance(text, str) and not content.get("thought") else ""
    if isinstance(content, list):
        return "\n".join(t for t in (_text(p) for p in content) if t)
    return ""


def _read(path: str) -> tuple[dict, list[dict]]:
    """The session's metadata and its messages, with every update applied."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    if path.endswith(".json"):
        if not raw.strip():
            return {}, []
        d = as_dict(json.loads(raw))  # not JSON: the build notes the file as unread and goes on
        return d, [m for m in d.get("messages") or [] if isinstance(m, dict)]
    meta: dict = {}
    msgs: list[dict] = []
    for line in raw.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        if "$rewindTo" in rec:  # the conversation went back to before this message
            ids = [m.get("id") for m in msgs]
            if rec["$rewindTo"] in ids:
                del msgs[ids.index(rec["$rewindTo"]):]
        elif "$set" in rec:
            upd = as_dict(rec["$set"])
            if isinstance(upd.get("messages"), list):
                msgs = [m for m in upd["messages"] if isinstance(m, dict)]
            meta.update({k: v for k, v in upd.items() if k != "messages"})
        elif "$patch" in rec:
            _patch(msgs, as_dict(rec["$patch"]))
        elif "type" in rec and "id" in rec:
            ids = [m.get("id") for m in msgs]
            if rec["id"] in ids:
                msgs[ids.index(rec["id"])] = rec
            else:
                msgs.append(rec)
        elif "sessionId" in rec:
            meta.update(rec)
    return meta, msgs


def _patch(msgs: list[dict], p: dict):
    by_id = {m.get("id"): m for m in msgs}
    for u in [p, *[as_dict(x) for x in p.get("updates") or []]]:
        m = by_id.get(u.get("id"))
        if m is None:
            continue
        if "content" in u:
            m["content"] = u["content"]
        for tp in u.get("toolCalls") or []:
            tp = as_dict(tp)
            for tc in m.get("toolCalls") or []:
                if isinstance(tc, dict) and tc.get("id") == tp.get("id") and "result" in tp:
                    tc["result"] = tp["result"]
    gone = set(p.get("removeIds") or [])
    if gone:
        msgs[:] = [m for m in msgs if m.get("id") not in gone]
    order = p.get("orderIds")
    if isinstance(order, list):
        rank = {mid: i for i, mid in enumerate(order)}
        msgs.sort(key=lambda m: rank.get(m.get("id"), len(rank)))


def parse(job) -> list[dict]:
    ctx, path, root, parent = job
    meta, msgs = _read(path)
    if not msgs:
        return []
    sid = str(meta.get("sessionId") or Path(path).stem)
    s = Session(sid, NAME, path, ctx.projects())
    kind = meta.get("kind") or ("subagent" if parent else "main")
    s.row.update(cwd=root, title=(meta.get("summary") or None), client="gemini-cli", kind=kind,
                 parent_id=parent if kind == "subagent" else None)
    s.tick(meta.get("startTime"))
    author = "human" if kind == "main" else "agent"
    for m in msgs:
        ts, typ = m.get("timestamp"), m.get("type")
        s.tick(ts)
        text = _text(m.get("content"))
        if typ == "user":
            s.add_message("user", author, ts, text, source_id=m.get("id"))
        elif typ == "gemini":
            model = m.get("model") if isinstance(m.get("model"), str) else None
            s.add_model(model, "google")
            tok = as_dict(m.get("tokens"))
            cached = int(tok.get("cached") or 0)
            s.add_usage(ts, model=model, provider="google", input=max(int(tok.get("input") or 0) - cached, 0),
                        output=int(tok.get("output") or 0), cache_read=cached, reasoning=int(tok.get("thoughts") or 0),
                        key=m.get("id"))
            for tc in m.get("toolCalls") or []:
                if isinstance(tc, dict):
                    _tool(s, tc, ts)
            s.add_message("assistant", "model", ts, text, model=model, source_id=m.get("id"))
        elif typ == "error":
            if "429" in text or "RESOURCE_EXHAUSTED" in text or LIMIT_TEXT_RX.search(text):
                s.add_limit(ts, "hit", window=limit_window(text), message=text)
            else:
                s.add_limit(ts, "api_error", message=text)
        elif typ == "info" and re.search(r"request cancell?ed", text, re.I):
            s.add_interrupt(ts)
    return [s.finish()]


def _tool(s: Session, tc: dict, ts):
    args = as_dict(tc.get("args"))
    cmd = args.get("command") if isinstance(args.get("command"), str) else None
    target = (args.get("file_path") or args.get("absolute_path") or args.get("path") or args.get("dir_path")
              or args.get("url") or args.get("pattern") or args.get("query") or args.get("description"))
    status = STATUS.get(str(tc.get("status")), "unknown")
    exit_code = None
    if cmd is not None:
        m = EXIT_RX.search(json.dumps(tc.get("result"), ensure_ascii=False))
        exit_code = int(m.group(1)) if m else None
        if status == "ok" and exit_code not in (None, 0):
            status = "failed"
    s.add_tool_call(tool=str(tc.get("name") or "?"), command=cmd, target=json_target(target),
                    timestamp=iso(parse_ts(tc.get("timestamp") or ts)), status=status,
                    denial_kind="rejected" if status == "denied" else None, exit_code=exit_code, duration_s=None,
                    cwd=args.get("directory") or args.get("dir_path"))

"""Cline: the tasks the Cline extension keeps in its editor's global storage, and Cline CLI's.

    macOS    ~/Library/Application Support/Code/User/globalStorage/saoudrizwan.claude-dev
    Linux    ~/.config/Code/User/globalStorage/saoudrizwan.claude-dev
    Windows  %APPDATA%/Code/User/globalStorage/saoudrizwan.claude-dev
    CLI      ~/.cline/data

(and the same under Code - Insiders, Cursor and Windsurf). Each task is a folder tasks/<id>/ with:
ui_messages.json, what the chat panel shows, rows {ts, type: say|ask, say|ask, text}: the task and your feedback
as typed ("task", "user_feedback"), the AI's text, and "api_req_started" rows whose text is JSON with
tokensIn/tokensOut/cacheWrites/cacheReads/cost; api_conversation_history.json, the Anthropic-style messages sent to
the model, with tool_use/tool_result blocks, or "[tool for 'x'] Result:" text from models that call tools in XML,
and (newer versions) ts and modelInfo; task_metadata.json, with model_usage. state/taskHistory.json lists tasks
with their folder (cwdOnTaskInitialization) and modelId. Roo Code (roo.py) keeps the same files. Cline 4's SDK
sessions (~/.cline/data/sessions) are another format, not read here.
Format: github.com/cline/cline v3.89, apps/vscode/src (shared/ExtensionMessage.ts, shared/HistoryItem.ts,
core/storage/disk.ts, core/task/).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..core import Session, as_dict, iso, json_target, parse_ts, text_of
from . import Ctx

NAME = "cline"
LABEL = "Cline"
EXT = "saoudrizwan.claude-dev"
CLI = Path(".cline") / "data"
HOSTS = (("Code", "vscode"), ("Code - Insiders", "vscode-insiders"), ("Cursor", "cursor"), ("Windsurf", "windsurf"))
RESULT_RX = re.compile(r"\[(\w+)(?: for '(.*?)')?(?: in '[^']*')?\] Result:", re.S)
CWD_RX = re.compile(r"# Current (?:Working|Workspace) Directory \(([^)\n]+)\) Files")
MODEL_RX = re.compile(r"<model>([^<\n]+)</model>")
TARGET_KEYS = ("path", "absolutePath", "file_path", "url", "uri", "regex", "query")


def storage_dirs(ctx: Ctx, name: str, ext: str, cli: Path) -> dict[Path, str]:
    """Each storage folder that holds tasks/, with the client that wrote it."""
    home = ctx.home_path
    bases = (home / "Library" / "Application Support", home / ".config", home / "AppData" / "Roaming")
    found: dict[Path, str] = {}
    for d, client in [*((b / app / "User" / "globalStorage" / ext, c) for app, c in HOSTS for b in bases),
                      (home / cli, "cli")]:
        found.setdefault(ctx.path(name, d), client)
    return {d: c for d, c in found.items() if (d / "tasks").is_dir()}


def task_jobs(ctx: Ctx, name: str, ext: str, cli: Path) -> list:
    out = []
    for root, client in storage_dirs(ctx, name, ext, cli).items():
        history = _load(root / "state" / "taskHistory.json")
        index = {str(h.get("id")): h for h in history if isinstance(h, dict)} if isinstance(history, list) else {}
        for d in sorted(p for p in (root / "tasks").iterdir() if p.is_dir()):
            out.append((ctx, str(d), name, client, index.get(d.name, {})))
    return out


def locations(ctx: Ctx) -> list[Path]:
    return list(storage_dirs(ctx, NAME, EXT, CLI))


def jobs(ctx: Ctx) -> list:
    return task_jobs(ctx, NAME, EXT, CLI)


def _load(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _loads(text) -> dict:
    try:
        return as_dict(json.loads(text))
    except (TypeError, ValueError):
        return {}


def _n(value) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def parse(job) -> list[dict]:
    ctx, task_dir, name, client, hist = job
    d = Path(task_dir)
    ui = _load(d / "ui_messages.json")
    if not isinstance(ui, list):
        return []  # an empty or unreadable task
    api = [m for m in _load(d / "api_conversation_history.json") or [] if isinstance(m, dict)]
    hist = {**hist, **as_dict(_load(d / "history_item.json"))}  # Roo keeps its index entry in the task folder
    env = _env_details(api)
    models = _models(as_dict(_load(d / "task_metadata.json")), api, env, hist)
    calls = _tool_calls(api)

    s = Session(d.name, name, task_dir, ctx.projects())
    parent = hist.get("parentTaskId")
    cwd = hist.get("cwdOnTaskInitialization") or hist.get("workspace")
    if not cwd:
        found = [m.group(1) for _, text in env if (m := CWD_RX.search(text))]
        cwd = next((f for f in found if not f.startswith("Primary:")), None)  # multi-root names only the folder
    s.row.update(cwd=cwd, client=client, kind="subagent" if parent else "main", parent_id=parent)
    _, model, provider = models[0] if models else (0.0, None, None)  # the first known model, until it changes
    started, task = False, ""
    for row in ui:
        if not isinstance(row, dict):
            continue
        ts = row.get("ts")
        t = s.tick(ts) or 0.0
        while calls and calls[0]["_t"] is not None and calls[0]["_t"] <= t:
            _add_call(s, calls.pop(0), cwd)
        while models and models[0][0] <= t:
            _, model, provider = models.pop(0)
        say = row.get("say") if row.get("type") == "say" else None
        ask = row.get("ask") if row.get("type") == "ask" else None
        text = row.get("text") if isinstance(row.get("text"), str) else ""
        if say == "api_req_started":
            started = True
            info = _loads(text)
            reads, writes = _n(info.get("cacheReads")), _n(info.get("cacheWrites"))
            tokens_in, tokens_out = _n(info.get("tokensIn")), _n(info.get("tokensOut"))
            # Cline and Roo before 3.30 count input without the cache (Anthropic style); Roo since then, and
            # OpenAI-style providers, include it. It can only be included when tokensIn is at least that big.
            fresh = tokens_in - reads - writes if tokens_in >= reads + writes else tokens_in
            cost = info.get("cost")
            if any((tokens_in, tokens_out, reads, writes)):
                s.add_model(model, provider)
            s.add_usage(ts, model=model, provider=provider, input=fresh, output=tokens_out,
                        cache_read=reads, cache_write=writes, cost=cost if isinstance(cost, (int, float)) else None,
                        key=str(ts))
            if info.get("cancelReason") == "user_cancelled":
                s.add_interrupt(ts)
        elif say == "task" or (say == "text" and not started):  # Roo shows the task as the first "text" row
            s.add_message("user", "agent" if parent else "human", ts, text)
            task = task or text
        elif say == "user_feedback":
            s.add_message("user", "human", ts, text)
        elif say in ("text", "completion_result"):
            s.add_message("assistant", "model", ts, text, model=model)
        elif ask in ("followup", "plan_mode_respond"):
            body = _loads(text)
            s.add_message("assistant", "model", ts, body.get("question") or body.get("response") or text, model=model)
    for call in calls:  # tool calls logged after the last row, or without a time
        _add_call(s, call, cwd)
    if not s.messages:
        return []
    s.row["title"] = (str(hist.get("task") or task).strip().splitlines() or [""])[0][:80] or None
    return [s.finish()]


def _env_details(api: list[dict]) -> list[tuple[float, str]]:
    """The environment_details blocks the extension adds to each of your turns, with their time."""
    out = []
    for m in api:
        if m.get("role") == "user" and isinstance(m.get("content"), list):
            out += [(parse_ts(m.get("ts")) or 0.0, b["text"]) for b in m["content"] if isinstance(b, dict)
                    and isinstance(b.get("text"), str) and b["text"].lstrip().startswith("<environment_details>")]
    return out


def _models(meta: dict, api: list[dict], env: list[tuple[float, str]], hist: dict) -> list[tuple]:
    """(time, model, provider) whenever the model is known to change: Cline's model_usage and per-message
    modelInfo, Roo's <model> in environment_details."""
    out = [(parse_ts(u.get("ts")) or 0.0, u["model_id"], u.get("model_provider_id"))
           for u in map(as_dict, meta.get("model_usage") or []) if isinstance(u.get("model_id"), str)]
    for m in api:
        info = as_dict(m.get("modelInfo"))
        if isinstance(info.get("modelId"), str):
            out.append((parse_ts(m.get("ts")) or 0.0, info["modelId"], info.get("providerId")))
    out += [(t, found.strip(), None) for t, text in env for found in MODEL_RX.findall(text)]
    if not out and isinstance(hist.get("modelId"), str):
        out.append((0.0, hist["modelId"], hist.get("apiProvider")))
    return sorted(out, key=lambda m: m[0])


def _tool_calls(api: list[dict]) -> list[dict]:
    """Tool calls in order: tool_use blocks matched to their tool_result, or, from models that call tools in XML,
    the "[tool for 'x'] Result:" text the extension sends back."""
    results = {b.get("tool_use_id"): (text_of(b.get("content")), bool(b.get("is_error")))
               for m in api if isinstance(m.get("content"), list)
               for b in m["content"] if isinstance(b, dict) and b.get("type") == "tool_result"}
    out, native = [], False
    for m in api:
        content = m.get("content")
        content = content if isinstance(content, list) else []
        t = parse_ts(m.get("ts"))
        if m.get("role") == "assistant":
            uses = [b for b in content if isinstance(b, dict) and b.get("type") == "tool_use"]
            native = bool(uses)
            for b in uses:
                inp, name = as_dict(b.get("input")), str(b.get("name") or "?")
                res = results.get(b.get("id"))
                cmd = inp.get("command") if name == "execute_command" and isinstance(inp.get("command"), str) else None
                target = next((inp[k] for k in TARGET_KEYS if inp.get(k)), None)
                out.append({"_t": t, "tool": name, "command": cmd, "target": None if cmd else target,
                            "status": _status(*res) if res else "unknown"})
        elif not native:
            for b in content:
                found = RESULT_RX.match(b.get("text") or "") if isinstance(b, dict) and b.get("type") == "text" else None
                if found:
                    name, arg = found.group(1), found.group(2)
                    cmd = arg if name == "execute_command" else None
                    out.append({"_t": t, "tool": name, "command": cmd, "target": None if cmd else arg,
                                "status": _status(b["text"], False)})
    return out


def _status(text: str, is_error: bool) -> str:
    found = RESULT_RX.match(text)
    body = text[found.end():].lstrip() if found else text.lstrip()
    if body.startswith(("The user denied this operation", '{"status":"denied"', "Skipping tool")):
        return "denied"
    if is_error or body.startswith(("The tool execution failed", '{"status":"error"')):
        return "failed"
    return "ok"


def _add_call(s: Session, call: dict, cwd):
    s.add_tool_call(tool=call["tool"], command=call["command"], target=json_target(call["target"]),
                    timestamp=iso(call["_t"]), status=call["status"], denial_kind=None, exit_code=None,
                    duration_s=None, cwd=cwd)

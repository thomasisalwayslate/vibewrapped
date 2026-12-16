"""GitHub Copilot Chat in VS Code (and VS Code Insiders): the chat sessions VS Code keeps per workspace.

    macOS    ~/Library/Application Support/Code/User
    Linux    ~/.config/Code/User
    Windows  %APPDATA%/Code/User

under workspaceStorage/<id>/chatSessions/<session>.jsonl, with the folder in workspaceStorage/<id>/workspace.json,
and globalStorage/emptyWindowChatSessions/ for chats in a window with no folder. A .jsonl file (VS Code 1.109+)
is a mutation log: {kind: 0, v: session} then set (1), push (2) and delete (3) entries along a key path `k`;
replaying it gives the session. Older builds wrote the whole session as <session>.json. A session holds
`requests`, each with message.text, timestamp, modelId, response parts (markdown {value}, toolInvocationSerialized)
and token counts. Format: github.com/microsoft/vscode src/vs/workbench/contrib/chat/common/model/
(objectMutationLog.ts, chatSessionOperationLog.ts, chatModel.ts).
"""

from __future__ import annotations

import json
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlparse

from ..core import LIMIT_TEXT_RX, WINDOWS, Session, as_dict, iso, json_target, limit_window, parse_ts, slashed
from . import Ctx

NAME = "copilot-chat"
LABEL = "Copilot Chat"
APPS = ("Code", "Code - Insiders")
CANCELLED, FAILED = 2, 3  # ResponseModelState
DENIED, SKIPPED = 0, 5  # ToolConfirmKind


def _user_dirs(ctx: Ctx) -> list[Path]:
    home = ctx.home_path
    bases = (home / "Library" / "Application Support", home / ".config", home / "AppData" / "Roaming")
    return [d for d in dict.fromkeys(ctx.path(NAME, b / app / "User") for app in APPS for b in bases) if d.is_dir()]


def locations(ctx: Ctx) -> list[Path]:
    return [p for d in _user_dirs(ctx) for p in (d / "workspaceStorage", d / "globalStorage" / "emptyWindowChatSessions")
            if p.is_dir()]


def _fs_path(uri) -> str | None:
    """A local path from a file URI string or a serialized URI ({scheme, path})."""
    if isinstance(uri, dict):
        uri = f"file://{uri.get('path')}" if uri.get("scheme") == "file" and uri.get("path") else None
    if not isinstance(uri, str) or not uri.startswith("file:"):
        return None
    path = unquote(urlparse(uri).path)
    return str(PureWindowsPath(slashed(path))) if WINDOWS else path  # /C:/x -> C:\x


def jobs(ctx: Ctx) -> list:
    out = []
    for user in _user_dirs(ctx):
        client = "vscode-insiders" if "Insiders" in user.parent.name else "vscode"
        dirs: list[tuple[Path, str | None]] = [(user / "globalStorage" / "emptyWindowChatSessions", None)]
        for d in sorted((user / "workspaceStorage").glob("*/chatSessions")):
            try:
                folder = as_dict(json.loads((d.parent / "workspace.json").read_text(encoding="utf-8"))).get("folder")
            except (OSError, ValueError):
                folder = None
            dirs.append((d, _fs_path(folder)))
        for d, cwd in dirs:
            files = sorted(d.glob("*.json*")) if d.is_dir() else []
            logs = {f.stem for f in files if f.suffix == ".jsonl"}
            for f in files:  # VS Code reads <session>.jsonl first and falls back to <session>.json
                if f.suffix == ".jsonl" or (f.suffix == ".json" and f.stem not in logs):
                    out.append((ctx, str(f), cwd, client))
    return out


def _replay(lines: list[str]) -> dict:
    """The session a mutation log describes (objectMutationLog.ts `read`)."""
    state: dict = {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        kind, keys = e.get("kind"), e.get("k") or []
        if kind == 0 or (kind == 1 and not keys):
            state = as_dict(e.get("v"))
            continue
        *parents, last = keys
        try:
            obj = state
            for k in parents:
                obj = obj[k]
            if kind == 1:
                obj[last] = e.get("v")
            elif kind == 3:
                obj[last] = None
            elif kind == 2:  # append `v`, after cutting the array to length `i` when given
                arr = obj[last] if isinstance(obj, list) else obj.get(last)
                arr = arr if isinstance(arr, list) else []
                if isinstance(e.get("i"), int):
                    del arr[e["i"]:]
                arr.extend(e.get("v") or [])
                obj[last] = arr
        except (LookupError, TypeError, AttributeError):
            continue
    return state


def _read(path: str) -> dict:
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    if path.endswith(".jsonl"):
        return _replay(raw.splitlines())
    return as_dict(json.loads(raw)) if raw.strip() else {}  # not JSON: the build notes the file as unread


def _text(parts) -> str:
    """The reply's words: markdown parts are {value} (a plain string in old files); the rest is UI."""
    if isinstance(parts, str):
        return parts
    out = []
    for p in parts if isinstance(parts, list) else []:
        if isinstance(p, str):
            out.append(p)
        elif isinstance(p, dict) and "kind" not in p and isinstance(p.get("value"), str):
            out.append(p["value"])
    return "".join(out)


def parse(job) -> list[dict]:
    ctx, path, cwd, client = job
    d = _read(path)
    requests = [r for r in d.get("requests") or [] if isinstance(r, dict)]
    if not requests:
        return []
    s = Session(str(d.get("sessionId") or Path(path).stem), NAME, path, ctx.projects())
    s.row.update(cwd=_fs_path(d.get("workingDirectory")) or cwd, client=client,
                 title=d.get("customTitle") or d.get("computedTitle") or None)
    s.tick(d.get("creationDate"))
    for r in requests:
        ts = r.get("timestamp")
        s.tick(ts)
        msg = r.get("message")
        text = msg if isinstance(msg, str) else as_dict(msg).get("text")
        system = r.get("isSystemInitiated") or r.get("requestSource")
        s.add_message("user", "agent" if system else "human", ts, text, source_id=r.get("requestId"))
        result = as_dict(r.get("result"))
        meta = as_dict(result.get("metadata"))
        # modelId is what was picked (often copilot/auto); the extension records the model that answered
        model = meta.get("resolvedModel") or str(r.get("modelId") or "").removeprefix("copilot/") or None
        s.add_model(model, "github")
        elapsed = r.get("elapsedMs") or as_dict(result.get("timings")).get("totalElapsed")
        start = parse_ts(ts)
        done = start + elapsed / 1000 if start and isinstance(elapsed, (int, float)) else ts
        s.tick(done)
        calls = {str(c.get("id")): c for rnd in meta.get("toolCallRounds") or []
                 for c in as_dict(rnd).get("toolCalls") or [] if isinstance(c, dict)}
        _usage(s, r, meta, model, done)
        s.add_message("assistant", "model", done, _text(r.get("response")), model=model, source_id=r.get("responseId"))
        for p in r.get("response") or []:
            if isinstance(p, dict) and p.get("kind") == "toolInvocationSerialized":
                _tool(s, p, calls.get(str(p.get("toolCallId"))), ts)
        state = as_dict(r.get("modelState")).get("value")
        if state == CANCELLED or r.get("isCanceled"):
            s.add_interrupt(done)
        err = as_dict(result.get("errorDetails"))
        if err.get("message") or state == FAILED:
            m = str(err.get("message") or "request failed")
            if LIMIT_TEXT_RX.search(f"{m} {err.get('code') or ''}".replace("_", " ")):  # code: rate_limited, ...
                s.add_limit(done, "hit", window=limit_window(m), message=m)
            else:
                s.add_limit(done, "api_error", window=err.get("code"), message=m)
    if not s.messages:
        return []
    return [s.finish()]


def _usage(s: Session, r: dict, meta: dict, model, ts):
    totals = [as_dict(t) for t in r.get("modelTotals") or []]
    if totals:  # whole-turn totals per model, when the provider reports them
        for t in totals:
            cached = int(t.get("cachedTokens") or 0)
            s.add_usage(ts, model=t.get("model") or model, provider="github",
                        input=max(int(t.get("inputTokens") or 0) - cached, 0), output=int(t.get("outputTokens") or 0),
                        cache_read=cached)
    else:  # promptTokens is the last model call's prompt; older builds keep the counts in result.metadata
        s.add_usage(ts, model=model, provider="github", input=int(r.get("promptTokens") or meta.get("promptTokens") or 0),
                    output=int(r.get("completionTokens") or meta.get("outputTokens") or 0))


def _tool(s: Session, p: dict, call: dict | None, ts):
    data = as_dict(p.get("toolSpecificData"))
    try:
        args = as_dict(json.loads(as_dict(call).get("arguments") or "{}"))
    except (TypeError, ValueError):
        args = {}
    args = args or as_dict(data.get("rawInput"))
    cmd = None
    if data.get("kind") == "terminal":
        line = as_dict(data.get("commandLine"))
        cmd = line.get("userEdited") or line.get("toolEdited") or line.get("original") or data.get("command")
    target = (args.get("filePath") or args.get("path") or args.get("url") or args.get("query")
              or args.get("pattern") or args.get("includePattern"))
    confirmed = p.get("isConfirmed")  # a ConfirmedReason {type}, or a boolean before VS Code 1.104
    kind = as_dict(confirmed).get("type")
    exit_code = as_dict(data.get("terminalCommandState")).get("exitCode")
    denial = "skipped" if kind == SKIPPED else "denied" if confirmed is False or kind == DENIED else None
    if denial:
        status = "denied"
    elif p.get("resultError") or exit_code not in (None, 0):
        status = "failed"
    else:
        status = "ok" if p.get("isComplete") else "unknown"
    t0, t1 = parse_ts(p.get("startedAt")), parse_ts(p.get("completedAt"))
    s.add_tool_call(tool=str(p.get("toolId") or as_dict(call).get("name") or "?"), command=cmd,
                    target=json_target(target), timestamp=iso(t0 or parse_ts(ts)), status=status,
                    denial_kind=denial, exit_code=exit_code,
                    duration_s=round(t1 - t0, 3) if t0 and t1 else None, cwd=_fs_path(data.get("cwd")))

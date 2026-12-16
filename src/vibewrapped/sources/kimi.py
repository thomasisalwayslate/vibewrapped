"""Kimi Code: ~/.kimi-code/sessions/<workspace>/<session>/ (KIMI_CODE_HOME moves it), and the legacy Python
kimi-cli: ~/.kimi/sessions/<md5(work dir)>/<session>/ (KIMI_SHARE_DIR moves it).

Kimi Code keeps state.json (title, cwd, custom) and agents/<agent>/wire.jsonl per session, with work dirs in
session_index.jsonl. Wire lines are {type, ..., time}: context.append_message {message: {role, content,
toolCalls, toolCallId, origin, usage}}, context.append_loop_event {event: content.part, tool.call,
tool.result or step.end (usage, model)}, llm.request {provider, model}, permission.record_approval_result,
context.apply_compaction and turn.ended. Schema: github.com/MoonshotAI/kimi-code
(packages/agent-core-v2/docs/wire-manifest.d.ts, docs/en/configuration/data-locations.md).

kimi-cli wire lines are {timestamp, message: {type, payload}}: TurnBegin, SteerInput, ContentPart, ToolCall,
ToolResult, ApprovalRequest, ApprovalResponse, StatusUpdate (token_usage) and CompactionBegin. Subagents
have their own subagents/<agent>/wire.jsonl, titles are in state.json or metadata.json, work dirs in kimi.json.
Schema: github.com/MoonshotAI/kimi-cli (src/kimi_cli/wire/types.py, docs/en/configuration/data-locations.md).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..core import Session, as_dict, iso, json_target, parse_ts, text_of
from . import Ctx

NAME = "kimi"
LABEL = "Kimi Code"


def _code_root(ctx: Ctx) -> Path:
    home = os.environ.get("KIMI_CODE_HOME")
    return ctx.path(NAME, Path(home).expanduser() if home else ctx.home_path / ".kimi-code")


def _cli_root(ctx: Ctx) -> Path:
    home = os.environ.get("KIMI_SHARE_DIR")
    return Path(home).expanduser() if home else ctx.home_path / ".kimi"


def locations(ctx: Ctx) -> list[Path]:
    return [p for p in (_code_root(ctx) / "sessions", _cli_root(ctx) / "sessions") if p.is_dir()]


def _lines(path: Path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError:
        return
    for line in lines:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if isinstance(d, dict):
            yield d


def _json(path: Path) -> dict:
    try:
        return as_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


def jobs(ctx: Ctx) -> list:
    code, cli = _code_root(ctx), _cli_root(ctx)
    work = {d.get("sessionId"): d.get("workDir") for d in _lines(code / "session_index.jsonl")}
    out = [(ctx, "code", str(d), work.get(d.name)) for d in sorted(code.glob("sessions/*/*")) if (d / "agents").is_dir()]
    buckets = {}
    for wd in _json(cli / "kimi.json").get("work_dirs") or []:
        wd = as_dict(wd)
        if isinstance(wd.get("path"), str):
            md5 = hashlib.md5(wd["path"].encode()).hexdigest()
            buckets[md5 if wd.get("kaos", "local") == "local" else f"{wd['kaos']}_{md5}"] = wd["path"]
    # Sessions without a wire.jsonl (the oldest flat <session>.jsonl files) have no times, so they are left out.
    out += [(ctx, "cli", str(d), buckets.get(d.parent.name))
            for d in sorted(cli.glob("sessions/*/*")) if (d / "wire.jsonl").is_file()]
    return out


def parse(job) -> list[dict]:
    ctx, layout, folder, cwd = job
    d = Path(folder)
    if layout == "cli":
        state = {**_json(d / "metadata.json"), **_json(d / "state.json")}
        wires = [("main", d / "wire.jsonl"), *((w.parent.name, w) for w in sorted(d.glob("subagents/*/wire.jsonl")))]
        return _sessions(ctx, d.name, wires, cwd, state.get("custom_title") or state.get("title"), "kimi-cli", _read_cli)
    state = _json(d / "state.json")
    custom = as_dict(state.get("custom"))
    if custom.get("imported_from"):  # a Claude Code or Codex session copied in, already read from that tool
        return []
    src = custom.get("kimi_cli_source_path")
    if custom.get("imported_from_kimi_cli") and isinstance(src, str) and Path(src).exists():
        return []  # a copy of a kimi-cli session that is still read where kimi-cli wrote it
    wires = [(w.parent.name, w) for w in sorted(d.glob("agents/*/wire.jsonl"))]
    return _sessions(ctx, str(state.get("id") or d.name), wires, state.get("cwd") or cwd, state.get("title"),
                     "kimi-code", _read_code)


def _sessions(ctx: Ctx, sid: str, wires, cwd, title, client: str, read) -> list[dict]:
    out = []
    for agent, wire in wires:
        main = agent == "main"
        s = Session(sid if main else f"{sid}:{agent}", NAME, str(wire), ctx.projects())
        s.row.update(cwd=cwd or None, title=(title or None) if main else None, client=client,
                     kind="main" if main else "subagent", parent_id=None if main else sid)
        pending: dict[str, dict] = {}
        read(s, wire, pending, "human" if main else "agent")
        for call in pending.values():  # calls that never got a result (the session ended)
            call.pop("_t")
            call.update(status="unknown", denial_kind=None, exit_code=None, duration_s=None)
            s.add_tool_call(**call)
        if s.messages:
            out.append(s.finish())
    return out


def _read_code(s: Session, wire: Path, pending: dict, author: str):
    model, provider = None, "moonshot"
    denied: set[str] = set()
    for r in _lines(wire):
        typ, ts = r.get("type"), r.get("time")
        s.tick(ts)
        if typ in ("config.update", "profile.bind", "environment.set_binding"):
            s.row["cwd"] = s.row["cwd"] or r.get("cwd") or as_dict(r.get("environmentDisclosure")).get("cwd") or None
        elif typ == "llm.request" and r.get("kind") in (None, "loop"):
            model, provider = r.get("model") or model, r.get("provider") or provider
        elif typ == "context.append_message":
            m = as_dict(r.get("message"))
            origin = m.get("origin")
            origin = as_dict(origin).get("kind") if isinstance(origin, dict) else origin
            if m.get("role") == "user" and origin in (None, "user"):  # not injections, task notices or cron runs
                s.add_message("user", author, ts, text_of(m.get("content")), source_id=m.get("id"))
            elif m.get("role") == "assistant":  # older sessions, and history copied into a fork
                s.add_model(model, provider)
                s.add_message("assistant", "model", ts, text_of(m.get("content")), model=model, source_id=m.get("id"))
                if m.get("usage"):
                    _usage(s, ts, model, provider, m["usage"], m.get("id"))
                for c in m.get("toolCalls") or []:
                    c = as_dict(c)
                    pending[str(c.get("id"))] = _call(s, c.get("name"), c.get("arguments"), ts)
            elif m.get("role") == "tool":
                cid = str(m.get("toolCallId"))
                _done(s, pending.pop(cid, None), m.get("isError"), cid in denied, ts)
        elif typ == "context.append_loop_event":
            e = as_dict(r.get("event"))
            part = as_dict(e.get("part"))
            if e.get("type") == "content.part" and part.get("type") == "text":
                s.add_model(model, provider)
                s.add_message("assistant", "model", ts, part.get("text"), model=model, source_id=e.get("uuid"))
            elif e.get("type") == "tool.call":
                pending[str(e.get("toolCallId"))] = _call(s, e.get("name"), e.get("args", e.get("argsRaw")), ts)
            elif e.get("type") == "tool.result":
                cid = str(e.get("toolCallId"))
                _done(s, pending.pop(cid, None), as_dict(e.get("result")).get("isError"), cid in denied, ts)
            elif e.get("type") == "step.end" and e.get("usage"):
                # usage.record repeats these per turn, so only the steps are counted.
                _usage(s, ts, e.get("model") or model, e.get("provider") or provider, e["usage"], e.get("uuid"))
        elif typ == "permission.record_approval_result":
            if as_dict(r.get("result")).get("decision") in ("rejected", "cancelled"):
                denied.add(str(r.get("toolCallId")))
        elif typ == "context.apply_compaction":
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1
        elif typ == "turn.ended" and r.get("reason") == "cancelled":
            s.add_interrupt(ts)


def _read_cli(s: Session, wire: Path, pending: dict, author: str):
    requests: dict[str, str] = {}
    denied: set[str] = set()
    for r in _lines(wire):
        ts, msg = r.get("timestamp"), as_dict(r.get("message"))
        typ, p = msg.get("type"), as_dict(msg.get("payload"))
        s.tick(ts)
        if typ in ("TurnBegin", "SteerInput"):
            s.add_message("user", author, ts, text_of(p.get("user_input")), kind="queued" if typ == "SteerInput" else None)
        elif typ == "ContentPart" and p.get("type") == "text":
            s.add_model(None, "moonshot")  # kimi-cli does not log the model
            s.add_message("assistant", "model", ts, p.get("text"))
        elif typ == "ToolCall":
            fn = as_dict(p.get("function"))
            pending[str(p.get("id"))] = _call(s, fn.get("name"), fn.get("arguments"), ts)
        elif typ == "ApprovalRequest":
            requests[str(p.get("id"))] = str(p.get("tool_call_id"))
        elif typ == "ApprovalResponse" and p.get("response") == "reject":
            denied.add(requests.get(str(p.get("request_id")), ""))
        elif typ == "ToolResult":
            cid = str(p.get("tool_call_id"))
            _done(s, pending.pop(cid, None), as_dict(p.get("return_value")).get("is_error"), cid in denied, ts)
        elif typ == "StatusUpdate" and p.get("token_usage"):
            _usage(s, ts, None, "moonshot", p["token_usage"], p.get("message_id"))
        elif typ == "CompactionBegin":
            s.row["compacted"] = 1
            s.row["n_compactions"] += 1


def _usage(s: Session, ts, model, provider, usage, key):
    # Kimi Code writes inputOther, kimi-cli input_other: the same fields, and input already leaves out the cache.
    u = {k.replace("_", "").lower(): v for k, v in as_dict(usage).items()}
    s.add_usage(ts, model=model, provider=provider, input=int(u.get("inputother") or 0), output=int(u.get("output") or 0),
                cache_read=int(u.get("inputcacheread") or 0), cache_write=int(u.get("inputcachecreation") or 0), key=key)


def _call(s: Session, name, args, ts) -> dict:
    if isinstance(args, str):  # arguments are often logged as the model's raw JSON text
        try:
            args = json.loads(args)
        except ValueError:
            args = {}
    args = as_dict(args)
    cmd = args.get("command") if isinstance(args.get("command"), str) else None
    target = args.get("path") or args.get("file_path") or args.get("url") or args.get("pattern") or args.get("query")
    return {"tool": str(name or "?"), "command": cmd, "target": json_target(target), "timestamp": iso(parse_ts(ts)),
            "_t": parse_ts(ts), "cwd": args.get("cwd"), "after_seq": len(s.messages) - 1 if s.messages else None}


def _done(s: Session, call: dict | None, failed, denied: bool, ts):
    if call is None:
        return
    t0, t1 = call.pop("_t"), parse_ts(ts)
    status = "denied" if denied else "failed" if failed else "ok"
    call.update(status=status, denial_kind="rejected" if denied else None, exit_code=None,
                duration_s=round(t1 - t0, 3) if t0 and t1 and t1 >= t0 else None)
    s.add_tool_call(**call)

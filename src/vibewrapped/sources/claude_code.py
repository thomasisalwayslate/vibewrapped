"""Claude Code: ~/.claude/projects/**/<session>.jsonl (+ subagents/), and ~/.claude/history.jsonl
for older prompts whose transcript is gone."""

from __future__ import annotations

import json
import re
from pathlib import Path

from ..core import (
    AMBIENT_RX,
    PASTED_RX,
    Session,
    as_dict,
    iso,
    json_target,
    limit_window,
    one_line,
    parse_ts,
    text_of,
)
from . import Ctx

NAME = "claude-code"
LABEL = "Claude Code"
WHERE = "~/.claude/projects"  # where it looks, for `vibewrapped doctor`

SLASH_RX = re.compile(r"<command-name>(.*?)</command-name>(?:.*?<command-args>(.*?)</command-args>)?", re.S)
AGENT_PREFIXES = (
    "<task-notification>", "<system-reminder>", "Another Claude session sent", "<cross-session-message",
    "Background (from the session that started", "<artifact-content-authored-by-others",
)
SKIP_PREFIXES = ("<local-command-stdout>", "<local-command-caveat>", "<local-command-stderr>", "Caveat: The messages below")
INTERRUPT_PREFIX = "[Request interrupted by user"
REJECT_RX = re.compile(r"the user said:\s*(.+)", re.S | re.I)
LIMIT_ERRORS = {"rate_limit"}


def _root(ctx: Ctx) -> Path:
    return ctx.path(NAME, ctx.home_path / ".claude")


def locations(ctx: Ctx) -> list[Path]:
    root = _root(ctx)
    return [p for p in (root / "projects", root / "history.jsonl") if p.exists()]


def jobs(ctx: Ctx) -> list:
    root = _root(ctx) / "projects"
    files = sorted(str(p) for p in root.rglob("*.jsonl")) if root.exists() else []
    return [(ctx, f) for f in files]


def parse(job) -> list[dict]:
    ctx, path = job
    return [parse_file(ctx, path)]


def finalize(ctx: Ctx, seen: set[str]) -> list[dict]:
    """Runs after all transcripts: sessions only known from history.jsonl."""
    if not (_root(ctx) / "history.jsonl").exists():
        return []
    return parse_history(ctx, seen)


def _tool_target(name: str, inp) -> tuple[str | None, str | None]:
    if not isinstance(inp, dict):
        return None, None
    cmd = inp.get("command") if isinstance(inp.get("command"), str) else None
    target = (inp.get("file_path") or inp.get("path") or inp.get("notebook_path") or inp.get("url")
              or inp.get("pattern") or inp.get("query") or inp.get("skill") or inp.get("description")
              or inp.get("prompt"))
    return cmd, json_target(target)


def parse_file(ctx: Ctx, path_str: str) -> dict:
    path = Path(path_str)
    s = Session(path.stem, NAME, path_str, ctx.projects())
    s.row["provider"] = "anthropic"
    if path.parent.name == "subagents":
        s.row["kind"] = "subagent"
        s.row["parent_id"] = path.parent.parent.name
    pending: dict[str | None, dict] = {}
    titles: list[str] = []
    recent: dict[str, float] = {}  # what you typed and when, so a message logged twice is kept once
    with open(path, "rb") as fh:
        for raw in fh:
            try:
                d = json.loads(raw)
            except ValueError:
                s.stats["bad_lines"] += 1
                continue
            if not isinstance(d, dict):
                continue
            t, ts = d.get("type"), d.get("timestamp")
            if t == "custom-title" and d.get("customTitle"):
                titles.append(d["customTitle"])
                continue
            if t == "attachment":
                _queued(s, d, ts, recent)
                continue
            if t not in ("user", "assistant", "system"):
                continue
            s.tick(ts)
            if d.get("cwd") and not s.row["cwd"]:
                s.row["cwd"] = d["cwd"]
            if d.get("entrypoint") and not s.row["client"]:
                s.row["client"] = d["entrypoint"]
            if t == "system":
                st = d.get("subtype")
                if st == "compact_boundary":
                    s.row["compacted"] = 1
                    s.row["n_compactions"] += 1
                elif st == "api_error":
                    err = d.get("error")
                    if isinstance(err, dict):
                        err = err.get("formatted") or err.get("message") or json.dumps(err)[:200]
                    s.add_limit(ts, "api_error", message=one_line(str(err or d.get("content") or "api error")))
                continue
            msg = d.get("message") or {}
            content = msg.get("content")
            if t == "assistant":
                model = msg.get("model")
                if model == "<synthetic>" or d.get("isApiErrorMessage"):
                    err = d.get("error") or "api_error"
                    text = text_of(content)
                    if err in LIMIT_ERRORS:
                        s.add_limit(ts, "hit", window=limit_window(text), message=text)
                    else:
                        s.add_limit(ts, "api_error", window=str(err), message=text)
                    continue
                s.add_model(model, "anthropic")
                u = msg.get("usage") or {}
                if u:  # one API response is logged as several lines; count it once
                    s.add_usage(ts, model=model, provider="anthropic", input=u.get("input_tokens") or 0,
                                output=u.get("output_tokens") or 0, cache_read=u.get("cache_read_input_tokens") or 0,
                                cache_write=u.get("cache_creation_input_tokens") or 0,
                                key=msg.get("id") or d.get("requestId") or d.get("uuid"))
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not isinstance(b, dict):
                        continue
                    bt = b.get("type")
                    if bt == "text":
                        s.add_message("assistant", "model", ts, b.get("text"), model=model, source_id=d.get("uuid"))
                    elif bt == "tool_use":
                        name = b.get("name") or "?"
                        cmd, target = _tool_target(name, b.get("input"))
                        pending[b.get("id")] = {"tool": name, "command": cmd, "target": target,
                                                "timestamp": iso(parse_ts(ts)), "_t": parse_ts(ts), "cwd": d.get("cwd"),
                                                "after_seq": len(s.messages) - 1 if s.messages else None}
                continue
            # user line: tool results, or something a person / another agent wrote
            if isinstance(content, list) and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        _tool_result(s, pending, d, b, ts)
                _card_answers(s, d, ts)
                continue
            text = text_of(content)
            if not text.strip() or d.get("isMeta"):
                continue
            if d.get("isCompactSummary") or text.startswith("This session is being continued from a previous conversation"):
                s.add_message("summary", "agent", ts, text, source_id=d.get("uuid"),
                              author_from="source" if d.get("isCompactSummary") else "inferred")
                continue
            if text.startswith(INTERRUPT_PREFIX):
                s.add_interrupt(ts)
                continue
            if text.startswith(SKIP_PREFIXES):
                continue
            m = SLASH_RX.search(text) if text.startswith("<command-") else None
            if m:
                s.add_message("user", "human", ts, f"{m.group(1).strip()} {(m.group(2) or '').strip()}".strip(),
                              kind="command", source_id=d.get("uuid"))
                continue
            origin = as_dict(d.get("origin")).get("kind")
            said = (origin in ("task-notification", "peer")  # the log itself says an agent or the app wrote it
                    or d.get("turnOrigin") in ("host_synthetic", "sdk", "peer", "task_notification")
                    or s.row["kind"] == "subagent")
            agent = said or text.startswith(AGENT_PREFIXES)  # or its first words give it away
            if not agent and _seen(recent, text, ts):
                continue
            s.add_message("user", "agent" if agent else "human", ts, text, source_id=d.get("uuid"),
                          author_from="source" if said or not agent else "inferred")
    for call in pending.values():  # tool calls that never got a result (session ended)
        call.pop("_t", None)
        call.update(status="unknown", denial_kind=None, exit_code=None, duration_s=None)
        s.add_tool_call(**call)
    if titles:
        s.row["title"] = titles[-1]
    return s.finish()


def _seen(recent: dict[str, float], text: str, ts) -> bool:
    """True when the same words were already stored within ten minutes: a message typed while the AI was working
    is sometimes logged again as a normal turn."""
    key, now = text.strip()[:300], parse_ts(ts) or 0.0
    last = recent.get(key)
    recent[key] = now
    return last is not None and abs(now - last) <= 600


def _queued(s: Session, d: dict, ts, recent: dict[str, float]):
    """A message you typed while the AI was still working. Claude Code logs these as attachments, not as turns;
    notifications from background tasks and other agents arrive the same way and are left out."""
    a = as_dict(d.get("attachment"))
    if a.get("type") != "queued_command" or a.get("commandMode") != "prompt" or a.get("isMeta"):
        return
    origin = as_dict(a.get("origin")).get("kind")
    if s.row["kind"] == "subagent" or origin not in (None, "human"):
        return
    text = AMBIENT_RX.sub("", text_of(a.get("prompt"))).strip()
    if not text or text.startswith((*AGENT_PREFIXES, *SKIP_PREFIXES, INTERRUPT_PREFIX, "<command-")):
        return
    if origin is None and text.startswith("<") and not PASTED_RX.match(text):
        return  # an app event with no sender named, never typed words
    ts = a.get("timestamp") or ts
    s.tick(ts)
    if not _seen(recent, text, ts):  # with no sender named, "you" is what the rules above concluded
        s.add_message("user", "human", ts, text, kind="queued", source_id=d.get("uuid"),
                      author_from="source" if origin == "human" else "inferred")


def _card_answers(s: Session, d: dict, ts):
    """What you chose on a question card. The choice is yours even when the words on the button are the AI's, so
    it is kept as your answer, apart from what you typed."""
    res = as_dict(d.get("toolUseResult"))
    answers = res.get("answers")
    if not isinstance(answers, dict) or not answers or s.row["kind"] == "subagent":
        return
    lines = []
    for q, a in answers.items():
        a = ", ".join(str(x) for x in a) if isinstance(a, list) else str(a or "").strip()
        if a:
            lines.append(f"Q: {str(q).strip()}\nA: {a}")
    if lines:
        s.add_message("user", "human", ts, "\n\n".join(lines), kind="answer", source_id=d.get("uuid"))


def _tool_result(s: Session, pending: dict, d: dict, b: dict, ts):
    call = pending.pop(b.get("tool_use_id"), None)
    if call is None:
        return
    rtext = text_of(b.get("content"))
    denial = d.get("toolDenialKind")
    if not denial and rtext.startswith("The user doesn't want to proceed with this tool use"):
        denial = "user-rejected"
    exit_code = None
    m = re.match(r"Exit code (\d+)", rtext)
    if m:
        exit_code = int(m.group(1))
    if denial == "interrupted" or rtext.startswith(INTERRUPT_PREFIX):
        status = "interrupted"
    elif denial:
        status = "denied"
    elif b.get("is_error"):
        status = "failed"
    else:
        status = "ok"
        if call["command"] is not None:
            exit_code = 0
    t0, t1 = call.pop("_t"), parse_ts(ts)
    call.update(status=status, denial_kind=denial if status == "denied" else None, exit_code=exit_code,
                duration_s=round(t1 - t0, 3) if t0 and t1 and t1 >= t0 else None)
    s.add_tool_call(**call)
    if denial in ("user-rejected", "cancelled"):
        rm = REJECT_RX.search(rtext)
        s.add_interrupt(ts, kind="tool_rejected", trigger=denial, text=rm.group(1).strip() if rm else None)


def parse_history(ctx: Ctx, seen: set[str]) -> list[dict]:
    """Prompts from history.jsonl whose session transcript no longer exists (Claude Code prunes old ones)."""
    path = _root(ctx) / "history.jsonl"
    by_session: dict[str, Session] = {}
    projects = ctx.projects()
    with open(path, "rb") as fh:
        for raw in fh:
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            sid = d.get("sessionId") if isinstance(d, dict) else None
            if not sid or sid in seen:
                continue
            s = by_session.get(sid)
            if s is None:
                s = by_session[sid] = Session(sid, NAME, str(path), projects)
                s.row.update(cwd=d.get("project"), client="history-only", provider="anthropic")
            s.tick(d.get("timestamp"))
            text = d.get("display") or ""
            if not text.startswith(SKIP_PREFIXES):
                s.add_message("user", "human", d.get("timestamp"), text)
    return [s.finish() for s in by_session.values()]


def retention_note(ctx: Ctx) -> str | None:
    """Claude Code deletes transcripts after cleanupPeriodDays (30 by default); say so when that limits history."""
    root = ctx.home_path / ".claude"
    if not (root / "projects").exists():
        return None
    try:
        days = json.loads((root / "settings.json").read_text(encoding="utf-8")).get("cleanupPeriodDays")
    except (OSError, ValueError, AttributeError):
        days = None
    days = days if isinstance(days, int) else 30
    if days >= 365:
        return None
    return (f"Claude Code deletes transcripts after {days} days, so only that much history is visible. "
            'Add "cleanupPeriodDays": 3650 to ~/.claude/settings.json to keep more.')

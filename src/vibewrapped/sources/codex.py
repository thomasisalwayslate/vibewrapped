"""Codex (CLI, IDE and desktop app): ~/.codex/sessions and ~/.codex/archived_sessions rollouts
(.jsonl, or .jsonl.zst), plus thread titles from ~/.codex/state_*.sqlite."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

from ..core import LIMIT_TEXT_RX, Session, as_dict, clip, iso, limit_window, parse_ts, text_of, unread
from . import Ctx

NAME = "codex"
LABEL = "Codex"
WHERE = "~/.codex/sessions"  # where it looks, for `vibewrapped doctor`
UUID_RX = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")


def _root(ctx: Ctx) -> Path:
    return ctx.path(NAME, ctx.home_path / ".codex")


def locations(ctx: Ctx) -> list[Path]:
    r = _root(ctx)
    return [p for p in (r / "sessions", r / "archived_sessions") if p.exists()]


def _state_db(root: Path) -> Path | None:
    dbs = sorted(root.glob("state_*.sqlite"), key=lambda p: int(re.sub(r"\D", "", p.stem) or 0))
    return dbs[-1] if dbs else None


def _threads(root: Path) -> dict[str, dict]:
    db = _state_db(root)
    if not db:
        return {}
    out: dict[str, dict] = {}
    try:
        with contextlib.closing(sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)) as con:
            con.row_factory = sqlite3.Row
            cols = {r[1] for r in con.execute("PRAGMA table_info(threads)")}
            want = [c for c in ("id", "title", "name", "cwd", "model", "model_provider", "source", "thread_source",
                                "originator", "rollout_path") if c in cols]
            for r in con.execute(f"SELECT {', '.join(want)} FROM threads"):
                out[r["id"]] = dict(r)
            if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'thread_spawn_edges'").fetchone():
                for parent, child in con.execute("SELECT parent_thread_id, child_thread_id FROM thread_spawn_edges"):
                    if child in out:
                        out[child]["parent_id"] = parent
    except sqlite3.Error:
        return {}
    return out


def jobs(ctx: Ctx) -> list:
    root = _root(ctx)
    threads = _threads(root)
    by_path = {os.path.realpath(t["rollout_path"]): t for t in threads.values() if t.get("rollout_path")}
    files = sorted(str(p) for d in locations(ctx) for p in d.rglob("rollout-*.jsonl*"))
    pages: dict[str, list[str]] = {}
    for f in files:  # rollout-<time>-<thread>[_<page>].jsonl[.zst]: long threads span several files
        m = UUID_RX.search(Path(f).name)
        pages.setdefault(m.group(1) if m else f, []).append(f)
    out = []
    for tid, fs in pages.items():
        fs.sort(key=lambda f: Path(f).name)
        th = threads.get(tid) or next((by_path[k] for f in fs for k in
                                       (os.path.realpath(f), os.path.realpath(f.removesuffix(".zst"))) if k in by_path), None)
        out.append((ctx, fs, th))
    return out


def _read(path: str) -> bytes:
    raw = Path(path).read_bytes()
    if not path.endswith(".zst"):
        return raw
    try:
        from compression import zstd  # type: ignore[import-not-found]  # Python 3.14+

        return zstd.decompress(raw)
    except ImportError:
        pass
    try:
        import zstandard  # type: ignore[import-not-found]

        return zstandard.ZstdDecompressor().decompressobj().decompress(raw)
    except ImportError:
        return subprocess.run(["zstd", "-dcq", path], capture_output=True, check=True).stdout


def _kind(thread: dict | None, meta: dict) -> str:
    th = thread or {}
    src = th.get("thread_source") or meta.get("thread_source")
    originator = th.get("originator") or meta.get("originator")
    source = str(th.get("source") or meta.get("source") or "")
    if src == "guardian_review" or "guardian" in source:
        return "review"
    if src in ("subagent", "agent_created_thread", "agent_forked_thread") or source.startswith('{"subagent"'):
        return "subagent"
    if originator in ("Claude Code", "codex_exec") or source == "exec":
        return "delegated"
    return "main"


def _window(minutes) -> str:
    return {300: "5h", 10080: "weekly", 1440: "daily", 43200: "monthly"}.get(minutes, f"{minutes}m" if minutes else "other")


TOKEN_KEYS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens")


class _State:
    def __init__(self):
        self.prev_total = 0
        self.prev: dict[str, int] = {}
        self.last_pct: dict[str, float] = {}
        self.reached = False
        self.late_compactions = 0
        self.item_compactions = 0


def parse(job) -> list[dict]:
    ctx, paths, thread = job
    s: Session | None = None
    meta: dict = {}
    st = _State()
    lost: list[dict] = []  # pages that are there and could not be read
    for path in paths:
        try:
            data = _read(path)
        except (OSError, subprocess.CalledProcessError) as e:
            lost.append(unread(path, f"{type(e).__name__}: {e}"))
            continue
        s, meta = _page(ctx, data, path, s, meta, st)
    if s is None:
        return lost
    th = thread or {}
    # A forked or review thread opens with its parent's compacted history: that is not a compaction.
    s.row["n_compactions"] = max(st.late_compactions, st.item_compactions)
    s.row["compacted"] = int(s.row["n_compactions"] > 0)
    s.row["source_path"] = paths[-1]
    s.row["kind"] = _kind(thread, meta)
    if s.row["kind"] != "main":
        for m in s.messages:
            if m["author"] == "human":
                m["author"] = "agent"
        s.corrections = []  # nobody but an agent types in these threads
    s.row["parent_id"] = th.get("parent_id") or meta.get("parent_thread_id")
    s.row["title"] = th.get("name") or th.get("title") or None
    s.row["model"] = th.get("model") or None
    s.row["provider"] = th.get("model_provider") or meta.get("model_provider") or "openai"
    if not s.row["cwd"]:
        s.row["cwd"] = th.get("cwd")
    return [s.finish(), *lost]


def _page(ctx: Ctx, data: bytes, path: str, s: Session | None, meta: dict, st: _State):
    has_items = b'"item_completed"' in data
    for raw in data.splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        t, ts = d.get("type"), d.get("timestamp")
        p = as_dict(d.get("payload"))
        pt = p.get("type")
        if t == "session_meta":
            if s is None:
                meta = p
                s = Session(p.get("id") or Path(path).stem, NAME, path, ctx.projects())
                s.row["cwd"] = p.get("cwd")
                s.row["client"] = p.get("originator")
                s.tick(ts)
            continue
        if s is None or t in ("token_usage_record", "world_state"):
            continue
        s.tick(ts)
        if t == "turn_context":
            s.add_model(p.get("model"), meta.get("model_provider") or "openai")
        elif t == "compacted" or pt == "compaction":
            if (d.get("ordinal") or 0) > 3:
                st.late_compactions += 1
        elif t == "event_msg":
            _event(s, p, pt, ts, st, meta)
        elif t == "response_item" and not has_items and pt == "message":
            text = text_of(p.get("content"))
            if p.get("role") == "user" and not text.lstrip().startswith(("<", "# AGENTS.md")):
                s.add_message("user", "human", ts, text, source_id=p.get("id"))
            elif p.get("role") == "assistant":
                s.add_message("assistant", "model", ts, text, source_id=p.get("id"))
    return s, meta


def _event(s: Session, p: dict, pt, ts, st: _State, meta: dict):
    if pt == "thread_settings_applied":
        s.add_model((p.get("thread_settings") or {}).get("model"))
    elif pt == "turn_aborted" and p.get("reason") == "interrupted":
        s.add_interrupt(ts)
    elif pt == "item_completed":
        item = p.get("item") or {}
        if item.get("type") == "ContextCompaction":
            st.item_compactions += 1
        _item(s, item, ts)
    elif pt == "token_count":
        _token_count(s, p, ts, st, meta)
    elif pt in ("error", "stream_error"):
        msg = str(p.get("message") or p.get("error") or pt)
        if LIMIT_TEXT_RX.search(msg):
            s.add_limit(ts, "hit", window=limit_window(msg), message=msg)
        else:
            s.add_limit(ts, "api_error", window=pt, message=msg)


def _token_count(s: Session, p: dict, ts, st: _State, meta: dict):
    info = p.get("info") or {}
    tot = info.get("total_token_usage") or {}
    total = tot.get("total_tokens") or 0
    if total and total != st.prev_total:
        # Totals are cumulative per thread, so each record adds the difference. A smaller total means
        # the counter restarted. OpenAI counts cached tokens inside input_tokens.
        base = st.prev if total > st.prev_total else {}
        delta = {k: max((tot.get(k) or 0) - (base.get(k) or 0), 0) for k in TOKEN_KEYS}
        cached = delta["cached_input_tokens"]
        model = s.models.most_common(1)[0][0] if s.models else None
        s.add_usage(ts, model=model, provider=meta.get("model_provider") or "openai",
                    input=max(delta["input_tokens"] - cached, 0), output=delta["output_tokens"], cache_read=cached,
                    cache_write=delta["cache_write_input_tokens"], reasoning=delta["reasoning_output_tokens"])
        st.prev_total, st.prev = total, {k: tot.get(k) or 0 for k in TOKEN_KEYS}
    rl = p.get("rate_limits") or {}
    for slot in ("primary", "secondary"):
        w = rl.get(slot)
        if not isinstance(w, dict) or w.get("used_percent") is None:
            continue
        name = _window(w.get("window_minutes"))
        pct = float(w["used_percent"])
        prev = st.last_pct.get(name)
        if prev != pct:
            st.last_pct[name] = pct
            s.add_limit(ts, "sample", window=name, used_percent=pct, resets_at=w.get("resets_at"))
            if pct >= 100 and (prev is None or prev < 100) and not rl.get("rate_limit_reached_type"):
                s.add_limit(ts, "hit", window=name, message=f"{name} limit at 100%")
    reached = rl.get("rate_limit_reached_type")
    if reached and not st.reached:
        r = str(reached)
        name = _window((rl.get("secondary") or {}).get("window_minutes")) if "secondary" in r else \
            _window((rl.get("primary") or {}).get("window_minutes")) if "primary" in r else limit_window(r)
        s.add_limit(ts, "hit", window=name, message=f"rate limit reached ({r})")
    st.reached = bool(reached)


def _duration(d) -> float | None:
    if isinstance(d, dict):
        return round(d.get("secs", 0) + d.get("nanos", 0) / 1e9, 3)
    if isinstance(d, (int, float)):
        return float(d)
    return None


def _item(s: Session, it: dict, ts):
    typ = it.get("type")
    when = iso(parse_ts(ts))
    if typ == "UserMessage":
        s.add_message("user", "human", ts, text_of(it.get("content")), source_id=it.get("id"))
    elif typ == "AgentMessage":
        s.add_message("assistant", "model", ts, text_of(it.get("content")), source_id=it.get("id"))
    elif typ == "CommandExecution":
        cmd = it.get("command")
        if isinstance(cmd, list):
            cmd = cmd[-1] if cmd else None
        exit_code, st = it.get("exit_code"), it.get("status")
        if st == "declined":
            status = "denied"
        elif st == "completed" and exit_code in (0, None):
            status = "ok"
        elif st in ("completed", "failed"):
            status = "failed"
        else:
            status = st or "unknown"
        s.add_tool_call(tool="exec_command", command=cmd, target=None, timestamp=when, status=status,
                        denial_kind="declined" if status == "denied" else None, exit_code=exit_code,
                        duration_s=_duration(it.get("duration")), cwd=it.get("cwd"))
    elif typ == "McpToolCall":
        res = it.get("result") or {}
        failed = it.get("status") == "failed" or (isinstance(res, dict) and res.get("isError"))
        args = it.get("arguments")
        s.add_tool_call(tool=f"mcp:{it.get('server')}.{it.get('tool')}", command=None,
                        target=clip(json.dumps(args) if args else None, 300), timestamp=when,
                        status="failed" if failed else "ok", denial_kind=None, exit_code=None,
                        duration_s=_duration(it.get("duration")))
    elif typ == "FileChange":
        changes = it.get("changes") or {}
        st = it.get("status")
        s.add_tool_call(tool="apply_patch", command=None,
                        target=clip(", ".join(changes) if isinstance(changes, dict) else None, 300), timestamp=when,
                        status="ok" if st == "completed" else ("denied" if st == "declined" else "failed"),
                        denial_kind="declined" if st == "declined" else None, exit_code=None, duration_s=None)
    elif typ in ("Extension", "WebSearch", "ImageView", "CollabAgentToolCall"):
        name = {"Extension": it.get("kind") or "extension", "WebSearch": "web.search",
                "ImageView": "view_image", "CollabAgentToolCall": f"agent.{it.get('tool')}"}[typ]
        target = it.get("query") or it.get("path") or it.get("revisedPrompt")
        failed = it.get("status") == "failed" or bool(it.get("failure"))
        s.add_tool_call(tool=name, command=None, target=clip(str(target) if target else None, 300), timestamp=when,
                        status="failed" if failed else "ok", denial_kind=None, exit_code=None,
                        duration_s=(it.get("durationMs") or 0) / 1000 or None)

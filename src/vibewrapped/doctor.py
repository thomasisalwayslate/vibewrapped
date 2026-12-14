"""`vibewrapped doctor`: which tools were found, how much of each is indexed, and what to fix.

Fast and read-only: it never rebuilds the index, only reads what is there.
"""

from __future__ import annotations

import platform
import shutil
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

from . import __version__, human, kept, render, typed
from .config import Config, config_path, data_dir
from .core import parse_ts
from .history import History
from .history import path as history_path
from .index import SCHEMA_VERSION, make_ctx
from .sources import all_sources


def short(path: Path | str) -> str:
    """A path as people write it: ~ for the home folder."""
    try:
        return "~/" + str(Path(path).relative_to(Path.home()))
    except ValueError:
        return str(path)


def _system() -> str:
    if sys.platform == "darwin":
        return f"macOS {platform.mac_ver()[0]}".strip()
    if sys.platform.startswith("win"):
        return f"Windows {platform.release()}"
    return platform.system() or sys.platform


def _ago(epoch: float | None) -> str | None:
    if not epoch:
        return None
    m = (time.time() - epoch) / 60
    if m < 2:
        return "just now"
    if m < 90:
        return f"{m:.0f} min ago"
    if m < 36 * 60:
        return f"{m / 60:.0f} h ago"
    return f"{m / 1440:.0f} days ago"


def _day(ts: str | None) -> str | None:
    e = parse_ts(ts)
    if not e:
        return None
    d = datetime.fromtimestamp(e).date()
    return "today" if d == datetime.now().date() else f"{d.day} {d.strftime('%b %Y')}"


def _read_index(db: Path) -> dict:
    """What the index says about itself: per tool how much is there and since when, what the last build found,
    and which logs it could not read. Empty for no index; `old` for one built by an earlier version."""
    out: dict = {"counts": {}, "found": {}, "unread": [], "old": False}
    if not db.exists():
        return out
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    except sqlite3.Error:
        return out
    try:
        row = con.execute("SELECT value FROM build_info WHERE key = 'schema'").fetchone()
        if not row or row[0] != SCHEMA_VERSION:
            out["old"] = True
            out["counts"] = {r[0]: {"sessions": r[1], "first": None, "last": r[2], "only_copy": 0, "not_found": 0}
                             for r in con.execute("SELECT source, count(*), max(ended_at) FROM sessions"
                                                  " WHERE kind = 'main' GROUP BY source")}
            return out
        out["counts"] = {r[0]: {"sessions": r[1], "first": r[2], "last": r[3], "only_copy": r[4], "not_found": r[5]}
                         for r in con.execute(
            "SELECT source, count(*), min(started_at), max(ended_at), coalesce(sum(kept = 'only-copy'), 0),"
            " coalesce(sum(kept = 'not-found'), 0) FROM sessions WHERE kind = 'main' GROUP BY source")}
        out["found"] = {r[0]: {"state": r[1], "sessions": r[2], "unread": r[3], "problem": r[4]} for r in con.execute(
            "SELECT source, state, sessions, unread, problem FROM sources")}
        out["unread"] = [{"source": r[0], "path": r[1], "problem": r[2]} for r in con.execute(
            "SELECT source, path, problem FROM unread ORDER BY id")]
    except sqlite3.Error:
        pass
    finally:
        con.close()
    return out


def checks(cfg: Config, db: Path, skill_text: str, demo: bool = False) -> dict:
    ctx = make_ctx(cfg)
    ix = _read_index(db)
    counts = ix["counts"]
    issues: list[str] = []
    sources = []
    short_lived: dict[str, str] = {}  # what was said about a tool that deletes its logs early -> the tool
    for mod in all_sources():
        c = counts.get(mod.NAME) or {"sessions": 0, "first": None, "last": None, "only_copy": 0, "not_found": 0}
        was = ix["found"].get(mod.NAME) or {}
        if mod.NAME == "import" and not c["sessions"]:  # an import names its own tools: count what was read from it
            c = {**c, "sessions": was.get("sessions", 0)}
        n, last = c["sessions"], c["last"]
        locs = [] if demo else mod.locations(ctx)  # sample data: show no real locations
        disabled = mod.NAME in cfg.disabled
        sources.append({"source": mod.NAME, "label": mod.LABEL, "found": n > 0 if demo else bool(locs), "disabled": disabled,
                        "locations": [str(p) for p in locs], "looks_in": getattr(mod, "WHERE", ""),
                        "sessions": n, "first": c["first"], "last": last, "state": was.get("state"),
                        "unread": was.get("unread", 0), "only_copy": c["only_copy"], "not_found": c["not_found"]})
        if was.get("state") == "unreadable" and not demo:
            issues.append(f"{mod.LABEL} is there, but its history could not be read"
                          + (f" ({was['problem']})" if was.get("problem") else "") + ". Nothing was removed because of "
                          "it; what you kept from it is still here.")
        elif locs and not disabled and db.exists() and n == 0 and not demo:
            issues.append(f"{mod.LABEL} was found, but nothing from it is in the index yet. Run `vibewrapped index`; "
                          "if it stays empty, its log format may have changed: please open an issue on GitHub.")
        note = None if demo else getattr(mod, "retention_note", lambda _ctx: None)(ctx)
        if note:
            issues.append(note)
            short_lived[note] = mod.LABEL
    hist = _history(db, ix, demo)
    for i, issue in enumerate(issues):
        tool = short_lived.get(issue)
        if tool and hist["keep"]:  # a tool's own clean-up still runs: a copy exists only of what was read in time
            issues[i] += (" Keeping is on, so a conversation stays once vibewrapped has read it: run it at least that "
                          "often.")
        elif tool:  # said once, where the limit is said. Keeping stays off unless they turn it on.
            issues[i] += (" Or vibewrapped can keep its own copy of each conversation it reads: `vibewrapped keep on`. "
                          f"It is off unless you turn it on, and a copy stays on this computer after you delete the "
                          f"conversation in {tool}, until you `vibewrapped forget` it.")
    logs = [u for u in ix["unread"] if u["source"] != "kept"]
    if logs:
        issues.append(f"{len(logs):,} log{'s' if len(logs) != 1 else ''} could not be read the last time: "
                      + ", ".join(short(u["path"]) for u in logs[:3]) + (f" and {len(logs) - 3:,} more" if len(logs) > 3 else "")
                      + f" ({logs[0]['problem']}). Their conversations are missing from the index until they can be read; "
                      "`vibewrapped doctor --json` lists every one.")
    lost = [u for u in ix["unread"] if u["source"] == "kept"]
    if lost:
        issues.append(f"{len(lost):,} kept cop{'ies' if len(lost) != 1 else 'y'} could not be read and "
                      f"{'were' if len(lost) != 1 else 'was'} left as "
                      f"{'they are' if len(lost) != 1 else 'it is'}: {short(lost[0]['path'])} ({lost[0]['problem']}).")
    if ix["old"] and not demo:
        issues.append("The index was built by another version of vibewrapped. Any report rebuilds it; "
                      "`vibewrapped index` does it now.")
    if not demo and not any(s["found"] for s in sources if s["source"] != "import"):
        issues.append("No AI tool history found on this computer. If yours lives somewhere else, point to it with "
                      f"[sources.paths] in {short(config_path())}.")
    if not db.exists():
        issues.append("No index yet. Run `vibewrapped index`, or any report, to build it (about a minute).")

    targets = {"Claude Code": Path.home() / ".claude" / "skills", "Codex": Path.home() / ".codex" / "skills",
               "OpenCode": Path.home() / ".config" / "opencode" / "skills", "Other agents": Path.home() / ".agents" / "skills"}
    skill = {}
    for name, folder in targets.items():
        f = folder / "vibewrapped" / "SKILL.md"
        if f.exists():
            skill[name] = "up to date" if f.read_text() == skill_text else "outdated"
            if skill[name] == "outdated":
                issues.append(f"The agent skill for {name} is from another version. Run `vibewrapped skill install`.")

    profile_md, voice_md = data_dir() / "profile.md", data_dir() / "voice.md"
    human_md = human.default_path(cfg, demo)
    return {
        "version": __version__, "python": platform.python_version(), "system": _system(),
        "sources": sources,
        "history": hist, "unread": ix["unread"],
        "index": {"path": str(db), "exists": db.exists(), "sessions": sum(c["sessions"] for c in counts.values()),
                  "built": _ago(db.stat().st_mtime) if db.exists() else None,
                  "size_mb": round(db.stat().st_size / 1e6, 1) if db.exists() else None},
        "human": {"path": str(human_md), "written": _day_of(human_md),
                  "connected": [r["tool"] for r in human.connections(human_md) if r["connected"]]},
        "profile": {"path": str(profile_md), "written": _day_of(profile_md)},
        "voice": {"path": str(voice_md), "written": _day_of(voice_md)},
        "config": {"path": str(config_path()), "exists": config_path().exists()},
        "skill": skill,
        "video": {"chrome": bool(_chrome()), "ffmpeg": bool(shutil.which("ffmpeg"))},
        "git": bool(shutil.which("git")),
        "issues": issues,
    }


def _history(db: Path, ix: dict, demo: bool) -> dict:
    """What you decided about your history, and how much of it rests on kept copies."""
    if demo:
        return {"keep": False, "keep_since": None, "kept": 0, "bytes": 0, "path": str(kept.folder()), "only_copy": 0,
                "not_found": 0, "forgotten": 0, "excluded": [], "file": str(history_path())}
    hist = History.load()
    n, size = kept.size(kept.folder())
    return {"keep": hist.keep, "keep_since": hist.keep_since, "kept": n, "bytes": size, "path": str(kept.folder()),
            "only_copy": sum(c["only_copy"] for c in ix["counts"].values()),
            "not_found": sum(c["not_found"] for c in ix["counts"].values()),
            "forgotten": len(hist.forgotten), "excluded": sorted(hist.excluded), "file": str(history_path())}


def _day_of(path: Path) -> str | None:
    return _day(datetime.fromtimestamp(path.stat().st_mtime).isoformat()) if path.exists() else None


def _chrome() -> str | None:
    from .story import find_chrome

    return find_chrome()


def squeeze(text: str, n: int) -> str:
    """Shorten in the middle, so a path keeps its start and its file name."""
    if len(text) <= n:
        return text
    if n < 20:  # too narrow to be useful: leave it out (doctor --json has every path)
        return ""
    head = n // 3
    return text[:head] + "…" + text[-(n - head - 1):]


def render_text(st: render.Style, d: dict) -> str:
    w = render.width()
    out = render.header(st, "doctor", f"{d['version']} · Python {d['python']} · {d['system']}")
    indexed = d["index"]["exists"]
    rows = []
    for s in d["sources"]:
        on = s["found"] and not s["disabled"]
        mark = "●" if on else st.dim("○")
        if s["disabled"]:
            what, where = st.dim("turned off in config.toml"), ""
        elif (s["found"] or s["sessions"]) and indexed:
            n = s["sessions"]
            span = (f"{_day(s['first'])} → {_day(s['last'])}" if s.get("first") and _day(s["first"]) != _day(s["last"])
                    else f"last {_day(s['last'])}") if s["last"] else ""
            more = [span] + [f"{render.num(k)} {word}" for k, word in (
                (s.get("only_copy"), "kept copy"), (s.get("not_found"), "log not found"),
                (s.get("unread"), "unread")) if k]
            what = f"{render.num(n)} session{'s' if n != 1 else ''}" + st.dim("".join(f" · {x}" for x in more if x))
            where = short(s["locations"][0]) if s["locations"] else "not found this time" if s.get("state") else ""
        elif s["found"]:
            what, where = "found", short(s["locations"][0]) if s["locations"] else ""
        else:
            what, where = st.dim("not found"), "looked in " + s["looks_in"]
        rows.append((mark, s["label"], what, where))
    lw = max(len(r[1]) for r in rows) + 2
    ww = max(render.vlen(r[2]) for r in rows) + 2
    out += render.section(st, "Your AI tools")
    for mark, label, what, where in rows:
        out.append(f"    {mark} {label.ljust(lw)}{render.pad(what, ww)}{st.dim(squeeze(where, w - 7 - lw - ww))}".rstrip())

    ix, h = d["index"], d["history"]
    size = f"{h['bytes'] / 1e6:.1f} MB" if h["bytes"] >= 1e5 or not h["bytes"] else f"{max(1, round(h['bytes'] / 1e3))} kB"
    kept_n = f"{render.num(h['kept'])} kept · {size}" + (
        f" · {render.num(h['only_copy'])} the only copy" if h["only_copy"] else "")
    table = [("Index", f"{render.num(ix['sessions'])} session{'s' if ix['sessions'] != 1 else ''} · built {ix['built']}"
              f" · {ix['size_mb']} MB" if indexed
              else "not built yet", short(ix["path"])),
             ("Keeping", (f"on · {kept_n}" if h["keep"] else f"off · {kept_n}" if h["kept"] else
                          "off: a conversation leaves when its tool deletes it"),
              short(h["path"]) if h["kept"] or h["keep"] else typed("vibewrapped keep")),
             *([("Left out", " · ".join(x for x in (
                 f"{render.num(h['forgotten'])} forgotten" if h["forgotten"] else "",
                 "projects " + ", ".join(h["excluded"]) if h["excluded"] else "") if x), short(h["file"]))]
               if h["forgotten"] or h["excluded"] else []),
             ("HUMAN.md", (f"written {d['human']['written']}" + (" · read by " + ", ".join(d["human"]["connected"])
                                                                   if d["human"]["connected"] else " · no agent reads it yet"))
              if d["human"]["written"] else "not written yet",
              short(d["human"]["path"]) if d["human"]["written"] else typed("vibewrapped human")),
             ("Voice", f"written {d['voice']['written']}" if d["voice"]["written"] else "not written yet",
              short(d["voice"]["path"]) if d["voice"]["written"] else typed("vibewrapped voice --write")),
             ("Agent skill", " · ".join(f"{k} {v}" for k, v in d["skill"].items()) or "not installed",
              "" if d["skill"] else typed("vibewrapped skill install")),
             ("Git", "found" if d.get("git") else "not found", "" if d.get("git") else "commit messages need git"),
             ("Video", " · ".join(f"{k} {'found' if v else 'missing'}" for k, v in
                                  (("Chrome", d["video"]["chrome"]), ("ffmpeg", d["video"]["ffmpeg"]))),
              "" if d["video"]["chrome"] else "wrapped videos need Chrome, Edge or Chromium"),
             ("Config", "found" if d["config"]["exists"] else "none, which is fine", short(d["config"]["path"]))]
    vw = max(len(v) for _, v, _ in table) + 2
    out += render.section(st, "Setup")
    for label, value, hint in table:
        out.append(f"    {st.dim(label.ljust(render.LABEL_W))}{value.ljust(vw)}"
                   f"{st.dim(squeeze(hint, w - 5 - render.LABEL_W - vw))}".rstrip())
    if d["issues"]:
        n = len(d["issues"])
        out += render.section(st, f"{n} thing{'s' if n != 1 else ''} to look at")
        out += render.bullets(st, [(st.accent("•"), typed(i), "") for i in d["issues"]])
    else:
        out += ["", "  ✓ Nothing to fix."]
    return render.done(out)

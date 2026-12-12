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

from . import __version__, human, render, typed
from .config import Config, config_path, data_dir
from .core import parse_ts
from .index import make_ctx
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


def checks(cfg: Config, db: Path, skill_text: str, demo: bool = False) -> dict:
    ctx = make_ctx(cfg)
    counts: dict[str, tuple[int, str | None]] = {}
    if db.exists():
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            counts = {r[0]: (r[1], r[2]) for r in con.execute(
                "SELECT source, count(*), max(ended_at) FROM sessions WHERE kind = 'main' GROUP BY source")}
            con.close()
        except sqlite3.Error:
            counts = {}
    issues: list[str] = []
    sources = []
    for mod in all_sources():
        n, last = counts.get(mod.NAME, (0, None))
        locs = [] if demo else mod.locations(ctx)  # sample data: show no real locations
        disabled = mod.NAME in cfg.disabled
        sources.append({"source": mod.NAME, "label": mod.LABEL, "found": n > 0 if demo else bool(locs), "disabled": disabled,
                        "locations": [str(p) for p in locs], "looks_in": getattr(mod, "WHERE", ""),
                        "sessions": n, "last": last})
        if locs and not disabled and db.exists() and n == 0 and not demo:
            issues.append(f"{mod.LABEL} was found, but nothing from it is in the index yet. Run `vibewrapped index`; "
                          "if it stays empty, its log format may have changed: please open an issue on GitHub.")
        note = None if demo else getattr(mod, "retention_note", lambda _ctx: None)(ctx)
        if note:
            issues.append(note)
    if not demo and not any(s["found"] for s in sources if s["source"] != "jsonl"):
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
        "index": {"path": str(db), "exists": db.exists(), "sessions": sum(n for n, _ in counts.values()),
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
        mark = st.fg(render.GOOD, "●") if on else st.dim("○")
        if s["disabled"]:
            what, where = st.dim("turned off in config.toml"), ""
        elif s["found"] and indexed:
            n = s["sessions"]
            what = f"{render.num(n)} session{'s' if n != 1 else ''}" + (st.dim(f" · last {_day(s['last'])}") if s["last"] else "")
            where = short(s["locations"][0]) if s["locations"] else ""
        elif s["found"]:
            what, where = "found", short(s["locations"][0]) if s["locations"] else ""
        else:
            what, where = st.dim("not found"), "looked in " + s["looks_in"]
        rows.append((mark, s["label"], what, where))
    lw = max(len(r[1]) for r in rows) + 2
    ww = max(render.vlen(r[2]) for r in rows) + 2
    out += render.section(st, "Your AI tools")
    for mark, label, what, where in rows:
        out.append(f"    {mark} {label.ljust(lw)}{render.pad(what, ww)}{st.dim(squeeze(where, w - 6 - lw - ww))}".rstrip())

    ix = d["index"]
    table = [("Index", f"{render.num(ix['sessions'])} sessions · built {ix['built']} · {ix['size_mb']} MB" if indexed
              else "not built yet", short(ix["path"])),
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
                   f"{st.dim(squeeze(hint, w - 4 - render.LABEL_W - vw))}".rstrip())
    if d["issues"]:
        n = len(d["issues"])
        out += render.section(st, f"{n} thing{'s' if n != 1 else ''} to look at")
        out += render.bullets(st, [(st.fg(render.WARN, "•"), typed(i), "") for i in d["issues"]])
    else:
        out += ["", f"  {st.fg(render.GOOD, '✓')} Nothing to fix."]
    return render.done(out)

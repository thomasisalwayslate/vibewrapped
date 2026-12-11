"""`vibewrapped wrapped`: story slides for any period, as SVG (one per slide) plus an HTML page that saves PNGs.

Slides are plain SVG drawn with system fonts, so they render offline, in any browser, and turn into PNGs
without dependencies. Nothing in them names a project or quotes a prompt.
"""

from __future__ import annotations

import base64
import html
import json
import re
import shutil
import subprocess
import tempfile
from datetime import date, timedelta
from pathlib import Path

from . import REPO
from .cards import archetype
from .render import dur, num

W, H = 540, 960  # design units; files are drawn at 2x (1080×1920, the story format)
PAD = 44
INK, LAV, LIME, CORAL, SKY, PAPER = "#121016", "#B69CFF", "#D4F25A", "#FF7A59", "#8ED1FC", "#F6F3EE"
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
MONO = "ui-monospace, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
TOOL_NAMES = {"claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "ollama": "Ollama",
              "lmstudio": "LM Studio", "history-only": "Claude Code"}


# --- the period, in words ----------------------------------------------------------------------------------------

def words_for(days: int | None, end: date) -> dict:
    """How the story names its period: a headline, a phrase for sentences, and a short tag."""
    if days == 1:
        return {"big": end.strftime("%A"), "phrase": "today", "tag": "day", "lead": "Today"}
    named = {7: ("This week", "this week", "week"), 30: ("This month", "this month", "month"),
             365: (str(end.year), "this year", "year")}
    if days in named:
        big, phrase, tag = named[days]
        return {"big": big, "phrase": phrase, "tag": tag, "lead": phrase.capitalize()}
    if days is None:
        return {"big": "All time", "phrase": "so far", "tag": "AI history", "lead": "So far"}
    return {"big": f"{days} days", "phrase": f"in the last {days} days", "tag": f"last {days} days",
            "lead": f"In the last {days} days"}


def date_range(start: str | None, end: str) -> str:
    e = date.fromisoformat(end)
    if not start:
        return f"until {e:%b} {e.day}, {e.year}"
    s = date.fromisoformat(start)
    if s == e:
        return f"{e:%a}, {e:%b} {e.day}, {e.year}"
    left = f"{s:%b} {s.day}" + ("" if s.year == e.year else f", {s.year}")
    return f"{left} – {e:%b} {e.day}, {e.year}"


def buckets(d: dict) -> tuple[list[tuple[str, float]], str]:
    """Hours over the period in a sensible unit: per hour for a day, per day for a month, and so on."""
    p, daily = d["period"], d["daily_hours"]
    end = date.fromisoformat(p["end"])
    if p["days"] == 1:
        return [(f"{h:02d}", v) for h, v in enumerate(d["by_hour"])], "hour"
    start = date.fromisoformat(p["start"]) if p["start"] else (date.fromisoformat(min(daily)) if daily else end)
    n = (end - start).days + 1
    if n <= 45:
        fmt = "%a" if n <= 7 else "%-d"
        return [((start + timedelta(k)).strftime(fmt), daily.get((start + timedelta(k)).isoformat(), 0))
                for k in range(n)], "day"
    if n <= 200:
        out = []
        for k in range(0, n, 7):
            first = start + timedelta(k)
            out.append((f"{first:%b} {first.day}", sum(daily.get((first + timedelta(i)).isoformat(), 0)
                                                       for i in range(min(7, n - k)))))
        return out, "week"
    months: dict[str, float] = {}
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months[f"{y:04d}-{m:02d}"] = 0.0
        y, m = (y, m + 1) if m < 12 else (y + 1, 1)
    for day, h in daily.items():
        if day[:7] in months:
            months[day[:7]] += h
    keys = list(months)[-36:]
    return [(date.fromisoformat(k + "-01").strftime("%b"), months[k]) for k in keys], "month"


def _bucket_name(label: str, unit: str, d: dict) -> str:
    if unit == "hour":
        return f"{label}:00"
    if unit == "month":
        return {"Jan": "January", "Feb": "February", "Mar": "March", "Apr": "April", "Jun": "June", "Jul": "July",
                "Aug": "August", "Sep": "September", "Oct": "October", "Nov": "November", "Dec": "December"}.get(
            label, label)
    if unit == "week":
        return f"the week of {label}"
    return label if not label.isdigit() else f"the {label}{_th(int(label))}"


def _th(n: int) -> str:
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


# --- the data ----------------------------------------------------------------------------------------------------

def collect(d: dict, lim: dict, fr: dict, sig: dict, rules: list[dict]) -> dict:
    """Everything the slides show, already reduced to shareable facts (no project names, no prompt text)."""
    p = d["period"]
    end = date.fromisoformat(p["end"])
    title, facts = archetype(d, sig)
    bars, unit = buckets(d)
    best = max(bars, key=lambda b: b[1]) if bars else ("", 0)
    ok = bool(sig.get("enough_data"))
    nemesis = max(lim["hits"], key=lambda h: h["count"]) if lim["hits"] else None
    return {
        "period": {**p, **words_for(p["days"], end), "range": date_range(p["start"], p["end"])},
        "hours": d["hours"], "sessions": d["sessions"], "prompts": d["prompts"], "words_typed": d["words_typed"],
        "active_days": d["active_days"], "longest_streak": d["longest_streak"],
        "busiest_day": d["busiest_day"], "longest_session_minutes": (d["longest_session"] or {}).get("minutes"),
        "chart": {"unit": unit, "bars": bars, "best": {"label": _bucket_name(best[0], unit, d), "hours": best[1]}},
        "tools": [{"source": s["source"], "name": TOOL_NAMES.get(s["source"], s["source"]), "share": s["share"]}
                  for s in d["sources"]],
        "top_model": d["models"][0]["model"] if d["models"] else None,
        "models": [{"model": m["model"], "share": m["calls"] / total_calls} for m in d["models"][:3]]
        if (total_calls := sum(m["calls"] for m in d["models"])) else [],
        "tokens": d["tokens"]["total"], "local_share": (d["tokens"]["local"] / d["tokens"]["total"])
        if d["tokens"]["total"] else 0, "fun_fact": d.get("fun_fact"),
        "limits": {"hits": lim["hits_total"], "by_window": lim["hits"], "median_wait_minutes": lim["median_wait_minutes"],
                   "blocked_hours": lim["blocked_hours"], "switched_tools": lim["switched_tools"],
                   "by_hour": lim["hits_by_hour"], "windows": lim["windows"], "context": lim["context"]},
        "style": {
            "enough_data": ok,
            "median_words": sig["writing"]["median_words"] if ok else None,
            "short_share": sig["writing"]["short_share"] if ok else None,
            "lowercase_share": sig["writing"]["lowercase_share"] if ok else None,
            "question_share": sig["writing"]["question_share"] if ok else None,
            "multi_ask_share": sig["writing"]["multi_ask_share"] if ok else None,
            "asks": sig.get("asks", [])[:5] if ok else [],
            "pushback_rate": fr["pushback_rate"], "pushbacks": fr["pushbacks"], "interrupts": fr["interrupts"],
            "top_theme": (fr["themes"][0]["theme"] if fr["themes"] and fr["themes"][0]["theme"] != "other" else None),
        },
        "archetype": {"title": title, "facts": facts,
                      "signature_move": sig["asks"][0]["verb"] if ok and sig.get("asks") else None,
                      "nemesis": f"the {nemesis['window']} limit" if nemesis else None,
                      "stats": _stats(d, sig) if ok else [],
                      "rules": [{"rule": r.get("short") or _first_sentence(r["rule"]), "why": _why(r["why"])}
                                for r in rules[:3]]},
    }


def _stats(d: dict, sig: dict) -> list[tuple[str, float, str]]:
    r, w, j, s = sig["rhythm"], sig["writing"], sig["juggling"], sig["steering"]
    focus = r.get("median_focus_block_min") or 0
    return [
        ("Endurance", d["longest_streak"] / 30, f"{d['longest_streak']}-day streak"),
        ("Focus", focus / 180, f"{dur(focus)} blocks"),
        ("Juggling", j["max_projects_per_day"] / 6, f"{j['max_projects_per_day']} projects a day"),
        ("Night owl", r["night_share"] / 0.5, f"{r['night_share']:.0%} after dark"),
        ("Brevity", 1 - min(1.0, w["median_words"] / 40), f"{w['median_words']:.0f}-word prompts"),
        ("Pushback", s["pushback_rate"] / 0.3, f"{s['pushback_rate']:.0%} of prompts"),
    ]


def _first_sentence(s: str) -> str:
    return re.split(r"(?<=[.!?])\s", s.strip(), maxsplit=1)[0]


def _why(s: str) -> str:
    s = re.sub(r"^because\s+", "", s.strip())
    return s[:1].upper() + s[1:] + ("" if s.endswith(".") else ".")


# --- drawing -----------------------------------------------------------------------------------------------------

def _w(text: str, size: float, weight: int = 400, mono: bool = False, ls: float = 0) -> float:
    """A cautious width estimate (system fonts vary, so err wide)."""
    if mono:
        return len(text) * size * 0.62 + ls * len(text)
    wide, narrow = set("mwMW@%"), set("iljtfI.,:;'|!·-() ")
    total = sum(0.86 if c in wide else 0.32 if c in narrow else 0.68 if c.isupper() or c.isdigit() else 0.56
                for c in text)
    return total * size * (1.06 if weight >= 700 else 1.0) + ls * len(text)


def wrap(text: str, size: float, width: float, weight: int = 400, mono: bool = False, ls: float = 0) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and _w(trial, size, weight, mono, ls) > width:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return [*lines, cur] if cur else lines


def fit_size(text: str, start: float, width: float, weight: int = 800, ls_per_px: float = -0.035) -> float:
    size = start
    while size > 24 and _w(text, size, weight, ls=size * ls_per_px) > width:
        size -= 2
    return size


class Slide:
    def __init__(self, bg: str, fg: str, n: int, total: int, title: str):
        self.bg, self.fg, self.title = bg, fg, title
        self.parts: list[str] = []
        self.y = 0.0
        self.text(PAD, 78, "✦ vibewrapped", 15, fg=fg, mono=True)
        self.text(W - PAD, 78, f"{n} / {total}", 15, fg=fg, mono=True, anchor="end", opacity=0.7)

    def text(self, x, y, s, size, weight=400, fg=None, mono=False, anchor="start", ls=0.0, opacity=1.0):
        fam = MONO if mono else SANS
        extra = f' text-anchor="{anchor}"' if anchor != "start" else ""
        extra += f' letter-spacing="{ls:.2f}"' if ls else ""
        extra += f' opacity="{opacity}"' if opacity != 1 else ""
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-family="{fam}" font-size="{size}" '
                          f'font-weight="{weight}" fill="{fg or self.fg}"{extra}>{html.escape(str(s))}</text>')

    def rect(self, x, y, w, h, fill=None, r=0.0, stroke=None, sw=2.0, opacity=1.0):
        attrs = f'fill="{fill}"' if fill else 'fill="none"'
        if stroke:
            attrs += f' stroke="{stroke}" stroke-width="{sw}"'
        if opacity != 1:
            attrs += f' opacity="{opacity}"'
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(0, w):.1f}" height="{max(0, h):.1f}" '
                          f'rx="{r}" {attrs}/>')

    def path(self, d: str, fill: str):
        self.parts.append(f'<path d="{d}" fill="{fill}"/>')

    def para(self, x, y, s, size, width, weight=400, fg=None, lh=1.3, mono=False, ls=0.0, opacity=1.0,
             max_lines=6) -> float:
        """Wrapped text whose first baseline is at y + size; returns the y below it."""
        lines = wrap(s, size, width, weight, mono, ls)[:max_lines]
        for i, line in enumerate(lines):
            self.text(x, y + size * 0.95 + i * size * lh, line, size, weight, fg, mono, ls=ls, opacity=opacity)
        return y + size * 0.95 + (len(lines) - 1) * size * lh + size * 0.3

    def svg(self) -> str:
        body = "\n".join(self.parts)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W * 2}" height="{H * 2}" viewBox="0 0 {W} {H}" '
                f'role="img" aria-label="{html.escape(self.title)}">\n<title>{html.escape(self.title)}</title>\n'
                f'<rect width="{W}" height="{H}" fill="{self.bg}"/>\n{body}\n</svg>\n')


def _bars(s: Slide, x: float, y: float, w: float, h: float, values: list[float], fill: str, hi: str | None = None,
          gap: float | None = None, min_h: float = 3, r: float = 6):
    n = max(1, len(values))
    gap = gap if gap is not None else (8 if n <= 12 else 5 if n <= 31 else 3)
    bw = (w - gap * (n - 1)) / n
    top = max(values) if values and max(values) > 0 else 1
    for i, v in enumerate(values):
        bh = max(min_h, v / top * h) if v else min_h
        s.rect(x + i * (bw + gap), y + h - bh, bw, bh, hi if hi and v == top and v > 0 else fill, r=min(r, bw / 2))


def _ticks(s: Slide, x: float, y: float, w: float, labels: list[str], fg: str):
    n = len(labels)
    if n <= 12:
        bw = w / n
        for i, lab in enumerate(labels):
            s.text(x + bw * i + bw / 2, y, lab[:3], 12, fg=fg, mono=True, anchor="middle")
        return
    for i, anchor in ((0, "start"), (n // 2, "middle"), (n - 1, "end")):
        px = x if anchor == "start" else x + w if anchor == "end" else x + w / 2
        s.text(px, y, labels[i], 12, fg=fg, mono=True, anchor=anchor)


def _hours(h: float) -> str:
    return f"{h:,.0f}" if h >= 10 else f"{h:.1f}"


def _pct(x: float | None) -> str:
    return "—" if x is None else ("<1%" if 0 < x < 0.005 else f"{x:.0%}")


# --- the slides --------------------------------------------------------------------------------------------------

def intro(x: dict, n: int, total: int) -> Slide:
    p = x["period"]
    s = Slide(INK, PAPER, n, total, f"Your {p['tag']} in AI")
    s.parts[0] = s.parts[0].replace(f'fill="{PAPER}"', f'fill="{LAV}"', 1)
    s.text(PAD, 300, f"$ vibewrapped wrapped --{_flag(p['days'])}", 17, fg=LIME, mono=True)
    size = fit_size(p["big"], 184, W - 2 * PAD)
    s.text(PAD - 4, 310 + size * 0.82, p["big"], size, 800, fg=LAV, ls=-size * 0.035)
    y = 330 + size * 0.82
    for i, line in enumerate([f"Your {p['tag']}", "in AI,", "wrapped."]):
        s.text(PAD, y + 50 + i * 54, line, 52, 800, ls=-1.5)
    by = 660
    bw = (W - 2 * PAD - 20) / 3
    s.rect(PAD, by, bw, 120, LAV, r=16)
    s.path(_pill_top(PAD + bw + 10, by, bw, 120), LIME)
    s.path(_round_tr(PAD + 2 * (bw + 10), by, bw, 120), CORAL)
    s.text(PAD, 850, f"{_hours(x['hours'])} hours. {num(x['sessions'])} sessions.", 21)
    s.text(PAD, 880, p["range"], 15, mono=True, opacity=0.6)
    return s


def _flag(days: int | None) -> str:
    return {1: "today", 7: "week", 30: "month", 365: "year", None: "all"}.get(days, f"days {days}")


def _pill_top(x, y, w, h) -> str:
    r = min(w / 2, 60)
    return (f"M{x},{y + h - 16} L{x},{y + r} A{r},{r} 0 0 1 {x + r},{y} L{x + w - r},{y} "
            f"A{r},{r} 0 0 1 {x + w},{y + r} L{x + w},{y + h - 16} Q{x + w},{y + h} {x + w - 16},{y + h} "
            f"L{x + 16},{y + h} Q{x},{y + h} {x},{y + h - 16} Z")


def _round_tr(x, y, w, h) -> str:
    return (f"M{x},{y + 16} Q{x},{y} {x + 16},{y} L{x + w - 60},{y} A60,60 0 0 1 {x + w},{y + 60} "
            f"L{x + w},{y + h - 16} Q{x + w},{y + h} {x + w - 16},{y + h} L{x + 16},{y + h} "
            f"Q{x},{y + h} {x},{y + h - 16} Z")


def time_slide(x: dict, n: int, total: int) -> Slide:
    p, c = x["period"], x["chart"]
    s = Slide(LIME, INK, n, total, "Hours with AI")
    s.text(PAD, 170, "You spent", 28, 500)
    big = _hours(x["hours"])
    size = fit_size(big, 180, W - 2 * PAD)
    s.text(PAD - 6, 170 + size * 0.86, big, size, 800, ls=-size * 0.04)
    y = 190 + size * 0.86
    unit = "hour" if x["hours"] == 1 else "hours"
    s.text(PAD, y + 44, f"{unit} at the keys", 42, 800, ls=-1)
    s.text(PAD, y + 90, f"with AI {p['phrase']}.", 42, 800, ls=-1)
    cy = 560
    _bars(s, PAD, cy, W - 2 * PAD, 200, [v for _, v in c["bars"]], "#6B7F1E", hi=INK)
    _ticks(s, PAD, cy + 222, W - 2 * PAD, [lab for lab, _ in c["bars"]], INK)
    if c["best"]["hours"]:
        s.text(PAD, cy + 252, f"Biggest {c['unit']}: {c['best']['label']}, {_hours(c['best']['hours'])} h.", 14,
               mono=True)
    if p["days"] == 1:
        tiles = [("SESSIONS", num(x["sessions"])), ("LONGEST SESSION", dur(x["longest_session_minutes"]))]
    else:
        bd = x["busiest_day"]
        when = date.fromisoformat(bd["date"]) if bd and bd.get("date") else None
        tiles = [("BUSIEST DAY", f"{when:%b} {when.day} · {bd['hours']:.1f}h" if when else "—"),
                 ("LONGEST STREAK", f"{x['longest_streak']} days") if (p["days"] or 99) > 7
                 else ("ACTIVE DAYS", f"{x['active_days']} of {p['days']}")]
    tw = (W - 2 * PAD - 12) / 2
    for i, (k, v) in enumerate(tiles):
        tx = PAD + i * (tw + 12)
        s.rect(tx, 846, tw, 72, INK, r=16)
        s.text(tx + 20, 872, k, 12, fg=LIME, mono=True, ls=0.5)
        s.text(tx + 20, 904, v, 24, 800, fg=PAPER)
    return s


def tools_slide(x: dict, n: int, total: int) -> Slide:
    tools = x["tools"][:4]
    s = Slide(LAV, INK, n, total, "Your tools")
    top = tools[0]
    s.text(PAD, 170, "Your ride-or-die", 28, 500)
    words = top["name"].split()
    size = fit_size(max(words, key=len), 84, W - 2 * PAD)
    for i, word in enumerate(words):
        s.text(PAD - 3, 180 + size * 0.85 + i * size * 0.95, word, size, 800, ls=-size * 0.035)
    y = 190 + size * 0.85 + (len(words) - 1) * size * 0.95
    sentence = f"{_pct(top['share'])} of your hours ran here."
    if len(tools) > 1:
        sentence += f" {tools[1]['name']} came second."
    if x["local_share"] >= 0.001:
        sentence += f" {_pct(x['local_share'])} of your tokens stayed on local models."
    y = s.para(PAD, y + 22, sentence, 21, W - 2 * PAD, lh=1.4)
    by = max(y + 34, 470)
    shades = [INK, "#3D2F6B", "#5E4A9E", "#7E68C2"]
    for i, t in enumerate(tools):
        s.text(PAD, by + i * 58, t["source"], 16, fg=INK, mono=True)
        s.text(W - PAD, by + i * 58, _pct(t["share"]), 16, 700, fg=INK, mono=True, anchor="end")
        s.rect(PAD, by + i * 58 + 10, W - 2 * PAD, 20, INK, r=10, opacity=0.14)
        s.rect(PAD, by + i * 58 + 10, (W - 2 * PAD) * t["share"] / tools[0]["share"], 20, shades[i], r=10)
    my = by + len(tools) * 58 + 30
    if x["models"] and my < 690:
        s.text(PAD, my, "TOP MODELS · SHARE OF CALLS", 12, mono=True, ls=0.5)
        for i, m in enumerate(x["models"]):
            if my + 28 + i * 30 > 750:
                break
            s.text(PAD, my + 30 + i * 30, m["model"], 19, 800)
            s.text(W - PAD, my + 30 + i * 30, _pct(m["share"]), 15, mono=True, anchor="end")
    cy = 770
    s.rect(PAD, cy, W - 2 * PAD, 150, INK, r=20)
    label = f"{num(x['tokens'])} TOKENS" + (f" · TOP MODEL {x['top_model']}" if x["top_model"] else "")
    s.para(PAD + 24, cy + 14, label, 12, W - 2 * PAD - 48, fg=LAV, mono=True, max_lines=2)
    fact = x["fun_fact"] or f"{num(x['prompts'])} prompts and {num(x['words_typed'])} words typed."
    s.para(PAD + 24, cy + 58, fact, 22, W - 2 * PAD - 48, 800, fg=PAPER, lh=1.25, max_lines=3)
    return s


def limits_slide(x: dict, n: int, total: int) -> Slide:
    lim, p = x["limits"], x["period"]
    s = Slide(CORAL, INK, n, total, "Usage limits")
    hits = lim["hits"]
    s.text(PAD, 170, "You hit the wall" if hits else "Walls hit", 28, 500)
    big = f"{hits}×"
    s.text(PAD - 6, 170 + 160, big, 180, 800, ls=-7)
    if hits:
        wait = lim["median_wait_minutes"]
        each = " each time" if hits > 1 else ""
        tail = f"and waited ~{dur(wait)}{each}." if wait else "and kept going."
        y = s.para(PAD, 350, tail, 40, W - 2 * PAD, 800, lh=1.05, ls=-1, max_lines=2)
        cells = [(f"{h['count']}×", f"{h['window']} limit") for h in lim["by_window"][:2]]
        cells.append((dur(lim["blocked_hours"] * 60), "spent waiting"))
    else:
        y = s.para(PAD, 350, f"No usage limits {p['phrase']}. Smooth sailing.", 36, W - 2 * PAD, 800, lh=1.1,
                   ls=-1, max_lines=2)
        cells = [(f"{w['peak']:.0f}%", f"{w['source']} {w['window']} peak") for w in lim["windows"][:2]]
        ctx = lim["context"]
        cells.append((f"{ctx['compacted']}", "out of context"))
    cells = cells[:3]
    ty = max(y + 24, 470)
    cw = (W - 2 * PAD - 10 * (len(cells) - 1)) / len(cells)
    for i, (v, k) in enumerate(cells):
        cx = PAD + i * (cw + 10)
        s.rect(cx, ty, cw, 84, INK, r=16)
        s.text(cx + 16, ty + 40, v, 30, 800, fg=PAPER)
        s.para(cx + 16, ty + 50, k, 12, cw - 24, fg="#FFB199", mono=True, max_lines=2, lh=1.2)
    cy = ty + 130
    if hits:
        s.text(PAD, cy, "WHEN THE LIMITS HIT YOU", 12, mono=True, ls=0.5)
        _bars(s, PAD, cy + 16, W - 2 * PAD, 110, lim["by_hour"], INK, gap=4, min_h=4, r=3)
        for i, lab in enumerate(["00", "06", "12", "18", "23"]):
            s.text(PAD + (W - 2 * PAD) * i / 4, cy + 150, lab, 12, mono=True,
                   anchor="start" if i == 0 else "end" if i == 4 else "middle")
        peak = max(range(24), key=lambda h: lim["by_hour"][h])
        note = f"Most hits land around {peak:02d}:00."
        if lim["switched_tools"]:
            note += f" {lim['switched_tools']}× you jumped to another tool within 30 minutes."
        y = s.para(PAD, cy + 172, note, 19, W - 2 * PAD, lh=1.35, max_lines=3)
        _windows(s, lim["windows"], y + 26)
    else:
        ctx = lim["context"]
        note = (f"{ctx['compacted']} of {ctx['sessions']} sessions ran out of context and were compacted."
                if ctx["sessions"] else "")
        y = s.para(PAD, cy, note, 20, W - 2 * PAD, lh=1.4, max_lines=3)
        _windows(s, lim["windows"], y + 26)
    return s


def _windows(s: Slide, windows: list[dict], y: float):
    """How full each usage window got: the readings Codex logs (Claude Code doesn't log them)."""
    rows = [w for w in windows if w.get("peak") is not None][:3]
    if not rows or y > H - 80:
        return
    s.text(PAD, y, "HOW FULL YOUR WINDOWS GOT ON A TYPICAL DAY", 12, mono=True, ls=0.5)
    for i, w in enumerate(rows):
        ry = y + 16 + i * 34
        if ry + 24 > H - 30:
            break
        label = f"{w['source']} {w['window']}"
        s.text(PAD, ry + 17, label, 15, mono=True)
        bx, bw = PAD + 170, W - 2 * PAD - 230
        s.rect(bx, ry + 6, bw, 14, INK, r=7, opacity=0.15)
        s.rect(bx, ry + 6, bw * min(1.0, (w.get("typical_peak") or w["peak"]) / 100), 14, INK, r=7)
        s.text(W - PAD, ry + 17, f"{(w.get('typical_peak') or w['peak']):.0f}%", 15, 700, mono=True, anchor="end")



def style_slide(x: dict, n: int, total: int) -> Slide:
    st = x["style"]
    s = Slide(SKY, INK, n, total, "How you prompt")
    s.text(PAD, 160, "Your typical prompt is", 26, 500)
    words = st["median_words"] or 0
    big = f"{words:.0f} words." if words != 1 else "1 word."
    size = fit_size(big, 112, W - 2 * PAD)
    s.text(PAD - 4, 165 + size * 0.85, big, size, 800, ls=-size * 0.045)
    y = 175 + size * 0.85
    short = st["short_share"] or 0
    line = ("Half your prompts are five words or fewer. You think out loud and let the AI fill the gaps."
            if short >= 0.45 else "You write real briefs: context first, then the ask."
            if words >= 25 else "Short and to the point, with context when it matters.")
    y = s.para(PAD, y + 12, line, 20, W - 2 * PAD, lh=1.35, max_lines=3)
    ty = y + 18
    tw = (W - 2 * PAD - 10) / 2
    cells = [(_pct(st["lowercase_share"]), "ALL LOWERCASE"), (_pct(st["question_share"]), "ARE QUESTIONS"),
             (_pct(st["multi_ask_share"]), "SEVERAL ASKS IN ONE"), (num(x["words_typed"]), "WORDS TYPED")]
    for i, (v, k) in enumerate(cells):
        cx, cy = PAD + (i % 2) * (tw + 10), ty + (i // 2) * 84
        s.rect(cx + 1, cy + 1, tw - 2, 74, None, r=16, stroke=INK)
        s.text(cx + 16, cy + 38, v, 30, 800)
        s.text(cx + 16, cy + 60, k, 12, mono=True, ls=0.5)
    ay = ty + 186
    if st["asks"]:
        s.text(PAD, ay, "WHAT YOU ASK FOR MOST", 12, mono=True, ls=0.5)
        top = st["asks"][0]["count"]
        for i, a in enumerate(st["asks"]):
            ry = ay + 20 + i * 38
            s.text(PAD, ry + 17, a["verb"], 20, 800)
            s.rect(PAD + 96, ry + 4, W - 2 * PAD - 150, 16, INK, r=8, opacity=0.12)
            s.rect(PAD + 96, ry + 4, (W - 2 * PAD - 150) * a["count"] / top, 16, INK, r=8)
            s.text(W - PAD, ry + 17, num(a["count"]), 14, mono=True, anchor="end")
    cy = 790
    s.rect(PAD, cy, W - 2 * PAD, 130, INK, r=18)
    half = (W - 2 * PAD - 40) / 2
    s.text(PAD + 20, cy + 44, _pct(st["pushback_rate"]), 30, 800, fg=SKY)
    s.text(PAD + 20, cy + 66, f"PUSHBACK · {num(st['pushbacks'])}×", 12, fg=SKY, mono=True, ls=0.5)
    s.text(PAD + 20 + half, cy + 44, f"{num(st['interrupts'])}×", 30, 800, fg=SKY)
    s.text(PAD + 20 + half, cy + 66, "YOU HIT STOP", 12, fg=SKY, mono=True, ls=0.5)
    theme = st["top_theme"]
    theme = theme.replace(" ui", " UI") if theme else theme
    s.para(PAD + 20, cy + 80, f"Most of it was about {theme}." if theme else "You mostly let the AI run.", 16,
           W - 2 * PAD - 40, fg=SKY, max_lines=1)
    return s


def archetype_slide(x: dict, n: int, total: int) -> Slide:
    a, p = x["archetype"], x["period"]
    dim = "#8F7BC9"
    s = Slide(INK, LAV, n, total, "Your archetype")
    s.text(PAD, 160, f"{p['lead']}, you were", 26, 500, fg=dim)
    words = a["title"].split()
    lines = [" ".join(words[:2]), " ".join(words[2:])] if len(words) > 2 else words
    size = min(fit_size(line, 62, W - 2 * PAD) for line in lines)
    for i, line in enumerate(lines):
        s.text(PAD - 3, 168 + size * 0.88 + i * size * 0.95, line, size, 800, ls=-size * 0.04)
    y = 178 + size * 0.88 + (len(lines) - 1) * size * 0.95
    y = s.para(PAD, y + 8, " · ".join(a["facts"]).capitalize() + ".", 18, W - 2 * PAD, fg=dim, lh=1.4, max_lines=2)
    by = y + 22
    for i, (k, v, note) in enumerate(a["stats"]):
        ry = by + i * 27
        s.text(PAD, ry + 13, k, 14, fg=dim, mono=True)
        s.rect(PAD + 100, ry + 2, 178, 12, LAV, r=6, opacity=0.16)
        s.rect(PAD + 100, ry + 2, 178 * max(0.04, min(1.0, v)), 12, LAV, r=6)
        s.text(PAD + 292, ry + 13, note, 14, mono=True)
    ty = by + 27 * len(a["stats"]) + 14
    tw = (W - 2 * PAD - 10) / 2
    for i, (k, v) in enumerate([("SIGNATURE MOVE", f"“{a['signature_move']}”" if a["signature_move"] else "—"),
                                ("NEMESIS", a["nemesis"] or "none yet")]):
        cx = PAD + i * (tw + 10)
        s.rect(cx + 0.75, ty + 0.75, tw - 1.5, 70, None, r=14, stroke=LAV, sw=1.5)
        s.text(cx + 14, ty + 24, k, 12, fg=dim, mono=True, ls=0.5)
        s.text(cx + 14, ty + 54, v, 24, 800)
    ry = ty + 108
    if a["rules"]:
        s.text(PAD, ry, "HOW YOUR AI SHOULD WORK WITH YOU", 12, fg=dim, mono=True, ls=0.5)
        ry += 14
        for i, r in enumerate(a["rules"]):
            if ry > H - 100:
                break
            s.text(PAD, ry + 18, f"0{i + 1}", 14, fg=dim, mono=True)
            ry = s.para(PAD + 32, ry, r["rule"], 19, W - 2 * PAD - 32, 800, lh=1.25, max_lines=2)
            ry = s.para(PAD + 32, ry - 2, r["why"], 15, W - 2 * PAD - 32, fg=dim, lh=1.3, max_lines=2) + 12
    return s


def share_slide(x: dict, n: int, total: int) -> Slide:
    p, st = x["period"], x["style"]
    grey = "#57525F"
    s = Slide(PAPER, INK, n, total, "Share card")
    s.rect(PAD + 1.25, 108, W - 2 * PAD - 2.5, H - 108 - 40, None, r=26, stroke=INK, sw=2.5)
    ix, iw = PAD + 26, W - 2 * PAD - 52
    s.text(ix, 150, f"MY {p['tag'].upper()} IN AI" if p["days"] != 365 else f"MY {p['big']} IN AI", 12, fg=grey,
           mono=True, ls=0.5)
    title = x["archetype"]["title"] if st["enough_data"] else f"{_hours(x['hours'])} hours with AI"
    y = s.para(ix, 156, title, 44, iw, 800, lh=1.0, ls=-1.5, max_lines=2)
    c = x["chart"]
    _bars(s, ix, y + 22, iw, 96, [v for _, v in c["bars"]], INK, r=3, gap=None)
    labels = [lab for lab, _ in c["bars"]]
    if labels:
        s.text(ix, y + 136, labels[0].upper(), 11, fg=grey, mono=True)
        s.text(ix + iw, y + 136, labels[-1].upper(), 11, fg=grey, mono=True, anchor="end")
    gy = y + 176
    cells = [("HOURS", _hours(x["hours"])), ("SESSIONS", num(x["sessions"])), ("PROMPTS", num(x["prompts"])),
             ("TOKENS", num(x["tokens"])),
             ("STREAK", f"{x['longest_streak']} days") if p["days"] != 1 else ("LONGEST", dur(x["longest_session_minutes"])),
             ("ACTIVE DAYS", num(x["active_days"])), ("LIMITS HIT", f"{x['limits']['hits']}×"),
             ("PUSHBACK", _pct(st["pushback_rate"])),
             ("TYPICAL PROMPT", f"{st['median_words']:.0f} words" if st["median_words"] else "—")]
    cw = iw / 3
    for i, (k, v) in enumerate(cells):
        cx, cy = ix + (i % 3) * cw, gy + (i // 3) * 62
        s.text(cx, cy, v, 30, 800, ls=-0.5)
        s.text(cx, cy + 20, k, 11, fg=grey, mono=True, ls=0.5)
    ly = gy + 3 * 62 + 8
    s.rect(ix, ly, iw, 2, INK)
    lists = [("TOP TOOLS", [(t["source"], _pct(t["share"])) for t in x["tools"][:3]]),
             ("TOP ASKS", [(a["verb"], num(a["count"])) for a in st["asks"][:3]])]
    half = (iw - 22) / 2
    for j, (head, rows) in enumerate(lists):
        lx = ix + j * (half + 22)
        s.text(lx, ly + 32, head, 11, fg=grey, mono=True, ls=0.5)
        for i, (k, v) in enumerate(rows):
            s.text(lx, ly + 60 + i * 28, f"{i + 1}. {k}", 19, 800)
            s.text(lx + half, ly + 60 + i * 28, v, 13, mono=True, anchor="end")
    fact = x["fun_fact"] or ""
    if x["top_model"]:
        fact += f" Top model: {x['top_model']}."
    s.para(ix, ly + 150, fact.strip(), 17, iw, lh=1.35, max_lines=3)
    s.text(ix, H - 62, "uvx vibewrapped", 11, fg=grey, mono=True)
    s.text(ix + iw, H - 62, REPO, 11, fg=grey, mono=True, anchor="end")
    return s


def slides(x: dict) -> list[Slide]:
    plan = [intro, time_slide]
    if x["tools"]:
        plan.append(tools_slide)
    plan.append(limits_slide)
    if x["style"]["enough_data"]:
        plan += [style_slide, archetype_slide]
    plan.append(share_slide)
    return [make(x, i + 1, len(plan)) for i, make in enumerate(plan)]


# --- output ------------------------------------------------------------------------------------------------------

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
body{margin:0;background:#0b0a0e;color:#f6f3ee;font:15px -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif}
header{max-width:1180px;margin:0 auto;padding:28px 20px 8px;display:flex;flex-wrap:wrap;gap:12px 20px;
align-items:center;justify-content:space-between}
h1{margin:0;font-size:22px} h1 span{color:#b69cff} p{margin:4px 0 0;color:#a9a4b3}
main{max-width:1180px;margin:0 auto;padding:12px 20px 48px;display:grid;
grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:24px}
figure{margin:0;display:flex;flex-direction:column;gap:10px}
figure img{width:100%;height:auto;border-radius:14px;display:block}
.row{display:flex;flex-wrap:wrap;gap:8px}
button{font:inherit;font-size:14px;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid #3a3545;
background:#1b1921;color:#f6f3ee;cursor:pointer} button:hover{border-color:#b69cff}
button:disabled{opacity:.5;cursor:wait}
button.primary{background:#b69cff;color:#121016;border-color:#b69cff;font-weight:600}
#status{min-height:20px;color:#d4f25a;margin:0 20px 24px;text-align:center}
</style>
</head>
<body>
<header>
<div><h1><span>✦</span> __TITLE__</h1><p>__RANGE__ · nothing here names a project or quotes a prompt</p></div>
<div class="row"><button class="primary" type="button" id="video">Save video</button>
<button type="button" id="all">Save all as PNG</button></div>
</header>
<p id="status" role="status"></p>
<main>
__FIGURES__
</main>
<script>
const W = 1080, H = 1920;
const status = t => document.getElementById('status').textContent = t;
const load = src => { const i = new Image(); i.src = src; return i.decode().then(() => i); };
async function png(img) {
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  c.getContext('2d').drawImage(await load(img.src), 0, 0, W, H);
  return new Promise(r => c.toBlob(r, 'image/png'));
}
function save(blob, name) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
document.querySelectorAll('figure').forEach(f => {
  const img = f.querySelector('img'), name = f.dataset.name;
  f.querySelector('.save').onclick = async () => { save(await png(img), name); status('Saved ' + name); };
  f.querySelector('.copy').onclick = async () => {
    try { await navigator.clipboard.write([new ClipboardItem({'image/png': png(img)})]); status('Copied, paste it anywhere'); }
    catch (e) { status('Copy is blocked here; use Save instead'); }
  };
});
document.getElementById('all').onclick = async () => {
  for (const f of document.querySelectorAll('figure')) { save(await png(f.querySelector('img')), f.dataset.name); await new Promise(r => setTimeout(r, 300)); }
  status('Saved every slide');
};

// A story video: each slide holds with a slow zoom, then the next one slides up over it.
const ease = t => 1 - Math.pow(1 - t, 3);
function frame(ctx, slides, t, hold, move) {
  const per = hold + move, n = slides.length, i = Math.min(n - 1, Math.floor(t / per)), local = t - i * per;
  const zoom = k => 1 + 0.035 * Math.min(1, k);
  const draw = (img, y, scale, alpha) => {
    ctx.save(); ctx.globalAlpha = alpha; ctx.translate(W / 2, H / 2 + y); ctx.scale(scale, scale);
    ctx.drawImage(img, -W / 2, -H / 2, W, H); ctx.restore();
  };
  ctx.fillStyle = '#0b0a0e'; ctx.fillRect(0, 0, W, H);
  if (local > hold && i < n - 1) {
    const k = ease((local - hold) / move);
    draw(slides[i], -H * 0.25 * k, zoom(1) - 0.06 * k, 1 - 0.6 * k);
    draw(slides[i + 1], H * (1 - k), 1, 1);
  } else {
    draw(slides[i], 0, zoom(local / hold), 1);
  }
  const gap = 8, bw = (W - 64 - gap * (n - 1)) / n;  // story progress bars
  for (let j = 0; j < n; j++) {
    const done = j < i ? 1 : j > i ? 0 : Math.min(1, local / per);
    ctx.fillStyle = 'rgba(128,128,128,0.35)'; ctx.fillRect(32 + j * (bw + gap), 28, bw, 6);
    ctx.fillStyle = 'rgba(255,255,255,0.9)'; ctx.fillRect(32 + j * (bw + gap), 28, bw * done, 6);
  }
}
function pickType() {
  const types = ['video/mp4;codecs=avc1.42E01E', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'];
  return types.find(t => window.MediaRecorder && MediaRecorder.isTypeSupported(t));
}
async function recordVideo(opts = {}) {
  const hold = opts.hold ?? 2.4, move = opts.move ?? 0.55, fps = 30;
  const slides = await Promise.all([...document.querySelectorAll('figure img')].map(i => load(i.src)));
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  const ctx = c.getContext('2d'), type = pickType();
  if (!type) throw new Error('This browser cannot record video');
  const rec = new MediaRecorder(c.captureStream(fps), {mimeType: type, videoBitsPerSecond: 10_000_000});
  const chunks = []; rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  const stopped = new Promise(r => rec.onstop = r);
  const total = slides.length * (hold + move) - move + 0.6;
  frame(ctx, slides, 0, hold, move); rec.start(250);
  const t0 = performance.now();
  await new Promise(done => {
    const tick = () => {
      const t = (performance.now() - t0) / 1000;
      frame(ctx, slides, Math.min(t, total - 0.01), hold, move);
      if (opts.onProgress) opts.onProgress(t / total);
      t < total ? setTimeout(tick, 1000 / fps) : done();
    };
    tick();
  });
  rec.stop(); await stopped;
  return new Blob(chunks, {type: type.split(';')[0]});
}
document.getElementById('video').onclick = async e => {
  const b = e.currentTarget; b.disabled = true;
  try {
    const blob = await recordVideo({onProgress: p => status(`Recording the video… ${Math.round(p * 100)}% (keep this tab open)`)});
    save(blob, 'vibewrapped.' + (blob.type.includes('mp4') ? 'mp4' : 'webm'));
    status('Saved your video');
  } catch (err) { status(err.message); }
  b.disabled = false;
};
</script>
</body>
</html>
"""


def write(x: dict, out: Path) -> dict:
    """Write slide-N.svg files and index.html into `out`; returns the paths."""
    out.mkdir(parents=True, exist_ok=True)
    made = slides(x)
    figures, files = [], []
    for i, sl in enumerate(made, 1):
        name, svg = f"slide-{i}.svg", sl.svg()
        (out / name).write_text(svg, encoding="utf-8")
        files.append(str(out / name))
        # Embedded, not linked: browsers refuse to export a canvas drawn from a file:// image
        src = "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()
        figures.append(
            f'<figure data-name="vibewrapped-{i}.png"><img src="{src}" alt="{html.escape(sl.title)}" width="540" '
            f'height="960"><div class="row"><button type="button" class="save">Save PNG</button>'
            f'<button type="button" class="copy">Copy</button></div></figure>')
    title = f"Your {x['period']['tag']} in AI"
    page = (PAGE.replace("__TITLE__", html.escape(title)).replace("__RANGE__", html.escape(x["period"]["range"]))
            .replace("__FIGURES__", "\n".join(figures)))
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "story.json").write_text(json.dumps(x, indent=2, default=str), encoding="utf-8")
    return {"page": str(out / "index.html"), "slides": files}


def find_chrome() -> str | None:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave"):
        if found := shutil.which(name):
            return found
    return next((c for c in candidates if Path(c).exists()), None)


def to_png(svgs: list[str]) -> list[str]:
    """Render each SVG to a 1080×1920 PNG with a headless Chromium-family browser, if one is installed."""
    chrome = find_chrome()
    if not chrome:
        return []
    done = []
    with tempfile.TemporaryDirectory() as profile:
        for svg in svgs:
            target = svg[:-4] + ".png"
            cmd = [chrome, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                   f"--user-data-dir={profile}", "--window-size=1080,1920", "--force-device-scale-factor=1",
                   f"--screenshot={target}", Path(svg).as_uri()]
            try:
                subprocess.run(cmd, capture_output=True, timeout=60, check=False)
            except (OSError, subprocess.TimeoutExpired):
                continue
            if Path(target).exists():
                done.append(target)
    return done

"""`vibewrapped wrapped`: story slides for any period, as SVG (one per slide) plus an HTML page that saves PNGs.

Slides are plain SVG drawn with system fonts, so they render offline, in any browser, and turn into PNGs
without dependencies. Nothing in them names a project or quotes a prompt.
"""

from __future__ import annotations

import base64
import html
import http.server
import json
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path

from . import SITE, brand, typed
from .cards import archetype, signature_move
from .render import dur, num

W, H = 540, 960  # design units; files are drawn at 2x (1080×1920, the story format)
PAD = 44
# vibewrapped's look, the same as the terminal and the website: plain black with four soft colours.
# Every text pairing passes WCAG AA on both grounds.
INK, INK2, FOG, MUTED, LINE = "#000000", "#141414", "#F2F2F2", "#A3A3A3", "#2E2E2E"
SAGE, MIST, LILAC, APRICOT = brand.HEX
SANS = "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif"
MONO = "ui-monospace, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"
TOOL_NAMES = {"claude-code": "Claude Code", "codex": "Codex", "opencode": "OpenCode", "ollama": "Ollama",
              "lmstudio": "LM Studio", "history-only": "Claude Code"}


# --- the period, in words ----------------------------------------------------------------------------------------

def words_for(days: int | None, end: date, year: int | None = None) -> dict:
    """How the story names its period: a headline, a phrase for sentences, and a short tag.
    Only a calendar year is called by its number; the last 365 days are "the last 365 days"."""
    if year:
        phrase = "this year" if year == date.today().year else f"in {year}"
        return {"big": str(year), "phrase": phrase, "tag": "year", "lead": phrase.capitalize()}
    if days == 1:
        return {"big": end.strftime("%A"), "phrase": "today", "tag": "day", "lead": "Today"}
    named = {7: ("This week", "this week", "week"), 30: ("This month", "this month", "month")}
    if days in named:
        big, phrase, tag = named[days]
        return {"big": big, "phrase": phrase, "tag": tag, "lead": phrase.capitalize()}
    if days is None:
        return {"big": "All time", "phrase": "so far", "tag": "AI history", "lead": "So far"}
    return {"big": f"{days} days", "phrase": f"in the last {days} days", "tag": f"last {days} days",
            "lead": f"In the last {days} days"}


def covered_from(p: dict) -> str | None:
    """Where the period really starts: its first day, or the first day of the history when that is later."""
    start, first = p.get("start"), p.get("history_from")
    return first if start and first and first > start else start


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
        days = [start + timedelta(k) for k in range(n)]  # "%-d" is not a format Windows knows
        return [(f"{x:%a}" if n <= 7 else str(x.day), daily.get(x.isoformat(), 0)) for x in days], "day"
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
        "period": {**p, **words_for(p["days"], end, p.get("year")), "range": date_range(covered_from(p), p["end"])},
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
        "limits": {"hits": lim["hits_total"], "by_window": lim["hits"], "switched_tools": lim["switched_tools"],
                   "median_minutes_until_next_prompt": lim["median_minutes_until_next_prompt"],
                   "by_hour": lim["hits_by_hour"], "windows": lim["windows"], "context": lim["context"]},
        "style": {
            "enough_data": ok,
            "median_words": sig["writing"]["median_words"] if ok else None,
            "short_share": sig["writing"]["short_share"] if ok else None,
            "lowercase_share": sig["writing"]["lowercase_share"] if ok else None,
            "question_share": sig["writing"]["question_share"] if ok else None,
            "multi_ask_share": sig["writing"]["multi_ask_share"] if ok else None,
            "asks": sig.get("asks", [])[:5] if ok else [],
            # Stopped turns are logged events. Pushback is matched on keywords and not validated yet, so it stays
            # in `vibewrapped friction` and off anything made to be shared.
            "interrupts": fr["interrupts"],
        },
        "archetype": {"title": title, "facts": facts,
                      "signature_move": (signature_move(sig) or (None,))[0],
                      "signature_fact": (signature_move(sig) or (None, None))[1],
                      "nemesis": f"the {nemesis['window']} limit" if nemesis else None,
                      "stats": _stats(d, sig) if ok else [],
                      "rules": [{"rule": r.get("short") or _first_sentence(r["rule"]), "why": _why(r["why"])}
                                for r in [r for r in rules if not r.get("theme")][:3]]},
    }


def _stats(d: dict, sig: dict) -> list[tuple[str, float, str]]:
    r, w, j = sig["rhythm"], sig["writing"], sig["juggling"]
    focus = r.get("median_focus_block_min") or 0
    return [
        ("Endurance", d["longest_streak"] / 30, f"{d['longest_streak']}-day streak"),
        ("Focus", focus / 180, f"{dur(focus)} blocks"),
        ("Juggling", j["max_projects_per_day"] / 6, f"{j['max_projects_per_day']} projects a day"),
        ("Night owl", r["night_share"] / 0.5, f"{r['night_share']:.0%} after dark"),
        ("Brevity", 1 - min(1.0, w["median_words"] / 40), f"{w['median_words']:.0f}-word prompts"),
        ("Weekends", r["weekend_share"] / 0.4, f"{r['weekend_share']:.0%} on weekends"),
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
    def __init__(self, accent: str, n: int, total: int, title: str):
        # Slides alternate between black and near-black, so the video's transitions show; tiles take the other one.
        self.bg, self.tile = (INK, INK2) if n % 2 else (INK2, INK)
        self.fg, self.accent, self.title = FOG, accent, title
        self.parts: list[str] = []
        self.y = 0.0
        with self.anim("base"):
            self.parts += ['<g shape-rendering="crispEdges">', *brand.rects("vibewrapped", PAD, 64, 2.9, 5), "</g>"]

    @contextmanager
    def anim(self, kind: str, each: bool = False):
        """Group what is drawn inside and say how it enters in the video: base (static), count (number counts
        up), reveal (line slides up from behind a mask), type, pop, grow-y, grow-x, glow (a slow fade) or fade
        (the default for anything outside a group). With each=True every element enters on its own, staggered."""
        self.parts.append(f'<g data-a="{kind}"' + (' data-each="1"' if each else "") + ">")
        try:
            yield
        finally:
            self.parts.append("</g>")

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
    with s.anim("grow-y", each=True):
        for i, v in enumerate(values):
            bh = max(min_h, v / top * h) if v else min_h
            s.rect(x + i * (bw + gap), y + h - bh, bw, bh, hi if hi and v == top and v > 0 else fill,
                   r=min(r, bw / 2))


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
    s = Slide(APRICOT, n, total, f"Your {p['tag']} in AI")
    with s.anim("type"):
        s.text(PAD, 300, f"$ vibewrapped wrapped --{_flag(p['days'], p.get('year'))}", 17, fg=SAGE, mono=True)
    size = fit_size(p["big"], 184, W - 2 * PAD)
    if p.get("year"):  # the year in review is an occasion: a soft halo rises behind the year
        cx = PAD + min(_w(p["big"], size, 800, ls=-size * 0.035), W - 2 * PAD) / 2
        with s.anim("glow"):
            s.parts.append(
                f'<defs><radialGradient id="halo"><stop offset="0" stop-color="{APRICOT}" stop-opacity="0.34"/>'
                f'<stop offset="0.5" stop-color="{APRICOT}" stop-opacity="0.12"/>'
                f'<stop offset="1" stop-color="{APRICOT}" stop-opacity="0"/></radialGradient></defs>'
                f'<ellipse cx="{cx:.1f}" cy="{310 + size * 0.45:.1f}" rx="{size * 1.75:.1f}" ry="{size * 1.15:.1f}" '
                'fill="url(#halo)"/>')
    with s.anim("reveal"):
        s.text(PAD - 4, 310 + size * 0.82, p["big"], size, 800, fg=APRICOT, ls=-size * 0.035)
    y = 330 + size * 0.82
    for i, line in enumerate([f"Your {p['tag']}", "in AI,", "wrapped."]):
        with s.anim("reveal"):
            s.text(PAD, y + 50 + i * 54, line, 52, 800, ls=-1.5)
    by = 660
    bw = (W - 2 * PAD - 20) / 3
    with s.anim("pop", each=True):
        s.rect(PAD, by, bw, 120, SAGE, r=16)
        s.path(_pill_top(PAD + bw + 10, by, bw, 120), APRICOT)
        s.path(_round_tr(PAD + 2 * (bw + 10), by, bw, 120), MIST)
    s.text(PAD, 850, f"{_hours(x['hours'])} hours. {num(x['sessions'])} sessions.", 21)
    s.text(PAD, 880, p["range"], 15, fg=LILAC, mono=True)
    return s


def _flag(days: int | None, year: int | None = None) -> str:
    if year:
        return f"year {year}"
    return {1: "today", 7: "week", 30: "month", None: "all"}.get(days, f"days {days}")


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
    s = Slide(SAGE, n, total, "Hours with AI")
    s.text(PAD, 170, "You spent", 28, 500, fg=MUTED)
    big = _hours(x["hours"])
    size = fit_size(big, 180, W - 2 * PAD)
    with s.anim("count"):
        s.text(PAD - 6, 170 + size * 0.86, big, size, 800, fg=SAGE, ls=-size * 0.04)
    y = 190 + size * 0.86
    unit = "hour" if x["hours"] == 1 else "hours"
    with s.anim("reveal"):
        s.text(PAD, y + 44, f"{unit} at the keys", 42, 800, ls=-1)
    with s.anim("reveal"):
        s.text(PAD, y + 90, f"with AI {p['phrase']}.", 42, 800, ls=-1)
    cy = 560
    _bars(s, PAD, cy, W - 2 * PAD, 200, [v for _, v in c["bars"]], "#5E7A59", hi=SAGE)
    _ticks(s, PAD, cy + 222, W - 2 * PAD, [lab for lab, _ in c["bars"]], MUTED)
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
        with s.anim("pop"):
            s.rect(tx, 846, tw, 72, s.tile, r=16)
            s.text(tx + 20, 872, k, 12, fg=SAGE, mono=True, ls=0.5)
            s.text(tx + 20, 904, v, 24, 800, fg=FOG)
    return s


def tools_slide(x: dict, n: int, total: int) -> Slide:
    tools = x["tools"][:4]
    s = Slide(MIST, n, total, "Your tools")
    top = tools[0]
    s.text(PAD, 170, "Your ride-or-die", 28, 500, fg=MUTED)
    words = top["name"].split()
    size = fit_size(max(words, key=len), 84, W - 2 * PAD)
    for i, word in enumerate(words):
        with s.anim("reveal"):
            s.text(PAD - 3, 180 + size * 0.85 + i * size * 0.95, word, size, 800, fg=MIST, ls=-size * 0.035)
    y = 190 + size * 0.85 + (len(words) - 1) * size * 0.95
    sentence = f"{_pct(top['share'])} of your hours ran here."
    if len(tools) > 1:
        sentence += f" {tools[1]['name']} came second."
    if x["local_share"] >= 0.001:
        sentence += f" {_pct(x['local_share'])} of your tokens stayed on local models."
    y = s.para(PAD, y + 22, sentence, 21, W - 2 * PAD, lh=1.4)
    by = max(y + 34, 470)
    shades = [MIST, "#7F9BAE", "#647F92", "#4C6476"]
    for i, t in enumerate(tools):
        s.text(PAD, by + i * 58, t["source"], 16, mono=True)
        s.text(W - PAD, by + i * 58, _pct(t["share"]), 16, 700, mono=True, anchor="end")
        s.rect(PAD, by + i * 58 + 10, W - 2 * PAD, 20, FOG, r=10, opacity=0.08)
        with s.anim("grow-x"):
            s.rect(PAD, by + i * 58 + 10, (W - 2 * PAD) * t["share"] / tools[0]["share"], 20, shades[i], r=10)
    my = by + len(tools) * 58 + 30
    if x["models"] and my < 690:
        s.text(PAD, my, "TOP MODELS · SHARE OF CALLS", 12, fg=MUTED, mono=True, ls=0.5)
        for i, m in enumerate(x["models"]):
            if my + 28 + i * 30 > 750:
                break
            s.text(PAD, my + 30 + i * 30, m["model"], 19, 800)
            s.text(W - PAD, my + 30 + i * 30, _pct(m["share"]), 15, fg=MUTED, mono=True, anchor="end")
    cy = 770
    label = f"{num(x['tokens'])} TOKENS" + (f" · TOP MODEL {x['top_model']}" if x["top_model"] else "")
    fact = x["fun_fact"] or f"{num(x['prompts'])} prompts and {num(x['words_typed'])} words typed."
    with s.anim("pop"):
        s.rect(PAD, cy, W - 2 * PAD, 150, s.tile, r=20)
        s.para(PAD + 24, cy + 14, label, 12, W - 2 * PAD - 48, fg=MIST, mono=True, max_lines=2)
        s.para(PAD + 24, cy + 58, fact, 22, W - 2 * PAD - 48, 800, fg=FOG, lh=1.25, max_lines=3)
    return s


def limits_slide(x: dict, n: int, total: int) -> Slide:
    lim, p = x["limits"], x["period"]
    s = Slide(APRICOT, n, total, "Usage limits")
    hits = lim["hits"]
    s.text(PAD, 170, "You hit the wall" if hits else "Walls hit", 28, 500, fg=MUTED)
    big = f"{hits}×"
    with s.anim("count"):
        s.text(PAD - 6, 170 + 160, big, 180, 800, fg=APRICOT, ls=-7)
    if hits:
        back = lim["median_minutes_until_next_prompt"]  # the gap to the next prompt: it may hold a night's sleep, so it is not "waiting"
        tail = f"Typically back after {dur(back)}." if back else "And kept going."
        y = s.para(PAD, 350, tail, 40, W - 2 * PAD, 800, lh=1.05, ls=-1, max_lines=2)
        per_window = Counter()
        for h in lim["by_window"]:
            per_window[h["window"]] += h["count"]
        cells = [(f"{c}×", f"{w} limit") for w, c in per_window.most_common(3)]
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
        with s.anim("pop"):
            s.rect(cx, ty, cw, 84, s.tile, r=16)
            s.text(cx + 16, ty + 40, v, 30, 800, fg=FOG)
            s.para(cx + 16, ty + 50, k, 12, cw - 24, fg=APRICOT, mono=True, max_lines=2, lh=1.2)
    cy = ty + 130
    if hits:
        s.text(PAD, cy, "WHEN THE LIMITS HIT YOU", 12, fg=MUTED, mono=True, ls=0.5)
        _bars(s, PAD, cy + 16, W - 2 * PAD, 110, lim["by_hour"], "#9C7A5C", hi=APRICOT, gap=4, min_h=4, r=3)
        for i, lab in enumerate(["00", "06", "12", "18", "23"]):
            s.text(PAD + (W - 2 * PAD) * i / 4, cy + 150, lab, 12, fg=MUTED, mono=True,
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
    s.text(PAD, y, "HOW FULL YOUR WINDOWS GOT ON A TYPICAL DAY", 12, fg=MUTED, mono=True, ls=0.5)
    for i, w in enumerate(rows):
        ry = y + 16 + i * 34
        if ry + 24 > H - 30:
            break
        label = f"{w['source']} {w['window']}"
        s.text(PAD, ry + 17, label, 15, mono=True)
        bx, bw = PAD + 170, W - 2 * PAD - 230
        s.rect(bx, ry + 6, bw, 14, FOG, r=7, opacity=0.08)
        with s.anim("grow-x"):
            s.rect(bx, ry + 6, bw * min(1.0, (w.get("typical_peak") or w["peak"]) / 100), 14, s.accent, r=7)
        s.text(W - PAD, ry + 17, f"{(w.get('typical_peak') or w['peak']):.0f}%", 15, 700, mono=True, anchor="end")



def style_slide(x: dict, n: int, total: int) -> Slide:
    st = x["style"]
    s = Slide(LILAC, n, total, "How you prompt")
    s.text(PAD, 160, "Your typical prompt is", 26, 500, fg=MUTED)
    words = st["median_words"] or 0
    big = f"{words:.0f} words." if words != 1 else "1 word."
    size = fit_size(big, 112, W - 2 * PAD)
    with s.anim("count"):
        s.text(PAD - 4, 165 + size * 0.85, big, size, 800, fg=LILAC, ls=-size * 0.045)
    y = 175 + size * 0.85
    short = st["short_share"] or 0
    # What was counted, and nothing about why: prompt length says little about how someone thinks.
    line = f"{_pct(short)} of your prompts are five words or fewer." if st["short_share"] is not None else ""
    if words >= 25:
        line = f"A typical prompt of yours runs to a few sentences. {line}"
    y = s.para(PAD, y + 12, line, 20, W - 2 * PAD, lh=1.35, max_lines=3)
    ty = y + 18
    tw = (W - 2 * PAD - 10) / 2
    cells = [(_pct(st["lowercase_share"]), "ALL LOWERCASE"), (_pct(st["question_share"]), "ARE QUESTIONS"),
             (_pct(st["multi_ask_share"]), "SEVERAL ASKS IN ONE"), (num(x["words_typed"]), "WORDS TYPED")]
    for i, (v, k) in enumerate(cells):
        cx, cy = PAD + (i % 2) * (tw + 10), ty + (i // 2) * 84
        with s.anim("pop"):
            s.rect(cx, cy, tw, 76, s.tile, r=16)
            s.text(cx + 16, cy + 38, v, 30, 800)
            s.text(cx + 16, cy + 60, k, 12, fg=MUTED, mono=True, ls=0.5)
    ay = ty + 186
    if st["asks"]:
        s.text(PAD, ay, "WHAT YOU ASK FOR MOST", 12, fg=MUTED, mono=True, ls=0.5)
        top = st["asks"][0]["count"]
        for i, a in enumerate(st["asks"]):
            ry = ay + 20 + i * 38
            s.text(PAD, ry + 17, a["verb"], 20, 800)
            s.rect(PAD + 96, ry + 4, W - 2 * PAD - 150, 16, FOG, r=8, opacity=0.08)
            with s.anim("grow-x"):
                s.rect(PAD + 96, ry + 4, (W - 2 * PAD - 150) * a["count"] / top, 16, LILAC, r=8)
            s.text(W - PAD, ry + 17, num(a["count"]), 14, fg=MUTED, mono=True, anchor="end")
    cy = 790
    half = (W - 2 * PAD - 40) / 2
    per = st["interrupts"] / x["sessions"] if x["sessions"] else 0
    with s.anim("pop"):
        s.rect(PAD, cy, W - 2 * PAD, 130, LILAC, r=18)
        s.text(PAD + 20, cy + 44, f"{num(st['interrupts'])}×", 30, 800, fg=INK)
        s.text(PAD + 20, cy + 66, "YOU HIT STOP", 12, fg=INK, mono=True, ls=0.5)
        s.text(PAD + 20 + half, cy + 44, num(x["prompts"]), 30, 800, fg=INK)
        s.text(PAD + 20 + half, cy + 66, "PROMPTS", 12, fg=INK, mono=True, ls=0.5)
        s.para(PAD + 20, cy + 80, f"About {per:.1f} stops a session." if per >= 0.05 else "", 16,
               W - 2 * PAD - 40, fg=INK, max_lines=1)
    return s


def archetype_slide(x: dict, n: int, total: int) -> Slide:
    a, p = x["archetype"], x["period"]
    dim = MUTED
    s = Slide(SAGE, n, total, "Your archetype")
    s.text(PAD, 160, f"{p['lead']}, you were", 26, 500, fg=dim)
    words = a["title"].split()
    lines = [" ".join(words[:2]), " ".join(words[2:])] if len(words) > 2 else words
    size = min(fit_size(line, 62, W - 2 * PAD) for line in lines)
    for i, line in enumerate(lines):
        with s.anim("reveal"):
            s.text(PAD - 3, 168 + size * 0.88 + i * size * 0.95, line, size, 800, fg=SAGE, ls=-size * 0.04)
    y = 178 + size * 0.88 + (len(lines) - 1) * size * 0.95
    y = s.para(PAD, y + 8, " · ".join(a["facts"]).capitalize() + ".", 18, W - 2 * PAD, fg=dim, lh=1.4, max_lines=2)
    by = y + 22
    for i, (k, v, note) in enumerate(a["stats"]):
        ry = by + i * 27
        s.text(PAD, ry + 13, k, 14, fg=dim, mono=True)
        s.rect(PAD + 100, ry + 2, 178, 12, SAGE, r=6, opacity=0.18)
        with s.anim("grow-x"):
            s.rect(PAD + 100, ry + 2, 178 * max(0.04, min(1.0, v)), 12, SAGE, r=6)
        s.text(PAD + 292, ry + 13, note, 14, mono=True)
    ty = by + 27 * len(a["stats"]) + 14
    tw = (W - 2 * PAD - 10) / 2
    for i, (k, v) in enumerate([("SIGNATURE MOVE", a["signature_move"] or "—"), ("NEMESIS", a["nemesis"] or "none yet")]):
        cx = PAD + i * (tw + 10)
        with s.anim("pop"):
            s.rect(cx, ty, tw, 72, s.tile, r=14)
            s.text(cx + 14, ty + 24, k, 12, fg=dim, mono=True, ls=0.5)
            s.text(cx + 14, ty + 54, v, min(24, fit_size(v, 24, tw - 28)), 800)
    ry = ty + 108
    if a["rules"]:
        s.text(PAD, ry, "SUGGESTIONS FOR YOUR AI", 12, fg=dim, mono=True, ls=0.5)
        ry += 14
        for i, r in enumerate(a["rules"]):
            if ry > H - 100:
                break
            s.text(PAD, ry + 18, f"0{i + 1}", 14, fg=SAGE, mono=True)
            ry = s.para(PAD + 32, ry, r["rule"], 19, W - 2 * PAD - 32, 800, lh=1.25, max_lines=2)
            ry = s.para(PAD + 32, ry - 2, r["why"], 15, W - 2 * PAD - 32, fg=dim, lh=1.3, max_lines=2) + 12
    return s


def share_slide(x: dict, n: int, total: int) -> Slide:
    p, st = x["period"], x["style"]
    grey = MUTED
    s = Slide(SAGE, n, total, "Share card")
    with s.anim("base"):
        s.rect(PAD, 108, W - 2 * PAD, H - 108 - 40, s.tile, r=26)
    ix, iw = PAD + 26, W - 2 * PAD - 52
    s.text(ix, 150, f"MY {p['big']} IN AI" if p.get("year") else f"MY {p['tag'].upper()} IN AI", 12, fg=grey,
           mono=True, ls=0.5)
    title = x["archetype"]["title"] if st["enough_data"] else f"{_hours(x['hours'])} hours with AI"
    y = s.para(ix, 156, title, 44, iw, 800, lh=1.0, ls=-1.5, max_lines=2)
    c = x["chart"]
    _bars(s, ix, y + 22, iw, 96, [v for _, v in c["bars"]], SAGE, r=3, gap=None)
    labels = [lab for lab, _ in c["bars"]]
    if labels:
        s.text(ix, y + 136, labels[0].upper(), 11, fg=grey, mono=True)
        s.text(ix + iw, y + 136, labels[-1].upper(), 11, fg=grey, mono=True, anchor="end")
    gy = y + 176
    cells = [("HOURS", _hours(x["hours"])), ("SESSIONS", num(x["sessions"])), ("PROMPTS", num(x["prompts"])),
             ("TOKENS", num(x["tokens"])),
             ("STREAK", f"{x['longest_streak']} days") if p["days"] != 1 else ("LONGEST", dur(x["longest_session_minutes"])),
             ("ACTIVE DAYS", num(x["active_days"])), ("LIMITS HIT", f"{x['limits']['hits']}×"),
             ("TOOLS", str(len(x["tools"]))),
             ("TYPICAL PROMPT", f"{st['median_words']:.0f} words" if st["median_words"] else "—")]
    cw = iw / 3
    for i, (k, v) in enumerate(cells):
        cx, cy = ix + (i % 3) * cw, gy + (i // 3) * 62
        with s.anim("count"):
            s.text(cx, cy, v, 30, 800, ls=-0.5)
        s.text(cx, cy + 20, k, 11, fg=grey, mono=True, ls=0.5)
    ly = gy + 3 * 62 + 8
    s.rect(ix, ly, iw, 1.5, LINE)
    lists = [("TOP TOOLS", [(t["source"], _pct(t["share"])) for t in x["tools"][:3]]),
             ("TOP ASKS", [(a["verb"], num(a["count"])) for a in st["asks"][:3]])]
    half = (iw - 22) / 2
    for j, (head, rows) in enumerate(lists):
        lx = ix + j * (half + 22)
        s.text(lx, ly + 32, head, 11, fg=grey, mono=True, ls=0.5)
        for i, (k, v) in enumerate(rows):
            s.text(lx, ly + 60 + i * 28, f"{i + 1}. {k}", 19, 800)
            s.text(lx + half, ly + 60 + i * 28, v, 13, fg=grey, mono=True, anchor="end")
    fact = x["fun_fact"] or ""
    if x["top_model"]:
        fact += f" Top model: {x['top_model']}."
    s.para(ix, ly + 150, fact.strip(), 17, iw, lh=1.35, max_lines=3)
    s.text(ix, H - 62, "uvx vibewrapped", 11, fg=grey, mono=True)
    s.text(ix + iw, H - 62, SITE, 11, fg=grey, mono=True, anchor="end")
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
body{margin:0;background:#000000;color:#F2F2F2;font:15px -apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;
color-scheme:dark}
header{max-width:1180px;margin:0 auto;padding:28px 20px 8px;display:flex;flex-wrap:wrap;gap:12px 20px;
align-items:center;justify-content:space-between}
h1{margin:0;font-size:22px}
p{margin:4px 0 0;color:#A3A3A3}
main{max-width:1180px;margin:0 auto;padding:12px 20px 48px;display:grid;
grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:24px}
figure{margin:0;display:flex;flex-direction:column;gap:10px}
figure img{width:100%;height:auto;border-radius:14px;display:block;box-shadow:0 0 0 1px #2E2E2E}
.row{display:flex;flex-wrap:wrap;gap:8px}
:focus-visible{outline:3px solid #C9B4EC;outline-offset:2px}
button{font:inherit;font-size:14px;min-height:44px;padding:0 16px;border-radius:10px;border:1px solid #2E2E2E;
background:#141414;color:#F2F2F2;cursor:pointer} button:hover{border-color:#A3A3A3}
button:disabled{opacity:.5;cursor:wait}
button.primary{background:#A8C3A0;color:#000000;border-color:#A8C3A0;font-weight:600}
button.primary:hover{background:#BDD3B5;border-color:#BDD3B5}
#status{min-height:20px;color:#A8C3A0;margin:0 20px 24px;text-align:center}
dialog{background:#141414;color:#F2F2F2;border:1px solid #2E2E2E;border-radius:18px;padding:0}
dialog::backdrop{background:rgba(0,0,0,.86)}
#player{max-width:none;max-height:none;width:100vw;height:100vh;border:0;border-radius:0;background:transparent;
display:none;align-items:center;justify-content:center;flex-direction:column;gap:14px}
#player[open]{display:flex}
#player canvas{width:auto;height:auto;max-width:calc(100vw - 32px);max-height:84vh;border-radius:16px;
background:#000000}
select{font:inherit;font-size:14px;min-height:44px;padding:0 12px;border-radius:10px;border:1px solid #2E2E2E;
background:#141414;color:#F2F2F2}
#share{width:min(440px,calc(100vw - 32px));padding:22px}
#share h2{margin:0 0 4px;font-size:19px} #share p{font-size:14px;margin:0 0 16px}
#share .grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
#share .grid button{width:100%}
#share textarea{width:100%;box-sizing:border-box;margin:14px 0 10px;min-height:92px;font:inherit;font-size:14px;
color:#F2F2F2;background:#000000;border:1px solid #2E2E2E;border-radius:10px;padding:10px}
.note{background:#141414;border-bottom:1px solid #2E2E2E;padding:12px 20px;text-align:center;color:#F2F2F2;margin:0}
.note b{color:#F0B27E} a{color:#C9B4EC}
footer{max-width:1180px;margin:0 auto;padding:0 20px 56px;color:#A3A3A3;line-height:1.6}
footer strong{color:#F2F2F2} code{font:14px ui-monospace,SFMono-Regular,Menlo,monospace;color:#A8C3A0;
background:#141414;border:1px solid #2E2E2E;border-radius:6px;padding:2px 6px;white-space:nowrap}
.demo #shareBtn{display:none}
@media (prefers-reduced-motion:reduce){*{scroll-behavior:auto}}
</style>
</head>
<body__BODY__>
__NOTE__<header>
<div><h1>__TITLE__</h1><p>__RANGE__ · nothing here names a project or quotes a prompt</p></div>
<div class="row"><button class="primary" type="button" id="play">▶ Play</button>
<select id="fmt" aria-label="Video format"><option value="story">Story 9:16</option>
<option value="square">Square 1:1</option><option value="wide">Wide 16:9</option></select>
<button type="button" id="video">Save video</button>
<button type="button" id="shareBtn">Share</button>
<button type="button" id="all">Save all as PNG</button></div>
</header>
<p id="status" role="status"></p>
<main>
__FIGURES__
</main>
<footer>__NEXT__</footer>
<dialog id="player" aria-label="Story preview">
<canvas width="1080" height="1920"></canvas>
<div class="row"><button type="button" id="replay">Replay</button><button type="button" id="close">Close</button></div>
</dialog>
<dialog id="share" aria-labelledby="shareTitle">
<h2 id="shareTitle">Share your wrapped</h2>
<p>Text posts open with this caption and the share card copied, so you can paste it in. Instagram and
TikTok take the video: on a phone it opens the share sheet, on a computer it saves the file to upload.</p>
<div class="grid">
<button type="button" data-to="x">X</button><button type="button" data-to="instagram">Instagram</button>
<button type="button" data-to="tiktok">TikTok</button><button type="button" data-to="threads">Threads</button>
<button type="button" data-to="bluesky">Bluesky</button><button type="button" data-to="linkedin">LinkedIn</button>
<button type="button" data-to="native" id="native" hidden>More…</button><button type="button" data-to="copy">Copy caption</button>
</div>
<textarea id="caption" aria-label="Caption"></textarea>
<div class="row"><button type="button" id="shareClose">Done</button></div>
</dialog>
<script>
const W = 1080, H = 1920, DW = 540, DH = 960, S = W / DW;
const SHARE = __SHARE__;
const status = t => document.getElementById('status').textContent = t;
const load = src => { const i = new Image(); i.src = src; return i.decode().then(() => i); };
const figures = [...document.querySelectorAll('figure')];
async function png(img) {
  const c = document.createElement('canvas'); c.width = W; c.height = H;
  c.getContext('2d').drawImage(await load(img.src), 0, 0, W, H);
  return new Promise(r => c.toBlob(r, 'image/png'));
}
function save(blob, name) {
  const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
figures.forEach(f => {
  const img = f.querySelector('img'), name = f.dataset.name;
  f.querySelector('.save').onclick = async () => { save(await png(img), name); status('Saved ' + name); };
  f.querySelector('.copy').onclick = async () => {
    try { await navigator.clipboard.write([new ClipboardItem({'image/png': png(img)})]); status('Copied, paste it anywhere'); }
    catch (e) { status('Copy is blocked here; use Save instead'); }
  };
});
document.getElementById('all').onclick = async () => {
  for (const f of figures) { save(await png(f.querySelector('img')), f.dataset.name); await new Promise(r => setTimeout(r, 300)); }
  status('Saved every slide');
};

// --- The story video -------------------------------------------------------------------------------------------
// Each slide is split into layers from its SVG groups (data-a says how a group enters). The background panel
// slides or wipes in, then the elements arrive top to bottom: big numbers count up, headlines rise from behind a
// mask, tiles pop with a spring, bars grow. Before the next slide, everything lifts away.
const clamp = t => Math.max(0, Math.min(1, t));
const E = {
  out: t => 1 - Math.pow(1 - t, 3),
  expo: t => t >= 1 ? 1 : 1 - Math.pow(2, -10 * t),
  back: t => { const c = 1.7; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); },
  inout: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2,
};
const DUR = {fade: .5, glow: 1.8, reveal: .7, type: .8, pop: .6, 'grow-y': .75, 'grow-x': .9, count: 1.4};
const TR = 0.6;  // slide transition, seconds
const PAD = 5;
const ser = new XMLSerializer();
const svgOf = (els, x, y, w, h) => 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${x} ${y} ${w} ${h}" width="${w * S}" height="${h * S}">` +
  els.map(e => ser.serializeToString(e)).join('') + '</svg>');
const decode = src => { const b = atob(src.split(',')[1]); return new TextDecoder().decode(Uint8Array.from(b, c => c.charCodeAt(0))); };

async function scene(src) {
  const svg = new DOMParser().parseFromString(decode(src), 'image/svg+xml').documentElement;
  const box = document.createElement('div');
  box.style.cssText = 'position:absolute;left:-10000px;top:0;width:540px;height:960px;visibility:hidden';
  const live = document.importNode(svg, true);
  live.setAttribute('width', DW); live.setAttribute('height', DH);
  box.appendChild(live); document.body.appendChild(box);
  const sc = {bg: '#000', base: [], items: []};
  const add = (els, kind, k = 0, n = 1, groupY = null) => {
    const b = els.map(e => e.getBBox()).reduce((a, r) => ({
      x: Math.min(a.x, r.x), y: Math.min(a.y, r.y), r: Math.max(a.r, r.x + r.width), b: Math.max(a.b, r.y + r.height)
    }), {x: 1e9, y: 1e9, r: -1e9, b: -1e9});
    const it = {kind, x: b.x - PAD, y: b.y - PAD, w: b.r - b.x + 2 * PAD, h: b.b - b.y + 2 * PAD, els};
    const top = groupY ?? b.y;
    it.delay = 0.3 + 0.85 * clamp((top - 110) / 780) + 0.12 * clamp(b.x / DW) + k * Math.min(0.045, 0.6 / n);
    if (kind === 'glow') it.delay += 0.6;  // blooms once the year has landed, not before anything is on screen
    it.order = clamp(b.y / DH);
    const t = els.length === 1 && els[0].tagName === 'text' ? els[0] : els[0].querySelector?.('text');
    if (kind === 'type') it.chars = (t?.textContent || 'x').length;
    if (kind === 'count') {
      if (!t || (els[0].querySelectorAll && els[0].querySelectorAll('text').length > 1)) it.kind = 'fade';
      else {
        const a = n => t.getAttribute(n);
        const m = /(\\d[\\d,]*(?:\\.\\d+)?)/.exec(t.textContent);
        it.text = {x: +a('x'), y: +a('y'), size: +a('font-size'), weight: a('font-weight') || 400, family: a('font-family'),
          fill: a('fill'), anchor: a('text-anchor') || 'start', ls: +(a('letter-spacing') || 0), alpha: +(a('opacity') || 1),
          full: t.textContent, m};
      }
    }
    sc.items.push(it);
  };
  for (const el of [...live.children]) {
    const kind = el.getAttribute('data-a');
    if (el.tagName === 'title') continue;
    if (el.tagName === 'rect' && !sc.items.length && sc.bg === '#000') { sc.bg = el.getAttribute('fill'); continue; }
    if (kind === 'base') { sc.base.push(el); continue; }
    if (kind && el.getAttribute('data-each')) {
      const kids = [...el.children], gy = el.getBBox().y;
      kids.forEach((c, k) => add([c], kind, k, kids.length, gy));
    } else add([el], kind || 'fade');
  }
  if (sc.base.length) sc.baseImg = await load(svgOf(sc.base, 0, 0, DW, DH));
  await Promise.all(sc.items.map(async it => { if (it.kind !== 'count') it.img = await load(svgOf(it.els, it.x, it.y, it.w, it.h)); }));
  sc.items.forEach(it => delete it.els);
  box.remove();
  const timed = sc.items.filter(it => it.kind !== 'glow');  // a glow finishes in the hold; it doesn't lengthen the slide
  sc.dur = Math.max(3.4, Math.max(...timed.map(it => it.delay + DUR[it.kind]), 0) + 1.9);
  return sc;
}

function countText(t, e) {
  if (e >= 1 || !t.m) return t.full;
  const s = t.m[1], dec = (s.split('.')[1] || '').length, v = parseFloat(s.replace(/,/g, '')) * e;
  const out = s.includes(',') ? v.toLocaleString('en-US', {minimumFractionDigits: dec, maximumFractionDigits: dec}) : v.toFixed(dec);
  return t.full.slice(0, t.m.index) + out + t.full.slice(t.m.index + s.length);
}

function drawItem(ctx, it, u, exit) {
  const p = clamp((u - it.delay) / DUR[it.kind]);
  if (p <= 0) return;
  const ex = exit ? E.inout(clamp(exit * 1.6 - it.order * 0.6)) : 0;
  if (ex >= 1) return;
  const {x, y, w, h} = it;
  ctx.save();
  ctx.globalAlpha = 1 - ex;
  if (it.kind !== 'glow') ctx.translate(0, -70 * ex);  // a moving soft gradient turns blocky in the video
  switch (it.kind) {
    case 'reveal': {
      ctx.beginPath(); ctx.rect(x - 40, y - 20, w + 80, h + 20); ctx.clip();
      ctx.drawImage(it.img, x, y + h * 1.1 * (1 - E.expo(p)), w, h); break;
    }
    case 'type': {
      const k = Math.ceil(p * it.chars) / it.chars;
      ctx.beginPath(); ctx.rect(x, y, w * k, h); ctx.clip(); ctx.drawImage(it.img, x, y, w, h); break;
    }
    case 'pop': {
      const k = 0.55 + 0.45 * E.back(p);
      ctx.globalAlpha *= clamp(p * 3); ctx.translate(x + w / 2, y + h / 2); ctx.scale(k, k);
      ctx.drawImage(it.img, -w / 2, -h / 2, w, h); break;
    }
    case 'grow-y': {
      ctx.translate(x, y + h); ctx.scale(1, Math.max(0.001, E.back(p))); ctx.drawImage(it.img, 0, -h, w, h); break;
    }
    case 'grow-x': {
      ctx.beginPath(); ctx.rect(x, y, w * E.expo(p), h); ctx.clip(); ctx.drawImage(it.img, x, y, w, h); break;
    }
    case 'count': {
      const t = it.text;
      ctx.globalAlpha *= clamp(p * 4) * t.alpha; ctx.translate(0, 24 * (1 - E.out(p)));
      ctx.font = `${t.weight} ${t.size}px ${t.family}`; ctx.fillStyle = t.fill; ctx.textBaseline = 'alphabetic';
      ctx.textAlign = t.anchor === 'end' ? 'right' : t.anchor === 'middle' ? 'center' : 'left';
      if ('letterSpacing' in ctx) ctx.letterSpacing = t.ls + 'px';
      ctx.fillText(countText(t, E.expo(p)), t.x, t.y);
      if ('letterSpacing' in ctx) ctx.letterSpacing = '0px';
      break;
    }
    default: {
      const k = E.out(p); ctx.globalAlpha *= k; ctx.drawImage(it.img, x, y + 18 * (1 - k), w, h);
    }
  }
  ctx.restore();
}

function drawScene(ctx, sc, u, exit) {
  ctx.fillStyle = sc.bg; ctx.fillRect(0, 0, DW, DH);
  if (sc.baseImg) ctx.drawImage(sc.baseImg, 0, 0, DW, DH);
  for (const it of sc.items) drawItem(ctx, it, u, exit);
}

function timeline(scenes) {
  const starts = []; let t = 0;
  scenes.forEach((sc, i) => { starts.push(t); t += sc.dur + (i === scenes.length - 1 ? 1.2 : 0); });
  return {starts, total: t};
}

function frame(ctx, scenes, tl, t) {
  const {starts} = tl, n = scenes.length;
  let i = n - 1; while (i > 0 && t < starts[i]) i--;
  const u = t - starts[i], next = starts[i + 1];
  const exitOf = j => starts[j + 1] === undefined ? 0 : clamp((t - (starts[j + 1] - 0.35)) / 0.7);
  ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.fillStyle = '#000000'; ctx.fillRect(0, 0, W, H);
  ctx.setTransform(S, 0, 0, S, 0, 0);
  if (i > 0 && u < TR) {
    drawScene(ctx, scenes[i - 1], t - starts[i - 1], exitOf(i - 1));
    const k = E.inout(clamp(u / TR));
    ctx.save();
    if (i % 2) ctx.translate(0, DH * (1 - k));  // panel rises from the bottom
    else { ctx.beginPath(); ctx.arc(DW / 2, DH * 0.9, k * Math.hypot(DW, DH), 0, Math.PI * 2); ctx.clip(); }  // circle wipe
    drawScene(ctx, scenes[i], u, 0);
    ctx.restore();
  } else drawScene(ctx, scenes[i], u, next === undefined ? 0 : exitOf(i));
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const gap = 8, bw = (W - 64 - gap * (n - 1)) / n;  // story progress bars
  for (let j = 0; j < n; j++) {
    const done = j < i ? 1 : j > i ? 0 : clamp(u / scenes[i].dur);
    const ink = light(scenes[i].bg) ? '0,0,0' : '242,242,242';
    ctx.fillStyle = `rgba(${ink},0.25)`; ctx.fillRect(32 + j * (bw + gap), 28, bw, 6);
    ctx.fillStyle = `rgba(${ink},0.92)`; ctx.fillRect(32 + j * (bw + gap), 28, bw * done, 6);
  }
}

// Square and wide: the slides sit side by side like a carousel; each one springs to the centre when its
// turn comes, and the background takes on its colour.
const FORMATS = {story: [1080, 1920], square: [1080, 1080], wide: [1920, 1080]};
const MONO = "ui-monospace, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace";
const spring = t => t >= 1 ? 1 : 1 - Math.exp(-7 * t) * Math.cos(10 * t);
const rgb = h => { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; };
const light = h => { const [r, g, b] = rgb(h); return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140; };
const tint = (a, b, k) => {
  const x = rgb(a), y = rgb(b), base = [32, 32, 32];
  return 'rgb(' + base.map((v, c) => Math.round(v + 0.22 * ((x[c] + (y[c] - x[c]) * k) - v))).join(',') + ')';
};
function frameCarousel(ctx, scenes, tl, t) {
  const cw = ctx.canvas.width, ch = ctx.canvas.height, {starts} = tl, n = scenes.length;
  let i = n - 1; while (i > 0 && t < starts[i]) i--;
  const u = t - starts[i], pos = i > 0 && u < TR ? i - 1 + spring(clamp(u / TR)) : i;
  const top = Math.round(ch * 0.08), cardH = ch * 0.76, sc = cardH / DH, cardW = DW * sc, gap = cardW * 0.09;
  const lo = Math.max(0, Math.min(n - 1, Math.floor(pos))), hi = Math.min(n - 1, lo + 1);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = tint(scenes[lo].bg, scenes[hi].bg, clamp(pos - lo)); ctx.fillRect(0, 0, cw, ch);
  for (let j = 0; j < n; j++) {
    const x = cw / 2 - cardW / 2 + (j - pos) * (cardW + gap);
    if (x > cw || x + cardW < 0) continue;
    ctx.setTransform(sc, 0, 0, sc, x, top);
    ctx.save(); ctx.beginPath();
    if (ctx.roundRect) ctx.roundRect(0, 0, DW, DH, 22); else ctx.rect(0, 0, DW, DH);
    ctx.clip();
    drawScene(ctx, scenes[j], j < i ? 99 : j === i ? u : 0, 0);
    const dim = Math.min(0.62, Math.abs(j - pos) * 0.62);
    if (dim > 0.01) { ctx.fillStyle = `rgba(32,32,32,${dim})`; ctx.fillRect(0, 0, DW, DH); }
    ctx.restore();
  }
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  const bx = cw / 2 - cardW / 2, gp = 6, bw = (cardW - gp * (n - 1)) / n, by = top - ch * 0.035;
  for (let j = 0; j < n; j++) {
    const done = j < i ? 1 : j > i ? 0 : clamp(u / scenes[i].dur);
    ctx.fillStyle = 'rgba(242,242,242,0.25)'; ctx.fillRect(bx + j * (bw + gp), by, bw, 5);
    ctx.fillStyle = 'rgba(242,242,242,0.92)'; ctx.fillRect(bx + j * (bw + gp), by, bw * done, 5);
  }
  const fs = Math.round(ch * 0.03);
  ctx.textAlign = 'center'; ctx.textBaseline = 'alphabetic';
  ctx.font = `600 ${fs}px ${MONO}`; ctx.fillStyle = '#A8C3A0';
  ctx.fillText('$ uvx vibewrapped wrapped', cw / 2, top + cardH + ch * 0.075);
  ctx.font = `400 ${Math.round(fs * 0.72)}px ${MONO}`; ctx.fillStyle = 'rgba(242,242,242,0.7)';
  ctx.fillText(SHARE.repo, cw / 2, top + cardH + ch * 0.12);
}

let scenesP;
const scenes = () => scenesP ??= Promise.all(figures.map(f => scene(f.querySelector('img').src)));

// Plays the story on a canvas in real time; resolves when it ends or `stop()` returns true.
async function play(canvas, {onProgress, stop} = {}) {
  const sc = await scenes(), tl = timeline(sc), ctx = canvas.getContext('2d');
  const draw = canvas.width === W && canvas.height === H ? frame : frameCarousel;
  const t0 = performance.now();
  await new Promise(done => {
    const tick = () => {
      const t = (performance.now() - t0) / 1000;
      draw(ctx, sc, tl, Math.min(t, tl.total - 0.001));
      if (onProgress) onProgress(Math.min(1, t / tl.total));
      if (t >= tl.total || (stop && stop())) return done();
      setTimeout(tick, 1000 / 30);  // timers keep running when the tab is in the background; rAF would not
    };
    tick();
  });
}

function pickType() {
  const types = ['video/mp4;codecs=avc1.42E01E', 'video/mp4', 'video/webm;codecs=vp9', 'video/webm'];
  return types.find(t => window.MediaRecorder && MediaRecorder.isTypeSupported(t));
}
async function recordVideo(opts = {}) {
  await scenes();
  const c = document.createElement('canvas'); [c.width, c.height] = FORMATS[opts.format || 'story'];
  const type = pickType();
  if (!type) throw new Error('This browser cannot record video');
  const rec = new MediaRecorder(c.captureStream(30), {mimeType: type, videoBitsPerSecond: 12_000_000});
  const chunks = []; rec.ondataavailable = e => e.data.size && chunks.push(e.data);
  const stopped = new Promise(r => rec.onstop = r);
  rec.start(250);
  await play(c, opts);
  await new Promise(r => setTimeout(r, 200));
  rec.stop(); await stopped;
  return new Blob(chunks, {type: type.split(';')[0]});
}
const fmt = document.getElementById('fmt'), videos = {};
const video = (f = fmt.value) => videos[f] ??= recordVideo({format: f,
  onProgress: p => status(`Making the video… ${Math.round(p * 100)}% (keep this tab open)`)})
  .then(b => (b.format = f, b)).catch(e => { delete videos[f]; throw e; });
const videoName = b => 'vibewrapped' + (b.format && b.format !== 'story' ? '-' + b.format : '') + '.' +
  (b.type.includes('mp4') ? 'mp4' : 'webm');

document.getElementById('video').onclick = async e => {
  const b = e.currentTarget; b.disabled = true;
  try { const blob = await video(); save(blob, videoName(blob)); status('Saved your video'); }
  catch (err) { status(err.message); }
  b.disabled = false;
};

const player = document.getElementById('player'), pc = player.querySelector('canvas');
let run = 0;
const startPlay = () => {
  [pc.width, pc.height] = FORMATS[fmt.value];
  const me = ++run; play(pc, {stop: () => me !== run || !player.open});
};
document.getElementById('play').onclick = () => { player.showModal(); startPlay(); };
document.getElementById('replay').onclick = startPlay;
document.getElementById('close').onclick = () => player.close();
player.onclick = e => { if (e.target === player) player.close(); };

// --- Sharing ---------------------------------------------------------------------------------------------------
const share = document.getElementById('share'), caption = document.getElementById('caption');
caption.value = SHARE.text;
const cardImg = () => figures[figures.length - 1].querySelector('img');
const INTENT = {
  x: t => 'https://x.com/intent/tweet?text=' + encodeURIComponent(t),
  threads: t => 'https://www.threads.net/intent/post?text=' + encodeURIComponent(t),
  bluesky: t => 'https://bsky.app/intent/compose?text=' + encodeURIComponent(t),
  linkedin: t => 'https://www.linkedin.com/feed/?shareActive=true&text=' + encodeURIComponent(t),
};
const UPLOAD = {instagram: 'https://www.instagram.com/', tiktok: 'https://www.tiktok.com/upload'};
const canShareFiles = f => navigator.canShare && navigator.canShare({files: [f]});
if (navigator.share) document.getElementById('native').hidden = false;
document.getElementById('shareBtn').onclick = () => share.showModal();
document.getElementById('shareClose').onclick = () => share.close();
share.querySelectorAll('[data-to]').forEach(b => b.onclick = async () => {
  const to = b.dataset.to, text = caption.value;
  try {
    if (to === 'copy') { await navigator.clipboard.writeText(text); status('Caption copied'); return; }
    if (INTENT[to]) {
      const win = window.open(INTENT[to](text), '_blank', 'noopener');
      try { await navigator.clipboard.write([new ClipboardItem({'image/png': png(cardImg())})]); status('Share card copied: paste it into the post'); }
      catch (e) { status('Opened the post. Attach a slide you saved with Save PNG'); }
      if (!win) status('Your browser blocked the new tab; allow pop-ups for this page');
      return;
    }
    share.close();
    const blob = await video(to === 'native' ? fmt.value : 'story');
    const file = new File([blob], videoName(blob), {type: blob.type});
    if (canShareFiles(file)) { await navigator.share({files: [file], text}); status('Shared'); return; }
    if (to === 'native') {
      const card = new File([await png(cardImg())], 'vibewrapped.png', {type: 'image/png'});
      if (canShareFiles(card)) await navigator.share({files: [card], text}); else await navigator.share({text});
      status('Shared'); return;
    }
    save(blob, videoName(blob));
    await navigator.clipboard.writeText(text).catch(() => {});
    window.open(UPLOAD[to], '_blank', 'noopener');
    status(`Video saved and caption copied. Upload it on ${to === 'tiktok' ? 'TikTok' : 'Instagram'} as a Story or Reel (it is already 9:16).`);
  } catch (err) { if (err.name !== 'AbortError') status(err.message); }
});

// `vibewrapped wrapped --video` serves this page locally and opens it in a headless browser with #record:
// record once, hand the file back to the command, done.
const rec = /^#record(?:=(story|square|wide))?$/.exec(location.hash);
if (rec && location.protocol.startsWith('http')) {
  recordVideo({format: rec[1] || 'story'}).then(b => fetch('/video', {method: 'POST', headers: {'Content-Type': b.type}, body: b}))
    .then(() => document.title = 'recorded', e => fetch('/error', {method: 'POST', body: String(e)}));
}
</script>
</body>
</html>
"""


def share_text(x: dict) -> str:
    """The caption the page prefills for posts: numbers only, never a project or a prompt."""
    p = x["period"]
    what = p["big"] if p.get("year") else p["tag"]
    line = f"My {what} in AI: {_hours(x['hours'])} hours, {num(x['prompts'])} prompts"
    hits = x["limits"]["hits"]
    line += f", and I hit the usage limit {hits}×." if hits else "."
    if x["style"]["enough_data"]:
        line += f" Apparently I'm {x['archetype']['title']}."
    return f"{line}\n\nMade with vibewrapped: https://{SITE} #vibewrapped"


NOTE = (f'<p class="note"><b>Made-up data.</b> This is the page vibewrapped builds from your own history, on your '
        f'computer. <a href="https://{SITE}/">What is vibewrapped?</a></p>\n')
NEXT = ("<strong>Next:</strong> the archetype slide ends with suggestions for your AI. Keep the ones you agree "
        "with in a HUMAN.md any AI can read: <code>vibewrapped human</code>")
NEXT_DEMO = ("<strong>Make your own:</strong> <code>uvx vibewrapped</code> reads the history your AI coding tools "
             "already keep on your computer. Nothing is uploaded. Then <code>uvx vibewrapped human</code> turns what "
             "it found into a HUMAN.md any AI can read.")


def write(x: dict, out: Path, demo: bool = False) -> dict:
    """Write slide-N.svg files and index.html into `out`; returns the paths. A page of made-up data says so."""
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
    title = f"{'A made-up' if demo else 'Your'} {x['period']['tag']} in AI"
    share = json.dumps({"text": share_text(x), "repo": SITE}).replace("</", "<\\/")
    page = (PAGE.replace("__TITLE__", html.escape(title)).replace("__RANGE__", html.escape(x["period"]["range"]))
            .replace("__BODY__", ' class="demo"' if demo else "").replace("__NOTE__", NOTE if demo else "")
            .replace("__NEXT__", NEXT_DEMO if demo else typed(NEXT))
            .replace("__SHARE__", share).replace("__FIGURES__", "\n".join(figures)))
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


def to_video(out: Path, fmt: str = "story", timeout: float = 240) -> str | None:
    """Record the animated story with the page's own recorder in a headless browser, then, if ffmpeg is
    installed, re-encode it as H.264 MP4 at a steady 30 fps (what Instagram, TikTok and X accept).
    Returns the video's path, or None without a browser."""
    final = out / ("vibewrapped.mp4" if fmt == "story" else f"vibewrapped-{fmt}.mp4")
    return record_page(out, f"index.html#record={fmt}", final, timeout)


def record_page(folder: Path, page: str, final: Path, timeout: float = 240) -> str | None:
    """Open `page` from `folder` in a headless browser and wait for it to POST a recorded video to /video.

    The folder is served from 127.0.0.1 only, for the seconds this takes: the browser needs http:// to hand
    the file back. Saves to `final` (H.264 MP4 if ffmpeg is installed) and returns its path, or None."""
    chrome = find_chrome()
    if not chrome:
        return None
    got: dict[str, tuple[str, bytes]] = {}
    done = threading.Event()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(folder), **k)

        def log_message(self, format, *args):  # noqa: A002 - the base class's name
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            got[self.path] = (self.headers.get("Content-Type") or "", body)
            self.send_response(204)
            self.end_headers()
            done.set()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/{page}"
    try:
        with tempfile.TemporaryDirectory() as profile:
            cmd = [chrome, "--headless=new", "--no-first-run", "--hide-scrollbars", f"--user-data-dir={profile}",
                   "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                   "--disable-backgrounding-occluded-windows", "--window-size=540,960", url]
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                done.wait(timeout)
            finally:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
    finally:
        server.shutdown()
        server.server_close()
    if "/video" not in got:
        return None
    ctype, body = got["/video"]
    raw = final.with_name(final.stem + ("-raw.mp4" if "mp4" in ctype else "-raw.webm"))
    raw.write_bytes(body)
    if ffmpeg := shutil.which("ffmpeg"):
        cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(raw), "-r", "30",
               "-vf", "scale=out_range=tv,format=yuv420p", "-c:v", "libx264", "-color_range", "tv",
               "-crf", "18", "-preset", "medium", "-movflags", "+faststart", "-an", str(final)]
        if subprocess.run(cmd, capture_output=True, check=False).returncode == 0:
            raw.unlink()
            return str(final)
    if raw.suffix == ".mp4":
        raw.replace(final)
        return str(final)
    return str(raw)

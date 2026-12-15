"""Terminal rendering. Plain ANSI, no dependencies; colour turns off when piped or NO_COLOR is set."""

from __future__ import annotations

import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta

from . import brand, typed
from .core import parse_ts

# The terminal is orange and blue on the terminal's own background. Orange (#FF5C38) is where you are and what
# needs you: the row you are on, a limit nearly reached, a match, a line about to be saved. Blue is everything
# you read: charts, headings, what is new. Greys carry labels and frames.
ACCENT, BAR, SKY, BLUE, DEEP, NAVY, STEEL, PAPER = -1, -2, -3, -4, -5, -6, -7, -8  # for Style.fg; BAR is bars and sparklines
NAMED = {ACCENT: brand.ACCENT, SKY: brand.SKY, BLUE: brand.BLUE, DEEP: brand.DEEP, NAVY: brand.NAVY,
         STEEL: brand.STEEL, PAPER: brand.PAPER}
MUTED, FAINT, LINE = 245, 240, 238  # labels, what is not there yet, frames
LABEL_W = 18  # the label column of every report


def blues(colorfgbg: str = "") -> tuple[list[int], int]:
    """The four steps of the activity grid, least to most, and the dot of an empty day. On a dark background
    more is lighter; a terminal with a light background that says so (COLORFGBG) gets the steps the other
    way round, so more is still the stronger colour."""
    light = colorfgbg.rpartition(";")[2] in ("7", "15")
    return ([SKY, BLUE, DEEP, NAVY], 252) if light else ([NAVY, DEEP, BLUE, SKY], 238)

# Set by the console while it shows a report inside a pane: the pane draws the title and the key hints,
# so the report leaves out its own header and the "next" hint. header() records its title here.
FRAME: dict | None = None
WIDTH: int | None = None  # and the pane's width, which the report then wraps to


class Style:
    light = os.environ.get("COLORFGBG", "").rpartition(";")[2] in ("7", "15")
    ramp, empty = blues(os.environ.get("COLORFGBG", ""))
    # a background is never painted without its own text colour, so it reads on any terminal theme
    band, sel, ink = (254, 252, 16) if light else (234, 236, 255)  # the status bar, the row you left, text on both
    bar: int | None = BLUE  # what BAR stands for

    def __init__(self, color: bool | None = None):
        if color is None:
            if os.environ.get("FORCE_COLOR"):
                color = True
            else:
                color = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
        self.color: bool = bool(color)
        self.truecolor: bool = os.environ.get("COLORTERM", "").lower() in ("truecolor", "24bit")

    def _sgr(self, code: int, ground: int = 38) -> str:
        """One colour as an escape parameter: a named one as it is where the terminal has every colour, and
        the nearest of 256 where it has not."""
        if code not in NAMED:
            return f"{ground};5;{code}"
        hx = NAMED[code]
        if self.truecolor:
            return f"{ground};2;" + ";".join(str(int(hx[i:i + 2], 16)) for i in (1, 3, 5))
        return f"{ground};5;{brand.NEAREST[hx]}"

    def fg(self, code: int | None, s: str) -> str:
        """Text in one of the 256 colours, in a named colour (ACCENT, BLUE, …), or (None) in the terminal's own."""
        code = self.bar if code == BAR else code
        if not self.color or code is None:
            return s
        return f"\x1b[{self._sgr(code)}m{s}\x1b[0m"

    def on(self, ground: int, code: int, s: str, bold: bool = False) -> str:
        """Text on a painted background, always with its own text colour."""
        if not self.color:
            return s
        return f"\x1b[{'1;' if bold else ''}{self._sgr(ground, 48)};{self._sgr(code)}m{s}\x1b[0m"

    def bold(self, s: str) -> str:
        return f"\x1b[1m{s}\x1b[0m" if self.color else s

    def dim(self, s: str) -> str:
        return self.fg(MUTED, s)

    def accent(self, s: str) -> str:
        return self.fg(ACCENT, s)

    def chip(self, s: str) -> str:
        """Black text on orange: the row you are on."""
        return self.on(ACCENT, 16, s)

    def mark(self, s: str) -> str:
        """The start of a highlight inside a line of plain text (a search match); `\x1b[0m` ends it."""
        return f"\x1b[1;{self._sgr(ACCENT)}m" if self.color else s


def width() -> int:
    return WIDTH or min(shutil.get_terminal_size((100, 24)).columns, 110)


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def vlen(s: str) -> int:
    return len(_ANSI.sub("", s))


def pad(s: str, n: int) -> str:
    return s + " " * max(0, n - vlen(s))


_GRAPHIC = set("█░▁▂▃▄▅▆▇■·▒▓")


def cut(line: str, n: int) -> str:
    """Trim to n visible characters, keeping colour codes intact."""
    out, seen, i = [], 0, 0
    while i < len(line) and seen < n:
        m = _ANSI.match(line, i)
        if m:
            out.append(m.group(0))
            i = m.end()
            continue
        out.append(line[i])
        seen += 1
        i += 1
    return "".join(out) + ("\x1b[0m" if "\x1b[" in line else "")


def fit(text: str, w: int | None = None) -> str:
    """Make every line fit the terminal: prose wraps with a hanging indent, charts and tables are trimmed."""
    w = w or width()
    out = []
    for line in text.split("\n"):
        if vlen(line) <= w:
            out.append(line)
            continue
        plain = _ANSI.sub("", line)
        if any(c in _GRAPHIC for c in plain) or plain.strip().count("  ") >= 2:
            out.append(cut(line, w - 1) + "…")
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = plain.lstrip(" ")
        hang = indent + (2 if body[:1] in "•✦-" else 0)
        cur = " " * indent
        for word in line.lstrip(" ").split(" "):
            if not word:
                continue
            if vlen(cur) > hang and vlen(cur) + 1 + vlen(word) > w:
                out.append(cur)
                cur = " " * hang + word
            else:
                cur = (cur + " " + word) if vlen(cur) > indent else cur + word
        out.append(cur)
    return "\n".join(out)


# ---------------------------------------------------------------- formatting


def num(n: float | int | None) -> str:
    if n is None:
        return "–"
    n = float(n)
    for unit, div in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if abs(n) >= div:
            v = n / div
            return f"{v:.1f}{unit}" if v < 100 else f"{v:.0f}{unit}"
    return f"{n:,.0f}"


def dur(minutes: float | None) -> str:
    if not minutes:
        return "0m"
    m = int(round(minutes))
    d, rem = divmod(m, 1440)
    h, mm = divmod(rem, 60)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {mm:02d}m"
    return f"{mm}m"


def nice_date(iso_day: str) -> str:
    d = date.fromisoformat(iso_day)
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b %Y')}"


def local_time(ts: str | None, fmt: str = "%a %H:%M") -> str:
    e = parse_ts(ts)
    return datetime.fromtimestamp(e).strftime(fmt) if e else "–"


def bar(st: Style, frac: float, n: int = 18, code: int = BAR) -> str:
    frac = max(0.0, min(1.0, frac or 0))
    full = int(round(frac * n))
    return st.fg(code, "█" * full) + st.dim("░" * (n - full))


SPARK = "▁▂▃▄▅▆▇█"


def spark(st: Style, values: list[float], code: int = BAR) -> str:
    top = max(values) if values else 0
    if not top:
        return st.dim(SPARK[0] * len(values))
    return st.fg(code, "".join(SPARK[min(7, int(v / top * 7.999))] if v else " " for v in values))


def legend(st: Style) -> str:
    return st.dim("less ") + (" ".join(st.fg(c, "■") for c in st.ramp) if st.color else "░ ▒ ▓ █") + st.dim(" more")


def heatmap(st: Style, daily: dict[str, float], end: date, weeks: int, indent: int = 2, labels: bool = True,
            key: bool = True) -> list[str]:
    """GitHub-style grid: one column per week (Monday first), one row per weekday. Without `labels` the
    weekday names are left out; without `key` so is the less-to-more line under it."""
    last_monday = end - timedelta(days=end.weekday())
    first = last_monday - timedelta(weeks=weeks - 1)
    vals = sorted(v for v in daily.values() if v > 0)

    def level(v: float) -> int:
        if v <= 0 or not vals:
            return 0
        for i, q in enumerate((0.25, 0.5, 0.75), 1):
            if v <= vals[min(len(vals) - 1, int(q * len(vals)))]:
                return i
        return 4

    plain = " ░▒▓█"
    months, prev = [], None
    for w in range(weeks):
        d = first + timedelta(weeks=w)
        m = d.strftime("%b") if d.month != prev else ""
        prev = d.month
        months.append(m)
    head = ""
    i = 0
    while i < weeks:
        if months[i] and len(head) < i:
            head = head.ljust(i) + months[i]
        i += 1
    gap = 4 if labels else 0
    lines = [" " * (indent + gap) + st.dim(head[:weeks + 3])]
    for wd in range(7):
        label = ["Mon", "", "Wed", "", "Fri", "", "Sun"][wd]
        row = []
        for w in range(weeks):
            d = first + timedelta(weeks=w, days=wd)
            if d > end:
                row.append(" ")
                continue
            lv = level(daily.get(d.isoformat(), 0))
            if st.color:
                row.append(st.fg(st.empty, "·") if lv == 0 else st.fg(st.ramp[lv - 1], "■"))
            else:
                row.append("·" if lv == 0 else plain[lv])
        lines.append(" " * indent + (f"{st.dim(label.ljust(3))} " if labels else "") + "".join(row))
    if key:
        lines.append(" " * (indent + 4) + legend(st))
    return lines




# ---------------------------------------------------------------- layout
#
# Every report has the same shape: a header, the few numbers that matter (each over its label), then
# sections with a bold title and rows with a dim label column. Prose comes as bullets. Outside the
# console, one hint at the very end says what to run next.


def header(st: Style, title: str, subtitle: str) -> list[str]:
    if FRAME is not None:
        FRAME.update(title=title, subtitle=subtitle)
        return [""]
    name = st.bold("vibewrapped") + (st.dim("  ›  ") + st.bold(title) if title else "")
    return ["", f"  {name}  {st.dim(subtitle)}", ""]


def numbers(st: Style, items: list[tuple[str, str]]) -> list[str]:
    """The key numbers of a report, each value over its label."""
    if not items:
        return []
    cw = min(24, max(max(len(v), len(k)) for k, v in items) + 4)
    per = max(1, min(len(items), (width() - 2) // cw))
    out = []
    for i in range(0, len(items), per):
        chunk = items[i:i + per]
        out.append("  " + "".join(pad(st.bold(v), cw) for _, v in chunk).rstrip())
        out.append("  " + "".join(pad(st.dim(k), cw) for k, _ in chunk).rstrip())
    return out


def section(st: Style, title: str, note: str = "") -> list[str]:
    return ["", f"  {st.bold(title)}" + (f"  {st.dim(note)}" if note else "")]


def rows(st: Style, pairs: list[tuple[str, str]], label_w: int = LABEL_W) -> list[str]:
    return [f"    {st.dim(k[:label_w - 1].ljust(label_w))}{v}".rstrip() for k, v in pairs]


def bullets(st: Style, items: list[tuple[str, str, str]]) -> list[str]:
    """(mark, text, why) per item: the text wraps under itself, the reason follows, dim."""
    out = []
    for mark, text, why in items:
        lines = wrap(text, width() - 10, "      ")
        lines[0] = "    " + mark + " " + lines[0].lstrip()
        out += lines
        if why:
            out += [st.dim(ln) for ln in wrap(why, width() - 10, "      ")]
    return out


def note(st: Style, text: str, indent: int = 4) -> list[str]:
    return [st.dim(ln) for ln in wrap(text, width() - indent - 2, " " * indent)]


def hint(st: Style, text: str) -> list[str]:
    """What to run next, once, at the end, for a person at a terminal. Not in the console's pages (they show
    their own keys), and not when the output goes to a file, a pipe or an agent."""
    return [] if FRAME is not None or not sys.stdout.isatty() else ["", "  " + st.dim(typed(text))]


def period_label(p: dict) -> str:
    if p.get("year"):
        return str(p["year"])
    days = p.get("days")
    named = {None: "all time", 1: "today", 7: "this week", 30: "this month"}
    return named.get(days) or f"last {days} days"


def wrap(text: str, n: int, indent: str) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w_ in words:
        if cur and len(cur) + 1 + len(w_) > n:
            lines.append(indent + cur)
            cur = w_
        else:
            cur = f"{cur} {w_}".strip()
    if cur:
        lines.append(indent + cur)
    return lines or [indent]


def done(out: list[str]) -> str:
    """The finished report: one blank line between parts, and one at the end."""
    lines: list[str] = []
    for ln in out:
        if ln.strip() or (lines and lines[-1].strip()):
            lines.append(ln)
    return fit("\n".join([""] + lines + ([] if lines and not lines[-1].strip() else [""])))


# ---------------------------------------------------------------- views


def highlights(st: Style, d: dict) -> list[tuple[str, str]]:
    """The overview's single facts, as label and value: streaks, the busiest day, the longest session, tokens, the model."""
    pairs = [("Current streak", f"{d['current_streak']} days"), ("Longest streak", f"{d['longest_streak']} days")]
    if d["busiest_day"]:
        pairs.append(("Busiest day", f"{nice_date(d['busiest_day']['date'])} · {d['busiest_day']['hours']}h"))
    ls = d["longest_session"]
    if ls and ls["minutes"]:
        title = (ls["title"] or "").strip()
        title = title if len(title) <= 40 else title[:39] + "…"
        extra = " · ".join(x for x in (ls["project"], f"“{title}”" if title else "") if x)
        pairs.append(("Longest session", dur(ls["minutes"]) + (st.dim(f"  {extra}") if extra else "")))
    t = d["tokens"]
    if t["total"]:
        notes = []
        if t["cache_read"]:
            notes.append(f"{t['cache_read'] / t['total']:.0%} cache reads")
        if t["local"]:
            share = t["local"] / t["total"]
            notes.append(f"{share:.1%} on local models" if share >= 0.001 else "<0.1% on local models")
        if t["cost_usd"]:
            notes.append(f"${t['cost_usd']:,.2f} metered")
        pairs.append(("Tokens", num(t["total"]) + (st.dim("  " + " · ".join(notes)) if notes else "")))
    if d["models"]:
        others = ", ".join(m["model"] for m in d["models"][1:3])
        pairs.append(("Favorite model", d["models"][0]["model"] + (st.dim(f"  then {others}") if others else "")))
    return pairs


def overview(st: Style, d: dict) -> str:
    srcs = ", ".join(s["source"] for s in d["sources"]) or "no tools found"
    out = header(st, "overview", f"{period_label(d['period'])} · {srcs}")
    days = d["period"]["days"]
    out += numbers(st, [("hours with AI (est.)", f"≈{d['hours']:,.0f}h"), ("sessions", f"{d['sessions']:,}"),
                        ("prompts", f"{d['prompts']:,}"),
                        ("active days", f"{d['active_days']}" + (f" of {days}" if days else ""))])
    end = date.fromisoformat(d["period"]["end"])
    weeks = 53 if width() >= 68 else 26
    if days is not None:
        weeks = min(weeks, max(4, (days + 6) // 7 + 1))
    out += section(st, "Activity")
    out += heatmap(st, d["daily_hours"], end, weeks, indent=4)
    out += section(st, "Highlights")
    out += rows(st, highlights(st, d))
    if d["sources"]:
        out += section(st, "Tools")
        narrow = width() < 80
        for s in d["sources"][:6]:
            extra = f"{s['hours']:,.0f}h" if narrow else f"{s['hours']:,.0f}h · {s['sessions']:,} sessions"
            out.append(f"    {st.dim(s['source'][:LABEL_W - 1].ljust(LABEL_W))}{bar(st, s['share'], 8 if narrow else 16)} "
                       f"{s['share']:>4.0%}  {st.dim(extra)}")
    hours = d["by_hour"]
    if any(hours):
        peak = max(range(24), key=lambda h: hours[h] + hours[(h + 1) % 24])
        out += section(st, "Your day", f"busiest {peak:02d}:00–{(peak + 2) % 24:02d}:00")
        out += [f"    {spark(st, hours)}", "    " + st.dim("0     6     12    18   23")]
    out += ["", f"  {st.accent('✦')} {d['fun_fact']}"]
    out += hint(st, "Next: vibewrapped profile, or vibewrapped help for every report.")
    return done(out)


def limits(st: Style, d: dict, period: dict) -> str:
    out = header(st, "limits", period_label(period))
    c = d["context"]
    errors = sum(e["count"] for e in d["api_errors"])
    out += numbers(st, [("limit hits", f"{d['hits_total']:,}"),
                        ("until your next prompt", dur(d["median_minutes_until_next_prompt"]) if d["median_minutes_until_next_prompt"] else "–"),
                        ("sessions compacted", f"{c['compacted'] / c['sessions']:.0%}" if c["sessions"] else "–"),
                        ("API errors", f"{errors:,}")])
    out += section(st, "Usage limits")
    if d["hits_total"]:
        by_src: dict[str, list[str]] = {}
        for h in d["hits"]:
            by_src.setdefault(h["source"], []).append(f"{h['window']} ×{h['count']}")
        pairs = [(s, " · ".join(parts)) for s, parts in by_src.items()]
        if d["median_minutes_until_next_prompt"] is not None:
            pairs.append(("Typically back", f"after {dur(d['median_minutes_until_next_prompt'])}" + st.dim("  the gap to your next prompt, not time spent waiting")))
        if d["switched_tools"]:
            pairs.append(("Switched tools", f"{d['switched_tools']}× within 30 minutes"))
        wk = d["hits_by_weekday"]
        top_day = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"][max(range(7), key=lambda i: wk[i])]
        pairs.append(("When", f"{spark(st, d['hits_by_hour'], code=ACCENT)}  {st.dim('most on ' + top_day)}"))
        out += rows(st, pairs) + ["    " + " " * LABEL_W + st.dim("0     6     12    18   23")]
    else:
        out.append("    " + st.dim("No usage-limit hits in this period."))
    if d["windows"]:
        out += section(st, "Windows", "the readings your tools logged")
        for w in d["windows"]:
            now = ""
            if w["latest"] is not None:
                now = f"last {w['latest']:.0f}%" + (f" · resets {local_time(w['resets_at'])}" if w["resets_at"] else "")
            typ = w["typical_peak"] or 0
            out.append(f"    {st.dim((w['source'] + ' ' + w['window'])[:LABEL_W - 1].ljust(LABEL_W))}"
                       f"peak {bar(st, w['peak'] / 100, 10, ACCENT if w['peak'] >= 90 else BAR)} {w['peak']:>3.0f}%   "
                       f"typical {bar(st, typ / 100, 10)} {typ:>3.0f}%   {st.dim(now)}".rstrip())
    if c["sessions"]:
        out += section(st, "Context")
        pairs = [("Compacted", f"{c['compacted']} of {c['sessions']} sessions"
                  + (st.dim(f"  up to {c['max_compactions']}× in one, after ~{c['avg_prompts_when_compacted']} prompts")
                     if c["compacted"] else ""))]
        if c["overflows"]:
            pairs.append(("Overflowed", f"{c['overflows']}× the prompt didn't fit the model's context"))
        out += rows(st, pairs)
    if d["api_errors"]:
        out += section(st, "API errors")
        out += rows(st, [(e["kind"], f"{e['count']:,}") for e in d["api_errors"][:6]])
    if d["notes"]:
        out += section(st, "In short")
        out += bullets(st, [(st.dim("•"), n, "") for n in d["notes"]])
    out += hint(st, "Next: vibewrapped friction, for what you keep correcting.")
    return done(out)


def projects(st: Style, rows_: list[dict], period: dict) -> str:
    out = header(st, "projects", period_label(period))
    if not rows_:
        return done(out + ["  " + st.dim("Nothing in this period.")])
    commits = any(r.get("commits") is not None for r in rows_)
    nums = [("projects", f"{len(rows_)}"), ("hours", f"{sum(r['hours'] for r in rows_):,.0f}h"),
            ("sessions", f"{sum(r['sessions'] for r in rows_):,}")]
    if commits:
        nums.append(("commits", f"{sum(r.get('commits') or 0 for r in rows_):,}"))
    out += numbers(st, nums) + [""]
    name_w = min(26, max(12, max(len(r["project"]) for r in rows_) + 2))
    narrow = width() < 90
    head = f"    {'project'.ljust(name_w)}{'hours':>7}  {'share':<17}{'sessions':>8}"
    head += f"{'commits':>9}" if commits else ""
    out.append(st.dim(head + ("" if narrow else f"  {'last':<8}tools")))
    for r in rows_:
        line = (f"    {r['project'][:name_w - 2].ljust(name_w)}{r['hours']:>6.1f}h  {bar(st, r['share'], 10)} "
                f"{r['share']:>4.0%}  {r['sessions']:>8}")
        if commits:
            line += f"{'' if r.get('commits') is None else r['commits']:>9}"
        if not narrow:
            line += f"  {st.dim(nice_short(r['last_active']).ljust(8))}{st.dim(', '.join(r['sources']))}"
        out.append(line.rstrip())
    if commits:
        out += [""] + note(st, "Commits with your name on them, from each project's git history on this computer.")
    out += hint(st, "Next: vibewrapped friction --project NAME, for what you correct in one of them.")
    return done(out)


def nice_short(iso_day: str) -> str:
    try:
        d = date.fromisoformat(iso_day)
    except ValueError:
        return iso_day
    return f"{d.day} {d.strftime('%b')}"


def friction(st: Style, d: dict, period: dict) -> str:
    out = header(st, "friction", period_label(period))
    out += numbers(st, [("pushback", f"{d['pushback_rate']:.1%}"), ("stopped turns", f"{d['interrupts']:,}"),
                        ("rejected calls", f"{d['rejected_tool_calls']:,}"),
                        ("tool calls failed", f"{d['tool_failure_rate']:.1%}")])
    out += [""] + note(st, f"You pushed back {d['pushbacks']:,} times in {d['prompts']:,} prompts.", indent=2)
    if d["themes"]:
        out += section(st, "What you correct most")
        top = d["themes"][0]["count"] or 1
        lw = max(LABEL_W, max(len(t["theme"]) for t in d["themes"][:6]) + 2)
        room = width() - 4 - lw - 18
        for t in d["themes"][:6]:
            ex = t["examples"][0] if t["examples"] else ""
            ex = ex if len(ex) <= room - 2 else ex[:max(0, room - 3)] + "…"
            out.append(f"    {st.dim(t['theme'][:lw - 1].ljust(lw))}{bar(st, t['count'] / top, 8)} {t['count']:>4}  "
                       + (st.dim("“" + ex + "”") if ex and room > 12 else "").rstrip())
    out += section(st, "Tool calls")
    pairs = [("Calls", f"{d['tool_calls']:,}"), ("Failed", f"{d['tool_failure_rate']:.1%}")]
    if d["denials"]:
        pairs.append(("Blocked", " · ".join(f"{k} {v}" for k, v in list(d["denials"].items())[:3])))
    if d["failing_commands"]:
        pairs.append(("Failing most", " · ".join(f"{c['command']} {c['rate']:.0%} of {c['runs']}"
                                                  for c in d["failing_commands"][:3])))
    out += rows(st, pairs)
    said = sorted((q for t in d["themes"][:6] for q in t.get("quotes", [])[:1] if q.get("ref")),
                  key=lambda q: q["timestamp"] or "", reverse=True)[:4]
    if said:
        out += section(st, "Read them where they were said")
        for q in said:
            where = " · ".join(x for x in ((q["timestamp"] or "")[:10], q["theme"], q["source"], q["project"]) if x)
            out += [f"    {st.dim(where)}", "    " + st.dim(typed(f"vibewrapped show {q['session_id']} {q['ref']}"))]
    out += hint(st, "These are counts of words, not conclusions. Read a few in context before you make a rule of one.")
    return done(out)


def who_label(st: Style, r: dict) -> str:
    """Who said it, and how it got there when that changes what it means."""
    if r["author"] != "human":
        return st.dim("ai ") if r.get("role", "assistant") == "assistant" or r["author"] == "model" else st.dim("···")
    extra = ("pasted" if r.get("in_pasted") else {"answer": "card answer", "queued": "typed while the AI worked"}
             .get(r.get("kind") or "", ""))
    return st.bold("you") + (st.dim(f" ({extra})") if extra else "")


KEPT = {"only-copy": "kept copy: its tool no longer has it", "not-found": "kept copy: its log was not found this time"}


def kept_label(kept: str | None, short: bool = False) -> str:
    """In plain words, why a conversation is here though its tool did not give it this time."""
    return ("kept copy" if short else KEPT.get(kept, "")) if kept else ""


def tools_line(calls: list[dict], n: int) -> str:
    """What the tools did after one message, on one line of at most n cells: the calls, never their output."""
    said = []
    for c in calls:
        what = " ".join((c["command"] or c["target"] or "").split())
        tail = {"ok": "", "unknown": ""}.get(c["status"], f" ({c['status']})")
        said.append((f"{c['tool']} {what[:48] + ('…' if len(what) > 48 else '')}".strip() if c["command"] is None
                     else what[:48] + ("…" if len(what) > 48 else "")) + tail)
    line, shown = "then:", 0
    for s in said:
        more = len(said) - shown - 1
        nxt = line + (" " if not shown else " · ") + s
        if len(nxt) + (len(f" · +{more} more") if more else 0) > n and shown:
            break
        line, shown = nxt, shown + 1
    if shown < len(said):
        line += f" · +{len(said) - shown} more"
    return line if len(line) <= n else line[:max(0, n - 1)] + "…"


def search(st: Style, rows_: list[dict], query: str, narrowed: str = "") -> str:
    out = header(st, "search", " · ".join(x for x in (query, narrowed) if x))
    if not rows_:
        tip = ("No matches here. The same search without the period or project may find it." if narrowed else
               "No matches. Try fewer words, or one that you remember exactly.")
        return done(out + ["  " + st.dim(tip)])
    for r in rows_:
        who = who_label(st, r)
        meta = " · ".join(x for x in (r["source"], r["project"], (r["title"] or "")[:50], kept_label(r.get("kept"), True)) if x)
        snip = " ".join((r["hit"] or "").split())
        snip = snip.replace("\x01", st.mark("[")).replace("\x02", "\x1b[0m" if st.color else "]")
        out += [f"  {st.dim((r['timestamp'] or '')[:10])}  {who}  {st.dim(meta)}", f"      {snip}",
                st.dim(typed(f"      vibewrapped show {r['session_id']} {r['ref']}")), ""]
    return done(out[:-1])


def recent(st: Style, rows_: list[dict], narrowed: str = "") -> str:
    out = header(st, "recent conversations", narrowed)
    if not rows_:
        return done(out + ["  " + st.dim("No conversations here. Try a longer period, or another project.")])
    for r in rows_:
        meta = " · ".join(x for x in (r["source"], r["project"], f"{r['n_human']} from you",
                                      kept_label(r.get("kept"), True)) if x)
        title = " ".join((r["title"] or "(no title)").split())
        out += [f"  {st.dim(local_time(r['ended_at'], '%Y-%m-%d %H:%M'))}  {cut(title, max(20, width() - 22))}",
                f"      {st.dim(meta)}", st.dim(typed(f"      vibewrapped show {r['session_id']}")), ""]
    out = out[:-1]
    out += hint(st, "Next: vibewrapped search WORDS, or vibewrapped show SESSION to read one from the start.")
    return done(out)


def profile(st: Style, sig: dict, changes: dict | None = None) -> str:
    out = header(st, "profile", period_label(sig.get("period") or {"days": None}))
    if not sig.get("enough_data"):
        return done(out + ["  " + st.dim(f"Not enough history yet ({sig.get('prompts', 0)} prompts; needs about 20).")])
    w, r, j, s = sig["writing"], sig["rhythm"], sig["juggling"], sig["steering"]
    out += numbers(st, [("words a prompt", f"{w['median_words']:.0f}"), ("are questions", f"{w['question_share']:.0%}"),
                        ("busiest hours", r["peak_hours"]), ("pushback", f"{s['pushback_rate']:.1%}")])
    out += section(st, "How you write")
    pairs = [("Several asks", f"{w['multi_ask_share']:.0%} of prompts"), ("All lowercase", f"{w['lowercase_share']:.0%}")]
    if w["languages"]:
        pairs.append(("Languages", ", ".join(f"{x['language']} {x['share']:.0%}" for x in w["languages"])))
    if sig["asks"]:
        pairs.append(("You ask to", ", ".join(a["verb"] for a in sig["asks"][:6])))
    out += rows(st, pairs)
    out += section(st, "Rhythm")
    out += rows(st, [("Late night", f"{r['night_share']:.0%}"), ("Weekends", f"{r['weekend_share']:.0%}"),
                     ("Focus block", f"about {dur(r['median_focus_block_min'])}"),
                     ("Projects a day", f"about {j['median_projects_per_day']:.0f}, up to {j['max_projects_per_day']}"),
                     ("Session hops", f"{j['switch_rate']:.0%} of prompts")])
    out += section(st, "How you steer")
    out += rows(st, [("Quick go-aheads", f"{s['confirm_share']:.0%}"), ("Ask to explain", f"{s['explain_share']:.0%}"),
                     ("Stops a session", f"{s['interrupts_per_session']:.1f}")])
    if changes and changes.get("items"):
        n = changes["days"]
        out += section(st, "Since last month", f"the last {n} days against the {n} before")
        out += bullets(st, [("↑" if x["direction"] == "up" else "↓",
                             x["text"], "") for x in changes["items"]])
    out += hint(st, "These are counts. What they mean is yours to say: vibewrapped friction shows what you correct, "
                    "with where each was said.")
    return done(out)


def voice(st: Style, v: dict) -> str:
    out = header(st, "voice", period_label(v.get("period") or {"days": None}))
    if not v.get("enough_data"):
        return done(out + ["  " + st.dim("Not enough writing yet: it needs about 20 prompts, or --samples with a few "
                                          "hundred words.")])
    cols = [(name, t) for name, t in (("with AI", v["chat"]), ("to people", v["written"])) if t]
    cw = max(12, min(26 if len(cols) == 2 else 44, (width() - 4 - LABEL_W) // len(cols)))

    def cut(s: str, n: int) -> str:
        return s if len(s) <= n - 1 else s[:n - 2] + "…"

    def row(label: str, cells: list[str]):
        out.append("    " + st.dim(label[:LABEL_W - 1].ljust(LABEL_W)) + "".join(pad(cut(c, cw), cw) for c in cells).rstrip())

    def rate(x: float) -> str:
        return "never" if x == 0 else f"{x:.1f} per 1k words"

    first = cols[0][1]
    out += numbers(st, [("words a sentence", f"{first['median_sentence_words']:.0f}"),
                        ("words a message", f"{first['median_words']:.0f}"),
                        ("all lowercase", f"{first['lowercase_share']:.0%}"),
                        ("em dashes", "never" if not first["em_dash_per_1k"] else f"{first['em_dash_per_1k']:.1f}/1k")])
    out += section(st, "How you write")
    out.append("    " + " " * LABEL_W + "".join(st.dim(n.ljust(cw)) for n, _ in cols).rstrip())
    row("Sentence", [f"{t['median_sentence_words']:.0f} words" for _, t in cols])
    row("Message", [f"{t['median_words']:.0f} words" for _, t in cols])
    row("All lowercase", [f"{t['lowercase_share']:.0%}" for _, t in cols])
    row("Contractions", ["–" if t["contractions_share"] is None else f"{t['contractions_share']:.0%}" for _, t in cols])
    row("Em dashes", [rate(t["em_dash_per_1k"]) for _, t in cols])
    row("Exclamations", [rate(t["exclamation_per_1k"]) for _, t in cols])
    row("Emoji", [rate(t["emoji_per_1k"]) for _, t in cols])
    row("Languages", [", ".join(f"{x['language']} {x['share']:.0%}" for x in t["languages"]) or "–" for _, t in cols])
    row("Opens with", [next(iter(t["greetings"]), "no greeting") for _, t in cols])
    row("Signs off with", [next(iter(t["signoffs"]), "no sign-off") for _, t in cols])
    row("Words you use", [", ".join(m["word"] for m in t["markers"][:4]) or "–" for _, t in cols])
    row("Phrases", [", ".join(t["phrases"][:3]) or "–" for _, t in cols])
    asked = v.get("feedback") or []
    if asked:
        out += section(st, "What you asked AIs to change", "counted in your corrections and follow-up messages")
        out += rows(st, [(f["label"], f"{f['count']:,} time{'s' if f['count'] != 1 else ''}") for f in asked])
        said = [(f, q) for f in asked for q in f["quotes"][:1] if q.get("session_id") and q.get("ref")][:3]
        if said:
            out += ["", "    " + st.dim("Read the latest where you said it:")]
            for f, q in said:
                where = " · ".join(x for x in ((q["timestamp"] or "")[:10], f["label"], q["source"], q["project"]) if x)
                out += [f"    {st.dim(where)}", "    " + st.dim(typed(f"vibewrapped show {q['session_id']} {q['ref']}"))]
    if v["never"]:
        shown = ", ".join(v["never"][:8]) + (f" (+{len(v['never']) - 8} more)" if len(v["never"]) > 8 else "")
        out += section(st, "Words you never use", f"common in AI writing, absent from {v['never_checked_words']:,} "
                                                  "words of yours") + note(st, shown)
    if v["examples"]:
        out += section(st, "Examples from your samples") + ["    " + st.dim("“" + e + "”") for e in v["examples"]]
    s = v["sources"]
    made = " and ".join(x for x in (f"{s['prompts']:,} prompts" if v["chat"] else "",
                                    f"{s['samples']:,} writing samples" if v["written"] else "") if x)
    tip = ("Prompts show how you write to an AI; add --samples FOLDER for how you write to people."
           if not v["written"] else "Prompts show how you write to an AI, samples how you write to people.")
    out += [""] + note(st, f"From {made}. {tip} These are measurements, not rules.")
    out += hint(st, "vibewrapped voice --write saves this as voice.md, for an agent to read before it writes as you.")
    return done(out)

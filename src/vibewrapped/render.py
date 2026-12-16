"""Terminal rendering. Plain ANSI, no dependencies; colour turns off when piped or NO_COLOR is set."""

from __future__ import annotations

import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta

from . import brand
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


def period_label(p: dict) -> str:
    if p.get("year"):
        return str(p["year"])
    days = p.get("days")
    named = {None: "all time", 1: "today", 7: "this week", 30: "this month"}
    return named.get(days) or f"last {days} days"

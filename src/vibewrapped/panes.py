"""The app's screens, as lines of text: a framed pane, the list on the left, the status line, the overview and
the HUMAN.md review.

Each is a function from data and a size to lines of exactly that width, so console.py only reads keys and sets
panes side by side. Nothing here reads the index, the keyboard or a file.
"""

from __future__ import annotations

import difflib
from datetime import date

from . import __version__, brand, human, render
from .render import ACCENT, BLUE, DEEP, FAINT, LINE, MUTED, NAVY, PAPER, SKY, STEEL, Style, cut, pad, vlen

MIN_COLS, MIN_ROWS, MAX_COLS = 80, 24, 120  # smaller than the first two, the app asks for a larger window
RULE = "\x00rule"  # a body line that the frame draws as a line across the pane


def clip(line: str, w: int) -> str:
    """Exactly w cells: padded, or cut with a mark that says so."""
    return pad(line, w) if vlen(line) <= w else cut(line, w - 1) + "…"


def fold(lines: list[str], w: int) -> list[str]:
    """A line that is one long word (a path) continues on the next line: cutting it would hide where it leads."""
    out = []
    for line in lines:
        plain = render._ANSI.sub("", line)
        if len(plain) <= w or " " in plain.strip():
            out.append(line)
            continue
        indent = " " * (len(plain) - len(plain.lstrip()))
        word, step = plain.strip(), w - len(indent) - 1
        out += [indent + word[i:i + step] for i in range(0, len(word), step)]
    return out


def ends(left: str, right: str, w: int) -> str:
    """Text at both ends of a line w cells wide; the right end goes when there is no room for it."""
    gap = w - vlen(left) - vlen(right)
    return left + " " * gap + right if gap >= 1 else left


def wrap(text: str, n: int) -> list[str]:
    """Words wrapped to n cells; the lines after the first of a bullet line up under its text."""
    hang = "  " if text.lstrip().startswith(("- ", "* ", "+ ")) else ""
    lines = render.wrap(text, max(8, n - len(hang)), "")
    return [lines[0], *(hang + x for x in lines[1:])]


def frame(st: Style, body: list[str], w: int, h: int, title: str = "", right: str = "", focus: bool = False) -> list[str]:
    """A pane: h lines of w cells, with a title in its top edge. The pane the keys go to has an orange edge."""
    def edge(s: str) -> str:
        return st.accent(s) if focus else st.fg(LINE, s)

    inner = w - 2
    t, r = (f" {title} " if title else ""), (f" {right} " if right else "")
    if len(t) + len(r) + 3 > inner:
        r = ""
    fill = inner - 1 - len(t) - (len(r) + 1 if r else 0)
    out = [edge("┌─") + st.bold(t) + edge("─" * fill) + (st.dim(r) + edge("─") if r else "") + edge("┐")]
    for i in range(h - 2):
        line = body[i] if i < len(body) else ""
        out.append(edge("├" + "─" * inner + "┤") if line == RULE else edge("│") + clip(line, inner) + edge("│"))
    return [*out, edge("└" + "─" * inner + "┘")]


def sidebar(st: Style, groups: list, sel: int, focus: bool, w: int, h: int, period: str, note: str,
            badges: dict[str, tuple[str, str, int | None]]) -> list[str]:
    """The list on the left: every screen in three groups, the period under it, and what the numbers are from.
    A badge is (text, its short form for a narrow list, colour)."""
    inner, small = w - 2, w < 24
    body = [""] if h >= 29 else []
    i = 0
    for n, (group, items) in enumerate(groups):
        body.append(" " + st.bold(st.fg(ACCENT if n == 0 else BLUE, group.upper())))
        for label, _, _ in items:
            long, short, code = badges.get(label, ("", "", None))
            badge = short if small else long
            badge = badge if len(badge) < inner - 4 - len(label) else ""
            text = label + " " * (inner - 3 - len(label) - len(badge))
            if i == sel and not st.color:  # without colour, an arrow says where you are
                row = "❯ " + text + badge
            elif i == sel and focus:
                row = st.chip("  " + text + badge + " ")
            elif i == sel:  # the keys are in the other pane: the row stays marked, quietly
                row = st.accent("▌") + st.on(st.sel, st.ink, " " + text + badge + " ", bold=True)
            else:
                row = "  " + text + st.fg(code, badge)
            body.append(row)
            i += 1
        body.append("")
    body = body[:h - 7] + [""] * (h - 7 - len(body))
    body += [RULE, "", " " + st.dim("◂ ") + period + st.dim(" ▸"), "", " " + st.fg(FAINT, note)]
    return frame(st, body, w, h, "vibewrapped", focus=focus)


def status(st: Style, mode: str, pairs: list[tuple[str, str]], w: int, right: str = f"v{__version__}") -> str:
    """The last line: where you are (black on orange), the keys that work here, and the version."""
    chip, pairs = f" {mode} ", list(pairs)

    def length() -> int:
        return len(chip) + 2 + sum(len(k) + 1 + len(v) for k, v in pairs) + 3 * max(0, len(pairs) - 1)

    while len(pairs) > 1 and length() > w:
        pairs.pop(-2)  # the last one (back, quit) stays
    room = w - length()
    tail = right if room >= len(right) + 3 else ""
    if not st.color:
        return (f"[{mode}]  " + " · ".join(f"{k} {v}" for k, v in pairs) + " " * (room - len(tail) - bool(tail))
                + tail + (" " if tail else ""))

    def band(code: int, s: str) -> str:
        return st.on(st.band, code, s)

    keys = band(MUTED, " · ").join(band(st.ink, k) + band(MUTED, " " + v) for k, v in pairs)
    return (st.on(ACCENT, 16, chip, bold=True) + band(st.ink, "  ") + keys
            + band(MUTED, " " * (room - len(tail) - bool(tail)) + tail + (" " if tail else "")))


def too_small(st: Style, cols: int, rows: int) -> str:
    """In a window too small for the panes, say so, and say what does fit."""
    msg = [st.bold("vibewrapped"), "", f"This window is {cols} × {rows}.",
           f"The app needs {MIN_COLS} × {MIN_ROWS}. Make the window larger.", "",
           st.dim("q quits. Every screen is also a command:"), st.dim("vibewrapped help")]
    top = max(0, (rows - len(msg)) // 2)
    return "\n".join(([""] * top + [clip(" " + x, cols).rstrip() for x in msg])[:rows])


# ---------------------------------------------------------------- the start screen

def wordmark(st: Style) -> list[str]:
    """The name in ASCII letters: lightest at the top, darker to the foot, the dot of the i in orange."""
    w = max(map(len, brand.ASCII))
    out = []
    for r, (row, code) in enumerate(zip(brand.ASCII, [st.ramp[3]] * 2 + [st.ramp[2]] + [st.ramp[1]] * 2, strict=True)):
        line, run, at = "", "", None
        for i, ch in enumerate(row.ljust(w)):  # one colour code for each run of cells, not one a cell
            c = ACCENT if (r, i) in brand.DOT else code
            if c != at and run:
                line, run = line + st.bold(st.fg(at, run)), ""
            run, at = run + ch, c
        out.append(line + st.bold(st.fg(at, run)))
    return out


def _listed(items: list[str], n: int) -> list[str]:
    """Names in as few lines of n cells as they need: a line breaks between two names, never inside one."""
    lines = [""]
    for item in items:
        joined = f"{lines[-1]} · {item}" if lines[-1] else item
        if len(joined) <= n:
            lines[-1] = joined
        else:
            lines += wrap(item, n)
    return lines


def start(st: Style, says: str, tools: list[str], facts: list[tuple[str, bool]], foot: list[tuple[str, bool]],
          choices: list[tuple[str, str, tuple[str, int | None]]], pick: int, w: int, h: int) -> list[str]:
    """What the app opens on, in its own two panes. On the left the name, what it is for, the tools it found
    (`tools`, on a first run) or what it has to say instead (`facts`), and at the foot what it has read. On the
    right the ways in. A fact is (text, whether it is said quietly); a choice is (label, what it is, (a number
    beside it, its colour))."""
    lw = 52 if w >= 100 else 49
    inner = lw - 4
    mark = wordmark(st)
    # what it is for: one sentence a line when both do not fit on one
    lines = [says] if len(says) <= inner else [x for part in says.split(". ") for x in wrap(part.rstrip(".") + ".", inner)]
    below = [x for text, quiet in foot for x in ([st.dim(y) for y in wrap(text, inner)] if quiet else wrap(text, inner))]
    room = h - 2 - len(below) - 2  # the lines above the rule
    block = [*mark, "", *lines]
    if tools:
        rows = [st.fg(BLUE, "■") + " " + name for name in tools]
        if len(block) + 2 + len(rows) > room - 1:  # too many for a line each
            rows = _listed(tools, inner)
        block += ["", st.dim("Found on this computer"), *rows]
    for i, (text, quiet) in enumerate(facts):
        block += [""] * (i == 0) + [st.dim(x) if quiet else x for x in wrap(text, inner)]
    top = max(1 if len(block) < room else 0, (room - len(block)) // 2)
    body = ([""] * top + [" " + x for x in block] + [""] * room)[:room]
    left = frame(st, [*body, RULE, *(" " + x for x in below)], lw, h, "vibewrapped")

    inner = w - lw - 2
    body = [""] * (1 if h < 28 else 2)
    for i, (label, what, (badge, code)) in enumerate(choices):
        for k, line in enumerate(wrap(label, inner - 4 - (len(badge) + 1 if badge else 0))):
            mine = badge if k == 0 else ""
            text = line + " " * (inner - 3 - len(line) - len(mine))
            if i == pick and not st.color:  # without colour, an arrow says where you are
                body.append(("❯ " if k == 0 else "  ") + text + mine)
            elif i == pick:
                body.append(st.chip("  " + text + mine + " "))
            else:
                body.append("  " + st.bold(text) + st.fg(code, mine))
        body += ["  " + st.dim(x) for x in wrap(what, inner - 4)] if what else []
        body.append("")
    right = frame(st, body, w - lw, h, "Start", focus=True)
    return [a + b for a, b in zip(left, right, strict=True)]


# ---------------------------------------------------------------- the overview

EIGHTHS = " ▁▂▃▄▅▆▇█"


def daychart(st: Style, hours: list[float], n: int, rows: int = 4) -> list[str]:
    """The 24 hours of a day as an area n cells wide: lighter the higher it goes."""
    top = max(hours, default=0) or 1
    cols = []
    for k in range(n):
        pos = k * 23 / max(1, n - 1)
        lo = int(pos)
        cols.append(round((hours[lo] + (hours[min(23, lo + 1)] - hours[lo]) * (pos - lo)) / top * rows * 8))
    return [st.fg(st.ramp[min(r, 3)], "".join(EIGHTHS[max(0, min(8, c - r * 8))] for c in cols))
            for r in range(rows - 1, -1, -1)]


def axis(n: int) -> str:
    line = [" "] * n
    for hr in (0, 6, 12, 18, 23):
        s = str(hr)
        x = min(round(hr * (n - 1) / 23), n - len(s))
        line[x:x + len(s)] = s
    return "".join(line)


def meter(st: Style, pct: float, n: int) -> str:
    """A limit as n squares that turn orange in the last stretch."""
    codes = [DEEP] * (n * 5 // 10) + [BLUE] * (n * 2 // 10) + [SKY] * (n * 15 // 100)
    codes += [ACCENT] * (n - len(codes))
    m = max(0, min(n, round(pct / 100 * n)))
    out, k = "", 0
    while k < m:
        j = k
        while j < m and codes[j] == codes[k]:
            j += 1
        out += st.fg(codes[k], "■" * (j - k))
        k = j
    return out + st.fg(FAINT, "·" * (n - m))


def overview(st: Style, d: dict, lim: dict, lim_period: dict, w: int, h: int) -> list[str]:
    """Activity on one screen: the numbers, the year as a grid, tools beside the hours of your day, and limits."""
    if not d["sessions"]:
        return ["", "  " + st.dim("Nothing in this period. ← and → change it.")]
    big = w >= 72 and h >= 26
    days = d["period"]["days"]
    stats = [(f"{d['hours']:,.0f}h", "hours"), (f"{d['sessions']:,}", "sessions"), (f"{d['prompts']:,}", "prompts"),
             (f"{d['active_days']}" + (f" of {days}" if days and big else ""), "active days")]
    cw = 17 if big else 14
    out = ([""] if big else []) + ["  " + "".join(pad(st.bold(v), cw) for v, _ in stats).rstrip(),
                                   "  " + "".join(pad(st.dim(k), cw) for _, k in stats).rstrip(), ""]
    weeks = min(53, w - 4 - (4 if big else 0))
    if days is not None:
        weeks = min(weeks, max(4, (days + 6) // 7 + 1))
    out.append(ends("  " + st.bold("Activity"), render.legend(st) + "  ", w))
    out += render.heatmap(st, d["daily_hours"], date.fromisoformat(d["period"]["end"]), weeks, labels=big, key=False)
    out.append("")
    if big:
        parts = [f"{st.dim('streak')} {st.bold(str(d['current_streak']) + ' days')}",
                 f"{st.dim('longest')} {st.bold(str(d['longest_streak']) + ' days')}"]
        if d["busiest_day"]:
            day = date.fromisoformat(d["busiest_day"]["date"])
            parts.append(f"{st.dim('busiest')} {st.bold(f'{day:%a} {day.day} {day:%b} · {d['busiest_day']['hours']}h')}")
        out += ["  " + "    ".join(parts), ""]

    bw, dx, dn = (14, 36, 34) if big else (8, 30, 24)
    left = [st.bold("Tools")]
    for s, code in zip(d["sources"][:4], (BLUE, SKY, DEEP, STEEL), strict=False):
        m = max(1, round(s["share"] * bw))
        left.append(s["source"][:12].ljust(13) + st.fg(code, "█" * m) + st.fg(LINE, "░" * (bw - m))
                    + st.bold(f"{s['share']:>5.0%}"))
    right, hours = [], d["by_hour"]
    if any(hours):
        peak = max(range(24), key=lambda x: hours[x] + hours[(x + 1) % 24])
        busy = f"busiest {peak:02d}:00–{(peak + 2) % 24:02d}:00" if big else f"busiest {peak}–{(peak + 2) % 24}h"
        right = [st.bold("Your day") + "  " + st.dim(busy), *daychart(st, hours, dn), st.fg(FAINT, axis(dn))]
    for i in range(max(len(left), len(right))):
        out.append("  " + pad(left[i] if i < len(left) else "", dx) + (right[i] if i < len(right) else ""))
    out.append("")

    hits = lim["hits_total"]
    what = (f"{hits} hit{'s' if hits != 1 else ''}" if hits else "no hits") + " · " + render.period_label(lim_period)
    wins = lim["windows"][:2]
    if big:
        out.append("  " + st.bold("Limits") + "  " + st.dim(what))
        for x in wins:
            pct = x["peak"]
            out.append("  " + f"{x['source']} {x['window']}"[:14].ljust(15) + meter(st, pct, w - 30) + "  "
                       + st.dim("peak ") + (st.accent if pct >= 90 else st.bold)(f"{pct:>3.0f}%"))
    elif wins:
        x = wins[0]
        out.append("  " + st.bold("Limits") + "  " + st.dim(f"{x['source']} {x['window']}"[:14]) + " "
                   + meter(st, x["peak"], 18) + " " + st.dim("peak ")
                   + (st.accent if x["peak"] >= 90 else st.bold)(f"{x['peak']:.0f}%"))
    else:
        out.append("  " + st.bold("Limits") + "  " + st.dim(what))
    more = [p for p in render.highlights(st, d) if p[0] not in ("Current streak", "Longest streak", "Busiest day")]
    if more and h - len(out) >= len(more) + 3:  # a tall window has room for the rest
        out += ["", "  " + st.bold("Highlights"), *("  " + x[2:] for x in render.rows(st, more))]
    return out[:h]


# ---------------------------------------------------------------- the HUMAN.md review

def _chips(st: Style, items: list[tuple[str, str, int, int]]) -> str:
    return "   ".join((st.on(ground, code, f" {k} ", bold=True) if st.color else f"[{k}]") + f" {what}"
                      for k, what, ground, code in items)


def _block(st: Style, lines: list[str], w: int, ground: int = ACCENT, code: int = 16) -> list[str]:
    """Lines on a painted band, one cell in from each side of the pane."""
    return [" " + (st.on(ground, code, ("  " + x).ljust(w - 2), bold=True) if st.color else "  " + x) for x in ["", *lines, ""]]


def review(st: Style, rv, w: int, h: int, beside: bool) -> list[str]:
    """One suggestion at a time: what was seen, the line it would add, and the four answers. `beside` says the
    file is shown in a pane of its own; without it, the lines about to be saved are listed here."""
    tw = w - 4
    out = [""] if h >= 26 else []
    cards, at = rv.cards, rv.at
    marks = []
    for i in range(len(cards)):
        what = rv.answers.get(i, ("", ""))[0]
        if i == at:
            marks.append(st.accent("■") if st.color else "◆")
        elif what == "add":
            marks.append(st.fg(SKY, "■"))
        else:
            marks.append(st.fg(MUTED, "▪") if what else st.fg(FAINT, "□"))
    added = sum(1 for a in rv.answers.values() if a[0] == "add")
    if cards:
        out += ["  " + " ".join(marks) + "   " + st.dim(f"{added} added"), ""]
    ready = rv.ready()
    if rv.note:
        foot = ["  " + x for x in wrap(rv.note, tw)]
    elif ready:
        foot = ["  " + st.fg(SKY, f"{len(ready)} line{'s' if len(ready) != 1 else ''} ready.") + st.dim(" w saves.")]
    else:
        foot = ["  " + st.dim("Nothing is saved until you press w.")]
    if at >= len(cards):  # past the last card, or there was none
        if cards:
            out += ["  " + st.bold("That was the last one."), "  " + st.dim("↑ goes back to change an answer."), ""]
        else:
            out += ["  " + st.bold("Nothing new to suggest."), ""]
        out += [*foot, "",
                "  " + _chips(st, [("i", "answer a few questions", st.sel, st.ink)]),
                "  " + _chips(st, [("c", "hand the file to your agents", st.sel, st.ink)])]
        return out[:h]
    card, answer = cards[at], rv.answers.get(at)
    if card["kind"] == "suggestion":
        quotes = card.get("evidence", [])[:3 if h >= 26 else 2]
        if quotes:
            out.append("  " + st.bold(st.accent("YOU SAID")))
            for q in quotes:
                out += ["  " + st.accent("▌") + " " + x for x in wrap(f"“{q}”", tw - 2)]
            out.append("")
        seen = card["why"][:1].upper() + card["why"][1:] + (f", in {card['period']}" if card.get("period") else "") + "."
        out += ["  " + st.dim(x) for x in wrap(seen, tw)] + [""]
        head, text = f"SUGGESTED · {card['section']}", card["rule"]
        keys = [("a", "add", SKY, 16), ("e", "edit", BLUE, 16), ("s", "skip", 239, 255), ("n", "never", ACCENT, 16)]
    else:
        out += ["  " + st.dim(x) for x in wrap("Seen in your history: " + card["observed"] + ".", tw)] + [""]
        head, text = f"ONLY YOU CAN ANSWER · {card['section']}", card["question"]
        keys = [("e", "answer", BLUE, 16), ("s", "skip", 239, 255)]
    if answer and answer[0] == "add":
        out += _block(st, [("IN YOUR FILE" if not ready and rv.saved is not None else "ADDED") + f" · {card['section']}",
                           *wrap(answer[1], tw - 2)], w, NAVY, PAPER)
    elif answer:
        out += ["  " + st.bold("Skipped for now." if answer[0] == "skip" else "Never again."),
                *("  " + st.dim(x) for x in wrap(text, tw))]
    else:
        out += _block(st, [head, *wrap(text, tw - 2)], w)
    out += ["", "  " + _chips(st, keys), "", *foot]
    if not beside and ready:
        out += ["", ends("  " + st.bold(st.fg(FAINT, "ADDS TO HUMAN.md")), st.dim("p shows the file") + "  ", w)]
        for line in ready[-3:]:
            for x in wrap("- " + line, tw - 2):
                out.append(" " + (st.on(NAVY, SKY, "+", bold=True) + st.on(NAVY, PAPER, (" " + x).ljust(w - 3))
                                  if st.color else "+ " + x))
    nxt = [c for i, c in enumerate(cards) if i > at and i not in rv.answers][:3]
    if nxt and h - len(out) >= len(nxt) + 2:
        out += ["", "  " + st.bold(st.fg(FAINT, "UP NEXT"))]
        for c in nxt:
            text = c.get("rule") or c["question"]
            out.append("  " + st.fg(FAINT, "○ ") + st.dim(text if len(text) <= tw - 2 else text[:tw - 3] + "…"))
    return out[:h]


def file_lines(old: str, new: str) -> list[tuple[str, bool]]:
    """Every line of the file as it would be saved, and whether the change adds it."""
    return [(x[2:], x.startswith("+ ")) for x in difflib.ndiff(old.splitlines(), new.splitlines()) if x[:2] in ("  ", "+ ")]


def file_pane(st: Style, rv, w: int, h: int) -> list[str]:
    """HUMAN.md as it would be saved: the lines about to be added stand out, and nothing else changes."""
    rows: list[tuple[str, str]] = []
    for text, plus in file_lines(rv.old, rv.new()):
        kind = "+" if plus and text.startswith("- ") else ("#" if text.startswith("#") else "")
        rows += [(x, kind) for x in (wrap(text, w - 4) if text.strip() else [""])]
    ready = rv.ready()
    view = h - 3 - (1 if h >= 26 else 0)
    last = max((i for i, (_, k) in enumerate(rows) if k == "+"), default=0)
    top = max(0, min(len(rows) - view, last - view + 2))
    out = [""] if h >= 26 else []
    if not rows:
        out += ["  " + st.dim("No HUMAN.md yet."), "  " + st.dim("It is made when you save a line.")]
    for text, kind in rows[top:top + view]:
        if kind == "+":
            out.append(st.on(NAVY, SKY, "+", bold=True) + st.on(NAVY, PAPER, (" " + text).ljust(w - 1)) if st.color else "+ " + text)
        else:
            out.append("  " + (st.bold(st.fg(BLUE, text)) if kind == "#" else text))
    out += [""] * (h - 2 - len(out))
    state = (st.fg(SKY, f"{len(ready)} line{'s' if len(ready) != 1 else ''} ready")
             + st.dim(" · w saves" if rv.old.strip() else " · a new file · w saves") if ready
             else st.dim("saved" if rv.saved is not None else "no changes"))
    where = human.tilde(rv.path)
    where = where if len(where) <= w - 4 else "…" + where[-(w - 5):]
    return [*out[:h - 2], "  " + state, "  " + st.fg(FAINT, where)]

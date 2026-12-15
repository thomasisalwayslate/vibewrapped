"""The app's screens, as lines of text: a framed pane, the list on the left, the status line, the overview, search
and the HUMAN.md screen.

Each is a function from data and a size to lines of exactly that width, so console.py only reads keys and sets
panes side by side. Nothing here reads the index, the keyboard or a file.
"""

from __future__ import annotations

import difflib
from datetime import date

from . import __version__, brand, human, render, typed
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
           st.dim("q quits. Every screen is also a command:"), st.dim(typed("vibewrapped help"))]
    top = max(0, (rows - len(msg)) // 2)
    return "\n".join(([""] * top + [clip(" " + x, cols).rstrip() for x in msg])[:rows])


# ---------------------------------------------------------------- the start screen

def wordmark(st: Style, w: int) -> list[str]:
    """The logo as it is on the website: the name in half-block letters, white on a band of blue w cells wide.
    Five rows: the band starts and ends half a row above and below the letters."""
    letters = [" " + row for row in brand.rows()]
    if not st.color:
        return ["", *letters, ""]
    return [st.fg(DEEP, "▄" * w), *(st.on(DEEP, PAPER, row.ljust(w)) for row in letters), st.fg(DEEP, "▀" * w)]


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
    lw = brand.cells("vibewrapped") + 4  # the logo's band is the width of the pane
    inner = lw - 4
    mark = wordmark(st, lw - 2)
    # what it is for: one sentence a line when both do not fit on one
    lines = [says] if len(says) <= inner else [x for part in says.split(". ") for x in wrap(part.rstrip(".") + ".", inner)]
    below = [x for text, quiet in foot for x in ([st.dim(y) for y in wrap(text, inner)] if quiet else wrap(text, inner))]
    room = h - 2 - len(below) - 2  # the lines above the rule
    block = ["", *lines]
    if tools:
        rows = [st.fg(BLUE, "■") + " " + name for name in tools]
        if len(mark) + len(block) + 2 + len(rows) > room - 1:  # too many for a line each
            rows = _listed(tools, inner)
        block += ["", st.dim("Found on this computer"), *rows]
    for i, (text, quiet) in enumerate(facts):
        block += [""] * (i == 0) + [st.dim(x) if quiet else x for x in wrap(text, inner)]
    block = [*mark, *(" " + x for x in block)]
    top = max(1 if len(block) < room else 0, (room - len(block)) // 2)
    body = ([""] * top + block + [""] * room)[:room]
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


# ---------------------------------------------------------------- search

def _snippet(st: Style, hit: str, n: int) -> str:
    """A match in at most n cells, the matched words standing out. \x01 and \x02 mark where a match starts and ends."""
    out, seen, lit = [], 0, False
    for ch in " ".join((hit or "").split()):
        if ch == "\x01":
            out.append(st.mark("["))
            lit = True
        elif ch == "\x02":
            out.append("\x1b[0m" if st.color else "]")
            lit = False
        elif seen < n:
            out.append(ch)
            seen += 1
        else:
            break
    return "".join(out) + ("\x1b[0m" if lit and st.color else "")


def _short(text: str, n: int) -> str:
    """One line of at most n cells, with a mark when it was cut."""
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[:max(0, n - 1)] + "…"


def results(st: Style, rows: list[dict], at: int, said: str, narrow: list[tuple[str, str]], note: str, w: int,
            h: int) -> list[str]:
    """What a search found, or your recent conversations when nothing was asked: one chosen row, the rest around
    it. `said` is what was searched for; `narrow` is each way to narrow it, as (its key, what it is set to)."""
    tw = w - 4
    out = [""] if h >= 26 else []
    out += ["  " + st.bold(_short(f"“{said}”" if said else "Recent conversations", tw)),
            "  " + clip(st.dim(" · ").join(f"{k} {st.dim(v)}" for k, v in narrow), tw).rstrip(), ""]
    foot = ["", *("  " + x for x in wrap(note, tw)[:3])] if note else []
    if not rows:
        tip = ("No matches. Try fewer words, one you remember exactly, or a wider period." if said else
               "No conversations here. Try a wider period, or another project.")
        return [*out, *("  " + st.dim(x) for x in wrap(tip, tw)), *foot][:h]
    per = 4 if said else 3
    n = max(1, (h - len(out) - len(foot)) // per)
    top = (at // n) * n
    for i, r in enumerate(rows[top:top + n], top):
        on = i == at
        bar = (st.accent("▌") if st.color else "❯") if on else " "
        if said:
            when = (r["timestamp"] or "")[:10]
            where = " · ".join(x for x in (r["source"], r["project"]) if x)
            first = f"{when}  {render.who_label(st, r)}  {st.dim(where)}"
            out += [f" {bar}{st.bold(first) if on and not st.color else first}",
                    "  " + st.dim(_short(r["title"], tw)),
                    "  " + _snippet(st, r["hit"], tw), ""]
        else:
            when = render.local_time(r["ended_at"], "%Y-%m-%d %H:%M")
            title = _short(r["title"] or "(no title)", max(8, tw - len(when) - 2))
            meta = " · ".join(x for x in (r["source"], r["project"], f"{r['n_human']} from you") if x)
            out += [f" {bar}{st.dim(when)}  {st.bold(title) if on else title}", "  " + st.dim(meta), ""]
    return [*out[:h - len(foot)], *foot][:h]


def conversation(st: Style, talk: dict, w: int) -> tuple[list[str], int]:
    """Part of a conversation as lines: who said what, in order, with the message you came for marked.
    Returns the lines and the line that message starts on."""
    tw, ses, msgs = w - 9, talk["session"], talk["messages"]
    out = ["  " + st.bold(_short(ses["title"] or ses["id"], w - 4)),
           "  " + st.dim(" · ".join(x for x in (ses["source"], ses["project"], (ses["started_at"] or "")[:10],
                                                render.kept_label(ses.get("kept"))) if x)), ""]
    if msgs and msgs[0]["seq"] > 0:
        out += ["  " + st.dim(f"[  earlier messages ({msgs[0]['seq']} before these)"), ""]
    at = len(out)
    for m in msgs:
        mine = m["seq"] == talk["seq"] and talk.get("mark", True)
        if mine:
            at = len(out)
        mark = (st.accent("▸") if st.color else ">") if mine else " "
        out.append(f" {mark}{st.dim(str(m['seq']).rjust(5))} {render.who_label(st, m)}"
                   + st.dim("  " + render.local_time(m["timestamp"], "%d %b %H:%M")))
        text, cap = m["text"], (6000 if mine else 1500)
        body = text if len(text) <= cap else text[:cap]
        for para in body.split("\n"):
            out += ["        " + x for x in (wrap(para, tw) if para.strip() else [""])]
        if len(text) > cap:
            out.append("        " + st.dim(typed(f"… {len(text) - cap:,} more characters: vibewrapped show {ses['id']} {m['ref']} --full")))
        did = [c for c in talk.get("tool_calls") or [] if c["after_seq"] == m["seq"]]
        if did:
            out.append("        " + st.dim(render.tools_line(did, tw)))
        out.append("")
    if msgs and msgs[-1]["seq"] < talk["last_seq"]:
        out.append("  " + st.dim(f"]  later messages ({talk['last_seq'] - msgs[-1]['seq']} after these)"))
    if not msgs:
        out.append("  " + st.dim("Nothing to read here."))
    return out, at


# ---------------------------------------------------------------- the HUMAN.md screen

def _chips(st: Style, items: list[tuple[str, str, int, int]]) -> str:
    return "   ".join((st.on(ground, code, f" {k} ", bold=True) if st.color else f"[{k}]") + f" {what}"
                      for k, what, ground, code in items)


def _block(st: Style, lines: list[str], w: int, ground: int = ACCENT, code: int = 16) -> list[str]:
    """Lines on a painted band, one cell in from each side of the pane."""
    return [" " + (st.on(ground, code, ("  " + x).ljust(w - 2), bold=True) if st.color else "  " + x) for x in ["", *lines, ""]]


def human_pane(st: Style, rv, w: int, h: int, beside: bool) -> list[str]:
    """The HUMAN.md screen: the file is yours, so this only offers to add a line you type. `beside` says the file
    is shown in a pane of its own; without it, the lines about to be saved are listed here."""
    tw = w - 4
    out = [""] if h >= 26 else []
    out += ["  " + st.bold(x) if i == 0 else "  " + st.dim(x) for i, x in enumerate(
        wrap("Every line in this file is yours. Nothing is written for you, and nothing is added without a save.", tw))]
    out += ["", "  " + _chips(st, [("a", "add a line", SKY, 16)]) + st.dim("  in your own words")]
    if rv.lines:
        out.append("  " + _chips(st, [("u", "undo", 239, 255)]) + st.dim("  take back the last one"))
    out += ["  " + _chips(st, [("w", "save", BLUE, 16)]),
            "  " + _chips(st, [("c", "connect", st.sel, st.ink)]) + st.dim("  hand the file to your agents"), ""]
    ready = rv.ready()
    if rv.note:
        out += ["  " + x for x in wrap(rv.note, tw)]
    elif ready:
        out += ["  " + st.fg(SKY, f"{len(ready)} line{'s' if len(ready) != 1 else ''} ready.") + st.dim(" w saves.")]
    else:
        out += ["  " + st.dim("Nothing is saved until you press w.")]
    if not beside and ready:
        out += ["", ends("  " + st.bold(st.fg(FAINT, "ADDS TO HUMAN.md")), st.dim("p shows the file") + "  ", w)]
        for line in ready[-3:]:
            for x in wrap("- " + line, tw - 2):
                out.append(" " + (st.on(NAVY, SKY, "+", bold=True) + st.on(NAVY, PAPER, (" " + x).ljust(w - 3))
                                  if st.color else "+ " + x))
    if h - len(out) >= len(human.SECTIONS) + 3:
        out += ["", "  " + st.bold(st.fg(FAINT, "SECTIONS"))]
        out += ["  " + st.fg(FAINT, f"{n} ") + st.dim(name) for n, name in enumerate(human.SECTIONS, 1)]
    if h - len(out) >= 5:
        out += ["", "  " + st.bold(st.fg(FAINT, "FIND WHAT TO WRITE")),
                "  " + st.dim("Search    what you said, in your own words"),
                "  " + st.dim("Friction  what you keep correcting")]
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

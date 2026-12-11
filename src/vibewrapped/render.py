"""Terminal rendering. Plain ANSI, no dependencies; colour turns off when piped or NO_COLOR is set."""

from __future__ import annotations

import os
import re
import shutil
import sys
from datetime import date, datetime, timedelta

from .core import parse_ts

RAMP = [61, 98, 135, 171]  # heatmap / bar shades, dim to bright
ACCENT = 141
MUTED = 245
WARN = 179


class Style:
    def __init__(self, color: bool | None = None):
        if color is None:
            if os.environ.get("FORCE_COLOR"):
                color = True
            else:
                color = sys.stdout.isatty() and not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"
        self.color = color

    def fg(self, code: int, s: str) -> str:
        return f"\x1b[38;5;{code}m{s}\x1b[0m" if self.color else s

    def bold(self, s: str) -> str:
        return f"\x1b[1m{s}\x1b[0m" if self.color else s

    def dim(self, s: str) -> str:
        return self.fg(MUTED, s)

    def accent(self, s: str) -> str:
        return self.fg(ACCENT, s)


def width() -> int:
    return min(shutil.get_terminal_size((100, 24)).columns, 110)


_ANSI = re.compile(r"\x1b\[[0-9;]*m")


def vlen(s: str) -> int:
    return len(_ANSI.sub("", s))


def pad(s: str, n: int) -> str:
    return s + " " * max(0, n - vlen(s))


_GRAPHIC = set("█░▁▂▃▄▅▆▇■·▒▓")


def _cut(line: str, n: int) -> str:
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
            out.append(_cut(line, w - 1) + "…")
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


def bar(st: Style, frac: float, n: int = 18, code: int = RAMP[2]) -> str:
    frac = max(0.0, min(1.0, frac or 0))
    full = int(round(frac * n))
    return st.fg(code, "█" * full) + st.dim("░" * (n - full))


SPARK = "▁▂▃▄▅▆▇█"


def spark(st: Style, values: list[float], code: int = RAMP[2]) -> str:
    top = max(values) if values else 0
    if not top:
        return st.dim(SPARK[0] * len(values))
    return st.fg(code, "".join(SPARK[min(7, int(v / top * 7.999))] if v else " " for v in values))


def heatmap(st: Style, daily: dict[str, float], end: date, weeks: int) -> list[str]:
    """GitHub-style grid: one column per week (Monday first), one row per weekday."""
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
    lines = ["      " + st.dim(head[:weeks + 3])]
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
                row.append(st.fg(238, "·") if lv == 0 else st.fg(RAMP[lv - 1], "■"))
            else:
                row.append("·" if lv == 0 else plain[lv])
        lines.append(f"  {st.dim(label.ljust(3))} " + "".join(row))
    legend = " ".join(st.fg(c, "■") for c in RAMP) if st.color else "░ ▒ ▓ █"
    lines.append("      " + st.dim("less ") + legend + st.dim(" more"))
    return lines


def grid(st: Style, pairs: list[tuple[str, str]], cols: int = 2, label_w: int = 19, cell_w: int = 36) -> list[str]:
    if width() < 2 + cols * cell_w:
        cols = 1
    out, row = [], []
    for k, v in pairs:
        row.append(pad(st.dim(k.ljust(label_w)) + st.bold(v), cell_w))
        if len(row) == cols:
            out.append("  " + "".join(row).rstrip())
            row = []
    if row:
        out.append("  " + "".join(row).rstrip())
    return out


def header(st: Style, title: str, subtitle: str) -> list[str]:
    return ["", f" {st.accent(st.bold('vibewrapped'))}{st.bold(' ' + title) if title else ''}  {st.dim('·  ' + subtitle)}", ""]


def period_label(p: dict) -> str:
    days = p.get("days")
    named = {None: "all time", 1: "today", 7: "this week", 30: "this month", 365: "this year"}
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
    return lines


# ---------------------------------------------------------------- views


def overview(st: Style, d: dict) -> str:
    srcs = ", ".join(s["source"] for s in d["sources"]) or "no sources found"
    out = header(st, "", f"{period_label(d['period'])}  ·  {srcs}")
    end = date.fromisoformat(d["period"]["end"])
    weeks = 53 if width() >= 64 else 26
    if d["period"]["days"] is not None:
        weeks = min(weeks, max(4, (d["period"]["days"] + 6) // 7 + 1))
    out += heatmap(st, d["daily_hours"], end, weeks)
    out.append("")
    days = d["period"]["days"]
    pairs = [
        ("Hours at the keys", f"{d['hours']:,.0f}h"), ("Sessions", f"{d['sessions']:,}"),
        ("Active days", f"{d['active_days']}" + (f" / {days}" if days else "")), ("Prompts typed", f"{d['prompts']:,}"),
        ("Current streak", f"{d['current_streak']} days"), ("Longest streak", f"{d['longest_streak']} days"),
    ]
    out += grid(st, pairs)
    if d["busiest_day"]:
        out += grid(st, [("Busiest day", f"{nice_date(d['busiest_day']['date'])} · {d['busiest_day']['hours']}h")], cols=1)
    ls = d["longest_session"]
    if ls and ls["minutes"]:
        title = (ls["title"] or "").strip()
        title = title if len(title) <= 40 else title[:39] + "…"
        extra = " · ".join(x for x in (ls["project"], f"“{title}”" if title else "") if x)
        out += grid(st, [("Longest session", f"{dur(ls['minutes'])}" + (st.dim(f"  {extra}") if extra else ""))], cols=1)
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
        out += grid(st, [("Tokens", num(t["total"]) + (st.dim("  " + " · ".join(notes)) if notes else ""))], cols=1)
    if d["models"]:
        fav = d["models"][0]
        others = ", ".join(m["model"] for m in d["models"][1:3])
        out += grid(st, [("Favorite model", fav["model"] + (st.dim(f"  then {others}") if others else ""))], cols=1)
    out.append("")
    if d["sources"]:
        narrow = width() < 80
        for i, s in enumerate(d["sources"][:6]):
            label = "Tools" if i == 0 else ""
            extra = f"{s['hours']:,.0f}h" if narrow else f"{s['hours']:,.0f}h · {s['sessions']} sessions"
            out.append(f"  {st.dim(label.ljust(19))}{s['source'][:13].ljust(14)}{bar(st, s['share'], 8 if narrow else 18)} "
                       f"{st.bold(f'{s['share']:>4.0%}')}  {st.dim(extra)}")
    hours = d["by_hour"]
    if any(hours):
        peak = max(range(24), key=lambda h: hours[h] + hours[(h + 1) % 24])
        label = st.dim("Your day".ljust(19))
        out.append(f"  {label}{spark(st, hours)}  {st.dim(f'peak {peak:02d}:00–{(peak + 2) % 24:02d}:00')}")
        out.append("  " + " " * 19 + st.dim("0     6     12    18   23"))
    out.append("")
    out.append(f"  {st.accent('✦')} {d['fun_fact']}")
    out.append("")
    out.append("  " + st.dim("more  ") + st.dim(" · ").join(
        st.bold(c) for c in ("limits", "friction", "projects", "profile", "card", "search"))
        + (st.dim("   e.g. vibewrapped limits") if width() >= 90 else ""))
    out.append("")
    return fit("\n".join(out))


def limits(st: Style, d: dict, period: dict) -> str:
    out = header(st, "limits", period_label(period))
    out.append(f"  {st.bold('Usage limits')}")
    if d["hits_total"]:
        line = f"Hit {st.bold(str(d['hits_total']))} times"
        if d["blocked_hours"]:
            line += f" · ~{st.bold(f'{d['blocked_hours']:,.0f}h')} until you were back"
        if d["median_wait_minutes"] is not None:
            line += st.dim(f" (usually {dur(d['median_wait_minutes'])})")
        if d["switched_tools"]:
            line += f" · switched tools {d['switched_tools']}×"
        out.append("    " + line)
        by_src: dict[str, list[str]] = {}
        for h in d["hits"]:
            by_src.setdefault(h["source"], []).append(f"{h['window']} ×{h['count']}")
        for s, parts in by_src.items():
            out.append(f"    {st.dim(s.ljust(14))}{' · '.join(parts)}")
        hrs = d["hits_by_hour"]
        wk = d["hits_by_weekday"]
        top_day = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][max(range(7), key=lambda i: wk[i])]
        out.append(f"    {st.dim('When'.ljust(14))}{spark(st, hrs, code=WARN)}  {st.dim('most on ' + top_day)}")
        out.append(f"    {' ' * 14}{st.dim('0     6     12    18   23')}")
    else:
        out.append("    " + st.dim("No usage-limit hits recorded in this period."))
    if d["windows"]:
        out.append("")
        out.append(f"  {st.bold('Windows')}  {st.dim('(readings your tools logged)')}")
        for w in d["windows"]:
            label = f"{w['source']} {w['window']}"
            now = ""
            if w["latest"] is not None:
                now = f"last {w['latest']:.0f}%"
                if w["resets_at"]:
                    now += f" · reset {local_time(w['resets_at'])}"
            typ = w["typical_peak"] or 0
            out.append(f"    {st.dim(label[:18].ljust(19))}peak {bar(st, w['peak'] / 100, 10, WARN if w['peak'] >= 90 else RAMP[2])} "
                       f"{st.bold(f'{w['peak']:>3.0f}%')}   typical day {bar(st, typ / 100, 10)} {typ:>3.0f}%   {st.dim(now)}")
    c = d["context"]
    if c["sessions"]:
        out.append("")
        out.append(f"  {st.bold('Context')}")
        share = c["compacted"] / c["sessions"]
        out.append(f"    {st.dim('Compacted'.ljust(14))}{c['compacted']} of {c['sessions']} sessions ({share:.0%})"
                   + (st.dim(f" · up to {c['max_compactions']}× in one · after ~{c['avg_prompts_when_compacted']} prompts")
                      if c["compacted"] else ""))
        if c["overflows"]:
            out.append(f"    {st.dim('Overflowed'.ljust(14))}{c['overflows']}× the prompt didn't fit the model's context")
    if d["api_errors"]:
        out.append("")
        errs = " · ".join(f"{e['kind']} {e['count']}" for e in d["api_errors"][:6])
        out.append(f"  {st.bold('API errors')}    {errs}")
    out.append("")
    out.append(f"  {st.bold('What it means')}  {st.dim('(rules of thumb, not verdicts)')}")
    for n in d["notes"]:
        lines = wrap(n, width() - 10, "      ")
        lines[0] = "    " + st.accent("•") + " " + lines[0].lstrip()
        out += lines
    out.append("")
    return fit("\n".join(out))


def projects(st: Style, rows: list[dict], period: dict) -> str:
    out = header(st, "projects", period_label(period))
    if not rows:
        return "\n".join(out + ["  " + st.dim("Nothing in this period."), ""])
    name_w = min(26, max(10, max(len(r["project"]) for r in rows) + 2))
    out.append(st.dim(f"  {'project'.ljust(name_w)}{'hours'.rjust(7)}  {'share'.ljust(16)}  {'sessions':>8}  {'last':>10}  tools"))
    for r in rows:
        out.append(f"  {r['project'][:name_w - 2].ljust(name_w)}{st.bold(f'{r['hours']:>6.1f}h')}  {bar(st, r['share'], 12)} "
                   f"{r['share']:>3.0%}  {r['sessions']:>8}  {st.dim(r['last_active'][5:]):>10}  {st.dim(', '.join(r['sources']))}")
    out.append("")
    return fit("\n".join(out))


def friction(st: Style, d: dict, period: dict) -> str:
    out = header(st, "friction", period_label(period))
    out.append(f"  You pushed back on {st.bold(f'{d['pushback_rate']:.1%}')} of replies "
               + st.dim(f"({d['pushbacks']:,} of {d['prompts']:,} prompts)"))
    out.append(f"  You stopped {st.bold(str(d['interrupts']))} turns and rejected "
               f"{st.bold(str(d['rejected_tool_calls']))} tool calls")
    if d["themes"]:
        out.append("")
        out.append(f"  {st.bold('What you correct most')}")
        top = d["themes"][0]["count"] or 1
        for t in d["themes"][:6]:
            ex = t["examples"][0] if t["examples"] else ""
            ex = ex if len(ex) <= 60 else ex[:59] + "…"
            out.append(f"    {t['theme'][:22].ljust(23)}{bar(st, t['count'] / top, 10)} {t['count']:>4}  {st.dim('“' + ex + '”' if ex else '')}")
    out.append("")
    fail = f"{d['tool_failure_rate']:.1%} failed"
    den = " · ".join(f"{k} {v}" for k, v in list(d["denials"].items())[:3])
    out.append(f"  {st.bold('Tool calls')}      {d['tool_calls']:,} · {fail}" + (st.dim(f" · blocked: {den}") if den else ""))
    if d["failing_commands"]:
        parts = [f"{c['command']} {c['rate']:.0%} of {c['runs']}" for c in d["failing_commands"][:4]]
        out.append(f"  {st.bold('Failing most')}    " + st.dim(" · ").join(parts))
    if d["rule_candidates"]:
        out.append("")
        out.append(f"  {st.accent('✦')} Recurring: {', '.join(d['rule_candidates'])}. Ask your agent to "
                   + st.bold("“turn my vibewrapped friction into rules”") + ".")
    out.append("")
    return fit("\n".join(out))


def search(st: Style, rows: list[dict], query: str) -> str:
    out = ["", f" {st.accent(st.bold('vibewrapped'))} {st.bold('search')}  {st.dim('·  ' + query)}", ""]
    if not rows:
        return "\n".join(out + ["  " + st.dim("No matches."), ""])
    for r in rows:
        who = st.accent("you") if r["author"] == "human" else st.dim("ai ")
        meta = " · ".join(x for x in (r["source"], r["project"], (r["title"] or "")[:50]) if x)
        out.append(f"  {st.dim((r['timestamp'] or '')[:10])}  {who}  {st.dim(meta)}")
        snip = " ".join((r["hit"] or "").split())
        snip = snip.replace("\x01", "\x1b[1;38;5;141m" if st.color else "[").replace("\x02", "\x1b[0m" if st.color else "]")
        out.append(f"      {snip}")
        out.append(st.dim(f"      session {r['session_id']} · message {r['seq']}"))
    out.append("")
    return fit("\n".join(out))


def profile(st: Style, sig: dict, rules: list[dict], changes: dict | None = None) -> str:
    out = header(st, "profile", period_label(sig.get("period") or {"days": None}))
    if not sig.get("enough_data"):
        return "\n".join(out + ["  " + st.dim(f"Not enough history yet ({sig.get('prompts', 0)} prompts; needs ~20)."), ""])
    w, r, j, s = sig["writing"], sig["rhythm"], sig["juggling"], sig["steering"]
    out.append(f"  {st.bold('How you write')}")
    out += grid(st, [("Typical prompt", f"{w['median_words']:.0f} words"), ("Questions", f"{w['question_share']:.0%}"),
                     ("Several asks", f"{w['multi_ask_share']:.0%}"), ("All lowercase", f"{w['lowercase_share']:.0%}")])
    if w["languages"]:
        out += grid(st, [("Languages", ", ".join(f"{x['language']} {x['share']:.0%}" for x in w["languages"]))], cols=1)
    if sig["asks"]:
        out += grid(st, [("You ask to", ", ".join(a["verb"] for a in sig["asks"][:6]))], cols=1)
    out.append("")
    out.append(f"  {st.bold('Rhythm')}")
    out += grid(st, [("Busiest hours", r["peak_hours"]), ("Late night", f"{r['night_share']:.0%}"),
                     ("Focus block", f"~{dur(r['median_focus_block_min'])}"), ("Weekends", f"{r['weekend_share']:.0%}"),
                     ("Projects a day", f"~{j['median_projects_per_day']:.0f} (max {j['max_projects_per_day']})"),
                     ("Session hops", f"{j['switch_rate']:.0%} of prompts")])
    out.append("")
    out.append(f"  {st.bold('How you steer')}")
    out += grid(st, [("Quick go-aheads", f"{s['confirm_share']:.0%}"), ("Ask to explain", f"{s['explain_share']:.0%}"),
                     ("Pushback", f"{s['pushback_rate']:.1%}"), ("Stops / session", f"{s['interrupts_per_session']:.1f}")])
    out.append("")
    if changes and changes.get("items"):
        n = changes["days"]
        out.append(f"  {st.bold('Since last month')}  {st.dim(f'(the last {n} days against the {n} before)')}")
        for x in changes["items"]:
            lines = wrap(x["text"], width() - 10, "      ")
            lines[0] = "    " + st.accent("↑" if x["direction"] == "up" else "↓") + " " + lines[0].lstrip()
            out += lines
        out.append("")
    out.append(f"  {st.bold('How an AI could adapt to you')}  {st.dim('(suggestions from your patterns)')}")
    for x in rules or [{"rule": "No strong patterns yet.", "why": ""}]:
        lines = wrap(x["rule"], width() - 10, "      ")
        lines[0] = "    " + st.accent("•") + " " + lines[0].lstrip()
        out += lines
        if x["why"]:
            out.append("      " + st.dim("because " + x["why"]))
    out.append("")
    return fit("\n".join(out))


def voice(st: Style, v: dict) -> str:
    out = header(st, "voice", period_label(v.get("period") or {"days": None}))
    if not v.get("enough_data"):
        return "\n".join(out + ["  " + st.dim("Not enough writing yet (needs ~20 prompts, or --samples with a few "
                                               "hundred words)."), ""])
    cols = [(name, t) for name, t in (("with AI", v["chat"]), ("to people", v["written"])) if t]
    lw = 24 if width() >= 80 else 20
    cw = max(12, min(24 if len(cols) == 2 else 40, (width() - 2 - lw) // len(cols)))

    def cut(s: str, n: int) -> str:
        return s if len(s) <= n - 1 else s[:n - 2] + "…"

    def row(label: str, cells: list[str]):
        out.append("  " + st.dim(cut(label, lw).ljust(lw)) + "".join(pad(st.bold(cut(c, cw)), cw) for c in cells).rstrip())

    out.append("  " + st.bold("How you write".ljust(lw)) + "".join(st.dim(n.ljust(cw)) for n, _ in cols).rstrip())

    def rate(x: float) -> str:
        return "never" if x == 0 else f"{x:.1f} / 1k words"

    row("Sentence (median)", [f"{t['median_sentence_words']:.0f} words" for _, t in cols])
    row("Message (median)", [f"{t['median_words']:.0f} words" for _, t in cols])
    row("All lowercase", [f"{t['lowercase_share']:.0%}" for _, t in cols])
    row("Contractions", ["–" if t["contractions_share"] is None else f"{t['contractions_share']:.0%}" for _, t in cols])
    row("Em dashes", [rate(t["em_dash_per_1k"]) for _, t in cols])
    row("Exclamation marks", [rate(t["exclamation_per_1k"]) for _, t in cols])
    row("Emoji", [rate(t["emoji_per_1k"]) for _, t in cols])
    row("Languages", [", ".join(f"{x['language']} {x['share']:.0%}" for x in t["languages"]) or "–" for _, t in cols])
    row("Opens · signs off", [" · ".join(next(iter(t[k]), "–") for k in ("greetings", "signoffs")) for _, t in cols])
    row("Words you reach for", [", ".join(m["word"] for m in t["markers"][:4]) or "–" for _, t in cols])
    row("Phrases you repeat", [", ".join(t["phrases"][:3]) or "–" for _, t in cols])
    out.append("")
    out.append(f"  {st.bold('How an AI should write as you')}  {st.dim('(from your corrections and habits)')}")
    for x in v["rules"] or [{"rule": "No strong patterns yet.", "why": ""}]:
        lines = wrap(x["rule"], width() - 10, "      ")
        lines[0] = "    " + st.accent("•") + " " + lines[0].lstrip()
        out += lines
        if x["why"]:
            out += [st.dim(ln) for ln in wrap("because " + x["why"], width() - 10, "      ")]
    if v["never"]:
        shown = ", ".join(v["never"][:8]) + (f" (+{len(v['never']) - 8} more)" if len(v["never"]) > 8 else "")
        out += ["", f"  {st.bold('Words you never use')}  {st.dim('(so an AI shouldn’t either)')}"]
        out += [st.dim(ln) for ln in wrap(shown, width() - 10, "    ")]
    if v["examples"]:
        out += ["", f"  {st.bold('Examples from your samples')}"] + ["    " + st.dim("“" + e + "”") for e in v["examples"]]
    s = v["sources"]
    made = " and ".join(x for x in (f"{s['prompts']:,} prompts" if v["chat"] else "",
                                    f"{s['samples']:,} writing samples" if v["written"] else "") if x)
    note = ("Prompts alone show your chat register; add --samples FOLDER for how you write to people."
            if not v["written"] else "Where the columns differ, voice.md tells agents to follow your samples.")
    out += [""] + [st.dim(ln) for ln in wrap(f"From {made}. {note}", width() - 4, "  ")] + [""]
    return fit("\n".join(out))

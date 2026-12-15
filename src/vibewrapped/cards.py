"""Shareable cards: one summary, several looks. None of them show project names or message text."""

from __future__ import annotations

from datetime import date, timedelta

from . import NAME, SITE
from .render import ACCENT, BAR, BLUE, Style, bar, fit, heatmap, num, pad, period_label, spark, vlen, width

WARN = ACCENT  # a limit that was hit


class Card(Style):
    """Cards are read, not acted on: their headings are blue, like the rest of what you read in the terminal.
    Orange stays for a limit that was hit."""

    def accent(self, s: str) -> str:
        return self.fg(BLUE, s)

STYLES = ("wrapped", "character", "receipt", "tiles", "heatmap", "compact")


# --- shared bits -----------------------------------------------------------------------------------------------

def _year(d: dict) -> str:
    return period_label(d["period"])


def _months(d: dict) -> tuple[list[float], str]:
    """Hours per month for the twelve months up to the period's end, and a 'Jan → Dec' caption."""
    end = date.fromisoformat(d["period"]["end"])
    if d["period"].get("year"):
        end = date(d["period"]["year"], 12, 31)  # a calendar year runs January to December
    keys, y, m = [], end.year, end.month
    for _ in range(12):
        keys.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    keys.reverse()
    hours = {k: 0.0 for k in keys}
    for day, h in d["daily_hours"].items():
        if day[:7] in hours:
            hours[day[:7]] += h
    first, last = date.fromisoformat(keys[0] + "-01"), date.fromisoformat(keys[-1] + "-01")
    return list(hours.values()), f"{first:%b} → {last:%b}"


def _stretch(values: list[float], k: int) -> list[float]:
    return [v for v in values for _ in range(k)]


def _box(st: Style, rows: list[str], inner: int, title: str = "") -> list[str]:
    if title:
        top = st.dim("╭─ ") + st.accent(st.bold(title)) + st.dim(" " + "─" * max(0, inner - 1 - len(title)) + "╮")
    else:
        top = st.dim("╭" + "─" * (inner + 2) + "╮")
    return [top, *(st.dim("│ ") + pad(r, inner) + st.dim(" │") for r in rows), st.dim("╰" + "─" * (inner + 2) + "╯")]


def _done(lines: list[str]) -> str:
    return fit("\n".join(["", *("  " + ln for ln in lines), ""]))


def _top_model(d: dict) -> str:
    return d["models"][0]["model"] if d.get("models") else "—"


def _back(lim: dict) -> str:
    """The typical gap between a limit and your next prompt: when you were back, not how long you waited."""
    m = lim.get("median_minutes_until_next_prompt")
    if not m:
        return ""
    return f"~{m / 60:.0f}h" if m >= 90 else f"~{m:.0f}m"


FOR_FUN = "The archetype is for fun: a name made from when you work and how you prompt."


# Each archetype is a mark, typed in plain ASCII so it is the same in the terminal, the slides and the share card,
# and one measured rule. The one whose number is furthest past its line wins.
MARKS = {"The Boomerang": "<", "The Conductor": "|||", "The Night Shift": ")", "The Early Bird": "^",
         "The One-Worder": ">_", "The Novelist": "==", "The Marathoner": "~", "The Back-seat Driver": "!",
         "The All-Rounder": "+", "The Newcomer": "?"}


def persona(d: dict, sig: dict | None) -> dict:
    """The archetype in full: its title, its mark, the sentence that earned it, and the facts behind it. From
    behaviour only (timestamps, tools, lengths, stops), never from what a message meant. `sig` may carry the
    period's `moments`; without them the rules that need them sit out."""
    if not sig or not sig.get("enough_data"):
        return {"title": "The Newcomer", "mark": MARKS["The Newcomer"], "facts": ["not enough history yet"],
                "line": "Not enough history yet for an archetype. Come back in a few weeks."}
    r, w, s = sig["rhythm"], sig["writing"], sig["steering"]
    m = sig.get("moments") or {}
    days = max(1, d["active_days"])
    prompts = max(1, d["prompts"])
    trips, par = m.get("round_trip_days", 0), m.get("parallel_share", 0.0)
    stops = m.get("interrupts", round(s["interrupts_per_session"] * d["sessions"])) + m.get("queued", 0)
    compacted = m.get("compacted_share", 0.0)
    # (title, how far past its line, short fact, the sentence)
    rules = [
        ("The Boomerang", trips / days / 0.15 if trips >= 5 else 0, f"{trips} round-trip days",
         f"On {trips} days you left for another tool and came back within ten minutes."),
        ("The Conductor", par / 0.25, f"{par:.0%} of quarter-hours in parallel",
         f"In {par:.0%} of the quarter-hours you were at it, two or more conversations were going."),
        ("The Night Shift", r["night_share"] / 0.3, f"{r['night_share']:.0%} after 10pm",
         f"{r['night_share']:.0%} of your time with AI came after 10pm."),
        ("The Early Bird", r["early_share"] / 0.2, f"{r['early_share']:.0%} before 9am",
         f"{r['early_share']:.0%} of your time with AI came between 5 and 9am."),
        ("The One-Worder", w["short_share"] / 0.45, f"{w['short_share']:.0%} five words or fewer",
         f"{w['short_share']:.0%} of your prompts were five words or fewer."),
        ("The Novelist", w["median_words"] / 40, f"{w['median_words']:.0f}-word prompts",
         f"Your typical prompt ran to {w['median_words']:.0f} words."),
        ("The Marathoner", compacted / 0.2, f"{compacted:.0%} of conversations compacted",
         f"{compacted:.0%} of your conversations ran long enough to be compacted."),
        ("The Back-seat Driver", stops / prompts / 0.08, f"{stops} stops and interjections",
         f"{stops} times you stopped the AI or typed while it was still working."),
    ]
    title, score, fact, line = max(rules, key=lambda x: x[1])
    if score < 1:
        title, fact, line = ("The All-Rounder", f"{days} days with AI",
                             "No one habit stood out: a little of everything, on " f"{days} days.")
    words = w["median_words"]
    facts = [fact, f"peak {r['peak_hours']}", f"{words:.0f}-word prompts" if words < 12 else f"{words:.0f}-word briefs"]
    return {"title": title, "mark": MARKS[title], "facts": facts, "line": line}


def archetype(d: dict, sig: dict | None) -> tuple[str, list[str]]:
    """A playful name for how someone works, plus the facts behind it. It belongs to the Wrapped and its share
    cards and nowhere else: nothing that advises, measures or writes HUMAN.md reads it."""
    p = persona(d, sig)
    return p["title"], p["facts"]


def signature_move(sig: dict | None) -> tuple[str, str] | None:
    """The habit that stands out most: a short name and the number behind it. Every one comes from how the
    prompts are shaped and timed (length, order, the clock), never from guessing what a message meant."""
    if not sig or not sig.get("enough_data"):
        return None
    w, r, j = sig["writing"], sig["rhythm"], sig["juggling"]
    focus = r.get("median_focus_block_min") or 0
    if j["switch_rate"] >= 0.2:
        return "Session hopping", f"{j['switch_rate']:.0%} of prompts switch session"
    if w["short_share"] >= 0.45:
        return "The five-word prompt", f"{w['short_share']:.0%} are five words or fewer"
    if w["long_share"] >= 0.2:
        return "The long brief", f"{w['long_share']:.0%} run past 100 words"
    if r["night_share"] >= 0.3:
        return "Night shifts", f"{r['night_share']:.0%} after 10pm"
    if w["question_share"] >= 0.3:
        return "Asking first", f"{w['question_share']:.0%} are questions"
    if w["multi_ask_share"] >= 0.2:
        return "Three asks in one", f"{w['multi_ask_share']:.0%} bundle several asks"
    if focus >= 120:
        return "The long sit", f"{focus // 60}h {focus % 60:02d}m focus blocks"
    return "Steady hands", f"{w['median_words']:.0f}-word prompts"


# --- styles ----------------------------------------------------------------------------------------------------

def _fit_facts(facts: list[str], width: int) -> str:
    """As many of the facts as fit on one line, the one that earned the name first."""
    while len(facts) > 1 and len(" · ".join(facts)) > width:
        facts = facts[:-1]
    return " · ".join(facts)


def wrapped(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    inner = 52
    months, span = _months(d)
    title, facts = archetype(d, sig)
    top = d["sources"][0] if d["sources"] else None
    peak = sig["rhythm"]["peak_hours"] if sig and sig.get("enough_data") else "—"
    label = lambda k: st.dim(k.upper().ljust(16))  # noqa: E731
    rows = [
        st.accent(st.bold(f"✦ YOUR {_year(d)} IN AI")),
        "",
        st.bold(f"≈{d['hours']:,.0f} hours") + st.dim(" with AI, over ") + st.bold(str(d["active_days"])) + st.dim(" days"),
        spark(st, _stretch(months, 3)) + "  " + st.dim(span),
        "",
        label("top tool") + (f"{top['source']}  " + st.dim(f"{top['share']:.0%}") if top else "—"),
        label("top model") + _top_model(d),
        label("longest streak") + f"{d['longest_streak']} days",
        label("peak hours") + peak,
        label("limits hit") + f"{lim['hits_total']}×" + (st.dim(f"  back after {_back(lim)}") if _back(lim) else ""),
        "",
        st.dim("you are ") + st.accent(st.bold(f"{MARKS.get(title, '')}  {title.upper()}")),
        st.dim(_fit_facts(facts, inner)),
        "",
        st.dim(SITE),
    ]
    return _done(_box(st, rows, inner))


def character(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    inner = 50
    title, _ = archetype(d, sig)
    if not sig or not sig.get("enough_data"):
        return wrapped(st, d, lim, fr, sig)
    r, w, j = sig["rhythm"], sig["writing"], sig["juggling"]
    focus = r.get("median_focus_block_min") or 0
    stats = [
        ("Endurance", d["longest_streak"] / 30, f"{d['longest_streak']}-day streak"),
        ("Focus", focus / 180, f"{focus // 60}h {focus % 60:02d}m blocks"),
        ("Juggling", j["max_projects_per_day"] / 6, f"{j['max_projects_per_day']} projects a day"),
        ("Night owl", r["night_share"] / 0.5, f"{r['night_share']:.0%} after dark"),
        ("Brevity", 1 - min(1.0, w["median_words"] / 40), f"{w['median_words']:.0f}-word prompts"),
        ("Weekends", r["weekend_share"] / 0.4, f"{r['weekend_share']:.0%} on weekends"),
    ]
    rows = [st.dim(f"{NAME} · {_year(d)} · ≈{d['hours']:,.0f}h with AI"), ""]
    for k, v, note in stats:
        rows.append(st.dim(k.ljust(11)) + bar(st, v, 12) + "  " + note)
    move = signature_move(sig)
    nemesis = max(lim["hits"], key=lambda h: h["count"]) if lim["hits"] else None
    rows += [
        "",
        st.dim("signature move  ") + (st.bold(move[0]) if move else "—"),
        *([" " * 16 + st.dim(move[1])] if move else []),
        st.dim("nemesis         ") + (st.fg(WARN, f"the {nemesis['window']} limit ({nemesis['count']}×)")
                                     if nemesis else "none yet"),
        "",
        st.dim(SITE),
    ]
    return _done(_box(st, rows, inner, title.upper()))


def receipt(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    inner = 42
    t = d["tokens"]

    def line(k: str, v: str) -> str:
        dots = inner - len(k) - len(v) - 2
        return k + " " + st.dim("." * dots) + " " + v

    cache = t["cache_read"] / t["total"] if t["total"] else 0
    tools = [line(f"  {s['source']}", f"{s['share']:.0%}") for s in d["sources"][:3]]
    tear = st.dim("- " * (inner // 2))
    end, span = date.fromisoformat(d["period"]["end"]), d["period"]["days"]
    stripes = []  # a barcode of the period: one stripe per slice of days, thicker when busier
    for k in range(inner):
        lo, hi = int(k * span / inner), int((k + 1) * span / inner)
        stripes.append(sum(d["daily_hours"].get((end - timedelta(days=i)).isoformat(), 0) for i in range(lo, hi)))
    top = max(stripes) or 1
    code = ["█" if h > 0.6 * top else "▌" if h > 0.25 * top else "▏" if h else " " for h in stripes]
    rows = [
        st.bold(NAME.upper().center(inner)),
        st.dim(f"receipt · {_year(d)} · {d['active_days']} days".center(inner)),
        tear,
        line("hours with AI (est.)", f"≈{d['hours']:,.0f}"),
        line("sessions", num(d["sessions"])),
        line("prompts typed", num(d["prompts"])),
        line("words typed", num(d["words_typed"])),
        line("tokens", num(t["total"])),
        line("  of which cache", f"{cache:.0%}"),
        *tools,
        line("limit hits", str(lim["hits_total"])),
        line("turns stopped", str(fr["interrupts"])),
        tear,
        st.bold(line("LONGEST STREAK", f"{d['longest_streak']} DAYS")),
        tear,
        st.fg(BAR, "".join(reversed(code))),
        st.dim("thank you for prompting".center(inner)),
        st.dim(SITE.center(inner)),
    ]
    return _done(_box(st, rows, inner))


def tiles(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    inner = 24
    months, span = _months(d)
    time_ = [st.bold(f"≈{d['hours']:,.0f}h") + st.dim(f" · {d['active_days']} days"),
             spark(st, _stretch(months, 2)), st.dim(f"streak {d['longest_streak']} days")]
    tools_ = [s["source"][:11].ljust(12) + bar(st, s["share"], 6) + f" {s['share']:.0%}" for s in d["sources"][:3]]
    limits_ = [st.bold(f"hit {lim['hits_total']}×") + (st.dim(f" · back {_back(lim)}") if _back(lim) else ""),  # 24 columns: keep it short
               f"switched tools {lim['switched_tools']}×",
               f"{lim['context']['compacted']} sessions compacted"]
    you_ = ([f"peak {sig['rhythm']['peak_hours']}", f"{sig['writing']['median_words']:.0f}-word prompts",
             f"stopped it {fr['interrupts']}×"] if sig and sig.get("enough_data") else ["not enough data yet"])
    a = _box(st, time_ + [""] * (3 - len(time_)), inner, "TIME")
    b = _box(st, tools_ + [""] * (3 - len(tools_)), inner, "TOOLS")
    c = _box(st, limits_, inner, "LIMITS")
    e = _box(st, you_ + [""] * (3 - len(you_)), inner, "YOU")
    head = st.accent(st.bold(NAME)) + st.dim(f" · {_year(d)}")
    lines = [head, *(x + y for x, y in zip(a, b, strict=True)), *(x + y for x, y in zip(c, e, strict=True)),
             st.dim(SITE)]
    return _done(lines)


def heatmap_card(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    end = date.fromisoformat(d["period"]["end"])
    grid = heatmap(st, d["daily_hours"], end, max(13, min(52, width() - 16)))
    stats = [st.bold(f"≈{d['hours']:,.0f}h") + st.dim(" with AI · ") + st.bold(str(d["active_days"]))
             + st.dim(" active days"),
             st.bold(f"{d['longest_streak']}") + st.dim("-day streak · ") + st.bold(f"{lim['hits_total']}")
             + st.dim(" limit hits")]
    rows = [st.accent(st.bold(NAME)) + st.dim(f" · {_year(d)}"), "", *(g[2:] for g in grid), "", *stats,
            st.dim(SITE)]
    return _done(_box(st, rows, max(vlen(r) for r in rows)))


def compact(st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    inner = 50
    months, span = _months(d)
    srcs = " · ".join(f"{s['source']} {s['share']:.0%}" for s in d["sources"][:3])
    rows = [
        st.accent(st.bold(f"my {NAME}")) + st.dim(f" · {_year(d)}"),
        "",
        st.bold(f"≈{d['hours']:,.0f}h") + " with AI over " + st.bold(f"{d['active_days']}") + " days",
        f"{num(d['sessions'])} sessions · {num(d['prompts'])} prompts · {num(d['tokens']['total'])} tokens",
        spark(st, months) + st.dim(f"  ← hours, {span}"),
        srcs,
        f"longest streak {d['longest_streak']} days · hit limits {lim['hits_total']}×",
        f"stopped it {fr['interrupts']}×" + (f" · peak {sig['rhythm']['peak_hours']}" if sig and sig.get("enough_data") else ""),
        "",
        st.dim(SITE),
    ]
    return _done(_box(st, rows, inner))


RENDER = {"wrapped": wrapped, "character": character, "receipt": receipt, "tiles": tiles,
          "heatmap": heatmap_card, "compact": compact}


def render(style: str, st: Style, d: dict, lim: dict, fr: dict, sig: dict | None) -> str:
    return RENDER[style](Card(st.color), d, lim, fr, sig)

"""A working-style profile: how you write to AI, when you work, how you steer it, and what an AI
could do differently to suit you.

Everything here is computed from your own messages with simple, explainable rules: no model is
called and nothing leaves your machine. The profile describes behaviour, never labels: what your
brain is like is yours to write in the "In my own words" section, which a rewrite keeps.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from dataclasses import replace
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

from . import insights
from .core import parse_ts, request_part

OWN_WORDS_START = "<!-- vibewrapped:own-words:start (kept when the profile is rewritten) -->"
OWN_WORDS_END = "<!-- vibewrapped:own-words:end -->"
REWRITTEN = "Running it again rewrites everything except “In my own words”."
OWN_WORDS_TEMPLATE = """- What helps me focus:
- What derails me:
- How I like information (short bullets, step by step, big picture first, examples…):
- Never do this:
- Anything about how my mind works that helps (optional, only what I choose to share):"""

STOP = {
    "en": "the and you that this with for have not are but what can just like",
    "fr": "le la les et est que pour pas des une avec mais je tu vous",
    "nl": "de het een en is dat niet ik je van voor maar met wat",
    "de": "der die das und ist nicht ich du mit für aber ein eine",
    "es": "el la los y es que para no una con pero yo por",
    "it": "il la e che non per una con ma sono io gli",
    "pt": "o a os e que para não uma com mas eu você",
}
STOP_SETS = {k: set(v.split()) for k, v in STOP.items()}
LANG_NAMES = {"en": "English", "fr": "French", "nl": "Dutch", "de": "German", "es": "Spanish", "it": "Italian",
              "pt": "Portuguese"}

VERBS = ["fix", "add", "make", "build", "create", "check", "explain", "write", "remove", "update", "push", "deploy",
         "design", "find", "review", "test", "research", "plan", "refactor", "rename", "compare", "show", "help",
         "change", "move", "clean", "look", "run", "commit", "investigate", "improve", "debug", "summarize", "translate"]
LEAD_RX = re.compile(r"^(?:hey|hi|ok(?:ay)?|so|now|please|pls|can you|could you|would you|i want you to|i'd like you to|"
                     r"let's|lets|go ahead and|and|also|then)\b[\s,]*", re.I)
CONFIRM_RX = re.compile(r"^\s*(yes|yep|yeah|yup|ok|okay|sure|go|go ahead|do it|ship it|sounds good|perfect|great|lgtm)\b"
                        r"[\s!.,]*(please|thanks|thank you)?[\s!.]*$", re.I)
EXPLAIN_RX = re.compile(r"\b(explain|why (is|does|did|do|would|are)|what (is|are|does|do) |how (does|do|is) |"
                        r"i don'?t (understand|get)|what'?s the difference|eli5|in simple terms)\b", re.I)
MULTI_RX = re.compile(r"(^|\n)\s*(?:[-*•]|\d+[.)])\s+\S|\balso\b|\band then\b|\bplus\b", re.I)


def _lang(text: str) -> str | None:
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    if len(words) < 4:
        return None
    scores = {k: sum(w in s for w in words) for k, s in STOP_SETS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 2 else None


def _first_verb(text: str) -> str | None:
    t = text.strip().lower()
    for _ in range(3):
        t2 = LEAD_RX.sub("", t)
        if t2 == t:
            break
        t = t2
    m = re.match(r"([a-z]+)", t)
    return m.group(1) if m and m.group(1) in VERBS else None


def signals(sc: insights.Scope) -> dict:
    msgs = insights._human_messages(sc)
    ov = insights.overview(sc)
    fr = insights.friction(sc)
    texts = [request_part(r["text"] or "") for r in msgs]
    texts = [t for t in texts if t and not t.startswith("/")]
    n = len(texts)
    if n < 20:
        return {"enough_data": False, "prompts": n}

    words = [len(t.split()) for t in texts]
    letters = [t for t in texts if re.search(r"[A-Za-z]", t)]
    langs = Counter(filter(None, (_lang(t) for t in texts)))
    verbs = Counter(filter(None, (_first_verb(t) for t in texts)))

    # Rhythm: focus blocks on one timeline (gaps under 20 minutes continue a block)
    stamps = sorted(e for e in (parse_ts(r["timestamp"]) for r in msgs) if e)
    blocks, start, prev = [], None, None
    for e in stamps:
        if prev is None or e - prev > 1200:
            if start is not None and prev is not None:
                blocks.append(prev - start)
            start = e
        prev = e
    if start is not None and prev is not None:
        blocks.append(prev - start)
    blocks_min = [b / 60 for b in blocks if b > 0]

    # Juggling: switching session between consecutive prompts sent within 15 minutes
    switches = close = 0
    for a, b in pairwise(msgs):
        ea, eb = parse_ts(a["timestamp"]), parse_ts(b["timestamp"])
        if ea and eb and eb - ea <= 900:
            close += 1
            switches += a["session_id"] != b["session_id"]
    per_day: dict[date, set] = {}
    for r in msgs:
        e = parse_ts(r["timestamp"])
        if e:
            per_day.setdefault(datetime.fromtimestamp(e).date(), set()).add(r["project"] or "(none)")
    projects_per_day = [len(v) for v in per_day.values()]

    hours = ov["by_hour"]
    tot_h = sum(hours) or 1
    night = sum(hours[h] for h in (22, 23, 0, 1, 2, 3, 4)) / tot_h
    early = sum(hours[h] for h in (5, 6, 7, 8)) / tot_h
    weekend = sum(ov["by_weekday"][5:]) / (sum(ov["by_weekday"]) or 1)
    peak = max(range(24), key=lambda h: hours[h] + hours[(h + 1) % 24])

    sw, sa = sc.where()
    sess = sc.q(f"SELECT active_minutes, n_human FROM sessions s WHERE kind = 'main' AND n_human > 0 AND {sw}", *sa)
    minutes = [r["active_minutes"] or 0 for r in sess]

    return {
        "enough_data": True,
        "prompts": n,
        "sessions": len(sess),
        "period": ov["period"],
        "writing": {
            "median_words": statistics.median(words),
            "short_share": sum(w <= 5 for w in words) / n,
            "long_share": sum(w >= 100 for w in words) / n,
            "question_share": sum("?" in t for t in texts) / n,
            "lowercase_share": (sum(t == t.lower() for t in letters) / len(letters)) if letters else 0,
            "multi_ask_share": sum(bool(MULTI_RX.search(t)) for t in texts) / n,
            "languages": [{"language": LANG_NAMES[k], "share": v / sum(langs.values())} for k, v in langs.most_common(3)],
        },
        "rhythm": {
            "peak_hours": f"{peak:02d}:00–{(peak + 2) % 24:02d}:00",
            "night_share": night, "early_share": early, "weekend_share": weekend,
            "median_focus_block_min": round(statistics.median(blocks_min)) if blocks_min else 0,
            "longest_focus_block_min": round(max(blocks_min)) if blocks_min else 0,
            "median_session_min": round(statistics.median(minutes)) if minutes else 0,
            "long_session_share": (sum(m >= 180 for m in minutes) / len(minutes)) if minutes else 0,
            "active_days": ov["active_days"],
        },
        "juggling": {
            "switch_rate": switches / close if close else 0,
            "median_projects_per_day": statistics.median(projects_per_day) if projects_per_day else 0,
            "max_projects_per_day": max(projects_per_day) if projects_per_day else 0,
            "tools": [s["source"] for s in ov["sources"]],
        },
        "steering": {
            "confirm_share": sum(bool(CONFIRM_RX.match(t)) for t in texts) / n,
            "explain_share": sum(bool(EXPLAIN_RX.search(t)) for t in texts) / n,
            "pushback_rate": fr["pushback_rate"],
            "interrupts_per_session": fr["interrupts"] / len(sess) if sess else 0,
            "top_themes": [{"theme": t["theme"], "count": t["count"], "example": (t["examples"] or [None])[0]}
                           for t in fr["themes"][:4]],
        },
        "asks": [{"verb": v, "count": c} for v, c in verbs.most_common(8)],
    }


def adaptations(sig: dict) -> list[dict]:
    """Suggestions for how an AI could work with this person: guesses, each with the number it was read from.

    A suggestion is not a fact about the person. It needs a pattern in what they ask for or correct; how they
    type (lowercase, short, fast) is reported as an observation and never turned into a wish about replies.

    Each has a stable `id`, the HUMAN.md `section` it belongs in, and the friction `theme` it came from, if any.
    None of them gives an AI more authority: what an AI may do without asking is never inferred from behaviour
    (see `questions`).
    """
    if not sig.get("enough_data"):
        return []
    w, r, j, st = sig["writing"], sig["rhythm"], sig["juggling"], sig["steering"]
    out: list[dict] = []
    talk, work = "Communication", "Working style"

    def add(id_: str, section: str, short: str, rule: str, why: str, theme: str | None = None):
        out.append({"id": id_, "section": section, "short": short, "rule": rule, "why": why, "theme": theme})

    themes = {t["theme"]: t["count"] for t in st["top_themes"]}
    if w["median_words"] <= 15 and st["confirm_share"] >= 0.08:
        add("questions.short", talk, "Ask one short question, with options.",
            "When you need me, ask one short question with the options spelled out.",
            f"half my prompts are under {w['median_words']:.0f} words and {st['confirm_share']:.0%} are a quick yes/go")
    if st["explain_share"] >= 0.06:
        add("explain.why", talk, "Explain the why in plain words.",
            "Explain the why in plain words, and define a technical term the first time it comes up.",
            f"{st['explain_share']:.0%} of my prompts ask what something is or why")
    if j["switch_rate"] >= 0.2 or j["median_projects_per_day"] >= 3:
        add("status.first-line", talk, "Open with where the task stands.",
            "I run several sessions at once. Start a reply with one line on where this task stands, and end with "
            "the single next step.",
            f"I switch session in {j['switch_rate']:.0%} of back-to-back prompts and touch "
            f"~{j['median_projects_per_day']:.0f} projects a day")
    if w["multi_ask_share"] >= 0.2:
        add("asks.in-order", talk, "Answer each ask, in order.",
            "My messages often bundle several asks. Answer each one in order, and say which you skipped and why.",
            f"{w['multi_ask_share']:.0%} of my prompts contain more than one ask")
    if w["long_share"] >= 0.1:
        add("brief.restate", talk, "Restate my brief in one line.",
            "When I write a long brief, read all of it and restate the goal in one line before you start.",
            f"{w['long_share']:.0%} of my prompts are 100+ words")
    if themes.get("scope & overbuilding", 0) >= 3:
        add("scope.no-extras", work, "Do what I asked, no more.", "Do what I asked and no more. Propose extras instead of building them.",
            f"I pushed back on scope {themes['scope & overbuilding']} times", "scope & overbuilding")
    if themes.get("testing & verifying", 0) >= 3:
        add("verify.before-done", work, "Check your work before “done”.",
            "Check your own work (tests, run it, look at it) before telling me it's done, and say what you checked.",
            f"I pushed back on unverified work {themes['testing & verifying']} times", "testing & verifying")
    if themes.get("wording & tone", 0) >= 3:
        add("wording.plain", talk, "Plain words over jargon.", "Keep wording short and simple; plain words over jargon.",
            f"I corrected wording or tone {themes['wording & tone']} times", "wording & tone")
    if st["interrupts_per_session"] >= 0.3:
        add("plan.first", work, "Say the plan before big work.",
            "Before long or risky work, say your plan in one line so I can redirect early.",
            f"I stop about {st['interrupts_per_session']:.1f} turns per session")
    if r["long_session_share"] >= 0.15:
        add("sessions.recap", work, "Recap decisions in long sessions.",
            "In long sessions, recap the decisions made so far every so often, and suggest a fresh session when "
            "the context gets long.", f"{r['long_session_share']:.0%} of my sessions run over 3 hours")
    return out


def with_evidence(rules: list[dict], friction: dict) -> list[dict]:
    """The same suggestions, each with up to three recent things the person typed that led to it. Evidence is
    shown when a suggestion is reviewed; it is never written into a file an AI reads."""
    examples = {t["theme"]: t["examples"] for t in friction.get("themes", [])}
    out = [{**r, "evidence": examples.get(r.get("theme") or "", [])[:3]} for r in rules]
    return sorted(out, key=lambda r: not r["evidence"])  # what you said yourself comes before what was counted


def suggestions(scope) -> tuple[list[dict], list[dict]]:
    """Everything a review needs from one history: the suggestions with what each was read from, and the questions
    only the person can answer. No terminal in it, so the command line, an agent and any later app ask the same way."""
    sig = signals(scope)
    period = str(scope.year) if scope.year else "all your history" if scope.days is None else f"the last {scope.days} days"
    rules = with_evidence(adaptations(sig), insights.friction(scope))
    return [{**r, "period": period} for r in rules], questions(sig)  # a count means little without its period


def questions(sig: dict) -> list[dict]:
    """What the history hints at but only the person can decide: how much an AI may do on its own.
    These are never turned into instructions. The answer, in the person's own words, goes under `section`."""
    if not sig.get("enough_data"):
        return []
    st = sig["steering"]
    themes = {t["theme"]: t["count"] for t in st["top_themes"]}
    out = []
    if st["confirm_share"] >= 0.08:
        out.append({"id": "autonomy.routine", "section": "Autonomy",
                    "observed": f"{st['confirm_share']:.0%} of my prompts are a quick yes or go-ahead",
                    "question": "Which routine decisions may an AI make without asking you first?"})
    if themes.get("asking vs doing", 0) >= 3:
        out.append({"id": "autonomy.approval", "section": "Autonomy", "theme": "asking vs doing",
                    "observed": f"I corrected when to ask and when to act {themes['asking vs doing']} times",
                    "question": "What always needs your OK, and what should an AI stop asking about?"})
    return out


# What moved since the month before: (where in signals, how to say it, kind). Shares compare in points,
# counts and minutes in their own unit; only clear changes are reported.
TRENDS = [
    (("steering", "pushback_rate"), "You push back on {} of replies", "share"),
    (("steering", "confirm_share"), "{} of your prompts are a quick go-ahead", "share"),
    (("steering", "explain_share"), "{} of your prompts ask for an explanation", "share"),
    (("writing", "median_words"), "Your typical prompt is {} words", "words"),
    (("writing", "multi_ask_share"), "{} of your prompts bundle several asks", "share"),
    (("rhythm", "night_share"), "{} of your work is late at night", "share"),
    (("rhythm", "median_focus_block_min"), "Your focus blocks last about {} minutes", "minutes"),
    (("juggling", "switch_rate"), "You switch session in {} of back-to-back prompts", "share"),
    (("steering", "interrupts_per_session"), "You stop the AI {} times a session", "rate"),
]
THEME_WORDS = {"scope & overbuilding": "on scope", "asking vs doing": "on when to ask and when to act",
               "testing & verifying": "on unchecked work", "wording & tone": "on wording", "design & ui": "on design",
               "files & cleanup": "on files", "git & releases": "on git", "deploys & infra": "on deploys",
               "secrets": "on secrets", "facts & research": "on facts"}


def changes(sc: insights.Scope, days: int = 30) -> dict:
    """The last `days` against the `days` before them: which patterns moved, in plain words."""
    now = signals(replace(sc, days=days))
    before = signals(replace(sc, days=days, today=sc.end - timedelta(days=days), bounded=True))
    if not (now.get("enough_data") and before.get("enough_data")):
        return {"enough_data": False, "days": days, "items": []}
    items = []
    for (group, key), said, kind in TRENDS:
        a, b = before[group][key], now[group][key]
        if kind == "share":
            moved, fmt = abs(b - a) >= 0.03 and abs(b - a) >= 0.2 * max(a, b), "{:.0%}"
        elif kind == "rate":
            moved, fmt = abs(b - a) >= 0.2 and abs(b - a) >= 0.25 * max(a, b), "{:.1f}"
        else:
            moved, fmt = abs(b - a) >= (2 if kind == "words" else 10) and abs(b - a) >= 0.2 * max(a, b), "{:.0f}"
        if moved:
            items.append({"what": key, "before": a, "now": b, "direction": "up" if b > a else "down",
                          "size": abs(b - a) / (max(a, b) or 1),
                          "text": f"{said.format(fmt.format(b))}, {'up' if b > a else 'down'} from {fmt.format(a)}."})
    # Pushback themes, per 100 prompts so a busier month doesn't look worse
    t_now = {t["theme"]: t["count"] for t in insights.friction(replace(sc, days=days))["themes"]}
    t_before = {t["theme"]: t["count"] for t in
                insights.friction(replace(sc, days=days, today=sc.end - timedelta(days=days), bounded=True))["themes"]}
    for theme in set(t_now) | set(t_before):
        a, b = t_before.get(theme, 0), t_now.get(theme, 0)
        ra, rb = a / before["prompts"] * 100, b / now["prompts"] * 100
        if abs(a - b) >= 3 and abs(rb - ra) >= 0.3 * max(ra, rb):
            where = THEME_WORDS.get(theme, f"on {theme}")
            more = "more" if rb > ra else "less"
            if b == 0:
                text = f"No pushback {where} this month, against {a} the month before."
            elif (b > a) == (rb > ra):
                text = f"You push back {more} {where}: {b} times this month, {a} the month before."
            else:  # fewer times but in far fewer prompts (or the reverse): say both, or "more: 10, against 14" reads wrong
                text = (f"You push back {more} {where} for how much you prompted: {b} times in {now['prompts']:,} "
                        f"prompts, against {a} in {before['prompts']:,}.")
            items.append({"what": f"pushback: {theme}", "before": a, "now": b, "direction": "up" if rb > ra else "down",
                          "size": abs(rb - ra) / (max(ra, rb) or 1), "text": text})
    items.sort(key=lambda x: -x["size"])
    return {"enough_data": True, "days": days, "items": items[:5]}


def _pct(x: float) -> str:
    return f"{x:.0%}"


def _lengths(w: dict) -> str:
    """How long my prompts are, without saying the same thing twice when half are 5 words or fewer anyway."""
    line = f"- Half my prompts are {w['median_words']:.0f} words or fewer"
    if round(w["median_words"]) != 5:
        line += f"; {_pct(w['short_share'])} are 5 words or less"
    long = w["long_share"]
    return line + (f", and {_pct(long)} are 100+ words." if long >= 0.005 else ", and almost none run past 100 words.")


def markdown(sig: dict, rules: list[dict], own_words: str | None = None, voice_path: str = "voice.md") -> str:
    if not sig.get("enough_data"):
        return "# How I work with AI\n\nNot enough history yet (needs ~20 prompts).\n"
    w, r, j, st = sig["writing"], sig["rhythm"], sig["juggling"], sig["steering"]
    langs = ", ".join(f"{x['language']} {_pct(x['share'])}" for x in w["languages"]) or "unknown"
    asks = ", ".join(a["verb"] for a in sig["asks"][:6]) or "varied"
    themes = "; ".join(f"{t['theme']} ({t['count']})" for t in st["top_themes"]) or "none stand out"
    period = sig["period"]
    lines = [
        "# How I work with AI",
        "",
        f"_Generated by vibewrapped on {date.today().isoformat()} from {sig['prompts']:,} of my prompts across "
        f"{sig['sessions']:,} sessions ({period['start'] or 'all time'} → {period['end']}). {REWRITTEN}_",
        "",
        "## Adapt to me",
        "",
        *[f"- {x['rule']}" for x in rules],
        *([] if rules else ["- (No strong patterns yet.)"]),
        f"- When you write something that will go out in my name, follow {voice_path}.",
        "",
        "## How I write",
        "",
        _lengths(w),
        f"- {_pct(w['question_share'])} are questions; {_pct(w['multi_ask_share'])} bundle several asks; "
        f"{_pct(w['lowercase_share'])} are all lowercase.",
        f"- Languages: {langs}.",
        f"- I most often ask to: {asks}.",
        "",
        "## Rhythm",
        "",
        f"- Busiest hours: {r['peak_hours']}. Late night (22–05h): {_pct(r['night_share'])}; weekends: "
        f"{_pct(r['weekend_share'])}.",
        f"- Focus blocks last ~{r['median_focus_block_min']} min (longest {r['longest_focus_block_min'] // 60}h"
        f"{r['longest_focus_block_min'] % 60:02d}); sessions ~{r['median_session_min']} min.",
        f"- I touch ~{j['median_projects_per_day']:.0f} projects a day (max {j['max_projects_per_day']}) and switch "
        f"sessions in {_pct(j['switch_rate'])} of back-to-back prompts. Tools: {', '.join(j['tools'])}.",
        "",
        "## How I steer",
        "",
        f"- {_pct(st['confirm_share'])} of my prompts are a quick go-ahead; {_pct(st['explain_share'])} ask for an "
        "explanation.",
        f"- I push back on {_pct(st['pushback_rate'])} of replies. Most often about: {themes}.",
        "",
        "## In my own words",
        "",
        OWN_WORDS_START,
        (own_words or OWN_WORDS_TEMPLATE).strip(),
        OWN_WORDS_END,
        "",
    ]
    return "\n".join(lines)


def refusal(path: Path, enough_data: bool, what: str = "profile") -> str | None:
    """Why `path` must not be (over)written, or None when writing is safe. Never lose what someone wrote."""
    existing = path.read_text(encoding="utf-8", errors="replace").strip() if path.is_file() else ""
    if not enough_data:
        if existing:
            return f"Not enough history to rebuild your {what}, so {path} was left as it is."
        return f"Not enough history yet to write a {what} (needs about 20 prompts). Nothing was saved."
    if existing and not (OWN_WORDS_START in existing and OWN_WORDS_END in existing):
        return (f"{path} already exists and has no “In my own words” section vibewrapped can keep, so it was left "
                "as it is. Move it aside, or save somewhere else with --write PATH.")
    return None


def read_own_words(path: Path) -> str | None:
    if not path.exists():
        return None
    t = path.read_text(encoding="utf-8", errors="replace")
    if OWN_WORDS_START in t and OWN_WORDS_END in t:
        return t.split(OWN_WORDS_START, 1)[1].split(OWN_WORDS_END, 1)[0].strip() or None
    return None

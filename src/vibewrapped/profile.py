"""The counts used for the Wrapped slides and cards."""

from __future__ import annotations

import re
import statistics
from collections import Counter
from datetime import date, datetime
from itertools import pairwise

from . import insights
from .core import parse_ts, request_part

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
            "interrupts_per_session": fr["interrupts"] / len(sess) if sess else 0,
        },
        "asks": [{"verb": v, "count": c} for v, c in verbs.most_common(8)],
    }

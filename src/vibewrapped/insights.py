"""Read-only analysis of the index. Every function returns plain data (dicts and lists), which the
terminal renderer, `--json` and the agent skill all use."""

from __future__ import annotations

import bisect
import re
import sqlite3
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .core import LOCAL_PROVIDERS, parse_ts, request_part

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass
class Scope:
    """Which slice of the index a report covers."""

    con: sqlite3.Connection
    days: int | None = 365  # None = all time
    source: str | None = None
    project: str | None = None
    today: date | None = None
    bounded: bool = False  # also leave out what came after `today` (for comparing with an earlier period)
    year: int | None = None  # a calendar year: `days` then counts from 1 January to `today`

    @property
    def end(self) -> date:
        return self.today or date.today()

    @property
    def start(self) -> date | None:
        return None if self.days is None else self.end - timedelta(days=self.days - 1)

    def where(self, ts_col: str = "s.started_at", alias: str = "s") -> tuple[str, list]:
        """SQL filter for the period (on `ts_col`, as UTC ISO) plus source/project on sessions `alias`."""
        clauses, args = [], []
        if self.start is not None:
            clauses.append(f"{ts_col} >= ?")
            args.append(_utc_iso(datetime.combine(self.start, datetime.min.time()).astimezone()))
        if self.bounded:
            clauses.append(f"{ts_col} < ?")
            args.append(_utc_iso(datetime.combine(self.end + timedelta(days=1), datetime.min.time()).astimezone()))
        if self.source:
            clauses.append(f"{alias}.source = ?")
            args.append(self.source)
        if self.project:
            clauses.append(f"{alias}.project = ?")
            args.append(self.project)
        return (" AND ".join(clauses) or "1"), args

    def q(self, sql: str, *args) -> list:
        return self.con.execute(sql, args).fetchall()


def _utc_iso(dt: datetime) -> str:
    return datetime.fromtimestamp(dt.timestamp(), UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _local(ts: str | None) -> datetime | None:
    e = parse_ts(ts)
    return datetime.fromtimestamp(e) if e is not None else None


def open_db(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def built_at(con: sqlite3.Connection) -> str | None:
    row = con.execute("SELECT value FROM build_info WHERE key = 'built_at'").fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------- shared pieces


def _human_messages(sc: Scope) -> list[sqlite3.Row]:
    w, a = sc.where("m.timestamp")
    return sc.q(f"""SELECT m.timestamp, m.text, s.source, s.project, s.id AS session_id
                    FROM messages m JOIN sessions s ON s.id = m.session_id
                    WHERE m.author = 'human' AND s.kind = 'main' AND m.timestamp IS NOT NULL AND {w}
                    -- a choice on a question card or a slash command is not a prompt; a copy was counted where it was said
                    AND coalesce(m.kind, '') NOT IN ('answer', 'command') AND m.copied IS NULL
                    ORDER BY m.timestamp""", *a)


def _time_rows(sc: Scope) -> list[sqlite3.Row]:
    w, a = sc.where("t.timestamp", alias="t")
    return sc.q(f"SELECT t.timestamp, t.seconds, t.source, t.project, t.session_id FROM human_time t WHERE {w}", *a)


def _streaks(days_active: set[date], today: date) -> tuple[int, int]:
    if not days_active:
        return 0, 0
    longest = run = 0
    prev = None
    for d in sorted(days_active):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        longest = max(longest, run)
        prev = d
    cur = 0
    d = today if today in days_active else today - timedelta(days=1)
    while d in days_active:
        cur += 1
        d -= timedelta(days=1)
    return cur, longest


# Rough token counts of famous books, for a sense of scale (words x ~1.33).
BOOKS = [("The Lord of the Rings", 640_000), ("War and Peace", 780_000), ("Moby-Dick", 280_000),
         ("the Harry Potter series", 1_440_000), ("the Bible", 1_050_000)]


def _fun_fact(output_tokens: int, words_typed: int, yes_count: int) -> str:
    if output_tokens > 1_000_000:
        name, n = BOOKS[(output_tokens // 1_000_003) % len(BOOKS)]
        return f"Your AI wrote ~{output_tokens / n:,.0f}× the length of {name} for you."
    if words_typed > 5_000:
        return f"You typed ~{words_typed:,} words to AI: about {words_typed / 90_000:.1f} novels."
    if yes_count:
        return f"You said “yes” {yes_count:,} times."
    return "Every journey starts with a first prompt."


# ---------------------------------------------------------------- overview

def for_year(con: sqlite3.Connection, year: int, today: date | None = None, **kw) -> Scope:
    """A calendar year: 1 January to 31 December, or to today when the year isn't over."""
    now = today or date.today()
    end = min(date(year, 12, 31), now)
    return Scope(con, days=max(1, (end - date(year, 1, 1)).days + 1), today=end, bounded=end < now, year=year, **kw)


def history_from(sc: Scope) -> str | None:
    """The day the indexed history starts (for this tool or project, if one is chosen): a period that begins
    earlier is only covered from here. Tools delete old logs, so a year is often not a whole year."""
    w, a = replace(sc, days=None, bounded=False).where()
    row = sc.q(f"SELECT min(s.started_at) FROM sessions s WHERE s.kind = 'main' AND {w}", *a)
    d = _local(row[0][0]) if row and row[0][0] else None
    return d.date().isoformat() if d else None


def overview(sc: Scope) -> dict:
    w, a = sc.where()
    sessions = sc.q(f"SELECT * FROM sessions s WHERE {w}", *a)
    main = [s for s in sessions if s["kind"] == "main"]
    times = _time_rows(sc)
    msgs = _human_messages(sc)

    daily: dict[date, float] = defaultdict(float)
    by_hour = [0.0] * 24
    by_weekday = [0.0] * 7
    src_hours: dict[str, float] = defaultdict(float)
    for r in times:
        lt = _local(r["timestamp"])
        if lt is None:
            continue
        hrs = (r["seconds"] or 0) / 3600
        daily[lt.date()] += hrs
        by_hour[lt.hour] += hrs
        by_weekday[lt.weekday()] += hrs
        src_hours[r["source"]] += hrs
    for r in msgs:  # a typed message counts as activity even when its time credit is zero
        lt = _local(r["timestamp"])
        if lt is not None:
            daily.setdefault(lt.date(), 0.0)

    hours = sum(daily.values())
    days_active = {d for d in daily}
    cur, longest = _streaks(days_active, sc.end)
    busiest = max(daily.items(), key=lambda kv: kv[1]) if daily else None
    longest_session = max(main, key=lambda s: s["active_minutes"] or 0) if main else None

    uw, ua = sc.where("u.timestamp")
    tok = sc.q(f"""SELECT coalesce(sum(u.input),0) i, coalesce(sum(u.output),0) o, coalesce(sum(u.cache_read),0) cr,
                          coalesce(sum(u.cache_write),0) cw, coalesce(sum(u.reasoning),0) r, sum(u.cost) cost
                   FROM usage u JOIN sessions s ON s.id = u.session_id WHERE {uw}""", *ua)[0]
    total_tokens = tok["i"] + tok["o"] + tok["cr"] + tok["cw"]
    models = sc.q(f"""SELECT u.model, u.provider, count(*) calls, sum(u.output) out,
                             sum(u.input + u.output + u.cache_read + u.cache_write) tokens
                      FROM usage u JOIN sessions s ON s.id = u.session_id
                      WHERE {uw} AND u.model IS NOT NULL GROUP BY u.model ORDER BY calls DESC LIMIT 8""", *ua)
    local_tokens = sum(m["tokens"] or 0 for m in models if (m["provider"] or "") in LOCAL_PROVIDERS)
    local_all = sc.q(f"""SELECT coalesce(sum(u.input + u.output + u.cache_read + u.cache_write), 0)
                         FROM usage u JOIN sessions s ON s.id = u.session_id WHERE {uw}
                         AND lower(coalesce(u.provider, '')) IN ({','.join('?' * len(LOCAL_PROVIDERS))})""",
                     *ua, *sorted(LOCAL_PROVIDERS))[0][0]
    words = sum(len(request_part(r["text"] or "").split()) for r in msgs)  # typed words, not pasted material
    yes = sum(1 for r in msgs if re.match(r"^\s*(yes|yep|yeah|ok|okay|sure|go|do it|go ahead)\b", (r["text"] or "").lower()))
    sources = sorted(({"source": s, "hours": round(h, 1), "share": h / hours if hours else 0,
                       "sessions": sum(1 for x in main if x["source"] == s)} for s, h in src_hours.items()),
                     key=lambda x: -float(x["hours"]))
    for s in {x["source"] for x in main} - set(src_hours):
        sources.append({"source": s, "hours": 0.0, "share": 0.0, "sessions": sum(1 for x in main if x["source"] == s)})

    return {
        "period": {"start": sc.start.isoformat() if sc.start else None, "end": sc.end.isoformat(), "days": sc.days,
                   "year": sc.year, "history_from": history_from(sc)},
        "sessions": len(main), "agent_sessions": len(sessions) - len(main),
        "prompts": len(msgs), "words_typed": words, "hours": round(hours, 1),
        "active_days": len(days_active),
        "current_streak": cur, "longest_streak": longest,
        "busiest_day": {"date": busiest[0].isoformat(), "hours": round(busiest[1], 1)} if busiest else None,
        "longest_session": {"title": longest_session["title"], "project": longest_session["project"],
                            "source": longest_session["source"], "minutes": longest_session["active_minutes"]}
        if longest_session else None,
        "tokens": {"total": total_tokens, "input": tok["i"], "output": tok["o"], "cache_read": tok["cr"],
                   "cache_write": tok["cw"], "reasoning": tok["r"], "local": local_all or local_tokens,
                   "cost_usd": round(tok["cost"], 2) if tok["cost"] else None},
        "models": [{"model": m["model"], "provider": m["provider"], "calls": m["calls"], "tokens": m["tokens"]} for m in models],
        "sources": sources,
        "daily_hours": {d.isoformat(): round(h, 2) for d, h in sorted(daily.items())},
        "by_hour": [round(x, 2) for x in by_hour],
        "by_weekday": [round(x, 2) for x in by_weekday],
        "fun_fact": _fun_fact(tok["o"] + tok["r"], words, yes),
    }


# ---------------------------------------------------------------- moments

SHORT_PROMPT = 5  # words: a prompt this short that starts a long run is worth a slide
BIG_RUN = 50  # tool calls
ROUND_TRIP_S = 600  # to another tool and back, each step within 10 minutes


def moments(sc: Scope) -> dict:
    """Patterns over the period that a story can tell, each counted from timestamps, tools and lengths, never
    from what a message meant: which tool led each day, how long prompts were month by month, the longest run of
    tool calls a short prompt started, days with a round trip to another tool and back, and how often more than
    one conversation was going at once. Nothing here names a project or quotes a prompt."""
    msgs = _human_messages(sc)
    per_day: dict[str, Counter] = defaultdict(Counter)
    month_words: dict[str, list[int]] = defaultdict(list)
    quarters: dict[tuple, set] = defaultdict(set)
    stamped = []
    for r in msgs:
        lt = _local(r["timestamp"])
        if lt is None:
            continue
        per_day[lt.date().isoformat()][r["source"]] += 1
        text = request_part(r["text"] or "")
        if text and not text.startswith("/"):
            month_words[f"{lt:%Y-%m}"].append(len(text.split()))
        quarters[(lt.date(), lt.hour, lt.minute // 15)].add(r["session_id"])
        stamped.append((lt, r["source"]))

    trip_days = set()
    for (t1, a), (t2, b), (t3, c) in zip(stamped, stamped[1:], stamped[2:], strict=False):
        if a == c != b and (t2 - t1).total_seconds() <= ROUND_TRIP_S and (t3 - t2).total_seconds() <= ROUND_TRIP_S:
            trip_days.add(t3.date())

    w, a = sc.where("m.timestamp")
    runs = sc.q(f"""
        WITH p AS (
          SELECT m.session_id, m.seq, m.timestamp, m.text, m.kind, m.copied,
                 LEAD(m.seq) OVER (PARTITION BY m.session_id ORDER BY m.seq) AS nxt
          FROM messages m JOIN sessions s ON s.id = m.session_id
          WHERE m.author = 'human' AND s.kind = 'main' AND m.timestamp IS NOT NULL AND {w})
        SELECT p.session_id, p.seq, p.timestamp, p.text, count(c.id) AS calls
        FROM p JOIN tool_calls c ON c.session_id = p.session_id AND c.after_seq >= p.seq
             AND (p.nxt IS NULL OR c.after_seq < p.nxt)
        WHERE coalesce(p.kind, '') NOT IN ('answer', 'command') AND p.copied IS NULL
        GROUP BY p.session_id, p.seq ORDER BY calls DESC LIMIT 200""", *a)
    biggest = runs[0]["calls"] if runs else 0
    run = None
    for r in runs:
        words = len(request_part(r["text"] or "").split())
        if 0 < words <= SHORT_PROMPT and r["calls"] >= BIG_RUN:
            run = {"words": words, "tool_calls": r["calls"], "timestamp": r["timestamp"],
                   "minutes": _run_minutes(sc, r), "biggest": r["calls"] == biggest}
            break

    counts = [len(v) for v in quarters.values()]
    sw, sa = sc.where()
    comp = sc.q(f"SELECT count(*) n, sum(compacted) c FROM sessions s WHERE kind = 'main' AND {sw}", *sa)[0]
    cw, ca = sc.where("c.timestamp")
    return {
        "days": {d: c.most_common(1)[0][0] for d, c in sorted(per_day.items())},
        "words_by_month": [{"month": m, "median": statistics.median(v), "prompts": len(v)}
                           for m, v in sorted(month_words.items()) if len(v) >= 20],
        "short_prompt_run": run,
        "round_trip_days": len(trip_days),
        "parallel_share": sum(1 for n in counts if n > 1) / len(counts) if counts else 0.0,
        "queued": sum(1 for r in sc.q(f"""SELECT 1 FROM messages m JOIN sessions s ON s.id = m.session_id
                                         WHERE m.kind = 'queued' AND m.copied IS NULL AND s.kind = 'main'
                                         AND {w}""", *a)),
        "interrupts": sc.q(f"""SELECT count(*) FROM corrections c JOIN sessions s ON s.id = c.session_id
                              WHERE c.kind = 'interrupt' AND s.kind = 'main' AND {cw}""", *ca)[0][0],
        "compacted_share": (comp["c"] or 0) / comp["n"] if comp["n"] else 0.0,
    }


def _run_minutes(sc: Scope, r: sqlite3.Row) -> int:
    """How long a run of tool calls went on, counting each gap up to 15 minutes (as time with you is counted)."""
    stamps = [parse_ts(c["timestamp"]) for c in sc.q(
        """SELECT timestamp FROM tool_calls WHERE session_id = ? AND after_seq >= ? AND after_seq < coalesce(
             (SELECT min(seq) FROM messages WHERE session_id = ? AND author = 'human' AND seq > ?), 1e12)
           ORDER BY timestamp""", r["session_id"], r["seq"], r["session_id"], r["seq"])]
    times = [parse_ts(r["timestamp"]), *(e for e in stamps if e is not None)]
    if None in times[:1]:
        return 0
    return round(sum(min(b - a, 900) for a, b in zip(times, times[1:], strict=False) if b >= a) / 60)


# ---------------------------------------------------------------- limits


def limits(sc: Scope) -> dict:
    w, a = sc.where("l.timestamp")
    hits = sc.q(f"""SELECT l.timestamp, l.window, l.message, s.source, s.id FROM limits l JOIN sessions s ON s.id = l.session_id
                    WHERE l.kind = 'hit' AND {w} ORDER BY l.timestamp""", *a)
    # A limit message can repeat on every retry; one hit per source+window per 15 minutes.
    deduped, last = [], {}
    for h in hits:
        e = parse_ts(h["timestamp"]) or 0
        key = (h["source"], h["window"])
        if key in last and e - last[key] < 900:
            continue
        last[key] = e
        deduped.append(h)
    usage_hits = [h for h in deduped if h["window"] != "context"]
    context_hits = [h for h in deduped if h["window"] == "context"]

    # How long until your next prompt in any tool, and was it in another tool? The gap can hold sleep, a meal or
    # other work, so it is never reported as time spent waiting and never added up.
    typed = [(parse_ts(r["timestamp"]), r["source"]) for r in _human_messages(Scope(sc.con, None, None, None, sc.today))]
    typed = [(e, s) for e, s in typed if e]
    gaps, switched = [], 0
    stamps = [e for e, _ in typed]
    for h in usage_hits:
        e = parse_ts(h["timestamp"]) or 0
        i = bisect.bisect_right(stamps, e + 1)
        if i < len(typed):
            gap = typed[i][0] - e
            gaps.append(min(gap, 12 * 3600))
            if gap <= 1800 and typed[i][1] != h["source"]:
                switched += 1
    by_hour = [0] * 24
    by_weekday = [0] * 7
    for h in usage_hits:
        lt = _local(h["timestamp"])
        if lt:
            by_hour[lt.hour] += 1
            by_weekday[lt.weekday()] += 1
    per = Counter((h["source"], h["window"]) for h in usage_hits)

    # Usage readings (Codex reports how full each window is on every turn)
    samples = sc.q(f"""SELECT s.source, l.window, l.timestamp, l.used_percent, l.resets_at FROM limits l
                       JOIN sessions s ON s.id = l.session_id WHERE l.kind = 'sample' AND {w} ORDER BY l.timestamp""", *a)
    windows: dict[tuple, dict] = {}
    daily_peak: dict[tuple, dict] = defaultdict(dict)
    for r in samples:
        k = (r["source"], r["window"])
        d = windows.setdefault(k, {"source": r["source"], "window": r["window"], "peak": 0.0, "latest": None,
                                   "resets_at": None, "latest_at": None})
        d["peak"] = max(d["peak"], r["used_percent"] or 0)
        d["latest"], d["resets_at"], d["latest_at"] = r["used_percent"], r["resets_at"], r["timestamp"]
        lt = _local(r["timestamp"])
        if lt:
            daily_peak[k][lt.date()] = max(daily_peak[k].get(lt.date(), 0), r["used_percent"] or 0)
    for k, d in windows.items():
        peaks = list(daily_peak[k].values())
        d["typical_peak"] = round(statistics.median(peaks), 1) if peaks else None
        d["days_over_90"] = sum(1 for p in peaks if p >= 90)
        d["days_measured"] = len(peaks)

    sw, sa = sc.where()
    comp = sc.q(f"""SELECT count(*) n, sum(compacted) c, max(n_compactions) mx,
                           avg(CASE WHEN compacted THEN n_human END) prompts_c
                    FROM sessions s WHERE kind = 'main' AND {sw}""", *sa)[0]
    errs = sc.q(f"""SELECT l.window, count(*) n FROM limits l JOIN sessions s ON s.id = l.session_id
                    WHERE l.kind = 'api_error' AND {w} GROUP BY 1 ORDER BY n DESC""", *a)

    out = {
        "hits": [{"source": s, "window": win, "count": n} for (s, win), n in per.most_common()],
        "hits_total": len(usage_hits),
        "median_minutes_until_next_prompt": round(statistics.median(gaps) / 60) if gaps else None,
        "switched_tools": switched,
        "hits_by_hour": by_hour, "hits_by_weekday": by_weekday,
        "windows": sorted(windows.values(), key=lambda d: (d["source"], d["window"])),
        "context": {"sessions": comp["n"] or 0, "compacted": comp["c"] or 0, "max_compactions": comp["mx"] or 0,
                    "avg_prompts_when_compacted": round(comp["prompts_c"] or 0), "overflows": len(context_hits)},
        "api_errors": [{"kind": r["window"], "count": r["n"]} for r in errs],
        "recent_hits": [{"timestamp": h["timestamp"], "source": h["source"], "window": h["window"],
                         "message": h["message"]} for h in usage_hits[-5:]],
    }
    out["notes"] = _limit_notes(out)
    return out


def _peak_range(counts: list[int]) -> str | None:
    if sum(counts) < 3:
        return None
    best = max(range(24), key=lambda h: counts[h] + counts[(h + 1) % 24] + counts[(h + 2) % 24])
    return f"{best:02d}:00–{(best + 3) % 24:02d}:00"


def _limit_notes(d: dict) -> list[str]:
    """What the limit numbers say, in sentences. Facts only: what to do about them is not this program's call."""
    notes = []
    if d["hits_total"]:
        rng = _peak_range(d["hits_by_hour"])
        if rng:
            notes.append(f"Most limit hits land between {rng}.")
        if d["switched_tools"]:
            notes.append(f"{d['switched_tools']} of {d['hits_total']} times your next prompt was in another tool "
                         "within 30 minutes.")
        if d["median_minutes_until_next_prompt"]:
            notes.append(f"After a hit, your next prompt typically came about {d['median_minutes_until_next_prompt']} "
                         "minutes later. That gap can hold a meal, sleep or other work.")
    for wdw in d["windows"]:
        if wdw["days_over_90"] >= 3:
            notes.append(f"The {wdw['source']} {wdw['window']} window went over 90% on {wdw['days_over_90']} of "
                         f"{wdw['days_measured']} days measured.")
    c = d["context"]
    if c["sessions"] and c["compacted"] / c["sessions"] > 0.15:
        notes.append(f"{c['compacted'] / c['sessions']:.0%} of your sessions ran out of context and were compacted, "
                     f"at about {c['avg_prompts_when_compacted']} prompts.")
    if not notes:
        notes.append("No limit hits and no full usage windows in this period.")
    return notes


# ---------------------------------------------------------------- projects


def projects(sc: Scope, limit: int = 15) -> list[dict]:
    times = _time_rows(sc)
    agg: dict[str, dict] = {}
    for r in times:
        p = r["project"] or "(no project)"
        d = agg.setdefault(p, {"project": p, "hours": 0.0, "prompts": 0, "sessions": set(), "sources": Counter(),
                               "last": None})
        d["hours"] += (r["seconds"] or 0) / 3600
        d["prompts"] += 1
        d["sessions"].add(r["session_id"])
        d["sources"][r["source"]] += r["seconds"] or 0
        d["last"] = max(d["last"] or "", r["timestamp"] or "")
    rows = sorted(agg.values(), key=lambda d: -d["hours"])[:limit]
    total = sum(d["hours"] for d in agg.values()) or 1
    return [{"project": d["project"], "hours": round(d["hours"], 1), "share": d["hours"] / total,
             "prompts": d["prompts"], "sessions": len(d["sessions"]),
             "sources": [s for s, _ in d["sources"].most_common()], "last_active": (d["last"] or "")[:10]}
            for d in rows]


# ---------------------------------------------------------------- friction


def corrections(sc: Scope) -> list[sqlite3.Row]:
    """Pushback, interrupts and rejected tool calls in sessions you drove, oldest first."""
    w, a = sc.where("c.timestamp")
    return sc.q(f"""SELECT c.kind, c.theme, c.trigger, c.text, c.timestamp, c.message_id, s.source, s.project,
                           c.session_id, m.seq, m.ref, s.title
                    FROM corrections c JOIN sessions s ON s.id = c.session_id LEFT JOIN messages m ON m.id = c.message_id
                    WHERE s.kind = 'main' AND {w} ORDER BY c.timestamp""", *a)


def replies_to_ai(sc: Scope) -> list[sqlite3.Row]:
    """What you typed after an AI had replied in the same session: where edits to its text show up."""
    w, a = sc.where("m.timestamp")
    return sc.q(f"""SELECT m.id, m.text, m.session_id, m.seq, m.ref, m.timestamp, s.source, s.project
                    FROM messages m JOIN sessions s ON s.id = m.session_id
                    WHERE m.author = 'human' AND s.kind = 'main' AND m.timestamp IS NOT NULL AND {w}
                    AND coalesce(m.kind, '') NOT IN ('answer', 'command') AND m.copied IS NULL
                    AND EXISTS (SELECT 1 FROM messages p WHERE p.session_id = m.session_id AND p.seq < m.seq
                                AND p.role = 'assistant')""", *a)


def friction(sc: Scope) -> dict:
    rows = corrections(sc)
    prompts = len(_human_messages(sc))
    pushback = [r for r in rows if r["kind"] == "pushback"]
    # A theme counts pushback only: words you typed against a reply. What you typed after stopping a turn or
    # rejecting a tool call is often just the next instruction, so it is counted apart, never as pushback.
    themes: dict[str, dict] = {}
    for r in rows:
        if not r["text"]:
            continue
        t = r["theme"] or "other"
        d = themes.setdefault(t, {"theme": t, "count": 0, "after_stopping": 0, "examples": [], "quotes": []})
        if r["kind"] == "pushback":
            d["count"] += 1
            d["quotes"].append({"text": _quote(r["text"]), "theme": t, "session_id": r["session_id"], "seq": r["seq"],
                                "ref": r["ref"],
                                "timestamp": r["timestamp"], "source": r["source"], "project": r["project"]})
            d["quotes"] = d["quotes"][-50:]
        else:
            d["after_stopping"] += 1
    theme_list = sorted((d for d in themes.values() if d["count"]), key=lambda d: (d["theme"] == "other", -d["count"]))
    for d in theme_list:
        recent: list[dict] = []  # the most recent ones, each once, each with where it was said
        for q in reversed(d["quotes"]):
            if q["text"].lower() not in {x["text"].lower() for x in recent}:
                recent.append(q)
            if len(recent) == 3:
                break
        d["quotes"] = recent
        d["examples"] = [q["text"] for q in recent]

    tw, ta = sc.where("t.timestamp")
    tools = sc.q(f"""SELECT t.status, t.denial_kind, t.command_head FROM tool_calls t JOIN sessions s ON s.id = t.session_id
                     WHERE {tw}""", *ta)
    denials = Counter(r["denial_kind"] or "denied" for r in tools if r["status"] == "denied")
    runs: Counter = Counter()
    fails: Counter = Counter()
    for r in tools:
        if r["command_head"]:
            runs[r["command_head"]] += 1
            if r["status"] == "failed":
                fails[r["command_head"]] += 1
    failing = sorted(({"command": c, "runs": runs[c], "failed": f, "rate": f / runs[c]} for c, f in fails.items()
                      if runs[c] >= 20 and f >= 5), key=lambda x: -x["rate"])[:8]
    by_source = Counter(r["source"] for r in pushback)
    return {
        "prompts": prompts,
        "pushbacks": len(pushback),
        "pushback_rate": len(pushback) / prompts if prompts else 0,
        "pushback_by_source": dict(by_source),
        "interrupts": sum(1 for r in rows if r["kind"] == "interrupt"),
        "rejected_tool_calls": sum(1 for r in rows if r["kind"] == "tool_rejected"),
        "themes": theme_list[:8],
        "tool_calls": len(tools),
        "tool_failure_rate": (sum(1 for r in tools if r["status"] == "failed") / len(tools)) if tools else 0,
        "denials": dict(denials.most_common()),
        "failing_commands": failing,
    }


def _quote(text: str, n: int = 140) -> str:
    t = " ".join(request_part(text).split())
    return t if len(t) <= n else t[: n - 1] + "…"


# ---------------------------------------------------------------- search


def search(con: sqlite3.Connection, query: str, limit: int = 20, who: str = "all", source: str | None = None,
           scope: Scope | None = None) -> list[dict]:
    """Messages that match `query`, best and most recent first. `scope` narrows it to a period, tool or project.
    Each hit says which message it is (`session_id`, `ref`; `seq` is where it sits today), how it got there (`kind`) and whether the match is only in
    pasted material (`in_pasted`): words someone pasted are not words they said."""
    plain = " ".join(f'"{t}"' for t in re.findall(r"[\w.'-]+", query))
    fts = query if re.search(r'["*()]|\b(AND|OR|NOT|NEAR)\b', query) else plain
    if not fts.strip():
        return []
    cond, args = ["s.kind = 'main'"], [fts]
    if who == "me":
        cond.append("m.author = 'human'")
    elif who == "ai":
        cond.append("m.role = 'assistant'")
    if source:
        cond.append("s.source = ?")
        args.append(source)
    if scope is not None:
        w, a = scope.where("m.timestamp")
        cond.append(f"({w})")
        args.extend(a)
    sql = f"""
        SELECT m.timestamp, s.source, s.project, s.title, m.author, m.author_from, m.session_id, m.seq, m.ref,
               s.source_path, s.kept,
               snippet(messages_fts, 0, '\x01', '\x02', '…', 18) AS hit, m.kind, m.pasted,
               CASE WHEN m.pasted > 0 THEN m.text END AS full_text
        FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid JOIN sessions s ON s.id = m.session_id
        WHERE messages_fts MATCH ? AND {' AND '.join(cond)}
        ORDER BY bm25(messages_fts) + (julianday('now') - julianday(m.timestamp)) / 60.0 LIMIT ?"""
    try:
        rows = con.execute(sql, (*args, limit)).fetchall()
    except sqlite3.OperationalError:  # a stray quote or bracket is not a query: look for the words themselves
        if not plain:
            return []
        rows = con.execute(sql, (plain, *args[1:], limit)).fetchall()
    words = [w.lower() for w in re.findall(r"[\w'-]{3,}", query) if w not in ("AND", "OR", "NOT", "NEAR")]
    out = []
    for r in rows:
        d = dict(r)
        text = d.pop("full_text")
        pasted = d.pop("pasted")
        typed = request_part(text).lower() if text else ""
        # the index matches word stems, so compare on the start of each word
        d["in_pasted"] = bool(pasted) and not any(w[: max(4, len(w) - 3)] in typed for w in words)
        out.append(d)
    return out


def recent(sc: Scope, limit: int = 20) -> list[dict]:
    """The conversations you drove, most recent first: where to look when you remember when, not which words."""
    w, a = sc.where("s.ended_at")
    rows = sc.q(f"""SELECT s.id AS session_id, s.source, s.project, s.title, s.started_at, s.ended_at, s.n_human,
                           s.n_messages, s.active_minutes, s.compacted, s.source_path, s.kept
                    FROM sessions s WHERE s.kind = 'main' AND s.n_human > 0 AND {w}
                    ORDER BY s.ended_at DESC LIMIT ?""", *a, limit)
    return [dict(r) for r in rows]


def resolve_project(con: sqlite3.Connection, name: str) -> tuple[str | None, list[str]]:
    """The project someone means: its exact name, or the only one that contains what they typed. Otherwise None
    and the names they may have meant, most recently used first."""
    if con.execute("SELECT 1 FROM sessions WHERE project = ? LIMIT 1", (name,)).fetchone():
        return name, []
    names = [r[0] for r in con.execute("SELECT project FROM sessions WHERE project IS NOT NULL AND kind = 'main' "
                                       "GROUP BY project ORDER BY max(ended_at) DESC")]
    near = [n for n in names if name.lower() in n.lower()]
    if len(near) == 1:
        return near[0], []
    return None, (near or names)[:12]


def conversation(con: sqlite3.Connection, session_id: str, seq: int, before: int = 3, after: int = 8) -> dict | None:
    """Part of one conversation, around message `seq`, with what it takes to say where it is."""
    meta = con.execute("SELECT id, source, project, title, started_at, source_path, n_messages, kept FROM sessions"
                       " WHERE id = ?", (session_id,)).fetchone()
    if not meta:
        return None
    last = con.execute("SELECT max(seq) FROM messages WHERE session_id = ?", (session_id,)).fetchone()[0] or 0
    msgs = session_excerpt(con, session_id, seq, before, after)
    return {"session": dict(meta), "seq": seq, "last_seq": last, "messages": msgs,
            "tool_calls": tool_calls_after(con, session_id, msgs)}


def tool_calls_after(con: sqlite3.Connection, session_id: str, msgs: list[dict]) -> list[dict]:
    """What the tools did after each of these messages: one line per call, never its output. `after_ref` is the
    message a call follows: what the AI said when it made the call, or what was said just before."""
    if not msgs:
        return []
    ref = {m["seq"]: m["ref"] for m in msgs}
    rows = con.execute("""SELECT after_seq, timestamp, tool, command, target, status, exit_code FROM tool_calls
                          WHERE session_id = ? AND after_seq BETWEEN ? AND ? ORDER BY id""",
                       (session_id, msgs[0]["seq"], msgs[-1]["seq"])).fetchall()
    return [{"after_ref": ref.get(r["after_seq"]), **dict(r)} for r in rows if r["after_seq"] in ref]


def reference(session_id: str, ref: str | None, when: str | None, source: str | None, project: str | None,
              title: str | None) -> str:
    """One line that leads back to a message or a conversation: the command that opens it, then what it is.
    It names the message by its `ref`, which stays the same when the index is rebuilt."""
    what = " · ".join(x for x in ((when or "")[:10], source, project, f"“{' '.join(title.split())[:60]}”" if title else "") if x)
    return f"vibewrapped show {session_id}" + (f" {ref}" if ref else "") + (f"  # {what}" if what else "")


def find_message(con: sqlite3.Connection, session_id: str, which: str | None) -> tuple[int | None, str | None]:
    """Where a message sits (`seq`), from its ref or the start of one, or from a position. (None, why) when it
    cannot be told which message was meant: a reference never opens a different message than the one it named."""
    which = (which or "").strip()
    if not which:
        return None, None
    last = con.execute("SELECT max(seq) FROM messages WHERE session_id = ?", (session_id,)).fetchone()[0]
    if which.isdigit():  # a position: where a message sits today, which a later rebuild can change
        return (int(which), None) if last is not None and int(which) <= last else (
            None, f"This conversation has no message {which}: its last one is {last if last is not None else 'none'}.")
    like = which.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = con.execute("SELECT seq FROM messages WHERE session_id = ? AND ref LIKE ? ESCAPE '\\' LIMIT 3",
                       (session_id, like)).fetchall()
    if len(rows) == 1 and len(which) >= 5:
        return rows[0][0], None
    if rows:
        return None, (f"More than one message here starts with {which}." if len(rows) > 1 else
                      f"{which} is too short to name one message.") + " Use the whole reference."
    return None, (f"No message {which} in this conversation. It may be read differently now than when the reference "
                  "was made, or it is no longer there. The conversation itself is still here.")


def find_session(con: sqlite3.Connection, session: str) -> str | None:
    """A session id from the start of one, as long as only one session starts that way."""
    if con.execute("SELECT 1 FROM sessions WHERE id = ?", (session,)).fetchone():
        return session
    like = session.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = con.execute("SELECT id FROM sessions WHERE id LIKE ? ESCAPE '\\' LIMIT 2", (like,)).fetchall()
    return rows[0][0] if len(rows) == 1 and len(session) >= 6 else None


def session_excerpt(con: sqlite3.Connection, session_id: str, seq: int, before: int = 3, after: int = 6) -> list[dict]:
    rows = con.execute("""SELECT seq, ref, role, author, author_from, timestamp, text, kind, pasted FROM messages
                          WHERE session_id = ? AND seq BETWEEN ? AND ?
                          ORDER BY seq""", (session_id, seq - before, seq + after)).fetchall()
    return [dict(r) for r in rows]

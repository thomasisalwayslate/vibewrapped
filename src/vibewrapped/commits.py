"""Your commit messages, read with `git log` in the projects you worked on with AI.

Read-only. It runs git (when it is installed) in the folders your sessions took place in and keeps the
commits made with your git email, or with any GitHub no-reply address of the same account (so a renamed
account still counts). It stays offline unless you pass `--github`: then it also asks GitHub, through the
`gh` command you are signed in to, for your commits in repositories that are not on this computer.

Who typed a commit message cannot be known. What can: an AI ran the commit when its time falls inside a
git command an AI ran in one of your sessions, when its message is in such a command, or when it carries
an AI's Co-authored-by or "Generated with" line. That is a floor ("at least"); the rest are not called yours.
"""

from __future__ import annotations

import bisect
import json
import re
import shutil
import subprocess
from collections import Counter
from datetime import datetime
from pathlib import Path
from statistics import median

from . import insights, profile

MAX_REPOS = 80
MAX_PER_REPO = 5000
GITHUB_PAGES = 10  # GitHub's search gives at most 1,000 results: the newest ten pages of 100
NOREPLY = re.compile(r"^(\d+)\+[^@]+@users\.noreply\.github\.com$")
AI_LINE = re.compile(r"^(co-authored-by:.*\b(claude|codex|copilot|cursor|gemini|anthropic|openai|aider|devin|jules)\b"
                     r"|.*generated with.*\b(claude|codex|cursor|copilot|gemini)\b)", re.I | re.M)
PREFIX = re.compile(r"^([a-z]+)(\([^)]*\))?!?:\s*")
VERBS = set("""add allow adjust align avoid build bump cache change check clean clarify close collapse copy create cut
default delete deploy describe disable document drop enable ensure explain expose extract fix format guard handle hide
implement improve include introduce keep let limit link load log make mark merge migrate move name note open polish port
prefer prevent publish raise read rebuild record redesign refactor regenerate release remove rename reorder replace
require reset resolve restore restyle return reuse revert reword rewrite run save scope send set ship show shorten
simplify skip sort speed split start stop store support switch sync test tidy track translate trim turn tweak unify
update upgrade upload use validate wire write preserve finish prepare refine apply center centre give focus design
archive draw put debug strip refresh label park match integrate reveal bring tighten soften harden calm warn fill
generate group hook import index measure parse pin plan point post price print push query quote rank rate reach
reach redo reduce render repair report rework seed serve share sign size slow stack stage style swap teach tell
trace trigger unlock verify watch wrap""".split())
ARTICLES = {"the", "a", "an", "each", "every", "one", "no", "all", "this"}


def _git(args: list[str], cwd: Path | None = None) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=15,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _root(folder: Path) -> Path | None:
    home = Path.home()
    for d in [folder, *folder.parents]:
        if d == home or d == d.parent:
            return None  # a repository at the home folder would hold everything: leave it out
        if (d / ".git").exists():
            return d
    return None


def repositories(sc: insights.Scope) -> dict[str, Path]:
    """Project name -> repository folder, for the projects in this period, most recent first."""
    w, a = sc.where()
    seen: dict[Path, str] = {}
    for r in sc.q(f"""SELECT s.project, s.cwd, max(s.started_at) AS last FROM sessions s
                      WHERE s.kind = 'main' AND s.cwd IS NOT NULL AND {w} GROUP BY s.cwd ORDER BY last DESC""", *a):
        root = _root(Path(r["cwd"]).expanduser())
        if root and root not in seen:
            seen[root] = r["project"] or root.name
        if len(seen) >= MAX_REPOS:
            break
    return {name: root for root, name in seen.items()}


def _identity(roots: list[Path], github_id: str | None = None) -> tuple[set[str], set[str]]:
    """Your git emails, and the numeric ids of your GitHub no-reply addresses (the id survives a rename)."""
    found = {(_git(["config", "--global", "--get", "user.email"]) or "").strip().lower()}
    for root in roots:
        found.add((_git(["config", "--get", "user.email"], root) or "").strip().lower())
    emails = {e for e in found if e}
    ids = {m.group(1) for e in emails if (m := NOREPLY.match(e))}
    return emails, ids | ({github_id} if github_id else set())


def _mine(email: str, who: tuple[set[str], set[str]]) -> bool:
    email = email.lower()
    m = NOREPLY.match(email)
    return email in who[0] or bool(m and m.group(1) in who[1])


def _when(iso: str) -> float | None:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _commit(sha: str, project: str, date: str, message: str) -> dict:
    subject, _, body = message.strip().partition("\n")
    return {"sha": sha, "project": project, "date": date, "t": _when(date), "subject": subject.strip(), "body": body.strip()}


def _log(root: Path, project: str, since: str | None, who: tuple[set[str], set[str]]) -> list[dict]:
    args = ["log", "--no-merges", f"-n{MAX_PER_REPO}", "--format=%H%x1f%aI%x1f%ae%x1f%B%x1e"]
    if since:
        args.append(f"--since={since}")
    out = _git(args, root) or ""
    items = []
    for rec in out.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) == 4 and _mine(parts[2], who):
            items.append(_commit(parts[0], project, parts[1], parts[3]))
    return items


def _gh(args: list[str]) -> str | None:
    try:
        r = subprocess.run(["gh", *args], capture_output=True, text=True, timeout=30, encoding="utf-8", errors="replace")
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def github(since: str | None = None) -> dict:
    """Your commits as GitHub knows them (default branches), newest first: only run when you pass --github."""
    if not shutil.which("gh"):
        return {"error": "the GitHub command (gh) is not installed"}
    try:
        me = json.loads(_gh(["api", "user"]) or "")
    except ValueError:
        return {"error": "gh is not signed in: run `gh auth login`"}
    query = f"author:{me['login']}" + (f" author-date:>={since[:10]}" if since else "")
    found, total = [], 0
    for page in range(1, GITHUB_PAGES + 1):
        raw = _gh(["api", "-X", "GET", "search/commits", "-f", f"q={query}", "-f", "sort=author-date", "-f", "order=desc",
                   "-f", "per_page=100", "-f", f"page={page}"])
        try:
            data = json.loads(raw or "")
        except ValueError:
            break
        total = data.get("total_count", total)
        rows = data.get("items") or []
        for it in rows:
            c = it.get("commit") or {}
            if len(it.get("parents") or []) > 1:
                continue  # a merge
            found.append(_commit(it.get("sha", ""), (it.get("repository") or {}).get("name", "github"),
                                 (c.get("author") or {}).get("date", ""), c.get("message", "")))
        if len(rows) < 100:
            break
    return {"login": me["login"], "id": str(me.get("id", "")), "total": total, "commits": found}


def _flat(text: str) -> str:
    return " ".join(re.sub(r"[\"'`\\]", "", text.replace("⏎", " ")).lower().split())


def _ai_runs(sc: insights.Scope) -> tuple[list[tuple[float, float]], str]:
    """When an AI ran a git command in your sessions (start, end), and the text of every `git commit` it ran."""
    spans, text = [], []
    for r in sc.q("SELECT t.timestamp, t.duration_s, t.command FROM tool_calls t WHERE t.command LIKE '%git %'"):
        start = _when(r["timestamp"] or "")
        if start is not None:
            spans.append((start, start + min(r["duration_s"] or 120, 1800)))
        if "git commit" in r["command"]:
            text.append(_flat(r["command"]))
    return sorted(spans), "\n".join(text)


def _mark(items: list[dict], sc: insights.Scope) -> None:
    """Set `ai` on each commit: True when an AI ran it, as far as your sessions show."""
    spans, ran = _ai_runs(sc)
    starts = [a for a, _ in spans]
    for c in items:
        s, t = _flat(c["subject"]), c.get("t")
        timed = False
        if t is not None:
            i = bisect.bisect_right(starts, t + 3)
            timed = any(end >= t - 3 for _, end in spans[max(0, i - 40):i])
        c["ai"] = timed or bool(AI_LINE.search(c["body"])) or (len(s) >= 12 and s in ran)


def collect(sc: insights.Scope, use_github: bool = False) -> dict | None:
    repos = repositories(sc) if shutil.which("git") else {}
    since = sc.start.isoformat() if sc.start else None
    hub = github(since) if use_github else None
    who = _identity(list(repos.values()), (hub or {}).get("id"))
    items = [c for name, root in repos.items() for c in _log(root, name, since, who)] if who[0] or who[1] else []
    here = {c["sha"] for c in items}
    extra = [c for c in (hub or {}).get("commits", []) if c["sha"] not in here]
    items += extra
    _mark(items, sc)
    out = summarize(items)
    if out and hub:
        out["github"] = ({"error": hub["error"]} if "error" in hub else
                         {"login": hub["login"], "total": hub["total"], "read": len(hub["commits"]), "added": len(extra)})
    return out


def counts(sc: insights.Scope) -> dict[str, int]:
    """Your commits in this period, per project."""
    if not shutil.which("git"):
        return {}
    repos = repositories(sc)
    who = _identity(list(repos.values()))
    since = sc.start.isoformat() if sc.start else None
    return {name: len(_log(root, name, since, who)) for name, root in repos.items()} if who[0] or who[1] else {}


def _first_word(subject: str) -> str:
    return (PREFIX.sub("", subject).split() or [""])[0]


def _mood(word: str) -> str:
    w = word.lower().strip(":,.")
    if w in VERBS:
        return "imperative"
    if w in ARTICLES:
        return "describe"
    if w.endswith("ed") and (w[:-2] in VERBS or w[:-1] in VERBS or w[:-3] in VERBS):
        return "past"
    if w.endswith("s") and (w[:-1] in VERBS or w[:-2] in VERBS):
        return "present"
    if w.endswith("ing") and (w[:-3] in VERBS or w[:-3] + "e" in VERBS or w[:-4] in VERBS):
        return "gerund"
    return "other"


MOODS = {"imperative": "a verb, like Add or Fix", "describe": "what changed, like The menu opens on…", "past": "a past tense, like Added or Fixed",
         "present": "a verb ending in s, like Adds or Fixes", "gerund": "an -ing verb, like Adding or Fixing",
         "other": "no verb in particular"}


def _language(text: str) -> str | None:
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    scores = sorted(((sum(w in s for w in words), k) for k, s in profile.STOP_SETS.items()), reverse=True)
    (best, lang), (second, _) = scores[0], scores[1]
    return profile.LANG_NAMES.get(lang, lang) if best >= 1 and best > second else None


def summarize(items: list[dict]) -> dict | None:
    """How the commit messages read: length, mood, capitals, prefixes, bodies, language, and how many an AI ran."""
    if len(items) < 5:
        return None
    basis = items
    by_ai = sum(bool(c.get("ai")) for c in items)
    subjects = [c["subject"] for c in basis if c["subject"]]
    if not subjects:
        return None
    n = len(subjects)
    moods = Counter(_mood(_first_word(s)) for s in subjects)
    mood, mood_n = moods.most_common(1)[0]
    prefixes = Counter(m.group(1) for s in subjects if (m := PREFIX.match(s)))
    stripped = [PREFIX.sub("", s) for s in subjects]
    langs = Counter(x for c in basis if (x := _language(c["subject"] + " " + c["body"])))
    lang_total = sum(langs.values()) or 1
    mid = sorted(set(subjects), key=lambda s: abs(len(s) - median(len(x) for x in subjects)))
    examples = []
    for s in mid:
        if len(s) <= 72 and s not in examples:
            examples.append(s)
        if len(examples) == 3:
            break
    return {
        "count": len(items), "by_ai": by_ai, "unmatched": len(items) - by_ai, "ai_share": by_ai / len(items),
        "repos": len({c["project"] for c in items}),
        "median_chars": round(median(len(s) for s in subjects)),
        "median_words": round(median(len(s.split()) for s in subjects)),
        "mood": MOODS[mood] + f" ({mood_n / n:.0%})", "mood_key": mood, "mood_share": mood_n / n,
        "moods": {k: v / n for k, v in moods.most_common()},
        "capital_share": sum(s[:1].isupper() for s in stripped) / n,
        "period_share": sum(s.rstrip().endswith(".") for s in subjects) / n,
        "prefix_share": sum(prefixes.values()) / n,
        "prefixes": [p for p, _ in prefixes.most_common(4)],
        "prefix": (", ".join(f"{p}:" for p, _ in prefixes.most_common(3)) + f" ({sum(prefixes.values()) / n:.0%})"
                   if prefixes else "none"),
        "body_share": sum(bool(c["body"]) for c in basis) / len(basis),
        "trailer_share": sum(bool(AI_LINE.search(c["body"])) for c in items) / len(items),
        "languages": [{"language": k, "share": v / lang_total} for k, v in langs.most_common(3)],
        "examples": examples,
    }


def rule(c: dict) -> dict:
    """One rule for voice.md: write commit messages the way these read."""
    parts = []
    starts = {"imperative": "start with a verb in the imperative (Add, Fix, Update)",
              "past": "start with a verb in the past tense (Added, Fixed)",
              "present": "start with a verb ending in s (Adds, Fixes)",
              "gerund": "start with an -ing verb (Adding, Fixing)",
              "describe": "describe what changed (The menu opens on…)"}
    if c["mood_key"] in starts and c["mood_share"] >= 0.5:
        parts.append(starts[c["mood_key"]])
    elif c["moods"].get("imperative", 0) + c["moods"].get("describe", 0) >= 0.6:
        parts.append("start with a verb (Add, Fix) or say what changed (The menu opens on…)")
    parts.append(f"keep the first line to about {c['median_chars']} characters")
    if c["capital_share"] >= 0.7:
        parts.append("begin it with a capital letter")
    elif c["capital_share"] <= 0.3:
        parts.append("begin it in lowercase")
    if c["period_share"] <= 0.2:
        parts.append("no full stop at the end")
    elif c["period_share"] >= 0.7:
        parts.append("end it with a full stop")
    if c["prefix_share"] >= 0.5:
        parts.append("put a type first, like " + " or ".join(f"{p}:" for p in c["prefixes"][:2]))
    elif c["prefix_share"] <= 0.1:
        parts.append("no type prefix like feat: or fix:")
    if c["body_share"] <= 0.15:
        parts.append("usually no body")
    elif c["body_share"] >= 0.6:
        parts.append("a short body that says why")
    if c["languages"] and c["languages"][0]["share"] >= 0.8:
        parts.append(f"in {c['languages'][0]['language']}")
    elif len(c["languages"]) > 1:
        parts.append("in the language the repository already uses")
    if c["trailer_share"] < 0.05:
        parts.append("and no Co-authored-by or “Generated with” line")
    text = ("Commit messages are written in my voice too, so the rules above come first. Keep the shape my "
            "repositories already use: " + ", ".join(parts) + ".")
    why = f"that is how {c['count']:,} commits in {c['repos']} repositor{'ies' if c['repos'] != 1 else 'y'} read"
    if c["ai_share"] >= 0.05:
        why += f"; an AI ran at least {c['ai_share']:.0%} of them"
    return {"rule": text, "why": why}

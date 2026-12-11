"""Your commit messages, read with `git log` in the projects you worked on with AI.

Local and read-only: it runs git (when it is installed) in the folders your sessions took place in,
keeps the commits made with your git email, and never contacts GitHub or any other server. A commit
counts as written by an AI when its message is in a `git commit` an AI ran in one of your sessions,
or when it carries an AI's Co-authored-by or "Generated with" line.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path
from statistics import median

from . import insights, profile

MAX_REPOS = 40
MAX_PER_REPO = 400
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


def _emails(roots: list[Path]) -> set[str]:
    found = {(_git(["config", "--global", "--get", "user.email"]) or "").strip().lower()}
    for root in roots:
        found.add((_git(["config", "--get", "user.email"], root) or "").strip().lower())
    return {e for e in found if e}


def _log(root: Path, project: str, since: str | None, emails: set[str]) -> list[dict]:
    args = ["log", "--no-merges", f"-n{MAX_PER_REPO}", "--format=%H%x1f%aI%x1f%ae%x1f%B%x1e"]
    if since:
        args.append(f"--since={since}")
    out = _git(args, root) or ""
    items = []
    for rec in out.split("\x1e"):
        parts = rec.strip("\n").split("\x1f")
        if len(parts) != 4 or parts[2].lower() not in emails:
            continue
        message = parts[3].strip()
        subject, _, body = message.partition("\n")
        items.append({"project": project, "date": parts[1], "subject": subject.strip(), "body": body.strip()})
    return items


def _flat(text: str) -> str:
    return " ".join(re.sub(r"[\"'`\\]", "", text.replace("⏎", " ")).lower().split())


def _ai_commands(sc: insights.Scope) -> str:
    """Every `git commit` an AI ran in your sessions, as one lowercase string to look messages up in."""
    rows = sc.q("SELECT t.command FROM tool_calls t WHERE t.command LIKE '%git commit%'")
    return "\n".join(_flat(r["command"]) for r in rows if r["command"])


def collect(sc: insights.Scope) -> dict | None:
    if not shutil.which("git"):
        return None
    repos = repositories(sc)
    emails = _emails(list(repos.values())) if repos else set()
    if not emails:
        return None
    since = sc.start.isoformat() if sc.start else None
    items = [c for name, root in repos.items() for c in _log(root, name, since, emails)]
    ran = _ai_commands(sc)
    for c in items:
        s = _flat(c["subject"])
        c["ai"] = bool(AI_LINE.search(c["body"])) or (len(s) >= 12 and s in ran)
    return summarize(items)


def counts(sc: insights.Scope) -> dict[str, int]:
    """Your commits in this period, per project."""
    if not shutil.which("git"):
        return {}
    repos = repositories(sc)
    emails = _emails(list(repos.values())) if repos else set()
    since = sc.start.isoformat() if sc.start else None
    return {name: len(_log(root, name, since, emails)) for name, root in repos.items()} if emails else {}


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


MOODS = {"imperative": "a verb, like Add or Fix", "past": "a past tense, like Added or Fixed",
         "present": "a verb ending in s, like Adds or Fixes", "gerund": "an -ing verb, like Adding or Fixing",
         "other": "no verb in particular"}


def _language(text: str) -> str | None:
    words = re.findall(r"[a-zà-ÿ']+", text.lower())
    scores = sorted(((sum(w in s for w in words), k) for k, s in profile.STOP_SETS.items()), reverse=True)
    (best, lang), (second, _) = scores[0], scores[1]
    return profile.LANG_NAMES.get(lang, lang) if best >= 1 and best > second else None


def summarize(items: list[dict]) -> dict | None:
    """How the commit messages read: length, mood, capitals, prefixes, bodies, language, and who wrote them."""
    if len(items) < 5:
        return None
    yours = [c for c in items if not c.get("ai")]
    basis = yours if len(yours) >= 10 else items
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
        "count": len(items), "yours": len(yours), "by_ai": len(items) - len(yours),
        "ai_share": (len(items) - len(yours)) / len(items),
        "measured": "yours" if basis is yours else "all",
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
    text = "Write commit messages like mine: " + ", ".join(parts) + "."
    whose = "my own" if c["measured"] == "yours" else "the"
    return {"rule": text, "why": f"from {whose} {c['yours'] if c['measured'] == 'yours' else c['count']} commits "
                                 f"in {c['repos']} repositor{'ies' if c['repos'] != 1 else 'y'}"}

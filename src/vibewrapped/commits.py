"""Your commits per project, counted with `git log` in the projects you worked on with AI.

Local and read-only. It runs git (when it is installed) in the folders your sessions took place in and
counts the commits made with your git email, or with any GitHub no-reply address of the same account (so a
renamed account still counts). It never contacts GitHub or any other server, and it does not say who wrote
or ran a commit: that cannot be known from here.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from . import insights

MAX_REPOS = 80
MAX_PER_REPO = 5000
NOREPLY = re.compile(r"^(\d+)\+[^@]+@users\.noreply\.github\.com$")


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


def _identity(roots: list[Path]) -> tuple[set[str], set[str]]:
    """Your git emails, and the numeric ids of your GitHub no-reply addresses (the id survives a rename)."""
    found = {(_git(["config", "--global", "--get", "user.email"]) or "").strip().lower()}
    for root in roots:
        found.add((_git(["config", "--get", "user.email"], root) or "").strip().lower())
    emails = {e for e in found if e}
    ids = {m.group(1) for e in emails if (m := NOREPLY.match(e))}
    return emails, ids


def _mine(email: str, who: tuple[set[str], set[str]]) -> bool:
    email = email.lower()
    m = NOREPLY.match(email)
    return email in who[0] or bool(m and m.group(1) in who[1])


def _commit(sha: str, project: str, date: str, message: str) -> dict:
    subject, _, body = message.strip().partition("\n")
    return {"sha": sha, "project": project, "date": date, "subject": subject.strip(), "body": body.strip()}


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


def counts(sc: insights.Scope) -> dict[str, int]:
    """Your commits in this period, per project."""
    if not shutil.which("git"):
        return {}
    repos = repositories(sc)
    who = _identity(list(repos.values()))
    since = sc.start.isoformat() if sc.start else None
    return {name: len(_log(root, name, since, who)) for name, root in repos.items()} if who[0] or who[1] else {}

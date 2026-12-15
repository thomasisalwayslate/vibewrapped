"""Generated sample history for `--demo`, screenshots and tests. No real data involved."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .core import Projects, Session, iso

DEMO_END = date(2026, 12, 11)
HOME = Path("/home/demo")
PROJECTS = ["atlas-api", "garden-app", "pixel-quest", "thesis", "recipe-bot", "dotfiles"]
SOURCES = [("claude-code", "anthropic", ["claude-opus-5-5", "claude-sonnet-5-5"], 0.47),
           ("codex", "openai", ["gpt-6.1", "gpt-6.1-mini"], 0.33),
           ("opencode", "ollama", ["qwen3-coder:32b", "gpt-oss:20b"], 0.14),
           ("ollama", "ollama", ["llama4:16b"], 0.06)]
ASKS = [
    "fix the failing test in {f}", "add a loading state to the {thing} screen", "why does {f} crash on startup?",
    "explain what {term} is, in simple terms", "make the {thing} page faster", "review my last commit",
    "write tests for {f}", "rename {thing} to {thing2} everywhere", "can you check if the build passes",
    "research how other apps handle {thing}", "plan the {thing} feature, short", "clean up {f}",
    "what's the difference between {term} and {term2}?", "push it", "deploy the preview",
    "update the readme for the {thing} changes", "compare {term} and {term2} for this project",
]
FOLLOWUPS = ["yes", "ok go", "do it", "looks good, ship it", "perfect", "and also add a test for that",
             "can you explain that part again?", "now the {thing} screen", "1. keep the api\n2. drop the cache\n3. retry"]
# Eight of them, and the two without a {thing} stay without one: the made-up year is drawn from one random
# sequence, so a longer list or another placeholder changes every number in the demo.
PUSHBACKS = ["no, don't add a new dependency for that", "that's not what i asked, keep it simple",
             "why did you change the {thing} file?", "you forgot to run the tests",
             "i didn't ask for a rewrite, just the fix", "stop asking and just do it",
             "that's too much, i only wanted the one button", "i said only the {thing} screen"]
WORDS = {"f": ["auth.ts", "router.py", "main.swift", "Inventory.cs", "db.go", "styles.css"],
         "thing": ["settings", "checkout", "onboarding", "search", "inventory", "profile", "map"],
         "thing2": ["preferences", "cart", "welcome", "finder", "bag"],
         "term": ["a webhook", "CORS", "a migration", "an ORM", "SSR", "a mutex", "git lfs"],
         "term2": ["polling", "a proxy", "a seed", "raw SQL", "CSR", "a channel", "a submodule"]}
# Asking an AI to write something in your name, then correcting how it sounds (for `vibewrapped voice`).
DRAFTS = ["draft an email to the {who} about the {thing} delay", "write the release notes for the {thing} update",
          "write a short post about the {thing} launch", "write a commit message for the {thing} fix",
          "reply to the {who}, say yes but next week", "write the intro for the {thing} readme"]
WHO = ["client", "landlord", "team", "supervisor", "designer"]
EDITS = [("too formal, write it like i talk", 5), ("shorter, nobody reads all that", 4),
         ("no em dashes, i never use them", 4), ("less corporate, it sounds like an ai wrote it", 3),
         ("no bullet points, it's an email", 2), ("drop the emoji", 2), ("too many exclamation marks", 2),
         ("plain words please, no jargon", 1)]
DONE = ["perfect, thanks", "good, send me the final version", "ok that works", "nice"]
# From the second half of the made-up year, asks come with a line of context, so prompts grow longer the way
# real ones do. Picked by position, not drawn, so the random sequence (and every other number) stays the same.
BRIEFS = ["keep the change small and run the tests when you're done",
          "follow the existing patterns in the codebase and don't add new dependencies",
          "check the edge cases first, then explain what you changed and why",
          "match the style of the other screens and keep it accessible on small phones"]
COMMANDS = [("npm test", 0.15), ("npm run build", 0.08), ("pytest -q", 0.12), ("git status", 0.0), ("git push", 0.04),
            ("cargo build", 0.2), ("rg TODO src", 0.0), ("ls -la", 0.0), ("docker compose up -d", 0.1)]


def _fill(rng: random.Random, tpl: str) -> str:
    out = tpl
    for k, vals in WORDS.items():
        while "{" + k + "}" in out:
            out = out.replace("{" + k + "}", rng.choice(vals), 1)
    return out


def demo_results(seed: int = 7, days: int = 330) -> list[dict]:
    rng = random.Random(seed)
    projects = Projects(HOME)
    results: list[dict] = []
    codex_week = 0.0
    n = 0
    for i in range(days):
        day = DEMO_END - timedelta(days=days - 1 - i)
        ramp = 0.35 + 0.6 * i / days
        if day.weekday() == 0:
            codex_week = 0.0
        p_active = ramp * (0.55 if day.weekday() >= 5 else 0.92)
        if rng.random() > p_active:
            continue
        busy = rng.random() < 0.2
        for _ in range(rng.choice([1, 1, 2, 2, 3, 4]) + (2 if busy else 0)):
            src, provider, models, _w = rng.choices(SOURCES, weights=[s[3] for s in SOURCES])[0]
            project = rng.choice(PROJECTS[:4] if rng.random() < 0.8 else PROJECTS)
            start = datetime(day.year, day.month, day.day, tzinfo=UTC) + timedelta(
                hours=rng.choice([8, 9, 10, 13, 14, 15, 16, 20, 21, 22, 23]) - 1, minutes=rng.randrange(60))
            n += 1
            s = Session(f"demo-{n:05d}", src, f"demo://{src}/{n}", projects)
            s.row.update(cwd=str(HOME / "code" / project) if src != "ollama" else None, client=src, provider=provider)
            model = rng.choice(models)
            t = start
            prompts = rng.randint(3, 45 if busy else 25)
            for k in range(prompts):
                if k == 0:
                    text = _fill(rng, rng.choice(ASKS))
                elif rng.random() < 0.09:
                    text = _fill(rng, rng.choice(PUSHBACKS))
                elif rng.random() < 0.35:
                    text = _fill(rng, rng.choice(FOLLOWUPS))
                else:
                    text = _fill(rng, rng.choice(ASKS))
                if i > days * 0.45 and not text.startswith(tuple(f.split("{")[0] for f in FOLLOWUPS + PUSHBACKS)):
                    text = f"{text}. {BRIEFS[(n + k) % len(BRIEFS)]}"
                if rng.random() < 0.6:
                    text = text.lower()
                s.tick(t.timestamp())
                s.add_message("user", "human", t.timestamp(), text)
                if rng.random() < 0.04:
                    s.add_interrupt(t.timestamp() + 20)
                t += timedelta(seconds=rng.randint(20, 240))
                for _c in range(rng.randint(0, 5) if src != "ollama" else 0):
                    cmd, fail = rng.choice(COMMANDS)
                    ok = rng.random() > fail
                    s.add_tool_call(tool="Bash" if src == "claude-code" else "exec_command", command=f"cd {HOME}/code/{project} && {cmd}",
                                    target=None, timestamp=s.messages[-1]["timestamp"], status="ok" if ok else "failed",
                                    denial_kind=None, exit_code=0 if ok else 1, duration_s=rng.uniform(0.2, 40))
                s.add_model(model, provider)
                s.add_message("assistant", "model", t.timestamp(), f"Done: {text[:40]}…", model=model)
                local = provider in ("ollama", "lmstudio")
                s.add_usage(t.timestamp(), model=model, provider=provider, input=rng.randint(800, 6000),
                            output=rng.randint(300, 4000), cache_read=0 if local else rng.randint(20_000, 160_000),
                            cache_write=0 if local else rng.randint(0, 8000))
                if src == "codex":
                    codex_week = min(100.0, codex_week + rng.uniform(0.1, 0.6))
                    if k % 5 == 0:
                        s.add_limit(t.timestamp(), "sample", window="weekly", used_percent=round(codex_week),
                                    resets_at=(t + timedelta(days=7 - day.weekday())).timestamp())
                        s.add_limit(t.timestamp(), "sample", window="5h", used_percent=min(100, 8 * k + rng.randint(0, 30)))
                if src == "claude-code" and busy and k == prompts - 1 and rng.random() < 0.5:
                    s.add_limit(t.timestamp(), "hit", window=rng.choice(["5h", "5h", "weekly"]),
                                message="You've hit your session limit · resets 6pm")
                t += timedelta(seconds=rng.randint(30, 600))
            if prompts > 30:
                s.row["compacted"], s.row["n_compactions"] = 1, prompts // 30
            results.append(s.finish())
    results += _writing_sessions(random.Random(seed + 101), projects, days)
    results += _decision_sessions(projects)
    results.append(_long_run(projects))
    return results


def _long_run(projects: Projects) -> dict:
    """One word that set off a long run of tool calls, for the story's moment slide."""
    t = datetime(2026, 10, 14, 21, 12, tzinfo=UTC)
    s = Session("demo-run", "claude-code", "demo://claude-code/run", projects)
    s.row.update(cwd=str(HOME / "code" / "pixel-quest"), client="claude-code", provider="anthropic")
    s.add_model("claude-opus-5-5", "anthropic")
    s.tick(t.timestamp())
    s.add_message("user", "human", t.timestamp(), "continue")
    for c in range(312):
        at = t + timedelta(seconds=30 + c * 31)
        s.tick(at.timestamp())
        s.add_tool_call(tool="Bash", command=f"cd {HOME}/code/pixel-quest && {COMMANDS[c % len(COMMANDS)][0]}",
                        target=None, timestamp=iso(at.timestamp()), status="ok", denial_kind=None, exit_code=0,
                        duration_s=4.0)
    end = t + timedelta(seconds=30 + 312 * 31)
    s.add_message("assistant", "model", end.timestamp(), "Done: the level editor saves, loads and undoes.",
                  model="claude-opus-5-5")
    s.add_message("user", "human", (end + timedelta(minutes=4)).timestamp(), "nice")
    return s.finish()


# A decision and the design it overruled, written out so the website's example (`search sqlite postgres`) works here.
DECISIONS = [
    ("claude-code", "anthropic", "claude-opus-5-5", datetime(2026, 2, 27, 15, 12, tzinfo=UTC), [
        "sketch the sync design",
        "Option A puts SQLite on each device and syncs the changes. Option B keeps Postgres as the source of truth, "
        "with SQLite on the device as a cache. B is simpler to reason about, A needs no server.",
        "write both up, i'll decide later",
        "Done: both options are in docs/sync.md, with what each one costs to run.",
    ]),
    ("codex", "openai", "gpt-6.1", datetime(2026, 3, 14, 20, 41, tzinfo=UTC), [
        "pick a database for offline sync",
        "A hosted database gives you sync out of the box; SQLite on the phone means writing the merge yourself.",
        "no postgres. sqlite on the phone, sync the diff nightly. a server we have to run is the thing we're avoiding",
        "Understood: SQLite on the device, a nightly diff, no server to run. I'll start with the merge.",
    ]),
]


def _decision_sessions(projects: Projects) -> list[dict]:
    out = []
    for i, (src, provider, model, t, lines) in enumerate(DECISIONS):
        s = Session(f"demo-d{i:03d}", src, f"demo://{src}/d{i}", projects)
        s.row.update(cwd=str(HOME / "code" / "garden-app"), client=src, provider=provider)
        for k, text in enumerate(lines):
            if k % 2 == 0:
                s.tick(t.timestamp())
                s.add_message("user", "human", t.timestamp(), text)
            else:
                s.add_model(model, provider)
                s.add_message("assistant", "model", t.timestamp(), text, model=model)
            t += timedelta(seconds=40 + 30 * k)
        out.append(s.finish())
    return out


def _writing_sessions(rng: random.Random, projects: Projects, days: int, n: int = 32) -> list[dict]:
    """Sessions where the demo person has an AI draft something for them and corrects how it sounds."""
    out = []
    for i in range(n):
        day = DEMO_END - timedelta(days=rng.randrange(days))
        t = datetime(day.year, day.month, day.day, rng.choice([9, 10, 11, 14, 16, 19, 21]), rng.randrange(60), tzinfo=UTC)
        src, provider, model = rng.choice([("claude-code", "anthropic", "claude-sonnet-5-5"),
                                           ("codex", "openai", "gpt-6.1")])
        s = Session(f"demo-w{i:03d}", src, f"demo://{src}/w{i}", projects)
        s.row.update(cwd=str(HOME / "code" / rng.choice(PROJECTS[:4])), client=src, provider=provider)
        ask = rng.choice(DRAFTS).replace("{who}", rng.choice(WHO))
        edits = rng.choices([e for e, _ in EDITS], weights=[w for _, w in EDITS], k=rng.choice([1, 1, 2, 2, 3]))
        for text in [_fill(rng, ask), *dict.fromkeys(edits), rng.choice(DONE)]:
            s.tick(t.timestamp())
            s.add_message("user", "human", t.timestamp(), text)
            t += timedelta(seconds=rng.randint(15, 90))
            s.add_model(model, provider)
            s.add_message("assistant", "model", t.timestamp(), "Here's a draft.", model=model)
            s.add_usage(t.timestamp(), model=model, provider=provider, input=rng.randint(800, 3000),
                        output=rng.randint(200, 900), cache_read=rng.randint(5_000, 40_000))
            t += timedelta(seconds=rng.randint(30, 300))
        out.append(s.finish())
    return out


# Things the demo person wrote themselves, for `vibewrapped voice --demo` (in place of --samples).
SAMPLES = {
    "email-landlord.txt": """Hi Sam,

Just a quick note about the boiler. It's making that clicking noise again, mostly in the mornings.
Could someone have a look this week? I'm in most days after four (or I can leave a key with the neighbour).

Thanks for sorting it so fast last time.

Cheers,
Alex
""",
    "email-client.md": """Hi Priya,

Quick update on the checkout work. The new flow is live on staging and it's pretty fast now. I've organised
the remaining bits into three small tasks, so you can pick what matters most.

One thing I'd like your view on: should guests be able to save a basket? It's a small change, but it
affects the privacy page.

Happy to jump on a call if that's easier.

Cheers,
Alex
""",
    "post-garden-app.md": """# The garden app is out

I've been building this on and off for a year, mostly on train rides. It tells you when to water, based on
the weather where you are. That's it. No account, no ads.

It's free and the code is open. If something breaks, just tell me and I'll fix it. I realised early on that
the old behaviour (a reminder every morning) was just noise, so now it only speaks up when it matters.

Thanks to everyone who tested the early versions (you know who you are).
""",
    "note-supervisor.txt": """Hi Jo,

I've finished the second chapter draft. It's a bit long, so I'd prioritise the method section if you're
short on time. The analysis is pretty rough still, but the structure should make sense.

Can we meet on Thursday or Friday? Either works for me.

Cheers,
Alex
""",
    "readme-recipe-bot.md": """# recipe-bot

A small bot that turns a photo of your fridge into three dinner ideas. It runs on your own computer, so
nothing leaves your kitchen.

I made it because I kept buying the same five things. It's not clever, but it's honest about what it
doesn't know. My favourite part is that it just says so when it can't tell a leek from an onion.
""",
    "email-team.txt": """Hey all,

Short one from me. The release moved to Monday, because the payment provider changed their test cards and
two checks failed. Nothing's broken for users, and I've apologised to the two people who asked.

I'll post again once it's out. Shout if you spot anything odd before then!

Cheers,
Alex
""",
}


def demo_samples() -> list[tuple[str, str]]:
    return list(SAMPLES.items())


COMMITS = ["Add a search box to the recipe list", "Fix the login redirect on Safari", "Make the inventory grid scroll",
           "The settings screen remembers the last tab", "Move the API keys out of the config file",
           "Rename the garden beds to plots", "Add a test for the empty basket", "Fix the crash when a plot has no plants",
           "Keep the chapter numbers when exporting", "Use the system font in the editor",
           "Show the watering schedule on the home screen", "Remove the old onboarding",
           "Update the README with the new commands", "Fix the off-by-one in the level timer",
           "The bibliography sorts by author", "Add dark mode to the reader", "Simplify the auth middleware",
           "Cache the weather for an hour", "Fix the sprite flicker on level 3", "Write the methods chapter outline",
           "Split the router into small files", "Add a retry when the upload fails",
           "Translate the error messages", "Fix typos in the intro"]


def demo_commits(seed: int = 11, n: int = 180) -> list[dict]:
    """Made-up commits in the demo projects, in one consistent style."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        subject = rng.choice(COMMITS)
        body = "The old one hid the button on small screens." if rng.random() < 0.12 else ""
        day = DEMO_END - timedelta(days=int(rng.random() * 330))
        out.append({"project": rng.choice(PROJECTS[:5]), "date": day.isoformat(), "subject": subject, "body": body})
    return out

"""Generated sample history for `--demo`, screenshots and tests. No real data involved."""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .core import Projects, Session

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
PUSHBACKS = ["no, don't add a new dependency for that", "that's not what i asked, keep it simple",
             "why did you change the {thing} file?", "you forgot to run the tests", "undo that, it was fine",
             "stop asking and just do it", "still broken on mobile", "i said only the {thing} screen"]
WORDS = {"f": ["auth.ts", "router.py", "main.swift", "Inventory.cs", "db.go", "styles.css"],
         "thing": ["settings", "checkout", "onboarding", "search", "inventory", "profile", "map"],
         "thing2": ["preferences", "cart", "welcome", "finder", "bag"],
         "term": ["a webhook", "CORS", "a migration", "an ORM", "SSR", "a mutex", "git lfs"],
         "term2": ["polling", "a proxy", "a seed", "raw SQL", "CSR", "a channel", "a submodule"]}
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
    return results

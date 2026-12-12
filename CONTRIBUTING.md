# Contributing

vibewrapped is a personal project, so I don't take pull requests or feature work. It's MIT
licensed, though: fork it, copy it, change it and make it yours. Only collaborators can open
pull requests here.

Found a bug? [Open an issue](https://github.com/thomasisalwayslate/vibewrapped/issues/new?template=bug.yml).
Have an idea, or want to say how it went for you? [Tell me](https://github.com/thomasisalwayslate/vibewrapped/issues/new?template=idea.yml): I read everything, even though I build it alone.
Privacy problems go through [SECURITY.md](SECURITY.md).

## Adding a tool in your fork

An adapter is one file in `src/vibewrapped/sources/` that turns a tool's logs into `Session`
objects. Copy `ollama.py` (a SQLite source) or `jsonl.py` (a file source) and change:

```python
NAME = "mytool"          # stored in sessions.source
LABEL = "My Tool"

def locations(ctx) -> list[Path]: ...   # where its logs are, if they exist
def jobs(ctx) -> list: ...              # picklable units of work (one per file is typical)
def parse(job) -> list[dict]: ...       # [Session.finish(), ...]
```

Inside `parse`, create a `Session(id, NAME, path, ctx.projects())` and call:

- `s.add_message(role, author, ts, text, model=...)`: `author` is `human` only for what the person typed;
- `s.add_tool_call(tool=, command=, target=, timestamp=, status=, denial_kind=, exit_code=, duration_s=)`;
- `s.add_usage(ts, model=, provider=, input=, output=, cache_read=, cache_write=, reasoning=, cost=, key=)`;
- `s.add_limit(ts, "hit" | "sample" | "api_error", window=, used_percent=, message=)`;
- `s.add_interrupt(ts)` when the person stopped a turn; set `s.row["cwd"]` so projects are detected.

Then register it in `sources/__init__.py` and add a fixture test to `tests/test_sources.py` built
from a real log's *shape* (never put real conversations in a repo).

Rules: open sources read-only (`?mode=ro` for SQLite), never write next to them, and keep the
package free of dependencies.

## Checks

```bash
uv run python -m unittest discover tests
uvx ruff check src tests
uvx pyright src
```

# Contributing

Issues and pull requests are welcome. The most useful contributions are **new source adapters**
and **better heuristics** (pushback in other languages, sharper profile signals).

## Adding a tool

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
from a real log's *shape* (never paste real conversations into the repo).

Rules: open sources read-only (`?mode=ro` for SQLite), never write next to them, and keep the
package free of dependencies.

## Checks

```bash
uv run python -m unittest discover tests
uvx ruff check src tests
uvx pyright src
```

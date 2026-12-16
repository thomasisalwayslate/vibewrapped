# vibewrapped

A local recap of your year with AI coding tools. Keep the CLI, skill and website focused on slides, videos and cards.

- Install with `uv sync` (Python 3.12+, no runtime dependencies).
- Run `uv run vibewrapped --demo` or `uv run vibewrapped card --demo --style all`.
- Test with `uv run python -m unittest discover tests`, `uvx ruff check src tests` and `uvx pyright src`.
- Check the plugin with `claude plugin validate . --strict`. Keep skills/vibewrapped/SKILL.md aligned with the CLI.
- Sources live in src/vibewrapped/sources/. Counts feed cards.py and story.py.
- Use only fictional data in tests, screenshots and design files. Never commit logs or indexes.
- Read source logs only, SQLite with mode=ro. Never change archives, profiles or privacy decisions.
- No network calls from the CLI except the loopback video recorder. Keep private text and project names off shares.
- Site assets use `uv run scripts/screenshots.py`, `uv run scripts/brand.py`, then `uv run scripts/site.py`.
- Serve locally with `python3 -m http.server 4321 --bind 127.0.0.1 --directory site`.
- Deploy site/ to the vibewrapped Vercel project only with explicit approval and confirmed team and environment.
- Release versions must match src/vibewrapped/__init__.py, .claude-plugin/plugin.json and CHANGELOG.md.
- A vX.Y.Z tag triggers PyPI and a GitHub release. Never push, tag or publish without explicit approval.

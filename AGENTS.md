# vibewrapped

Local CLI and agent skill that indexes AI coding-tool logs into SQLite and reports on how you work.

- Install: `uv sync` (Python 3.12+, no runtime dependencies).
- Run: `uv run vibewrapped [limits|friction|projects|profile|voice|card|search …]`; add `--demo` for generated data.
- Test, lint, types: `uv run python -m unittest discover tests`, `uvx ruff check src tests`, `uvx pyright src`
- Screenshots: `uv run scripts/screenshots.py` (demo data only).
- Site: `site/index.html` is hand-written; `uv run scripts/site.py` builds its demo, videos and images
  (git-ignored), then deploy `site/` to Vercel project `vibewrapped` (team always late technologies),
  served at vibewrapped.alt8.app. README images load from it.
- Release (semver): bump `__version__` in `src/vibewrapped/__init__.py` and `version` in `.claude-plugin/plugin.json`,
  move `CHANGELOG.md`'s Unreleased notes under the new version (tests check all three), then push tag `vX.Y.Z`;
  `.github/workflows/publish.yml` publishes to PyPI.
- Plugin: `.claude-plugin/` (Claude Code) and `.agents/plugins/` (Codex) make this repo a marketplace;
  check with `claude plugin validate . --strict`.
- Code: adapters in `src/vibewrapped/sources/`, schema in `index.py`, analysis in `insights.py`,
  `profile.py` and `voice.py`, terminal output in `render.py`, cards in `cards.py`, story slides in `story.py`,
  CLI in `cli.py`, menu and help in `console.py`, checks in `doctor.py`, skill in `skills/vibewrapped/SKILL.md`.

Hard limits:
- Source logs are read-only. Never write, move or compress them; open SQLite sources with `mode=ro`.
- No runtime dependencies and no network calls.
- Never commit real conversation data or a built index. Fixtures and screenshots use synthetic data.
- Keep `skills/vibewrapped/SKILL.md` in step with the CLI's commands and flags.

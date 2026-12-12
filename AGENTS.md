# vibewrapped

Local CLI and agent skill that indexes AI coding-tool logs into SQLite and reports on how you work.

- Install: `uv sync` (Python 3.12+, no runtime dependencies).
- Run: `uv run vibewrapped [limits|friction|projects|profile|voice|card|search …]`; `--demo` (hidden) uses made-up data.
- Test, lint, types: `uv run python -m unittest discover tests`, `uvx ruff check src tests`, `uvx pyright src`
- Screenshots and logo: `uv run scripts/screenshots.py`, `uv run scripts/brand.py` (made-up data only).
- Site: `site/index.html` is hand-written; `uv run scripts/site.py` builds its videos, images and logo
  (git-ignored), then deploy `site/` to Vercel project `vibewrapped` (team always late technologies),
  served at vibewrapped.alt8.app. README images load from it.
- Release (semver): bump `__version__` in `src/vibewrapped/__init__.py` and `version` in `.claude-plugin/plugin.json`,
  move `CHANGELOG.md`'s Unreleased notes under the new version (tests check all three), then push tag `vX.Y.Z`;
  `.github/workflows/publish.yml` publishes to PyPI.
- Plugin: `.claude-plugin/` (Claude Code) and `.agents/plugins/` (Codex); check with `claude plugin validate . --strict`.
- Code: adapters in `src/vibewrapped/sources/`, schema in `index.py`, analysis in `insights.py`, `profile.py`,
  `voice.py` and `commits.py` (local `git log`), terminal output in `render.py`, logo and colours in `brand.py`,
  cards in `cards.py`, story slides in `story.py`, CLI in `cli.py`, app and help in `console.py`, checks in
  `doctor.py`, skill in `skills/vibewrapped/SKILL.md`.

Hard limits:
- Source logs are read-only. Never write, move or compress them; open SQLite sources with `mode=ro`.
- No runtime dependencies. No network calls, except `voice --github` (asks GitHub for the user's own commits through `gh`).
- Never commit real conversation data or a built index. Fixtures and screenshots use synthetic data.
- Keep `skills/vibewrapped/SKILL.md` in step with the CLI's commands and flags.

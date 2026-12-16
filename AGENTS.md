# vibewrapped

Local CLI and agent skill that indexes AI coding-tool logs into SQLite and reports on how you work.

- Install: `uv sync` (Python 3.12+, no runtime dependencies).
- Run: `uv run vibewrapped [wrapped|human|profile|friction|limits|projects|voice|card|search …]`; `--demo` uses made-up data.
- Test, lint, types: `uv run python -m unittest discover tests`, `uvx ruff check src tests`, `uvx pyright src`
- Scripts (made-up data only): `scripts/screenshots.py`, `scripts/brand.py`, `scripts/pushback.py` (detector score).
- Site: the pages in `site/` (front page, `human`, `docs`, `about`, `wrapped`) are hand-written; `uv run scripts/site.py` builds the
  videos, images, logo and `/wrapped/example` (git-ignored), then deploy `site/` to Vercel project `vibewrapped`
  (team always late technologies), served at vibewrapped.alt8.app. README images load from it.
- Release (semver): bump `__version__` in `src/vibewrapped/__init__.py` and `version` in `.claude-plugin/plugin.json`,
  move `CHANGELOG.md`'s Unreleased notes under the new version (tests check all three), then push tag `vX.Y.Z`;
  `.github/workflows/publish.yml` publishes to PyPI and makes the GitHub release from the CHANGELOG.
- Plugin: `.claude-plugin/` and `.agents/plugins/` (Codex); check with `claude plugin validate . --strict`.
- Code: adapters in `src/vibewrapped/sources/`, schema and build in `index.py`, kept conversations in `kept.py`, keep/forget/
  exclude in `history.py` and `keeping.py`, resume line in `resume.py`, analysis in `insights.py`, `profile.py`, `voice.py`,
  HUMAN.md in `human.py` and `human_ui.py`, output in `render.py`, cards in `cards.py`, slides in `story.py`, CLI in
  `cli.py`, app and help in `console.py` and `panes.py`, checks in `doctor.py`, skill in `skills/vibewrapped/SKILL.md`.

Hard limits:
- Source logs are read-only (never write or move them; SQLite with `mode=ro`). No runtime dependencies, no network calls.
- Never commit real conversation data or a built index. Fixtures and screenshots use synthetic data.
  Keep `skills/vibewrapped/SKILL.md` in step with the CLI's commands and flags.
- HUMAN.md, kept conversations and `history.json` belong to the user: add to HUMAN.md only lines they approved after a preview (never infer a permission); only `keep clear`, `forget` and `exclude` delete kept data, after showing what goes.

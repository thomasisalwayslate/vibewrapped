"""Release metadata: the plugin and marketplace files that let Claude Code and Codex install the skill
from this repository, and the changelog."""

import json
import unittest
from pathlib import Path

from vibewrapped import NAME, __version__

ROOT = Path(__file__).resolve().parents[1]


def _json(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


class PluginTest(unittest.TestCase):
    def test_versions_match_the_package(self):
        self.assertEqual(_json(".claude-plugin/plugin.json")["version"], __version__)

    def test_changelog_lists_this_version(self):
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn(f"\n## [{__version__}] - ", changelog)

    def test_names_match_everywhere(self):
        self.assertEqual(_json(".claude-plugin/plugin.json")["name"], NAME)
        for path in (".claude-plugin/marketplace.json", ".agents/plugins/marketplace.json"):
            market = _json(path)
            self.assertEqual(market["name"], NAME, path)
            self.assertEqual([p["name"] for p in market["plugins"]], [NAME], path)

    def test_marketplaces_point_at_the_repository_root(self):
        self.assertEqual(_json(".claude-plugin/marketplace.json")["plugins"][0]["source"], "./")
        self.assertEqual(_json(".agents/plugins/marketplace.json")["plugins"][0]["source"],
                         {"source": "local", "path": "./"})
        self.assertTrue((ROOT / "skills" / NAME / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()

"""Commit messages: read from git and turned into a rule."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from vibewrapped import commits
from vibewrapped.demo import demo_commits


class Commits(unittest.TestCase):
    def test_style_and_rule(self):
        c = commits.summarize(demo_commits())
        self.assertIsNotNone(c)
        assert c is not None
        self.assertEqual(c["count"], 180)
        self.assertFalse({"by_ai", "unmatched", "ai_share"} & set(c))  # who ran or wrote a commit is not claimed
        self.assertEqual(c["mood_key"], "imperative")
        self.assertEqual(c["period_share"], 0)
        r = commits.rule(c)
        self.assertIn("my voice", r["rule"])
        self.assertNotIn("AI ran", r["why"])
        self.assertIn("imperative", r["rule"])
        self.assertIn("no full stop", r["rule"])
        self.assertIn("no type prefix", r["rule"])
        self.assertIsNone(commits.summarize(demo_commits()[:3]))  # too few to say anything

    def test_moods_and_prefixes(self):
        self.assertEqual(commits._mood("Add"), "imperative")
        self.assertEqual(commits._mood("Fixed"), "past")
        self.assertEqual(commits._mood("Updates"), "present")
        self.assertEqual(commits._mood("The"), "describe")
        self.assertEqual(commits._first_word("feat(ui): add a menu"), "add")
        items = [{"project": "p", "subject": f"feat: add thing {i}", "body": ""} for i in range(12)]
        c = commits.summarize(items)
        assert c is not None
        self.assertEqual(c["prefixes"], ["feat"])
        self.assertIn("feat:", commits.rule(c)["rule"])

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_reads_only_your_commits(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "app"
            repo.mkdir()
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}

            def git(*args, who="me@example.com"):
                subprocess.run(["git", "-c", f"user.email={who}", "-c", "user.name=x", *args], cwd=repo, env=env,
                               check=True, capture_output=True)

            git("init", "-q")
            for i, (msg, who) in enumerate([("Add the menu", "me@example.com"), ("Fix a typo\n\nWhy it matters.", "me@example.com"),
                                            ("Bump deps", "bot@example.com")]):
                (repo / f"f{i}").write_text("x")
                git("add", ".")
                git("commit", "-q", "-m", msg, who=who)
            items = commits._log(repo, "app", None, ({"me@example.com"}, set()))
            self.assertEqual([c["subject"] for c in items], ["Fix a typo", "Add the menu"])
            self.assertEqual(items[0]["body"], "Why it matters.")
            self.assertEqual(commits._root(repo / "src" / "deep"), repo)

    def test_a_renamed_account_is_still_you(self):
        who = ({"123+newname@users.noreply.github.com"}, {"123"})
        self.assertTrue(commits._mine("123+OldName@users.noreply.github.com", who))
        self.assertFalse(commits._mine("124+oldname@users.noreply.github.com", who))
        self.assertFalse(commits._mine("someone@example.com", who))

    def test_ai_lines(self):
        self.assertTrue(commits.AI_LINE.search("Some body\n\nCo-Authored-By: Claude <noreply@anthropic.com>"))
        self.assertFalse(commits.AI_LINE.search("Co-authored-by: Sam <sam@example.com>"))


if __name__ == "__main__":
    unittest.main()

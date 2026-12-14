"""Commits: read from git, your own only, and counted per project."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from vibewrapped import commits


class Commits(unittest.TestCase):
    def test_voice_does_not_measure_commit_messages(self):
        for gone in ("summarize", "collect", "rule", "MOODS"):
            self.assertFalse(hasattr(commits, gone), gone)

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


if __name__ == "__main__":
    unittest.main()

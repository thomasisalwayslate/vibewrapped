"""Commit messages: read from git, matched to what an AI ran, and turned into a rule."""

import os
import shutil
import sqlite3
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
        self.assertEqual(c["by_ai"] + c["unmatched"], 180)  # never "written by you": only what an AI ran, and the rest
        self.assertEqual(c["mood_key"], "imperative")
        self.assertEqual(c["period_share"], 0)
        r = commits.rule(c)
        self.assertIn("my voice", r["rule"])
        self.assertIn("an AI ran at least", r["why"])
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
        items = [{"project": "p", "subject": f"feat: add thing {i}", "body": "", "ai": False} for i in range(12)]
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

    def test_an_ai_ran_it_by_time_or_text(self):
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.execute("CREATE TABLE sessions (id TEXT, project TEXT)")
        con.execute("CREATE TABLE tool_calls (session_id TEXT, timestamp TEXT, duration_s REAL, command TEXT)")
        con.executemany("INSERT INTO sessions VALUES (?, ?)",
                        [("s-app", "app"), ("s-other", "other"), ("s-home", None), ("s-old", "old-name")])
        cut = ("cd app && uv run python -m unittest && " + "git add src/file.py " * 20)[:296] + " …[t"
        self.assertGreaterEqual(len(cut), commits.CUT_AT)
        con.executemany("INSERT INTO tool_calls VALUES (?, ?, ?, ?)", [
            ("s-app", "2026-03-01T10:00:00Z", 20, cut),  # cut off before `git commit`: still counts, in its repository
            ("s-app", "2026-03-02T09:00:00Z", 1, 'git commit -m "Fix the login redirect on Safari"'),
            ("s-app", "2026-03-03T09:00:00Z", 600, "npm run dev"),  # not git
            ("s-other", "2026-03-05T09:00:00Z", 5, "git status"),  # another repository, and not a commit
            ("s-other", "2026-03-06T09:00:00Z", 5, 'git commit -m "Something of its own over there"'),  # another repository
            ("s-app", "2026-03-07T09:00:00Z", 5, "git status && git diff --stat"),  # this repository, but not a commit
            ("s-home", "2026-03-08T09:00:00Z", 5, "cd /work/app && git add -A && git commit -m wip"),  # names the folder
            ("s-old", "2026-03-10T09:00:00Z", 5, "git add -A && git commit -q -m tidy"),  # the folder was renamed since
            ("s-home", "2026-03-11T09:00:00Z", 5, "cd /work/other && git commit -q -m theirs")])  # names another one

        class Scope:
            def q(self, sql, *args):
                return con.execute(sql, args).fetchall()

        items = [commits._commit("a", "app", "2026-03-01T11:00:10+01:00", "The menu opens on the last report"),
                 commits._commit("b", "app", "2026-03-09T12:00:00Z", "Fix the login redirect on Safari"),  # rebased later
                 commits._commit("c", "app", "2026-03-03T09:05:00Z", "Typed while the dev server ran"),
                 commits._commit("d", "app", "2026-03-04T09:00:00Z", "Update\n\nCo-Authored-By: Claude <noreply@anthropic.com>"),
                 commits._commit("e", "app", "2026-03-05T09:00:02Z", "Typed by hand while an agent was busy elsewhere"),
                 commits._commit("f", "app", "2026-03-06T09:00:02Z", "Typed by hand during a commit elsewhere"),
                 commits._commit("g", "app", "2026-03-07T09:00:02Z", "Typed by hand while an agent looked at the diff"),
                 commits._commit("h", "app", "2026-03-08T09:00:03Z", "wip from a session started in another folder"),
                 commits._commit("i", "app", "2026-03-10T09:00:03Z", "tidy, from before the folder was renamed"),
                 commits._commit("j", "app", "2026-03-11T09:00:03Z", "Typed by hand during a commit named elsewhere")]
        repos = {"app": Path("/work/app"), "other": Path("/work/other")}
        commits._mark(items, Scope(), repos)  # type: ignore[arg-type]
        self.assertEqual([c["ai"] for c in items], [True, True, False, True, False, False, False, True, True, False])

    def test_ai_written(self):
        ran = commits._flat('cd ~/p ⏎ git add . ⏎ git commit -q -m "Fix the login redirect on Safari ⏎ ⏎ Because"')
        self.assertIn(commits._flat("Fix the login redirect on Safari"), ran)
        self.assertTrue(commits.AI_LINE.search("Some body\n\nCo-Authored-By: Claude <noreply@anthropic.com>"))
        self.assertFalse(commits.AI_LINE.search("Co-authored-by: Sam <sam@example.com>"))


if __name__ == "__main__":
    unittest.main()

"""Commit messages: read from git (and GitHub when asked), matched to what an AI ran, and turned into a rule."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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
        con.execute("CREATE TABLE tool_calls (timestamp TEXT, duration_s REAL, command TEXT)")
        con.executemany("INSERT INTO tool_calls VALUES (?, ?, ?)", [
            ("2026-03-01T10:00:00Z", 20, "cd app && git add -A && git commi"),  # cut before the message
            ("2026-03-02T09:00:00Z", 1, 'git commit -m "Fix the login redirect on Safari"'),
            ("2026-03-03T09:00:00Z", 600, "npm run dev")])  # not git: a commit made meanwhile is not matched

        class Scope:
            def q(self, sql, *args):
                return con.execute(sql, args).fetchall()

        items = [commits._commit("a", "p", "2026-03-01T11:00:10+01:00", "The menu opens on the last report"),
                 commits._commit("b", "p", "2026-03-09T12:00:00Z", "Fix the login redirect on Safari"),  # rebased later
                 commits._commit("c", "p", "2026-03-03T09:05:00Z", "Typed while the dev server ran"),
                 commits._commit("d", "p", "2026-03-04T09:00:00Z", "Update\n\nCo-Authored-By: Claude <noreply@anthropic.com>")]
        commits._mark(items, Scope())  # type: ignore[arg-type]
        self.assertEqual([c["ai"] for c in items], [True, True, False, True])

    def test_github_adds_what_is_not_here(self):
        pages = {"user": {"login": "me", "id": 123}, "search/commits": {"total_count": 3000, "items": [
            {"sha": "x1", "parents": [{}], "repository": {"name": "elsewhere"},
             "commit": {"message": "Add the map\n\nWhy.", "author": {"date": "2026-02-01T10:00:00Z"}}},
            {"sha": "x2", "parents": [{}, {}], "repository": {"name": "elsewhere"},
             "commit": {"message": "Merge branch", "author": {"date": "2026-02-02T10:00:00Z"}}}]}}
        asked = []

        def gh(args):
            asked.append(args)
            return json.dumps(pages[args[1] if args[1] in pages else args[3]])

        with mock.patch.object(commits, "_gh", gh), mock.patch.object(commits.shutil, "which", lambda _: "/usr/bin/gh"):
            hub = commits.github("2026-01-01T00:00:00")
        self.assertEqual((hub["login"], hub["id"], hub["total"]), ("me", "123", 3000))
        self.assertEqual([c["subject"] for c in hub["commits"]], ["Add the map"])  # the merge is left out
        self.assertIn("q=author:me author-date:>=2026-01-01", asked[1])
        with mock.patch.object(commits.shutil, "which", lambda _: None):
            self.assertIn("error", commits.github())

    def test_ai_written(self):
        ran = commits._flat('cd ~/p ⏎ git add . ⏎ git commit -q -m "Fix the login redirect on Safari ⏎ ⏎ Because"')
        self.assertIn(commits._flat("Fix the login redirect on Safari"), ran)
        self.assertTrue(commits.AI_LINE.search("Some body\n\nCo-Authored-By: Claude <noreply@anthropic.com>"))
        self.assertFalse(commits.AI_LINE.search("Co-authored-by: Sam <sam@example.com>"))


if __name__ == "__main__":
    unittest.main()

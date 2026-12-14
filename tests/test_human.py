"""HUMAN.md: a file that belongs to the person. Lines are only added, after a preview, and never inferred permissions."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped import cli, human, human_ui, profile
from vibewrapped.demo import demo_results
from vibewrapped.index import build

MINE = """# HUMAN.md

my intro, in my own odd   spacing

## Communication
* short answers please
   - and an indented one

## Something of my own

Free text, no bullets.
"""


class File(unittest.TestCase):
    def test_a_new_file_needs_nothing_from_this_program(self):
        text = human.add("", "Working style", "Do what I asked and no more.")
        self.assertTrue(text.startswith("# HUMAN.md\n"))
        self.assertIn("Nothing here grants permission", text)
        self.assertNotIn("vibewrapped", text.lower())  # no brand, no marker, no front matter
        self.assertNotIn("<!--", text)
        self.assertEqual(human.sections(text), {"Working style": ["Do what I asked and no more."]})

    def test_adding_keeps_every_line_you_wrote(self):
        new = human.add_all(MINE, [("Communication", "Explain the why."), ("Boundaries", "Never: push without asking."),
                                   ("Feedback", "Say when you disagree."), ("Tools I like", "uv")])
        kept = iter(new.splitlines())
        for line in MINE.splitlines():  # every original line, unchanged and in the same order
            self.assertTrue(any(line == x for x in kept), line)
        heads = [x[3:] for x in new.splitlines() if x.startswith("## ")]
        self.assertEqual(heads, ["Communication", "Something of my own", "Feedback", "Boundaries", "Tools I like"])
        self.assertEqual(human.sections(new)["Communication"][-1], "Explain the why.")
        self.assertEqual(human.added(MINE, new).count("- Explain the why."), 1)

    def test_no_line_twice(self):
        once = human.add(MINE, "Communication", "Short answers please.")
        self.assertEqual(once, MINE)  # the same line, whatever its bullet, capitals or full stop
        self.assertEqual(human.add(MINE, "Communication", "   "), MINE)

    def test_save_only_adds_and_only_what_was_previewed(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "human" / "HUMAN.md"
            new = human.add("", "Feedback", "Be direct.")
            human.save(path, "", new)
            self.assertEqual(path.read_text(), new)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            path.write_text(new + "- my own edit\n")  # edited in an editor after the preview
            with self.assertRaises(human.Changed):
                human.save(path, new, human.add(new, "Feedback", "Another."))
            self.assertIn("my own edit", path.read_text())
            now = path.read_text()
            with self.assertRaises(ValueError):
                human.save(path, now, now.replace("- Be direct.\n", ""))  # never removes a line

    def test_your_own_words_come_along_from_profile_md(self):
        old = profile.markdown({"enough_data": False})  # too short to carry anything
        self.assertEqual(human.migrate(old), [])
        own = "- What helps me focus: one task at a time\n- What derails me:\n- Never do this: guess\nplain line of mine"
        text = f"# How I work with AI\n\n## Adapt to me\n\n- A generated rule.\n\n{profile.OWN_WORDS_START}\n{own}\n{profile.OWN_WORDS_END}\n"
        lines = human.migrate(text)
        self.assertEqual(lines, [("In my own words", "What helps me focus: one task at a time"),
                                 ("In my own words", "Never do this: guess"), ("In my own words", "plain line of mine")])
        self.assertNotIn("A generated rule.", human.add_all("", lines))  # a rule an older version generated is not yours: it is not copied

    def test_connections_say_what_is_manual(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".claude").mkdir()
            path = home / ".config" / "human" / "HUMAN.md"
            with mock.patch("pathlib.Path.home", return_value=home):
                rows = {r["tool"]: r for r in human.connections(path, home)}
                self.assertEqual(rows["Claude Code"]["line"], "@~/.config/human/HUMAN.md")
                self.assertTrue(rows["Claude Code"]["automatic"])
                self.assertEqual([r["tool"] for r in rows.values() if r["automatic"]], ["Claude Code"])
                self.assertEqual(rows["Cursor"]["how"], "paste")
                claude = home / ".claude" / "CLAUDE.md"
                claude.write_text("# mine\n")
                old, new = human.connect(claude, rows["Claude Code"]["line"])
                self.assertEqual(new, "# mine\n\n@~/.config/human/HUMAN.md\n")
                claude.write_text(new)
                self.assertTrue({r["tool"]: r for r in human.connections(path, home)}["Claude Code"]["connected"])
                self.assertEqual(human.connect(claude, rows["Claude Code"]["line"]), (new, new))


class Command(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.human = root / "config" / "human" / "HUMAN.md"
        cls.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(root / "data"), "XDG_CONFIG_HOME": str(root / "config"),
                                               "NO_COLOR": "1"})
        cls.env.start()
        os.environ.pop("HUMAN_MD", None)
        cls.db = root / "demo.db"
        build(cls.db, results=demo_results(), quiet=True)

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.tmp.cleanup()

    def run_cli(self, *argv) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main([*argv, "--db", str(self.db), "--no-refresh", "--no-color", "--all"])
        return buf.getvalue()

    def test_nothing_is_written_for_you(self):
        """No command suggests a line, and the flags that used to accept one say what to do instead."""
        info = json.loads(self.run_cli("human", "--json"))
        self.assertEqual(set(info), {"schema_version", "path", "exists", "sections", "carried_from_profile"})
        for old in (["--accept", "scope.no-extras"], ["--dismiss", "status.first-line"], ["--interview"]):
            with self.assertRaises(SystemExit) as stop:
                self.run_cli("human", *old)
            self.assertIn("--add", str(stop.exception))  # the way that replaced it
            self.assertIn("untouched", str(stop.exception))
        prof = json.loads(self.run_cli("profile", "--json"))
        self.assertEqual(set(prof), {"schema_version", "signals", "changes"})
        self.assertEqual(prof["schema_version"], 2)
        self.assertNotIn("rule_candidates", json.loads(self.run_cli("friction", "--json")))
        shown = self.run_cli("profile") + self.run_cli("friction") + self.run_cli("limits")
        for advice in ("could adapt", "Suggested", "suggestion", "fits better", "bigger plan", "paying off"):
            self.assertNotIn(advice, shown)

    def test_the_whole_journey(self):
        old = Path(os.environ["XDG_DATA_HOME"]) / "vibewrapped" / "profile.md"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text(f"# How I work with AI\n\n{profile.OWN_WORDS_START}\n- What derails me: long preambles\n{profile.OWN_WORDS_END}\n")
        state = old.parent / "suggestions.json"  # what 0.4 remembered: no longer read, never removed
        state.write_text('{"schema": 1, "items": {"scope.no-extras": {"status": "accepted"}}}')
        self.assertEqual(self.run_cli("human", "--path").strip(), str(self.human))
        info = json.loads(self.run_cli("human", "--json"))
        self.assertEqual((info["schema_version"], info["exists"]), (2, False))
        self.assertEqual(info["carried_from_profile"], ["What derails me: long preambles"])
        said = self.run_cli("human")
        self.assertIn("No file yet", said)
        self.assertIn("vibewrapped human --add", said)

        shown = self.run_cli("human", "--add", "Do what I asked and no more.", "--section", "Working style", "--dry-run")
        self.assertIn("+ - Do what I asked and no more.", shown)
        self.assertIn("+ - What derails me: long preambles", shown)  # the migration is part of the preview
        self.assertFalse(self.human.exists())

        self.run_cli("human", "--add", "Do what I asked and no more.", "--section", "Working style")
        text = self.human.read_text()
        self.assertIn("## Working style\n\n- Do what I asked and no more.", text)
        self.assertIn("## In my own words\n\n- What derails me: long preambles", text)
        self.assertEqual(old.read_text().count("long preambles"), 1)  # the old profile is untouched
        self.assertIn("scope.no-extras", state.read_text())

        self.human.write_text(text.replace("- Do what I asked and no more.\n", "- my wording\n"))
        out = json.loads(self.run_cli("human", "--add", "Push only when I say so.", "--section", "boundaries", "--json"))
        self.assertTrue(out["saved"])
        after = self.human.read_text()
        self.assertIn("- my wording\n", after)  # an edit made by hand survives
        self.assertIn("## Boundaries\n\n- Push only when I say so.", after)
        self.assertIn("my wording", self.run_cli("human"))  # the file is shown as it is

        with self.assertRaises(SystemExit) as e:  # one place for instructions once HUMAN.md exists
            self.run_cli("profile", "--write")
        self.assertIn("HUMAN.md", str(e.exception))
        copy = Path(self.tmp.name) / "copy.md"
        self.run_cli("human", "--export", str(copy))
        self.assertEqual(copy.read_text(), after)
        with self.assertRaises(SystemExit):
            self.run_cli("human", "--export", str(copy))
        self.assertEqual(self.run_cli("human", "--show"), after)

    def test_a_draft_only_adds_what_you_typed(self):
        from vibewrapped.config import Config

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"HUMAN_MD": str(Path(tmp) / "H.md"),
                                                                             "XDG_DATA_HOME": tmp}):
            d = human_ui.Draft.open(Config(), False)
            self.assertEqual((d.old, d.ready()), ("", []))
            d.add("Boundaries", "  never   push without asking ")
            d.add("Communication", "short answers")
            d.undo()
            self.assertEqual(d.ready(), ["never push without asking"])
            self.assertFalse(d.path.exists())  # nothing is written before save
            d.save()
            self.assertEqual((d.saved, d.lines), (1, []))
            self.assertIn("## Boundaries\n\n- never push without asking", d.path.read_text())
            d.path.write_text(d.path.read_text() + "\nedited elsewhere\n")
            d.add("Context", "I work in Dutch and English")
            d.save()  # the file changed since it was read: nothing is saved, and it says so
            self.assertIn("changed", d.note)
            self.assertNotIn("Dutch", d.path.read_text())


if __name__ == "__main__":
    unittest.main()

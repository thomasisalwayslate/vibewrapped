"""HUMAN.md: a file that belongs to the person. Lines are only added, after a preview, and never inferred permissions."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped import cli, human, human_ui, insights, profile
from vibewrapped.demo import DEMO_END, demo_results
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
        old = profile.markdown({"enough_data": False}, [])  # too short to carry anything
        self.assertEqual(human.migrate(old), [])
        own = "- What helps me focus: one task at a time\n- What derails me:\n- Never do this: guess\nplain line of mine"
        text = f"# How I work with AI\n\n## Adapt to me\n\n- A generated rule.\n\n{profile.OWN_WORDS_START}\n{own}\n{profile.OWN_WORDS_END}\n"
        lines = human.migrate(text)
        self.assertEqual(lines, [("In my own words", "What helps me focus: one task at a time"),
                                 ("In my own words", "Never do this: guess"), ("In my own words", "plain line of mine")])
        self.assertNotIn("A generated rule.", human.add_all("", lines))  # generated rules are suggested again, not copied

    def test_pending_and_state(self):
        sugg = [{"id": "a", "section": "Communication", "rule": "Explain the why.", "why": "x"},
                {"id": "b", "section": "Working style", "rule": "Say the plan first.", "why": "x"},
                {"id": "c", "section": "Feedback", "rule": "Be direct.", "why": "x"},
                {"id": "d", "section": "Autonomy", "rule": "Decide things yourself.", "why": "x"}]
        state = human.mark({"schema": 1, "items": {}}, ["b"], "dismissed")
        text = human.add("", "Communication", "explain the why")
        self.assertEqual([s["id"] for s in human.pending(sugg, state, text)], ["c"])  # in the file, dismissed, not allowed
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "s.json"
            human.save_state(f, state)
            self.assertEqual(human.load_state(f)["items"]["b"]["status"], "dismissed")
            f.write_text("not json")
            self.assertEqual(human.load_state(f)["items"], {})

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

    def test_suggestions_never_widen_what_an_ai_may_do(self):
        con = insights.open_db(self.db)
        try:
            sig = profile.signals(insights.Scope(con, days=365, today=DEMO_END))
        finally:
            con.close()
        rules = profile.adaptations(sig)
        self.assertGreaterEqual(len(rules), 5)
        self.assertEqual(len({r["id"] for r in rules}), len(rules))
        for r in rules:
            self.assertIn(r["section"], human.SUGGESTED, r["id"])
            for phrase in ("decisions yourself", "don't re-ask", "without asking", "keep going", "go ahead"):
                self.assertNotIn(phrase, r["rule"].lower(), r["id"])
        asks = profile.questions(sig)
        self.assertTrue(asks and all(q["section"] == "Autonomy" and q["question"].endswith("?") for q in asks))

    def test_the_whole_journey(self):
        old = Path(os.environ["XDG_DATA_HOME"]) / "vibewrapped" / "profile.md"
        old.parent.mkdir(parents=True, exist_ok=True)
        old.write_text(f"# How I work with AI\n\n{profile.OWN_WORDS_START}\n- What derails me: long preambles\n{profile.OWN_WORDS_END}\n")
        self.assertEqual(self.run_cli("human", "--path").strip(), str(self.human))
        info = json.loads(self.run_cli("human", "--json"))
        self.assertEqual((info["schema_version"], info["exists"]), (1, False))
        self.assertEqual(info["carried_from_profile"], ["What derails me: long preambles"])
        ids = [p["id"] for p in info["pending"]]
        self.assertIn("scope.no-extras", ids)
        self.assertNotIn("replies.plain", ids)  # typing in lowercase says nothing about the replies someone wants
        self.assertTrue(next(p for p in info["pending"] if p["id"] == "scope.no-extras")["evidence"])
        self.assertEqual({p["period"] for p in info["pending"]}, {"all your history"})  # a count names its period; this runs with --all
        self.assertTrue(info["questions"])

        shown = self.run_cli("human", "--accept", "scope.no-extras", "--dry-run")
        self.assertIn("+ - Do what I asked and no more.", shown)
        self.assertIn("+ - What derails me: long preambles", shown)  # the migration is part of the preview
        self.assertFalse(self.human.exists())

        self.run_cli("human", "--accept", "scope.no-extras", "--dismiss", "status.first-line")
        text = self.human.read_text()
        self.assertIn("## Working style\n\n- Do what I asked and no more.", text)
        self.assertIn("## In my own words\n\n- What derails me: long preambles", text)
        self.assertNotIn("44 times", text)  # no statistics or evidence in the portable file
        self.assertEqual(old.read_text().count("long preambles"), 1)  # the old profile is untouched
        info = json.loads(self.run_cli("human", "--json"))
        self.assertEqual((info["accepted"], info["dismissed"]), (["scope.no-extras"], ["status.first-line"]))
        self.assertFalse({"scope.no-extras", "status.first-line"} & {p["id"] for p in info["pending"]})

        self.human.write_text(text.replace("- Do what I asked and no more. Propose extras instead of building them.\n", "- my wording\n"))
        out = json.loads(self.run_cli("human", "--add", "Push only when I say so.", "--section", "boundaries", "--json"))
        self.assertTrue(out["saved"])
        after = self.human.read_text()
        self.assertIn("- my wording\n", after)  # an edit made by hand survives, and the dropped rule does not come back
        self.assertIn("## Boundaries\n\n- Push only when I say so.", after)
        self.assertNotIn("scope.no-extras", [p["id"] for p in json.loads(self.run_cli("human", "--json"))["pending"]])

        with self.assertRaises(SystemExit) as e:  # one place for instructions once HUMAN.md exists
            self.run_cli("profile", "--write")
        self.assertIn("HUMAN.md", str(e.exception))
        with self.assertRaises(SystemExit):
            self.run_cli("human", "--accept", "no.such.id")
        copy = Path(self.tmp.name) / "copy.md"
        self.run_cli("human", "--export", str(copy))
        self.assertEqual(copy.read_text(), after)
        with self.assertRaises(SystemExit):
            self.run_cli("human", "--export", str(copy))
        self.assertEqual(self.run_cli("human", "--show"), after)

    def test_review_in_a_terminal(self):
        answers = iter(["a", "e", "in my words", "n", "s", "q"])
        pend = [{"id": str(i), "section": "Communication", "rule": f"Rule {i}.", "why": "why", "evidence": ["a quote"]}
                for i in range(6)]
        with mock.patch("builtins.input", lambda _="": next(answers)), contextlib.redirect_stdout(io.StringIO()) as out:
            items, accepted, dismissed = human_ui._review(__import__("vibewrapped").render.Style(False), pend, [], "")
        self.assertEqual(items, [("Communication", "Rule 0."), ("Communication", "in my words")])
        self.assertEqual((accepted, dismissed), ({"0": "Rule 0.", "1": "in my words"}, ["2"]))
        self.assertIn("“a quote”", out.getvalue())

    def test_an_interview_alone_makes_the_file(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"HUMAN_MD": str(Path(tmp) / "H.md")}):
            answers = iter(["short bullets", "", "", "", "ask before deleting anything", "guess", ""])
            with mock.patch("builtins.input", lambda _="": next(answers, "")), mock.patch.object(human_ui, "_tty", lambda: True), \
                    contextlib.redirect_stdout(io.StringIO()):
                cli.main(["human", "--interview", "--yes", "--no-color", "--db", str(Path(tmp) / "none.db"), "--no-refresh"])
            text = (Path(tmp) / "H.md").read_text()
            self.assertIn("## Communication\n\n- How I like information: short bullets", text)
            self.assertIn("## Autonomy\n\n- ask before deleting anything", text)
            self.assertIn("## Boundaries\n\n- Never: guess", text)


if __name__ == "__main__":
    unittest.main()

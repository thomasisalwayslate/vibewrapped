"""Reports, profile and CLI on the generated demo history."""

import contextlib
import io
import json
import os
import sqlite3
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from unittest import mock

from vibewrapped import SITE, cards, cli, console, doctor, insights, profile, render, story, voice
from vibewrapped.demo import DEMO_END, demo_results, demo_samples
from vibewrapped.index import build


class Reports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(cls.tmp.name) / "data"),
                                               "XDG_CONFIG_HOME": str(Path(cls.tmp.name) / "config"), "NO_COLOR": "1"})
        cls.env.start()
        cls.db = Path(cls.tmp.name) / "demo.db"
        build(cls.db, results=demo_results(), quiet=True)
        cls.con = insights.open_db(cls.db)
        cls.sc = insights.Scope(cls.con, days=365, today=DEMO_END)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.env.stop()
        cls.tmp.cleanup()

    def run_cli(self, *argv) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main([*argv, "--db", str(self.db), "--no-refresh", "--no-color"])
        return buf.getvalue()

    def test_overview(self):
        d = insights.overview(self.sc)
        self.assertGreater(d["sessions"], 100)
        self.assertGreater(d["hours"], 50)
        self.assertLessEqual(d["active_days"], 365)
        self.assertGreaterEqual(d["longest_streak"], d["current_streak"])
        self.assertAlmostEqual(sum(s["share"] for s in d["sources"]), 1.0, places=3)
        self.assertGreater(d["tokens"]["local"], 0)
        text = render.overview(render.Style(False), d)
        self.assertIn("hours at the keys", text)
        self.assertIn("Mon", text)

    def test_period_filter(self):
        short = insights.overview(insights.Scope(self.con, days=7, today=DEMO_END))
        self.assertLess(short["prompts"], insights.overview(self.sc)["prompts"])
        self.assertLessEqual(short["active_days"], 7)

    def test_limits_friction_projects(self):
        lim = insights.limits(self.sc)
        self.assertGreater(lim["hits_total"], 0)
        self.assertTrue(lim["notes"])
        self.assertTrue(any(w["window"] == "weekly" for w in lim["windows"]))
        fr = insights.friction(self.sc)
        self.assertGreater(fr["pushbacks"], 0)
        self.assertNotEqual(fr["themes"][0]["theme"], "other")
        rows = insights.projects(self.sc)
        self.assertEqual(rows[0]["hours"], max(r["hours"] for r in rows))

    def test_profile(self):
        sig = profile.signals(self.sc)
        self.assertTrue(sig["enough_data"])
        rules = profile.adaptations(sig)
        self.assertTrue(rules)
        self.assertTrue(all(r["rule"] and r["why"] for r in rules))
        md = profile.markdown(sig, rules)
        self.assertIn("## Adapt to me", md)
        self.assertIn(profile.OWN_WORDS_START, md)
        self.assertIn("will go out in my name, follow voice.md", md)

    def test_voice(self):
        v = voice.collect(self.sc, demo_samples(), "demo", examples=True)
        self.assertTrue(v["enough_data"])
        rules = {r["key"]: r for r in v["rules"]}
        for key in ("casual", "em-dash", "greeting", "signoff", "capitals", "never-words"):
            self.assertIn(key, rules)
        self.assertIn("I corrected this", rules["em-dash"]["why"])  # from the writing feedback in the demo sessions
        self.assertIn("I used 0 in", rules["em-dash"]["why"])  # and measured
        self.assertIn("delve", v["never"])
        self.assertTrue(v["examples"])
        md = voice.markdown(v)
        for part in ("## Do and don't", "## My habits, measured", "## Words I never use", "## Examples from my writing",
                     "chat register", voice.OWN_WORDS_TEMPLATE.splitlines()[0]):
            self.assertIn(part, md)
        for (msg,) in self.con.execute("SELECT text FROM messages WHERE author = 'human' AND length(text) > 30"):
            self.assertNotIn(msg[:30], md)  # never quotes a prompt

    def test_voice_from_prompts_alone(self):
        v = voice.collect(self.sc, examples=True)
        self.assertIsNone(v["written"])
        self.assertEqual(v["examples"], [])  # examples only ever come from samples
        md = voice.markdown(v)
        self.assertIn("Prompts alone describe my chat register", md)
        self.assertIn("--samples", md)

    def test_cli_voice(self):
        path = Path(self.tmp.name) / "voice.md"
        self.run_cli("voice", "--write", str(path), "--all")
        path.write_text(path.read_text().replace("- Never write:", "- Never write: synergy"))
        out = self.run_cli("voice", "--write", str(path), "--all")
        self.assertIn("synergy", path.read_text())
        self.assertIn("How an AI should write as you", out)
        with self.assertRaises(SystemExit):
            self.run_cli("voice", "--examples")
        with tempfile.TemporaryDirectory() as folder:
            for name, text in demo_samples():
                (Path(folder) / name).write_text(text)
            d = json.loads(self.run_cli("voice", "--samples", folder, "--examples", "--json", "--all"))
        self.assertEqual(d["sources"]["samples"], len(demo_samples()))
        self.assertTrue(d["examples"])

    def test_profile_keeps_own_words(self):
        path = Path(self.tmp.name) / "profile.md"
        self.run_cli("profile", "--write", str(path), "--all")
        text = path.read_text().replace("- What derails me:", "- What derails me: surprise refactors")
        path.write_text(text)
        self.run_cli("profile", "--write", str(path), "--all")
        self.assertIn("surprise refactors", path.read_text())

    def test_writing_never_loses_what_you_wrote(self):
        for view, what in (("profile", "profile"), ("voice", "voice file")):
            path = Path(self.tmp.name) / f"kept-{view}.md"
            self.run_cli(view, "--write", str(path), "--all")
            if os.name == "posix":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)  # only you can read it
            mine = path.read_text().replace("- What", "- surprise refactors. What", 1).replace("- Who", "- my team. Who", 1)
            path.write_text(mine)
            # a period with too little history must not replace the file with a stub
            with self.assertRaises(SystemExit) as stop:
                self.run_cli(view, "--write", str(path), "--project", "no-such-project")
            self.assertIn("left as it is", str(stop.exception))
            self.assertEqual(path.read_text(), mine)
            # and nothing is saved where there was no file
            empty = Path(self.tmp.name) / f"none-{view}.md"
            with self.assertRaises(SystemExit):
                self.run_cli(view, "--write", str(empty), "--project", "no-such-project")
            self.assertFalse(empty.exists())
            # a file of your own, without the section vibewrapped keeps, is never overwritten
            own = Path(self.tmp.name) / f"own-{view}.md"
            own.write_text("# My notes\n\nWritten by hand.\n")
            with self.assertRaises(SystemExit) as stop:
                self.run_cli(view, "--write", str(own), "--all")
            self.assertIn("left as it is", str(stop.exception))
            self.assertEqual(own.read_text(), "# My notes\n\nWritten by hand.\n")
            self.assertEqual(what in profile.refusal(own, False, what), True)

    def test_themes_count_pushback_only(self):
        fr = insights.friction(self.sc)
        rows = insights.corrections(self.sc)
        for t in fr["themes"]:
            said = sum(1 for r in rows if r["kind"] == "pushback" and (r["theme"] or "other") == t["theme"])
            self.assertEqual(t["count"], said)
            self.assertGreater(t["count"], 0)
        self.assertEqual(sum(t["count"] for t in insights.friction(self.sc)["themes"]) <= fr["pushbacks"], True)
        self.assertTrue(any(t["after_stopping"] for t in fr["themes"]))  # counted apart, not as pushback

    def test_cli_views(self):
        for view in ("stats", "limits", "friction", "projects", "profile", "voice", "card"):
            out = self.run_cli(view, "--all")
            self.assertIn("vibewrapped", out, view)
            self.assertNotIn("\x1b[", out, view)  # --no-color
        card = self.run_cli("card", "--all")
        for name in ("atlas-api", "garden-app"):
            self.assertNotIn(name, card)  # the card never shows project names

    def test_cli_json_and_search(self):
        d = json.loads(self.run_cli("stats", "--json", "--all"))
        self.assertIn("daily_hours", d)
        hits = json.loads(self.run_cli("search", "mutex", "--json"))
        self.assertTrue(hits)
        self.assertIn("[", hits[0]["hit"])
        shown = json.loads(self.run_cli("show", hits[0]["session_id"], str(hits[0]["seq"]), "--json"))
        self.assertTrue(shown["messages"])
        rows = json.loads(self.run_cli("sql", "SELECT count(*) AS n FROM sessions", "--json"))
        self.assertGreater(rows[0]["n"], 0)

    def test_sql_is_read_only(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.run_cli("sql", "DELETE FROM sessions")

    def _story(self, days):
        sc = insights.Scope(self.con, days=days, today=DEMO_END)
        sig = profile.signals(sc)
        return story.collect(insights.overview(sc), insights.limits(sc), insights.friction(sc), sig,
                             profile.adaptations(sig))

    def test_wrapped_periods(self):
        units = {1: "hour", 7: "day", 30: "day", 90: "week", 365: "month"}
        for days, unit in units.items():
            x = self._story(days)
            self.assertEqual(x["chart"]["unit"], unit, days)
            self.assertEqual(x["period"]["days"], days)
        self.assertEqual(self._story(365)["period"]["big"], "365 days")  # a rolling year is never called "2026"
        self.assertEqual(self._story(7)["period"]["big"], "This week")
        self.assertEqual(self._story(1)["period"]["big"], DEMO_END.strftime("%A"))

    def test_a_calendar_year(self):
        sc = insights.for_year(self.con, 2026, today=DEMO_END)
        self.assertEqual((sc.start, sc.end, sc.year, sc.bounded), (date(2026, 1, 1), DEMO_END, 2026, False))
        past = insights.for_year(self.con, 2025, today=DEMO_END)
        self.assertEqual((past.start, past.end, past.bounded), (date(2025, 1, 1), date(2025, 12, 31), True))
        sig = profile.signals(sc)
        x = story.collect(insights.overview(sc), insights.limits(sc), insights.friction(sc), sig, profile.adaptations(sig))
        self.assertEqual((x["period"]["big"], x["period"]["tag"], x["chart"]["unit"]), ("2026", "year", "month"))
        self.assertEqual(x["chart"]["bars"][0][0], "Jan")
        self.assertIn("vibewrapped wrapped --year 2026", story.slides(x)[0].svg())
        # the demo history starts in December 2025, so 2025 is covered from there and says so
        d = insights.overview(past)
        self.assertGreater(d["period"]["history_from"], "2025-01-01")
        self.assertEqual(story.covered_from(d["period"]), d["period"]["history_from"])
        self.assertIsNone(story.covered_from({"start": None, "history_from": "2025-12-12"}))

    def test_year_flag(self):
        self.assertEqual(cli._years(["wrapped", "--year", "2025", "--no-open"]), ["wrapped", "--year=2025", "--no-open"])
        self.assertEqual(cli._years(["--year", "search", "auth"]), ["--year=this", "search", "auth"])
        self.assertEqual(cli._years(["limits", "--year"]), ["limits", "--year=this"])
        self.assertIn("2026", self.run_cli("limits", "--year", "2026").splitlines()[1])
        self.assertIn("last 365 days", self.run_cli("limits", "--days", "365").splitlines()[1])

    def test_wrapped_of_nothing_makes_no_slides(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "none"
            with self.assertRaises(SystemExit) as stop:
                self.run_cli("wrapped", "--project", "no-such-project", "--no-open", "--out", str(out))
            self.assertIn("Nothing to wrap", str(stop.exception))
            self.assertFalse(out.exists())

    def test_wrapped_writes_slides_and_page(self):
        with tempfile.TemporaryDirectory() as out:
            self.run_cli("wrapped", "--all", "--no-open", "--out", out)
            svgs = sorted(Path(out).glob("slide-*.svg"))
            self.assertEqual(len(svgs), 7)
            for f in svgs:
                ET.fromstring(f.read_text())  # well-formed
            page = (Path(out) / "index.html").read_text()
            self.assertEqual(page.count("data:image/svg+xml;base64,"), 7)
            for part in ("Save video", "MediaRecorder", "id=\"play\"", "data-to=\"instagram\"", "#record",
                         'value="square"', 'value="wide"', "frameCarousel"):
                self.assertIn(part, page)
            # each slide marks how its parts enter the video, and the header stays put
            slide2 = svgs[1].read_text()
            self.assertIn('<g data-a="base">', slide2)
            self.assertIn('<g data-a="count">', slide2)
            self.assertIn('<g data-a="grow-y" data-each="1">', slide2)

    def test_the_gap_after_a_limit_is_never_called_waiting(self):
        # The time between a limit and the next prompt can hold a night's sleep: it is shown as when you were
        # back, never as time spent waiting, and never added up.
        lim = insights.limits(self.sc)
        self.assertNotIn("blocked_hours", lim)
        self.assertGreater(lim["median_minutes_until_next_prompt"], 0)
        x = self._story(365)
        shown = "\n".join([render.limits(render.Style(False), lim, {"label": "last 365 days"}), *lim["notes"],
                           self.run_cli("card", "--style", "all"), *(sl.svg() for sl in story.slides(x)),
                           story.share_text(x)]).lower()
        for claim in ("waited", "waiting", "stuck", "while you wait"):
            self.assertNotIn(claim, shown.replace("not time spent waiting", ""))
        self.assertIn("typically back after", shown)

    def test_the_prompting_slide_counts_and_does_not_interpret(self):
        slide = story.slides(self._story(365))[4].svg().lower()
        self.assertIn("of your prompts are five words", slide)  # the line wraps after "or"
        for reading in ("think out loud", "fill the gaps", "let the ai run", "redirect it", "real briefs"):
            self.assertNotIn(reading, slide)

    def test_wrapped_never_shows_projects_or_prompts(self):
        x = self._story(365)
        text = "\n".join(s.svg() for s in story.slides(x)) + story.share_text(x)
        for (project,) in self.con.execute("SELECT DISTINCT project FROM sessions WHERE project IS NOT NULL"):
            self.assertNotIn(project, text)
        for (msg,) in self.con.execute("SELECT text FROM messages WHERE author = 'human' AND length(text) > 25 "
                                       "LIMIT 200"):
            self.assertNotIn(msg[:25], text)

    def test_nothing_shared_mentions_pushback(self):
        """Pushback is matched on keywords and not validated yet: it stays in `friction`, off anything made to be
        shared. A card points to the site, and the signature move is a measured habit, not a word."""
        x = self._story(365)
        self.assertNotIn("pushback", json.dumps(x).lower())
        shared = ("\n".join(s.svg() for s in story.slides(x)) + story.share_text(x)
                  + self.run_cli("card", "--style", "all", "--year", "2026") + self.run_cli("card", "--json"))
        self.assertNotIn("pushback", shared.lower())
        self.assertNotIn("github.com", shared)
        self.assertIn(SITE, shared)
        sig = profile.signals(self.sc)
        move = cards.signature_move(sig)
        self.assertIsNotNone(move)
        self.assertRegex(move[1], r"\d")  # a number stands behind the name
        self.assertEqual(x["archetype"]["signature_move"], move[0])
        self.assertIsNone(cards.signature_move({"enough_data": False}))
        card = self.run_cli("card", "--style", "character", "--year", "2026")
        self.assertIn("how to work with me", card)
        widths = {len(line) for line in card.splitlines() if line.strip()}
        self.assertEqual(len(widths), 1, card)  # no row spills out of the box

    def test_a_made_up_story_says_so(self):
        x = self._story(365)
        with tempfile.TemporaryDirectory() as out:
            real = Path(story.write(x, Path(out) / "a")["page"]).read_text()
            made_up = Path(story.write(x, Path(out) / "b", demo=True)["page"]).read_text()
        self.assertIn("vibewrapped human", real)
        self.assertNotIn("Made-up data", real)
        self.assertIn("Made-up data", made_up)
        self.assertIn("A made-up", made_up)
        self.assertIn("uvx vibewrapped", made_up)
        self.assertNotIn("__", real + made_up)  # every placeholder was filled

    def test_wrapped_leads_to_human_md(self):
        with tempfile.TemporaryDirectory() as out:
            said = self.run_cli("wrapped", "--year", "2026", "--no-open", "--out", out)
        self.assertIn("signature move", said)
        self.assertIn("vibewrapped human", said)

    def test_next_steps_say_uvx_when_that_is_how_it_was_run(self):
        import vibewrapped

        text = "Run `vibewrapped human`, or vibewrapped doctor. Ask an agent to “turn my vibewrapped friction into rules”."
        try:
            with mock.patch.dict(os.environ, {"UV": "/bin/uv", "PATH": "/nowhere"}, clear=True):
                vibewrapped.command.cache_clear()
                self.assertEqual(vibewrapped.command(), "uvx vibewrapped")
                self.assertEqual(vibewrapped.typed(text), "Run `uvx vibewrapped human`, or uvx vibewrapped doctor. "
                                 "Ask an agent to “turn my vibewrapped friction into rules”.")
                self.assertIn("uvx vibewrapped --demo", console.help_text(render.Style(False)))
                self.assertIn("uv tool install vibewrapped", console.help_text(render.Style(False)))
            with mock.patch.dict(os.environ, {"PATH": "/nowhere"}, clear=True):  # installed: nothing changes
                vibewrapped.command.cache_clear()
                self.assertEqual(vibewrapped.typed(text), text)
                self.assertNotIn("uvx", console.help_text(render.Style(False)))
        finally:
            vibewrapped.command.cache_clear()
        # the example page is for someone who has installed nothing
        self.assertIn("uvx vibewrapped human", story.NEXT_DEMO)

    def test_a_label_sample_is_never_written_over_and_scores_for_the_whole_history(self):
        import importlib.util

        spec = importlib.util.spec_from_file_location("pushback", Path(__file__).parent.parent / "scripts" / "pushback.py")
        pb = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pb)
        folder = Path(self.tmp.name) / "labels"
        first = pb.sample(4, self.db, folder)
        lines = first.read_text(encoding="utf-8").splitlines()
        f_took, f_all, u_took, u_all = map(int, pb.COUNTS.search(lines[1]).groups())
        self.assertEqual((f_took, u_took), (4, 4))
        self.assertGreater(u_all, f_all)  # flagged prompts are the rare ones: the sample is not the history
        self.assertTrue(all(x.startswith("?\t") for x in lines[2:]))
        # label it the way the detector would, but for one flagged prompt that is not pushback and one missed
        rows = [(bool(pb.pushback_trigger(x[2:])), x[2:]) for x in lines[2:]]
        wrong = next(i for i, (y, _) in enumerate(rows) if y)
        missed = next(i for i, (y, _) in enumerate(rows) if not y)
        rows[wrong], rows[missed] = (False, rows[wrong][1]), (True, rows[missed][1])
        labelled = "\n".join(lines[:2] + [f"{int(y)}\t{t}" for y, t in rows]) + "\n"
        first.write_text(labelled, encoding="utf-8")

        second = pb.sample(4, self.db, folder)
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_text(encoding="utf-8"), labelled)  # the labels are still there
        again = {x[2:] for x in second.read_text(encoding="utf-8").splitlines()[2:]}
        self.assertFalse(again & {t for _, t in rows})  # and a later sample asks about other prompts

        w = pb.weighted(rows, f_all, u_all)
        self.assertEqual(w["precision"], 3 / 4)
        found = f_all * 3 / 4
        self.assertAlmostEqual(w["recall"], found / (found + u_all / 4))
        self.assertLess(w["recall"], 3 / 4)  # counting the sample as it is would say 3 of 4 found
        low, high = w["recall_range"]
        self.assertTrue(low <= w["recall"] <= high)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertTrue(pb.report_sample(first))
            self.assertFalse(pb.report_sample(Path(__file__).parent / "pushback.tsv"))
        self.assertIn("recall", buf.getvalue())

    def test_flags_before_or_after_command(self):
        p = cli._parser()
        for argv in (["--demo", "--days", "7", "limits"], ["limits", "--demo", "--days", "7"]):
            args = p.parse_args(argv)
            self.assertEqual((args.cmd, args.demo, args.days), ("limits", True, 7))
        self.assertFalse(p.parse_args(["limits"]).demo)
        self.assertEqual(p.parse_args(["--week", "limits"]).period, "week")
        self.assertEqual(p.parse_args(["wrapped", "--today"]).period, "today")
        self.assertIsNone(p.parse_args(["wrapped"]).video)
        self.assertEqual(p.parse_args(["wrapped", "--video"]).video, "story")
        self.assertEqual(p.parse_args(["wrapped", "--video", "wide", "--week"]).video, "wide")

    def test_skill_install(self):
        home = Path(self.tmp.name) / "skillhome"
        (home / ".claude").mkdir(parents=True)
        (home / ".codex").mkdir()
        with mock.patch("pathlib.Path.home", return_value=home):
            out = self.run_cli("skill", "install")
            again = self.run_cli("skill", "install")
        self.assertTrue((home / ".claude" / "skills" / "vibewrapped" / "SKILL.md").exists())
        self.assertTrue((home / ".codex" / "skills" / "vibewrapped" / "SKILL.md").exists())
        self.assertIn("installed", out)
        self.assertIn("unchanged", again)

    def test_profile_changes(self):
        moved = profile.changes(self.sc)
        self.assertTrue(moved["enough_data"])
        self.assertTrue(moved["items"])
        self.assertLessEqual(len(moved["items"]), 5)
        for item in moved["items"]:
            self.assertIn(item["direction"], ("up", "down"))
            self.assertNotEqual(item["before"], item["now"])
        sizes = [i["size"] for i in moved["items"]]
        self.assertEqual(sizes, sorted(sizes, reverse=True))
        text = render.profile(render.Style(False), profile.signals(self.sc), [], moved)
        self.assertIn("Since last month", text)
        d = json.loads(self.run_cli("profile", "--json", "--all"))
        self.assertIn("changes", d)

    def test_doctor(self):
        home = Path(self.tmp.name) / "doctorhome"
        (home / ".claude" / "projects" / "-Users-me-projects-orbit").mkdir(parents=True)
        with mock.patch("pathlib.Path.home", return_value=home):
            d = json.loads(self.run_cli("doctor", "--json"))
            text = self.run_cli("doctor")
        self.assertEqual(len(d["sources"]), 8)
        claude = next(s for s in d["sources"] if s["source"] == "claude-code")
        self.assertTrue(claude["found"])
        self.assertTrue(d["index"]["exists"])
        self.assertTrue(all(s["looks_in"] for s in d["sources"]))
        # Claude Code was found, but this index holds only demo sessions under other names: doctor says so.
        self.assertTrue(any("Claude Code was found" in i for i in d["issues"]) or claude["sessions"] > 0)
        self.assertIn("Your AI tools", text)
        self.assertIn("not found", text)
        self.assertEqual(doctor.squeeze("~/a/very/long/path/to/state.vscdb", 24)[-11:], "state.vscdb")
        self.assertEqual(doctor.squeeze("~/short", 24), "~/short")

    def test_help_lists_every_command(self):
        text = self.run_cli("help")
        sub = next(a for a in cli._parser()._actions if isinstance(a, cli.argparse._SubParsersAction))
        for name in sub.choices:
            self.assertIn(f"vibewrapped {name}", text, name)
        with self.assertRaises(SystemExit) as e, contextlib.redirect_stdout(io.StringIO()) as buf:
            cli.main(["help", "limits"])
        self.assertEqual(e.exception.code, 0)
        self.assertIn("usage: vibewrapped limits", buf.getvalue())

    def test_menu_keys_and_commands(self):
        self.assertEqual([g for g, _ in console.GROUPS], ["Your profile", "Your activity", "Wrapped"])
        self.assertEqual([m[0] for m in console.MENU[:2]], ["How I work", "HUMAN.md"])  # what the app opens on
        self.assertEqual(console.MENU[-2][0], "Your Wrapped")  # a feature, after the rest
        s, action = console.step(console.State(), "up")
        self.assertEqual((s.sel, action), (len(console.MENU) - 1, None))  # wraps around
        s, _ = console.step(console.State(sel=len(console.MENU) - 1), "down")
        s, _ = console.step(s, "right")
        s, _ = console.step(s, "right")
        self.assertEqual(console.argv_for(s, ["--demo"]), ["profile", "--week", "--demo"])
        s, action = console.step(console.State(period=2), "2")  # number keys run that item
        self.assertEqual((console.MENU[s.sel][0], action), ("HUMAN.md", "run"))
        self.assertEqual(console.argv_for(s, []), ["human"])  # not a report: no period
        wrapped = next(i for i, m in enumerate(console.MENU) if m[0] == "Your Wrapped")
        self.assertEqual(console.argv_for(console.State(sel=wrapped, period=4), []), ["wrapped", "--year"])
        search = next(i for i, m in enumerate(console.MENU) if m[0] == "Search")
        self.assertEqual(console.argv_for(console.State(sel=search), [], "auth bug"), ["search", "auth", "bug"])
        self.assertEqual(console.step(console.State(), "q")[1], "quit")
        self.assertEqual((console.step(console.State(), "?")[1], console.step(console.State(), "d")[1]), ("help", "doctor"))
        self.assertFalse({"Quit", "Help", "Doctor", "Save my profile"} & {m[0] for m in console.MENU})
        for i in range(len(console.MENU)):
            cli._parser().parse_args(cli._years(console.argv_for(console.State(sel=i, period=4), [], "x")))  # real commands
        for _, cmd in console.KEYS.values():
            cli._parser().parse_args(cmd)

    def test_first_run_welcome(self):
        st = render.Style(False)
        found = ["Claude Code", "Codex"]
        text = console.welcome(st, 0, found, 2026, 100)
        for want in ("Welcome to vibewrapped.", "● Claude Code", "● Codex", "only read: never changed, never sent",
                     "❯ Discover how I work, from my AI history", "Answer a few questions about how I like to work",
                     "Explore with made-up data first", "See my 2026 Wrapped"):
            self.assertIn(want, text)
        self.assertEqual([w for _, w in console.welcome_choices(found, 2026)], ["profile", "interview", "demo", "wrapped"])
        none = console.welcome(st, 0, [], 2026, 100)
        self.assertIn("No AI tool history found", none)
        # nothing of yours to read: the questions still work, and come first
        self.assertEqual([w for _, w in console.welcome_choices([], 2026)], ["interview", "demo", "doctor"])
        self.assertIn("❯ Answer a few questions", none)
        for cols in (100, 60, 40):
            self.assertTrue(all(render.vlen(x) <= cols for x in console.welcome(st, 1, found, 2026, cols).split("\n")))

    def test_menu_screen_fits(self):
        st = render.Style(False)
        rows = console.banner(st)
        self.assertEqual(len({len(r) for r in rows}), 1)
        for cols in (100, 60, 40):
            screen = console.screen(st, console.State(), "info", cols)
            self.assertTrue(all(render.vlen(line) <= cols for line in screen.split("\n")), cols)
        self.assertLessEqual(len(console.screen(st, console.State(), "info", 80, 24).split("\n")), 24)  # fits 80×24
        for group in ("YOUR PROFILE", "YOUR ACTIVITY", "WRAPPED"):
            self.assertIn(group, console.screen(st, console.State(), "info", 80, 24))
        self.assertIn("▄", console.screen(st, console.State(), "info", 100))
        self.assertNotIn("▄", console.screen(st, console.State(), "info", 40))  # plain name when narrow
        self.assertFalse(cli._wants_menu(cli._parser().parse_args([])))  # tests don't run in a terminal

    def test_one_colour(self):
        """The terminal is black, white and grey with one orange; only Wrapped's cards have colours of their own."""
        import re

        with mock.patch.dict(os.environ, {"COLORTERM": ""}):
            st = render.Style(True)
        self.assertEqual(st.accent("x"), "\x1b[38;5;202mx\x1b[0m")  # the nearest of 256 colours
        self.assertEqual(st.fg(None, "x"), "x")  # the terminal's own text colour
        with mock.patch.dict(os.environ, {"COLORTERM": "truecolor"}):
            true = render.Style(True)
        self.assertEqual(true.accent("x"), "\x1b[38;2;255;92;56mx\x1b[0m")  # #FF5C38 itself
        self.assertEqual(true.chip("x"), "\x1b[48;2;255;92;56;38;5;16mx\x1b[0m")  # black text on it
        plain = render.Style(False)
        self.assertEqual((plain.accent("x"), plain.chip("x"), plain.mark("["), plain.fg(render.BAR, "x")), ("x", "x", "[", "x"))

        ramp, empty = st.ramp, st.empty
        allowed = {"0", "1", f"38;5;{render.MUTED}", f"38;5;{empty}", "38;5;202", "48;5;202;38;5;16", "1;38;5;202",
                   *(f"38;5;{c}" for c in ramp if c is not None)}
        lim, fr = insights.limits(self.sc), insights.friction(self.sc)
        shown = [render.overview(st, insights.overview(self.sc)), render.limits(st, lim, {"days": 365}),
                 render.friction(st, fr, {"days": 365}), render.profile(st, profile.signals(self.sc), []),
                 render.search(st, insights.search(self.con, "tests", limit=5), "tests"),
                 console.screen(st, console.State(), "info", 100), console.welcome(st, 0, ["Codex"], 2026, 100),
                 console.page(st, "Overview", "sub", ["x"] * 50, 0, 100, 30, ("m", "HUMAN.md"))[0]]
        for text in shown:
            self.assertLessEqual(set(re.findall(r"\x1b\[([0-9;]*)m", text)), allowed)
        menu = console.screen(st, console.State(sel=2), "info", 100)
        self.assertEqual(menu.count("\x1b[48;5;202;38;5;16m"), 1)  # the row you are on, and nothing else
        self.assertIn("\x1b[48;5;202;38;5;16m Friction \x1b[0m", menu)
        self.assertNotIn("❯", menu)
        self.assertIn("❯ Friction", console.screen(plain, console.State(sel=2), "info", 100))  # no colour: an arrow
        dark, light = render.greys("15;0")[0][:3], render.greys("0;15")[0][:3]
        self.assertEqual((dark, light), (sorted(dark), sorted(light, reverse=True)))  # a light background: more is darker
        self.assertIsNone(render.greys("0;15")[0][3])
        card = cards.render("character", st, insights.overview(self.sc), lim, fr, profile.signals(self.sc))
        self.assertIn("\x1b[38;5;183m", card)  # Wrapped keeps its colours
        self.assertNotIn("38;5;202", card)

    def test_page_keys(self):
        st = render.Style(False)
        text, top = console.page(st, "Search", "tests", ["line"] * 80, 500, 100, 30, ("/", "search again"))
        self.assertEqual(top, 80 - (30 - 5))  # kept in range
        self.assertIn("vibewrapped  ›  Search", text)
        self.assertIn("↑↓ scroll · space next page · / search again · ← back · q quit", text)
        self.assertEqual(len(text.split("\n")), 30)
        short, _ = console.page(st, "Doctor", "", ["line"], 0, 100, 30)
        self.assertIn("← back · q quit", short)
        self.assertNotIn("scroll", short)
        self.assertEqual(console.scroll(3, "resize", 20), 3)  # a resize only redraws
        self.assertEqual(console.step(console.State(sel=1), "resize"), (console.State(sel=1), None))

    def test_brand_marks(self):
        from vibewrapped import brand

        for svg in (brand.svg(), brand.icon(64)):
            root = ET.fromstring(svg)
            self.assertGreater(len(root.findall(".//{http://www.w3.org/2000/svg}rect")), 5)
        self.assertEqual(brand.cells("vibewrapped"), len(console.banner(render.Style(False))[0]))

    def test_report_pages(self):
        st = render.Style(False)
        body = [f"line {i}" for i in range(60)]
        text, top = console.page(st, "Profile", "this month", body, 50, 80, 24)
        lines = text.split("\n")
        self.assertEqual(len(lines), 24)
        self.assertEqual(top, 60 - (24 - 5))  # can't scroll past the end
        self.assertIn("Profile", lines[1])
        self.assertIn("this month", lines[1])
        self.assertIn("of 60", lines[-1])
        self.assertIn("q quit", lines[-1])
        short, _ = console.page(st, "Doctor", "", ["one"], 0, 80, 24)
        self.assertNotIn("scroll", short)  # nothing to scroll: only back and quit
        self.assertEqual(console.scroll(3, "down", 10), 4)
        self.assertEqual(console.scroll(3, " ", 10), 12)
        self.assertEqual(console.scroll(3, "home", 10), 0)
        self.assertEqual(console.scroll(3, "left", 10), "back")
        self.assertEqual(console.scroll(3, "q", 10), "quit")
        # A report shown as a page leaves out its own header and the "next" hint: the page has both.
        lines, frame = console.capture(["profile", "--db", str(self.db), "--no-refresh"], False)
        self.assertEqual(frame["title"], "profile")
        self.assertFalse(any("vibewrapped profile" in ln for ln in lines))
        self.assertIn("How you write", "\n".join(lines))
        self.assertIsNone(render.FRAME)
        with mock.patch.object(cli.sys.stdout, "isatty", return_value=True, create=True):
            self.assertIn("vibewrapped profile --write", render.hint(render.Style(False), "vibewrapped profile --write")[-1])
        self.assertEqual(render.hint(render.Style(False), "x"), [])  # not a terminal: no hint


if __name__ == "__main__":
    unittest.main()

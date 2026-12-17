"""Wrapped slides, cards and CLI on the generated demo history."""

import contextlib
import html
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

from vibewrapped import SITE, cards, cli, insights, profile, story
from vibewrapped.config import Config
from vibewrapped.demo import DEMO_END, demo_results
from vibewrapped.index import populate


class Reports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.env = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(cls.tmp.name) / "data"),
                                               "XDG_CONFIG_HOME": str(Path(cls.tmp.name) / "config"), "NO_COLOR": "1"})
        cls.env.start()
        cls.fixtures = demo_results()
        cls.con = sqlite3.connect(":memory:")
        cls.con.row_factory = sqlite3.Row
        populate(cls.con, Config(), results=cls.fixtures)
        cls.sc = insights.Scope(cls.con, days=365, today=DEMO_END)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.env.stop()
        cls.tmp.cleanup()

    def run_cli(self, *argv) -> str:
        buf = io.StringIO()
        def existing_data(con, *args, **kwargs):
            self.con.backup(con)

        with contextlib.redirect_stdout(buf), mock.patch.object(cli, "demo_results", return_value=self.fixtures), \
                mock.patch.object(cli, "populate", side_effect=existing_data):
            cli.main([*argv, "--demo", "--no-color"])
        return buf.getvalue()

    def test_default_is_wrapped_and_demo_is_isolated(self):
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(cli.Config, "load", side_effect=AssertionError), mock.patch.object(cli.webbrowser, "open") as op:
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.main(["--demo", "--no-open", "--out", out, "--json"])
            result = json.loads(buf.getvalue())
            self.assertTrue(Path(result["page"]).is_file())
            self.assertEqual(len(result["slides"]), 10)
            op.assert_not_called()

    def test_command_surface(self):
        self.assertIn("wrapped", self.run_cli("help"))
        for old in ("search", "human", "keep", "voice", "show", "forget", "sql"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
                cli.main([old])
            self.assertEqual(stop.exception.code, 2)

    def test_privacy_choices_still_apply(self):
        from vibewrapped.history import History

        h = History(excluded=["private"], salt="00" * 16)
        h.forgotten[h.fingerprint("codex", "hidden")] = "earlier"
        self.assertTrue(h.leaves_out("codex", "hidden", None, "public"))
        self.assertTrue(h.leaves_out("codex", "child", "hidden", "public"))
        self.assertTrue(h.leaves_out("other", "x", None, "private"))
        self.assertFalse(h.leaves_out("other", "x", None, "public"))

    def test_one_prompt_with_legacy_privacy_settings(self):
        from vibewrapped.history import History

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"XDG_DATA_HOME": tmp, "HOME": tmp}):
            root = Path(tmp) / "vibewrapped"
            (root / "imports").mkdir(parents=True)
            (root / "kept").mkdir()
            (root / "kept" / "sample.json.gz").write_bytes(b"untouched")
            (root / "vibewrapped.db").write_bytes(b"existing index")
            h = History(salt="ab" * 16)
            (root / "history.json").write_text(json.dumps({
                "format": 1, "keep": True, "salt": h.salt, "excluded": ["private"],
                "forgotten": {h.fingerprint("codex", "test:hidden"): "yesterday"},
            }), encoding="utf-8")
            (root / "imports" / "test.jsonl").write_text("\n".join(
                json.dumps({"session": sid, "project": project, "source": "codex", "role": "user",
                            "text": "do not show this", "timestamp": "2026-02-02T09:30:00Z"})
                for sid, project in [("hidden", "example"), ("skip", "private"), ("ok", "example")]), encoding="utf-8")

            def snapshot():
                return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

            before = snapshot()
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                cli.main(["wrapped", "--all", "--no-open", "--out", str(Path(tmp) / "slides"), "--json"])
            story_data = json.loads(buf.getvalue())["story"]
            self.assertEqual(story_data["sessions"], 1)
            self.assertNotIn("do not show this", buf.getvalue())
            self.assertNotIn("Your tools", [slide.title for slide in story.slides(story_data)])
            self.assertEqual(before, snapshot())

    def _story(self, days):
        sc = insights.Scope(self.con, days=days, today=DEMO_END)
        sig = {**profile.signals(sc), "moments": insights.moments(sc)}
        return story.collect(insights.overview(sc), insights.limits(sc), insights.friction(sc), sig, insights.ai_side(sc))

    def test_moments_are_counted_not_read(self):
        m = insights.moments(insights.Scope(self.con, days=365, today=DEMO_END))
        run = m["short_prompt_run"]  # the made-up year has one: "continue", then 312 tool calls
        self.assertEqual((run["words"], run["tool_calls"], run["biggest"]), (1, 312, True))
        self.assertGreater(run["minutes"], 60)
        self.assertNotIn("text", run)  # never the words themselves
        self.assertGreater(m["round_trip_days"], 0)
        self.assertTrue(0 < m["parallel_share"] < 1)
        months = m["words_by_month"]
        self.assertGreater(months[-1]["median"], months[0]["median"] * 1.5)  # the made-up prompts grow longer

    def test_the_story_tells_only_what_happened(self):
        x = self._story(365)
        titles = [s.title for s in story.slides(x)]
        self.assertEqual(titles, ["Your last 365 days in AI", "Hours with AI", "Your tools", "Your languages",
                                  "The AI's side", "Usage limits", "How you prompt", "One small prompt",
                                  "Your archetype", "Share card"])
        self.assertEqual(len(x["ring"]), 365)
        self.assertTrue(x["moments"]["words_trend"])
        quiet = {**x, "limits": {**x["limits"], "hits": 0}, "moments": {**x["moments"], "short_prompt_run": None}}
        self.assertNotIn("Usage limits", [s.title for s in story.slides(quiet)])  # no slide of zeros
        self.assertNotIn("One small prompt", [s.title for s in story.slides(quiet)])
        self.assertEqual(self._story(30)["ring"], [])  # a month is too short for a ring of days
        share = story.slides(x)[-1].svg()
        self.assertIn(html.escape(x["archetype"]["mark"]), share)
        self.assertIn(x["archetype"]["title"], share)

    def test_archetype_marks_are_plain_ascii(self):
        for title, mark in cards.MARKS.items():
            self.assertTrue(mark.isascii() and 1 <= len(mark) <= 3, title)
        self.assertEqual(cards.persona({"active_days": 0}, {"enough_data": False})["title"], "The Newcomer")
        x = self._story(365)
        self.assertIn(x["archetype"]["title"], cards.MARKS)
        self.assertEqual(x["archetype"]["mark"], cards.MARKS[x["archetype"]["title"]])
        self.assertRegex(x["archetype"]["line"], r"\d")  # a number stands behind it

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
        x = story.collect(insights.overview(sc), insights.limits(sc), insights.friction(sc), sig, insights.ai_side(sc))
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
        self.assertEqual(cli._years(["--year", "card"]), ["--year=this", "card"])
        self.assertIn("2026", self.run_cli("card", "--year", "2026"))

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
            self.assertEqual(len(svgs), 10)  # the made-up year has every slide, its one-word moment included
            for f in svgs:
                ET.fromstring(f.read_text(encoding="utf-8"))  # well-formed
            page = (Path(out) / "index.html").read_text(encoding="utf-8")
            self.assertEqual(page.count("data:image/svg+xml;base64,"), 11)  # the slides and the video's end frame
            end = story.end_slide().svg()
            ET.fromstring(end)
            for part in (story.SITE, "@thomasisalwayslate", "uvx vibewrapped wrapped"):
                self.assertIn(part, end)
            for part in ("Save video", "MediaRecorder", "id=\"play\"", "data-to=\"instagram\"", "#record", "VideoEncoder", "avcC",
                         'value="square"', 'value="wide"', "frameCarousel"):
                self.assertIn(part, page)
            # each slide marks how its parts enter the video, and the header stays put
            slide2 = svgs[1].read_text(encoding="utf-8")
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
        shown = "\n".join([*lim["notes"],
                           self.run_cli("card", "--style", "all"), *(sl.svg() for sl in story.slides(x)),
                           story.share_text(x)]).lower()
        for claim in ("waited", "waiting", "stuck", "while you wait"):
            self.assertNotIn(claim, shown.replace("not time spent waiting", ""))
        self.assertIn("typically back after", shown)

    def test_the_ai_side_counts_each_reply_and_call_once(self):
        ai = insights.ai_side(insights.Scope(self.con, days=365, today=DEMO_END))
        self.assertEqual([lang["language"] for lang in ai["languages"]][:1], ["Python"])
        self.assertAlmostEqual(sum(lang["share"] for lang in ai["languages"]), 1)
        self.assertGreater(ai["you_were_right"], 0)  # the made-up AI agrees when pushed back
        self.assertLess(ai["failed"], ai["tool_calls"])
        self.assertTrue(ai["commands"])
        slide = next(sl for sl in story.slides(self._story(365)) if sl.title == "The AI's side").svg()
        for project in ("atlas-api", "garden-app", "pixel-quest"):  # counts and models only, never a project
            self.assertNotIn(project, slide)

    def test_the_prompting_slide_counts_and_does_not_interpret(self):
        slide = next(sl for sl in story.slides(self._story(365)) if sl.title == "How you prompt").svg().lower()
        self.assertIn("of your prompts are five words", slide)  # the line wraps after "or"
        for reading in ("think out loud", "fill the gaps", "let the ai run", "redirect it", "real briefs"):
            self.assertNotIn(reading, slide)

    def test_hours_are_shown_as_an_estimate(self):
        # Hours come from the gaps between prompts, so nothing shared states them as tracked time.
        x = self._story(365)
        h = f"{x['hours']:,.0f}"
        slides = [s.svg() for s in story.slides(x)]
        self.assertIn("estimated from the gaps", slides[1].lower())
        self.assertIn(f"about {h} hours", story.share_text(x))
        for style in ("all",):
            card = self.run_cli("card", "--style", style, "--year", "2026")
            self.assertNotRegex(card, rf"(?<!≈){h}h? ")
        self.assertNotIn("at the keys", "\n".join(slides) + self.run_cli("card", "--style", "all", "--year", "2026"))

    def test_wrapped_never_shows_projects_or_prompts(self):
        x = self._story(365)
        text = "\n".join(s.svg() for s in story.slides(x)) + story.share_text(x)
        for (project,) in self.con.execute("SELECT DISTINCT project FROM sessions WHERE project IS NOT NULL"):
            self.assertNotIn(project, text)
        for (msg,) in self.con.execute("SELECT text FROM messages WHERE author = 'human' AND length(text) > 25 "
                                       "LIMIT 200"):
            self.assertNotIn(msg[:25], text)

    def test_nothing_shared_mentions_pushback(self):
        """Pushback is matched on keywords and not validated yet: it stays off anything made to be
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
        self.assertNotIn("how to work with me", card)  # a card counts; it gives your AI no advice
        widths = {len(line) for line in card.splitlines() if line.strip()}
        self.assertEqual(len(widths), 1, card)  # no row spills out of the box

    def test_a_made_up_story_says_so(self):
        x = self._story(365)
        with tempfile.TemporaryDirectory() as out:
            real = Path(story.write(x, Path(out) / "a")["page"]).read_text(encoding="utf-8")
            made_up = Path(story.write(x, Path(out) / "b", demo=True)["page"]).read_text(encoding="utf-8")
        self.assertNotIn("vibewrapped search", real)
        self.assertIn("vibewrapped card", real)
        self.assertNotIn("Made-up data", real)
        self.assertIn("Made-up data", made_up)
        self.assertIn("A made-up", made_up)
        self.assertIn("uvx vibewrapped", made_up)
        self.assertNotIn("__", real + made_up)  # every placeholder was filled

    def test_wrapped_ends_without_advice(self):
        with tempfile.TemporaryDirectory() as out:
            said = self.run_cli("wrapped", "--year", "2026", "--no-open", "--out", out)
            page = (Path(out) / "index.html").read_text(encoding="utf-8")
        self.assertIn("signature move", said)
        for gone in ("how to work with me", "vibewrapped human", "suggestion"):
            self.assertNotIn(gone, said.lower())
        self.assertNotIn("SUGGESTIONS FOR YOUR AI", page)
        self.assertNotIn("vibewrapped search", page)
        self.assertIn("uvx vibewrapped wrapped", page)

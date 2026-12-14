"""Keeping, forgetting and leaving out: what stays in your history across rebuilds, and what never comes back.

Run: uv run python -m unittest discover tests
"""

import contextlib
import gzip
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_sources import write_jsonl

from vibewrapped import cli, history, index, kept
from vibewrapped.config import Config
from vibewrapped.history import History, Unreadable
from vibewrapped.history import path as history_path

CANARY = "plum-zeppelin-4471"  # words that are in one conversation only: if they are anywhere, it was not forgotten


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.home, self.data = root / "home", root / "data" / "vibewrapped"
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(root / "data"),
                                           "XDG_CONFIG_HOME": str(root / "config"), "NO_COLOR": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.db = self.data / "vibewrapped.db"
        self.logs = self.home / ".claude" / "projects"
        self.say("a1", "atlas", f"the launch code is {CANARY}", "Noted.", "and keep it out of the README")
        self.say("a1/subagents/agent-7", "atlas", f"look up {CANARY} in the docs", "Found nothing.")
        self.say("b1", "garden", "plant the tomatoes", "Done.", "water them on mondays")
        self.say("c1", "atlas", "rename the settings screen", "Renamed.")

    def say(self, name: str, project: str, *turns: str, day: int = 1):
        rows = []
        for i, text in enumerate(turns):
            who = "user" if i % 2 == 0 else "assistant"
            content = text if who == "user" else [{"type": "text", "text": text}]
            rows.append({"type": who, "uuid": f"{name}-{i}", "timestamp": f"2026-12-{day:02d}T10:00:{i:02d}.000Z",
                         "cwd": str(self.home / "projects" / project),
                         "message": {"role": who, "content": content, **({"model": "claude-opus-5-5"} if who != "user" else {})}})
        write_jsonl(self.logs / f"-x-{project}" / f"{name}.jsonl", rows)

    def log(self, name: str, project: str) -> Path:
        return self.logs / f"-x-{project}" / f"{name}.jsonl"

    def build(self, **cfg) -> dict:
        return index.build(self.db, Config(**cfg), workers=1, quiet=True)

    def sessions(self) -> dict[str, str | None]:
        con = sqlite3.connect(self.db)
        try:
            return dict(con.execute("SELECT id, kept FROM sessions"))
        finally:
            con.close()

    def found(self, words: str) -> int:
        con = sqlite3.connect(self.db)
        try:
            return con.execute("SELECT count(*) FROM messages_fts WHERE messages_fts MATCH ?", (f'"{words}"',)).fetchone()[0]
        finally:
            con.close()

    def anywhere(self, words: str) -> list[str]:
        """Every file vibewrapped manages that still holds these words: the index byte for byte, kept files unpacked."""
        hits = []
        for f in self.data.rglob("*"):
            if not f.is_file():
                continue
            raw = f.read_bytes()
            if f.name.endswith(".gz"):
                raw = gzip.decompress(raw)
            if words.encode() in raw:
                hits.append(f.name)
        return hits

    def run_cli(self, *argv, tty: bool = False) -> str:
        buf = io.StringIO()
        buf.isatty = lambda: tty  # a person at a terminal, or a script
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch("sys.stdin.isatty", return_value=tty):
            cli.main([*argv, "--db", str(self.db), "--no-color"])
        return buf.getvalue()

    def keep_on(self):
        h = History.load()
        h.keep = True
        h.save()
        return self.build()


class Keeping(Case):
    def test_nothing_is_kept_unless_you_ask(self):
        info = self.build()
        self.assertEqual(set(self.sessions()), {"a1", "agent-7", "b1", "c1"})
        self.assertFalse(kept.folder().exists())
        self.assertFalse(history_path().exists())
        self.assertNotIn("kept_written", info)
        self.log("b1", "garden").unlink()  # the tool deletes a log: the conversation leaves the index with it
        self.build()
        self.assertNotIn("b1", self.sessions())

    def test_a_kept_conversation_outlives_its_log(self):
        info = self.keep_on()
        self.assertEqual(info["kept_written"], "4")
        self.assertEqual(kept.size(kept.folder())[0], 4)
        self.assertEqual(self.build().get("kept_written"), None)  # nothing changed: nothing is written again
        self.log("b1", "garden").unlink()
        info = self.build()
        self.assertEqual(self.sessions(), {"a1": None, "agent-7": None, "c1": None, "b1": "only-copy"})
        self.assertEqual(self.found("water them on mondays"), 1)
        self.assertEqual(info["kept_only_copy"], "1")
        self.assertIn("kept copy", self.run_cli("search", "tomatoes", "--no-refresh"))
        shown = self.run_cli("show", "b1", "--no-refresh")
        self.assertIn("its tool no longer has it", shown)
        self.assertIn("water them on mondays", shown)
        hit = json.loads(self.run_cli("search", "tomatoes", "--json", "--no-refresh"))[0]
        self.assertEqual(hit["kept"], "only-copy")

    def test_it_is_kept_while_the_log_is_there_and_grows_with_it(self):
        self.keep_on()
        self.say("b1", "garden", "plant the tomatoes", "Done.", "water them on mondays", "Will do.", "and prune in march")
        self.assertEqual(self.build()["kept_written"], "1")
        self.log("b1", "garden").unlink()
        self.build()
        self.assertEqual(self.found("prune in march"), 1)  # the copy is the last state of the log, not the first

    def test_a_tool_that_is_not_there_is_not_a_deleted_conversation(self):
        self.keep_on()
        away = self.home / "claude-moved"
        shutil.move(str(self.home / ".claude"), away)  # a disk that is not mounted, a folder that was moved
        self.build()
        self.assertEqual(set(self.sessions().values()), {"not-found"})
        self.assertEqual(len(self.sessions()), 4)
        shutil.move(str(away), self.home / ".claude")
        self.build(disabled=["claude-code"])  # turned off in the config: not looked at, so nothing is known
        self.assertEqual(set(self.sessions().values()), {"not-found"})
        log = self.log("c1", "atlas")
        log.unlink()
        log.mkdir()  # there, and cannot be read
        self.build()
        self.assertEqual(self.sessions()["c1"], "not-found")
        self.assertEqual(self.sessions()["b1"], None)
        self.assertIn("not found this time", self.run_cli("show", "c1", "--no-refresh"))

    def test_less_never_replaces_more(self):
        self.keep_on()
        self.say("b1", "garden", "plant the tomatoes")  # the log was cut down: one message where there were three
        info = self.build()
        self.assertNotIn("kept_written", info)
        self.assertEqual(self.sessions()["b1"], "only-copy")
        self.assertEqual(self.found("water them on mondays"), 1)
        self.log("b1", "garden").unlink()  # Claude Code prunes it, and only its prompt history is left
        write_jsonl(self.home / ".claude" / "history.jsonl", [
            {"sessionId": "b1", "display": "plant the tomatoes", "timestamp": 1764583200000,
             "project": str(self.home / "projects" / "garden")}])
        self.build()
        self.assertEqual(self.sessions()["b1"], "only-copy")
        self.assertEqual(self.found("water them on mondays"), 1)

    def test_turning_it_off_deletes_nothing(self):
        self.keep_on()
        self.log("b1", "garden").unlink()
        out = self.run_cli("keep", "off")
        self.assertIn("Nothing was deleted", out)
        self.assertFalse(History.load().keep)
        self.assertEqual(kept.size(kept.folder())[0], 4)
        self.say("d1", "atlas", "a conversation after keeping was turned off", "Ok.")
        self.build()
        self.assertEqual(self.sessions()["b1"], "only-copy")  # still here, still searchable
        self.assertEqual(kept.size(kept.folder())[0], 4)  # and the new one is not copied
        self.assertEqual(self.sessions()["d1"], None)

    def test_keep_on_asks_and_keeps_at_once(self):
        with self.assertRaises(SystemExit) as e:
            self.run_cli("keep", "on")  # no terminal, no --yes: it does not decide for you
        self.assertIn("asks first", str(e.exception))
        self.assertFalse(history_path().exists())
        with mock.patch("builtins.input", return_value="n"):
            self.assertIn("Nothing changed", self.run_cli("keep", "on", tty=True))
        self.assertFalse(kept.folder().exists())
        with mock.patch("builtins.input", return_value="y"):
            out = self.run_cli("keep", "on", tty=True)
        self.assertIn("readable only by you", out)
        self.assertIn("Keeping is on. 4 conversations kept", out)
        self.assertEqual(kept.size(kept.folder())[0], 4)  # written now, while the logs are there
        self.assertIn("Keeping is on", self.run_cli("keep"))
        d = json.loads(self.run_cli("keep", "--json"))
        self.assertEqual((d["keep"], d["kept"], d["only_copy"], d["forgotten"]), (True, 4, 0, 0))

    def test_clear_says_what_goes_and_turns_keeping_off(self):
        self.keep_on()
        self.log("b1", "garden").unlink()
        self.build()
        out = self.run_cli("keep", "clear", "--yes")
        self.assertIn("1 of them is in your index only because of the kept copy", out)
        self.assertEqual(kept.size(kept.folder())[0], 0)
        self.assertFalse(History.load().keep)
        self.assertEqual(set(self.sessions()), {"a1", "agent-7", "c1"})
        self.build()
        self.assertEqual(kept.size(kept.folder())[0], 0)

    def test_a_kept_file_that_cannot_be_read_is_reported_and_left(self):
        self.keep_on()
        f = kept.path_of(kept.folder(), "claude-code", "b1")
        f.write_bytes(f.read_bytes()[:50])
        self.log("b1", "garden").unlink()
        info = self.build()
        self.assertEqual(info["kept_unreadable"], "1")
        self.assertNotIn("b1", self.sessions())
        self.assertEqual(len(f.read_bytes()), 50)  # not deleted, not rewritten
        con = sqlite3.connect(self.db)
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT source, path FROM unread").fetchall(), [("kept", str(f))])


class Forgetting(Case):
    def test_forgotten_is_gone_everywhere_and_stays_gone(self):
        self.keep_on()
        self.assertTrue(self.anywhere(CANARY))
        dry = self.run_cli("forget", "a1", "--dry-run", "--no-refresh")
        self.assertIn("Forget 1 conversation (and 1 that agents ran for it)?", dry)
        self.assertIn("Nothing changed", dry)
        self.assertEqual(self.found(CANARY), 2)
        out = self.run_cli("forget", "a1", "--yes", "--no-refresh")
        self.assertIn("Checked: none of it is in the index", out)
        self.assertIn(".claude/projects/-x-atlas/a1.jsonl", out)  # the tool's own log is named, and left alone
        self.assertTrue(self.log("a1", "atlas").exists())
        self.assertEqual(set(self.sessions()), {"b1", "c1"})  # and what an agent ran for it went with it
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertEqual(kept.size(kept.folder())[0], 2)
        # only a fingerprint is left: not its id, its title, its project or a word of it
        left = json.loads(history_path().read_text())
        self.assertEqual(set(left), {"format", "keep", "keep_since", "salt", "forgotten", "excluded"})
        (mark, when), = left["forgotten"].items()
        self.assertRegex(mark, r"^[0-9a-f]{32}$")  # a keyed hash, the same length whatever the id was
        self.assertRegex(when, r"^20\d\d-")
        for word in ("atlas", "launch", "claude", CANARY):
            self.assertNotIn(word, history_path().read_text())
        other = History(salt="00" * 16)
        self.assertNotEqual(other.fingerprint("claude-code", "a1"), mark)  # and it means nothing without this file's key
        for _ in range(2):  # its log is still there: every rebuild meets it again, and leaves it out
            info = self.build()
            self.assertEqual(info["forgotten_left_out"], "2")
            self.assertEqual(set(self.sessions()), {"b1", "c1"})
            self.assertEqual(self.anywhere(CANARY), [])
        text = self.log("a1", "atlas").read_text()
        self.log("a1", "atlas").unlink()
        self.build()
        self.log("a1", "atlas").write_text(text)  # gone from the tool, then back (a restored backup)
        self.build()
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertEqual(self.found(CANARY), 0)

    def test_a_forget_cut_short_is_finished_by_the_next_command(self):
        self.keep_on()
        h = History.load()
        h.forget("claude-code", "a1")
        h.save()  # the power went here: the fingerprint is written, the index and the kept copy are untouched
        self.assertTrue(self.anywhere(CANARY))
        self.assertTrue(index.must_rebuild(self.db))
        out = self.run_cli("search", CANARY, "--no-refresh")  # even when told not to rebuild
        self.assertIn("No matches", out)
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertFalse(index.must_rebuild(self.db))

    def test_when_the_tools_cannot_be_read_first_nothing_is_forgotten_or_deleted(self):
        self.keep_on()
        for argv in (("forget", "a1", "--yes"), ("exclude", "atlas", "--yes"), ("keep", "clear", "--yes")):
            with mock.patch("vibewrapped.index._fill", side_effect=RuntimeError("disk full")), \
                    self.assertRaises(RuntimeError):
                self.run_cli(*argv)
            h = History.load()
            self.assertEqual((h.keep, len(h.forgotten), h.excluded, kept.size(kept.folder())[0]), (True, 0, [], 4), argv)
            self.assertTrue(self.found(CANARY), argv)

    def test_a_rebuild_that_fails_leaves_no_index_with_it(self):
        self.keep_on()
        real, calls = index._fill, []

        def second_fails(*a, **k):  # reading the tools before the question works; the build after the forget does not
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("disk full")
            return real(*a, **k)

        with mock.patch("vibewrapped.index._fill", side_effect=second_fails), self.assertRaises(RuntimeError):
            self.run_cli("forget", "a1", "--yes", "--no-refresh")
        self.assertEqual(self.anywhere(CANARY), [])  # no index at all, rather than one that still has it
        self.assertFalse(self.db.exists())
        self.assertFalse(list(self.data.glob("*.building*")))
        self.run_cli("search", "tomatoes")
        self.assertEqual(set(self.sessions()), {"b1", "c1"})

    def test_a_half_built_index_from_a_killed_build_is_cleared(self):
        self.build()
        dead = self.db.with_name(self.db.name + ".building-999999")  # no such process: its build was killed
        dead.write_text(CANARY)
        mine = self.db.with_name(f"{self.db.name}.building-{os.getppid()}")  # a build that is still running
        mine.write_text("x")
        half = kept.folder() / f".{kept.key('claude-code', 'a1')}.json.gz.999999.tmp"  # and so was a kept copy
        half.parent.mkdir(parents=True)
        half.write_text(CANARY)
        self.build()
        self.assertFalse(dead.exists())
        self.assertFalse(half.exists())
        self.assertTrue(mine.exists())

    def test_forget_without_a_yes_changes_nothing(self):
        self.build()
        with self.assertRaises(SystemExit):
            self.run_cli("forget", "a1", "--no-refresh")
        self.assertFalse(history_path().exists())
        self.assertEqual(self.found(CANARY), 2)
        with self.assertRaises(SystemExit) as e:
            self.run_cli("forget", "nope", "--yes", "--no-refresh")
        self.assertIn("No conversation nope", str(e.exception))
        plan = json.loads(self.run_cli("forget", "a1", "--dry-run", "--json", "--no-refresh"))
        self.assertEqual((plan["dry_run"], plan["run_by_agents_for_them"], len(plan["conversations"])), (True, 1, 1))
        self.assertIn("0 conversations forgotten", self.run_cli("forget"))

    def test_forget_a_project_and_take_one_back(self):
        self.build()
        out = self.run_cli("forget", "--project", "atlas", "--yes", "--no-refresh")
        self.assertIn("Forgotten: 3 conversations", out)
        self.assertEqual(set(self.sessions()), {"b1"})
        with self.assertRaises(SystemExit):
            self.run_cli("forget", "--undo", "c")  # the whole id, or nothing
        self.assertIn("no longer forgotten", self.run_cli("forget", "--undo", "c1"))
        self.assertEqual(set(self.sessions()), {"b1", "c1"})

    def test_history_that_cannot_be_read_stops_the_build(self):
        self.build()
        h = History.load()
        h.forget("claude-code", "a1")
        h.save()
        history_path().write_text("{ not json")
        before = self.db.read_bytes()
        with self.assertRaises(Unreadable) as e:
            self.build()
        self.assertIn("bring those conversations back", str(e.exception))
        self.assertEqual(self.db.read_bytes(), before)  # the index is not replaced by a guess
        with self.assertRaises(SystemExit):
            self.run_cli("search", "tomatoes", "--no-refresh")
        history_path().write_text(json.dumps({"format": 99}))
        with self.assertRaises(Unreadable):
            History.load()


class Coverage(Case):
    def test_doctor_says_what_the_history_rests_on(self):
        from vibewrapped import doctor, render

        self.keep_on()
        self.log("b1", "garden").unlink()
        self.say("f1", "garden", "an older conversation", "Yes.", day=3)
        (self.logs / "-x-garden" / "broken.jsonl").mkdir()
        self.run_cli("forget", "c1", "--yes", "--no-refresh")
        self.run_cli("exclude", "garden", "--dry-run", "--no-refresh")
        d = doctor.checks(Config(), self.db, "")
        h = d["history"]
        self.assertEqual((h["keep"], h["kept"], h["only_copy"], h["not_found"], h["forgotten"], h["excluded"]),
                         (True, 4, 1, 0, 1, []))
        self.assertGreater(h["bytes"], 0)
        claude = d["sources"][0]
        self.assertEqual((claude["source"], claude["state"], claude["sessions"], claude["only_copy"], claude["unread"]),
                         ("claude-code", "read", 3, 1, 1))  # subagent sessions are not counted as yours
        self.assertEqual((claude["first"][:10], claude["last"][:10]), ("2026-12-01", "2026-12-03"))
        self.assertEqual([Path(u["path"]).name for u in d["unread"]], ["broken.jsonl"])
        self.assertNotIn("broken.jsonl", d["unread"][0]["problem"])  # the path is said once
        said = " ".join(d["issues"])
        self.assertIn("1 log could not be read the last time", said)
        self.assertIn("Keeping is on, so a conversation stays once vibewrapped has read it", said)
        self.assertNotIn("vibewrapped keep on", said)
        self.run_cli("keep", "off")
        said = " ".join(doctor.checks(Config(), self.db, "")["issues"])
        self.assertIn("Or vibewrapped can keep its own copy of each conversation it reads: `vibewrapped keep on`. It is off "
                      "unless you turn it on, and a copy stays on this computer after you delete the conversation in "
                      "Claude Code, until you `vibewrapped forget` it.", said)
        self.assertEqual(said.count("vibewrapped keep on"), 1)
        self.assertFalse(History.load().keep)  # saying it turns nothing on
        text = doctor.render_text(render.Style(False), d)
        for words in ("3 sessions · 1 Dec 2026 → 3 Dec 2026 · 1 kept copy · 1 unread", "on · 4 kept", "1 the only copy",
                      "1 forgotten"):
            self.assertIn(words, text)
        json.dumps(d)  # everything in it can be given to an agent

    def test_doctor_with_nothing_decided(self):
        from vibewrapped import doctor, render

        self.build()
        d = doctor.checks(Config(), self.db, "")
        self.assertEqual((d["history"]["keep"], d["history"]["kept"], d["unread"]), (False, 0, []))
        text = doctor.render_text(render.Style(False), d)
        self.assertIn("off: a conversation leaves when its tool deletes it", text)
        self.assertNotIn("Left out", text)
        self.assertFalse(kept.folder().exists())  # looking does not create anything


class LeavingOut(Case):
    def test_a_project_left_out_is_not_indexed_or_kept(self):
        self.keep_on()
        out = self.run_cli("exclude", "atl", "--yes", "--no-refresh")  # part of its name is enough
        self.assertIn("atlas is left out: 3 conversations removed from the index, 3 kept copies deleted", out)
        self.assertEqual(set(self.sessions()), {"b1"})
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertEqual(kept.size(kept.folder())[0], 1)
        self.say("e1", "atlas", "a new conversation in the project that is left out", "Ok.")
        info = self.build()
        self.assertEqual(info["excluded_left_out"], "4")
        self.assertEqual(set(self.sessions()), {"b1"})
        self.assertEqual(kept.size(kept.folder())[0], 1)
        self.assertIn("Left out: atlas", self.run_cli("exclude"))
        self.assertIn("atlas is read again", self.run_cli("exclude", "ATLAS", "--remove"))
        self.assertEqual(set(self.sessions()), {"a1", "agent-7", "b1", "c1", "e1"})

    def test_leaving_out_asks_first(self):
        self.build()
        dry = self.run_cli("exclude", "atlas", "--dry-run", "--no-refresh")
        self.assertIn("Leave atlas out?", dry)
        self.assertIn("Nothing changed", dry)
        with self.assertRaises(SystemExit):
            self.run_cli("exclude", "atlas", "--no-refresh")
        with self.assertRaises(SystemExit):
            self.run_cli("exclude", "no-such-project", "--yes", "--no-refresh")
        self.assertEqual(History.load().excluded, [])
        self.assertEqual(len(self.sessions()), 4)

    def test_leaving_out_cut_short_is_finished_by_the_next_command(self):
        self.keep_on()
        h = History.load()
        h.excluded = ["atlas"]
        h.save()  # the power went here: the decision is written, the index and the kept copies are untouched
        self.assertTrue(self.anywhere(CANARY))
        self.assertIn("No matches", self.run_cli("search", CANARY, "--no-refresh"))
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertEqual(kept.size(kept.folder())[0], 1)


class Backups(Case):
    """What the README says about putting a backup back."""

    def test_an_old_kept_folder_is_safe_and_an_old_history_file_is_not(self):
        self.keep_on()
        backup = self.data.parent / "backup"
        shutil.copytree(kept.folder(), backup / "kept")
        shutil.copy(history_path(), backup / "history.json")
        self.run_cli("forget", "a1", "--yes")
        self.log("a1", "atlas").unlink()  # and deleted in the tool as well
        shutil.rmtree(self.log("a1", "atlas").with_suffix(""))
        shutil.rmtree(kept.folder())
        shutil.copytree(backup / "kept", kept.folder())  # the kept folder alone, put back
        self.assertTrue(self.anywhere(CANARY))
        self.build()
        self.assertEqual(self.anywhere(CANARY), [])  # what is forgotten now is deleted from it again
        self.assertEqual(kept.size(kept.folder())[0], 2)
        shutil.copytree(backup / "kept", kept.folder(), dirs_exist_ok=True)
        shutil.copy(backup / "history.json", history_path())  # the file from before the forget, put back too
        self.build()
        self.assertTrue(self.found(CANARY))  # it no longer says a1 was forgotten: a1 is back
        self.assertEqual(self.sessions()["a1"], "only-copy")


class Together(Case):
    """Two vibewrapped commands at once: neither undoes what the other decided, and nothing forgotten comes back."""

    def meanwhile(self, *argv):
        """An answer to a confirmation that, before saying yes, lets another command run to its end."""
        def answer(_question):
            self.run_cli(*argv)
            return "y"
        return mock.patch("builtins.input", side_effect=answer)

    def gone(self, *ids):
        self.assertFalse(set(ids) & set(self.sessions()))
        left = {h["id"] for h in kept.headers(kept.folder())[0].values()}
        self.assertFalse(set(ids) & left)

    def test_two_forgets_at_once_both_hold(self):
        self.keep_on()
        with self.meanwhile("forget", "b1", "--yes"):  # asked about a1; b1 is forgotten elsewhere before the yes
            self.run_cli("forget", "a1", tty=True)
        self.gone("a1", "agent-7", "b1")
        self.assertEqual(len(History.load().forgotten), 2)
        self.build()
        self.gone("a1", "agent-7", "b1")
        self.assertEqual(self.anywhere(CANARY), [])
        self.assertEqual(self.anywhere("water them on mondays"), [])

    def test_a_forget_survives_every_other_decision_made_around_it(self):
        self.keep_on()
        with self.meanwhile("forget", "b1", "--yes"):
            self.run_cli("exclude", "atlas", tty=True)
        self.gone("a1", "c1", "b1")
        self.assertEqual((len(History.load().forgotten), History.load().excluded), (1, ["atlas"]))
        self.say("d1", "delta", "anything", "Yes.")
        self.build()
        with self.meanwhile("exclude", "atlas", "--remove"):
            self.run_cli("keep", "clear", tty=True)
        h = History.load()
        self.assertEqual((h.keep, len(h.forgotten), h.excluded), (False, 1, []))
        self.gone("b1")
        self.say("g1", "garden", "one more", "Ok.")
        with self.meanwhile("forget", "g1", "--yes"):
            self.run_cli("keep", "on", tty=True)
        h = History.load()
        self.assertEqual((h.keep, len(h.forgotten)), (True, 2))
        self.gone("b1", "g1")
        self.assertEqual(self.anywhere("water them on mondays"), [])
        with self.meanwhile("keep", "off"):  # turned off elsewhere while this one waited: it stays off
            self.run_cli("forget", "c1", tty=True)
        h = History.load()
        self.assertEqual((h.keep, len(h.forgotten)), (False, 3))

    def test_a_decision_saved_from_an_old_reading_is_refused(self):
        self.build()
        old = History.load()
        new = History.load()
        new.forget("claude-code", "a1")
        new.save()
        old.keep = True
        with self.assertRaises(SystemExit) as e:
            old.save()  # it would have written the list of forgotten conversations as it was before
        self.assertIn("changed while", str(e.exception))
        self.assertEqual(len(History.load().forgotten), 1)
        self.assertFalse(History.load().keep)

    def test_a_forget_waits_for_a_build_that_is_under_way(self):
        self.keep_on()
        self.say("b1", "garden", "plant the tomatoes", "Done.", "water them on mondays", "Ok.")  # its log grew: it is kept again
        real, seen = index.insert, {}

        def slow_insert(con, res, totals):
            if "other" not in seen:  # the build has begun: someone forgets b1 from another terminal
                seen["other"] = threading.Thread(target=lambda: cli.main(
                    ["forget", "b1", "--yes", "--db", str(self.db), "--no-color"]))
                seen["other"].start()
                time.sleep(0.4)
                seen["waited"] = seen["other"].is_alive() and not History.load().forgotten
            return real(con, res, totals)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch("vibewrapped.index.insert", side_effect=slow_insert):
            self.build()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            seen["other"].join(30)
        self.assertTrue(seen["waited"])  # it did not decide in the middle of the build
        self.assertFalse(seen["other"].is_alive())
        self.gone("b1")
        self.assertEqual(self.anywhere("water them on mondays"), [])
        self.assertFalse(index.must_rebuild(self.db))

    def test_one_at_a_time(self):
        order = []
        with history.lock():
            with history.lock():  # the same command may ask again
                t = threading.Thread(target=lambda: (history.lock().__enter__(), order.append("other")))
                t.start()
                t.join(0.3)
                order.append("first")
        t.join(5)
        self.assertEqual(order, ["first", "other"])

    def test_one_at_a_time_across_programs(self):
        hold = ("import sys\nfrom vibewrapped import history\nwith history.lock():\n"
                "    print('held', flush=True)\n    sys.stdin.readline()\n")
        for end in ("lets go", "is killed"):
            other = subprocess.Popen([sys.executable, "-c", hold], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
            try:
                self.assertEqual(other.stdout.readline().strip(), "held")
                with open(self.data / "lock", "a+b") as fh:
                    self.assertFalse(history._take(fh, wait=False), end)  # the other program has it
                done = []

                def forget(done=done):
                    self.run_cli("forget", "b1", "--yes")
                    done.append(1)

                t = threading.Thread(target=forget)
                with contextlib.redirect_stderr(io.StringIO()):
                    t.start()
                    t.join(0.5)
                    self.assertFalse(done, end)  # another vibewrapped is at work: this one waits
                    self.assertFalse(history.path().exists() and History.load().forgotten, end)
                    if end == "lets go":
                        other.stdin.write("\n")
                        other.stdin.flush()
                    else:
                        other.kill()  # a program that dies lets go of the lock: nothing is left stuck
                    t.join(30)
                self.assertTrue(done, end)
            finally:
                other.kill()
                other.wait()
                other.stdout.close()
                other.stdin.close()
            self.assertNotIn("b1", self.sessions())
            self.run_cli("forget", "--undo", "b1")
            self.assertIn("b1", self.sessions())


class TrueWhenAsked(Case):
    """What is said before something is deleted for good is true at that moment, not when the index was last built."""

    def test_clear_counts_what_depends_on_the_copies_now(self):
        self.keep_on()
        self.log("b1", "garden").unlink()  # its log is gone, and no index has been built since
        with mock.patch("builtins.input", return_value="n"):
            out = self.run_cli("keep", "clear", "--no-refresh", tty=True)
        self.assertIn("1 of them is in your index only because of the kept copy", out)
        self.assertIn("Nothing changed", out)
        self.assertEqual(kept.size(kept.folder())[0], 4)

    def test_clear_says_what_it_cannot_tell(self):
        self.keep_on()
        log = self.log("c1", "atlas")
        log.unlink()
        log.mkdir()  # there, and unreadable: whether Claude Code still has c1 cannot be told
        with mock.patch("builtins.input", return_value="n"):
            out = self.run_cli("keep", "clear", tty=True)
        self.assertIn("cannot be told", out)
        self.assertEqual(kept.size(kept.folder())[0], 4)

    def test_nothing_is_deleted_when_the_answer_is_no_longer_true(self):
        self.keep_on()

        def answer(_question):
            self.log("b1", "garden").unlink()  # while the question is on screen, a tool deletes a log
            return "y"

        for argv in (("keep", "clear"), ("exclude", "garden"), ("forget", "b1")):
            self.say("b1", "garden", "plant the tomatoes", "Done.", "water them on mondays")
            self.build()
            with mock.patch("builtins.input", side_effect=answer), self.assertRaises(SystemExit) as e:
                self.run_cli(*argv, tty=True)
            self.assertIn("Nothing was deleted", str(e.exception), argv)
            self.assertEqual(kept.size(kept.folder())[0], 4, argv)
            self.assertEqual((len(History.load().forgotten), History.load().excluded), (0, []), argv)

    def test_forget_says_only_copy_from_what_is_there_now(self):
        self.keep_on()
        self.log("b1", "garden").unlink()
        out = self.run_cli("forget", "b1", "--dry-run", "--no-refresh")
        self.assertIn("1 of these exists only as a kept copy", out)
        plan = json.loads(self.run_cli("exclude", "garden", "--dry-run", "--json", "--no-refresh"))
        self.assertEqual(plan["only_copies"], 1)


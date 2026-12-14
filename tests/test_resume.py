"""Resuming: the command that continues a conversation in its own tool is said only when the tool still has that
conversation, it is safe to paste, and vibewrapped never runs it.

Run: uv run python -m unittest discover tests
"""

import contextlib
import io
import json
import os
import re
import shlex
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_sources import write_jsonl

from vibewrapped import cli, console, index, render, resume
from vibewrapped.config import Config

A, B, C = (f"{c * 8}-1111-4222-8333-{c * 12}" for c in "abc")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.home = root / "home"
        env = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_DATA_HOME": str(root / "data"),
                                           "XDG_CONFIG_HOME": str(root / "config"), "NO_COLOR": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.db = root / "data" / "vibewrapped" / "vibewrapped.db"

    def folder(self, name: str) -> Path:
        path = self.home / "projects" / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def claude(self, sid: str, cwd: Path, *turns: str) -> Path:
        """A Claude Code transcript where Claude Code puts it: under the folder it was started in, spelled with dashes."""
        log = self.home / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(cwd)) / f"{sid}.jsonl"
        rows = []
        for i, text in enumerate(turns or ("hello", "Hi.")):
            who = "user" if i % 2 == 0 else "assistant"
            rows.append({"type": who, "uuid": f"{sid}-{i}", "timestamp": f"2026-12-01T10:00:{i:02d}.000Z", "cwd": str(cwd),
                         "message": {"role": who, "content": text if who == "user" else [{"type": "text", "text": text}]}})
        write_jsonl(log, rows)
        return log

    def row(self, **over) -> dict:
        cwd = self.folder("atlas")
        return {"id": A, "source": "claude-code", "kind": "main", "client": "cli", "cwd": str(cwd),
                "source_path": str(self.claude(A, cwd)), "kept": None, **over}

    def why(self, **over) -> str:
        got = resume.offer(self.row(**over))
        self.assertEqual((got["available"], set(got)), (False, {"available", "tool", "why"}), got)
        return got["why"]


class Offer(Case):
    def test_a_conversation_its_tool_still_has(self):
        got = resume.offer(self.row())
        cwd = str(self.home / "projects" / "atlas")
        self.assertEqual(got, {"available": True, "tool": "Claude Code", "cwd": cwd, "argv": ["claude", "--resume", A],
                               "command": f"cd {cwd} && claude --resume {A}"})

    def test_prompts_left_in_the_history_file_are_not_a_session(self):
        history = self.home / ".claude" / "history.jsonl"
        history.parent.mkdir(parents=True)
        history.write_text("{}\n")
        said = self.why(client="history-only", source_path=str(history))
        self.assertIn("deleted its transcript", said)
        self.assertIn("history file", said)
        # and however the row is labelled: a history file is never a transcript
        self.assertIn("history file", self.why(source_path=str(history)))

    def test_not_when_the_tool_no_longer_has_it(self):
        row = self.row()
        Path(row["source_path"]).unlink()
        self.assertIn("no longer has its transcript", resume.offer(row)["why"])
        self.assertIn("kept copy", self.why(kept="only-copy"))
        self.assertIn("cannot be told", self.why(kept="not-found"))
        self.assertIn("ran this one, not you", self.why(kind="subagent"))
        self.assertIn("not known", self.why(source_path=None))

    def test_not_when_the_folder_is_gone_or_cannot_be_told(self):
        self.assertIn("no longer there", self.why(cwd=str(self.home / "projects" / "atlas-removed"),
                                                  source_path=str(self.claude(A, self.home / "projects" / "atlas-removed"))))
        self.assertIn("cannot be told", self.why(cwd=str(self.folder("elsewhere"))))  # not the folder its log is filed under
        self.assertIn("cannot be told", self.why(cwd=None))

    def test_only_an_id_the_tool_gives_goes_into_a_command(self):
        cwd = self.folder("atlas")
        for bad in ("x; touch pwned", "$(touch pwned)", "../" + A, A + " --dangerously-skip-permissions", A.upper(), "-rf",
                    A + "\nrm -rf ~", ""):
            log = cwd / "log.jsonl"
            with contextlib.suppress(OSError, ValueError):
                log = self.claude(bad, cwd)  # even when a log with that very name is there
            got = resume.offer(self.row(id=bad, source_path=str(log)))
            self.assertFalse(got["available"], bad)
            self.assertNotIn("command", got)

    def test_a_folder_with_anything_in_its_name_is_quoted_whole(self):
        for name in ("it's here", "a b", "$(touch pwned)", "`touch pwned`", "x; touch pwned", "x && touch pwned", "é ü",
                     "-rf", "a\"b", "a|b>c"):
            cwd = self.folder(name)
            got = resume.offer(self.row(cwd=str(cwd), source_path=str(self.claude(B, cwd)), id=B))
            self.assertTrue(got["available"], name)
            self.assertEqual(shlex.split(got["command"]), ["cd", str(cwd), "&&", "claude", "--resume", B], name)
            # a shell given the line goes to that folder and does nothing else
            line = got["command"].replace(f"claude --resume {B}", "pwd -P")
            done = subprocess.run(["sh", "-c", line], capture_output=True, text=True, cwd=self.home, check=True)
            self.assertEqual(done.stdout.strip(), str(cwd), name)
        self.assertFalse(list(self.home.rglob("pwned")))

    def test_a_folder_that_cannot_be_put_on_one_line_is_refused(self):
        for bad in ("/tmp/a\nrm -rf ~", "/tmp/a\rb", "/tmp/a\x1b[2Jb", "/tmp/a\x00b", "relative/path", "~/projects/atlas"):
            got = resume.offer(self.row(cwd=bad))
            self.assertFalse(got["available"], repr(bad))

    def test_codex(self):
        cwd = self.folder("atlas")
        live = self.home / ".codex" / "sessions" / "2026" / "12" / "01" / f"rollout-2026-12-01T10-00-00-{B}.jsonl"
        gone = self.home / ".codex" / "archived_sessions" / f"rollout-2026-12-01T10-00-00-{C}.jsonl"
        for p in (live, gone):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}\n")
        row = {"id": B, "source": "codex", "kind": "main", "client": "codex-tui", "cwd": str(cwd), "source_path": str(live),
               "kept": None}
        self.assertEqual(resume.offer(row)["command"], f"cd {cwd} && codex resume {B}")
        self.assertIn("archived", resume.offer({**row, "id": C, "source_path": str(gone)})["why"])
        self.assertFalse(resume.offer({**row, "id": C})["available"])  # the log is another session's
        self.assertFalse(resume.offer({**row, "kind": "review"})["available"])
        live.unlink()
        self.assertIn("no longer has its log", resume.offer(row)["why"])

    def test_opencode_is_asked_whether_it_still_has_it(self):
        cwd, db = self.folder("atlas"), self.home / ".local" / "share" / "opencode" / "opencode.db"
        db.parent.mkdir(parents=True)
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE session (id TEXT PRIMARY KEY)")
        con.execute("INSERT INTO session VALUES ('ses_0123456789abcdefABCDEF')")
        con.commit()
        con.close()
        row = {"id": "ses_0123456789abcdefABCDEF", "source": "opencode", "kind": "main", "client": "opencode",
               "cwd": str(cwd), "source_path": str(db), "kept": None}
        self.assertEqual(resume.offer(row)["command"], f"cd {cwd} && opencode --session ses_0123456789abcdefABCDEF")
        # OpenCode starts a new session for an id it does not have: one it no longer has is never offered
        self.assertIn("no longer has it", resume.offer({**row, "id": "ses_ffffffffffffffffffffff"})["why"])
        self.assertFalse(resume.offer({**row, "id": "ses_0123'; DROP TABLE session; --"})["available"])
        db.write_bytes(b"not a database")
        self.assertIn("cannot be told", resume.offer(row)["why"])
        db.unlink()
        self.assertFalse(resume.offer(row)["available"])

    def test_a_tool_that_was_not_verified_gets_no_offer(self):
        for tool in ("cursor", "gemini", "ollama", "lmstudio", "some-import"):
            self.assertIsNone(resume.offer(self.row(source=tool)))

    def test_nothing_here_can_start_a_program(self):
        src = (Path(resume.__file__)).read_text(encoding="utf-8")
        for word in ("subprocess.run", "subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.popen"):
            self.assertNotIn(word, src)


class Shown(Case):
    def setUp(self):
        super().setUp()
        self.cwd = self.folder("atlas")
        self.claude(A, self.cwd, "rename the settings screen", "Renamed.")
        gone = self.claude(B, self.cwd, "an older one")
        history = self.home / ".claude" / "history.jsonl"
        write_jsonl(history, [{"sessionId": C, "project": str(self.cwd), "timestamp": 1764583200000,
                               "display": "what was the launch date"}])
        index.build(self.db, Config(), workers=1, quiet=True)
        gone.unlink()  # deleted by its tool after the index was built
        self.line = f"cd {self.cwd} && claude --resume {A}"

    def run_cli(self, *argv) -> str:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main([*argv, "--db", str(self.db), "--no-refresh", "--no-color"])
        return buf.getvalue()

    def test_show_says_the_command_and_only_when_it_holds(self):
        out = self.run_cli("show", A)
        self.assertIn(f"to continue it in Claude Code:\n    {self.line}\n", out)
        self.assertEqual(json.loads(self.run_cli("show", A, "--json"))["resume"]["command"], self.line)
        self.assertIn("Only your prompts are left of this one", self.run_cli("show", C))
        self.assertNotIn("full transcript", self.run_cli("show", C))
        for sid, why in ((B, "no longer has its transcript"), (C, "history file")):
            self.assertNotIn("to continue it", self.run_cli("show", sid))
            again = json.loads(self.run_cli("show", sid, "--json"))["resume"]
            self.assertEqual((again["available"], "command" in again), (False, False))
            self.assertIn(why, again["why"])

    def test_the_demo_offers_nothing(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli.main(["show", "demo-00001", "--demo", "--json"])
        self.assertIsNone(json.loads(buf.getvalue())["resume"])

    def test_the_app_copies_it_and_runs_nothing(self):
        app = console.App(["--db", str(self.db), "--no-refresh"], render.Style(False), self.db)
        copied = []
        app.copy = lambda text: copied.append(text) or True

        def settle() -> str:
            while key := app.pending(80, 24):
                app.fetch(key)
            return app.screen(80, 24)

        def read(sid: str) -> str:
            app.find = console.Find(open=(sid, 0), mark=False)
            app.s, app.home, app.focus = console.State(0, app.s.period), None, "main"
            return settle()

        def forbidden(*a, **k):
            raise AssertionError(f"the app started a program: {a}")

        with mock.patch("subprocess.run", forbidden), mock.patch("subprocess.Popen", forbidden), \
                mock.patch("os.system", forbidden), mock.patch("os.execvp", forbidden):
            self.assertIn("c copy · r resume · esc", read(A))
            app.press("r")
            self.assertEqual(copied, [self.line])
            self.assertIn("Copied the command that continues", settle())
            self.assertIn("continues this in Claude Code. Paste it in a terminal: vibewrapped runs nothing", app.find.note)
            for sid, why in ((B, "no longer has its transcript"), (C, "history file")):
                text = read(sid)
                self.assertNotIn("r resume", text)
                app.press("r")
                self.assertIn("Cannot be resumed.", settle())
                self.assertIn(why, app.find.note)
            self.assertEqual(copied, [self.line])
        app.copy = lambda text: False  # no clipboard tool: the terminal is asked, and the line is shown
        read(A)
        app.press("r")
        self.assertEqual(app.osc, self.line)


if __name__ == "__main__":
    unittest.main()

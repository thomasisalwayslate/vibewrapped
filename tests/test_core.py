import contextlib
import os
import tempfile
import unittest
from collections import Counter
from pathlib import Path, PureWindowsPath
from unittest import mock

from vibewrapped.config import Config
from vibewrapped.core import (
    MAX_TEXT,
    Projects,
    Session,
    command_head,
    error_kind,
    limit_window,
    one_line,
    pushback_trigger,
    scrub,
)


class Helpers(unittest.TestCase):
    def test_command_head(self):
        self.assertEqual(command_head("cd /x && FOO=1 npm run build"), "npm run")
        self.assertEqual(command_head("secret run -- npm test"), "npm test")
        self.assertEqual(command_head("git push origin main"), "git push")
        self.assertEqual(command_head("git -C repo status"), "git")
        self.assertEqual(command_head("timeout 30 pytest -q"), "pytest")
        self.assertEqual(command_head("python3 scripts/x.py"), "python3")
        self.assertIsNone(command_head(""))

    def test_projects(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "code" / "atlas" / ".git").mkdir(parents=True)
            p = Projects(home, roots=["~/clients"], aliases={"old-name": "new-name"})
            self.assertEqual(p.from_cwd(str(home / "code" / "atlas" / "src")), "atlas")  # git root
            self.assertEqual(p.from_cwd(str(home / "projects" / "gone" / "lib")), "gone")  # known root, folder deleted
            self.assertEqual(p.from_cwd(str(home / "clients" / "acme")), "acme")  # configured root
            self.assertEqual(p.from_cwd(str(home / "projects" / "old-name")), "new-name")
            self.assertEqual(p.from_cwd(str(home / "scratch")), "scratch")  # a folder in home
            self.assertIsNone(p.from_cwd(str(home)))
            self.assertIsNone(p.from_cwd(str(home / "projects")))  # the root itself is not a project
            self.assertIsNone(p.from_cwd(str(home / "Downloads")))
            self.assertIsNone(p.from_path("/usr/local/src/linux/Makefile"))  # roots only count under home
            self.assertIsNone(p.from_path(f"{home}/projects/README.md"))
            self.assertEqual(p.from_path(f"cd {home}/projects/webshop && npm test"), "webshop")
            self.assertEqual(p.from_path("~/projects/webshop/x"), "webshop")

    def test_project_names_are_whole_whatever_they_hold(self):
        """A folder's name is the project's name: spaces, apostrophes, accents and other characters included."""
        names = ["My Project", "it's a garden", "Café Crème", "Müller & Söhne", "日本語のメモ", "projet (v2)", "v1.2-beta",
                 "client: acme", "a  b", "-scratch", "100%", "Tom's \"big\" idea", "naïve—em dash"]
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            p = Projects(home)
            for name in names:
                for cwd in (home / "projects" / name, home / "projects" / name / "src" / "deep",
                            home / "Documents" / "GitHub" / name):
                    self.assertEqual(p.from_cwd(str(cwd)), name, cwd)
                self.assertEqual(p.from_path(f"{home}/projects/{name}/README.md", whole=True), name)
                self.assertEqual(p.from_path(f"~/projects/{name}/x", whole=True), name)
                self.assertEqual(p.from_cwd(str(home / "Documents" / "Codex" / "2026-12-01" / "s" / "work" / name)), name)
                self.assertEqual(p.from_cwd(str(home / name)), name)  # a folder in home
                if os.name == "nt" and set(name) & set('<>:"|?*'):
                    continue  # Windows has no folder by that name to find a repository in
                git = home / "code" / f"{name} repo"
                (git / ".git").mkdir(parents=True)
                self.assertEqual(p.from_cwd(str(git / "lib")), f"{name} repo")  # git root
            # in the text of a command: quoted, or with the space escaped
            self.assertEqual(p.from_path(f'cd "{home}/projects/My Project" && npm test'), "My Project")
            self.assertEqual(p.from_path(f"cat '{home}/projects/Café Crème/notes.txt'"), "Café Crème")
            self.assertEqual(p.from_path(f'ls "{home}/projects/it\'s a garden/src"'), "it's a garden")
            self.assertEqual(p.from_path(f"cd {home}/projects/My\\ Project && ls"), "My Project")
            self.assertEqual(p.from_path(f"cd {home}/projects/Café && ls"), "Café")
            # what is still not a project
            self.assertIsNone(p.from_cwd(str(home / "projects")))
            self.assertIsNone(p.from_path(f"{home}/projects/README.md", whole=True))
            self.assertIsNone(p.from_path("/usr/local/src/linux/Makefile", whole=True))
            self.assertIsNone(p.from_path(f"{home}/elsewhere/projects/x/y", whole=True))

    def test_windows_paths(self):
        """On Windows a backslash separates folders, a path's case does not matter, and Cursor names a folder as a
        file:///C:/... address. Checked on every system, with the rules Windows gets."""
        with mock.patch("vibewrapped.core.WINDOWS", True), mock.patch("vibewrapped.core._git_top", return_value=None):
            p = Projects(PureWindowsPath(r"C:\Users\Me"), roots=[r"~\clients"])
            self.assertEqual(p.from_cwd(r"C:\Users\Me\projects\atlas\src"), "atlas")
            self.assertEqual(p.from_cwd(r"c:\users\me\projects\atlas"), "atlas")  # however the log spells it
            self.assertEqual(p.from_cwd("C:/Users/Me/projects/atlas"), "atlas")
            self.assertEqual(p.from_cwd("file:///C:/Users/Me/projects/orbit"), "orbit")
            self.assertEqual(p.from_cwd(r"C:\Users\Me\Documents\GitHub\My Project\lib"), "My Project")
            self.assertEqual(p.from_cwd(r"C:\Users\Me\clients\acme"), "acme")  # configured root
            self.assertEqual(p.from_cwd(r"C:\Users\Me\scratch"), "scratch")  # a folder in home
            self.assertEqual(p.from_cwd(r"D:\atlas"), "atlas")  # a folder at the top of a drive
            for nothing in (r"C:\Users\Me", "C:\\", r"C:\Users\Me\projects", r"C:\Users\Me\Downloads"):
                self.assertIsNone(p.from_cwd(nothing), nothing)
            self.assertEqual(p.from_path(r"C:\Users\Me\projects\atlas\README.md", whole=True), "atlas")
            self.assertEqual(p.from_path(r"cd C:\Users\Me\projects\webshop\src && npm test"), "webshop")
            self.assertEqual(p.from_path(r'cd "C:\Users\Me\projects\My Project" && npm test'), "My Project")
            self.assertEqual(p.from_path("cd C:/Users/Me/projects/My\\ Project && ls"), "My Project")
            self.assertIsNone(p.from_path(r"type C:\Windows\projects\x\y.txt"))  # roots only count under home

    def test_pushback(self):
        yes = ["no that's not it", "why did you change the readme", "stop asking me", "dont add a gif",
               "you forgot the tests", "revert that", "hm that's not what i meant", "this is not working"]
        no = ["looks great, ship it", "Stop before updating the registry.", "i dont understand this part",
              "weekly reports too, so this is not a once in a lifetime event", "that's not a problem for now",
              "<pasted_content id=\"a\">don't do this, it's wrong</pasted_content>", "x" * 700 + " don't"]
        for t in yes:
            self.assertIsNotNone(pushback_trigger(t), t)
        for t in no:
            self.assertIsNone(pushback_trigger(t), t)

    def test_pushback_scores(self):
        """Labelled made-up prompts. The first section is what the patterns were tuned on; the held-out one was
        written afterwards and is the honest score. These floors only stop it getting worse."""
        sections, name = {"tuned": []}, "tuned"
        for line in (Path(__file__).parent / "pushback.tsv").read_text(encoding="utf-8").splitlines():
            if line.startswith("# ---"):
                name = line[5:].split(":")[0].strip()
                sections[name] = []
            elif line[:2] in ("1\t", "0\t"):
                sections[name].append((line[0] == "1", bool(pushback_trigger(line[2:]))))
        for name, (precision, recall) in {"tuned": (0.9, 0.95), "held out": (0.65, 0.55)}.items():
            rows = sections[name]
            self.assertGreaterEqual(len(rows), 40)
            tp = sum(a and b for a, b in rows)
            self.assertGreaterEqual(tp / sum(b for _, b in rows), precision, name)
            self.assertGreaterEqual(tp / sum(a for a, _ in rows), recall, name)

    def test_limits_and_errors(self):
        self.assertEqual(limit_window("You've hit your session limit · resets 6pm"), "5h")
        self.assertEqual(limit_window("You've hit your 5-hour limit · resets 3pm · out of usage credits"), "5h")
        self.assertEqual(limit_window("You've hit your weekly limit · resets Oct 3"), "weekly")
        self.assertEqual(limit_window("You're out of usage credits."), "credits")
        self.assertEqual(error_kind("Can't reach the API server (ENOTFOUND)"), "network")
        self.assertEqual(error_kind("Overloaded"), "overloaded")
        self.assertEqual(error_kind("This API key has expired", 401), "auth")

    def test_text(self):
        self.assertEqual(one_line("cat <<EOF\nline\nEOF"), "cat <<EOF ⏎ line ⏎ EOF")
        s = Session("s", "x", "p", Projects(Path("/home/x")))
        s.add_message("user", "human", None, "a" * (MAX_TEXT + 5_000))
        s.add_message("user", "human", None, "see data:image/png;base64," + "A" * 400)
        self.assertTrue(s.messages[0]["text"].endswith("…[truncated 5,000 chars]"))
        self.assertEqual(s.messages[1]["text"], "see [base64 data removed]")

    def test_scrub(self):
        c = Counter()
        fake = "sk-ant-" + "a1B2" * 10
        out = scrub(f"key {fake} and ghp_{'x' * 36} and https://bob:hunter22@db.example.com", c)
        self.assertNotIn(fake, out)
        self.assertNotIn("hunter22", out)
        self.assertEqual(c["secrets_redacted"], 3)

    def test_usage_dedupe(self):
        s = Session("s", "x", "p", Projects(Path("/home/x")))
        s.add_usage(0, input=1, output=2, key="a")
        s.add_usage(0, input=1, output=2, key="a")
        s.add_usage(0, input=0, output=0)  # empty records are skipped
        self.assertEqual(len(s.usage), 1)


def conversation(sid: str, start: int, prompts: list[tuple[int, str]], source: str = "codex") -> dict:
    """A finished conversation: each prompt at `start` + its offset in seconds, answered one second later."""
    s = Session(sid, source, f"/logs/{sid}", Projects(Path("/home/x")))
    for sec, text in prompts:
        s.add_message("user", "human", start + sec, text)
        s.add_message("assistant", "model", start + sec + 1, "done")
    return s.finish()


class Copies(unittest.TestCase):
    """Messages a tool copied are not prompts typed again: a migration that rewrites a log in one go, and a fork
    that starts with its parent's messages. They stay in the index and are left out of counts."""

    def test_a_burst_no_one_could_type_is_a_replay(self):
        burst = [(i * 0.02, f"old prompt {i}") for i in range(5)]  # five prompts in a tenth of a second
        res = conversation("r", 1_790_000_000, burst + [(600, "a new prompt, typed")])
        copied = [m["copied"] for m in res["messages"] if m["author"] == "human"]
        self.assertEqual(copied, ["replay"] * 5 + [None])
        self.assertEqual(res["session"]["n_human"], 1)

    def test_a_quick_follow_up_is_not_a_replay(self):
        res = conversation("q", 1_790_000_000, [(0, "fix the header"), (0.5, "and the footer"), (90, "thanks")])
        self.assertEqual({m["copied"] for m in res["messages"]}, {None})
        self.assertEqual(res["session"]["n_human"], 3)

    def test_a_fork_counts_once(self):
        from vibewrapped import insights
        from vibewrapped.index import build

        start = 1_790_000_000
        first = [(0, "plan the release"), (120, "now write the changelog")]
        parent = conversation("a", start, first, "claude-code")
        fork = conversation("b", start, first + [(900, "and tag it")], "claude-code")
        for res in (parent, fork):  # both logged the same stop: one event
            res["corrections"].append({"message_seq": None, "prev_seq": 1, "timestamp": parent["messages"][1]["timestamp"],
                                       "kind": "interrupt", "trigger": "interrupted", "theme": None, "text": None})
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "x.db"
            build(db, Config(), results=[fork, parent], quiet=True)
            with contextlib.closing(insights.open_db(db)) as con:
                rows = con.execute("SELECT session_id, text, copied FROM messages WHERE author = 'human' ORDER BY session_id, seq")
                self.assertEqual([tuple(r) for r in rows], [
                    ("a", "plan the release", None), ("a", "now write the changelog", None),
                    ("b", "plan the release", "fork"), ("b", "now write the changelog", "fork"), ("b", "and tag it", None)])
                self.assertEqual(dict(con.execute("SELECT id, n_human FROM sessions").fetchall()), {"a": 2, "b": 1})
                self.assertEqual(con.execute("SELECT count(*) FROM corrections").fetchone()[0], 1)
                self.assertEqual(con.execute("SELECT count(*) FROM human_time").fetchone()[0], 3)
                self.assertFalse(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'messages_fts'").fetchone())


if __name__ == "__main__":
    unittest.main()

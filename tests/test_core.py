import tempfile
import unittest
from collections import Counter
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()

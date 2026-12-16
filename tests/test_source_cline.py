"""The Cline and Roo Code adapters on synthetic task folders shaped like the real thing.

Run: uv run python -m unittest tests.test_source_cline
"""

import json
import sqlite3
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from vibewrapped.config import Config
from vibewrapped.index import make_ctx, populate
from vibewrapped.sources import cline, roo

T0 = int(datetime(2026, 12, 5, 10, 0, tzinfo=UTC).timestamp() * 1000)


def ms(sec: int) -> int:
    return T0 + sec * 1000


def user_dir(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User"
    if sys.platform == "win32":
        return home / "AppData" / "Roaming" / "Code" / "User"
    return home / ".config" / "Code" / "User"


def write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def say(sec: int, kind: str, text: str = "") -> dict:
    return {"ts": ms(sec), "type": "say", "say": kind, "text": text}


def req(sec: int, **info) -> dict:
    return say(sec, "api_req_started", json.dumps({"request": "<task>...</task>", **info}))


def env(cwd: str, extra: str = "") -> dict:
    return {"type": "text", "text": f"<environment_details>\n# Current Working Directory ({cwd}) Files\n{extra}"
                                    "</environment_details>"}


def cline_fixture(home: Path) -> str:
    root = user_dir(home) / "globalStorage" / "saoudrizwan.claude-dev"
    cwd = str(home / "projects" / "atlas")
    task = root / "tasks" / str(T0)
    write(root / "state" / "taskHistory.json", [
        {"id": str(T0), "ts": ms(0), "task": "add a dark mode toggle\nkeep it small", "tokensIn": 30, "tokensOut": 70,
         "totalCost": 0.02, "cwdOnTaskInitialization": cwd}])
    write(task / "task_metadata.json", {"files_in_context": [], "model_usage": [
        {"ts": ms(1), "model_id": "claude-opus-5-5", "model_provider_id": "anthropic", "mode": "act"}]})
    write(task / "ui_messages.json", [
        say(0, "task", "add a dark mode toggle\nkeep it small"),
        req(1, tokensIn=10, tokensOut=40, cacheWrites=200, cacheReads=0, cost=0.01),
        say(2, "text", "I'll check the settings page first."),
        {"ts": ms(3), "type": "ask", "ask": "command", "text": "rm -rf build"},
        say(5, "user_feedback", "don't delete the build folder"),
        req(6, tokensIn=20, tokensOut=30, cacheWrites=0, cacheReads=1000, cost=0.01),
        say(8, "completion_result", "Added the toggle to settings."),
    ])
    write(task / "api_conversation_history.json", [
        {"role": "user", "ts": ms(1), "content": [
            {"type": "text", "text": "<task>\nadd a dark mode toggle\nkeep it small\n</task>"}, env(cwd)]},
        {"role": "assistant", "ts": ms(2), "modelInfo": {"modelId": "claude-opus-5-5", "providerId": "anthropic"},
         "content": [{"type": "text", "text": "I'll check the settings page first."},
                     {"type": "tool_use", "id": "t1", "name": "execute_command",
                      "input": {"command": "rm -rf build", "requires_approval": True}}]},
        {"role": "user", "ts": ms(6), "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "[execute_command for 'rm -rf build'] Result:\n"
             "The user denied this operation and provided the following feedback:\n<feedback>\n"
             "don't delete the build folder\n</feedback>"}, env(cwd)]},
        {"role": "assistant", "ts": ms(7), "content": [
            {"type": "tool_use", "id": "t2", "name": "read_file", "input": {"path": "src/settings.tsx"}}]},
        {"role": "user", "ts": ms(8), "content": [
            {"type": "tool_result", "tool_use_id": "t2", "content": "[read_file for 'src/settings.tsx'] Result:\nok"}]},
    ])
    (root / "tasks" / "empty-task").mkdir()  # a task with no messages yet
    (root / "tasks" / "torn-task").mkdir()
    (root / "tasks" / "torn-task" / "ui_messages.json").write_text('[{"ts": 1', encoding="utf-8")

    # Cline CLI, a model that calls tools in XML, from before messages carried a time or model
    xml = home / ".cline" / "data" / "tasks" / str(T0 + 1)
    write(xml / "ui_messages.json", [say(100, "task", "list the files"), req(101, tokensIn=5, tokensOut=5),
                                     say(102, "text", "Listing them now.")])
    write(xml / "api_conversation_history.json", [
        {"role": "user", "content": [{"type": "text", "text": "<task>\nlist the files\n</task>"},
                                     env(str(home / "projects" / "atlas"))]},
        {"role": "assistant", "content": [{"type": "text", "text": "Listing.\n<list_files>\n<path>.</path>\n</list_files>"}]},
        {"role": "user", "content": [{"type": "text", "text": "[list_files for '.'] Result:\nREADME.md"}]},
    ])
    return str(T0)


def roo_fixture(home: Path) -> str:
    root = user_dir(home) / "globalStorage" / "rooveterinaryinc.roo-cline"
    cwd = str(home / "projects" / "garden")
    tid, child = "9a1b2c3d-0000-4000-8000-000000000001", "9a1b2c3d-0000-4000-8000-000000000002"
    write(root / "tasks" / tid / "history_item.json", {"id": tid, "number": 1, "ts": ms(0), "task": "water the plants",
                                                      "tokensIn": 1500, "tokensOut": 80, "totalCost": 0.03, "workspace": cwd})
    write(root / "tasks" / tid / "ui_messages.json", [
        say(0, "text", "water the plants"),
        # Roo since 3.30 counts cache reads and writes inside tokensIn
        req(1, apiProtocol="anthropic", tokensIn=1500, tokensOut=80, cacheWrites=200, cacheReads=1000, cost=0.03),
        say(2, "text", "Writing the schedule."),
        {"ts": ms(3), "type": "ask", "ask": "tool", "text": json.dumps({"tool": "newFileCreated", "path": "plan.md"})},
        say(5, "user_feedback", "use the shared calendar instead"),
    ])
    write(root / "tasks" / tid / "api_conversation_history.json", [
        {"role": "user", "ts": ms(1), "content": [{"type": "text", "text": "<user_message>\nwater the plants\n</user_message>"},
                                                  env(cwd, "# Current Mode\n<slug>code</slug>\n<model>glm-5</model>\n")]},
        {"role": "assistant", "ts": ms(2), "content": [
            {"type": "text", "text": "Writing the schedule."},
            {"type": "tool_use", "id": "w1", "name": "write_to_file", "input": {"path": "plan.md", "content": "..."}}]},
        {"role": "user", "ts": ms(5), "content": [
            {"type": "tool_result", "tool_use_id": "w1", "is_error": True,
             "content": json.dumps({"status": "error", "message": "The tool execution failed", "error": "EACCES"},
                                   separators=(",", ":"))}]},
    ])
    # a subtask the first task started: its task text was written by the AI
    write(root / "tasks" / child / "history_item.json", {"id": child, "ts": ms(10), "task": "check the soil",
                                                        "workspace": cwd, "parentTaskId": tid})
    write(root / "tasks" / child / "ui_messages.json", [say(10, "text", "check the soil"),
                                                        say(12, "text", "The soil is dry.")])
    return tid


class ClineRooTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name)
        cls.cline_id, cls.roo_id = cline_fixture(home), roo_fixture(home)
        ctx = make_ctx(Config(), home=home)
        results = [r for mod in (cline, roo) for job in mod.jobs(ctx) for r in mod.parse(job)]
        cls.con = sqlite3.connect(":memory:")
        cls.con.row_factory = sqlite3.Row
        populate(cls.con, Config(), results=results)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def one(self, sql: str, *args):
        return self.con.execute(sql, args).fetchone()

    def test_tasks_found(self):
        by_source = {r["source"]: r["n"] for r in self.con.execute("SELECT source, count(*) n FROM sessions GROUP BY source")}
        self.assertEqual(by_source, {"cline": 2, "roo-code": 2})  # empty and torn tasks are skipped

    def test_cline_session(self):
        s = self.one("SELECT * FROM sessions WHERE id = ?", self.cline_id)
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"], s["client"]),
                         ("atlas", "add a dark mode toggle", "claude-opus-5-5", "anthropic", "vscode"))
        self.assertEqual(s["n_human"], 2)
        mine = [r["text"] for r in self.con.execute(
            "SELECT text FROM messages WHERE session_id = ? AND author = 'human' ORDER BY seq", (self.cline_id,))]
        self.assertEqual(mine, ["add a dark mode toggle\nkeep it small", "don't delete the build folder"])
        self.assertFalse(any("environment_details" in t or "<task>" in t for t in mine))
        ai = self.one("SELECT count(*) n, min(model) m FROM messages WHERE session_id = ? AND role = 'assistant'",
                      self.cline_id)
        self.assertEqual((ai["n"], ai["m"]), (2, "claude-opus-5-5"))

    def test_cline_tool_calls(self):
        calls = [tuple(r) for r in self.con.execute(
            "SELECT tool, command, target, status FROM tool_calls WHERE session_id = ? ORDER BY timestamp", (self.cline_id,))]
        self.assertEqual(calls, [("execute_command", "rm -rf build", None, "denied"),
                                 ("read_file", None, "src/settings.tsx", "ok")])
        xml = [tuple(r) for r in self.con.execute(
            "SELECT tool, target, status FROM tool_calls WHERE session_id = ?", (str(T0 + 1),))]
        self.assertEqual(xml, [("list_files", ".", "ok")])
        self.assertEqual(self.one("SELECT client FROM sessions WHERE id = ?", str(T0 + 1))[0], "cli")

    def test_cline_usage(self):
        rows = [tuple(r) for r in self.con.execute(
            "SELECT model, input, output, cache_read, cache_write FROM usage WHERE session_id = ? ORDER BY timestamp",
            (self.cline_id,))]
        self.assertEqual(rows, [("claude-opus-5-5", 10, 40, 0, 200), ("claude-opus-5-5", 20, 30, 1000, 0)])
        self.assertEqual(self.one("SELECT cost_usd FROM sessions WHERE id = ?", self.cline_id)[0], 0.02)

    def test_roo_session(self):
        s = self.one("SELECT * FROM sessions WHERE id = ?", self.roo_id)
        self.assertEqual((s["source"], s["project"], s["title"], s["model"], s["kind"]),
                         ("roo-code", "garden", "water the plants", "glm-5", "main"))
        self.assertEqual(s["n_human"], 2)
        texts = [r[0] for r in self.con.execute("SELECT text FROM messages WHERE session_id = ?", (self.roo_id,))]
        self.assertFalse(any("environment_details" in t or "<user_message>" in t for t in texts))
        call = tuple(self.one("SELECT tool, target, status FROM tool_calls WHERE session_id = ?", self.roo_id))
        self.assertEqual(call, ("write_to_file", "plan.md", "failed"))
        u = tuple(self.one("SELECT model, input, output, cache_read, cache_write FROM usage WHERE session_id = ?",
                           self.roo_id))
        self.assertEqual(u, ("glm-5", 300, 80, 1000, 200))

    def test_roo_subtask(self):
        s = self.one("SELECT kind, parent_id, n_human, title FROM sessions WHERE parent_id = ?", self.roo_id)
        self.assertEqual(tuple(s), ("subagent", self.roo_id, 0, "check the soil"))


if __name__ == "__main__":
    unittest.main()

"""The Copilot CLI adapter on synthetic session-state logs shaped like the real thing.

Run: uv run python -m unittest tests.test_source_copilot_cli
"""

import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped.config import Config
from vibewrapped.index import make_ctx, populate
from vibewrapped.sources import copilot_cli

T = "2026-12-08T09:00:{:02d}.000Z"


def event(n: int, typ: str, data: dict, **more) -> dict:
    return {"type": typ, "data": data, "id": f"ev-{n}", "timestamp": T.format(n), "parentId": None, **more}


def write_events(path: Path, rows: list[dict], torn: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n" + torn, encoding="utf-8")


def fixture(home: Path):
    state = home / ".copilot" / "session-state"
    sid = "5f0c1a2b-3c4d-4e5f-8a9b-0c1d2e3f4a5b"
    cwd = str(home / "projects" / "orbit")
    (state / sid).mkdir(parents=True)
    (state / sid / "workspace.yaml").write_text(
        f"id: {sid}\ncwd: {cwd}\nbranch: main\nclient_name: github/cli\nname: \"Fix flaky test\"\n"
        "created_at: 2026-12-08T09:00:00.000Z\n", encoding="utf-8")
    prompt = event(1, "user.message", {"content": "why does the login test flake?", "interactionId": "i1"})
    write_events(state / sid / "events.jsonl", [
        event(0, "session.start", {"sessionId": sid, "version": 1, "producer": "copilot-agent",
                                   "copilotVersion": "1.0.103", "selectedModel": "claude-sonnet-5",
                                   "context": {"cwd": cwd, "branch": "main"}}),
        prompt,
        event(2, "assistant.message", {"messageId": "a1", "content": "Let me run the tests.", "model": "gpt-6.1",
                                       "toolRequests": [{"toolCallId": "t1", "name": "bash"}]}),
        event(3, "tool.execution_start", {"toolCallId": "t1", "toolName": "bash",
                                          "arguments": {"command": "npm test", "description": "run tests"}}),
        event(5, "tool.execution_complete", {"toolCallId": "t1", "success": True, "shellExecution": {"exitCode": 1},
                                             "result": {"content": "1 failing"}}),
        event(6, "tool.execution_start", {"toolCallId": "t2", "toolName": "edit",
                                          "arguments": {"path": f"{cwd}/src/login.ts", "old_str": "a", "new_str": "b"}}),
        event(7, "permission.completed", {"requestId": "p1", "toolCallId": "t2",
                                          "result": {"kind": "denied-interactively-by-user"}}),
        event(8, "tool.execution_complete", {"toolCallId": "t2", "success": False,
                                             "error": {"message": "The user rejected this tool call."}}),
        event(9, "session.usage_record", {"usage": {"model": "gpt-6.1", "inputTokens": 1200, "outputTokens": 50,
                                                    "cacheReadTokens": 800, "cacheWriteTokens": 100,
                                                    "reasoningTokens": 10}}),
        event(10, "abort", {"reason": "user_initiated"}),
        event(12, "user.message", {"content": "no, the timeout is the problem", "delivery": "idle"}),
        event(13, "user.message", {"content": "check the fixtures", "source": "agent-explore"}, agentId="sub-1"),
        {**prompt, "id": "ev-copy", "checkpoint": True},  # a replay copy of the first prompt
        event(15, "assistant.message", {"messageId": "a2", "content": "Raised the timeout to 10s.", "model": "gpt-6.1"}),
    ], torn='{"type": "assistant.message", "data": {"content": "half')
    # before v1.0.11: one flat file per session, tokens only in session.shutdown's running totals
    write_events(state / "legacy-1.jsonl", [
        event(0, "session.start", {"sessionId": "legacy-1", "context": {"cwd": str(home / "projects" / "pixel")}}),
        event(1, "user.message", {"content": "add a dark mode toggle"}),
        event(2, "assistant.message", {"messageId": "b1", "content": "Added it.", "model": "gpt-5.2"}),
        event(3, "session.shutdown", {"modelMetrics": {"gpt-5.2": {"usage": {
            "inputTokens": 600, "outputTokens": 40, "cacheReadTokens": 300, "cacheWriteTokens": 0}}}}),
        event(4, "session.shutdown", {"modelMetrics": {"gpt-5.2": {"usage": {
            "inputTokens": 1000, "outputTokens": 100, "cacheReadTokens": 500, "cacheWriteTokens": 0}}}}),
    ])
    write_events(state / "empty-1" / "events.jsonl", [event(0, "session.start", {"sessionId": "empty-1"})])


class CopilotCliTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        fixture(cls.home)
        env = {k: v for k, v in os.environ.items() if k != "COPILOT_HOME"}
        env["XDG_DATA_HOME"] = str(Path(cls.tmp.name) / "data")
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = make_ctx(Config(), home=cls.home)
            results = [r for job in copilot_cli.jobs(ctx) for r in copilot_cli.parse(job)]
        cls.con = sqlite3.connect(":memory:")
        cls.con.row_factory = sqlite3.Row
        populate(cls.con, Config(), results=results)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()

    def test_sessions(self):
        ids = [r[0] for r in self.con.execute("SELECT id FROM sessions WHERE source = 'copilot-cli' ORDER BY id")]
        self.assertEqual(ids, ["5f0c1a2b-3c4d-4e5f-8a9b-0c1d2e3f4a5b", "legacy-1"])  # the empty one is skipped
        s = self.one("SELECT * FROM sessions WHERE id LIKE '5f0c%'")
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"], s["client"], s["n_human"]),
                         ("orbit", "Fix flaky test", "gpt-6.1", "github", "github/cli", 2))

    def test_messages(self):
        rows = self.con.execute("SELECT author, text FROM messages WHERE session_id LIKE '5f0c%' ORDER BY seq").fetchall()
        by = {}
        for r in rows:
            by.setdefault(r["author"], []).append(r["text"])
        self.assertEqual(by["human"], ["why does the login test flake?", "no, the timeout is the problem"])
        self.assertEqual(by["agent"], ["check the fixtures"])  # a sub-agent's prompt is not yours
        self.assertEqual(by["model"], ["Let me run the tests.", "Raised the timeout to 10s."])
        self.assertEqual(self.one("SELECT kind FROM corrections WHERE session_id LIKE '5f0c%'")[0], "interrupt")

    def test_tool_calls(self):
        calls = self.con.execute("SELECT tool, command, target, status, denial_kind, exit_code, duration_s "
                                 "FROM tool_calls WHERE session_id LIKE '5f0c%' ORDER BY id").fetchall()
        self.assertEqual(tuple(calls[0]), ("bash", "npm test", None, "failed", None, 1, 2.0))
        self.assertEqual(calls[1]["status"], "denied")
        self.assertEqual(calls[1]["denial_kind"], "denied-interactively-by-user")
        self.assertTrue(calls[1]["target"].endswith("src/login.ts"))

    def test_usage(self):
        u = self.one("SELECT model, provider, input, output, cache_read, cache_write, reasoning FROM usage "
                     "WHERE session_id LIKE '5f0c%'")
        self.assertEqual(tuple(u), ("gpt-6.1", "github", 300, 50, 800, 100, 10))  # input net of cache
        s = self.one("SELECT project, tokens_input, tokens_output, tokens_cache_read FROM sessions WHERE id = 'legacy-1'")
        self.assertEqual(tuple(s), ("pixel", 500, 100, 500))  # the last running total, counted once


if __name__ == "__main__":
    unittest.main()

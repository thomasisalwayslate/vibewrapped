"""The Qwen Code adapter on synthetic chat logs shaped like the real thing.

Run: uv run python -m unittest tests.test_source_qwen
"""

import json
import os
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped.config import Config
from vibewrapped.index import make_ctx, populate
from vibewrapped.sources import qwen

T = "2026-12-09T14:00:{:02d}.000Z"
SID = "3e9a7c51-2b4d-4f6a-9c8e-1d2f3a4b5c6d"
OLD = "7b1c2d3e-4f5a-4b6c-8d7e-9f0a1b2c3d4e"


def rec(n: int, typ: str, sid: str, cwd: str, **more) -> dict:
    return {"uuid": f"{sid[:4]}-{n}", "parentUuid": None, "sessionId": sid, "timestamp": T.format(n), "type": typ,
            "cwd": cwd, "version": "0.23.4", "gitBranch": "main", **more}


def write_jsonl(path: Path, rows: list[dict], torn: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n" + torn, encoding="utf-8")


def fixture(home: Path):
    cwd = str(home / "projects" / "atlas")
    chats = home / ".qwen" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", cwd) / "chats"
    usage = {"promptTokenCount": 900, "candidatesTokenCount": 60, "cachedContentTokenCount": 400,
             "thoughtsTokenCount": 20, "totalTokenCount": 980}
    write_jsonl(chats / f"{SID}.jsonl", [
        rec(0, "user", SID, cwd, provenance="real_user",
            message={"role": "user", "parts": [{"text": "why do the date tests fail?"}]}),
        rec(1, "system", SID, cwd, subtype="ui_telemetry", systemPayload={"uiEvent": {"input_token_count": 900}}),
        rec(2, "assistant", SID, cwd, provenance="assistant_output", model="qwen3-coder-plus", usageMetadata=usage,
            message={"role": "model", "parts": [
                {"text": "thinking about time zones", "thought": True},
                {"text": "Let me run them."},
                {"functionCall": {"id": "c1", "name": "run_shell_command",
                                  "args": {"command": "npm test", "directory": cwd}}},
                {"functionCall": {"id": "c2", "name": "edit", "args": {"file_path": f"{cwd}/src/date.ts"}}},
                {"functionCall": {"id": "c3", "name": "read_file", "args": {"file_path": f"{cwd}/README.md"}}}]}),
        rec(3, "tool_result", SID, cwd, toolCallResult={"callId": "c1", "status": "success"},
            message={"role": "user", "parts": [{"functionResponse": {"id": "c1", "name": "run_shell_command",
                     "response": {"output": "Command: npm test\nOutput: 2 failing\nExit Code: 1"}}}]}),
        rec(4, "tool_result", SID, cwd, toolCallResult={"callId": "c2", "status": "cancelled"},
            message={"role": "user", "parts": [{"functionResponse": {"id": "c2", "name": "edit",
                     "response": {"error": "Tool call cancelled by user."}}}]}),
        rec(5, "user", SID, cwd, subtype="mid_turn_user_message", provenance="real_user",
            systemPayload={"displayText": "the fixtures use UTC"},
            message={"role": "user", "parts": [{"text": "the fixtures use UTC"}]}),
        rec(6, "user", SID, cwd, subtype="notification", provenance="system",
            systemPayload={"displayText": "Background shell finished"},
            message={"role": "user", "parts": [{"text": "<task-notification>done</task-notification>"}]}),
        rec(7, "assistant", SID, cwd, provenance="assistant_output", model="qwen3-coder-plus", usageMetadata=usage,
            message={"role": "model", "parts": [{"text": "The fixtures assume local time."}]}),
        rec(8, "system", SID, cwd, subtype="chat_compression", systemPayload={"info": {}, "compressedHistory": []}),
        rec(9, "system", SID, cwd, subtype="custom_title", systemPayload={"customTitle": "Date test failures"}),
    ], torn='{"uuid": "half", "type": "assistant", "mess')
    write_jsonl(chats / f"{SID}.ledger.jsonl", [{"op": "append", "uuid": "x"}])  # not a conversation
    pixel = str(home / "projects" / "pixel")
    archive = home / ".qwen" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", pixel) / "chats" / "archive"
    write_jsonl(archive / f"{OLD}.jsonl", [
        rec(0, "user", OLD, pixel, message={"role": "user", "parts": [{"text": "add a dark mode toggle"}]}),
        rec(1, "assistant", OLD, pixel, model="qwen3.5-plus",
            message={"role": "model", "parts": [{"text": "Added it."}]}),
    ])
    write_jsonl(archive / "archive-meta.jsonl", [{"op": "archive", "sessionId": OLD}])
    write_jsonl(chats.parent / "subagents" / SID / "agent-explore-7f3c.jsonl", [
        rec(10, "user", SID, cwd, agentId="explore-7f3c", isSidechain=True,
            message={"role": "user", "parts": [{"text": "find every use of Date.now"}]}),
        rec(11, "assistant", SID, cwd, agentId="explore-7f3c", isSidechain=True,
            message={"role": "model", "parts": [{"functionCall": {"id": "g1", "name": "grep_search",
                                                                  "args": {"pattern": "Date\\.now"}}}]}),
        rec(12, "tool_result", SID, cwd, agentId="explore-7f3c", isSidechain=True, toolCallResult={"callId": "g1"},
            message={"role": "user", "parts": [{"functionResponse": {"id": "g1", "response": {"output": "3 matches"}}}]}),
        rec(13, "assistant", SID, cwd, agentId="explore-7f3c", isSidechain=True,
            message={"role": "model", "parts": [{"text": "Three places."}]}),
    ])
    write_jsonl(chats / "0f0f0f0f-0000-4000-8000-000000000000.jsonl", [  # nothing said: skipped
        rec(0, "system", "0f0f0f0f-0000-4000-8000-000000000000", cwd, subtype="session_model")])


class QwenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name) / "home"
        fixture(home)
        env = {k: v for k, v in os.environ.items() if k not in ("QWEN_HOME", "QWEN_RUNTIME_DIR")}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = make_ctx(Config(), home=home)
            results = [r for job in qwen.jobs(ctx) for r in qwen.parse(job)]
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
        ids = {r[0] for r in self.con.execute("SELECT id FROM sessions WHERE source = 'qwen-code'")}
        self.assertEqual(ids, {SID, OLD, f"{SID}:agent-explore-7f3c"})  # the empty one is skipped
        s = self.one("SELECT * FROM sessions WHERE id = ?", SID)
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"], s["client"], s["n_human"], s["kind"]),
                         ("atlas", "Date test failures", "qwen3-coder-plus", "qwen", "qwen-code", 2, "main"))
        self.assertEqual(s["n_compactions"], 1)

    def test_archived_chat(self):
        s = self.one("SELECT project, title, model, n_human FROM sessions WHERE id = ?", OLD)
        self.assertEqual(tuple(s), ("pixel", "add a dark mode toggle", "qwen3.5-plus", 1))

    def test_messages(self):
        rows = self.con.execute("SELECT author, kind, text FROM messages WHERE session_id = ? ORDER BY seq", (SID,))
        by: dict[str, list] = {}
        for r in rows:
            by.setdefault(r["author"], []).append((r["text"], r["kind"]))
        self.assertEqual(by["human"], [("why do the date tests fail?", None), ("the fixtures use UTC", "queued")])
        self.assertEqual([t for t, _ in by["model"]], ["Let me run them.", "The fixtures assume local time."])
        self.assertNotIn("agent", by)  # the background notification is not a message

    def test_tool_calls(self):
        calls = self.con.execute("SELECT tool, command, target, status, denial_kind, exit_code FROM tool_calls "
                                 "WHERE session_id = ? ORDER BY id", (SID,)).fetchall()
        self.assertEqual(tuple(calls[0]), ("run_shell_command", "npm test", None, "failed", None, 1))
        self.assertEqual((calls[1]["status"], calls[1]["denial_kind"]), ("denied", "rejected"))
        self.assertTrue(calls[1]["target"].endswith("src/date.ts"))
        self.assertEqual(calls[2]["status"], "unknown")  # never got a result

    def test_subagent(self):
        sid = f"{SID}:agent-explore-7f3c"
        s = self.one("SELECT kind, parent_id, project, n_human FROM sessions WHERE id = ?", sid)
        self.assertEqual(tuple(s), ("subagent", SID, "atlas", 0))
        self.assertEqual(self.one("SELECT author FROM messages WHERE session_id = ? AND role = 'user'", sid)[0], "agent")
        self.assertEqual(tuple(self.one("SELECT target, status FROM tool_calls WHERE session_id = ?", sid)),
                         ("Date\\.now", "ok"))

    def test_usage(self):
        s = self.one("SELECT tokens_input, tokens_output, tokens_cache_read, tokens_reasoning FROM sessions WHERE id = ?",
                     SID)
        self.assertEqual(tuple(s), (1000, 120, 800, 40))  # input net of cache, telemetry not counted


if __name__ == "__main__":
    unittest.main()

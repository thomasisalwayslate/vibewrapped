"""The Copilot Chat (VS Code) adapter on synthetic chat session files shaped like the real thing.

Run: uv run python -m unittest tests.test_source_copilot_chat
"""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped.config import Config
from vibewrapped.index import make_ctx, populate
from vibewrapped.sources import copilot_chat

MS = 1796720400000  # 2026-12-08T09:00:00Z in epoch milliseconds


def user_dir(home: Path) -> Path:
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User"
    if sys.platform == "win32":
        return home / "AppData" / "Roaming" / "Code" / "User"
    return home / ".config" / "Code" / "User"


def request(rid: str, text: str, sec: int, response: list, **more) -> dict:
    return {"requestId": rid, "timestamp": MS + sec * 1000, "message": {"text": text, "parts": []},
            "variableData": {"variables": []}, "response": response, "responseId": f"response_{rid}",
            "modelId": "copilot/gpt-6.1", "agent": {"id": "github.copilot.editsAgent"},
            "modelState": {"value": 1}, **more}


def write_lines(path: Path, rows: list[dict], torn: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n" + torn, encoding="utf-8")


def fixture(home: Path):
    user = user_dir(home)
    ws = user / "workspaceStorage" / "a1b2c3"
    ws.mkdir(parents=True)
    (ws / "workspace.json").write_text(json.dumps({"folder": (home / "projects" / "atlas").as_uri()}), encoding="utf-8")
    lint = {"kind": "toolInvocationSerialized", "toolId": "run_in_terminal", "toolCallId": "call_1",
            "invocationMessage": "Running `npm run lint`", "isConfirmed": {"type": 4}, "isComplete": True,
            "startedAt": MS + 3000, "completedAt": MS + 7500, "source": {"type": "internal"},
            "toolSpecificData": {"kind": "terminal", "language": "sh",
                                 "commandLine": {"original": "npm run lint"},
                                 "cwd": {"scheme": "file", "path": str(home / "projects" / "atlas")},
                                 "terminalCommandState": {"exitCode": 2, "duration": 4500}}}
    session = {"version": 3, "sessionId": "chat-1", "creationDate": MS, "customTitle": None,
               "initialLocation": "panel", "responderUsername": "GitHub Copilot", "requests": [],
               "pendingRequests": []}
    # The mutation log: the session, then set (1), push (2) and delete (3) entries along a key path.
    write_lines(ws / "chatSessions" / "chat-1.jsonl", [
        {"kind": 0, "v": session},
        {"kind": 2, "k": ["requests"], "v": [request("r1", "fix the lint errors", 1, [{"value": "Looking"}])]},
        {"kind": 2, "k": ["requests", 0, "response"], "v": [lint]},
        {"kind": 1, "k": ["requests", 0, "response"], "v": [
            {"value": "Running the linter."}, lint, {"kind": "thinking", "value": "hmm"},
            {"value": " Lint fails on two files."}]},
        {"kind": 1, "k": ["requests", 0, "result"], "v": {"timings": {"firstProgress": 900, "totalElapsed": 12000},
                                                          "metadata": {"toolCallRounds": [{"toolCalls": [
                                                              {"id": "call_1", "name": "run_in_terminal",
                                                               "arguments": "{\"command\": \"npm run lint\"}"}]}]}}},
        {"kind": 1, "k": ["requests", 0, "modelTotals"], "v": [
            {"model": "gpt-6.1", "inputTokens": 5000, "cachedTokens": 4000, "outputTokens": 300}]},
        {"kind": 1, "k": ["customTitle"], "v": "Lint cleanup"},
        {"kind": 2, "k": ["requests"], "v": [
            request("r2", "only fix src/", 60, [{"value": "Done."}], modelId="copilot/auto", result={
                "metadata": {"resolvedModel": "claude-haiku-5", "promptTokens": 900, "outputTokens": 40}}),
            request("r3", "a request removed again", 90, [])]},
        {"kind": 2, "k": ["requests"], "i": 2},  # cut back to two requests
        {"kind": 3, "k": ["pendingRequests"]},
    ], torn='{"kind": 1, "k": ["customTitle"], "v": "Half wr')
    # an older flat copy of the same session: VS Code reads the .jsonl log first
    (ws / "chatSessions" / "chat-1.json").write_text(json.dumps({
        **session, "sessionId": "stale", "requests": [request("s1", "an old copy", 1, [{"value": "Old."}])]}), encoding="utf-8")
    # before VS Code 1.109: the whole session in one .json file
    (ws / "chatSessions" / "old-2.json").write_text(json.dumps({
        "version": 2, "sessionId": "old-2", "creationDate": MS - 86400000, "computedTitle": "Explain the router",
        "requests": [{"requestId": "o1", "timestamp": MS - 86400000, "message": {"text": "explain the router"},
                      "response": [{"value": "It maps paths"}], "isCanceled": True,
                      "agent": {"id": "github.copilot.default"}}]}), encoding="utf-8")
    write_lines(user / "globalStorage" / "emptyWindowChatSessions" / "empty-3.jsonl", [
        {"kind": 0, "v": {"version": 3, "sessionId": "empty-3", "creationDate": MS,
                          "workingDirectory": (home / "projects" / "pixel").as_uri(),
                          "requests": [request("e1", "what is a monad?", 2, [{"value": "A pattern."}])]}}])
    write_lines(ws / "chatSessions" / "blank-4.jsonl", [{"kind": 0, "v": {**session, "sessionId": "blank-4"}}])


class CopilotChatTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        fixture(cls.home)
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(Path(cls.tmp.name) / "data")}):
            ctx = make_ctx(Config(), home=cls.home)
            results = [r for job in copilot_chat.jobs(ctx) for r in copilot_chat.parse(job)]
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
        ids = [r[0] for r in self.con.execute("SELECT id FROM sessions WHERE source = 'copilot-chat' ORDER BY id")]
        self.assertEqual(ids, ["chat-1", "empty-3", "old-2"])  # no stale flat copy, no empty session
        s = self.one("SELECT * FROM sessions WHERE id = 'chat-1'")
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"], s["client"], s["n_human"]),
                         ("atlas", "Lint cleanup", "gpt-6.1", "github", "vscode", 2))
        self.assertEqual(self.one("SELECT project FROM sessions WHERE id = 'empty-3'")[0], "pixel")
        old = self.one("SELECT project, title, n_human FROM sessions WHERE id = 'old-2'")
        self.assertEqual(tuple(old), ("atlas", "Explain the router", 1))

    def test_replay_gives_the_final_state(self):
        rows = self.con.execute("SELECT author, text FROM messages WHERE session_id = 'chat-1' ORDER BY seq").fetchall()
        self.assertEqual([r["text"] for r in rows if r["author"] == "human"], ["fix the lint errors", "only fix src/"])
        # the later set replaced the first response; thinking is not part of the reply
        self.assertEqual([r["text"] for r in rows if r["author"] == "model"],
                         ["Running the linter. Lint fails on two files.", "Done."])

    def test_tool_call(self):
        c = self.one("SELECT tool, command, status, exit_code, duration_s, timestamp FROM tool_calls "
                     "WHERE session_id = 'chat-1'")
        self.assertEqual(tuple(c), ("run_in_terminal", "npm run lint", "failed", 2, 4.5, "2026-12-08T09:00:03.000Z"))

    def test_usage_and_interrupt(self):
        s = self.one("SELECT tokens_input, tokens_output, tokens_cache_read FROM sessions WHERE id = 'chat-1'")
        self.assertEqual(tuple(s), (1000 + 900, 300 + 40, 4000))
        # copilot/auto: the model that answered is in result.metadata, with older builds' token counts
        u = self.one("SELECT model, input, output FROM usage WHERE session_id = 'chat-1' AND model != 'gpt-6.1'")
        self.assertEqual(tuple(u), ("claude-haiku-5", 900, 40))
        self.assertEqual(self.one("SELECT kind FROM corrections WHERE session_id = 'old-2'")[0], "interrupt")


if __name__ == "__main__":
    unittest.main()

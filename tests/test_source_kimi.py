"""The Kimi Code adapter on synthetic session logs shaped like the real thing: Kimi Code's
~/.kimi-code and the legacy kimi-cli's ~/.kimi.

Run: uv run python -m unittest tests.test_source_kimi
"""

import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from vibewrapped.config import Config
from vibewrapped.index import make_ctx, populate
from vibewrapped.sources import kimi

MS = 1796896800000  # 2026-12-10T10:00:00Z in milliseconds, as Kimi Code writes `time`
SID, OLD, LEGACY = "sess-7a1b2c3d", "sess-0f9e8d7c", "4c5d6e7f-1a2b-4c3d-8e9f-0a1b2c3d4e5f"


def write_jsonl(path: Path, rows: list[dict], torn: str = ""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n" + torn, encoding="utf-8")


def write_json(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def rec(sec: int, typ: str, **payload) -> dict:
    return {"type": typ, "agentId": "main", **payload, "time": MS + sec * 1000}


def loop(sec: int, **event) -> dict:
    return rec(sec, "context.append_loop_event", event=event)


def say(sec: int, role: str, text: str, **more) -> dict:
    return rec(sec, "context.append_message", message={"role": role, "content": [{"type": "text", "text": text}],
                                                       "toolCalls": [], **more})


def code_fixture(home: Path):
    root = home / ".kimi-code"
    cwd = str(home / "projects" / "atlas")
    bucket = root / "sessions" / "wd_atlas_0123456789ab"
    write_jsonl(root / "session_index.jsonl", [
        {"sessionId": SID, "sessionDir": str(bucket / SID), "workDir": cwd},
        {"sessionId": OLD, "sessionDir": str(bucket / OLD), "workDir": cwd}])
    write_json(bucket / SID / "state.json", {"id": SID, "title": "Fix the date parser", "isCustomTitle": True,
                                             "createdAt": MS, "archived": False, "custom": {}})
    usage = {"inputOther": 300, "output": 40, "inputCacheRead": 700, "inputCacheCreation": 50}
    write_jsonl(bucket / SID / "agents" / "main" / "wire.jsonl", [
        {"type": "metadata", "protocol_version": "1.5", "min_protocol_version": "1.5", "created_at": MS},
        rec(0, "profile.bind", thinkingEffort="medium", systemPrompt="You are Kimi.", disallowedTools=[]),
        rec(1, "turn.prompt", input=[{"type": "text", "text": "why does parseDate fail?"}], origin={"kind": "user"}),
        say(1, "user", "why does parseDate fail?", origin="user", id="u1"),
        rec(2, "llm.request", kind="loop", provider="kimi", model="kimi-k2.6", toolSelect=False,
            systemPromptHash="h", toolsHash="h", messageCount=2),
        loop(3, type="step.begin", uuid="st1", turnId="1", step=0),
        loop(4, type="content.part", uuid="p0", stepUuid="st1", part={"type": "think", "think": "hmm"}),
        loop(4, type="content.part", uuid="p1", stepUuid="st1", part={"type": "text", "text": "Running the tests."}),
        loop(5, type="tool.call", uuid="tc1", stepUuid="st1", toolCallId="call-1", name="Bash",
             args={"command": "npm test", "cwd": cwd}),
        loop(8, type="tool.result", parentUuid="tc1", toolCallId="call-1",
             result={"output": "1 failing", "isError": True}),
        loop(9, type="tool.call", uuid="tc2", stepUuid="st1", toolCallId="call-2", name="Write",
             argsRaw=json.dumps({"path": f"{cwd}/src/date.ts", "content": "x"})),
        rec(10, "permission.record_approval_result", turnId=1, toolCallId="call-2", toolName="Write",
            action="write file", result={"decision": "rejected"}),
        loop(10, type="tool.result", parentUuid="tc2", toolCallId="call-2",
             result={"output": "rejected by the user", "isError": True}),
        loop(11, type="step.end", uuid="st1", turnId="1", step=0, usage=usage, model="kimi-k2.6", provider="kimi"),
        rec(11, "usage.record", model="kimi-k2.6", usage=usage, usageScope="turn"),  # a repeat of the step
        say(12, "user", "<system-reminder>plan mode is off</system-reminder>", origin="injection"),
        say(20, "user", "it is the time zone", origin={"kind": "user"}, id="u2"),
        loop(21, type="content.part", uuid="p2", stepUuid="st2", part={"type": "text", "text": "Fixed: parse as UTC."}),
        loop(22, type="step.end", uuid="st2", usage=usage),
        rec(23, "context.apply_compaction", summary="earlier work", compactedCount=4),
        rec(30, "turn.ended", turnId=2, reason="cancelled"),
    ], torn='{"type": "context.append_message", "mess')
    write_jsonl(bucket / SID / "agents" / "agent-0" / "wire.jsonl", [
        {"type": "metadata", "protocol_version": "1.5", "created_at": MS},
        say(13, "user", "list the callers of parseDate", origin="user"),
        loop(14, type="tool.call", uuid="g1", stepUuid="s", toolCallId="g-1", name="Grep", args={"pattern": "parseDate"}),
        loop(15, type="tool.result", parentUuid="g1", toolCallId="g-1", result={"output": "2 files"}),
        loop(16, type="content.part", uuid="g2", stepUuid="s", part={"type": "text", "text": "Two callers."}),
    ])
    # archived, from an older protocol: whole messages instead of loop events
    write_json(bucket / OLD / "state.json", {"title": "Old cleanup", "archived": True, "archivedAt": MS, "custom": {}})
    write_jsonl(bucket / OLD / "agents" / "main" / "wire.jsonl", [
        {"type": "metadata", "protocol_version": "1.1", "created_at": MS},
        rec(0, "config.update", cwd=cwd, profileName="agent"),
        say(1, "user", "remove the dead code"),
        say(5, "assistant", "Removed it.", usage={"inputOther": 100, "output": 10, "inputCacheCreation": 0}),
    ])
    write_json(bucket / "ses_cc1" / "state.json", {"title": "From Claude", "custom": {"imported_from": "claude-code"}})
    write_jsonl(bucket / "ses_cc1" / "agents" / "main" / "wire.jsonl", [say(0, "user", "copied from Claude Code")])
    legacy_dir = home / ".kimi" / "sessions" / hashlib.md5(str(home / "projects" / "pixel").encode()).hexdigest() / LEGACY
    write_json(bucket / "sess-migrated" / "state.json", {"custom": {
        "imported_from_kimi_cli": True, "kimi_cli_source_path": str(legacy_dir), "kimi_cli_session_id": LEGACY}})
    write_jsonl(bucket / "sess-migrated" / "agents" / "main" / "wire.jsonl", [say(0, "user", "export the sprites")])


def legacy_fixture(home: Path):
    root = home / ".kimi"
    pixel = str(home / "projects" / "pixel")
    write_json(root / "kimi.json", {"work_dirs": [{"path": pixel, "kaos": "local", "last_session_id": LEGACY}]})
    d = root / "sessions" / hashlib.md5(pixel.encode()).hexdigest() / LEGACY
    t = 1796900400.0  # seconds, as kimi-cli writes `timestamp`

    def ev(sec: int, typ: str, payload: dict) -> dict:
        return {"timestamp": t + sec, "message": {"type": typ, "payload": payload}}

    write_json(d / "state.json", {"version": 1, "custom_title": "Sprite export", "archived": False})
    write_jsonl(d / "wire.jsonl", [
        {"type": "metadata", "protocol_version": "1.10"},
        ev(0, "TurnBegin", {"user_input": [{"type": "text", "text": "export the sprites"}]}),
        ev(1, "StepBegin", {"n": 1}),
        ev(2, "ContentPart", {"type": "think", "think": "png or webp", "encrypted": None}),
        ev(3, "ContentPart", {"type": "text", "text": "Exporting now."}),
        ev(4, "ToolCall", {"type": "function", "id": "tc-1", "function": {
            "name": "Shell", "arguments": json.dumps({"command": "rm -rf build"})}}),
        ev(4, "ApprovalRequest", {"id": "ap-1", "tool_call_id": "tc-1", "sender": "Shell", "action": "run command",
                                  "description": "rm -rf build"}),
        ev(6, "ApprovalResponse", {"request_id": "ap-1", "response": "reject"}),
        ev(6, "ToolResult", {"tool_call_id": "tc-1", "return_value": {"is_error": True, "output": "",
                                                                       "message": "rejected", "display": []}}),
        ev(7, "StatusUpdate", {"context_tokens": 5000, "message_id": "m-1", "token_usage": {
            "input_other": 200, "output": 30, "input_cache_read": 1000, "input_cache_creation": 0}}),
        ev(9, "SteerInput", {"user_input": "keep the build folder"}),
        ev(10, "ContentPart", {"type": "text", "text": "Kept it."}),
        ev(11, "CompactionBegin", {}),
        ev(11, "CompactionEnd", {}),
    ])
    write_jsonl(d / "subagents" / "coder-1" / "wire.jsonl", [
        ev(5, "TurnBegin", {"user_input": "resize the icons"}),
        ev(6, "ContentPart", {"type": "text", "text": "Resized."}),
    ])
    write_jsonl(d.parent / "0a0a0a0a-0000-4000-8000-000000000000.jsonl", [  # oldest layout, no times: left out
        {"role": "user", "content": "hello"}])


class KimiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name) / "home"
        code_fixture(home)
        legacy_fixture(home)
        env = {k: v for k, v in os.environ.items() if k not in ("KIMI_CODE_HOME", "KIMI_SHARE_DIR")}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = make_ctx(Config(), home=home)
            results = [r for job in kimi.jobs(ctx) for r in kimi.parse(job)]
        cls.con = sqlite3.connect(":memory:")
        cls.con.row_factory = sqlite3.Row
        populate(cls.con, Config(), results=results)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()

    def by_author(self, sid: str) -> dict:
        by: dict[str, list] = {}
        for r in self.con.execute("SELECT author, text FROM messages WHERE session_id = ? ORDER BY seq", (sid,)):
            by.setdefault(r["author"], []).append(r["text"])
        return by

    def test_sessions(self):
        ids = {r[0] for r in self.con.execute("SELECT id FROM sessions WHERE source = 'kimi'")}
        # the Claude Code import and the copy of a kimi-cli session that still exists are left out
        self.assertEqual(ids, {SID, f"{SID}:agent-0", OLD, LEGACY, f"{LEGACY}:coder-1"})
        s = self.one("SELECT * FROM sessions WHERE id = ?", SID)
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"], s["client"], s["n_human"]),
                         ("atlas", "Fix the date parser", "kimi-k2.6", "kimi", "kimi-code", 2))
        self.assertEqual(s["n_compactions"], 1)
        self.assertEqual(self.one("SELECT kind FROM corrections WHERE session_id = ?", SID)[0], "interrupt")

    def test_archived(self):
        s = self.one("SELECT project, title, n_human, n_assistant, tokens_input FROM sessions WHERE id = ?", OLD)
        self.assertEqual(tuple(s), ("atlas", "Old cleanup", 1, 1, 100))

    def test_messages(self):
        by = self.by_author(SID)
        self.assertEqual(by["human"], ["why does parseDate fail?", "it is the time zone"])  # not the injected reminder
        self.assertEqual(by["model"], ["Running the tests.", "Fixed: parse as UTC."])
        self.assertEqual(self.by_author(f"{SID}:agent-0")["agent"], ["list the callers of parseDate"])

    def test_tool_calls(self):
        calls = self.con.execute("SELECT tool, command, target, status, denial_kind, duration_s FROM tool_calls "
                                 "WHERE session_id = ? ORDER BY id", (SID,)).fetchall()
        self.assertEqual(tuple(calls[0]), ("Bash", "npm test", None, "failed", None, 3.0))
        self.assertEqual((calls[1]["tool"], calls[1]["status"], calls[1]["denial_kind"]), ("Write", "denied", "rejected"))
        self.assertTrue(calls[1]["target"].endswith("src/date.ts"))
        sub = self.one("SELECT target, status FROM tool_calls WHERE session_id = ?", f"{SID}:agent-0")
        self.assertEqual(tuple(sub), ("parseDate", "ok"))

    def test_usage(self):
        s = self.one("SELECT tokens_input, tokens_output, tokens_cache_read, tokens_cache_write FROM sessions "
                     "WHERE id = ?", SID)
        self.assertEqual(tuple(s), (600, 80, 1400, 100))  # two steps; usage.record not counted again

    def test_legacy(self):
        s = self.one("SELECT * FROM sessions WHERE id = ?", LEGACY)
        self.assertEqual((s["project"], s["title"], s["provider"], s["client"], s["n_human"], s["n_compactions"]),
                         ("pixel", "Sprite export", "moonshot", "kimi-cli", 2, 1))
        self.assertEqual((s["tokens_input"], s["tokens_output"], s["tokens_cache_read"]), (200, 30, 1000))
        self.assertEqual(self.by_author(LEGACY)["model"], ["Exporting now.", "Kept it."])
        call = self.one("SELECT tool, command, status FROM tool_calls WHERE session_id = ?", LEGACY)
        self.assertEqual(tuple(call), ("Shell", "rm -rf build", "denied"))
        sub = self.one("SELECT kind, parent_id, project FROM sessions WHERE id = ?", f"{LEGACY}:coder-1")
        self.assertEqual(tuple(sub), ("subagent", LEGACY, "pixel"))
        self.assertEqual(self.by_author(f"{LEGACY}:coder-1")["agent"], ["resize the icons"])


if __name__ == "__main__":
    unittest.main()

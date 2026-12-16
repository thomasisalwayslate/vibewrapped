"""The Goose adapter on a small synthetic sessions.db shaped like goose's own schema.

Run: uv run python -m unittest tests.test_source_goose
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
from vibewrapped.sources import goose


def goose_fixture(home: Path):
    db = home / ".local" / "share" / "goose" / "sessions" / "sessions.db"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE sessions (id TEXT PRIMARY KEY, name TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
            user_set_name BOOLEAN DEFAULT FALSE, session_type TEXT NOT NULL DEFAULT 'user', working_dir TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            input_tokens INTEGER, output_tokens INTEGER, accumulated_input_tokens INTEGER,
            accumulated_output_tokens INTEGER, accumulated_cache_read_tokens INTEGER, accumulated_cost REAL,
            provider_name TEXT, model_config_json TEXT, archived_at TIMESTAMP, parent_session_id TEXT);
        CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, message_id TEXT, session_id TEXT NOT NULL,
            role TEXT NOT NULL, content_json TEXT NOT NULL, created_timestamp INTEGER NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP, tokens INTEGER, metadata_json TEXT);
        CREATE TABLE usage_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL,
            created_timestamp INTEGER NOT NULL, model TEXT, input_tokens INTEGER, output_tokens INTEGER,
            total_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, cost REAL,
            cost_source TEXT, is_compaction INTEGER DEFAULT 0);
    """)
    model = json.dumps({"model_name": "claude-sonnet-5", "temperature": None, "toolshim": False})
    con.execute("INSERT INTO sessions (id, name, session_type, working_dir, created_at, provider_name, model_config_json,"
                " archived_at) VALUES ('20261206_1', 'Fix flaky test', 'user', ?, '2026-12-06 09:00:00', 'anthropic', ?,"
                " '2026-12-07 09:00:00')", (str(home / "code" / "kiln"), model))
    con.execute("INSERT INTO sessions (id, name, session_type, working_dir, created_at, parent_session_id)"
                " VALUES ('20261206_2', 'helper', 'sub_agent', ?, '2026-12-06 09:01:00', '20261206_1')",
                (str(home / "code" / "kiln"),))
    con.execute("INSERT INTO sessions (id, working_dir, created_at) VALUES ('20261206_3', '/tmp', '2026-12-06 10:00:00')")
    t = 1796547600  # 2026-12-06 09:00:00 UTC
    visible = {"userVisible": True, "agentVisible": True}
    inference = {**visible, "inference": {"provider": "anthropic", "requestedModel": "claude-sonnet-5"}}
    rows = [
        ("20261206_1", "user", [{"type": "text", "text": "the date test fails on mondays"}], t, visible),
        ("20261206_1", "assistant", [
            {"type": "text", "text": "Let me run it."},
            {"type": "toolRequest", "id": "call_1", "toolCall": {"status": "success", "value": {
                "name": "developer__shell", "arguments": {"command": "cargo test dates"}}}},
            {"type": "toolRequest", "id": "call_2", "toolCall": {"status": "success", "value": {
                "name": "developer__edit", "arguments": {"path": "src/dates.rs", "before": "a", "after": "b"}}}},
        ], t + 5, inference),
        ("20261206_1", "user", [
            {"type": "toolResponse", "id": "call_1", "toolResult": {"status": "success", "value": {
                "content": [{"type": "text", "text": "1 failed"}], "isError": True,
                "structuredContent": {"stdout": "1 failed", "stderr": "", "exit_code": 101}}}},
            {"type": "toolResponse", "id": "call_2", "toolResult": {"status": "success", "value": {
                "content": [{"type": "text", "text": "The user has declined to run this tool."}], "isError": False}}},
        ], t + 9, {"userVisible": False, "agentVisible": True}),
        ("20261206_1", "user", [{"type": "text", "text": "use a fixed clock instead"}], t + 30, {**visible, "steer": True}),
        ("20261206_1", "user", [{"type": "text", "text": "Earlier we talked about dates."}], t + 40,
         {"userVisible": False, "agentVisible": True, "compactionSummary": True}),
        ("20261206_1", "assistant", [{"type": "text", "text": "Done: the test pins the clock."}], t + 60, inference),
        ("20261206_2", "user", [{"type": "text", "text": "list the date helpers"}], t + 61, visible),
        ("20261206_2", "assistant", [{"type": "text", "text": "There are three."}], t + 65, visible),
    ]
    for sid, role, content, ts, meta in rows:
        con.execute("INSERT INTO messages (session_id, role, content_json, created_timestamp, metadata_json)"
                    " VALUES (?, ?, ?, ?, ?)", (sid, role, json.dumps(content), ts, json.dumps(meta)))
    con.execute("INSERT INTO usage_ledger (session_id, created_timestamp, model, input_tokens, output_tokens,"
                " cache_read_tokens, cache_write_tokens, cost) VALUES ('20261206_1', ?, 'claude-sonnet-5', 1500, 90,"
                " 1000, 200, 0.01)", (t + 5,))
    con.execute("UPDATE sessions SET accumulated_input_tokens = 400, accumulated_output_tokens = 30,"
                " accumulated_cache_read_tokens = 100 WHERE id = '20261206_2'")
    con.commit()
    con.close()


class Goose(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name) / "home"
        (home / "code" / "kiln").mkdir(parents=True)
        goose_fixture(home)
        env = {k: v for k, v in os.environ.items() if k != "GOOSE_PATH_ROOT"}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = make_ctx(Config(), home=home)
            results = [r for job in goose.jobs(ctx) for r in goose.parse(job)]
        cls.con = sqlite3.connect(":memory:")
        cls.con.row_factory = sqlite3.Row
        populate(cls.con, Config(), results=results)

    @classmethod
    def tearDownClass(cls):
        cls.con.close()
        cls.tmp.cleanup()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()

    def test_session(self):
        s = self.one("SELECT * FROM sessions WHERE id = '20261206_1'")
        self.assertEqual((s["source"], s["project"], s["title"], s["model"], s["provider"], s["kind"], s["n_human"]),
                         ("goose", "kiln", "Fix flaky test", "claude-sonnet-5", "anthropic", "main", 2))
        self.assertEqual((s["client"], s["compacted"]), ("goose", 1))
        self.assertIsNone(self.one("SELECT id FROM sessions WHERE id = '20261206_3'"))  # no messages

    def test_messages(self):
        rows = self.con.execute("SELECT author, kind, text FROM messages WHERE session_id = '20261206_1' ORDER BY seq")
        self.assertEqual([tuple(r) for r in rows], [
            ("human", None, "the date test fails on mondays"), ("model", None, "Let me run it."),
            ("human", "queued", "use a fixed clock instead"), ("model", None, "Done: the test pins the clock.")])
        sub = self.one("SELECT kind, parent_id, n_human FROM sessions WHERE id = '20261206_2'")
        self.assertEqual(tuple(sub), ("subagent", "20261206_1", 0))
        self.assertEqual(self.one("SELECT author FROM messages WHERE session_id = '20261206_2' AND role = 'user'")[0], "agent")

    def test_tool_calls(self):
        rows = self.con.execute("SELECT tool, status, exit_code, command, target FROM tool_calls"
                                " WHERE session_id = '20261206_1' ORDER BY rowid")
        self.assertEqual([tuple(r) for r in rows], [
            ("developer__shell", "failed", 101, "cargo test dates", None),
            ("developer__edit", "denied", None, None, "src/dates.rs")])

    def test_usage(self):
        s = self.one("SELECT tokens_input, tokens_cache_read, tokens_cache_write, tokens_output FROM sessions"
                     " WHERE id = '20261206_1'")
        self.assertEqual(tuple(s), (300, 1000, 200, 90))  # goose counts cache inside input
        sub = self.one("SELECT tokens_input, tokens_cache_read, tokens_output FROM sessions WHERE id = '20261206_2'")
        self.assertEqual(tuple(sub), (300, 100, 30))  # no ledger rows: the session totals


if __name__ == "__main__":
    unittest.main()

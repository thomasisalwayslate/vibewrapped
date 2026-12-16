"""The Hermes Agent adapter on a small synthetic state.db shaped like Hermes's own schema.

Run: uv run python -m unittest tests.test_source_hermes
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
from vibewrapped.sources import hermes

SCHEMA = """
    CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT NOT NULL, model TEXT, model_config TEXT,
        parent_session_id TEXT, started_at REAL NOT NULL, ended_at REAL, end_reason TEXT, input_tokens INTEGER DEFAULT 0,
        output_tokens INTEGER DEFAULT 0, cache_read_tokens INTEGER DEFAULT 0, cache_write_tokens INTEGER DEFAULT 0,
        reasoning_tokens INTEGER DEFAULT 0, cwd TEXT, billing_provider TEXT, estimated_cost_usd REAL,
        actual_cost_usd REAL, title TEXT, archived INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL,
        content TEXT, tool_call_id TEXT, tool_calls TEXT, tool_name TEXT, timestamp REAL NOT NULL, token_count INTEGER,
        finish_reason TEXT, observed INTEGER DEFAULT 0, _compressed_summary INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 1, compacted INTEGER NOT NULL DEFAULT 0, display_kind TEXT, message_uid TEXT);
    CREATE TABLE session_model_usage (session_id TEXT NOT NULL, model TEXT NOT NULL,
        billing_provider TEXT NOT NULL DEFAULT '', billing_base_url TEXT NOT NULL DEFAULT '',
        billing_mode TEXT NOT NULL DEFAULT '', task TEXT NOT NULL DEFAULT '', api_call_count INTEGER NOT NULL DEFAULT 0,
        input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
        cache_read_tokens INTEGER NOT NULL DEFAULT 0, cache_write_tokens INTEGER NOT NULL DEFAULT 0,
        reasoning_tokens INTEGER NOT NULL DEFAULT 0, estimated_cost_usd REAL NOT NULL DEFAULT 0,
        actual_cost_usd REAL NOT NULL DEFAULT 0, first_seen REAL, last_seen REAL,
        PRIMARY KEY (session_id, model, billing_provider, billing_base_url, billing_mode, task));
"""


def hermes_fixture(home: Path):
    db = home / ".hermes" / "state.db"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.executescript(SCHEMA)
    t = 1796637600.0  # 2026-12-07 10:00:00 UTC
    cwd = str(home / "code" / "lantern")
    model = "anthropic/claude-sonnet-5"
    con.executemany("INSERT INTO sessions (id, source, model, model_config, parent_session_id, started_at, ended_at,"
                    " end_reason, cwd, billing_provider, title, archived, input_tokens, output_tokens)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'openrouter', ?, ?, ?, ?)", [
                        ("20261207_100000_a1", "cli", model, "{}", None, t, t + 100, "compression", cwd, "Night mode",
                         1, 0, 0),
                        # a compression continuation: still yours, and it opens with copies of the parent's rows
                        ("20261207_100200_b2", "cli", model, "{}", "20261207_100000_a1", t + 120, t + 200, None, cwd,
                         "Night mode #2", 0, 50, 5),
                        ("20261207_100030_c3", "cli", model, json.dumps({"_delegate_from": "20261207_100000_a1"}),
                         "20261207_100000_a1", t + 30, t + 40, None, cwd, None, 0, 0, 0),
                        ("20261207_110000_d4", "telegram", model, "{}", None, t + 3600, None, None, None, None, 0, 0, 0),
                    ])
    calls = [{"id": "call_1", "type": "function", "function": {"name": "terminal",
                                                               "arguments": json.dumps({"command": "npm run lint"})}},
             {"id": "call_2", "type": "function", "function": {"name": "read_file",
                                                               "arguments": json.dumps({"path": "src/theme.css"})}},
             {"id": "call_3", "type": "function", "function": {"name": "terminal",
                                                               "arguments": json.dumps({"command": "rm -rf dist"})}}]
    a, b, c = "20261207_100000_a1", "20261207_100200_b2", "20261207_100030_c3"
    rows = [
        (a, "user", "add a night mode toggle", None, None, t + 1, 0, 0, 1, 0, None, "u1"),
        (a, "assistant", "I'll check the styles first.", None, json.dumps(calls), t + 5, 0, 0, 1, 0, None, "u2"),
        (a, "tool", json.dumps({"output": "2 problems", "exit_code": 1, "error": None}), "call_1", None, t + 8,
         0, 0, 1, 0, None, "u3"),
        (a, "tool", "body { color: black }", "call_2", None, t + 9, 0, 0, 1, 0, None, "u4"),
        (a, "tool", json.dumps({"output": "", "exit_code": -1, "error": "Command denied: delete.", "status": "blocked"}),
         "call_3", None, t + 10, 0, 0, 1, 0, None, "u5"),
        (a, "user", "scrap that, wrong idea", None, None, t + 20, 0, 0, 0, 0, None, "u6"),  # rewound
        (a, "user", "[CONTEXT] memory for the model", None, None, t + 21, 0, 0, 1, 0, "hidden", "u7"),
        (a, "user", "someone else in the group", None, None, t + 22, 1, 0, 1, 0, None, "u8"),
        (b, "user", "Summary of the earlier turns.", None, None, t + 120, 0, 1, 1, 0, None, "u9"),
        (b, "user", "add a night mode toggle", None, None, t + 1, 0, 0, 1, 0, None, "u1"),  # copy of the parent's
        (b, "user", "now make it follow the system setting", None, None, t + 130, 0, 0, 1, 0, None, "u10"),
        (b, "assistant", "Done, it reads prefers-color-scheme.", None, None, t + 150, 0, 0, 1, 0, None, "u11"),
        (c, "user", "find every hard-coded color", None, None, t + 31, 0, 0, 1, 0, None, "u12"),
        (c, "assistant", "Found four.", None, None, t + 35, 0, 0, 1, 0, None, "u13"),
    ]
    con.executemany("INSERT INTO messages (session_id, role, content, tool_call_id, tool_calls, timestamp, observed,"
                    " _compressed_summary, active, compacted, display_kind, message_uid)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.execute("INSERT INTO session_model_usage (session_id, model, billing_provider, input_tokens, output_tokens,"
                " cache_read_tokens, cache_write_tokens, reasoning_tokens, actual_cost_usd, first_seen, last_seen)"
                " VALUES (?, ?, 'openrouter', 400, 120, 3000, 500, 20, 0.02, ?, ?)", (a, model, t + 5, t + 100))
    con.commit()
    con.close()


class Hermes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name) / "home"
        (home / "code" / "lantern").mkdir(parents=True)
        hermes_fixture(home)
        env = {k: v for k, v in os.environ.items() if k != "HERMES_HOME"}
        with mock.patch.dict(os.environ, env, clear=True):
            ctx = make_ctx(Config(), home=home)
            results = [r for job in hermes.jobs(ctx) for r in hermes.parse(job)]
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
        s = self.one("SELECT * FROM sessions WHERE id = '20261207_100000_a1'")  # archived, and still read
        self.assertEqual((s["source"], s["project"], s["title"], s["model"], s["provider"], s["kind"], s["n_human"]),
                         ("hermes", "lantern", "Night mode", "anthropic/claude-sonnet-5", "openrouter", "main", 1))
        self.assertEqual(s["client"], "hermes-cli")
        b = self.one("SELECT kind, parent_id, n_human, compacted FROM sessions WHERE id = '20261207_100200_b2'")
        self.assertEqual(tuple(b), ("main", "20261207_100000_a1", 1, 1))
        self.assertEqual(self.one("SELECT kind FROM sessions WHERE id = '20261207_100030_c3'")[0], "subagent")
        self.assertIsNone(self.one("SELECT id FROM sessions WHERE id = '20261207_110000_d4'"))  # no messages

    def test_messages(self):
        mine = [r[0] for r in self.con.execute("SELECT text FROM messages WHERE author = 'human' ORDER BY timestamp")]
        self.assertEqual(mine, ["add a night mode toggle", "now make it follow the system setting"])
        self.assertEqual(self.one("SELECT author FROM messages WHERE session_id = '20261207_100030_c3' AND role = 'user'")[0],
                         "agent")
        said = [r[0] for r in self.con.execute("SELECT text FROM messages WHERE author = 'model' ORDER BY timestamp")]
        self.assertEqual(said, ["I'll check the styles first.", "Found four.", "Done, it reads prefers-color-scheme."])

    def test_tool_calls(self):
        rows = self.con.execute("SELECT tool, status, exit_code, command, target FROM tool_calls ORDER BY rowid")
        self.assertEqual([tuple(r) for r in rows], [
            ("terminal", "failed", 1, "npm run lint", None),
            ("read_file", "ok", None, None, "src/theme.css"),
            ("terminal", "denied", -1, "rm -rf dist", None)])

    def test_usage(self):
        s = self.one("SELECT tokens_input, tokens_cache_read, tokens_cache_write, tokens_output, tokens_reasoning,"
                     " cost_usd FROM sessions WHERE id = '20261207_100000_a1'")
        self.assertEqual(tuple(s), (400, 3000, 500, 120, 20, 0.02))
        b = self.one("SELECT tokens_input, tokens_output FROM sessions WHERE id = '20261207_100200_b2'")
        self.assertEqual(tuple(b), (50, 5))  # no per-model rows: the session's totals


if __name__ == "__main__":
    unittest.main()

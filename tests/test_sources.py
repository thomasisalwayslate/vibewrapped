"""Each source adapter on a small synthetic log shaped like the real thing.

Run: uv run python -m unittest discover tests
"""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from vibewrapped.config import Config
from vibewrapped.index import build


def write_jsonl(path: Path, rows: list[dict]):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def claude_fixture(home: Path):
    cwd = str(home / "projects" / "atlas")
    t = "2026-12-01T10:00:{:02d}.000Z"
    usage = {"input_tokens": 10, "output_tokens": 50, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 200}
    rows = [
        {"type": "user", "timestamp": t.format(0), "cwd": cwd, "message": {"role": "user", "content": "add a login page"}},
        # one API response logged as two lines with the same message id: usage must count once
        {"type": "assistant", "timestamp": t.format(5), "cwd": cwd, "message": {
            "id": "msg_1", "model": "claude-opus-5-5", "usage": usage, "content": [{"type": "text", "text": "On it."}]}},
        {"type": "assistant", "timestamp": t.format(6), "cwd": cwd, "message": {
            "id": "msg_1", "model": "claude-opus-5-5", "usage": usage,
            "content": [{"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "npm test"}}]}},
        {"type": "user", "timestamp": t.format(9), "cwd": cwd, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu1", "is_error": True, "content": "Exit code 1\nfailed"}]}},
        {"type": "user", "timestamp": t.format(20), "cwd": cwd,
         "message": {"role": "user", "content": "no, don't add a dependency for that"}},
        {"type": "system", "subtype": "compact_boundary", "timestamp": t.format(30)},
        {"type": "assistant", "timestamp": t.format(40), "isApiErrorMessage": True, "error": "rate_limit",
         "message": {"model": "<synthetic>", "content": [{"type": "text", "text": "You've hit your session limit · resets 6pm"}]}},
        {"type": "user", "timestamp": t.format(50), "message": {"role": "user", "content": "[Request interrupted by user]"}},
        {"type": "user", "timestamp": t.format(55), "message": {"role": "user", "content": "wrong file, use the other one"}},
        {"type": "custom-title", "customTitle": "Login page"},
    ]
    write_jsonl(home / ".claude" / "projects" / "-x-atlas" / "c1.jsonl", rows)
    # What Claude Code logs outside normal turns: messages typed while it works, and question-card answers.
    t = "2026-12-01T11:00:{:02d}.000Z"

    def queued(sec, prompt, mode="prompt", origin="human", **more):
        att = {"type": "queued_command", "prompt": prompt, "commandMode": mode, "timestamp": t.format(sec), **more}
        if origin:
            att["origin"] = {"kind": origin}
        return {"type": "attachment", "timestamp": t.format(sec), "cwd": cwd, "attachment": att}

    card = {"questions": [{"question": "Which palette?", "header": "Palette", "multiSelect": False,
                           "options": [{"label": "Calm", "description": "soft"}, {"label": "Loud", "description": "bright"}]}],
            "answers": {"Which palette?": "Calm", "Which logo?": "the ring, but more organic"}}
    write_jsonl(home / ".claude" / "projects" / "-x-atlas" / "c2.jsonl", [
        {"type": "user", "timestamp": t.format(0), "cwd": cwd, "message": {"role": "user", "content": "design the landing page"}},
        {"type": "assistant", "timestamp": t.format(2), "cwd": cwd, "message": {
            "id": "msg_2", "model": "claude-opus-5-5", "content": [
                {"type": "text", "text": "Two questions first."},
                {"type": "tool_use", "id": "tu2", "name": "AskUserQuestion", "input": {"questions": card["questions"]}}]}},
        queued(4, "go ahead with the launcher idea"),
        queued(5, "<task-notification>agent finished</task-notification>", mode="task-notification", origin="task-notification"),
        queued(6, "<ci-monitor-event>checks passed</ci-monitor-event>", origin=None),
        queued(7, "another session says hello", origin="peer"),
        queued(8, [{"type": "text", "text": "leave the 202 number out"}, {"type": "image", "source": {}}], humanTurn=True),
        {"type": "user", "timestamp": t.format(9), "cwd": cwd, "message": {"role": "user", "content": "leave the 202 number out"}},
        {"type": "user", "timestamp": t.format(12), "cwd": cwd, "toolUseResult": card, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu2",
             "content": 'Your questions have been answered: "Which palette?"="Calm". You can now continue.'}]}},
        {"type": "user", "timestamp": t.format(15), "cwd": cwd, "message": {"role": "user", "content": (
            "<command-name>/model</command-name>\n<command-args>opus</command-args>")}},
        {"type": "user", "timestamp": t.format(20), "cwd": cwd, "message": {"role": "user", "content": (
            "use this as the brief <pasted_content name=\"gpt.txt\">" + "The pitch is teach every AI. " * 40 + "</pasted_content>")}},
        {"type": "user", "timestamp": t.format(30), "cwd": cwd, "message": {"role": "user", "content": "x" * 30_000 + " needle-at-the-end"}},
    ])
    write_jsonl(home / ".claude" / "history.jsonl", [
        {"sessionId": "c1", "display": "add a login page", "timestamp": 1764583200000, "project": cwd},
        {"sessionId": "old", "display": "an old prompt", "timestamp": 1764000000000, "project": cwd},
    ])


def codex_fixture(home: Path):
    t = "2026-12-02T09:00:{:02d}.000Z"

    def tc(sec, total, cached, out, weekly):
        return {"type": "event_msg", "timestamp": t.format(sec), "payload": {
            "type": "token_count",
            "info": {"total_token_usage": {"input_tokens": total - out, "cached_input_tokens": cached,
                                           "output_tokens": out, "reasoning_output_tokens": 0, "total_tokens": total}},
            "rate_limits": {"primary": {"used_percent": 40.0, "window_minutes": 300, "resets_at": 1796397610},
                            "secondary": {"used_percent": weekly, "window_minutes": 10080, "resets_at": 1796912192},
                            "rate_limit_reached_type": None}}}

    rows = [
        {"type": "session_meta", "timestamp": t.format(0), "payload": {
            "id": "11111111-2222-3333-4444-555555555555", "cwd": str(home / "code" / "garden"),
            "originator": "codex_cli_rs", "model_provider": "openai"}},
        {"type": "turn_context", "timestamp": t.format(1), "payload": {"model": "gpt-6.1"}},
        {"type": "event_msg", "timestamp": t.format(2), "payload": {"type": "item_completed", "item": {
            "type": "UserMessage", "content": [{"type": "text", "text": "why is the build red?"}]}}},
        {"type": "event_msg", "timestamp": t.format(3), "payload": {"type": "item_completed", "item": {
            "type": "CommandExecution", "command": ["bash", "-lc", "cargo build"], "exit_code": 101,
            "status": "failed", "duration": {"secs": 2, "nanos": 0}}}},
        tc(4, 1000, 600, 100, 99.0),
        {"type": "event_msg", "timestamp": t.format(5), "payload": {"type": "item_completed", "item": {
            "type": "AgentMessage", "content": [{"type": "text", "text": "A missing feature flag."}]}}},
        tc(6, 1500, 900, 150, 100.0),
        tc(7, 1500, 900, 150, 100.0),  # repeated record: no extra tokens
    ]
    write_jsonl(home / ".codex" / "sessions" / "2026" / "12" / "02" /
                "rollout-2026-12-02T09-00-00-11111111-2222-3333-4444-555555555555.jsonl", rows)


def opencode_fixture(home: Path):
    db = home / ".local" / "share" / "opencode" / "opencode.db"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE session (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, directory TEXT, title TEXT,
                              time_created INTEGER, time_updated INTEGER);
        CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT);
        CREATE TABLE part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, time_created INTEGER,
                           time_updated INTEGER, data TEXT);
    """)
    base = 1764666000000
    con.execute("INSERT INTO session VALUES ('ses_1', 'p', NULL, ?, 'Local model test', ?, ?)",
                (str(home / "code" / "pixel"), base, base))
    msgs = [
        ("m1", base, {"role": "user", "time": {"created": base}, "model": {"providerID": "ollama", "modelID": "qwen3:14b"}}),
        ("m2", base + 5000, {"role": "assistant", "time": {"created": base + 5000, "completed": base + 9000},
                             "providerID": "ollama", "modelID": "qwen3:14b", "cost": 0,
                             "tokens": {"input": 300, "output": 80, "reasoning": 0, "cache": {"read": 0, "write": 0}}}),
        ("m3", base + 60000, {"role": "user", "time": {"created": base + 60000}}),
        ("m4", base + 61000, {"role": "assistant", "time": {"created": base + 61000}, "providerID": "openai",
                              "modelID": "gpt-6.1", "tokens": {}, "error": {
                                  "name": "APIError", "data": {"message": "The usage limit has been reached", "statusCode": 429}}}),
    ]
    for mid, ts, data in msgs:
        con.execute("INSERT INTO message VALUES (?, 'ses_1', ?, ?, ?)", (mid, ts, ts, json.dumps(data)))
    parts = [
        ("p1", "m1", {"type": "text", "text": "explain what a mutex is"}),
        ("p2", "m2", {"type": "text", "text": "A mutex is a lock."}),
        ("p3", "m2", {"type": "tool", "tool": "bash", "state": {"status": "completed", "input": {"command": "go test ./..."},
                                                                "metadata": {"exit": 1}, "time": {"start": base + 6000, "end": base + 8000}}}),
        ("p4", "m3", {"type": "text", "text": "try again"}),
        ("p5", "m3", {"type": "text", "text": "injected context", "synthetic": True}),
    ]
    for pid, mid, data in parts:
        con.execute("INSERT INTO part VALUES (?, ?, 'ses_1', 0, 0, ?)", (pid, mid, json.dumps(data)))
    con.commit()
    con.close()


def ollama_fixture(home: Path):
    db = home / "Library" / "Application Support" / "Ollama" / "db.sqlite"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.executescript("""
        CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL DEFAULT '', created_at TIMESTAMP);
        CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL, role TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '', thinking TEXT NOT NULL DEFAULT '', model_name TEXT, created_at TIMESTAMP);
        CREATE TABLE tool_calls (id INTEGER PRIMARY KEY AUTOINCREMENT, message_id INTEGER NOT NULL, type TEXT NOT NULL,
            function_name TEXT NOT NULL, function_arguments TEXT NOT NULL, function_result TEXT);
        INSERT INTO chats VALUES ('chat-1', 'Recipe ideas', '2026-12-03 18:00:00');
        INSERT INTO messages (chat_id, role, content, model_name, created_at) VALUES
            ('chat-1', 'user', 'what can i cook with leeks?', NULL, '2026-12-03 18:00:01'),
            ('chat-1', 'assistant', 'Leek soup.', 'llama4:16b', '2026-12-03 18:00:09');
        INSERT INTO tool_calls (message_id, type, function_name, function_arguments, function_result)
            VALUES (2, 'function', 'web_search', '{"query": "leek recipes"}', 'ok');
    """)
    con.commit()
    con.close()


def lmstudio_fixture(home: Path):
    p = home / ".lmstudio" / "conversations" / "1764700000000.conversation.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"name": "Haiku", "createdAt": 1764700000000, "lastUsedModel": {"identifier": "gemma-4-12b"},
                             "messages": [
                                 {"versions": [{"type": "singleStep", "role": "user", "content": [{"type": "text", "text": "a haiku about rain"}]}],
                                  "currentlySelected": 0},
                                 {"versions": [{"type": "multiStep", "role": "assistant", "steps": [
                                     {"type": "contentBlock", "content": [{"type": "text", "text": "Soft rain on the roof"}],
                                      "genInfo": {"indexedModelIdentifier": "gemma-4-12b",
                                                  "stats": {"promptTokensCount": 12, "predictedTokensCount": 9}}}]}],
                                  "currentlySelected": 0}]}))


def cursor_fixture(home: Path):
    user = home / "Library" / "Application Support" / "Cursor" / "User"
    ws = user / "workspaceStorage" / "w1" / "workspace.json"
    ws.parent.mkdir(parents=True)
    ws.write_text(json.dumps({"folder": (home / "projects" / "orbit").as_uri()}))
    db = user / "globalStorage" / "state.vscdb"
    db.parent.mkdir(parents=True)
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE cursorDiskKV (key TEXT UNIQUE ON CONFLICT REPLACE, value BLOB)")
    t = "2026-12-05T14:00:{:02d}.000Z"
    composer = {"composerId": "cur-1", "name": "Sticky navbar", "createdAt": 1796479200000,
                "workspaceIdentifier": {"id": "w1"}, "modelConfig": {"modelName": "default"},
                "fullConversationHeadersOnly": [{"bubbleId": b, "type": 1 if b in ("b1", "b4") else 2}
                                                for b in ("b1", "b2", "b3", "b4")]}
    bubbles = {
        "b1": {"type": 1, "text": "make the navbar sticky", "createdAt": t.format(0)},
        "b2": {"type": 2, "text": "", "createdAt": t.format(4), "modelInfo": {"modelName": "claude-5-sonnet"},
               "tokenCount": {"inputTokens": 1200, "outputTokens": 300},
               "toolFormerData": {"name": "run_terminal_command_v2", "status": "completed",
                                  "params": json.dumps({"command": "npm run build"}),
                                  "result": json.dumps({"output": "error", "rejected": False, "exitCode": 1})}},
        "b3": {"type": 2, "text": "Done, it sticks now.", "createdAt": t.format(9)},
        "b4": {"type": 1, "text": "no, only on mobile", "createdAt": t.format(30)},
    }
    con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", ("composerData:cur-1", json.dumps(composer)))
    for b, v in bubbles.items():
        con.execute("INSERT INTO cursorDiskKV VALUES (?, ?)", (f"bubbleId:cur-1:{b}", json.dumps(v)))
    con.commit()
    con.close()


def gemini_fixture(home: Path):
    import hashlib

    t = "2026-12-06T08:00:{:02d}.000Z"
    proj = home / ".gemini" / "tmp" / "atlas"
    (proj / "chats").mkdir(parents=True)
    (proj / ".project_root").write_text(str(home / "projects" / "atlas"))
    write_jsonl(proj / "chats" / "session-2026-12-06T08-00-gem00001.jsonl", [
        {"sessionId": "gem-1", "projectHash": "x", "startTime": t.format(0), "kind": "main"},
        {"id": "m1", "timestamp": t.format(1), "type": "user", "content": [{"text": "why does the test fail?"}]},
        {"id": "m2", "timestamp": t.format(5), "type": "gemini", "content": "", "model": "gemini-3-pro",
         "tokens": {"input": 500, "output": 40, "cached": 200, "thoughts": 10, "total": 550},
         "toolCalls": [{"id": "t1", "name": "run_shell_command", "args": {"command": "pytest -q"},
                        "status": "success", "timestamp": t.format(6)}]},
        {"$patch": {"id": "m2", "content": "A typo in the fixture.", "toolCalls": [
            {"id": "t1", "result": [{"functionResponse": {"response": {"output": "Command: pytest -q\nExit Code: 1"}}}]}]}},
        {"id": "m3", "timestamp": t.format(8), "type": "user", "content": "the wrong question"},
        {"$rewindTo": "m3"},
        {"id": "m4", "timestamp": t.format(9), "type": "error", "content": "[API Error: 429 RESOURCE_EXHAUSTED]"},
        {"id": "m5", "timestamp": t.format(20), "type": "user", "content": "fix it then"},
    ])
    # an older version: the folder is the path's hash, and the session one JSON object
    pixel = home / "projects" / "pixel"
    pixel.mkdir(parents=True, exist_ok=True)
    old = home / ".gemini" / "tmp" / hashlib.sha256(str(pixel).encode()).hexdigest() / "chats" / "session-old.json"
    old.parent.mkdir(parents=True)
    old.write_text(json.dumps({"sessionId": "gem-old", "projectHash": "y", "messages": [
        {"id": "a", "timestamp": "2026-11-20T10:00:00Z", "type": "user", "content": "hello"},
        {"id": "b", "timestamp": "2026-11-20T10:00:04Z", "type": "gemini", "content": "Hi.", "model": "gemini-2.5-pro"}]}))


class Sources(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name) / "home"
        (cls.home / "code" / "garden" / ".git").mkdir(parents=True)
        claude_fixture(cls.home)
        codex_fixture(cls.home)
        opencode_fixture(cls.home)
        ollama_fixture(cls.home)
        lmstudio_fixture(cls.home)
        cursor_fixture(cls.home)
        gemini_fixture(cls.home)
        imports = Path(cls.tmp.name) / "data" / "vibewrapped" / "imports"
        write_jsonl(imports / "mine.jsonl", [
            {"session": "s1", "role": "user", "text": "summarize this paper", "timestamp": "2026-12-04T08:00:00Z",
             "source": "my-script", "project": "thesis"},
            {"session": "s1", "role": "assistant", "text": "It argues…", "timestamp": "2026-12-04T08:00:05Z",
             "model": "phi-5", "provider": "lmstudio", "tokens_in": 900, "tokens_out": 120},
        ])
        import os

        cls._old_xdg = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = str(Path(cls.tmp.name) / "data")
        cls.db = Path(cls.tmp.name) / "index.db"
        cls.info = build(cls.db, Config(), home=cls.home, workers=1, quiet=True)
        cls.con = sqlite3.connect(cls.db)
        cls.con.row_factory = sqlite3.Row

    @classmethod
    def tearDownClass(cls):
        import os

        cls.con.close()
        if cls._old_xdg is None:
            os.environ.pop("XDG_DATA_HOME", None)
        else:
            os.environ["XDG_DATA_HOME"] = cls._old_xdg
        cls.tmp.cleanup()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()

    def test_claude_retention_note(self):
        from vibewrapped.index import make_ctx
        from vibewrapped.sources import claude_code

        ctx = make_ctx(Config(), home=self.home)
        settings = self.home / ".claude" / "settings.json"
        self.assertIn("30 days", claude_code.retention_note(ctx) or "")
        settings.write_text('{"cleanupPeriodDays": 3650}')
        try:
            self.assertIsNone(claude_code.retention_note(ctx))
        finally:
            settings.unlink()

    def test_every_source_indexed(self):
        got = {r[0] for r in self.con.execute("SELECT DISTINCT source FROM sessions")}
        self.assertEqual(got, {"claude-code", "codex", "opencode", "cursor", "gemini", "ollama", "lmstudio", "my-script"})

    def test_claude(self):
        s = self.one("SELECT * FROM sessions WHERE id = 'c1'")
        self.assertEqual((s["project"], s["title"], s["model"], s["provider"]), ("atlas", "Login page", "claude-opus-5-5", "anthropic"))
        self.assertEqual((s["tokens_input"], s["tokens_output"], s["tokens_cache_read"]), (10, 50, 1000))  # counted once
        self.assertEqual(s["n_compactions"], 1)
        self.assertEqual(self.one("SELECT status, exit_code, command_head FROM tool_calls WHERE session_id = 'c1'")[:],
                         ("failed", 1, "npm test"))
        hit = self.one("SELECT kind, window FROM limits WHERE session_id = 'c1' AND kind = 'hit'")
        self.assertEqual(tuple(hit), ("hit", "5h"))
        kinds = [r[0] for r in self.con.execute("SELECT kind FROM corrections WHERE session_id = 'c1' ORDER BY id")]
        self.assertEqual(kinds, ["pushback", "interrupt"])
        interrupt = self.one("SELECT text FROM corrections WHERE kind = 'interrupt'")
        self.assertEqual(interrupt[0], "wrong file, use the other one")  # the explanation typed after stopping
        # history.jsonl adds sessions whose transcript is gone, not ones already indexed
        self.assertEqual(self.one("SELECT count(*) FROM sessions WHERE id IN ('c1', 'old')")[0], 2)
        self.assertEqual(self.one("SELECT client FROM sessions WHERE id = 'old'")[0], "history-only")

    def test_claude_outside_turns(self):
        rows = self.con.execute("SELECT author, kind, pasted, text FROM messages WHERE session_id = 'c2' ORDER BY seq").fetchall()
        mine = [(r["kind"], r["text"]) for r in rows if r["author"] == "human"]
        # typed while the AI was working: kept, once, and never the notifications that arrive the same way
        self.assertEqual([t for k, t in mine if k == "queued"], ["go ahead with the launcher idea", "leave the 202 number out"])
        self.assertFalse([r for r in rows if "task-notification" in r["text"] or "ci-monitor" in r["text"] or "hello" in r["text"]])
        # a question-card answer is the person's choice: searchable, but not typed words and not pushback
        answer = [t for k, t in mine if k == "answer"]
        self.assertEqual(answer, ["Q: Which palette?\nA: Calm\n\nQ: Which logo?\nA: the ring, but more organic"])
        # a slash command talks to the tool: kept and searchable, but not a prompt
        self.assertEqual([t for k, t in mine if k == "command"], ["/model opus"])
        self.assertEqual(self.one("SELECT n_human FROM sessions WHERE id = 'c2'")[0], len(mine) - 2)
        pasted = [r for r in rows if "pasted_content" in r["text"]][0]
        self.assertGreater(pasted["pasted"], 1000)
        self.assertEqual(sum(r["pasted"] for r in rows if r["kind"] == "queued"), 0)
        long = [r for r in rows if r["text"].startswith("xxx")][0]  # long messages are kept whole
        self.assertTrue(long["text"].endswith("needle-at-the-end"))
        hit = self.con.execute("SELECT count(*) FROM messages_fts WHERE messages_fts MATCH '\"needle-at-the-end\"'").fetchone()[0]
        self.assertEqual(hit, 1)

    def test_a_tool_call_knows_the_message_it_follows(self):
        said = {r["seq"]: r["text"] for r in self.con.execute("SELECT seq, text FROM messages WHERE session_id = 'c1'")}
        call = self.one("SELECT after_seq, command FROM tool_calls WHERE session_id = 'c1'")
        self.assertEqual((said[call["after_seq"]], call["command"]), ("On it.", "npm test"))
        # its result came back after two more messages were typed: it still belongs to the message that made it
        card = self.one("SELECT after_seq FROM tool_calls WHERE session_id = 'c2' AND tool = 'AskUserQuestion'")
        said = {r["seq"]: r["text"] for r in self.con.execute("SELECT seq, text FROM messages WHERE session_id = 'c2'")}
        self.assertEqual(said[card["after_seq"]], "Two questions first.")
        self.assertGreater(self.one("SELECT max(seq) FROM messages WHERE session_id = 'c2' AND kind = 'queued'")[0],
                           card["after_seq"])
        from vibewrapped import insights

        self.con.row_factory = sqlite3.Row
        talk = insights.conversation(self.con, "c1", 1, 1, 1)
        self.assertEqual([(c["after_seq"], c["after_ref"], c["status"]) for c in talk["tool_calls"]],
                         [(1, talk["messages"][1]["ref"], "failed")])
        self.assertNotIn("Exit code", json.dumps(talk["tool_calls"]))  # what a tool printed is never stored

    def test_what_was_found_is_recorded(self):
        got = {r["source"]: r for r in self.con.execute("SELECT * FROM sources")}
        self.assertEqual({r["state"] for r in got.values()}, {"read"})
        self.assertEqual(got["claude-code"]["sessions"], 3)  # two transcripts, and one known only from history
        self.assertEqual((got["claude-code"]["files"], got["claude-code"]["unread"]), (2, 0))
        self.assertEqual(got["import"]["sessions"], 1)  # an import names its own source: it is counted where it was read
        self.assertIn(str(self.home / ".claude" / "projects"), got["claude-code"]["locations"])
        self.assertEqual(self.one("SELECT count(*) FROM unread")[0], 0)

    def test_codex(self):
        s = self.one("SELECT * FROM sessions WHERE source = 'codex'")
        self.assertEqual((s["project"], s["model"], s["kind"]), ("garden", "gpt-6.1", "main"))  # project from git root
        self.assertEqual(s["tokens_input"] + s["tokens_cache_read"] + s["tokens_output"], 1500)
        self.assertEqual(s["tokens_cache_read"], 900)
        self.assertEqual(self.one("SELECT status, command_head FROM tool_calls WHERE session_id = ?", s["id"])[:],
                         ("failed", "cargo build"))
        weekly = self.con.execute("SELECT kind, used_percent FROM limits WHERE session_id = ? AND window = 'weekly'"
                                  " ORDER BY id", (s["id"],)).fetchall()
        self.assertEqual([tuple(r) for r in weekly], [("sample", 99.0), ("sample", 100.0), ("hit", None)])

    def test_opencode(self):
        s = self.one("SELECT * FROM sessions WHERE source = 'opencode'")
        self.assertEqual((s["project"], s["title"], s["n_human"]), ("pixel", "Local model test", 2))
        self.assertEqual(self.one("SELECT provider, input, output FROM usage WHERE session_id = 'ses_1'")[:], ("ollama", 300, 80))
        self.assertEqual(self.one("SELECT status FROM tool_calls WHERE session_id = 'ses_1'")[0], "failed")  # exit 1
        self.assertEqual(self.one("SELECT kind, window FROM limits WHERE session_id = 'ses_1'")[:], ("hit", "usage"))
        texts = [r[0] for r in self.con.execute("SELECT text FROM messages WHERE session_id = 'ses_1' AND role = 'user'")]
        self.assertNotIn("injected context", " ".join(texts))

    def test_cursor(self):
        s = self.one("SELECT * FROM sessions WHERE id = 'cur-1'")
        self.assertEqual((s["project"], s["title"], s["model"], s["n_human"]), ("orbit", "Sticky navbar", "claude-5-sonnet", 2))
        self.assertEqual((s["tokens_input"], s["tokens_output"]), (1200, 300))
        self.assertEqual(self.one("SELECT status, exit_code, command_head FROM tool_calls WHERE session_id = 'cur-1'")[:],
                         ("failed", 1, "npm run"))
        self.assertEqual(self.one("SELECT kind FROM corrections WHERE session_id = 'cur-1'")[0], "pushback")

    def test_gemini(self):
        s = self.one("SELECT * FROM sessions WHERE id = 'gem-1'")
        self.assertEqual((s["project"], s["model"], s["provider"], s["n_human"]), ("atlas", "gemini-3-pro", "google", 2))
        self.assertEqual((s["tokens_input"], s["tokens_cache_read"], s["tokens_output"], s["tokens_reasoning"]),
                         (300, 200, 40, 10))
        self.assertEqual(self.one("SELECT status, exit_code FROM tool_calls WHERE session_id = 'gem-1'")[:], ("failed", 1))
        self.assertEqual(self.one("SELECT kind FROM limits WHERE session_id = 'gem-1'")[0], "hit")
        texts = [r[0] for r in self.con.execute("SELECT text FROM messages WHERE session_id = 'gem-1' ORDER BY seq")]
        self.assertIn("A typo in the fixture.", texts)  # the patched reply
        self.assertNotIn("the wrong question", texts)  # rewound away
        self.assertEqual(self.one("SELECT project FROM sessions WHERE id = 'gem-old'")[0], "pixel")  # from the path hash

    def test_ollama_lmstudio_import(self):
        s = self.one("SELECT * FROM sessions WHERE source = 'ollama'")
        self.assertEqual((s["title"], s["model"], s["n_human"], s["n_tool_calls"]), ("Recipe ideas", "llama4:16b", 1, 1))
        s = self.one("SELECT * FROM sessions WHERE source = 'lmstudio'")
        self.assertEqual((s["title"], s["model"], s["tokens_input"], s["tokens_output"]), ("Haiku", "gemma-4-12b", 12, 9))
        s = self.one("SELECT * FROM sessions WHERE source = 'my-script'")
        self.assertEqual((s["project"], s["provider"], s["tokens_input"]), ("thesis", "lmstudio", 900))

    def test_human_time_view(self):
        n = self.one("SELECT count(*) FROM human_time")[0]
        self.assertEqual(n, self.one("SELECT count(*) FROM messages m JOIN sessions s ON s.id = m.session_id "
                                     "WHERE m.author = 'human' AND s.kind = 'main' AND m.timestamp IS NOT NULL")[0])

    def test_search_index(self):
        rows = self.con.execute("SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'mutex'").fetchall()
        self.assertTrue(rows)

    def test_search_filters_and_sources(self):
        from datetime import date

        from vibewrapped import insights

        def find(q, **kw):
            return insights.search(self.con, q, 20, "all", scope=insights.Scope(self.con, today=date(2026, 12, 5), **kw))

        self.assertEqual({r["project"] for r in find("page", days=None)}, {"atlas"})
        self.assertFalse(find("page", days=None, project="garden"))  # a project filter filters
        self.assertFalse(find("page", days=None, source="codex"))
        self.assertTrue(find("page", days=10))
        self.assertFalse(find("page", days=2))  # ...and so does a period: atlas was 1 December
        self.assertEqual([r["kind"] for r in find("launcher", days=None)], ["queued"])
        # words that were pasted are found, and marked as not the person's own
        self.assertEqual([r["in_pasted"] for r in find("pitch", days=None)], [True])
        self.assertEqual([r["in_pasted"] for r in find("brief", days=None)], [False])
        self.assertEqual([r["kind"] for r in find("organic", days=None)], ["answer"])

        newest = insights.recent(insights.Scope(self.con, days=None, today=date(2026, 12, 5)), 3)
        self.assertEqual(len(newest), 3)
        self.assertEqual(newest, sorted(newest, key=lambda r: r["ended_at"], reverse=True))
        only = insights.recent(insights.Scope(self.con, days=None, project="atlas", today=date(2026, 12, 5)))
        self.assertLessEqual({"c1", "c2"}, {r["session_id"] for r in only})
        self.assertEqual({r["project"] for r in only}, {"atlas"})
        self.assertEqual(insights.find_session(self.con, "11111111-2222"), "11111111-2222-3333-4444-555555555555")
        self.assertIsNone(insights.find_session(self.con, "c"))  # too short, and not just one

    def test_friction_points_at_its_messages(self):
        from datetime import date

        from vibewrapped import insights

        fr = insights.friction(insights.Scope(self.con, days=None, today=date(2026, 12, 5)))
        quotes = [q for t in fr["themes"] for q in t["quotes"]]
        self.assertTrue(quotes)
        for q in quotes:  # every example can be read where it was said
            got = self.one("SELECT text FROM messages WHERE session_id = ? AND seq = ?", q["session_id"], q["seq"])
            self.assertIn(q["text"].rstrip("…")[:40], " ".join(got[0].split()))
        self.assertNotIn("rule_candidates", fr)


if __name__ == "__main__":
    unittest.main()


class References(unittest.TestCase):
    """A reference names one message for good: it survives a rebuild and a change in what is read around it,
    and when it can no longer be matched it says so instead of opening another message."""

    def build(self, rows):
        from vibewrapped import insights

        home = Path(self.tmp.name) / "home"
        write_jsonl(home / ".claude" / "projects" / "-x-atlas" / "r1.jsonl", rows)
        db = Path(self.tmp.name) / "index.db"
        build(db, Config(), home=home, workers=1, quiet=True)
        con = sqlite3.connect(db)
        self.addCleanup(con.close)
        got = {r[0]: r[1:] for r in con.execute("SELECT text, ref, seq, ref_from, author, author_from FROM messages"
                                                " WHERE session_id = 'r1'")}
        return con, got, insights

    def setUp(self):
        from unittest import mock

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(Path(self.tmp.name) / "data")})
        env.start()
        self.addCleanup(env.stop)
        t = "2026-12-01T10:00:{:02d}.000Z"
        cwd = "/x/atlas"
        self.rows = [
            {"type": "user", "uuid": "u-1", "timestamp": t.format(0), "cwd": cwd,
             "message": {"role": "user", "content": "add a login page"}},
            {"type": "assistant", "uuid": "a-1", "timestamp": t.format(5), "cwd": cwd, "message": {
                "id": "msg_1", "model": "claude-opus-5-5", "content": [{"type": "text", "text": "On it."}]}},
            {"type": "user", "uuid": "u-2", "timestamp": t.format(20), "cwd": cwd,
             "message": {"role": "user", "content": "keep it on one screen"}},
            {"type": "user", "timestamp": t.format(30), "cwd": cwd, "message": {"role": "user", "content": "no id on this one"}},
            {"type": "user", "uuid": "u-3", "timestamp": t.format(40), "cwd": cwd, "message": {
                "role": "user", "content": "<task-notification>agent finished</task-notification>"}},
            {"type": "attachment", "uuid": "q-1", "timestamp": t.format(50), "cwd": cwd, "attachment": {
                "type": "queued_command", "prompt": "and make it dark", "commandMode": "prompt", "timestamp": t.format(50)}},
        ]
        self.extra = {"type": "user", "uuid": "u-0", "timestamp": "2026-12-01T09:59:00.000Z", "cwd": cwd,
                      "message": {"role": "user", "content": "read earlier than before"}}

    def test_a_reference_outlives_a_rebuild_and_a_shift(self):
        con, first, insights = self.build(self.rows)
        self.assertEqual(first["keep it on one screen"][2], "source")  # the tool's own id
        self.assertEqual(first["no id on this one"][2], "time")  # none given: when it was said, and by whom
        self.assertEqual(len({v[0] for v in first.values()}), len(first))
        _, again, _ = self.build(self.rows)
        self.assertEqual(first, again)
        # more is read before it (a newer parser, a longer log): its position moves, its reference does not
        con, moved, insights = self.build([self.extra, *self.rows])
        for text, (ref, seq, *_) in first.items():
            self.assertEqual(moved[text][0], ref)
            self.assertEqual(moved[text][1], seq + 1)
            self.assertEqual(insights.find_message(con, "r1", ref), (seq + 1, None))
        ref = first["keep it on one screen"][0]
        self.assertEqual(insights.find_message(con, "r1", ref[:6])[0], moved["keep it on one screen"][1])
        self.assertEqual(insights.find_message(con, "r1", "2"), (2, None))  # a position still works

    def test_a_reference_never_opens_another_message(self):
        con, first, insights = self.build(self.rows)
        gone = first["keep it on one screen"][0]
        con, now, insights = self.build([r for r in self.rows if r.get("uuid") != "u-2"])
        at, why = insights.find_message(con, "r1", gone)
        self.assertIsNone(at)
        self.assertIn("No message", why)
        self.assertEqual(insights.find_message(con, "r1", "m")[0], None)  # too little to name one message
        self.assertIn("More than one", insights.find_message(con, "r1", "m")[1])
        self.assertIsNone(insights.find_message(con, "r1", "99")[0])
        self.assertIn("no message 99", insights.find_message(con, "r1", "99")[1])
        self.assertEqual(insights.find_message(con, "r1", None), (None, None))

    def test_who_wrote_it_says_how_it_is_known(self):
        _, got, _ = self.build(self.rows)
        self.assertEqual(got["add a login page"][3:], ("human", "source"))
        self.assertEqual(got["On it."][3:], ("model", "source"))
        # nothing in the log names the sender: the wording, or the lack of a sender, is what decided
        self.assertEqual(got["<task-notification>agent finished</task-notification>"][3:], ("agent", "inferred"))
        self.assertEqual(got["and make it dark"][3:], ("human", "inferred"))

    def test_same_words_at_the_same_moment_stay_apart(self):
        from vibewrapped.core import REF_RX, set_refs

        said = [{"role": "user", "text": "ok", "timestamp": None} for _ in range(3)]
        said.append({"role": "user", "text": "ok", "timestamp": "2026-12-01T10:00:00Z"})
        said.append({"role": "user", "text": "ok", "timestamp": "2026-12-01T10:00:00Z"})
        set_refs(said)
        self.assertEqual(len({m["ref"] for m in said}), 5)
        self.assertTrue(all(REF_RX.match(m["ref"]) for m in said))
        self.assertEqual([m["ref_from"] for m in said], ["text", "text", "text", "time", "time"])


class Unreadable(unittest.TestCase):
    """A log that is there and cannot be read is said, by name. It does not stop the build, and it is not the
    same as a tool whose folder is not there at all."""

    def test_unread_missing_and_off_are_told_apart(self):
        from unittest import mock

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(Path(tmp.name) / "data")})
        env.start()
        self.addCleanup(env.stop)
        home = Path(tmp.name) / "home"
        logs = home / ".claude" / "projects" / "-x-atlas"
        write_jsonl(logs / "good.jsonl", [{"type": "user", "uuid": "u-1", "timestamp": "2026-12-01T10:00:00.000Z",
                                           "cwd": "/x/atlas", "message": {"role": "user", "content": "add a login page"}}])
        (logs / "broken.jsonl").mkdir()  # named like a log, and cannot be opened as one
        lmstudio_fixture(home)
        chat = next((home / ".lmstudio").rglob("*.conversation.json"))
        chat.write_text("{ not json")
        db = Path(tmp.name) / "index.db"
        info = build(db, Config(disabled=["ollama"]), home=home, workers=1, quiet=True)
        con = sqlite3.connect(db)
        self.addCleanup(con.close)
        con.row_factory = sqlite3.Row
        got = {r["source"]: r for r in con.execute("SELECT * FROM sources")}
        self.assertEqual((got["claude-code"]["state"], got["claude-code"]["sessions"], got["claude-code"]["unread"]),
                         ("read", 1, 1))
        self.assertEqual(got["lmstudio"]["state"], "unreadable")  # everything it has could not be read
        self.assertEqual(got["codex"]["state"], "missing")  # nothing where it keeps its logs
        self.assertEqual(got["ollama"]["state"], "off")
        lost = {Path(r["path"]).name: r for r in con.execute("SELECT * FROM unread")}
        self.assertEqual(set(lost), {"broken.jsonl", chat.name})
        self.assertEqual(lost["broken.jsonl"]["source"], "claude-code")
        self.assertTrue(lost["broken.jsonl"]["problem"])
        self.assertEqual(info["unread_files"], "2")
        self.assertEqual(con.execute("SELECT count(*) FROM sessions").fetchone()[0], 1)


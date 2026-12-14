"""Kept conversations: what is written is what was read, and an index built from it is the same index.

Run: uv run python -m unittest discover tests
"""

import copy
import gzip
import json
import os
import sqlite3
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_sources import (
    claude_fixture,
    codex_fixture,
    cursor_fixture,
    gemini_fixture,
    lmstudio_fixture,
    ollama_fixture,
    opencode_fixture,
    write_jsonl,
)

from vibewrapped import kept
from vibewrapped.config import Config
from vibewrapped.demo import demo_results
from vibewrapped.index import build, make_ctx
from vibewrapped.sources import all_sources


def parsed(home: Path) -> list[dict]:
    """Every conversation every adapter reads from the fixtures, as the build gets them."""
    ctx = make_ctx(Config(), home=home)
    out = []
    for mod in all_sources():
        seen = set()
        for job in mod.jobs(ctx):
            for res in mod.parse(job):
                out.append(res)
                seen.add(res["session"]["id"])
        if hasattr(mod, "finalize"):
            out += mod.finalize(ctx, seen)
    return out


def dump(db: Path) -> dict:
    """Everything in an index, table by table, without the lines that say when it was built."""
    con = sqlite3.connect(db)
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'messages_fts%'")]
        out = {t: con.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall() for t in tables}
        out["build_info"] = [r for r in out["build_info"] if r[0] not in ("built_at", "seconds", "secrets_redacted")]
        out["fts"] = con.execute("SELECT rowid FROM messages_fts WHERE messages_fts MATCH 'the OR a OR login' ORDER BY 1").fetchall()
        return out
    finally:
        con.close()


class Kept(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        env = mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(Path(cls.tmp.name) / "data")})
        env.start()
        cls.addClassCleanup(env.stop)
        home = Path(cls.tmp.name) / "home"
        (home / "code" / "garden" / ".git").mkdir(parents=True)
        for make in (claude_fixture, codex_fixture, opencode_fixture, ollama_fixture, lmstudio_fixture, cursor_fixture,
                     gemini_fixture):
            make(home)
        write_jsonl(Path(cls.tmp.name) / "data" / "vibewrapped" / "imports" / "mine.jsonl", [
            {"session": "s1", "id": "a1", "role": "user", "text": "summarize this paper", "timestamp": "2026-12-04T08:00:00Z",
             "source": "my-script", "project": "thesis"},
            {"session": "s1", "role": "assistant", "text": "It argues…", "timestamp": "2026-12-04T08:00:05Z",
             "model": "phi-5", "provider": "lmstudio", "tokens_in": 900, "tokens_out": 120}])
        cls.results = parsed(home) + demo_results()
        cls.where = Path(cls.tmp.name) / "kept"
        cls.heads = [kept.write(cls.where, copy.deepcopy(r)) for r in cls.results]

    def test_what_is_read_back_is_what_was_read(self):
        self.assertGreater(len(self.results), 400)
        self.assertEqual({r["session"]["source"] for r in self.results} >= {
            "claude-code", "codex", "opencode", "cursor", "gemini", "ollama", "lmstudio", "my-script"}, True)
        kinds = set()
        for res in self.results:
            r = res["session"]
            back = kept.load(kept.path_of(self.where, r["source"], r["id"]))
            want = {k: v for k, v in res.items() if k != "stats"}
            back.pop("stats")
            self.assertEqual(back, json.loads(json.dumps(want)), r["id"])
            self.assertEqual(back, want, r["id"])  # and nothing in it needed JSON to change its type
            kinds |= {c["kind"] for c in res["corrections"]} | {m["kind"] for m in res["messages"]}
        # the round trip was tried on every kind of thing a conversation can hold
        self.assertEqual(kinds >= {"pushback", "interrupt", "queued", "answer", None}, True)
        self.assertTrue(any(m["pasted"] for res in self.results for m in res["messages"]))
        self.assertTrue(any(res["tool_calls"] and res["usage"] and res["limits"] for res in self.results))

    def test_an_index_rebuilt_from_kept_files_is_the_same_index(self):
        live, again = Path(self.tmp.name) / "live.db", Path(self.tmp.name) / "again.db"
        build(live, Config(), results=copy.deepcopy(self.results), quiet=True)
        build(again, Config(), quiet=True, results=[
            kept.load(kept.path_of(self.where, r["session"]["source"], r["session"]["id"])) for r in self.results])
        a, b = dump(live), dump(again)
        self.assertEqual(set(a), set(b))
        for table in a:
            self.assertEqual(a[table], b[table], table)
        self.assertGreater(len(a["messages"]), 3000)
        self.assertGreater(len(a["corrections"]), 50)

    def test_nothing_concluded_is_stored(self):
        res = next(r for r in self.results if any(c["kind"] == "pushback" for c in r["corrections"]))
        rec = kept.record(res)
        self.assertFalse([c for c in rec["corrections"] if c["kind"] == "pushback"])
        self.assertFalse([c for c in rec["corrections"] if c["theme"]])
        pasted = kept.record(next(r for r in self.results if any(m["pasted"] for m in r["messages"])))
        self.assertFalse([m for m in pasted["messages"] if "pasted" in m])
        self.assertNotIn("n_human", rec["session"])
        self.assertIn("add a login page", json.dumps(kept.record(self.results[0])))  # your words are what is kept
        self.assertEqual(kept.digest(rec), kept.digest(kept.record(copy.deepcopy(res))))  # the same every time
        self.assertEqual(kept.header(res)["digest"], kept.digest(rec))
        self.assertEqual(len(res["messages"]), kept.header(res)["messages"])

    @unittest.skipIf(sys.platform.startswith("win"), "file modes are a POSIX thing")
    def test_only_you_can_read_them(self):
        self.assertEqual(stat.S_IMODE(self.where.stat().st_mode), 0o700)
        modes = {stat.S_IMODE(f.stat().st_mode) for f in self.where.iterdir()}
        self.assertEqual(modes, {0o600})
        self.assertFalse([f for f in self.where.iterdir() if not f.name.endswith(".json.gz")])  # no half-written files

    def test_a_file_it_cannot_read_is_reported_and_left_alone(self):
        where = Path(self.tmp.name) / "odd"
        res = self.results[0]
        head = kept.write(where, copy.deepcopy(res))
        good = kept.path_of(where, head["source"], head["id"])
        newer = where / (kept.key("claude-code", "from-the-future") + ".json.gz")
        with gzip.open(newer, "wb") as fh:
            fh.write((json.dumps({"format": kept.FORMAT + 1, "app": "9.0.0", "source": "claude-code",
                                  "id": "from-the-future"}) + "\n{}\n").encode())
        cut = where / (kept.key("codex", "cut-short") + ".json.gz")
        cut.write_bytes(good.read_bytes()[:40])
        other = where / (kept.key("codex", "renamed") + ".json.gz")
        other.write_bytes(good.read_bytes())
        before = {f.name: f.read_bytes() for f in where.iterdir()}
        heads, bad = kept.headers(where)
        self.assertEqual(list(heads.values())[0]["id"], head["id"])
        self.assertEqual(len(heads), 1)
        why = {Path(b["path"]).name: b["problem"] for b in bad}
        self.assertEqual(set(why), {newer.name, cut.name, other.name})
        self.assertIn("Update vibewrapped", why[newer.name])
        with self.assertRaises(kept.Unreadable):
            kept.load(newer)
        self.assertEqual(before, {f.name: f.read_bytes() for f in where.iterdir()})  # nothing deleted, nothing rewritten
        # a file changed behind its back is refused, not half-believed
        with gzip.open(good, "rb") as fh:
            first, second = fh.readline(), fh.readline()
        with gzip.open(good, "wb") as fh:
            fh.write(first + second.replace(b"add a login page", b"add a logout page"))
        if b"add a login page" in second:
            with self.assertRaises(kept.Unreadable):
                kept.load(good)

    def test_remove_and_size(self):
        where = Path(self.tmp.name) / "few"
        heads = [kept.write(where, copy.deepcopy(r)) for r in self.results[:3]]
        n, size = kept.size(where)
        self.assertEqual(n, 3)
        self.assertGreater(size, 0)
        self.assertTrue(kept.remove(where, heads[0]["source"], heads[0]["id"]))
        self.assertFalse(kept.remove(where, heads[0]["source"], heads[0]["id"]))
        self.assertEqual(kept.size(where)[0], 2)
        self.assertEqual(os.listdir(Path(self.tmp.name) / "nowhere") if (Path(self.tmp.name) / "nowhere").exists() else [], [])
        self.assertEqual(kept.headers(Path(self.tmp.name) / "nowhere"), ({}, []))

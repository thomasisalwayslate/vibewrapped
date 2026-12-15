"""Builds the SQLite index from every source adapter.

Sources are only read. The database is written to a temporary file and renamed over the old one
at the end, so a failed build leaves the previous index intact. Rebuilding from scratch keeps
the code simple and the index always consistent with your logs.
"""

from __future__ import annotations

import contextlib
import importlib
import os
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from . import kept
from .config import Config, data_dir, keep_private
from .core import iso, unread
from .history import History, lock
from .sources import Ctx, all_sources

SCHEMA_VERSION = "8"  # 8: messages say when they are a copy (copied), and slash commands are kind 'command'.
# An index with another number is rebuilt.

SCHEMA = """
CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL,            -- claude-code | codex | opencode | ollama | lmstudio | <import source>
  kind TEXT NOT NULL,              -- main (you drove it) | subagent | review | delegated
  parent_id TEXT,
  project TEXT,                    -- folder / repository name, NULL if none
  project_source TEXT,             -- cwd | inferred (from paths the tools touched) | import
  cwd TEXT,
  title TEXT,
  model TEXT,                      -- most used model
  provider TEXT,                   -- anthropic | openai | ollama | lmstudio | ...
  client TEXT,                     -- app or entrypoint that ran it
  started_at TEXT,                 -- ISO-8601 UTC
  ended_at TEXT,
  active_minutes REAL,             -- time the session was busy (gaps over 10 min not counted)
  n_human INTEGER,                 -- prompts you typed here (not answers, slash commands or copies)
  n_assistant INTEGER,
  n_messages INTEGER,
  n_tool_calls INTEGER,
  compacted INTEGER NOT NULL DEFAULT 0,
  n_compactions INTEGER NOT NULL DEFAULT 0,
  tokens_input INTEGER, tokens_output INTEGER, tokens_cache_read INTEGER,
  tokens_cache_write INTEGER, tokens_reasoning INTEGER,
  cost_usd REAL,                   -- only where the tool records it (OpenCode, imports)
  source_path TEXT,                -- the log file, for reading a full transcript
  kept TEXT                        -- NULL: read from its tool's log in this build. Otherwise it is here from the copy
                                   -- vibewrapped kept: only-copy (the tool no longer has it, or has less of it)
                                   -- | not-found (its tool or its log was not there to read this time)
);
CREATE TABLE messages (
  id INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  role TEXT NOT NULL,              -- user | assistant | summary
  author TEXT NOT NULL,            -- human (you typed it) | model | agent (another agent or app wrote it)
  timestamp TEXT,
  model TEXT,
  text TEXT NOT NULL,
  kind TEXT,                       -- yours only: NULL (a normal turn) | queued (typed while the AI was working)
                                   -- | answer (your choice on a question card: not typed words)
                                   -- | command (a slash command you ran, such as /model: not a prompt)
  pasted INTEGER NOT NULL DEFAULT 0, -- characters of pasted material in a message of yours (0 = all typed)
  copied TEXT,                     -- NULL: this is where and when it was said. Otherwise a copy, left out of
                                   -- prompts and time: replay (a tool wrote it out again in one go, so its time is
                                   -- when it was copied) | fork (the same words at the same time are already in a
                                   -- conversation that started earlier: this one was forked from it)
  ref TEXT NOT NULL,               -- which message this is, the same after a rebuild (seq is only where it sits)
  ref_from TEXT NOT NULL,          -- what the ref is made from: source (the tool's own id) | time | text
  source_id TEXT,                  -- the tool's own id for the message, when its log has one
  author_from TEXT NOT NULL        -- how the author is known: source (the log says so) | inferred (a rule on the text)
);
CREATE TABLE tool_calls (
  id INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  timestamp TEXT,
  tool TEXT NOT NULL,
  command TEXT,                    -- shell command on one line (max 300 chars); output is never stored
  command_head TEXT,               -- "git push", "npm run", "pytest"
  target TEXT,                     -- file, url, pattern or query
  status TEXT NOT NULL,            -- ok | failed | denied | interrupted | unknown
  denial_kind TEXT,
  exit_code INTEGER,
  duration_s REAL,
  after_seq INTEGER                -- the message it follows (messages.seq): what the AI said when it made the call,
                                   -- or what was said just before. NULL when nothing was said before it
);
CREATE TABLE corrections (
  id INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  message_id INTEGER,              -- your message that pushed back
  prev_assistant_id INTEGER,       -- the assistant message it reacted to
  timestamp TEXT,
  kind TEXT NOT NULL,              -- pushback | interrupt | tool_rejected
  trigger TEXT,
  theme TEXT,
  text TEXT
);
CREATE TABLE usage (
  id INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  timestamp TEXT,
  model TEXT,
  provider TEXT,
  input INTEGER, output INTEGER, cache_read INTEGER, cache_write INTEGER, reasoning INTEGER,
  cost REAL
);
CREATE TABLE limits (
  id INTEGER PRIMARY KEY,
  session_id TEXT NOT NULL,
  timestamp TEXT,
  kind TEXT NOT NULL,              -- hit (a limit stopped you) | sample (usage reading) | api_error
  window TEXT,                     -- 5h | weekly | credits | context | model | ...
  used_percent REAL,
  resets_at TEXT,
  message TEXT
);
CREATE TABLE sources (             -- what this build found of each tool, so "not there" and "not read" stay apart
  source TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  state TEXT NOT NULL,             -- read | missing (nothing where it keeps its logs) | unreadable | off (in config.toml)
  locations TEXT,                  -- where it was read from, one per line
  files INTEGER NOT NULL DEFAULT 0,    -- logs it was asked to read
  sessions INTEGER NOT NULL DEFAULT 0, -- conversations that came out of them
  unread INTEGER NOT NULL DEFAULT 0,   -- logs that are there and could not be read
  problem TEXT
);
CREATE TABLE unread (              -- each log, or kept copy (source 'kept'), that is there and could not be read
  id INTEGER PRIMARY KEY,
  source TEXT NOT NULL,
  path TEXT NOT NULL,
  problem TEXT
);
CREATE TABLE build_info (key TEXT PRIMARY KEY, value TEXT);
"""

INDEXES = """
CREATE INDEX messages_session ON messages(session_id, seq);
CREATE INDEX messages_ref ON messages(session_id, ref);
CREATE INDEX messages_author ON messages(author, timestamp);
CREATE INDEX tool_calls_session ON tool_calls(session_id);
CREATE INDEX tool_calls_head ON tool_calls(command_head, status);
CREATE INDEX corrections_session ON corrections(session_id);
CREATE INDEX usage_time ON usage(timestamp);
CREATE INDEX limits_kind ON limits(kind, timestamp);
CREATE INDEX sessions_project ON sessions(project, started_at);
CREATE VIRTUAL TABLE messages_fts USING fts5(
  text, content='messages', content_rowid='id', tokenize='porter unicode61 remove_diacritics 2'
);
INSERT INTO messages_fts(rowid, text) SELECT id, text FROM messages;
CREATE VIEW human_sessions AS SELECT * FROM sessions WHERE kind = 'main';
-- Your own time: every message you typed, on one timeline across all tools (parallel sessions don't
-- double count). Each message is credited with the gap since your previous one, capped at 15 minutes.
-- It is an estimate, and a copy (copied) is left out: its time is not a moment you were there.
CREATE VIEW human_time AS
WITH h AS (
  SELECT m.id AS message_id, m.timestamp, s.id AS session_id, s.source, s.project,
         (julianday(m.timestamp) - julianday(LAG(m.timestamp) OVER (ORDER BY m.timestamp))) * 86400 AS gap
  FROM messages m JOIN sessions s ON s.id = m.session_id
  WHERE m.author = 'human' AND s.kind = 'main' AND m.timestamp IS NOT NULL AND m.copied IS NULL
)
SELECT message_id, timestamp, session_id, source, project, MIN(COALESCE(gap, 0), 900) AS seconds FROM h;
"""


def make_ctx(cfg: Config, home: Path | None = None) -> Ctx:
    return Ctx(home=str(home or Path.home()), roots=tuple(cfg.roots), aliases=tuple(cfg.aliases.items()),
               paths=tuple(cfg.paths.items()), imports_dir=str(data_dir() / "imports"))


def _paths(job) -> list[str]:
    """The log files a job reads, to name them when it fails."""
    what = job[1] if isinstance(job, tuple) and len(job) > 1 else job
    return [str(p) for p in what] if isinstance(what, list) else [str(what)]


def _why(e: BaseException) -> str:
    return f"{type(e).__name__}: {e}"


def _run(item: tuple[str, object]) -> list[dict]:
    modname, job = item
    try:
        return importlib.import_module(modname).parse(job)
    except Exception as e:  # one log that cannot be read does not stop the others, and does not pass unnoticed
        return [unread(p, _why(e)) for p in _paths(job)]


def _pmap(fn: Callable, items: list, workers: int) -> Iterator:
    if workers <= 1 or len(items) < 16:
        yield from map(fn, items)
        return
    with ProcessPoolExecutor(workers) as pool:
        yield from pool.map(fn, items, chunksize=8)


def insert(con: sqlite3.Connection, result: dict, totals: Counter) -> bool:
    """Put one conversation in the index. False when one with its id is already there."""
    r = result["session"]
    if con.execute("SELECT 1 FROM sessions WHERE id = ?", (r["id"],)).fetchone():
        totals["duplicate_sessions"] += 1
        return False
    cols = list(r)
    con.execute(f"INSERT INTO sessions ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [r[c] for c in cols])
    ids = {}
    for m in result["messages"]:
        cur = con.execute("INSERT INTO messages (session_id, seq, role, author, timestamp, model, text, kind, pasted,"
                          " copied, ref, ref_from, source_id, author_from) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (r["id"], m["seq"], m["role"], m["author"], m["timestamp"], m.get("model"), m["text"],
                           m.get("kind") if m["author"] == "human" else None, m.get("pasted") or 0, m.get("copied"),
                           m["ref"], m["ref_from"], m.get("source_id"), m.get("author_from") or "source"))
        ids[m["seq"]] = cur.lastrowid
    con.executemany(
        "INSERT INTO tool_calls (session_id, timestamp, tool, command, command_head, target, status, denial_kind,"
        " exit_code, duration_s, after_seq) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["id"], c.get("timestamp"), c["tool"], c.get("command"), c.get("command_head"), c.get("target"),
          c["status"], c.get("denial_kind"), c.get("exit_code"), c.get("duration_s"), c.get("after_seq"))
         for c in result["tool_calls"]])
    con.executemany(
        "INSERT INTO corrections (session_id, message_id, prev_assistant_id, timestamp, kind, trigger, theme, text)"
        " VALUES (?,?,?,?,?,?,?,?)",
        [(r["id"], ids.get(c["message_seq"]), ids.get(c["prev_seq"]), c["timestamp"], c["kind"], c["trigger"],
          c["theme"], c["text"]) for c in result["corrections"]])
    con.executemany(
        "INSERT INTO usage (session_id, timestamp, model, provider, input, output, cache_read, cache_write, reasoning, cost)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(r["id"], u["timestamp"], u["model"], u["provider"], u["input"], u["output"], u["cache_read"],
          u["cache_write"], u["reasoning"], u["cost"]) for u in result["usage"]])
    con.executemany(
        "INSERT INTO limits (session_id, timestamp, kind, window, used_percent, resets_at, message) VALUES (?,?,?,?,?,?,?)",
        [(r["id"], x["timestamp"], x["kind"], x["window"], x["used_percent"], x["resets_at"], x["message"])
         for x in result["limits"]])
    totals.update(result["stats"])
    totals[f"sessions:{r['source']}"] += 1
    return True


class _Sift:
    """What a build does with each conversation it meets, by what you decided (history.json): a forgotten one
    and one of a left-out project stay out; with keeping on, each one read from a tool is written to the kept
    store while its log is still there. Then the kept ones no tool gave this time go in from their copies."""

    def __init__(self):
        self.hist = History.load()
        self.store = kept.folder()
        kept.sweep(self.store, _running)
        self.heads, self.bad = kept.headers(self.store)
        self.live: set[str] = set()  # kept conversations that were also read from their tool in this build

    def out(self, totals: Counter, source: str, sid: str, parent: str | None, project: str | None) -> bool:
        if self.hist.is_forgotten(source, sid, parent):
            totals["forgotten_left_out"] += 1
            return True
        if project is not None and project in self.hist.excluded:
            totals["excluded_left_out"] += 1
            return True
        return False

    def take(self, con: sqlite3.Connection, res: dict, totals: Counter, adapter: str) -> bool:
        r = res["session"]
        if self.out(totals, r["source"], r["id"], r.get("parent_id"), r.get("project")):
            return False
        k = kept.key(r["source"], r["id"])
        head = self.heads.get(k)
        if head and head["messages"] > len(res["messages"]):
            return False  # the kept copy holds more than the tool has now: that one goes in, and is not overwritten
        if not insert(con, res, totals):
            return False
        self.live.add(k)
        if self.hist.keep:
            rec = kept.record(res)
            if not head or head["digest"] != kept.digest(rec):  # new, or its log has grown since it was kept
                self.heads[k] = kept.write(self.store, res, adapter, rec)
                totals["kept_written"] += 1
        return True

    def rest(self, con: sqlite3.Connection, totals: Counter, states: dict[str, str], unread_paths: set[str]):
        for k, head in sorted(self.heads.items(), key=lambda kv: (kv[1].get("started_at") or "", kv[0])):
            if k in self.live:
                continue
            path = self.store / f"{k}.json.gz"
            if self.hist.is_forgotten(head["source"], head["id"], head.get("parent_id")):
                path.unlink(missing_ok=True)  # a forget that was cut short is finished here
                totals["forgotten_left_out"] += 1
                continue
            if head.get("project") is not None and head["project"] in self.hist.excluded:
                path.unlink(missing_ok=True)  # an exclude that was cut short, or a copy put back from a backup
                totals["excluded_left_out"] += 1
                continue
            try:
                res = kept.load(path)
            except kept.Unreadable as e:
                self.bad.append({"path": str(path), "problem": str(e)})
                continue
            # Gone from its tool only when the tool was read and did not give it. A tool that is turned off, not
            # found or unreadable, or a log that could not be read, says nothing about the conversation.
            gone = states.get(head.get("adapter") or "") == "read" and head.get("source_path") not in unread_paths
            res["session"]["kept"] = "only-copy" if gone else "not-found"
            if insert(con, res, totals):
                totals[f"kept_{'only_copy' if gone else 'not_found'}"] += 1
        for b in self.bad:
            con.execute("INSERT INTO unread (source, path, problem) VALUES ('kept', ?, ?)", (b["path"], b["problem"]))
        totals["kept_unreadable"] += len(self.bad)
        if self.heads or self.bad:
            totals["kept_files"] += len(self.heads) + len(self.bad)


def build(db: Path, cfg: Config | None = None, home: Path | None = None, workers: int | None = None,
          quiet: bool = False, results: Iterable[dict] | None = None) -> dict:
    """Rebuild `db` from all sources (or from `results`, for the demo). Returns build info."""
    cfg = cfg or Config.load()
    workers = workers if workers is not None else max(1, (os.cpu_count() or 4) - 1)
    db.parent.mkdir(parents=True, exist_ok=True)
    for left in db.parent.glob(db.name + ".building*"):  # left by a build that was killed: it holds what you typed
        try:
            if time.time() - left.stat().st_mtime > 3600 or not _running(left.name.rsplit("-", 1)[-1]):
                left.unlink(missing_ok=True)
        except OSError:
            pass
    tmp = db.with_name(f"{db.name}.building-{os.getpid()}")  # its own file, so two builds at once can't collide
    # A build of your history holds the lock from reading what you decided to putting the index in place: nothing
    # can be forgotten or left out in between, and no second build can write kept copies beside it.
    with lock() if results is None else contextlib.nullcontext():
        tmp.unlink(missing_ok=True)
        try:
            info = _fill(tmp, cfg, home, workers, quiet, results)
            os.replace(tmp, db)
        finally:
            tmp.unlink(missing_ok=True)
    return info


def _forks(con: sqlite3.Connection, totals: Counter):
    """A conversation forked from another starts with a copy of it: the same words at the same times. The copy is
    marked (copied = 'fork') and left out of the counts, and what was logged twice (a stop, pushback) is kept once,
    in the conversation that started first. Runs once everything is in, as it compares conversations."""
    first = "(coalesce(so.started_at, ''), so.id) < (coalesce(s.started_at, ''), s.id)"
    totals["copied_fork"] += con.execute(f"""
        UPDATE messages SET copied = 'fork' WHERE id IN (
          SELECT m.id FROM messages m JOIN sessions s ON s.id = m.session_id
          WHERE m.author = 'human' AND m.timestamp IS NOT NULL AND m.copied IS NULL AND EXISTS (
            SELECT 1 FROM messages o JOIN sessions so ON so.id = o.session_id
            WHERE o.author = 'human' AND o.timestamp = m.timestamp AND o.text = m.text AND {first}))""").rowcount
    totals["copied_fork_corrections"] += con.execute(f"""
        DELETE FROM corrections WHERE id IN (
          SELECT c.id FROM corrections c JOIN sessions s ON s.id = c.session_id
          WHERE c.timestamp IS NOT NULL AND EXISTS (
            SELECT 1 FROM corrections o JOIN sessions so ON so.id = o.session_id
            WHERE o.kind = c.kind AND o.timestamp = c.timestamp AND {first}))""").rowcount
    con.execute("""
        UPDATE sessions SET n_human = n_human - (
          SELECT count(*) FROM messages m WHERE m.session_id = sessions.id AND m.copied = 'fork'
          AND coalesce(m.kind, '') NOT IN ('answer', 'command'))
        WHERE id IN (SELECT session_id FROM messages WHERE copied = 'fork')""")
    totals["copied_replay"] += con.execute("SELECT count(*) FROM messages WHERE copied = 'replay'").fetchone()[0]


def _running(pid: str) -> bool:
    """Whether the build that owns a half-built index is still going. When that cannot be told, yes."""
    if not pid.isdigit() or sys.platform.startswith("win"):
        return True
    try:
        os.kill(int(pid), 0)  # signal 0 sends nothing: it only asks whether the process is there
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _fill(tmp: Path, cfg: Config, home: Path | None, workers: int, quiet: bool, results: Iterable[dict] | None) -> dict:
    con = sqlite3.connect(tmp)
    keep_private(tmp)
    con.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    totals: Counter = Counter()
    t0 = time.time()
    show = not quiet and sys.stderr.isatty()

    stamp = ""
    if results is not None:
        for res in results:
            insert(con, res, totals)
    else:
        sift = _Sift()
        stamp = sift.hist.stamp()
        ctx = make_ctx(cfg, home)
        states: dict[str, str] = {}
        for mod in all_sources():
            found = {"source": mod.NAME, "label": mod.LABEL, "state": "off", "locations": None, "files": 0,
                     "sessions": 0, "unread": 0, "problem": None}
            if mod.NAME not in cfg.disabled:
                _read_source(con, mod, ctx, found, totals, workers, show, sift)
            states[mod.NAME] = found["state"]
            con.execute("INSERT INTO sources VALUES (:source, :label, :state, :locations, :files, :sessions, :unread,"
                        " :problem)", found)
        sift.rest(con, totals, states, {r[0] for r in con.execute("SELECT path FROM unread")})

    con.executescript(INDEXES)
    _forks(con, totals)
    info = {"built_at": iso(time.time()), "seconds": f"{time.time() - t0:.1f}", "schema": SCHEMA_VERSION,
            "history": stamp, **{k: str(v) for k, v in sorted(totals.items())}}
    con.executemany("INSERT INTO build_info VALUES (?, ?)", list(info.items()))
    con.commit()
    con.execute("VACUUM")
    con.close()
    return info


def _read_source(con: sqlite3.Connection, mod, ctx: Ctx, found: dict, totals: Counter, workers: int, show: bool,
                 sift: _Sift):
    """Read one tool's logs into the index, and note in `found` what was there and what could not be read."""
    try:
        places = [str(p) for p in mod.locations(ctx)]
        items = [(mod.__name__, j) for j in mod.jobs(ctx)]
    except Exception as e:  # its folder is there and cannot be listed: not the same as having no history
        found.update(state="unreadable", problem=_why(e))
        return
    found.update(state="read" if places else "missing", locations="\n".join(places) or None, files=len(items))
    seen: set[str] = set()

    def indexed() -> int:  # an import names its own sources, so count them all
        return sum(v for k, v in totals.items() if k.startswith("sessions:"))

    before = indexed()

    def take(res: dict):
        if "unread" in res:
            con.execute("INSERT INTO unread (source, path, problem) VALUES (?,?,?)", (mod.NAME, res["unread"], res["problem"]))
            found["unread"] += 1
            return
        sift.take(con, res, totals, mod.NAME)
        seen.add(res["session"]["id"])

    for i, res_list in enumerate(_pmap(_run, items, workers), 1):
        for res in res_list:
            take(res)
        if show and (i == len(items) or i % max(1, len(items) // 20) == 0):
            sys.stderr.write(f"\r  reading {mod.LABEL}: {i}/{len(items)}   ")
            sys.stderr.flush()
    if show and items:
        sys.stderr.write("\n")
    if hasattr(mod, "finalize"):
        try:
            for res in mod.finalize(ctx, seen):
                take(res)
        except Exception as e:
            take(unread(places[-1] if places else mod.LABEL, _why(e)))
    found["sessions"] = indexed() - before
    totals["unread_files"] += found["unread"]
    if items and found["unread"] == len(items) and not found["sessions"]:
        found["state"] = "unreadable"


def must_rebuild(db: Path) -> bool:
    """True when the index was built before something was forgotten or left out, and so may still hold it. Such
    an index is rebuilt before anything reads it, whatever the refresh settings say."""
    if not db.exists():
        return False
    want = History.load().stamp()
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        row = con.execute("SELECT value FROM build_info WHERE key = 'history'").fetchone()
        con.close()
    except sqlite3.Error:
        return True
    return (row[0] if row else "") != want


def is_stale(db: Path, max_age_minutes: int) -> bool:
    if not db.exists():
        return True
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        row = con.execute("SELECT value FROM build_info WHERE key = 'schema'").fetchone()
        con.close()
    except sqlite3.Error:
        return True
    if not row or row[0] != SCHEMA_VERSION:
        return True
    return max_age_minutes >= 0 and (time.time() - db.stat().st_mtime) > max_age_minutes * 60

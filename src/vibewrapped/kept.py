"""Conversations kept on purpose, apart from the index.

The index is rebuilt from your tools' logs and is safe to delete. A conversation whose log a tool has deleted
is therefore gone from the index too. Keeping is the choice to hold on to conversations anyway: each one is
written here while its log is still there, and the index is then filled from the logs and from these files.

    ~/.local/share/vibewrapped/kept/<32 hex>.json.gz    one conversation, readable only by you

A file is gzipped JSON on two lines. The first is a small header that says what the file is (format, tool,
conversation id, how many messages, a digest of the rest). The second is the record: what the tool's log
said, as the parser read it. Nothing concluded from it is stored (what counts as pushback, how much was
pasted, the totals): that is worked out again by `core.derive` each time, with the rules of the day.

    {"format": 1, "source": "claude-code", "id": "…", "messages": 12, "digest": "…", "kept_at": "…", …}
    {"session": {…}, "messages": [{…}], "tool_calls": [{…}], "corrections": [{…}], "usage": [{…}], "limits": [{…}]}

The format has a number. A file with a number this version does not know, or one that cannot be read, is
left exactly as it is and reported: it is never deleted or rewritten to make it fit.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import time
from pathlib import Path

from . import __version__
from .config import data_dir
from .core import DERIVED_MESSAGE, DERIVED_ROW, derive, iso

FORMAT = 1
PARTS = ("tool_calls", "usage", "limits")


class Unreadable(Exception):
    """A kept file that this version cannot read. It is left alone."""


def folder() -> Path:
    return data_dir() / "kept"


def key(source: str, sid: str) -> str:
    """The file name for one conversation: the same for the same tool and id, and it gives neither away."""
    return hashlib.sha256(f"{source}\0{sid}".encode()).hexdigest()[:32]


def path_of(where: Path, source: str, sid: str) -> Path:
    return where / f"{key(source, sid)}.json.gz"


def record(res: dict) -> dict:
    """What a parsed conversation says, without anything concluded from it: the part that is kept."""
    row = {k: v for k, v in res["session"].items() if k not in DERIVED_ROW}
    msgs = [{k: v for k, v in m.items() if k not in DERIVED_MESSAGE} for m in res["messages"]]
    told = []
    for c in res["corrections"]:
        if c["kind"] == "pushback":  # concluded from your words by a rule, so worked out again on reading
            continue
        c = {**c, "theme": None}
        if c.get("message_seq") is not None:  # its text is that of the message it points at
            c["text"] = None
        told.append(c)
    return {"session": row, "messages": msgs, "corrections": told, **{k: res[k] for k in PARTS}}


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(rec: dict) -> str:
    return hashlib.sha256(_dump(rec).encode()).hexdigest()


def header(res: dict, rec: dict | None = None, adapter: str | None = None) -> dict:
    """`adapter` names the reader the conversation came through (an import names its own `source`)."""
    rec = rec or record(res)
    r = rec["session"]
    return {"format": FORMAT, "app": __version__, "adapter": adapter, "source": r["source"], "id": r["id"],
            "parent_id": r.get("parent_id"),
            "project": r.get("project"), "source_path": r.get("source_path"), "client": r.get("client"),
            "started_at": r.get("started_at"), "ended_at": r.get("ended_at"),
            "messages": len(rec["messages"]), "digest": digest(rec), "kept_at": iso(time.time())}


def write(where: Path, res: dict, adapter: str | None = None, rec: dict | None = None) -> dict:
    """Keep one conversation: written whole or not at all, readable only by you. Returns its header."""
    rec = rec or record(res)
    head = header(res, rec, adapter)
    _private_dir(where)
    path = path_of(where, head["source"], head["id"])
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # private from the first byte
        with os.fdopen(fd, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as fh:
            fh.write((_dump(head) + "\n" + _dump(rec) + "\n").encode())
            fh.flush()
            raw.flush()
            os.fsync(raw.fileno())  # on disk before it takes the place of the file before it
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return head


def _private_dir(where: Path) -> None:
    where.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(where, 0o700)
    except OSError:
        pass


def _head(path: Path) -> dict:
    try:
        with gzip.open(path, "rb") as fh:
            head = json.loads(fh.readline())
    except (OSError, EOFError, ValueError) as e:
        raise Unreadable(f"{type(e).__name__}: {e}") from e
    if not isinstance(head, dict) or not isinstance(head.get("format"), int):
        raise Unreadable("not a kept conversation")
    if head["format"] > FORMAT:
        raise Unreadable(f"written in format {head['format']} by vibewrapped {head.get('app')}; this version reads "
                         f"up to {FORMAT}. Update vibewrapped to read it.")
    return head


def headers(where: Path) -> tuple[dict[str, dict], list[dict]]:
    """Every kept conversation's header by file key, and the files that could not be read (left as they are)."""
    good: dict[str, dict] = {}
    bad: list[dict] = []
    if not where.is_dir():
        return good, bad
    for path in sorted(where.glob("*.json.gz")):
        try:
            head = _head(path)
            if path.name != path_of(where, head["source"], head["id"]).name:
                raise Unreadable("its name does not match the conversation inside")
            good[path.name.removesuffix(".json.gz")] = head
        except (Unreadable, KeyError) as e:
            bad.append({"path": str(path), "problem": str(e) or type(e).__name__})
    return good, bad


def load(path: Path) -> dict:
    """One kept conversation as a parser would return it today: the record, and what is concluded from it."""
    head = _head(path)
    try:
        with gzip.open(path, "rb") as fh:
            fh.readline()
            rec = json.loads(fh.readline())
    except (OSError, EOFError, ValueError) as e:
        raise Unreadable(f"{type(e).__name__}: {e}") from e
    if not isinstance(rec, dict) or digest(rec) != head.get("digest"):
        raise Unreadable("its contents do not match its own digest: the file is damaged")
    return derive({**rec, "stats": {}})


def remove(where: Path, source: str, sid: str) -> bool:
    """Delete one kept conversation. True when there was one."""
    path = path_of(where, source, sid)
    try:
        path.unlink()
    except FileNotFoundError:
        return False
    return True


def sweep(where: Path, running=lambda pid: True) -> int:
    """Delete what a write that was killed left half-done. Such a file holds a conversation and is in nobody's
    list, so it would outlive a forget. `running(pid)` says whether the write that owns it is still going."""
    n = 0
    for f in where.glob(".*.tmp") if where.is_dir() else []:
        pid = f.name.rsplit(".", 2)[-2]
        if not running(pid):
            f.unlink(missing_ok=True)
            n += 1
    return n


def size(where: Path) -> tuple[int, int]:
    """How many conversations are kept, and how many bytes they take."""
    files = list(where.glob("*.json.gz")) if where.is_dir() else []
    return len(files), sum(f.stat().st_size for f in files)

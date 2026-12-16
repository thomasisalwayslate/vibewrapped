"""Read earlier privacy choices and coordinate with tools that update them."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from .config import data_dir, keep_private

FORMAT = 1


class Unreadable(SystemExit):
    """history.json is there and cannot be trusted. Stops the command with what to do."""


def path() -> Path:
    return data_dir() / "history.json"


_held = threading.local()


def _take(fh, wait: bool) -> bool:
    """Lock the open file for this process alone. False when another holds it and `wait` is off."""
    try:
        import fcntl
    except ImportError:  # Windows
        import msvcrt

        while True:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)  # type: ignore[attr-defined]
                return True
            except OSError:
                if not wait:
                    return False
                time.sleep(0.2)
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        return False
    except OSError:  # a disk that has no locks: go on; `save` still refuses to write over a newer file
        pass
    return True


@contextlib.contextmanager
def lock():
    """One at a time. Everything that changes what was decided, the kept copies or the index runs inside this,
    so a build never works from decisions that changed under it and two commands never write over each other.
    The system lets go of the lock when the process ends, however it ends. The same command may ask again."""
    if getattr(_held, "n", 0):
        _held.n += 1
        try:
            yield
        finally:
            _held.n -= 1
        return
    file = data_dir() / "lock"
    file.parent.mkdir(parents=True, exist_ok=True)
    with open(file, "a+b") as fh:
        keep_private(file)  # empty, and still: nothing in this folder is for others
        if not _take(fh, wait=False):
            if sys.stderr.isatty():
                sys.stderr.write("  waiting for another vibewrapped to finish…\n")
            _take(fh, wait=True)
        _held.n = 1
        try:
            yield
        finally:
            _held.n = 0  # closing the file lets go of the lock


@dataclass
class History:
    keep: bool = False
    keep_since: str | None = None
    salt: str = ""
    forgotten: dict[str, str] = field(default_factory=dict)  # fingerprint -> when it was forgotten
    excluded: list[str] = field(default_factory=list)  # project names that are not indexed or kept
    read: str | None = field(default=None, repr=False, compare=False)  # the file as it was when this was loaded

    @classmethod
    def load(cls, file: Path | None = None) -> History:
        file = file or path()
        if not file.exists():
            return cls()
        try:
            text = file.read_text(encoding="utf-8")
            d = json.loads(text)
            if not isinstance(d, dict) or not isinstance(d.get("format"), int):
                raise ValueError("not a history file")
            if d["format"] > FORMAT:
                raise ValueError(f"written by a newer vibewrapped (format {d['format']}); update to read it")
            forgotten = d.get("forgotten") or {}
            excluded = d.get("excluded") or []
            if not isinstance(forgotten, dict) or not isinstance(excluded, list) or (forgotten and not d.get("salt")):
                raise ValueError("its contents are not what vibewrapped wrote")
            return cls(keep=bool(d.get("keep")), keep_since=d.get("keep_since"), salt=str(d.get("salt") or ""),
                       forgotten={str(k): str(v) for k, v in forgotten.items()}, excluded=[str(x) for x in excluded],
                       read=text)
        except (OSError, ValueError) as e:
            raise Unreadable(
                f"{file} cannot be read ({e}).\nIt lists what you asked vibewrapped to forget and leave out, so nothing "
                "is indexed until it can be read again: guessing it was empty would bring those conversations back.\n"
                "Restore the file, or delete it yourself if you accept that.") from e

    def fingerprint(self, source: str, sid: str) -> str:
        return hmac.new(bytes.fromhex(self.salt), f"{source}\0{sid}".encode(), hashlib.sha256).hexdigest()[:32]

    def is_forgotten(self, source: str, sid: str | None, parent: str | None = None) -> bool:
        """True for a forgotten conversation, and for one an agent ran for it."""
        if not self.forgotten:
            return False
        return any(x and self.fingerprint(source, x) in self.forgotten for x in (sid, parent))

    def stamp(self) -> str:
        """Changes whenever what must stay out of the index changes: an index with another stamp is rebuilt
        before anything reads it."""
        if not self.forgotten and not self.excluded:
            return ""
        said = "\n".join([*sorted(self.forgotten), "", *sorted(self.excluded)])
        return hashlib.sha256(said.encode()).hexdigest()[:16]

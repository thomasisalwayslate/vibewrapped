"""Read the privacy choices made with earlier versions: conversations you forgot and projects you left out."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from pathlib import Path

from .config import data_dir

FORMAT = 1


class Unreadable(SystemExit):
    """history.json is there and cannot be trusted. Stops the command with what to do."""


@dataclass
class History:
    salt: str = ""
    forgotten: dict[str, str] = field(default_factory=dict)  # fingerprint -> when it was forgotten
    excluded: list[str] = field(default_factory=list)  # project names that are left out

    @classmethod
    def load(cls, file: Path | None = None) -> History:
        file = file or data_dir() / "history.json"
        if not file.exists():
            return cls()
        try:
            d = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or not isinstance(d.get("format"), int):
                raise ValueError("not a history file")
            if d["format"] > FORMAT:
                raise ValueError(f"written by a newer vibewrapped (format {d['format']}); update to read it")
            forgotten = d.get("forgotten") or {}
            excluded = d.get("excluded") or []
            if not isinstance(forgotten, dict) or not isinstance(excluded, list) or (forgotten and not d.get("salt")):
                raise ValueError("its contents are not what vibewrapped wrote")
            return cls(salt=str(d.get("salt") or ""), forgotten={str(k): str(v) for k, v in forgotten.items()},
                       excluded=[str(x) for x in excluded])
        except (OSError, ValueError) as e:
            raise Unreadable(
                f"{file} cannot be read ({e}).\nIt lists what you asked vibewrapped to forget and leave out, so nothing "
                "is read until it can be read again: guessing it was empty would bring those conversations back.\n"
                "Restore the file, or delete it yourself if you accept that.") from e

    def fingerprint(self, source: str, sid: str) -> str:
        return hmac.new(bytes.fromhex(self.salt), f"{source}\0{sid}".encode(), hashlib.sha256).hexdigest()[:32]

    def leaves_out(self, source: str, sid: str, parent: str | None, project: str | None) -> bool:
        """True for a forgotten conversation, one an agent ran for it, and one in a project left out."""
        if project is not None and project in self.excluded:
            return True
        return bool(self.forgotten) and any(x and self.fingerprint(source, x) in self.forgotten for x in (sid, parent))

"""Source adapters: one module per tool that keeps conversation logs.

Each module exposes:

    NAME                      short id stored in sessions.source, e.g. "claude-code"
    LABEL                     human name
    locations(ctx) -> [Path]  where it reads from (existing paths only)
    jobs(ctx) -> [job]        picklable units of work
    parse(job) -> [result]    each result is Session.finish() output

`ctx` is a picklable `Ctx`. Adapters only ever open their sources read-only.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..core import Projects


@dataclass(frozen=True)
class Ctx:
    home: str
    roots: tuple[str, ...] = ()
    aliases: tuple[tuple[str, str], ...] = ()
    paths: tuple[tuple[str, str], ...] = ()
    imports_dir: str = ""

    @property
    def home_path(self) -> Path:
        return Path(self.home)

    def projects(self) -> Projects:
        return Projects(Path(self.home), list(self.roots), dict(self.aliases))

    def path(self, source: str, default: Path) -> Path:
        """A location for `source`, honouring [sources.paths] overrides in config.toml."""
        override = dict(self.paths).get(source)
        return Path(override).expanduser() if override else default


def all_sources():
    from . import (
        claude_code,
        cline,
        codex,
        copilot_chat,
        copilot_cli,
        cursor,
        gemini,
        goose,
        hermes,
        jsonl,
        kimi,
        lmstudio,
        ollama,
        opencode,
        qwen,
        roo,
    )

    return [claude_code, codex, opencode, cursor, gemini, hermes, goose, qwen, kimi, copilot_cli, copilot_chat, cline,
            roo, ollama, lmstudio, jsonl]

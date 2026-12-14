"""Where vibewrapped keeps its files, and the optional config file.

    ~/.local/share/vibewrapped/vibewrapped.db   the index (rebuilt from your logs, safe to delete)
    ~/.local/share/vibewrapped/kept/*.json.gz   conversations you chose to keep (`vibewrapped keep`); not rebuilt
    ~/.local/share/vibewrapped/history.json     what you keep, forgot and left out; not rebuilt
    ~/.local/share/vibewrapped/imports/*.jsonl  extra conversations in the generic format
    ~/.local/share/vibewrapped/profile.md       your working-style profile, once you write one
    ~/.local/share/vibewrapped/voice.md         how you write, once you write it
    ~/.config/vibewrapped/config.toml           optional settings (see README)

XDG_DATA_HOME / XDG_CONFIG_HOME and VIBEWRAPPED_DB are respected.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "vibewrapped"


def keep_private(path: Path) -> None:
    """Only you can read it: the index and your profile hold what you typed. (No effect on Windows.)"""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def write_private(path: Path, text: str) -> None:
    """Write a file only you can read, whole or not at all (never a half-written profile)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        keep_private(tmp)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "vibewrapped" / "config.toml"


def default_db() -> Path:
    env = os.environ.get("VIBEWRAPPED_DB")
    return Path(env).expanduser() if env else data_dir() / "vibewrapped.db"


@dataclass
class Config:
    roots: list[str] = field(default_factory=list)  # extra folders whose children are projects
    aliases: dict[str, str] = field(default_factory=dict)  # renamed projects: old -> new
    disabled: list[str] = field(default_factory=list)  # sources to skip
    paths: dict[str, str] = field(default_factory=dict)  # per-source location overrides
    max_age_minutes: int = 60  # rebuild the index before a report when it is older than this
    human_md: str | None = None  # where HUMAN.md lives, if not in the default place

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or config_path()
        if not path.exists():
            return cls()
        with open(path, "rb") as fh:
            d = tomllib.load(fh)
        proj, src = d.get("projects", {}), d.get("sources", {})
        return cls(
            roots=[str(r) for r in proj.get("roots", [])],
            aliases={str(k): str(v) for k, v in proj.get("aliases", {}).items()},
            disabled=[str(s) for s in src.get("disabled", [])],
            paths={str(k): str(v) for k, v in src.get("paths", {}).items()},
            max_age_minutes=int(d.get("index", {}).get("max_age_minutes", 60)),
            human_md=str(d["human"]["path"]) if d.get("human", {}).get("path") else None,
        )

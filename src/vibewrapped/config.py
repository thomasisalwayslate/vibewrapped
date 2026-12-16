"""Read source preferences and find the local recap output directory."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "vibewrapped"


def keep_private(path: Path) -> None:
    """Request owner-only access where the platform supports Unix permissions."""
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "vibewrapped" / "config.toml"


@dataclass
class Config:
    roots: list[str] = field(default_factory=list)  # extra folders whose children are projects
    aliases: dict[str, str] = field(default_factory=dict)  # renamed projects: old -> new
    disabled: list[str] = field(default_factory=list)  # sources to skip
    paths: dict[str, str] = field(default_factory=dict)  # per-source location overrides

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
        )

"""Roo Code: a fork of Cline that keeps its tasks in the same files (see cline.py), under its own folders.

    macOS    ~/Library/Application Support/Code/User/globalStorage/rooveterinaryinc.roo-cline
    Linux    ~/.config/Code/User/globalStorage/rooveterinaryinc.roo-cline
    Windows  %APPDATA%/Code/User/globalStorage/rooveterinaryinc.roo-cline
    CLI      ~/.vscode-mock/global-storage

Differences it relies on: the task is the first "text" row of ui_messages.json, the model is the <model> tag in
each turn's environment_details, and tasks/<id>/history_item.json holds the index entry (workspace, and
parentTaskId for a subtask another task started). Format: github.com/RooCodeInc/Roo-Code v3.54
(packages/types/src/message.ts, packages/types/src/history.ts, src/core/task/Task.ts).
"""

from __future__ import annotations

from pathlib import Path

from . import Ctx, cline

NAME = "roo-code"
LABEL = "Roo Code"
EXT = "rooveterinaryinc.roo-cline"
CLI = Path(".vscode-mock") / "global-storage"

parse = cline.parse


def locations(ctx: Ctx) -> list[Path]:
    return list(cline.storage_dirs(ctx, NAME, EXT, CLI))


def jobs(ctx: Ctx) -> list:
    return cline.task_jobs(ctx, NAME, EXT, CLI)

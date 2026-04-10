"""Path safety: workspace roots and forbidden reads."""

from __future__ import annotations

import os
from pathlib import Path

FORBIDDEN_NAME_PARTS = frozenset({".env", ".env.local", ".env.production"})
FORBIDDEN_SUFFIXES = (".pem", ".key")


def workspace_root() -> Path:
    return Path(os.environ.get("AGENT_WORKSPACE", os.getcwd())).resolve()


def staging_root() -> Path:
    return workspace_root() / ".agent_staging"


def is_forbidden_path(path: Path) -> bool:
    p = path.resolve()
    parts = {s.lower() for s in p.parts}
    for forbidden in FORBIDDEN_NAME_PARTS:
        if forbidden.lower() in parts:
            return True
    name = p.name.lower()
    for suf in FORBIDDEN_SUFFIXES:
        if name.endswith(suf):
            return True
    return False


def safe_relative_path(relative: str) -> Path:
    root = workspace_root()
    target = (root / relative).resolve()
    if root not in target.parents and target != root:
        raise ValueError("Path escapes workspace")
    if is_forbidden_path(target):
        raise PermissionError("Access to this path is not allowed")
    return target

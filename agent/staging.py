"""Stage file and tool changes; verify before promote."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent.paths import is_forbidden_path, safe_relative_path, staging_root, workspace_root


@dataclass
class StagedArtifact:
    artifact_id: str
    kind: str
    target_relative: str
    staged_path: Path
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    verified: bool = False
    verify_log: str = ""


def _registry_path() -> Path:
    d = staging_root()
    d.mkdir(parents=True, exist_ok=True)
    return d / "registry.json"


def _load_registry() -> dict[str, Any]:
    p = _registry_path()
    if not p.exists():
        return {"artifacts": {}}
    return json.loads(p.read_text(encoding="utf-8"))


def _save_registry(data: dict[str, Any]) -> None:
    _registry_path().write_text(json.dumps(data, indent=2), encoding="utf-8")


def stage_file_write(relative_path: str, content: str) -> StagedArtifact:
    target = safe_relative_path(relative_path)
    rel = str(target.relative_to(workspace_root()))
    aid = uuid.uuid4().hex[:12]
    staged_dir = staging_root() / "files" / aid
    staged_file = (staged_dir / rel).resolve()
    if staging_root() not in staged_file.parents and staged_file != staging_root():
        raise ValueError("staged path invalid")
    staged_file.parent.mkdir(parents=True, exist_ok=True)
    staged_file.write_text(content, encoding="utf-8")

    art = StagedArtifact(
        artifact_id=aid,
        kind="file",
        target_relative=rel,
        staged_path=staged_file,
    )
    reg = _load_registry()
    reg["artifacts"][aid] = {
        "kind": art.kind,
        "target_relative": rel,
        "staged_path": str(staged_file),
        "created_at": art.created_at,
        "verified": False,
        "verify_log": "",
    }
    _save_registry(reg)
    return art


def stage_tool(module_name: str, source: str) -> StagedArtifact:
    if not module_name.replace("_", "").isalnum() or not module_name[0].isalpha():
        raise ValueError("module_name must be a valid Python module identifier")
    aid = uuid.uuid4().hex[:12]
    staged_dir = staging_root() / "tools" / aid
    staged_dir.mkdir(parents=True, exist_ok=True)
    staged_file = staged_dir / f"{module_name}.py"
    staged_file.write_text(source, encoding="utf-8")

    rel = str(staged_file.relative_to(workspace_root()))
    art = StagedArtifact(
        artifact_id=aid,
        kind="tool",
        target_relative=rel,
        staged_path=staged_file,
    )
    reg = _load_registry()
    reg["artifacts"][aid] = {
        "kind": art.kind,
        "target_relative": rel,
        "staged_path": str(staged_file),
        "module_name": module_name,
        "created_at": art.created_at,
        "verified": False,
        "verify_log": "",
    }
    _save_registry(reg)
    return art


def _syntax_check(py_path: Path) -> tuple[bool, str]:
    try:
        compile(py_path.read_text(encoding="utf-8"), str(py_path), "exec")
        return True, "syntax_ok"
    except SyntaxError as e:
        return False, f"syntax_error: {e}"


def _import_staged_tool(staged_file: Path, module_name: str) -> tuple[bool, str]:
    ok, log = _syntax_check(staged_file)
    if not ok:
        return False, log
    spec = importlib.util.spec_from_file_location(f"_staged_{module_name}", staged_file)
    if spec is None or spec.loader is None:
        return False, "import_spec_failed"
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        return False, f"import_error: {e!r}"
    return True, "import_ok"


def _run_project_verify_command() -> tuple[bool, str]:
    cmd = os.environ.get("AGENT_VERIFY_CMD", "").strip()
    if not cmd:
        return True, "no_AGENT_VERIFY_CMD"
    root = workspace_root()
    try:
        proc = subprocess.run(
            cmd,
            shell=True,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=int(os.environ.get("AGENT_VERIFY_TIMEOUT", "120")),
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode == 0, out[-8000:] or "(empty output)"
    except subprocess.TimeoutExpired:
        return False, "verify_timeout"
    except Exception as e:
        return False, str(e)


def verify_artifact(artifact_id: str) -> StagedArtifact:
    reg = _load_registry()
    entry = reg["artifacts"].get(artifact_id)
    if not entry:
        raise KeyError("unknown artifact_id")

    staged = Path(entry["staged_path"])
    logs: list[str] = []

    if entry["kind"] == "tool":
        name = entry.get("module_name", staged.stem)
        ok, log = _import_staged_tool(staged, name)
        logs.append(log)
        if not ok:
            entry["verified"] = False
            entry["verify_log"] = "\n".join(logs)
            _save_registry(reg)
            return StagedArtifact(
                artifact_id=artifact_id,
                kind="tool",
                target_relative=entry["target_relative"],
                staged_path=staged,
                verified=False,
                verify_log=entry["verify_log"],
            )

    if entry["kind"] == "file":
        if staged.suffix == ".py":
            ok, log = _syntax_check(staged)
            logs.append(log)
            if not ok:
                entry["verified"] = False
                entry["verify_log"] = log
                _save_registry(reg)
                return StagedArtifact(
                    artifact_id=artifact_id,
                    kind="file",
                    target_relative=entry["target_relative"],
                    staged_path=staged,
                    verified=False,
                    verify_log=log,
                )

    ok, vlog = _run_project_verify_command()
    logs.append(vlog)
    entry["verified"] = ok
    entry["verify_log"] = "\n".join(logs)
    _save_registry(reg)
    return StagedArtifact(
        artifact_id=artifact_id,
        kind=entry["kind"],
        target_relative=entry["target_relative"],
        staged_path=staged,
        verified=ok,
        verify_log=entry["verify_log"],
    )


def promote_artifact(artifact_id: str) -> str:
    reg = _load_registry()
    entry = reg["artifacts"].get(artifact_id)
    if not entry:
        raise KeyError("unknown artifact_id")
    if not entry.get("verified"):
        raise RuntimeError("artifact not verified; run verify first")

    staged = Path(entry["staged_path"])
    root = workspace_root()

    if entry["kind"] == "file":
        dest = (root / entry["target_relative"]).resolve()
        if is_forbidden_path(dest):
            raise PermissionError("cannot promote to forbidden path")
        if root not in dest.parents and dest != root:
            raise ValueError("destination escapes workspace")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged, dest)
        return str(dest)

    if entry["kind"] == "tool":
        name = entry.get("module_name", staged.stem)
        final_dir = root / "agent" / "generated_tools"
        final_dir.mkdir(parents=True, exist_ok=True)
        dest = final_dir / f"{name}.py"
        shutil.copy2(staged, dest)
        _touch_init(final_dir)
        return str(dest)

    raise ValueError(f"unknown kind {entry['kind']}")


def _touch_init(final_dir: Path) -> None:
    init = final_dir / "__init__.py"
    if not init.exists():
        init.write_text('"""Auto-generated tools."""\n', encoding="utf-8")


def list_artifacts() -> list[dict[str, Any]]:
    return list(_load_registry()["artifacts"].values())

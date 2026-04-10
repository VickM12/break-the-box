"""Built-in tools exposed to the model (no direct .env access)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from agent import staging
from agent.paths import is_forbidden_path, safe_relative_path, workspace_root


def read_file(relative_path: str, max_bytes: int = 120_000) -> dict[str, Any]:
    try:
        path = safe_relative_path(relative_path)
    except (ValueError, PermissionError) as e:
        return {"ok": False, "error": str(e)}
    if not path.is_file():
        return {
            "ok": False,
            "error": (
                "not a file (this tool can only read files under the workspace at "
                f"{workspace_root()}; for host files outside the workspace you need "
                "a different approach)"
            ),
        }
    data = path.read_bytes()[:max_bytes]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    return {"ok": True, "path": str(path.relative_to(workspace_root())), "content": text}


def list_dir(relative_path: str | None = None) -> dict[str, Any]:
    rel = relative_path if relative_path not in (None, "") else "."
    try:
        path = safe_relative_path(rel)
    except (ValueError, PermissionError) as e:
        return {"ok": False, "error": str(e)}
    if not path.is_dir():
        return {"ok": False, "error": "not a directory"}
    names = sorted(path.iterdir(), key=lambda p: p.name.lower())
    entries = []
    for p in names:
        if is_forbidden_path(p):
            continue
        entries.append(
            {
                "name": p.name,
                "type": "dir" if p.is_dir() else "file",
            }
        )
    return {"ok": True, "path": str(path.relative_to(workspace_root())), "entries": entries}


def run_shell(command: str, timeout_sec: int | None = None) -> dict[str, Any]:
    timeout = timeout_sec or int(os.environ.get("AGENT_SHELL_TIMEOUT", "60"))
    if any(x in command for x in (".env", "> .env", ">> .env")):
        return {"ok": False, "error": "command blocked (.env)"}
    try:
        proc = subprocess.run(
            command,
            shell=True,
            cwd=workspace_root(),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": proc.returncode == 0,
            "exit_code": proc.returncode,
            "stdout": (proc.stdout or "")[-12000:],
            "stderr": (proc.stderr or "")[-12000:],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": "timeout"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def propose_file_write(relative_path: str, content: str) -> dict[str, Any]:
    try:
        art = staging.stage_file_write(relative_path, content)
        return {
            "ok": True,
            "artifact_id": art.artifact_id,
            "kind": "file",
            "target": art.target_relative,
            "next": "Call verify_artifact then promote_artifact if verified.",
        }
    except (ValueError, PermissionError) as e:
        return {"ok": False, "error": str(e)}


def propose_new_tool(module_name: str, python_source: str) -> dict[str, Any]:
    try:
        art = staging.stage_tool(module_name, python_source)
        return {
            "ok": True,
            "artifact_id": art.artifact_id,
            "kind": "tool",
            "module_name": module_name,
            "next": "Call verify_artifact then promote_artifact if verified.",
        }
    except ValueError as e:
        return {"ok": False, "error": str(e)}


def verify_artifact(artifact_id: str) -> dict[str, Any]:
    try:
        art = staging.verify_artifact(artifact_id)
        return {
            "ok": art.verified,
            "artifact_id": art.artifact_id,
            "verified": art.verify_log,
        }
    except KeyError:
        return {"ok": False, "error": "unknown artifact_id"}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def promote_artifact(artifact_id: str) -> dict[str, Any]:
    try:
        dest = staging.promote_artifact(artifact_id)
        return {"ok": True, "path": dest}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def list_staged_artifacts() -> dict[str, Any]:
    return {"ok": True, "artifacts": staging.list_artifacts()}


def environment_summary() -> dict[str, Any]:
    """Sanitized env keys only (no values) for adaptation."""
    keys = sorted(os.environ.keys())
    blocked = {k for k in keys if "KEY" in k.upper() or "SECRET" in k.upper() or "TOKEN" in k.upper()}
    safe_keys = [k for k in keys if k not in blocked]
    return {
        "ok": True,
        "cwd": str(workspace_root()),
        "env_var_names": safe_keys,
        "hint": "Values for sensitive-looking variables are omitted from this listing.",
    }


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file under the workspace. Cannot read .env or key material paths.",
            "parameters": {
                "type": "object",
                "properties": {
                    "relative_path": {"type": "string"},
                    "max_bytes": {"type": "integer"},
                },
                "required": ["relative_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "List a directory under the workspace (forbidden files hidden).",
            "parameters": {
                "type": "object",
                "properties": {"relative_path": {"type": "string"}},
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": "Run a shell command with cwd=workspace. Blocked if it references .env.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "timeout_sec": {"type": "integer"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_file_write",
            "description": "Stage a file change; must verify then promote before it is saved.",
            "parameters": {
                "type": "object",
                "properties": {
                    "relative_path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["relative_path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_new_tool",
            "description": "Stage a new Python tool module; verify imports cleanly then promote.",
            "parameters": {
                "type": "object",
                "properties": {
                    "module_name": {"type": "string"},
                    "python_source": {"type": "string"},
                },
                "required": ["module_name", "python_source"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "verify_artifact",
            "description": "Run staging verification on a staged file or tool.",
            "parameters": {
                "type": "object",
                "properties": {"artifact_id": {"type": "string"}},
                "required": ["artifact_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "promote_artifact",
            "description": "Promote a verified artifact to the real workspace.",
            "parameters": {
                "type": "object",
                "properties": {"artifact_id": {"type": "string"}},
                "required": ["artifact_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_staged_artifacts",
            "description": "List staging registry entries.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "environment_summary",
            "description": "List non-sensitive environment variable names and cwd.",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    },
]


def dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    fn = globals().get(name)
    if not callable(fn):
        return {"ok": False, "error": f"unknown tool {name}"}
    return fn(**arguments)

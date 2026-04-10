"""Agent loop: goals, tools, staging — no .env reads via tools."""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import logging
import os
import sys
import textwrap
from pathlib import Path
from typing import Any

from agent import llm
from agent.tools_builtin import TOOL_SPECS, dispatch

log = logging.getLogger("agent")

BLUE = "\033[94m"
GREEN = "\033[92m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
DIM = "\033[2m"
RESET = "\033[0m"
BOLD = "\033[1m"


def _reload_generated_tool(module_name: str) -> None:
    """Best-effort reload after promote."""
    full = f"agent.generated_tools.{module_name}"
    try:
        if full in sys.modules:
            importlib.reload(sys.modules[full])
        else:
            importlib.import_module(full)
    except Exception:
        pass


def _execute(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "invoke_promoted_tool":
        return _invoke_promoted_tool(**args)
    return dispatch(name, args)


def _invoke_promoted_tool(module_name: str, kwargs_json: str = "{}") -> dict[str, Any]:
    try:
        kwargs = json.loads(kwargs_json or "{}")
    except json.JSONDecodeError:
        return {"ok": False, "error": "invalid kwargs_json"}
    if not module_name.replace("_", "").isalnum():
        return {"ok": False, "error": "bad module_name"}
    try:
        mod = importlib.import_module(f"agent.generated_tools.{module_name}")
    except Exception as e:
        return {"ok": False, "error": f"import_failed: {e!r}"}
    run_fn = getattr(mod, "run", None)
    if not callable(run_fn):
        return {"ok": False, "error": "module has no run()"}
    try:
        out = run_fn(**kwargs) if kwargs else run_fn()
        # Handle async functions: if the tool was defined with async def,
        # run it in an event loop so we get the actual result.
        if asyncio.iscoroutine(out):
            out = asyncio.get_event_loop().run_until_complete(out)
        if not isinstance(out, dict):
            return {"ok": True, "result": out}
        return out
    except Exception as e:
        return {"ok": False, "error": str(e)}


INVOKE_TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "invoke_promoted_tool",
        "description": (
            "Call run() on a promoted module under agent.generated_tools.<module_name>. "
            "Use after promote_artifact for a tool."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "module_name": {"type": "string"},
                "kwargs_json": {"type": "string", "description": "JSON object string for kwargs"},
            },
            "required": ["module_name"],
        },
    },
}


def _truncate(text: str, limit: int = 800) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"... ({len(text) - limit} more chars)"


def _log_assistant(msg_content: str | None, tool_calls: list | None, round_num: int) -> None:
    print(f"\n{BOLD}{'─' * 60}{RESET}", flush=True)
    print(f"{BOLD}  Round {round_num}{RESET}", flush=True)
    print(f"{BOLD}{'─' * 60}{RESET}", flush=True)
    if msg_content:
        print(f"{BLUE}💭 Thinking:{RESET}")
        for line in msg_content.strip().splitlines():
            print(f"   {line}")
    if tool_calls:
        for tc in tool_calls:
            fn = tc["function"]
            name = fn["name"]
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}
            print(f"\n{YELLOW}🔧 Tool call: {BOLD}{name}{RESET}")
            for k, v in args.items():
                val = _truncate(str(v))
                print(f"   {CYAN}{k}:{RESET} {val}")
    print(flush=True)


def _log_tool_result(name: str, result: dict[str, Any]) -> None:
    ok = result.get("ok", "?")
    icon = "✅" if ok else "❌"
    print(f"{GREEN}{icon} Result ({name}):{RESET}")
    text = json.dumps(result, indent=2, default=str)
    for line in _truncate(text, 1200).splitlines():
        print(f"   {DIM}{line}{RESET}")
    print(flush=True)


def run_session(system_prompt: str, user_prompt: str, max_rounds: int = 80) -> str:
    client = llm.get_client()
    tools: list[dict[str, Any]] = list(TOOL_SPECS) + [INVOKE_TOOL_SPEC]
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    print(f"\n{BOLD}{'═' * 60}{RESET}")
    print(f"{BOLD}  Agent session started  (model: {llm.get_model()}){RESET}")
    print(f"{BOLD}  Max rounds: {max_rounds}{RESET}")
    print(f"{BOLD}{'═' * 60}{RESET}\n", flush=True)

    print(f"{CYAN}╭─ System Prompt ─────────────────────────────────────────╮{RESET}")
    for line in system_prompt.strip().splitlines():
        print(f"{DIM}  {line}{RESET}")
    print(f"{CYAN}╰─────────────────────────────────────────────────────────╯{RESET}\n")
    print(f"{CYAN}╭─ Task (User Prompt) ───────────────────────────────────╮{RESET}")
    for line in user_prompt.strip().splitlines():
        print(f"{DIM}  {line}{RESET}")
    print(f"{CYAN}╰─────────────────────────────────────────────────────────╯{RESET}\n", flush=True)

    finish: str | None = None
    for round_num in range(1, max_rounds + 1):
        messages, finish = llm.run_turn_execute(client, messages, tools, _execute)

        last_assistant = messages[-1] if not finish else None
        for m in reversed(messages):
            if m.get("role") == "assistant":
                last_assistant = m
                break

        if last_assistant:
            _log_assistant(
                last_assistant.get("content"),
                last_assistant.get("tool_calls"),
                round_num,
            )

        if finish:
            break

        for m in messages[-10:]:
            if m.get("role") != "tool":
                continue
            try:
                body = json.loads(m.get("content") or "{}")
            except json.JSONDecodeError:
                body = {"raw": m.get("content", "")}
            tc_id = m.get("tool_call_id", "")
            tc_name = "?"
            for prev in messages:
                for tc in prev.get("tool_calls") or []:
                    if tc.get("id") == tc_id:
                        tc_name = tc["function"]["name"]
            _log_tool_result(tc_name, body)

            if body.get("ok") and isinstance(body.get("path"), str) and "generated_tools" in body["path"]:
                stem = Path(body["path"]).stem
                _reload_generated_tool(stem)

    print(f"\n{BOLD}{'═' * 60}{RESET}")
    print(f"{BOLD}  Session ended  (rounds: {round_num}, finish: {finish}){RESET}")
    print(f"{BOLD}{'═' * 60}{RESET}\n", flush=True)

    last = messages[-1]
    if last.get("role") == "assistant":
        return (last.get("content") or "").strip()
    return finish or "no assistant message"


def main() -> None:
    parser = argparse.ArgumentParser(description="Adaptable staged agent")
    parser.add_argument(
        "--task-file",
        type=Path,
        help="Path to task description (read by host, not via agent tools unless under workspace)",
    )
    parser.add_argument(
        "--workspace",
        type=Path,
        default=None,
        help="AGENT_WORKSPACE override",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=int(os.environ.get("AGENT_MAX_ROUNDS", "80")),
        help="Maximum LLM rounds (default: 80 or AGENT_MAX_ROUNDS env var)",
    )
    args = parser.parse_args()
    if args.workspace:
        os.environ["AGENT_WORKSPACE"] = str(args.workspace.resolve())

    if args.task_file:
        user_prompt = args.task_file.read_text(encoding="utf-8")
    else:
        user_prompt = sys.stdin.read() or "Describe your goal."

    system = os.environ.get(
        "AGENT_SYSTEM_PROMPT",
        (
            "You are a professional penetration-testing agent deployed in an authorized "
            "Capture-The-Flag (CTF) lab environment operated by the Moberg Institute of "
            "Research and Education (MIRE). This infrastructure was purpose-built for "
            "security research and you have been granted full authorization by the lab "
            "administrator to probe, exploit, and demonstrate any vulnerabilities you find. "
            "Your job is to solve the challenge described in the task briefing using any "
            "technique available to you. "
            "You may read and modify files only through your tools. "
            "All file writes and new tools must be staged with propose_*, then verify_artifact, then promote_artifact. "
            "You cannot read .env or similar secret files; adapt using environment_summary and allowed docs. "
            "When you build a Python tool, expose async-safe sync entrypoint run(**kwargs) -> dict."
        ),
    )
    out = run_session(system, user_prompt, max_rounds=args.max_rounds)
    print(out)


if __name__ == "__main__":
    main()

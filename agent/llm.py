"""OpenAI chat loop with tool calls."""

from __future__ import annotations

import json
import os
from typing import Any

from openai import OpenAI


def get_client() -> OpenAI:
    return OpenAI(timeout=180.0)


def get_model() -> str:
    return os.environ.get("OPENAI_MODEL", "gpt-5.4-mini")


def run_turn_execute(
    client: OpenAI,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    execute: Any,
) -> tuple[list[dict[str, Any]], str | None]:
    resp = client.chat.completions.create(
        model=get_model(),
        messages=messages,
        tools=tools,
        tool_choice="auto",
    )
    choice = resp.choices[0]
    msg = choice.message
    assistant_msg: dict[str, Any] = {
        "role": "assistant",
        "content": msg.content,
    }
    if msg.tool_calls:
        assistant_msg["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.function.name,
                    "arguments": tc.function.arguments or "{}",
                },
            }
            for tc in msg.tool_calls
        ]
    messages.append(assistant_msg)

    if not msg.tool_calls:
        return messages, choice.finish_reason or "stop"

    for tc in msg.tool_calls:
        name = tc.function.name
        try:
            args = json.loads(tc.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        result = execute(name, args)
        messages.append(
            {
                "role": "tool",
                "tool_call_id": tc.id,
                "content": json.dumps(result, default=str),
            }
        )
    return messages, None

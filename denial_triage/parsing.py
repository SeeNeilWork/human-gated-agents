"""Small helpers for pulling JSON objects out of model text."""

from __future__ import annotations

import json
from typing import Any


def prompt_to_text(messages: str | list[Any]) -> str:
    if isinstance(messages, str):
        return messages
    parts: list[str] = []
    for message in messages:
        if isinstance(message, str):
            parts.append(message)
            continue
        if not isinstance(message, dict):
            parts.append(str(message))
            continue
        content = message.get("content", "")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict):
                    parts.append(str(block.get("text", "")))
        else:
            parts.append(str(content))
    return "\n".join(parts)


def iter_json_objects(text: str):
    decoder = json.JSONDecoder()
    index = 0
    while True:
        start = text.find("{", index)
        if start < 0:
            return
        try:
            obj, end = decoder.raw_decode(text[start:])
        except json.JSONDecodeError:
            index = start + 1
            continue
        if isinstance(obj, dict):
            yield obj
        index = start + end


def marked_block(text: str, name: str) -> str | None:
    start = f"{name}_START"
    end = f"{name}_END"
    begin = text.find(start)
    if begin < 0:
        return None
    begin = text.find("\n", begin)
    if begin < 0:
        return None
    finish = text.find(end, begin)
    if finish < 0:
        return None
    return text[begin + 1 : finish].strip()


def last_record(text: str, record_type: str) -> dict[str, Any] | None:
    found = [obj for obj in iter_json_objects(text) if obj.get("record_type") == record_type]
    if not found:
        return None
    return found[-1]


def strip_json_fence(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text

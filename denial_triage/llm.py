"""Offline model by default, optional OpenAI-compatible endpoint."""

from __future__ import annotations

import os
from typing import Any

import httpx
from crewai import BaseLLM
from pydantic import PrivateAttr

from denial_triage.offline_model import active_kb, respond
from denial_triage.parsing import prompt_to_text
from denial_triage.tracking import RunTracker, estimate_tokens


class DeterministicLLM(BaseLLM):
    """CrewAI adapter around the offline model."""

    _tracker: RunTracker = PrivateAttr()
    _kb: Any = PrivateAttr(default=None)

    def __init__(self, tracker: RunTracker, kb: Any) -> None:
        super().__init__(
            model="offline/deterministic",
            temperature=0,
            provider="offline",
            context_window_size=32000,
        )
        self._tracker = tracker
        self._kb = kb

    def call(
        self,
        messages: str | list[Any],
        tools: list[dict[str, Any]] | None = None,
        callbacks: list[Any] | None = None,
        available_functions: dict[str, Any] | None = None,
        from_task: Any | None = None,
        from_agent: Any | None = None,
        response_model: type[Any] | None = None,
    ) -> str:
        import time

        started = time.perf_counter()
        prompt = prompt_to_text(messages)
        token = active_kb.set(self._kb)
        try:
            answer = respond(prompt)
        finally:
            active_kb.reset(token)
        self._tracker.add(
            agent=_agent_name(from_agent),
            prompt_tokens=estimate_tokens(prompt),
            completion_tokens=estimate_tokens(answer),
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        return answer

    def get_input_tokens_count(
        self,
        messages: str | list[Any],
        tools: list[dict[str, Any]] | None = None,
        response_model: type[Any] | None = None,
    ) -> int:
        return estimate_tokens(prompt_to_text(messages))


class HostedLLM(BaseLLM):
    """POST ``{LLM_BASE_URL}/chat/completions`` and record usage."""

    _tracker: RunTracker = PrivateAttr()
    _timeout: float = PrivateAttr(default=60.0)

    def __init__(self, tracker: RunTracker, *, model: str, base_url: str, api_key: str) -> None:
        super().__init__(
            model=model,
            temperature=0,
            base_url=base_url.rstrip("/"),
            api_key=api_key,
            provider="openai-compatible",
            context_window_size=32000,
        )
        self._tracker = tracker
        self._timeout = 60.0

    def call(
        self,
        messages: str | list[Any],
        tools: list[dict[str, Any]] | None = None,
        callbacks: list[Any] | None = None,
        available_functions: dict[str, Any] | None = None,
        from_task: Any | None = None,
        from_agent: Any | None = None,
        response_model: type[Any] | None = None,
    ) -> str:
        import time

        started = time.perf_counter()
        payload_messages = _as_chat_messages(messages)
        prompt = prompt_to_text(messages)
        response = httpx.post(
            f"{self.base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "temperature": 0,
                "messages": payload_messages,
            },
            timeout=self._timeout,
        )
        response.raise_for_status()
        body = response.json()
        answer = str(body["choices"][0]["message"]["content"])
        usage = body.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or estimate_tokens(prompt))
        completion_tokens = int(usage.get("completion_tokens") or estimate_tokens(answer))
        self._tracker.add(
            agent=_agent_name(from_agent),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=(time.perf_counter() - started) * 1000,
        )
        return answer

    def get_input_tokens_count(
        self,
        messages: str | list[Any],
        tools: list[dict[str, Any]] | None = None,
        response_model: type[Any] | None = None,
    ) -> int:
        return estimate_tokens(prompt_to_text(messages))


def build_llm(tracker: RunTracker, kb: Any) -> BaseLLM:
    """Use the hosted endpoint only when base URL, key, and model are all set.

    ``OPENAI_API_KEY`` is intentionally ignored so a key sitting in the
    environment does not turn the demo into a paid call.
    """
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    api_key = os.environ.get("LLM_API_KEY", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    provided = [bool(base_url), bool(api_key), bool(model)]
    if any(provided) and not all(provided):
        raise RuntimeError(
            "Set all of LLM_BASE_URL, LLM_API_KEY, and LLM_MODEL, or leave all three blank "
            "to use the offline model."
        )
    if all(provided):
        prompt_price, completion_price = _prices_from_env()
        tracker.model = model
        tracker.prompt_usd_per_1k = prompt_price
        tracker.completion_usd_per_1k = completion_price
        return HostedLLM(
            tracker,
            model=model,
            base_url=base_url,
            api_key=api_key,
        )
    return DeterministicLLM(tracker, kb)


def _prices_from_env() -> tuple[float, float]:
    return (
        _float_env("LLM_PROMPT_USD_PER_1K"),
        _float_env("LLM_COMPLETION_USD_PER_1K"),
    )


def _float_env(name: str) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return 0.0
    try:
        value = float(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be a number.") from exc
    if value < 0:
        raise RuntimeError(f"{name} cannot be negative.")
    return value


def _agent_name(agent: Any) -> str:
    role = getattr(agent, "role", None)
    return str(role) if role else "unknown"


def _as_chat_messages(messages: str | list[Any]) -> list[dict[str, str]]:
    if isinstance(messages, str):
        return [{"role": "user", "content": messages}]
    converted: list[dict[str, str]] = []
    for message in messages:
        if isinstance(message, str):
            converted.append({"role": "user", "content": message})
            continue
        if isinstance(message, dict):
            content = message.get("content", "")
            if not isinstance(content, str):
                content = prompt_to_text([message])
            converted.append(
                {
                    "role": str(message.get("role") or "user"),
                    "content": content,
                }
            )
    return converted or [{"role": "user", "content": prompt_to_text(messages)}]

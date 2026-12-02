"""Offline by default. A hosted model is opt-in and its cost math is explicit."""

import httpx
import pytest
from denial_triage.llm import HostedLLM, build_llm
from denial_triage.offline_model import respond
from denial_triage.tracking import RunTracker


def test_build_llm_stays_offline_even_if_an_openai_key_is_set(runtime, monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-used")
    tracker = RunTracker(model="offline/deterministic")
    llm = build_llm(tracker, runtime.kb)
    assert llm.model == "offline/deterministic"


def test_partial_hosted_config_is_rejected(runtime, monkeypatch) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    with pytest.raises(RuntimeError, match="all three"):
        build_llm(RunTracker(model="offline/deterministic"), runtime.kb)


def test_hosted_call_records_usage(monkeypatch) -> None:
    tracker = RunTracker(model="example-model", prompt_usd_per_1k=0.5, completion_usd_per_1k=1.5)

    class FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [{"message": {"content": "Thought: ok\nFinal Answer: {\"ok\": true}"}}],
                "usage": {"prompt_tokens": 2000, "completion_tokens": 1000},
            }

    def fake_post(url, headers, json, timeout):  # noqa: A002
        assert url == "https://example.invalid/v1/chat/completions"
        assert headers["Authorization"] == "Bearer test-key"
        assert json["model"] == "example-model"
        assert timeout == 60.0
        return FakeResponse()

    monkeypatch.setattr(httpx, "post", fake_post)
    llm = HostedLLM(
        tracker,
        model="example-model",
        base_url="https://example.invalid/v1",
        api_key="test-key",
    )
    answer = llm.call("Say hello")
    assert "Final Answer" in answer
    metrics = tracker.finish(wall_clock_ms=20)
    assert metrics.total_prompt_tokens == 2000
    assert metrics.total_completion_tokens == 1000
    assert metrics.total_cost_usd == 2.5


def test_tracker_cost_formula() -> None:
    tracker = RunTracker(model="m", prompt_usd_per_1k=0.5, completion_usd_per_1k=1.5)
    tracker.add(agent="intake", prompt_tokens=2000, completion_tokens=1000, latency_ms=10)
    metrics = tracker.finish(wall_clock_ms=12)
    assert metrics.total_cost_usd == 2.5
    assert metrics.wall_clock_ms == 12


def test_offline_model_refuses_an_unmarked_prompt() -> None:
    with pytest.raises(RuntimeError, match="TASK_KIND"):
        respond("Write an appeal and send it.")


def test_negative_price_is_rejected(monkeypatch, runtime) -> None:
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_API_KEY", "test")
    monkeypatch.setenv("LLM_MODEL", "example")
    monkeypatch.setenv("LLM_PROMPT_USD_PER_1K", "-1")
    with pytest.raises(RuntimeError, match="cannot be negative"):
        build_llm(RunTracker(model="offline/deterministic"), runtime.kb)

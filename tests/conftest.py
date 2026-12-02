import os

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_DISABLE_TRACKING", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TESTING", "true")

from pathlib import Path

import pytest
from denial_triage.pipeline import Runtime

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.fixture
def runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Runtime:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("LLM_BASE_URL", raising=False)
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.delenv("LLM_PROMPT_USD_PER_1K", raising=False)
    monkeypatch.delenv("LLM_COMPLETION_USD_PER_1K", raising=False)
    return Runtime(var=tmp_path / "var", data=DATA)

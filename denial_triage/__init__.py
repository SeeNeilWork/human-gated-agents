"""Human-gated triage of synthetic denied claims.

CrewAI telemetry is turned off unless the process already chose otherwise.
This workflow does not need to report runs anywhere to function.
"""

from __future__ import annotations

import os

os.environ.setdefault("CREWAI_DISABLE_TELEMETRY", "true")
os.environ.setdefault("CREWAI_DISABLE_TRACKING", "true")
os.environ.setdefault("OTEL_SDK_DISABLED", "true")

__version__ = "0.1.0"

"""Load the synthetic denial file."""

from __future__ import annotations

import json
from pathlib import Path

from denial_triage.models import DenialCase


def load_cases(path: Path) -> list[DenialCase]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError(f"{path} must be a JSON list of denials.")
    return [DenialCase.model_validate(item) for item in payload]

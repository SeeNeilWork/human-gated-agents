"""Locate the synthetic data set and the local working directories."""

from __future__ import annotations

import os
from pathlib import Path


def repo_root() -> Path:
    """Directory that contains ``data/`` when this file lives in the checkout."""
    return Path(__file__).resolve().parents[1]


def data_dir() -> Path:
    override = os.environ.get("DENIAL_TRIAGE_DATA", "").strip()
    if override:
        path = Path(override)
    else:
        path = repo_root() / "data"
    if not path.is_dir():
        raise FileNotFoundError(
            f"Synthetic data directory not found at {path}. "
            "Run from the repository root or set DENIAL_TRIAGE_DATA."
        )
    return path


def var_dir() -> Path:
    override = os.environ.get("DENIAL_TRIAGE_VAR", "").strip()
    path = Path(override) if override else Path.cwd() / "var"
    path.mkdir(parents=True, exist_ok=True)
    return path

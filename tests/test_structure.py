"""The dispatch path is not something a caller can reach by accident."""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "denial_triage"


def _calls(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found.append(ast.unparse(node.func))
    return found


def test_only_the_gate_mints_seals() -> None:
    for path in ROOT.glob("*.py"):
        calls = _calls(path)
        minted = [
            call
            for call in calls
            if "ApprovalSeal._issue" in call or call.endswith("_issue")
        ]
        if path.name == "gate.py":
            assert any("ApprovalSeal._issue" in call for call in minted)
        else:
            assert minted == []


def test_only_the_outbox_writes_dispatch_files() -> None:
    writers = []
    for path in ROOT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "def deliver" in text or ".deliver(" in text:
            writers.append(path.name)
    assert "deliver(" in (ROOT / "outbox.py").read_text(encoding="utf-8")
    assert writers == ["gate.py", "outbox.py"] or set(writers) == {"gate.py", "outbox.py"}


def test_http_client_is_limited_to_the_optional_model() -> None:
    for path in ROOT.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        if path.name == "llm.py":
            assert "httpx" in text
            continue
        assert "httpx" not in text
        assert "requests" not in text
        assert "smtplib" not in text

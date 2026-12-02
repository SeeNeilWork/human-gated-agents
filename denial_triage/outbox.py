"""The only writer that is allowed to put a finished item in the outbox.

``deliver`` checks an approval seal. A bad seal raises and leaves the
directory untouched. There is no other write method.
"""

from __future__ import annotations

import hmac
import json
from hashlib import sha256
from pathlib import Path

from denial_triage.models import ACTIONS


class GateError(PermissionError):
    """A dispatch was attempted without a valid, unused approval."""


class ApprovalSeal:
    """HMAC seal minted by ``ApprovalGate``. Not constructable from outside."""

    __slots__ = ("_payload", "_signature")

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise GateError(
            "Approval seals cannot be constructed. "
            "ApprovalGate.decide() is the only issuer, and only after a person approves or edits."
        )

    @classmethod
    def _issue(cls, payload: dict[str, object], secret: bytes) -> ApprovalSeal:
        seal = object.__new__(cls)
        body = _canonical(payload)
        object.__setattr__(seal, "_payload", payload)
        object.__setattr__(seal, "_signature", hmac.new(secret, body, sha256).digest())
        return seal


class Outbox:
    def __init__(self, directory: Path, secret: bytes) -> None:
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise GateError("Outbox secret must be at least 32 bytes.")
        self.directory = directory
        self._secret = secret
        self.directory.mkdir(parents=True, exist_ok=True)

    def files(self) -> list[Path]:
        return sorted(path for path in self.directory.glob("*.md") if path.is_file())

    def deliver(self, seal: ApprovalSeal) -> Path:
        payload = self._verify(seal)
        run_id = str(payload["run_id"])
        if run_id in self._ledger():
            raise GateError(f"Run {run_id} was already written to the outbox.")
        case_id = str(payload["case_id"])
        destination = self.directory / f"{case_id}__{run_id}.md"
        if destination.exists():
            raise GateError(f"Outbox file already exists: {destination.name}")
        temporary = destination.with_suffix(".md.tmp")
        temporary.write_text(_render(payload), encoding="utf-8")
        temporary.replace(destination)
        self._append_ledger(run_id)
        return destination

    def _verify(self, seal: ApprovalSeal) -> dict[str, object]:
        if type(seal) is not ApprovalSeal:
            raise GateError("Refusing an object that is not an approval seal.")
        payload = getattr(seal, "_payload", None)
        signature = getattr(seal, "_signature", None)
        if not isinstance(payload, dict) or not isinstance(signature, bytes):
            raise GateError("Approval seal is incomplete.")
        if payload.get("decision") not in {"approve", "edit"}:
            raise GateError("Only an approve or edit decision can be written to the outbox.")
        if payload.get("action") not in ACTIONS:
            raise GateError("Seal names an action this workflow does not send.")
        for key in ("run_id", "case_id", "actor", "reason", "body", "nonce"):
            if not payload.get(key):
                raise GateError(f"Approval seal is missing {key}.")
        expected = hmac.new(self._secret, _canonical(payload), sha256).digest()
        if not hmac.compare_digest(expected, signature):
            raise GateError("Approval seal does not match this outbox.")
        return payload

    def _ledger_path(self) -> Path:
        return self.directory / ".ledger"

    def _ledger(self) -> set[str]:
        path = self._ledger_path()
        if not path.exists():
            return set()
        lines = path.read_text(encoding="utf-8").splitlines()
        return {line.strip() for line in lines if line.strip()}

    def _append_ledger(self, run_id: str) -> None:
        with self._ledger_path().open("a", encoding="utf-8") as handle:
            handle.write(run_id + "\n")


def _canonical(payload: dict[str, object]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()


def _render(payload: dict[str, object]) -> str:
    flags = payload.get("qa_flags") or []
    flag_lines = "\n".join(f"- {flag}" for flag in flags) if flags else "- none"
    header = [
        "---",
        f"case_id: {payload['case_id']}",
        f"run_id: {payload['run_id']}",
        f"decision: {payload['decision']}",
        f"action: {payload['action']}",
        f"actor: {payload['actor']}",
        f"approved_at: {payload.get('approved_at', '')}",
        f"qa_supported: {str(bool(payload.get('qa_supported'))).lower()}",
        "---",
        "",
        f"Reason: {payload['reason']}",
        "",
        "QA flags at approval:",
        flag_lines,
        "",
        str(payload["body"]).rstrip() + "\n",
    ]
    return "\n".join(header)

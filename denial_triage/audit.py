"""Append-only JSONL audit log.

Each line answers who acted, what they did, when, and why. The file is
only ever appended to.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path

from denial_triage.models import AuditEvent


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def append(
        self,
        *,
        actor: str,
        event: str,
        case_id: str,
        run_id: str,
        reason: str,
        detail: dict[str, object] | None = None,
    ) -> AuditEvent:
        record = AuditEvent(
            event_id=uuid.uuid4().hex,
            at=utc_now(),
            actor=actor,
            event=event,
            case_id=case_id,
            run_id=run_id,
            reason=reason,
            detail=detail or {},
        )
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(record.model_dump_json() + "\n")
        return record

    def read(self) -> list[AuditEvent]:
        if not self.path.exists():
            return []
        events: list[AuditEvent] = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(AuditEvent.model_validate_json(line))
        return events

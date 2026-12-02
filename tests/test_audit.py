"""Audit entries record who, what, when, and why, and the file is append-only."""

from denial_triage.models import HumanDecision

ACTOR = "Ada Reviewer"
REASON = "Matches the cited paragraph."


def test_audit_fields_and_append_only(runtime) -> None:
    case = next(item for item in runtime.load_cases() if item.case_id == "HL-AUTH-002")
    pending = runtime.run_case(case)
    before = runtime.audit.path.read_text(encoding="utf-8")
    runtime.decide(
        pending.run_id,
        HumanDecision(action="approve", actor=ACTOR, reason=REASON),
    )
    after = runtime.audit.path.read_text(encoding="utf-8")
    assert after.startswith(before)
    assert len(after) > len(before)

    events = runtime.audit.read()
    kinds = [event.event for event in events]
    assert kinds[0] == "run_started"
    assert "agent_completed" in kinds
    assert "review_ready" in kinds
    assert "human_decision" in kinds
    assert kinds[-1] == "dispatched"

    for event in events:
        assert event.actor
        assert event.event
        assert event.case_id == "HL-AUTH-002"
        assert event.run_id
        assert event.reason
        assert event.at.endswith("+00:00") or event.at.endswith("Z") or "+" in event.at
        assert event.event_id

    human = next(event for event in events if event.event == "human_decision")
    assert human.actor == ACTOR
    assert human.reason == REASON
    assert human.detail["decision"] == "approve"

    agents = [event.actor for event in events if event.event == "agent_completed"]
    assert agents == [
        "system:intake",
        "system:research",
        "system:drafting",
        "system:qa",
    ]

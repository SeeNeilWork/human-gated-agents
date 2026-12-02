"""The outbox stays empty unless a person approves or approves an edit."""

import pytest
from denial_triage.gate import MAX_REVISION
from denial_triage.grounding import review
from denial_triage.models import Draft, HumanDecision
from denial_triage.outbox import ApprovalSeal, GateError
from denial_triage.pipeline import PipelineError

ACTOR = "Ada Reviewer"
REASON = "Matches the cited paragraph."
FLAGGED_REASON = "The flag is a wording nit and the action still matches the cited rule exactly."


def _case(runtime, case_id="NW-ELIG-001"):
    return next(case for case in runtime.load_cases() if case.case_id == case_id)


def test_running_the_crew_leaves_the_outbox_empty(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    assert runtime.outbox.files() == []
    assert (runtime.pending_dir / f"{pending.run_id}.json").exists()


def test_reject_loops_the_note_back_and_still_does_not_dispatch(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    note = "Say the hold is for eligibility review, not a write-off."
    result = runtime.decide(
        pending.run_id,
        HumanDecision(action="reject", actor=ACTOR, reason=note),
    )
    assert result.status == "rework"
    assert result.pending is not None
    assert result.pending.revision == 2
    assert result.pending.parent_run_id == pending.run_id
    assert note in result.pending.draft.draft_text
    assert result.pending.rework_note == note
    assert runtime.outbox.files() == []
    with pytest.raises(PipelineError):
        runtime.load_pending(pending.run_id)
    assert runtime.load_pending(result.pending.run_id).case.case_id == "NW-ELIG-001"
    events = [event.event for event in runtime.audit.read()]
    assert "dispatched" not in events
    assert "human_decision" in events
    assert "rework_ready" in events


def test_approve_writes_one_file(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    result = runtime.decide(
        pending.run_id,
        HumanDecision(action="approve", actor=ACTOR, reason=REASON),
    )
    assert result.status == "dispatched"
    files = runtime.outbox.files()
    assert len(files) == 1
    body = files[0].read_text(encoding="utf-8")
    assert "NW-ELIG-001" in body
    assert pending.citation.quote in body
    assert f"actor: {ACTOR}" in body
    assert "decision: approve" in body
    with pytest.raises(PipelineError):
        runtime.decide(
            pending.run_id,
            HumanDecision(action="approve", actor=ACTOR, reason=REASON),
        )
    assert len(runtime.outbox.files()) == 1


def test_same_run_cannot_be_delivered_twice(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    decision = HumanDecision(action="approve", actor=ACTOR, reason=REASON)
    runtime.gate.decide(pending, decision, rework=runtime._rework)
    with pytest.raises(GateError):
        runtime.gate.decide(pending, decision, rework=runtime._rework)
    assert len(runtime.outbox.files()) == 1


def test_edit_writes_the_edited_text(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    edited = pending.draft.draft_text.replace(
        "Nothing has been sent.",
        "Nothing has been sent. Hold the patient statement.",
    )
    result = runtime.decide(
        pending.run_id,
        HumanDecision(
            action="edit",
            actor=ACTOR,
            reason="Added an explicit hold sentence.",
            edited_text=edited,
            edited_action="patient_statement_hold",
        ),
    )
    assert result.status == "dispatched"
    body = runtime.outbox.files()[0].read_text(encoding="utf-8")
    assert "Hold the patient statement." in body
    assert "decision: edit" in body


def test_forged_seal_writes_nothing(runtime) -> None:
    with pytest.raises(GateError):
        ApprovalSeal()
    seal = object.__new__(ApprovalSeal)
    object.__setattr__(
        seal,
        "_payload",
        {
            "decision": "approve",
            "run_id": "run_forged",
            "case_id": "NW-ELIG-001",
            "actor": ACTOR,
            "reason": REASON,
            "action": "appeal",
            "body": "sent without a person",
            "nonce": "abc",
        },
    )
    object.__setattr__(seal, "_signature", b"not-a-real-signature")
    with pytest.raises(GateError):
        runtime.outbox.deliver(seal)
    with pytest.raises(GateError):
        runtime.outbox.deliver(object())  # type: ignore[arg-type]
    assert runtime.outbox.files() == []


def test_flagged_draft_needs_a_longer_reason(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    tainted = pending.draft.draft_text + "\nPayment is guaranteed.\n"
    draft = pending.draft.model_copy(update={"draft_text": tainted})
    qa = review(draft, pending.citation, pending.case, runtime.kb)
    assert qa.supported is False
    flagged = pending.model_copy(update={"draft": draft, "qa": qa, "agent_qa": qa})
    runtime._save(flagged)
    with pytest.raises(GateError):
        runtime.decide(
            pending.run_id,
            HumanDecision(action="approve", actor=ACTOR, reason=REASON),
        )
    assert runtime.outbox.files() == []
    result = runtime.decide(
        pending.run_id,
        HumanDecision(action="approve", actor=ACTOR, reason=FLAGGED_REASON),
    )
    assert result.status == "dispatched"
    assert result.qa is not None and result.qa.supported is False
    dispatched = [
        event for event in runtime.audit.read() if event.event == "dispatched"
    ]
    assert dispatched[-1].detail["qa_supported"] is False
    blocked = [event for event in runtime.audit.read() if event.event == "decision_blocked"]
    assert blocked


def test_edit_can_clear_a_flag(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    tainted = pending.draft.draft_text + "\nPayment is guaranteed.\n"
    draft = Draft(
        action=pending.draft.action,
        summary=pending.draft.summary,
        draft_text=tainted,
        rationale=pending.draft.rationale,
    )
    qa = review(draft, pending.citation, pending.case, runtime.kb)
    flagged = pending.model_copy(update={"draft": draft, "qa": qa})
    runtime._save(flagged)
    result = runtime.decide(
        pending.run_id,
        HumanDecision(
            action="edit",
            actor=ACTOR,
            reason="Removed the payment promise.",
            edited_text=pending.draft.draft_text,
            edited_action=pending.draft.action,
        ),
    )
    assert result.status == "dispatched"
    assert result.qa is not None and result.qa.supported is True
    assert "Payment is guaranteed." not in runtime.outbox.files()[0].read_text(encoding="utf-8")


def test_reject_stops_at_the_revision_cap(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    capped = pending.model_copy(update={"revision": MAX_REVISION})
    runtime._save(capped)
    with pytest.raises(GateError):
        runtime.decide(
            pending.run_id,
            HumanDecision(action="reject", actor=ACTOR, reason="Send it around again."),
        )
    assert runtime.outbox.files() == []
    assert runtime.load_pending(pending.run_id).revision == MAX_REVISION


def test_actor_and_reason_are_required(runtime) -> None:
    pending = runtime.run_case(_case(runtime))
    with pytest.raises(GateError):
        runtime.decide(
            pending.run_id,
            HumanDecision(action="approve", actor="x", reason=REASON),
        )
    with pytest.raises(GateError):
        runtime.decide(
            pending.run_id,
            HumanDecision(action="approve", actor=ACTOR, reason="short"),
        )
    assert runtime.outbox.files() == []

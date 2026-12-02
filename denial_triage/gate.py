"""Human approval gate.

``decide`` is the only method that mints a seal. Reject does not.
A flagged draft can still be approved, but the reason has to be long
enough that the audit log shows why the person overrode the flag.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable

from denial_triage.audit import AuditLog, utc_now
from denial_triage.grounding import review
from denial_triage.models import HumanDecision, PendingReview, QAFinding
from denial_triage.outbox import ApprovalSeal, GateError, Outbox
from denial_triage.policy_kb import PolicyKB

MIN_REASON_CHARS = 8
MIN_FLAGGED_REASON_CHARS = 40
MAX_REVISION = 5
_ACTOR = re.compile(r"^[A-Za-z][A-Za-z0-9 .,'-]{1,78}$")

Rework = Callable[[PendingReview, HumanDecision], PendingReview]


class DecisionResult:
    def __init__(
        self,
        *,
        status: str,
        pending: PendingReview | None = None,
        outbox_path: str | None = None,
        qa: QAFinding | None = None,
    ) -> None:
        self.status = status
        self.pending = pending
        self.outbox_path = outbox_path
        self.qa = qa


class ApprovalGate:
    def __init__(self, *, outbox: Outbox, audit: AuditLog, secret: bytes, kb: PolicyKB) -> None:
        self.outbox = outbox
        self.audit = audit
        self.kb = kb
        self._secret = secret

    def decide(
        self,
        pending: PendingReview,
        decision: HumanDecision,
        rework: Rework,
    ) -> DecisionResult:
        actor = decision.actor.strip()
        reason = decision.reason.strip()
        self._check_actor(actor)
        if len(reason) < MIN_REASON_CHARS:
            raise GateError(
                f"A decision needs a reason of at least {MIN_REASON_CHARS} characters."
            )
        if decision.action == "reject":
            if pending.revision >= MAX_REVISION:
                self.audit.append(
                    actor=actor,
                    event="decision_blocked",
                    case_id=pending.case.case_id,
                    run_id=pending.run_id,
                    reason=reason,
                    detail={
                        "attempted": "reject",
                        "why_blocked": (
                            f"Revision cap is {MAX_REVISION}. Edit or approve the current draft."
                        ),
                    },
                )
                raise GateError(
                    f"This draft is already on revision {pending.revision}. "
                    "Reject will not send it around again. Edit it or approve it."
                )
            self._audit_decision(pending, decision, actor, reason, qa=pending.qa)
            revised = rework(pending, decision)
            self.audit.append(
                actor="system:rework",
                event="rework_ready",
                case_id=revised.case.case_id,
                run_id=revised.run_id,
                reason=reason,
                detail={
                    "parent_run_id": pending.run_id,
                    "revision": revised.revision,
                    "action": revised.draft.action,
                },
            )
            return DecisionResult(status="rework", pending=revised, qa=revised.qa)

        final_action = pending.draft.action
        final_text = pending.draft.draft_text
        qa = pending.qa
        if decision.action == "edit":
            if decision.edited_text is None or not decision.edited_text.strip():
                raise GateError("An edit needs the revised draft text.")
            final_text = decision.edited_text
            if decision.edited_action is not None:
                final_action = decision.edited_action
            edited = pending.draft.model_copy(
                update={"action": final_action, "draft_text": final_text}
            )
            qa = review(edited, pending.citation, pending.case, self.kb)
        if not qa.supported and len(reason) < MIN_FLAGGED_REASON_CHARS:
            self.audit.append(
                actor=actor,
                event="decision_blocked",
                case_id=pending.case.case_id,
                run_id=pending.run_id,
                reason=reason,
                detail={
                    "attempted": decision.action,
                    "qa_flags": qa.flags,
                    "why_blocked": (
                        f"Flagged drafts need a reason of at least "
                        f"{MIN_FLAGGED_REASON_CHARS} characters."
                    ),
                },
            )
            raise GateError(
                "This draft has QA flags. Approving it, or approving an edit, "
                f"requires a reason of at least {MIN_FLAGGED_REASON_CHARS} characters "
                "so the audit log records why."
            )
        self._audit_decision(pending, decision, actor, reason, qa=qa, final_action=final_action)
        payload: dict[str, object] = {
            "decision": decision.action,
            "run_id": pending.run_id,
            "case_id": pending.case.case_id,
            "actor": actor,
            "reason": reason,
            "action": final_action,
            "body": final_text,
            "qa_supported": qa.supported,
            "qa_flags": list(qa.flags),
            "nonce": secrets.token_hex(16),
            "approved_at": utc_now(),
        }
        seal = ApprovalSeal._issue(payload, self._secret)
        path = self.outbox.deliver(seal)
        self.audit.append(
            actor=actor,
            event="dispatched",
            case_id=pending.case.case_id,
            run_id=pending.run_id,
            reason=reason,
            detail={
                "outbox_file": path.name,
                "action": final_action,
                "decision": decision.action,
                "qa_supported": qa.supported,
                "qa_flags": list(qa.flags),
            },
        )
        return DecisionResult(status="dispatched", outbox_path=str(path), qa=qa)

    def _check_actor(self, actor: str) -> None:
        if not _ACTOR.fullmatch(actor):
            raise GateError(
                "Actor must be a name of at least two characters "
                "(letters, digits, spaces, and .,'-)."
            )

    def _audit_decision(
        self,
        pending: PendingReview,
        decision: HumanDecision,
        actor: str,
        reason: str,
        *,
        qa: QAFinding,
        final_action: str | None = None,
    ) -> None:
        self.audit.append(
            actor=actor,
            event="human_decision",
            case_id=pending.case.case_id,
            run_id=pending.run_id,
            reason=reason,
            detail={
                "decision": decision.action,
                "final_action": final_action or pending.draft.action,
                "qa_supported": qa.supported,
                "qa_flags": list(qa.flags),
                "approved_with_flags": decision.action != "reject" and not qa.supported,
                "revision": pending.revision,
            },
        )


"""Turn a review form into a decision. Shared by the CLI and the Streamlit page.

If the text or the action changed, the decision is an edit. Approve is only
for the draft the agents produced.
"""

from __future__ import annotations

from denial_triage.models import Action, HumanDecision


def build_decision(
    *,
    choice: str,
    actor: str,
    reason: str,
    original_text: str,
    edited_text: str,
    original_action: Action,
    edited_action: Action,
) -> HumanDecision:
    if choice not in {"approve", "reject"}:
        raise ValueError("choice must be approve or reject.")
    if choice == "reject":
        return HumanDecision(action="reject", actor=actor, reason=reason)
    text_changed = edited_text.strip() != original_text.strip()
    action_changed = edited_action != original_action
    if text_changed or action_changed:
        return HumanDecision(
            action="edit",
            actor=actor,
            reason=reason,
            edited_text=edited_text,
            edited_action=edited_action,
        )
    return HumanDecision(action="approve", actor=actor, reason=reason)

"""Check a draft against the passage it claims to rest on.

The QA agent is asked to do this. The pipeline runs the same checks again
and keeps any flag the agent forgot, so a cheerful "looks fine" cannot
erase a mismatch.
"""

from __future__ import annotations

import re

from denial_triage.models import Citation, DenialCase, Draft, QAFinding
from denial_triage.policy_kb import PolicyKB, Section, apply_rule

_MONEY = re.compile(r"\b\d+\.\d{2}\b")
_BANNED = (
    "payment is guaranteed",
    "guaranteed to be paid",
    "payer will pay",
    "will be paid in full",
    "we have confirmed coverage",
    "symptom duration was",
)


def review(draft: Draft, citation: Citation, case: DenialCase, kb: PolicyKB) -> QAFinding:
    flags: list[str] = []
    try:
        raw = kb.raw(citation.source_file)
    except Exception as exc:  # PolicyError is a ValueError; keep the message.
        flags.append(f"Policy file could not be read: {exc}")
        raw = ""
    if raw and citation.quote not in raw:
        flags.append("The citation quote does not appear in the policy file.")
    section = _section_or_none(kb, citation)
    if section is not None:
        expected, expected_quote = apply_rule(case.file_notes, section)
        if draft.action != expected:
            flags.append(
                f"The draft action is {draft.action}; the decision rule in "
                f"the cited section selects {expected}."
            )
        if citation.quote != expected_quote:
            flags.append(
                "The citation is not the paragraph that matches the notes "
                "under the decision rule."
            )
    if citation.quote and citation.quote not in draft.draft_text:
        flags.append("The draft does not include the cited passage.")
    if case.case_id not in draft.draft_text:
        flags.append("The draft does not name the case id.")
    lowered = draft.draft_text.lower()
    for phrase in _BANNED:
        if phrase in lowered:
            flags.append(f"The draft uses unsupported language: {phrase!r}.")
    allowed_amounts = {
        case.billed_amount,
        case.allowed_amount,
        case.paid_amount,
    }
    for amount in _MONEY.findall(draft.draft_text):
        if amount not in allowed_amounts and amount not in _amounts_in(case.file_notes):
            flags.append(f"The draft mentions {amount}, which is not on the case or in the notes.")
    supported = not flags
    if supported:
        rationale = (
            "The draft action matches the decision rule, the quote is in the "
            "policy file, and the draft does not add a payment promise or a "
            "clinical fact."
        )
    else:
        rationale = "The draft does not stay inside the cited passage."
    return QAFinding(supported=supported, flags=flags, rationale=rationale)


def merge_qa(authoritative: QAFinding, agent: QAFinding) -> QAFinding:
    """Union the checker's flags with the agent's. The agent cannot clear one."""
    flags: list[str] = []
    for flag in [*authoritative.flags, *agent.flags]:
        if flag not in flags:
            flags.append(flag)
    if not flags:
        rationale = agent.rationale or authoritative.rationale
    elif authoritative.flags:
        rationale = authoritative.rationale
    else:
        rationale = agent.rationale
    return QAFinding(supported=not flags, flags=flags, rationale=rationale)


def _section_or_none(kb: PolicyKB, citation: Citation) -> Section | None:
    try:
        return kb.section(citation.payer, citation.section)
    except Exception:
        return None


def _amounts_in(notes: str) -> set[str]:
    return set(_MONEY.findall(notes))

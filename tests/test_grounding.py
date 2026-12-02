"""QA keeps flags the draft did not earn, and an agent cannot clear them."""

from denial_triage.grounding import merge_qa, review
from denial_triage.models import Draft, QAFinding
from denial_triage.routing import classify


def _pending_parts(runtime):
    case = next(item for item in runtime.load_cases() if item.case_id == "RB-MN-005")
    category = classify(case).category
    citation = runtime.kb.cite(payer=case.payer, category=category, notes=case.file_notes)
    draft = Draft(
        action=citation.matched_action,
        summary="Appeal from the cited rule.",
        draft_text=(
            f"Case {case.case_id}\n"
            f"Billed {case.billed_amount}\n"
            f"\"{citation.quote}\"\n"
            "Synthetic draft for a person to review.\n"
        ),
        rationale="Uses the citation.",
    )
    return case, citation, draft


def test_clean_draft_is_supported(runtime) -> None:
    case, citation, draft = _pending_parts(runtime)
    finding = review(draft, citation, case, runtime.kb)
    assert finding.supported is True
    assert finding.flags == []


def test_unsupported_claims_are_flagged(runtime) -> None:
    case, citation, draft = _pending_parts(runtime)
    bad_quote = citation.model_copy(update={"quote": "This sentence is not in the policy file."})
    bad_action = draft.model_copy(
        update={
            "action": "write_off",
            "draft_text": draft.draft_text + "\nPayment is guaranteed.\nBilled 999.99\n",
        }
    )
    finding = review(bad_action, bad_quote, case, runtime.kb)
    assert finding.supported is False
    joined = " ".join(finding.flags).lower()
    assert "does not appear" in joined
    assert "write_off" in joined
    assert "payment is guaranteed" in joined
    assert "999.99" in joined


def test_agent_cannot_clear_authoritative_flags() -> None:
    authoritative = QAFinding(
        supported=False,
        flags=["The citation quote does not appear in the policy file."],
        rationale="The quote is missing.",
    )
    agent = QAFinding(supported=True, flags=[], rationale="Looks fine.")
    merged = merge_qa(authoritative, agent)
    assert merged.supported is False
    assert merged.flags == authoritative.flags

    extra = QAFinding(
        supported=False,
        flags=["The draft uses unsupported language: 'payer will pay'."],
        rationale="Tone.",
    )
    both = merge_qa(authoritative, extra)
    assert len(both.flags) == 2
    assert merge_qa(extra, extra).flags == extra.flags

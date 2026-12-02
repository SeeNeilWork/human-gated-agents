"""Fill the work note or appeal draft the offline model returns.

A hosted model writes its own text. This module is the offline model's
wording, and it stays inside what the cited paragraph already says.
"""

from __future__ import annotations

from denial_triage.models import ACTION_LABELS, Action, Citation, DenialCase


def render_draft(
    case: DenialCase,
    citation: Citation,
    action: Action,
    rework_note: str | None,
) -> tuple[str, str]:
    label = ACTION_LABELS[action]
    summary = (
        f"{label} for {case.case_id}. "
        f"The {citation.section.replace('_', ' ')} rule in {citation.source_file} selects it."
    )
    rework = ""
    if rework_note:
        rework = (
            "A reviewer sent the previous draft back.\n"
            f"Reviewer note: {rework_note}\n\n"
        )
    rarc = f" / RARC {case.rarc}" if case.rarc else ""
    procedures = ", ".join(case.procedure_codes)
    text = (
        f"{rework}"
        "Synthetic draft for a person to review. This is not a submission.\n"
        "\n"
        f"Case {case.case_id}\n"
        f"Payer: {case.payer} ({case.plan_name})\n"
        f"Patient {case.patient_name} ({case.patient_id}), member {case.member_id}\n"
        f"Claim {case.claim_id}, date of service {case.date_of_service}\n"
        f"Provider: {case.provider_name}\n"
        f"Procedures: {procedures}\n"
        f"Billed {case.billed_amount}, allowed {case.allowed_amount}, paid {case.paid_amount}\n"
        f"Adjustment {case.carc_group}-{case.carc}{rarc}. Payer note: {case.payer_note}\n"
        "\n"
        f"Recommended action: {label}.\n"
        "\n"
        f"Local policy {citation.source_file}, section {citation.section}:\n"
        "\n"
        f"\"{citation.quote}\"\n"
        "\n"
        f"File notes: {case.file_notes}\n"
        "\n"
        f"Next step for a person: {label}. Approve it, edit it, or reject it with a note. "
        "Nothing has been sent.\n"
    )
    return summary, text

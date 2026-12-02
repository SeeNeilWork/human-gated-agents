"""Review queue. Approve, edit, or reject. The page cannot write the outbox itself."""

from __future__ import annotations

import streamlit as st
from denial_triage.grounding import review
from denial_triage.models import ACTION_LABELS, ACTIONS, Action, Draft, PendingReview
from denial_triage.outbox import GateError
from denial_triage.pipeline import PipelineError, Runtime
from denial_triage.review_form import build_decision


def main() -> None:
    st.set_page_config(page_title="Denial review queue", layout="wide")
    st.markdown(_CSS, unsafe_allow_html=True)
    runtime = Runtime()
    st.title("Denial review queue")
    st.caption(
        "Synthetic claims only. The agents draft a next step. "
        "Nothing is written to the outbox until you approve it or approve an edit."
    )

    with st.sidebar:
        st.header("Reviewer")
        actor = st.text_input("Your name", key="actor", placeholder="Ada Reviewer")
        st.markdown(
            "This name is stored on the audit log with the decision, the reason, and the time."
        )
        files = runtime.outbox.files()
        st.metric("Outbox", len(files))
        st.caption("Files appear here only after an approval.")

    pending = runtime.list_pending()
    if not pending:
        st.info("Nothing is waiting. From the repo root, run `denial-triage seed`.")
        _audit_table(runtime, None)
        return

    labels = {
        item.run_id: (
            f"{item.case.case_id}  ·  {item.classification.category.replace('_', ' ')}  ·  "
            f"{ACTION_LABELS[item.draft.action]}"
            + ("  ·  flags" if item.qa.flags else "")
        )
        for item in pending
    }
    selected_id = st.selectbox(
        "Waiting on review",
        options=[item.run_id for item in pending],
        format_func=lambda run_id: labels[run_id],
    )
    item = next(entry for entry in pending if entry.run_id == selected_id)
    _render_case(runtime, item, actor)
    _audit_table(runtime, None)


def _render_case(runtime: Runtime, item: PendingReview, actor: str) -> None:
    case = item.case
    left, right = st.columns([1, 1.3], gap="large")
    with left:
        st.subheader(case.case_id)
        st.markdown(f"**{case.payer}**")
        st.caption(case.plan_name)
        facts = "<br>".join(
            [
                f"Patient {case.patient_name} · <code>{case.patient_id}</code>",
                f"Member <code>{case.member_id}</code> · claim <code>{case.claim_id}</code>",
                f"Date of service {case.date_of_service}",
                f"Provider {case.provider_name}",
                f"Procedures {', '.join(case.procedure_codes)}",
            ]
        )
        st.markdown(facts, unsafe_allow_html=True)
        st.markdown(
            f"**Billed** {case.billed_amount} &nbsp;&nbsp; "
            f"**Allowed** {case.allowed_amount} &nbsp;&nbsp; "
            f"**Paid** {case.paid_amount}"
        )
        st.markdown(
            f"Adjustment **{case.carc_group}-{case.carc}**"
            + (f" · remark {case.rarc}" if case.rarc else "")
        )
        st.markdown(f"Payer note: {case.payer_note}")
        st.markdown(f"File notes: {case.file_notes}")
        st.divider()
        metrics = item.metrics
        tokens = metrics.total_prompt_tokens + metrics.total_completion_tokens
        st.markdown(
            f"**Cost** ${metrics.total_cost_usd:.4f} &nbsp;&nbsp; "
            f"**Tokens** {tokens} &nbsp;&nbsp; "
            f"**Wall** {metrics.wall_clock_ms / 1000:.1f}s"
        )
        st.caption(f"Model {metrics.model} · revision {item.revision} · run {item.run_id}")

    with right:
        st.subheader("Citation")
        st.markdown(
            f"`{item.citation.source_file}` · section `{item.citation.section}`"
        )
        st.markdown(f"> {item.citation.quote}")
        st.caption(item.citation.rationale)

        edited_action = st.selectbox(
            "Action",
            options=list(ACTIONS),
            index=list(ACTIONS).index(item.draft.action),
            format_func=lambda action: ACTION_LABELS[action],
            key=f"action-{item.run_id}",
        )
        edited_text = st.text_area(
            "Draft",
            value=item.draft.draft_text,
            height=340,
            key=f"draft-{item.run_id}",
        )
        finding = _preview(runtime, item, edited_text, edited_action)
        if finding.flags:
            lines = "\n".join(f"- {flag}" for flag in finding.flags)
            st.warning(
                "QA flags\n\n"
                f"{lines}\n\n"
                "You can still approve. The reason has to say why you are "
                "overriding the flag, and that reason is stored on the audit log."
            )
        else:
            st.success(finding.rationale)

        reason = st.text_area(
            "Reason (required)",
            key=f"reason-{item.run_id}",
            height=80,
            placeholder="Why you are approving, editing, or sending this back.",
        )
        approve, reject = st.columns(2)
        with approve:
            do_approve = st.button(
                "Approve",
                type="primary",
                key=f"approve-{item.run_id}",
                use_container_width=True,
            )
        with reject:
            do_reject = st.button(
                "Reject and send back",
                key=f"reject-{item.run_id}",
                use_container_width=True,
            )
        if do_approve or do_reject:
            _apply(
                runtime,
                item,
                actor=actor,
                reason=reason,
                edited_text=edited_text,
                edited_action=edited_action,
                choice="approve" if do_approve else "reject",
            )

    with st.expander("Agent trail"):
        st.markdown(f"**Intake.** {item.classification.rationale}")
        st.markdown(f"**Research.** {item.citation.rationale}")
        st.markdown(f"**Drafting.** {item.draft.rationale}")
        st.markdown(f"**QA.** {item.agent_qa.rationale}")
        if item.rework_note:
            st.markdown(f"**Sent back with this note.** {item.rework_note}")
        st.dataframe(
            [
                {
                    "agent": step.agent,
                    "model": step.model,
                    "prompt tokens": step.prompt_tokens,
                    "completion tokens": step.completion_tokens,
                    "latency ms": step.latency_ms,
                    "cost usd": step.cost_usd,
                }
                for step in item.metrics.steps
            ],
            use_container_width=True,
            hide_index=True,
        )


def _preview(runtime: Runtime, item: PendingReview, text: str, action: Action):
    changed = text.strip() != item.draft.draft_text.strip() or action != item.draft.action
    if not changed:
        return item.qa
    draft = Draft(
        action=action,
        summary=item.draft.summary,
        draft_text=text,
        rationale=item.draft.rationale,
    )
    return review(draft, item.citation, item.case, runtime.kb)


def _apply(
    runtime: Runtime,
    item: PendingReview,
    *,
    actor: str,
    reason: str,
    edited_text: str,
    edited_action: Action,
    choice: str,
) -> None:
    try:
        decision = build_decision(
            choice=choice,
            actor=actor,
            reason=reason,
            original_text=item.draft.draft_text,
            edited_text=edited_text,
            original_action=item.draft.action,
            edited_action=edited_action,
        )
        result = runtime.decide(item.run_id, decision)
    except (GateError, PipelineError, ValueError) as exc:
        st.error(str(exc))
        return
    if result.status == "dispatched":
        st.success(f"Written to the outbox: {result.outbox_path}")
    elif result.pending is not None:
        st.warning(
            f"Sent back as {result.pending.run_id}, revision {result.pending.revision}. "
            "The outbox was not changed."
        )
    st.rerun()


def _audit_table(runtime: Runtime, case_id: str | None) -> None:
    events = runtime.audit.read()
    if case_id:
        events = [event for event in events if event.case_id == case_id]
    st.subheader("Recent audit log")
    if not events:
        st.caption("No audit events yet.")
        return
    st.dataframe(
        [
            {
                "when": event.at,
                "who": event.actor,
                "what": event.event,
                "why": event.reason,
                "case": event.case_id,
                "run": event.run_id,
            }
            for event in reversed(events[-30:])
        ],
        use_container_width=True,
        hide_index=True,
    )


_CSS = """
<style>
    [data-testid="stToolbar"] { display: none; }
    [data-testid="stDecoration"] { display: none; }
    footer { display: none; }
    .block-container { padding-top: 1.4rem; max-width: 1180px; }
    h1 { font-weight: 600; letter-spacing: -0.02em; }
    div[data-testid="stMetric"] {
        background: #ffffff;
        border: 1px solid #e1e6eb;
        border-radius: 8px;
        padding: 0.4rem 0.7rem;
    }
    blockquote {
        border-left: 3px solid #1f4e5f;
        background: #ffffff;
        padding: 0.4rem 0.8rem;
        margin-left: 0;
    }
</style>
"""


if __name__ == "__main__":
    main()

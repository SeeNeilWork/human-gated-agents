"""Deterministic stand-in for the four agents.

It reads the task marker in the prompt, applies the CARC map, calls the
policy tool, and fills a draft from the cited rule. It does not call a
network and it does not invent a passage.
"""

from __future__ import annotations

import contextvars
import json

from denial_triage.drafting import render_draft
from denial_triage.grounding import review
from denial_triage.models import Citation, DenialCase, Draft
from denial_triage.parsing import last_record, marked_block
from denial_triage.policy_kb import PolicyKB
from denial_triage.routing import classify

active_kb: contextvars.ContextVar[PolicyKB | None] = contextvars.ContextVar(
    "active_kb", default=None
)

_TOOL = "search_policy"


def respond(prompt: str) -> str:
    kind = _task_kind(prompt)
    if kind == "intake":
        case = _case(prompt)
        return _final(classify(case).model_dump(mode="json"))
    if kind == "research":
        return _research(prompt)
    if kind == "draft":
        return _draft(prompt)
    if kind == "qa":
        return _qa(prompt)
    raise RuntimeError(
        "Offline model received a prompt without a TASK_KIND marker. "
        "Refusing to invent an answer."
    )


def _research(prompt: str) -> str:
    if "Observation: {" not in prompt:
        case = _case(prompt)
        classification = last_record(prompt, "classification")
        category = classification["category"] if classification else classify(case).category
        return (
            "Thought: I need the local policy passage before I cite anything.\n"
            f"Action: {_TOOL}\n"
            "Action Input: "
            + json.dumps(
                {
                    "payer": case.payer,
                    "category": category,
                    "notes": case.file_notes,
                }
            )
        )
    observed = _observation(prompt)
    if observed.get("record_type") != "research":
        raise RuntimeError("Policy tool returned something other than a citation.")
    return _final(observed)


def _draft(prompt: str) -> str:
    case = _case(prompt)
    citation = _citation(prompt)
    note = marked_block(prompt, "REWORK_NOTE")
    summary, text = render_draft(case, citation, citation.matched_action, note)
    draft = Draft(
        action=citation.matched_action,
        summary=summary,
        draft_text=text,
        rationale=(
            "Used the action and the quote from the policy citation. "
            "Did not add a payment promise."
        ),
    )
    return _final(draft.model_dump(mode="json"))


def _qa(prompt: str) -> str:
    case = _case(prompt)
    citation = _citation(prompt)
    draft_raw = last_record(prompt, "draft")
    if draft_raw is None:
        raise RuntimeError("QA prompt did not include a draft.")
    draft = Draft.model_validate(draft_raw)
    kb = active_kb.get()
    if kb is None:
        raise RuntimeError("Offline QA has no policy knowledge base attached.")
    finding = review(draft, citation, case, kb)
    return _final(finding.model_dump(mode="json"))


def _citation(prompt: str) -> Citation:
    raw = last_record(prompt, "research")
    embedded = marked_block(prompt, "CITATION_JSON")
    if raw is None and embedded:
        raw = json.loads(embedded)
    if raw is None:
        raise RuntimeError("Draft or QA prompt did not include a policy citation.")
    return Citation.model_validate(raw)


def _case(prompt: str) -> DenialCase:
    block = marked_block(prompt, "CASE_JSON")
    if not block:
        raise RuntimeError("Prompt did not include CASE_JSON.")
    return DenialCase.model_validate_json(block)


def _task_kind(prompt: str) -> str:
    marker = "TASK_KIND:"
    index = prompt.rfind(marker)
    if index < 0:
        return ""
    return prompt[index + len(marker) :].split()[0].strip()


def _observation(prompt: str) -> dict:
    marker = "Observation: {"
    index = prompt.rfind(marker)
    payload = "{" + prompt[index + len(marker) :]
    decoder_text = payload
    obj, _end = json.JSONDecoder().raw_decode(decoder_text)
    if not isinstance(obj, dict):
        raise RuntimeError("Policy tool observation was not a JSON object.")
    return obj


def _final(payload: dict) -> str:
    return (
        "Thought: I now know the final answer\nFinal Answer: "
        + json.dumps(payload, separators=(",", ":"))
    )

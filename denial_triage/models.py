"""Shared records for a denial, the agent outputs, and a human decision."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal[
    "eligibility",
    "authorization",
    "coding_bundling",
    "timely_filing",
    "medical_necessity",
    "duplicate",
    "underpayment",
    "other",
]

Action = Literal[
    "appeal",
    "corrected_claim",
    "rebill",
    "write_off",
    "patient_statement_hold",
]

CATEGORIES: tuple[Category, ...] = (
    "eligibility",
    "authorization",
    "coding_bundling",
    "timely_filing",
    "medical_necessity",
    "duplicate",
    "underpayment",
    "other",
)

ACTIONS: tuple[Action, ...] = (
    "appeal",
    "corrected_claim",
    "rebill",
    "write_off",
    "patient_statement_hold",
)

ACTION_LABELS: dict[str, str] = {
    "appeal": "Appeal",
    "corrected_claim": "Corrected claim",
    "rebill": "Rebill",
    "write_off": "Write-off",
    "patient_statement_hold": "Patient-statement hold",
}


class DenialCase(BaseModel):
    """One synthetic denied claim. Every identifier in here is made up."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    patient_name: str
    patient_id: str
    member_id: str
    payer: str
    plan_name: str
    claim_id: str
    date_of_service: str
    billed_amount: str
    allowed_amount: str
    paid_amount: str
    carc: str
    carc_group: str
    rarc: str | None = None
    procedure_codes: list[str]
    provider_name: str
    payer_note: str
    file_notes: str


class RuleSignal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contains: str
    action: Action


class PolicyRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    signals: list[RuleSignal]
    default: Action


class Classification(BaseModel):
    model_config = ConfigDict(extra="ignore")

    record_type: Literal["classification"] = "classification"
    category: Category
    carc: str
    carc_group: str
    rarc: str | None = None
    confidence: float
    rationale: str


class Citation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    record_type: Literal["research"] = "research"
    payer: str
    source_file: str
    section: str
    quote: str
    rule: PolicyRule
    matched_action: Action
    rationale: str


class Draft(BaseModel):
    model_config = ConfigDict(extra="ignore")

    record_type: Literal["draft"] = "draft"
    action: Action
    summary: str
    draft_text: str
    rationale: str


class QAFinding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    record_type: Literal["qa"] = "qa"
    supported: bool
    flags: list[str] = Field(default_factory=list)
    rationale: str


class StepUsage(BaseModel):
    agent: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    cost_usd: float


class RunMetrics(BaseModel):
    model: str
    steps: list[StepUsage]
    total_prompt_tokens: int
    total_completion_tokens: int
    total_latency_ms: float
    wall_clock_ms: float
    total_cost_usd: float


class PendingReview(BaseModel):
    """A case that has been through the agents and is waiting on a person."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    revision: int
    parent_run_id: str | None = None
    rework_note: str | None = None
    case: DenialCase
    classification: Classification
    citation: Citation
    draft: Draft
    agent_qa: QAFinding
    qa: QAFinding
    metrics: RunMetrics


class HumanDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "edit", "reject"]
    actor: str
    reason: str
    edited_text: str | None = None
    edited_action: Action | None = None


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    at: str
    actor: str
    event: str
    case_id: str
    run_id: str
    reason: str
    detail: dict[str, object] = Field(default_factory=dict)

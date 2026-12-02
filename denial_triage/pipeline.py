"""Run the crew, then stop. Dispatch happens only through the approval gate."""

from __future__ import annotations

import json
import secrets
import time
import uuid
from pathlib import Path

from denial_triage.audit import AuditLog
from denial_triage.cases import load_cases
from denial_triage.gate import ApprovalGate, DecisionResult
from denial_triage.grounding import merge_qa, review
from denial_triage.llm import build_llm
from denial_triage.models import (
    Citation,
    Classification,
    DenialCase,
    Draft,
    HumanDecision,
    PendingReview,
    QAFinding,
)
from denial_triage.outbox import Outbox
from denial_triage.parsing import last_record, strip_json_fence
from denial_triage.paths import data_dir, var_dir
from denial_triage.policy_kb import PolicyKB
from denial_triage.tracking import RunTracker
from denial_triage.workflow import run_case_crew, run_rework_crew


class PipelineError(RuntimeError):
    """The crew returned something the rest of the workflow cannot use."""


class Runtime:
    def __init__(self, var: Path | None = None, data: Path | None = None) -> None:
        self.data = data or data_dir()
        self.var = var or var_dir()
        self.kb = PolicyKB(self.data / "policies")
        secret = secrets.token_bytes(32)
        self.outbox = Outbox(self.var / "outbox", secret)
        self.audit = AuditLog(self.var / "audit" / "audit.jsonl")
        self.pending_dir = self.var / "pending"
        self.resolved_dir = self.var / "resolved"
        self.pending_dir.mkdir(parents=True, exist_ok=True)
        self.resolved_dir.mkdir(parents=True, exist_ok=True)
        self.gate = ApprovalGate(outbox=self.outbox, audit=self.audit, secret=secret, kb=self.kb)

    def load_cases(self) -> list[DenialCase]:
        return load_cases(self.data / "cases" / "denials.json")

    def run_case(self, case: DenialCase) -> PendingReview:
        run_id = _new_run_id()
        tracker = RunTracker(model="offline/deterministic")
        llm = build_llm(tracker, self.kb)
        self.audit.append(
            actor="system:pipeline",
            event="run_started",
            case_id=case.case_id,
            run_id=run_id,
            reason="Queued a synthetic denial for agent review.",
            detail={"model": tracker.model, "revision": 1},
        )
        started = time.perf_counter()
        raw_outputs = run_case_crew(case, llm, self.kb)
        wall_ms = (time.perf_counter() - started) * 1000
        pending = self._assemble(
            run_id=run_id,
            revision=1,
            parent_run_id=None,
            rework_note=None,
            case=case,
            raw_outputs=raw_outputs,
            metrics=tracker.finish(wall_ms),
            full_crew=True,
        )
        self._save(pending)
        self._audit_ready(pending)
        return pending

    def decide(self, run_id: str, decision: HumanDecision) -> DecisionResult:
        pending = self.load_pending(run_id)
        result = self.gate.decide(pending, decision, rework=self._rework)
        if result.status == "dispatched":
            self._archive(pending, "dispatched")
        elif result.status == "rework" and result.pending is not None:
            self._archive(pending, "reworked")
        return result

    def load_pending(self, run_id: str) -> PendingReview:
        path = self.pending_dir / f"{run_id}.json"
        if not path.exists():
            raise PipelineError(f"No pending review with run id {run_id}.")
        return PendingReview.model_validate_json(path.read_text(encoding="utf-8"))

    def list_pending(self) -> list[PendingReview]:
        items = [
            PendingReview.model_validate_json(path.read_text(encoding="utf-8"))
            for path in sorted(self.pending_dir.glob("*.json"))
        ]
        return sorted(items, key=lambda item: item.case.case_id)

    def _rework(self, pending: PendingReview, decision: HumanDecision) -> PendingReview:
        run_id = _new_run_id()
        tracker = RunTracker(model="offline/deterministic")
        llm = build_llm(tracker, self.kb)
        started = time.perf_counter()
        raw_outputs = run_rework_crew(pending.case, pending.citation, llm, decision.reason)
        wall_ms = (time.perf_counter() - started) * 1000
        revised = self._assemble(
            run_id=run_id,
            revision=pending.revision + 1,
            parent_run_id=pending.run_id,
            rework_note=decision.reason.strip(),
            case=pending.case,
            raw_outputs=raw_outputs,
            metrics=tracker.finish(wall_ms),
            full_crew=False,
            carried_classification=pending.classification,
            carried_citation=pending.citation,
        )
        self._save(revised)
        return revised

    def _assemble(
        self,
        *,
        run_id: str,
        revision: int,
        parent_run_id: str | None,
        rework_note: str | None,
        case: DenialCase,
        raw_outputs: list[str],
        metrics,
        full_crew: bool,
        carried_classification: Classification | None = None,
        carried_citation: Citation | None = None,
    ) -> PendingReview:
        if full_crew:
            if len(raw_outputs) != 4:
                raise PipelineError(f"Expected 4 agent outputs, got {len(raw_outputs)}.")
            classification = _parse(raw_outputs[0], Classification, "classification")
            citation = _parse(raw_outputs[1], Citation, "research")
            draft = _parse(raw_outputs[2], Draft, "draft")
            agent_qa = _parse(raw_outputs[3], QAFinding, "qa")
        else:
            if len(raw_outputs) != 2:
                raise PipelineError(f"Expected 2 rework outputs, got {len(raw_outputs)}.")
            if carried_classification is None or carried_citation is None:
                raise PipelineError("Rework is missing the earlier classification or citation.")
            classification = carried_classification
            citation = carried_citation
            draft = _parse(raw_outputs[0], Draft, "draft")
            agent_qa = _parse(raw_outputs[1], QAFinding, "qa")
        authoritative = review(draft, citation, case, self.kb)
        qa = merge_qa(authoritative, agent_qa)
        for agent_name, raw in _named_outputs(raw_outputs, full_crew):
            self.audit.append(
                actor=f"system:{agent_name}",
                event="agent_completed",
                case_id=case.case_id,
                run_id=run_id,
                reason="Agent finished.",
                detail={"agent": agent_name, "raw": raw[:4000]},
            )
        return PendingReview(
            run_id=run_id,
            revision=revision,
            parent_run_id=parent_run_id,
            rework_note=rework_note,
            case=case,
            classification=classification,
            citation=citation,
            draft=draft,
            agent_qa=agent_qa,
            qa=qa,
            metrics=metrics,
        )

    def _save(self, pending: PendingReview) -> None:
        path = self.pending_dir / f"{pending.run_id}.json"
        path.write_text(pending.model_dump_json(indent=2) + "\n", encoding="utf-8")

    def _archive(self, pending: PendingReview, status: str) -> None:
        source = self.pending_dir / f"{pending.run_id}.json"
        if not source.exists():
            return
        payload = json.loads(source.read_text(encoding="utf-8"))
        payload["status"] = status
        destination = self.resolved_dir / f"{pending.run_id}.json"
        destination.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        source.unlink()

    def _audit_ready(self, pending: PendingReview) -> None:
        self.audit.append(
            actor="system:pipeline",
            event="review_ready",
            case_id=pending.case.case_id,
            run_id=pending.run_id,
            reason="Waiting on a person. Nothing has been written to the outbox.",
            detail={
                "category": pending.classification.category,
                "action": pending.draft.action,
                "qa_supported": pending.qa.supported,
                "qa_flags": list(pending.qa.flags),
                "model": pending.metrics.model,
                "total_cost_usd": pending.metrics.total_cost_usd,
                "wall_clock_ms": pending.metrics.wall_clock_ms,
                "total_prompt_tokens": pending.metrics.total_prompt_tokens,
                "total_completion_tokens": pending.metrics.total_completion_tokens,
            },
        )


def _named_outputs(raw_outputs: list[str], full_crew: bool) -> list[tuple[str, str]]:
    if full_crew:
        names = ["intake", "research", "drafting", "qa"]
    else:
        names = ["drafting", "qa"]
    return list(zip(names, raw_outputs, strict=True))


def _parse(raw: str, model: type, record_type: str):
    text = strip_json_fence(raw)
    try:
        return model.model_validate_json(text)
    except ValueError:
        found = last_record(text, record_type)
        if found is None:
            raise PipelineError(
                f"Could not parse {record_type} output: {text[:500]}"
            ) from None
        return model.model_validate(found)


def _new_run_id() -> str:
    return "run_" + uuid.uuid4().hex[:12]

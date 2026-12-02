"""Command line review. The same gate the Streamlit page uses."""

from __future__ import annotations

import argparse
from pathlib import Path

from dotenv import load_dotenv

from denial_triage import __version__
from denial_triage.models import ACTIONS, Action, HumanDecision
from denial_triage.outbox import GateError
from denial_triage.pipeline import PipelineError, Runtime
from denial_triage.review_form import build_decision


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        prog="denial-triage",
        description="Triage synthetic denials. Nothing is written to the outbox without approval.",
    )
    parser.add_argument("--version", action="version", version=f"denial-triage {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--var",
        type=Path,
        help="Working directory for the queue, audit log, and outbox.",
    )
    common.add_argument(
        "--data",
        type=Path,
        help="Directory that contains cases/ and policies/.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "seed",
        parents=[common],
        help="Run every synthetic denial into the review queue.",
    )
    run = sub.add_parser("run", parents=[common], help="Run one case into the queue.")
    run.add_argument("case_id")
    sub.add_parser("queue", parents=[common], help="List reviews that are waiting on a person.")
    show = sub.add_parser("show", parents=[common], help="Print one pending review.")
    show.add_argument("run_id")
    decide = sub.add_parser(
        "decide",
        parents=[common],
        help="Approve, edit, or reject one pending review.",
    )
    decide.add_argument("run_id")
    decide.add_argument("--action", required=True, choices=["approve", "edit", "reject"])
    decide.add_argument("--actor", required=True)
    decide.add_argument("--reason", required=True)
    decide.add_argument(
        "--text",
        help="Replacement draft. Required for edit. A path is read as a file if it exists.",
    )
    decide.add_argument(
        "--next-action",
        choices=list(ACTIONS),
        help="Action to store when editing.",
    )
    sub.add_parser("review", parents=[common], help="Walk the queue in the terminal.")

    args = parser.parse_args(argv)
    runtime = Runtime(
        var=args.var,
        data=args.data,
    )
    try:
        if args.command == "seed":
            return _seed(runtime)
        if args.command == "run":
            return _run(runtime, args.case_id)
        if args.command == "queue":
            return _queue(runtime)
        if args.command == "show":
            return _show(runtime, args.run_id)
        if args.command == "decide":
            return _decide(runtime, args)
        if args.command == "review":
            return _review(runtime)
    except (GateError, PipelineError, ValueError) as exc:
        print(f"error: {exc}")
        return 2
    print("error: unknown command")
    return 2


def _seed(runtime: Runtime) -> int:
    cases = runtime.load_cases()
    for case in cases:
        pending = runtime.run_case(case)
        print(
            f"{pending.case.case_id}\t{pending.run_id}\t"
            f"{pending.classification.category}\t{pending.draft.action}"
        )
    print(f"queued {len(cases)} reviews; outbox files: {len(runtime.outbox.files())}")
    return 0


def _run(runtime: Runtime, case_id: str) -> int:
    case = _find_case(runtime, case_id)
    pending = runtime.run_case(case)
    print(f"{pending.run_id}\t{pending.classification.category}\t{pending.draft.action}")
    return 0


def _queue(runtime: Runtime) -> int:
    items = runtime.list_pending()
    if not items:
        print("Queue is empty.")
        return 0
    for item in items:
        flags = "flags" if item.qa.flags else "clear"
        print(
            f"{item.run_id}\t{item.case.case_id}\trev {item.revision}\t"
            f"{item.classification.category}\t{item.draft.action}\t{flags}"
        )
    return 0


def _show(runtime: Runtime, run_id: str) -> int:
    item = runtime.load_pending(run_id)
    print(f"run {item.run_id}  revision {item.revision}  case {item.case.case_id}")
    print(f"category: {item.classification.category}  ({item.classification.rationale})")
    print(f"citation: {item.citation.source_file} / {item.citation.section}")
    print(item.citation.quote)
    print()
    print(item.draft.draft_text)
    if item.qa.flags:
        print("QA flags:")
        for flag in item.qa.flags:
            print(f"- {flag}")
    else:
        print("QA flags: none")
    metrics = item.metrics
    print(
        f"model {metrics.model}  tokens {metrics.total_prompt_tokens}+"
        f"{metrics.total_completion_tokens}  "
        f"cost ${metrics.total_cost_usd:.4f}  "
        f"wall {metrics.wall_clock_ms:.0f} ms"
    )
    return 0


def _decide(runtime: Runtime, args: argparse.Namespace) -> int:
    pending = runtime.load_pending(args.run_id)
    if args.action == "edit":
        if not args.text:
            raise GateError("edit requires --text.")
        edited = _read_text(args.text)
        decision = HumanDecision(
            action="edit",
            actor=args.actor,
            reason=args.reason,
            edited_text=edited,
            edited_action=args.next_action or pending.draft.action,
        )
    elif args.action == "approve":
        decision = build_decision(
            choice="approve",
            actor=args.actor,
            reason=args.reason,
            original_text=pending.draft.draft_text,
            edited_text=pending.draft.draft_text,
            original_action=pending.draft.action,
            edited_action=pending.draft.action,
        )
    else:
        decision = HumanDecision(action="reject", actor=args.actor, reason=args.reason)
    result = runtime.decide(args.run_id, decision)
    if result.status == "dispatched":
        print(f"dispatched {result.outbox_path}")
    else:
        assert result.pending is not None
        print(f"rework {result.pending.run_id} revision {result.pending.revision}")
    print(f"outbox files: {len(runtime.outbox.files())}")
    return 0


def _review(runtime: Runtime) -> int:
    items = runtime.list_pending()
    if not items:
        print("Queue is empty.")
        return 0
    for item in items:
        print("=" * 72)
        _show(runtime, item.run_id)
        choice = input("[a]pprove  [e]dit  [r]eject  [s]kip  [q]uit: ").strip().lower()
        if choice in {"q", "quit"}:
            return 0
        if choice in {"s", "skip", ""}:
            continue
        if choice not in {"a", "approve", "e", "edit", "r", "reject"}:
            print("Skipped.")
            continue
        actor = input("Your name: ").strip()
        reason = input("Reason: ").strip()
        if choice in {"a", "approve"}:
            decision = build_decision(
                choice="approve",
                actor=actor,
                reason=reason,
                original_text=item.draft.draft_text,
                edited_text=item.draft.draft_text,
                original_action=item.draft.action,
                edited_action=item.draft.action,
            )
        elif choice in {"r", "reject"}:
            decision = HumanDecision(action="reject", actor=actor, reason=reason)
        elif choice in {"e", "edit"}:
            print("Paste the revised draft. Finish with a line that is only a period.")
            lines: list[str] = []
            while True:
                line = input()
                if line == ".":
                    break
                lines.append(line)
            print("Action [" + ", ".join(ACTIONS) + f"] (blank keeps {item.draft.action}):")
            raw_action = input().strip()
            edited_action = _action_or_keep(raw_action, item.draft.action)
            decision = build_decision(
                choice="approve",
                actor=actor,
                reason=reason,
                original_text=item.draft.draft_text,
                edited_text="\n".join(lines) + "\n",
                original_action=item.draft.action,
                edited_action=edited_action,
            )
        result = runtime.decide(item.run_id, decision)
        if result.status == "dispatched":
            print(f"dispatched {result.outbox_path}")
        elif result.pending is not None:
            print(f"sent back as {result.pending.run_id}")
    return 0


def _action_or_keep(raw: str, current: Action) -> Action:
    if not raw:
        return current
    if raw not in ACTIONS:
        raise GateError(f"Unknown action {raw}.")
    return raw  # type: ignore[return-value]


def _find_case(runtime: Runtime, case_id: str):
    for case in runtime.load_cases():
        if case.case_id == case_id:
            return case
    raise PipelineError(f"No synthetic case with id {case_id}.")


def _read_text(value: str) -> str:
    path = Path(value)
    if path.is_file():
        return path.read_text(encoding="utf-8")
    return value


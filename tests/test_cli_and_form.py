"""CLI and the shared approve-versus-edit rule."""

from pathlib import Path

import pytest
from denial_triage.cli import main
from denial_triage.models import HumanDecision
from denial_triage.review_form import build_decision

DATA = Path(__file__).resolve().parents[1] / "data"


def test_unchanged_text_is_an_approval() -> None:
    decision = build_decision(
        choice="approve",
        actor="Ada Reviewer",
        reason="Matches the cited paragraph.",
        original_text="same\n",
        edited_text="same",
        original_action="appeal",
        edited_action="appeal",
    )
    assert decision.action == "approve"


def test_changed_text_is_an_edit() -> None:
    decision = build_decision(
        choice="approve",
        actor="Ada Reviewer",
        reason="Clarified the hold.",
        original_text="old",
        edited_text="new",
        original_action="write_off",
        edited_action="patient_statement_hold",
    )
    assert decision.action == "edit"
    assert decision.edited_text == "new"
    assert decision.edited_action == "patient_statement_hold"


def test_reject_choice_ignores_edits() -> None:
    decision = build_decision(
        choice="reject",
        actor="Ada Reviewer",
        reason="Send this back.",
        original_text="old",
        edited_text="new",
        original_action="appeal",
        edited_action="rebill",
    )
    assert decision == HumanDecision(
        action="reject", actor="Ada Reviewer", reason="Send this back."
    )


def test_cli_run_reject_and_approve(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    var = tmp_path / "var"
    code = main(
        ["run", "--data", str(DATA), "--var", str(var), "CP-CODE-003"]
    )
    assert code == 0
    run_id = capsys.readouterr().out.split()[0]
    code = main(
        [
            "decide",
            "--data",
            str(DATA),
            "--var",
            str(var),
            run_id,
            "--action",
            "reject",
            "--actor",
            "Ada Reviewer",
            "--reason",
            "Ask coding to confirm the single line.",
        ]
    )
    assert code == 0
    rejected = capsys.readouterr().out
    assert "rework" in rejected
    assert "outbox files: 0" in rejected

    code = main(["queue", "--data", str(DATA), "--var", str(var)])
    assert code == 0
    queued = capsys.readouterr().out.strip().splitlines()
    assert len(queued) == 1
    new_run = queued[0].split()[0]

    code = main(
        [
            "show",
            "--data",
            str(DATA),
            "--var",
            str(var),
            new_run,
        ]
    )
    assert code == 0
    shown = capsys.readouterr().out
    assert "Ask coding to confirm the single line." in shown

    code = main(
        [
            "decide",
            "--data",
            str(DATA),
            "--var",
            str(var),
            new_run,
            "--action",
            "approve",
            "--actor",
            "Ada Reviewer",
            "--reason",
            "Coding confirmed the single line.",
        ]
    )
    assert code == 0
    assert "dispatched" in capsys.readouterr().out
    outbox = list((var / "outbox").glob("*.md"))
    assert len(outbox) == 1
    assert "CP-CODE-003" in outbox[0].read_text(encoding="utf-8")


def test_cli_unknown_case_and_bad_decision(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    var = tmp_path / "var"
    code = main(["run", "--data", str(DATA), "--var", str(var), "NO-SUCH-CASE"])
    assert code == 2
    assert "error:" in capsys.readouterr().out
    code = main(
        [
            "decide",
            "--data",
            str(DATA),
            "--var",
            str(var),
            "run_missing",
            "--action",
            "approve",
            "--actor",
            "Ada Reviewer",
            "--reason",
            "Nothing is queued.",
        ]
    )
    assert code == 2


def test_interactive_approve(runtime, monkeypatch, capsys) -> None:
    from denial_triage.cli import _review

    runtime.run_case(next(case for case in runtime.load_cases() if case.case_id == "LS-PAY-014"))
    answers = iter(
        [
            "a",
            "Ada Reviewer",
            "Paid amount matches the contracted rate in the notes.",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda *_args: next(answers))
    assert _review(runtime) == 0
    assert len(runtime.outbox.files()) == 1
    assert "dispatched" in capsys.readouterr().out

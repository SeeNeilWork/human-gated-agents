"""Branches that the happy-path crew runs do not hit."""

from pathlib import Path

import pytest
from denial_triage.cases import load_cases
from denial_triage.cli import _action_or_keep, _read_text, _review, main
from denial_triage.gate import GateError
from denial_triage.grounding import review
from denial_triage.llm import HostedLLM, _agent_name, _as_chat_messages, build_llm
from denial_triage.models import Classification, Draft, HumanDecision
from denial_triage.outbox import Outbox
from denial_triage.parsing import last_record, marked_block, prompt_to_text, strip_json_fence
from denial_triage.paths import data_dir, repo_root, var_dir
from denial_triage.pipeline import PipelineError, _parse
from denial_triage.policy_kb import PolicyError, PolicyKB
from denial_triage.review_form import build_decision
from denial_triage.tracking import RunTracker

DATA = Path(__file__).resolve().parents[1] / "data"


def test_paths_follow_env_and_reject_a_missing_data_dir(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DENIAL_TRIAGE_DATA", str(DATA))
    assert data_dir() == DATA
    monkeypatch.setenv("DENIAL_TRIAGE_DATA", str(tmp_path / "missing"))
    with pytest.raises(FileNotFoundError):
        data_dir()
    monkeypatch.delenv("DENIAL_TRIAGE_DATA")
    assert data_dir() == repo_root() / "data"
    monkeypatch.setenv("DENIAL_TRIAGE_VAR", str(tmp_path / "work"))
    assert var_dir() == tmp_path / "work"
    assert (tmp_path / "work").is_dir()


def test_prompt_parsing_helpers() -> None:
    messages = [
        "plain",
        12,
        {"role": "user", "content": "hello"},
        {"role": "user", "content": ["keep", {"text": "this"}]},
        {"role": "user", "content": 5},
    ]
    text = prompt_to_text(messages)
    assert "plain" in text and "hello" in text and "keep" in text and "this" in text
    assert prompt_to_text("already text") == "already text"
    assert marked_block("no markers", "CASE_JSON") is None
    assert marked_block("CASE_JSON_START", "CASE_JSON") is None
    assert marked_block("CASE_JSON_START\nvalue without end", "CASE_JSON") is None
    assert last_record("no json", "classification") is None
    assert last_record("{not json", "classification") is None
    assert strip_json_fence('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert strip_json_fence("  bare  ") == "bare"


def test_chat_message_conversion_and_hosted_factory(monkeypatch, runtime) -> None:
    converted = _as_chat_messages(
        [
            "hi",
            {"content": ["part", {"text": "two"}]},
            {"role": "system", "content": "rules"},
        ]
    )
    assert converted[0] == {"role": "user", "content": "hi"}
    assert "part" in converted[1]["content"]
    assert converted[2]["role"] == "system"
    assert _as_chat_messages("only")[0]["content"] == "only"
    assert _agent_name(None) == "unknown"
    assert _agent_name(type("A", (), {"role": "Intake"})()) == "Intake"

    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "example-model")
    monkeypatch.setenv("LLM_PROMPT_USD_PER_1K", "0.2")
    monkeypatch.setenv("LLM_COMPLETION_USD_PER_1K", "")
    tracker = RunTracker(model="offline/deterministic")
    llm = build_llm(tracker, runtime.kb)
    assert isinstance(llm, HostedLLM)
    assert tracker.model == "example-model"
    assert tracker.prompt_usd_per_1k == 0.2
    assert llm.get_input_tokens_count("abcd") == 1

    monkeypatch.setenv("LLM_PROMPT_USD_PER_1K", "nope")
    with pytest.raises(RuntimeError, match="must be a number"):
        build_llm(RunTracker(model="offline/deterministic"), runtime.kb)


def test_policy_and_case_errors(tmp_path, runtime) -> None:
    with pytest.raises(PolicyError, match="No policy file"):
        runtime.kb.section("Not A Payer", "eligibility")
    with pytest.raises(PolicyError, match="no section"):
        runtime.kb.section("Northwind Mutual", "nope")
    with pytest.raises(PolicyError, match="Unknown policy file"):
        runtime.kb.raw("missing.md")
    with pytest.raises(PolicyError, match="No policy markdown"):
        PolicyKB(tmp_path)
    bad_cases = tmp_path / "cases.json"
    bad_cases.write_text('{"not": "a list"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="JSON list"):
        load_cases(bad_cases)


def test_parse_accepts_a_fence_and_rejects_garbage() -> None:
    raw = (
        "```json\n"
        '{"record_type":"classification","category":"eligibility","carc":"27",'
        '"carc_group":"CO","rarc":null,"confidence":0.9,"rationale":"because"}\n'
        "```"
    )
    parsed = _parse(raw, Classification, "classification")
    assert parsed.category == "eligibility"
    with pytest.raises(PipelineError, match="Could not parse"):
        _parse("not json", Classification, "classification")


def test_bad_seal_shapes_and_short_secret(tmp_path, runtime) -> None:
    with pytest.raises(GateError, match="32 bytes"):
        Outbox(tmp_path / "out", b"too-short")
    pending = runtime.run_case(runtime.load_cases()[0])
    with pytest.raises(GateError, match="revised draft"):
        runtime.decide(
            pending.run_id,
            HumanDecision(
                action="edit",
                actor="Ada Reviewer",
                reason="Trying to save an empty edit.",
                edited_text="   ",
            ),
        )
    assert runtime.outbox.files() == []


def test_grounding_reports_a_missing_file(runtime) -> None:
    case = runtime.load_cases()[0]
    citation = runtime.kb.cite(
        payer=case.payer,
        category="eligibility",
        notes=case.file_notes,
    )
    citation = citation.model_copy(update={"source_file": "missing.md", "payer": "Not A Payer"})
    draft = Draft(
        action="patient_statement_hold",
        summary="hold",
        draft_text=f"Case {case.case_id}\n{citation.quote}\n",
        rationale="test",
    )
    finding = review(draft, citation, case, runtime.kb)
    assert finding.supported is False
    joined = " ".join(finding.flags).lower()
    assert "could not be read" in joined or "does not appear" in joined


def test_review_form_rejects_an_unknown_choice() -> None:
    with pytest.raises(ValueError):
        build_decision(
            choice="send",
            actor="Ada Reviewer",
            reason="no",
            original_text="a",
            edited_text="a",
            original_action="appeal",
            edited_action="appeal",
        )


def test_cli_seed_edit_and_empty_queue(tmp_path, capsys) -> None:
    var = tmp_path / "var"
    assert main(["queue", "--data", str(DATA), "--var", str(var)]) == 0
    assert "Queue is empty." in capsys.readouterr().out
    assert main(["review", "--data", str(DATA), "--var", str(var)]) == 0
    assert "Queue is empty." in capsys.readouterr().out
    assert main(["seed", "--data", str(DATA), "--var", str(var)]) == 0
    seeded = capsys.readouterr().out
    assert "queued 15 reviews; outbox files: 0" in seeded
    run_id = seeded.splitlines()[0].split()[1]
    replacement = tmp_path / "edited.md"
    # Keep the generated draft and add one sentence so the citation still matches.
    from denial_triage.pipeline import Runtime

    pending = Runtime(var=var, data=DATA).load_pending(run_id)
    replacement.write_text(
        pending.draft.draft_text + "Hold the patient statement.\n",
        encoding="utf-8",
    )
    assert _read_text(str(replacement)).startswith("Synthetic draft")
    assert _read_text("not a path") == "not a path"
    code = main(
        [
            "decide",
            "--data",
            str(DATA),
            "--var",
            str(var),
            run_id,
            "--action",
            "edit",
            "--actor",
            "Ada Reviewer",
            "--reason",
            "Added one hold sentence.",
            "--text",
            str(replacement),
        ]
    )
    assert code == 0
    assert "decision: edit" in list((var / "outbox").glob("*.md"))[0].read_text(encoding="utf-8")
    other_run = seeded.splitlines()[1].split()[1]
    code = main(
        [
            "decide",
            "--data",
            str(DATA),
            "--var",
            str(var),
            other_run,
            "--action",
            "edit",
            "--actor",
            "Ada Reviewer",
            "--reason",
            "There is no replacement text.",
        ]
    )
    assert code == 2
    assert "edit requires --text" in capsys.readouterr().out


def test_interactive_edit_skip_and_bad_action(runtime, monkeypatch, capsys) -> None:
    first = runtime.run_case(runtime.load_cases()[1])
    runtime.run_case(runtime.load_cases()[2])
    edited_lines = (first.draft.draft_text + "Hold the patient statement.\n").splitlines()
    answers = iter(
        [
            "s",
            "e",
            "Ada Reviewer",
            "Added a hold sentence for the chart.",
            *edited_lines,
            ".",
            "",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda *_args: next(answers))
    assert _review(runtime) == 0
    assert len(runtime.outbox.files()) == 1
    assert "dispatched" in capsys.readouterr().out

    again = runtime.run_case(runtime.load_cases()[3])
    answers = iter(["z", "q"])
    monkeypatch.setattr("builtins.input", lambda *_args: next(answers))
    assert _review(runtime) == 0
    assert again.run_id

    runtime.run_case(runtime.load_cases()[4])
    answers = iter(
        [
            "e",
            "Ada Reviewer",
            "Trying a bad action name.",
            "line",
            ".",
            "not-an-action",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda *_args: next(answers))
    with pytest.raises(GateError, match="Unknown action"):
        _review(runtime)
    with pytest.raises(GateError, match="Unknown action"):
        _action_or_keep("not-an-action", "appeal")
    assert _action_or_keep("", "appeal") == "appeal"

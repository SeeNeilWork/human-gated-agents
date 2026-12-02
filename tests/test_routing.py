"""The crew's category and action for every synthetic denial."""

from denial_triage.pipeline import Runtime
from denial_triage.routing import CARC_CATEGORY, classify

from tests.expectations import EXPECTED


def test_carc_map_covers_every_fixture_and_leaves_unknowns_alone(runtime: Runtime) -> None:
    seen = set()
    for case in runtime.load_cases():
        category, _action = EXPECTED[case.case_id]
        assert classify(case).category == category
        assert CARC_CATEGORY[case.carc] == category
        seen.add(case.carc)
    unknown = case.model_copy(update={"carc": "999"})
    result = classify(unknown)
    assert result.category == "other"
    assert result.confidence < 0.5
    assert "999" not in CARC_CATEGORY
    assert seen <= set(CARC_CATEGORY)


def test_crew_routes_every_case_and_does_not_touch_the_outbox(runtime: Runtime) -> None:
    for case in runtime.load_cases():
        category, action = EXPECTED[case.case_id]
        pending = runtime.run_case(case)
        assert pending.classification.category == category
        assert pending.draft.action == action
        assert pending.citation.quote in pending.draft.draft_text
        assert pending.citation.quote in runtime.kb.raw(pending.citation.source_file)
        assert pending.qa.supported is True
        assert pending.qa.flags == []
        assert pending.metrics.total_cost_usd == 0
        assert pending.metrics.total_prompt_tokens > 0
        assert pending.metrics.wall_clock_ms > 0
        assert case.case_id in pending.draft.draft_text
        assert "This is not a submission." in pending.draft.draft_text
    assert runtime.outbox.files() == []

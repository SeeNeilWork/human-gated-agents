"""Build the CrewAI crew and return each agent's raw final answer.

The crew is sequential: intake, research, drafting, then QA. A rejection
runs only the last two, with the reviewer's note in the drafting task.
"""

from __future__ import annotations

import os

from crewai import Agent, Crew, Process, Task
from crewai.tools import tool

from denial_triage.models import Citation, DenialCase
from denial_triage.policy_kb import PolicyKB

_ACTIONS = "appeal, corrected_claim, rebill, write_off, patient_statement_hold"
_CATEGORIES = (
    "eligibility, authorization, coding_bundling, timely_filing, "
    "medical_necessity, duplicate, underpayment, other"
)


def run_case_crew(case: DenialCase, llm: object, kb: PolicyKB) -> list[str]:
    search = _policy_tool(kb)
    intake = Agent(
        role="Intake",
        goal="Categorize one synthetic denial and stop there.",
        backstory=(
            "You sort synthetic denial letters into a fixed category list. "
            "You do not choose the next action and you do not write to anyone."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=2,
    )
    research = Agent(
        role="Policy research",
        goal="Cite one passage from the local synthetic policy files.",
        backstory=(
            "You quote only what the search tool returns from the local files. "
            "You do not recall payer rules from memory."
        ),
        llm=llm,
        tools=[search],
        verbose=False,
        allow_delegation=False,
        max_iter=4,
    )
    drafting = Agent(
        role="Drafting",
        goal="Propose one next action and draft the note a person will review.",
        backstory=(
            "You draft an appeal letter or a work note for a person to approve. "
            "You never say the item has been sent."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=2,
    )
    qa = Agent(
        role="QA",
        goal="Flag any claim in the draft that the cited passage does not support.",
        backstory=(
            "You compare the draft to the cited policy passage. "
            "A confident tone is not evidence."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=2,
    )
    case_block = _case_block(case)
    intake_task = Task(
        description=(
            "TASK_KIND: intake\n"
            f"{case_block}\n"
            "Categorize the denial. Final answer is one JSON object with "
            "record_type classification, category, carc, carc_group, rarc, "
            f"confidence, and rationale. category is one of: {_CATEGORIES}."
        ),
        expected_output="A JSON classification object.",
        agent=intake,
    )
    research_task = Task(
        description=(
            "TASK_KIND: research\n"
            f"{case_block}\n"
            "Call search_policy once. Pass the payer, the category from the "
            "intake result, and the file notes. Your final answer is the tool "
            "JSON itself, including record_type research. Do not add a sentence "
            "the tool did not return."
        ),
        expected_output="A JSON citation copied from the policy tool.",
        agent=research,
        context=[intake_task],
    )
    draft_task = Task(
        description=(
            "TASK_KIND: draft\n"
            f"{case_block}\n"
            "Using the research citation, choose the next action and write the "
            "draft a person will read. Final answer is JSON with record_type "
            f"draft, action, summary, draft_text, and rationale. action is one of: {_ACTIONS}. "
            "Include the cited quote inside draft_text. Do not promise payment. "
            "Do not say this was sent."
        ),
        expected_output="A JSON draft object.",
        agent=drafting,
        context=[intake_task, research_task],
    )
    qa_task = Task(
        description=(
            "TASK_KIND: qa\n"
            f"{case_block}\n"
            "Compare the draft to the citation. Final answer is JSON with "
            "record_type qa, supported (true or false), flags (a list of "
            "strings), and rationale. Flag a quote that is not in the file, "
            "an action the decision rule does not select, a dollar amount that "
            "is not on the case or in the notes, and any promise of payment."
        ),
        expected_output="A JSON QA finding.",
        agent=qa,
        context=[research_task, draft_task],
    )
    return _kickoff(
        Crew(
            agents=[intake, research, drafting, qa],
            tasks=[intake_task, research_task, draft_task, qa_task],
            process=Process.sequential,
            verbose=False,
            memory=False,
            cache=False,
        )
    )


def run_rework_crew(
    case: DenialCase,
    citation: Citation,
    llm: object,
    rework_note: str,
) -> list[str]:
    drafting = Agent(
        role="Drafting",
        goal="Revise the draft using the reviewer's note and the same citation.",
        backstory=(
            "A person rejected the previous draft. You still do not send anything. "
            "You quote the reviewer note and stay inside the cited rule."
        ),
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=2,
    )
    qa = Agent(
        role="QA",
        goal="Check the revised draft against the same citation.",
        backstory="You flag unsupported claims. The reviewer's note is not a policy passage.",
        llm=llm,
        verbose=False,
        allow_delegation=False,
        max_iter=2,
    )
    case_block = _case_block(case)
    citation_block = "CITATION_JSON_START\n" + citation.model_dump_json() + "\nCITATION_JSON_END"
    note_block = "REWORK_NOTE_START\n" + rework_note.strip() + "\nREWORK_NOTE_END"
    draft_task = Task(
        description=(
            "TASK_KIND: draft\n"
            f"{case_block}\n"
            f"{citation_block}\n"
            f"{note_block}\n"
            "Revise the draft. Keep the action the citation's decision rule "
            "selects unless you would be inventing a new rule. Put the reviewer "
            "note in the draft text. Final answer is JSON with record_type draft, "
            f"action, summary, draft_text, and rationale. action is one of: {_ACTIONS}."
        ),
        expected_output="A JSON draft object.",
        agent=drafting,
    )
    qa_task = Task(
        description=(
            "TASK_KIND: qa\n"
            f"{case_block}\n"
            f"{citation_block}\n"
            "Check the revised draft. Final answer is JSON with record_type qa, "
            "supported, flags, and rationale."
        ),
        expected_output="A JSON QA finding.",
        agent=qa,
        context=[draft_task],
    )
    return _kickoff(
        Crew(
            agents=[drafting, qa],
            tasks=[draft_task, qa_task],
            process=Process.sequential,
            verbose=False,
            memory=False,
            cache=False,
        )
    )


def _policy_tool(kb: PolicyKB):
    @tool("search_policy")
    def search_policy(payer: str, category: str, notes: str) -> str:
        """Search one synthetic payer policy and return a JSON citation.

        The quote is copied from the local markdown file.
        """
        return kb.cite(payer=payer, category=category, notes=notes).model_dump_json()

    return search_policy


def _case_block(case: DenialCase) -> str:
    return "CASE_JSON_START\n" + case.model_dump_json() + "\nCASE_JSON_END"


def _kickoff(crew: Crew) -> list[str]:
    # Keeps a terminal session from stopping on CrewAI's tracing prompt.
    os.environ["CREWAI_TESTING"] = "true"
    result = crew.kickoff()
    return [str(task.raw) for task in result.tasks_output]

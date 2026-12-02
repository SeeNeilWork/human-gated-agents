# Denial triage, with a person at the gate

A small workflow for triaging **fictional** denied healthcare claims. Four agents read a denial, look up a local policy note, and draft a next step. A person approves, edits, or rejects that draft. Nothing is written to the outbox until they do.

The agents are built with [CrewAI](https://github.com/crewAIInc/crewAI). The default model is a deterministic offline stand-in, so the tests, CI, and the demo run with no API key and no spend.

This is not a billing system, not a coverage decision, and not something to point at a real claim. The payers, patients, member ids, and claim numbers are made up. CARC and RARC values are the public code numbers only. This repo does not reproduce the X12 code-list text.

## What it does

1. **Intake** reads one synthetic denial (codes, payer, amounts, notes) and puts it in a category: eligibility, authorization, coding/bundling, timely filing, medical necessity, duplicate, underpayment, or other.
2. **Research** searches a local folder of markdown policy files and cites the paragraph it used. The quote has to be copied from the file.
3. **Drafting** proposes one next action: appeal, corrected claim, rebill, write-off, or a patient-statement hold. It writes the appeal letter or the work note.
4. **QA** checks the draft against that citation. It flags a quote that is not in the file, an action the printed decision rule does not select, a dollar amount that is not on the case, and language that promises payment.
5. **A person** approves the draft, edits it and approves the edit, or rejects it with a note. A rejection goes back to drafting with that note. The outbox stays empty.

Every step is appended to an audit log: who, what, when, and why.

## Why the person is not optional

Denied-claim work creates a record. An appeal can say the wrong thing. A write-off can drop money that should have been pursued. A patient statement can bill someone who should not have been billed. A model will write those sentences in a confident voice whether or not the policy file supports them.

The gate is there so a person sees the citation, the draft, and the flags before anything leaves the queue. It is also enforced in the code, not only in the UI:

- The outbox has one write method, `deliver`.
- `deliver` accepts only an approval seal.
- The seal's constructor raises. `ApprovalGate.decide` is the only place that mints one, and only for approve or edit.
- A reject does not mint a seal.
- Tests check that running the crew, rejecting a draft, and presenting a forged seal all leave the outbox empty.

A flagged draft can still be approved. The reason then has to be long enough to say why, and that reason is what the audit log stores. Hiding the flag would be worse than recording the override.

## Architecture

```mermaid
flowchart TD
  caseFile[Synthetic denial] --> intake[Intake agent]
  intake --> research[Research agent]
  research --> kb[(Local policy markdown)]
  kb --> research
  research --> draft[Drafting agent]
  draft --> qa[QA agent]
  qa --> queue[Review queue]
  queue --> human{Person}
  human -->|approve or edit| outbox[Outbox file]
  human -->|reject with a note| draft
  human --> audit[(Audit log)]
  outbox --> audit
```

"Sent" in this project means a markdown file landed in the outbox. There is no payer connection and no submit call.

## Quickstart

Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"

pytest
ruff check .

denial-triage seed
streamlit run streamlit_app.py
```

`seed` runs all 15 synthetic denials into `./var/pending/` and prints a run id for each. The outbox count at the end is 0.

Review one case from the terminal:

```bash
denial-triage queue
denial-triage show RUN_ID
denial-triage decide RUN_ID --action reject \
  --actor "Ada Reviewer" \
  --reason "Say which paragraph the hold is based on."
```

`reject` writes a new pending review and quotes the reason in the revised draft. `approve` writes one file under `./var/outbox/`. `edit` takes `--text` (a string, or a path to a file) and writes that text instead.

`denial-triage review` walks the queue with a prompt: approve, edit, reject, skip, quit.

The working directory and the data directory can be overridden with `--var` and `--data`, or with `DENIAL_TRIAGE_VAR` and `DENIAL_TRIAGE_DATA`.

## Offline model, and an optional hosted one

With no configuration, every agent call goes through `DeterministicLLM`. It reads a `TASK_KIND` marker in the task, applies a fixed CARC-to-category map, calls the `search_policy` tool, and fills the draft from the decision rule printed in the cited section. Token counts are estimated at about four characters per token. Cost is recorded as $0. Latency is the time the call actually took.

That model is a scripted reader of the files in this repo. It is not a clinical model, and it will not do something reasonable with a denial that does not match those files.

To use a hosted model, copy `.env.example` to `.env` and set all three of these. Leave any of them blank and the project stays offline. `OPENAI_API_KEY` is ignored on purpose, so a key already in the environment is not picked up by accident.

```bash
LLM_BASE_URL=https://api.example.com/v1
LLM_API_KEY=
LLM_MODEL=
```

`LLM_BASE_URL` is an OpenAI-compatible root. The client posts to `{LLM_BASE_URL}/chat/completions`. Optional `LLM_PROMPT_USD_PER_1K` and `LLM_COMPLETION_USD_PER_1K` are your own price estimate for the tracker. The provider is not asked what it charges. Do not commit `.env`.

Each run stores prompt tokens, completion tokens, per-call latency, estimated cost, and wall-clock time on the pending review. The Streamlit page shows the totals.

## Policy files

`data/policies/` has one markdown file per fictional payer. Each category section is a few sentences plus a `decision-rule` block. The research tool returns the sentence that matches the notes, and the draft has to include that sentence. If two payers disagree in a later edit, the load-time checks and the tests are what catch a rule that no longer matches its own paragraph.

`data/cases/denials.json` has 15 denials. Names, ids, and payers are synthetic. There is no patient data here, and there should not be.

## Audit log

`var/audit/audit.jsonl` is append-only. One JSON object per line:

| Field | Meaning |
| --- | --- |
| `actor` | Who. A person's name, or `system:intake` and the other agents. |
| `event` | What. `run_started`, `agent_completed`, `review_ready`, `human_decision`, `decision_blocked`, `rework_ready`, `dispatched`. |
| `at` | When, UTC. |
| `reason` | Why. Required for a human decision. |
| `case_id`, `run_id` | Which item. |
| `detail` | Action, flags, outbox file name, token totals. |

A blocked approval (flagged draft, short reason, or a fifth rejection) is logged too. It does not write the outbox.

## Tests

```bash
pytest
ruff check .
```

GitHub Actions runs the same two commands on Python 3.12. `tests/__init__.py` is present and pytest is configured with `pythonpath = ["."]`.

Coverage is focused on routing, the gate, and the audit log: all 15 cases through the crew, approve, edit, reject, a forged seal, a second delivery of the same run, and the revision cap. The offline path does not read `OPENAI_API_KEY`.

## Screenshots

One case open after `denial-triage seed`. The citation is a sentence copied from the local policy file. Cost on the offline model is $0, and the outbox count is 0.

![Review queue with the policy citation beside the case](docs/screenshots/review-queue.png)

The bottom of the same screen: the QA result is clear, the approve and reject buttons are the only way forward, and the audit log so far is just the agent run.

![Draft, approval buttons, and the agent audit trail](docs/screenshots/case-detail.png)

Editing the draft to say payment is guaranteed raises a flag. The outbox is still empty.

![QA flag on an edited draft that promises payment](docs/screenshots/qa-flag.png)

Approving a different, clean draft writes one outbox file. The audit line names the person, the decision, and the reason.

![Audit log after an approval, with the outbox count at 1](docs/screenshots/audit-after-approval.png)

## Layout

```
denial_triage/     crew, gate, outbox, audit log, CLI
data/cases/        15 synthetic denials
data/policies/     fictional payer rules
streamlit_app.py   review queue
tests/             pytest
.github/workflows/ ruff and pytest
```

`var/` is created at runtime and is gitignored. It holds `pending/`, `resolved/`, `outbox/`, and `audit/`.

## License

MIT. See [LICENSE](LICENSE).

# Cedar and Pine Benefits

Cedar and Pine Benefits is a fictional regional plan. Not a real insurer.
The paragraphs below are the only rules the research tool is allowed to cite.
CARC numbers are identifiers. This file does not reproduce the X12 code-list text.

## eligibility

This section is the Cedar and Pine Benefits rule for eligibility denials.

If the notes say the member id on the claim does not match the id on file, submit a corrected claim and do not appeal.

If the notes say coverage was still active on the date of service, draft an appeal and cite this sentence.

If the notes say coverage ended before the date of service, do not appeal. Place a patient-statement hold for eligibility review.

```decision-rule
{
  "signals": [
    {
      "contains": "the member id on the claim does not match",
      "action": "corrected_claim"
    },
    {
      "contains": "coverage was still active on the date of service",
      "action": "appeal"
    },
    {
      "contains": "coverage ended before the date of service",
      "action": "patient_statement_hold"
    }
  ],
  "default": "patient_statement_hold"
}
```

## authorization

This section is the Cedar and Pine Benefits rule for authorization denials.

If the notes say the auth id was left off the claim, submit a corrected claim and include the auth id from the chart.

If the notes say no authorization on file, do not appeal. The next action in this synthetic policy is a write-off, and a person still has to approve it.

```decision-rule
{
  "signals": [
    {
      "contains": "the auth id was left off the claim",
      "action": "corrected_claim"
    },
    {
      "contains": "no authorization on file",
      "action": "write_off"
    }
  ],
  "default": "write_off"
}
```

## coding_bundling

This section is the Cedar and Pine Benefits rule for coding bundling denials.

If the notes say the modifier is not supported, submit a corrected claim without that modifier.

If the notes say rebill as a single line, submit a corrected claim with one line.

If the notes say a distinct service is documented, draft an appeal and cite this sentence.

```decision-rule
{
  "signals": [
    {
      "contains": "the modifier is not supported",
      "action": "corrected_claim"
    },
    {
      "contains": "rebill as a single line",
      "action": "corrected_claim"
    },
    {
      "contains": "a distinct service is documented",
      "action": "appeal"
    }
  ],
  "default": "corrected_claim"
}
```

## timely_filing

This section is the Cedar and Pine Benefits rule for timely filing denials.

If the notes say a clearinghouse acknowledgement is on file inside the plan limit, draft an appeal and cite this sentence.

If the notes say no proof of earlier submission, do not appeal. The next action in this synthetic policy is a write-off.

```decision-rule
{
  "signals": [
    {
      "contains": "a clearinghouse acknowledgement is on file inside the plan limit",
      "action": "appeal"
    },
    {
      "contains": "no proof of earlier submission",
      "action": "write_off"
    }
  ],
  "default": "write_off"
}
```

## medical_necessity

This section is the Cedar and Pine Benefits rule for medical necessity denials.

If the notes say the required diagnosis list matches the claim, draft an appeal and cite this sentence. Do not add clinical facts that are not in the notes.

If the notes say the chart does not contain the required record, do not appeal and do not invent the missing fact. Place a patient-statement hold until the record is in the file.

```decision-rule
{
  "signals": [
    {
      "contains": "the required diagnosis list matches the claim",
      "action": "appeal"
    },
    {
      "contains": "the chart does not contain the required record",
      "action": "patient_statement_hold"
    }
  ],
  "default": "patient_statement_hold"
}
```

## duplicate

This section is the Cedar and Pine Benefits rule for duplicate denials.

If the notes say the original claim was voided, submit a rebill. Do not call it a duplicate write-off.

If the notes say the original claim was already paid in full, do not appeal and do not rebill. The next action in this synthetic policy is a write-off.

```decision-rule
{
  "signals": [
    {
      "contains": "the original claim was voided",
      "action": "rebill"
    },
    {
      "contains": "already paid in full",
      "action": "write_off"
    }
  ],
  "default": "write_off"
}
```

## underpayment

This section is the Cedar and Pine Benefits rule for underpayment denials.

If the notes say the payer allowed less than the contracted rate, draft an appeal and cite the contracted rate from the notes. Do not invent a rate.

If the notes say the paid amount equals the contracted rate, do not appeal. The next action in this synthetic policy is a write-off of the contractual reduction.

```decision-rule
{
  "signals": [
    {
      "contains": "the payer allowed less than the contracted rate",
      "action": "appeal"
    },
    {
      "contains": "the paid amount equals the contracted rate",
      "action": "write_off"
    }
  ],
  "default": "write_off"
}
```

## other

This section is the Cedar and Pine Benefits rule for other denials.

This denial does not match a category in the local file. Place a patient-statement hold and let a person decide. Do not invent a policy.

```decision-rule
{
  "signals": [],
  "default": "patient_statement_hold"
}
```

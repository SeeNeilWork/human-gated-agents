"""Map a CARC to a denial category.

The offline model uses this map. It is a fixed list, not a guess about a
real payer's configuration. Codes that are not on the list become ``other``
so a person has to decide.
"""

from __future__ import annotations

from denial_triage.models import Category, Classification, DenialCase

# Public code numbers only. The words here are this project's labels,
# not the X12 code-list text.
CARC_CATEGORY: dict[str, Category] = {
    "26": "eligibility",
    "27": "eligibility",
    "31": "eligibility",
    "140": "eligibility",
    "197": "authorization",
    "198": "authorization",
    "210": "authorization",
    "284": "authorization",
    "296": "authorization",
    "302": "authorization",
    "4": "coding_bundling",
    "97": "coding_bundling",
    "182": "coding_bundling",
    "236": "coding_bundling",
    "29": "timely_filing",
    "286": "timely_filing",
    "50": "medical_necessity",
    "18": "duplicate",
    "45": "underpayment",
}

CATEGORY_BLURB: dict[Category, str] = {
    "eligibility": "coverage or member identity",
    "authorization": "authorization",
    "coding_bundling": "coding or bundling",
    "timely_filing": "timely filing",
    "medical_necessity": "medical necessity",
    "duplicate": "a duplicate claim",
    "underpayment": "the allowed amount",
    "other": "a category this map does not name",
}


def classify(case: DenialCase) -> Classification:
    category = CARC_CATEGORY.get(case.carc, "other")
    known = case.carc in CARC_CATEGORY
    if known:
        rationale = (
            f"CARC {case.carc} is on the offline model's {category.replace('_', ' ')} "
            f"list ({CATEGORY_BLURB[category]})."
        )
        confidence = 0.94
    else:
        rationale = (
            f"CARC {case.carc} is not on the offline model's list. "
            "Left as other so a person can categorize it."
        )
        confidence = 0.35
    return Classification(
        category=category,
        carc=case.carc,
        carc_group=case.carc_group,
        rarc=case.rarc,
        confidence=confidence,
        rationale=rationale,
    )

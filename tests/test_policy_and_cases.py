"""The local files stay fictional, and every payer uses the same decision rules."""

import re
from pathlib import Path

from denial_triage.policy_kb import PolicyError, PolicyKB

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"

BANNED = (
    "athenahealth",
    "athena health",
    "us anesthesia partners",
    "unitedhealthcare",
    "united healthcare",
    "aetna",
    "cigna",
    "anthem",
    "humana",
    "kaiser",
    "blue cross",
    "blue shield",
    "medicare",
    "medicaid",
    "bcbs",
    "optum",
)

PATIENTS = {
    "Alex Example",
    "Jordan Sample",
    "Casey Placeholder",
    "Riley Synthetic",
    "Quinn Fictional",
    "Avery Demo",
    "Parker Notreal",
    "Rowan Madeup",
    "Skyler Testcase",
    "Drew Imaginary",
    "Emery Sampleton",
    "Harper Pseudonym",
    "Finley Construct",
    "Blake Nonpatient",
    "Taylor Standin",
}

SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
PHONE = re.compile(r"\b\d{3}-\d{3}-\d{4}\b")


def test_fifteen_fictional_cases(runtime) -> None:
    cases = runtime.load_cases()
    assert len(cases) == 15
    assert len({case.case_id for case in cases}) == 15
    for case in cases:
        assert case.patient_name in PATIENTS
        assert case.patient_id.startswith("PAT-SYN-")
        assert case.member_id.startswith("MBR-SYN-")
        assert case.claim_id.startswith("CLM-SYN-")
        assert "SYN" in case.case_id or case.case_id[:2].isalpha()
        blob = " ".join(
            [
                case.patient_name,
                case.payer,
                case.plan_name,
                case.provider_name,
                case.payer_note,
                case.file_notes,
            ]
        )
        lowered = blob.lower()
        for banned in BANNED:
            assert banned not in lowered
        assert SSN.search(blob) is None
        assert PHONE.search(blob) is None


def test_policy_files_share_rules_and_quotes_are_real(runtime) -> None:
    kb = runtime.kb
    payers = kb.payers()
    assert len(payers) == 5
    first = payers[0]
    for payer in payers[1:]:
        for name in kb._files[first]:
            left = kb.section(first, name).rule
            right = kb.section(payer, name).rule
            assert left == right
    for filename, raw in kb._raw.items():
        assert "Not a real insurer." in raw
        for payer_sections in kb._files.values():
            for section in payer_sections.values():
                if section.source_file != filename:
                    continue
                for paragraph in section.paragraphs:
                    assert paragraph in raw


def test_broken_policy_file_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "broken.md"
    bad.write_text("# Nowhere Plan\n\n## eligibility\n\nNo rule here.\n", encoding="utf-8")
    try:
        PolicyKB(tmp_path)
    except PolicyError as exc:
        assert "decision-rule" in str(exc)
    else:
        raise AssertionError("expected PolicyError")


def test_repository_text_does_not_name_banned_organizations() -> None:
    roots = [DATA, ROOT / "denial_triage", ROOT / "streamlit_app.py", ROOT / "README.md"]
    blobs = []
    for root in roots:
        if root.is_file():
            blobs.append(root.read_text(encoding="utf-8"))
        elif root.exists():
            for path in root.rglob("*"):
                if path.suffix.lower() in {".py", ".md", ".json", ".toml"}:
                    blobs.append(path.read_text(encoding="utf-8"))
    # README may not exist yet during a partial run; the data and package must.
    text = "\n".join(blobs).lower()
    for banned in ("athenahealth", "us anesthesia partners"):
        assert banned not in text

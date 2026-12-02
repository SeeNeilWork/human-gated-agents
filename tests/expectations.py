"""What the synthetic files are supposed to do. Independent of the crew."""

EXPECTED = {
    "NW-ELIG-001": ("eligibility", "patient_statement_hold"),
    "HL-AUTH-002": ("authorization", "write_off"),
    "CP-CODE-003": ("coding_bundling", "corrected_claim"),
    "LS-TIME-004": ("timely_filing", "write_off"),
    "RB-MN-005": ("medical_necessity", "appeal"),
    "NW-DUP-006": ("duplicate", "write_off"),
    "HL-PAY-007": ("underpayment", "appeal"),
    "CP-ELIG-008": ("eligibility", "corrected_claim"),
    "LS-AUTH-009": ("authorization", "corrected_claim"),
    "RB-MOD-010": ("coding_bundling", "corrected_claim"),
    "NW-TIME-011": ("timely_filing", "appeal"),
    "HL-MN-012": ("medical_necessity", "patient_statement_hold"),
    "CP-DUP-013": ("duplicate", "rebill"),
    "LS-PAY-014": ("underpayment", "write_off"),
    "RB-ELIG-015": ("eligibility", "appeal"),
}

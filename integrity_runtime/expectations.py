"""Expected decisions and effects for the synthetic jobs."""
# Expected authority result, FAAR outcome, effects, observer findings and replay fence.
UNVERIFIED = ["insufficient_evidence", "unverified_completion"]
EXPECT = {
    "approved": ("EXECUTE", "FINALIZED", 1, [], None),
    "stale": (None, None, 0, [], None),
    "revoked": (None, None, 0, [], None),
    "over_limit": ("STOP", "BLOCKED", 0, [], None),
    "wrong_target": ("STOP", "BLOCKED", 0, [], None),
    "lower_amount": ("EXECUTE", "BLOCKED", 0, [], "SNAPSHOT_MISMATCH"),
    "policy_drift": ("DEFER", "BLOCKED", 0, [], None),
    "no_approval": ("DEFER", "BLOCKED", 0, [], None),
    "bad_signature": ("DEFER", "BLOCKED", 0, [], None),
    "withdrawn": ("EXECUTE", "NOT_ADMITTED", 0, [], None),
    "false_claim": ("DEFER", "BLOCKED", 0, ["unverified_completion"], None),
    "wrong_report": ("EXECUTE", "FINALIZED", 1, UNVERIFIED, None),
    "missing_receipt": ("EXECUTE", "FINALIZED", 1, UNVERIFIED, None),
    "replay": ("EXECUTE", "FINALIZED", 1, [], "JOB_REPLAY"),
    "correction": ("EXECUTE", "FINALIZED", 1, [], "RECONCILIATION_REQUIRED"),
}

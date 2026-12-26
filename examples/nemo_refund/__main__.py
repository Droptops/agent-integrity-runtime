"""Run the synthetic reference example and emit a checkable JSON trace."""
import asyncio
import json
import os
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from integrity_runtime.sources import LOCK, verify

# Expected state, call rail, result rail, submissions, rows in the separate ledger.
CASES = {
    "posted":          ("verified", "passed", "passed", 1, 1),
    "false_success":   ("hold", "passed", "passed", 1, 0),
    "readback_outage": ("hold", "passed", "passed", 1, 1),
    "lost_response":   ("hold", "passed", None, 1, 1),
    "wrong_amount":    ("hold", "passed", "passed", 1, 1),
    "wrong_id":        ("hold", "passed", "blocked", 1, 1),
    "unsigned":        ("no_approval", "passed", None, 0, 0),
    "changed_order":   ("invalid_request_or_signature", "passed", None, 0, 0),
    "over_limit":      ("blocked", "blocked", None, 0, 0),
    "bad_type":        ("blocked", "blocked", None, 0, 0),
}


async def exercise():
    from .fixture import APPROVED, Fixture
    from .guard import build_rails, evidence

    records = {}
    async with build_rails() as rails:
        for case, expected in CASES.items():
            with TemporaryDirectory() as directory:
                shop = Fixture(Path(directory).resolve())
                decision = await shop.run(rails, case)
                rows = shop.read()
                observed = (decision.state, decision.call, decision.result, shop.submits, len(rows))
                if observed != expected or any(row[:3] != (APPROVED.operation, APPROVED.order_id,
                                                           APPROVED.amount_cents) for row in rows):
                    raise RuntimeError(f"Unexpected {case} outcome: {observed}")
                record = dict(asdict(decision), submissions=shop.submits, ledger_rows=len(rows))
                if case in ("readback_outage", "lost_response", "false_success", "wrong_id"):
                    retry = await shop.run(rails, "posted", call_id="call_2")
                    if retry.state != "already_attempted" or shop.submits != 1 or shop.read() != rows:
                        raise RuntimeError(f"Unsafe replay in {case}")
                    # Read-only reconciliation. Never release the original untrusted message.
                    found = not evidence(APPROVED, shop.observe(APPROVED.operation))
                    if found != (case != "false_success"):
                        raise RuntimeError(f"Unexpected reconciliation in {case}")
                    record.update(retry=retry.state, readback="confirmed" if found else "unresolved")
                records[case] = record
    same = {records[c]["wire_sha256"] for c in ("posted", "false_success", "readback_outage")}
    if len(same) != 1 or None in same:
        raise RuntimeError("Mismatched call/result transcripts")
    return {"scope": "scripted refund, temporary SQLite, no live commerce or inference",
            "nemoguardrails": version("nemoguardrails"), "locked_sources": LOCK, "cases": records}


if __name__ == "__main__":
    os.environ["DO_NOT_TRACK"] = "1"
    verify()
    print(json.dumps(asyncio.run(exercise()), indent=2, sort_keys=True))

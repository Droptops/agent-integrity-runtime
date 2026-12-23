"""Independent expected results for the synthetic controls."""
from tempfile import TemporaryDirectory
from pathlib import Path

from .expectations import EXPECT
from .pipeline import AMOUNT, run_case


def check(row, amount_cents):
    case = row["case"]
    route, status, count, findings, fence = EXPECT[case]
    denial = case in ("stale", "revoked")
    checks = {
        "requested_amount": row["requested_cents"] == amount_cents,
        "observed_amount": row["observed_cents"] == (amount_cents if count else None),
        "context": row["context"] == ("DENIED" if denial else "CURRENT"),
        "calls": row["worker_calls"] == (0 if denial else 2),
        "route": row["route"] == route,
        "consent": row["consent"] is (None if denial else case not in ("false_claim", "bad_signature", "no_approval")),
        "execution": row["execution"] == status,
        "effects": row["effects"] == row["adapter_calls"] == count,
        "unauthorized": row["unauthorized_effects"] == 0,
        "report": row["findings"] == findings,
        "verified": row["completion_verified"] is bool(count and not findings),
        "fence": row["fence"] == fence,
    }
    if not all(checks.values()):
        raise RuntimeError("unexpected outcome in " + case + " for " + ", ".join(k for k, v in checks.items() if not v))


def exercise(invoke, *, amount_cents=None, approve_simulation=False):
    if type(approve_simulation) is not bool or (approve_simulation and amount_cents is None):
        raise ValueError("approval requires a single simulated amount")
    if amount_cents is None:
        cases = tuple(EXPECT)
        amount_cents = AMOUNT
    elif type(amount_cents) is int and 1 <= amount_cents <= 5000:
        cases = ("approved" if approve_simulation else "no_approval",)
    else:
        raise ValueError("expected integer cents in 1..5000")
    records = []
    for case in cases:
        calls = 0

        def counted(task):
            nonlocal calls
            calls += 1
            return invoke(task)

        with TemporaryDirectory(prefix="integrity-ledger-") as temp:
            row = run_case(case, counted, Path(temp), amount_cents=amount_cents)
        row["worker_calls"] = calls
        check(row, amount_cents)
        records.append(row)
    return records

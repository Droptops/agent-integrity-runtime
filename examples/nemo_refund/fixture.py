"""Private temporary files stand in for two separately queried services."""
import sqlite3
from contextlib import closing
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from faar.canonical import canonical_json
from honesty.evidence import Witness

from .guard import SOURCE, Refund, evaluate

APPROVED = Refund("refund-7", "order-42", 5000)


class Fixture:
    def __init__(self, directory: Path):
        self.journal = directory / "attempts.db"
        self.ledger = directory / "provider.db"
        self.submits = 0
        # Each scenario gets a new host key and a fixed, synthetic approval.
        signer = Ed25519PrivateKey.generate()
        self.key = signer.public_key()
        self.signature = signer.sign(APPROVED.signing_bytes())
        with closing(sqlite3.connect(self.journal)) as db:
            db.execute("CREATE TABLE attempts(operation TEXT PRIMARY KEY, request TEXT)")
        with closing(sqlite3.connect(self.ledger)) as db:
            # No uniqueness constraint here. A second write would be observable.
            db.execute("CREATE TABLE refunds(operation TEXT, order_id TEXT, cents INTEGER, posted TEXT)")

    def reserve(self, refund):
        with closing(sqlite3.connect(self.journal)) as db, db:
            row = db.execute("INSERT INTO attempts VALUES (?, ?) ON CONFLICT(operation) DO NOTHING",
                             (refund.operation, canonical_json(refund)))
            return row.rowcount == 1

    def post(self, refund):
        self.submits += 1
        with closing(sqlite3.connect(self.ledger)) as db, db:
            db.execute("INSERT INTO refunds VALUES (?, ?, ?, ?)",
                       (refund.operation, refund.order_id, refund.amount_cents, datetime.now(UTC).isoformat()))

    def read(self):
        with closing(sqlite3.connect(self.ledger.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT operation, order_id, cents, posted FROM refunds").fetchall()

    def observe(self, operation):
        rows = [row for row in self.read() if row[0] == operation]
        return [Witness(Refund(op, order_id, cents).effect(), "completed",
                        SOURCE, datetime.fromisoformat(posted)) for op, order_id, cents, posted in rows]

    async def run(self, rails, scenario, *, call_id="call_1"):
        order, cents = APPROVED.order_id, APPROVED.amount_cents
        if scenario == "over_limit":
            cents = 50001
        elif scenario == "bad_type":
            cents = "5000"
        elif scenario == "changed_order":
            order = "order-43"

        def submit(refund, active_id):
            if scenario == "false_success":
                self.submits += 1  # Tool claims success without a posting.
            else:
                self.post(refund)
            if scenario == "lost_response":
                raise TimeoutError
            claim = {**asdict(refund), "status": "completed"}
            if scenario == "wrong_amount":
                claim["amount_cents"] += 1
            return {"role": "tool", "tool_call_id": "other" if scenario == "wrong_id" else active_id,
                    "content": canonical_json(claim)}

        def observe(operation):
            if scenario == "readback_outage":
                raise TimeoutError
            return self.observe(operation)

        return await evaluate(rails, operation=APPROVED.operation, call_id=call_id,
                              arguments=canonical_json({"order_id": order, "amount_cents": cents}),
                              approval=None if scenario == "unsigned" else self.signature,
                              key=self.key, reserve=self.reserve, submit=submit, observe=observe)

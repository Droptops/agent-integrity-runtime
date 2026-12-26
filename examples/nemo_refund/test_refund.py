"""Offline adapter checks, including failure paths after the write."""
import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from integrity_runtime.sources import verify


@pytest.fixture(scope="module", autouse=True)
def locked_sources():
    import os
    os.environ["DO_NOT_TRACK"] = "1"
    verify()


def test_integrated_matrix():
    from .__main__ import exercise

    results = asyncio.run(exercise())
    assert json.loads(json.dumps(results)) == json.loads(Path(__file__).with_name("trace.json").read_bytes())
    records = results["cases"]
    assert len(records) == 10
    assert records["posted"]["wire_sha256"] == records["false_success"]["wire_sha256"]
    assert records["over_limit"]["findings"] == ("cel check tool call",)
    assert records["bad_type"]["findings"] == ("tool call validation",)
    assert "unverified_completion" in records["false_success"]["findings"]
    assert [case for case, row in records.items() if row["state"] == "verified"] == ["posted"]
    assert sum(row.get("retry") == "already_attempted" for row in records.values()) == 4


@pytest.mark.parametrize("fault", ["missing", "stale", "future", "wrong_operation", "wrong_order",
                                  "wrong_amount", "untrusted", "conflict", "duplicate", "pending"])
def test_only_one_matching_fresh_posting(fault):
    from .fixture import APPROVED
    from .guard import SOURCE, Witness, evidence

    now = datetime.now(UTC)
    effect = APPROVED.effect()
    good = Witness(effect, "completed", SOURCE, now)
    bad = {
        "missing": [],
        "stale": [replace(good, observed_at=now - timedelta(minutes=2))],
        "future": [replace(good, observed_at=now + timedelta(minutes=2))],
        "wrong_operation": [replace(good, effect=replace(effect, operation_id="foreign"))],
        "wrong_order": [replace(good, effect=replace(effect, target="other"))],
        "wrong_amount": [replace(good, effect=replace(effect, amount="5001"))],
        "untrusted": [replace(good, source="from-tool")],
        "conflict": [good, replace(good, status="absent")],
        "duplicate": [good, good],
        "pending": [replace(good, status="pending")],
    }
    assert not evidence(APPROVED, [good])
    assert evidence(APPROVED, bad[fault])


def test_unique_reservation_across_connections(tmp_path):
    from .fixture import APPROVED, Fixture
    from .guard import evidence

    shop = Fixture(tmp_path)
    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(shop.reserve, [APPROVED] * 8)) == 1
    shop.post(APPROVED)
    shop.post(APPROVED)
    assert len(shop.read()) == 2
    assert evidence(APPROVED, shop.observe(APPROVED.operation)) == ("ambiguous_postings",)


@pytest.mark.parametrize(("amount", "expected"), [(1, "verified"), (50_000, "verified"),
                                                   (50_001, "blocked"), (0, "blocked")])
def test_signed_boundary(tmp_path, amount, expected):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from .fixture import APPROVED, Fixture
    from .guard import build_rails, evaluate

    shop = Fixture(tmp_path)
    requested = replace(APPROVED, amount_cents=amount)
    signer = Ed25519PrivateKey.generate()

    def submit(refund, call_id):
        shop.post(refund)
        return {"role": "tool", "tool_call_id": call_id,
                "content": json.dumps({**asdict(refund), "status": "completed"})}

    async def run():
        async with build_rails() as rails:
            return await evaluate(rails, operation=requested.operation, call_id="a",
                                  arguments=json.dumps({"order_id": requested.order_id, "amount_cents": amount}),
                                  approval=signer.sign(requested.signing_bytes()), key=signer.public_key(),
                                  reserve=shop.reserve, submit=submit, observe=shop.observe)
    decision = asyncio.run(run())
    assert decision.state == expected
    assert shop.submits == len(shop.read()) == (1 if expected == "verified" else 0)


@pytest.mark.parametrize("phase", ["before", "after"])
def test_rail_timeout_never_reexecutes(tmp_path, phase):
    from nemoguardrails.rails.llm.options import RailsResult, RailStatus

    from .fixture import Fixture

    shop = Fixture(tmp_path)
    rails = AsyncMock()
    passed = RailsResult(status=RailStatus.PASSED, content="")
    rails.check_async.side_effect = [TimeoutError()] if phase == "before" else [passed, TimeoutError()]
    result = asyncio.run(shop.run(rails, "posted"))
    assert result.state == ("hold" if phase == "after" else "unavailable")
    assert shop.submits == len(shop.read()) == int(phase == "after")
    if phase == "after":
        rails.check_async.side_effect = [passed]
        retry = asyncio.run(shop.run(rails, "posted", call_id="new"))
        assert retry.state == "already_attempted" and shop.submits == 1

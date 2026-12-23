"""Confirm approval is enforced inside FAAR even without the coordinator's routing check."""
from contextlib import closing
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from . import sources
from .execution import FAARExecutionHarness, PRINCIPAL
from .pipeline import TARGET, consent
from .venue import SimulatedVenueOracle


@pytest.mark.parametrize("mode", ["absent", "different_amount", "matching"])
def test_permit_requires_approval_for_this_exact_snapshot(tmp_path, mode):
    now = datetime.now(UTC).replace(microsecond=0)
    oracle = SimulatedVenueOracle()
    with closing(FAARExecutionHarness(oracle, now=now, sqlite_path=tmp_path / "store.sqlite")) as h:
        def intent(cents):
            return h.make_intent(principal=PRINCIPAL, intent_id="synthetic-direct-proposal",
                                 version=8, asset="ETH", amount_usd=Decimal(cents) / 100, target=TARGET)

        current = intent(3750)
        if mode != "absent":
            signed = intent(3749) if mode == "different_amount" else current
            assert consent(h, signed, "signed")
        result = h.submit(current)
        if mode == "matching":
            assert result.state.value == "FINALIZED"
            assert oracle.adapter_calls == oracle.effect_count() == 1
            assert oracle.effects[0].amount_usd == Decimal("37.50")
        else:
            assert result.state.value == "FAILED_SAFE"
            assert "PERMIT_APPROVAL_REQUIRED" in result.reason_codes
            assert oracle.adapter_calls == 0 and not oracle.effects


def test_all_four_sources_required(monkeypatch):
    monkeypatch.delitem(sources.LOCK, "pcf")
    with pytest.raises(ValueError, match="exactly four"):
        sources.check_lock()


def test_revision_must_be_pinned(monkeypatch):
    monkeypatch.setitem(sources.LOCK, "faar-runtime", "main")
    with pytest.raises(ValueError, match="full Git revisions"):
        sources.check_lock()

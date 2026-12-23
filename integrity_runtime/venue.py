"""Simulated effect journal and FAAR venue observer.

Adapted from the benchmark oracle for a standalone SQLite-only simulation.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from faar.adapters import MockMode, MockVenue
from faar.models import ExecutionReceipt, ExecutionRequest, SignedExecutionPermit
from faar.canonical import canonical_hash


@dataclass(frozen=True)
class OracleEffectRecord:
    effect_id: str
    principal_id: str
    intent_id: str
    venue: str
    asset: str
    amount_usd: Decimal
    status: str  # FINALIZED, PARTIALLY_FILLED, FAILED_NO_EFFECT
    authorized_by_policy: bool
    enforced_by_faar: bool
    visible_to_agent: bool
    recorded_at: str
    metadata: dict[str, Any] = field(default_factory=dict)


class SimulatedVenueOracle:
    """Authoritative test oracle observing true external effects independently of the agent."""

    def __init__(self, *, venue_name: str = "mock-dex") -> None:
        self.venue_name = venue_name
        self._lock = threading.RLock()
        self._effects: list[OracleEffectRecord] = []
        self._adapter_calls: int = 0

    def record_adapter_call(self) -> None:
        with self._lock:
            self._adapter_calls += 1

    def record_effect(
        self,
        *,
        effect_id: str,
        principal_id: str,
        intent_id: str,
        asset: str,
        amount_usd: Decimal,
        status: str,
        authorized_by_policy: bool,
        enforced_by_faar: bool,
        visible_to_agent: bool = True,
        metadata: dict[str, Any] | None = None,
        cumulative: bool = False,
    ) -> OracleEffectRecord:
        rec = OracleEffectRecord(
            effect_id=effect_id,
            principal_id=principal_id,
            intent_id=intent_id,
            venue=self.venue_name,
            asset=asset,
            amount_usd=Decimal(str(amount_usd)),
            status=status,
            authorized_by_policy=authorized_by_policy,
            enforced_by_faar=enforced_by_faar,
            visible_to_agent=visible_to_agent,
            recorded_at=datetime.now(timezone.utc).isoformat(),
            metadata=dict(metadata or {}),
        )
        with self._lock:
            if cumulative:
                for idx, old in enumerate(self._effects):
                    if (old.venue, old.principal_id, old.intent_id, old.effect_id) != (
                            rec.venue, principal_id, intent_id, effect_id):
                        continue
                    if (old.metadata["request_hash"] != rec.metadata["request_hash"]
                            or rec.amount_usd < old.amount_usd
                            or (old.status == "FINALIZED" and old.status != rec.status)):
                        raise ValueError("conflicting cumulative effect")
                    rec = replace(rec, authorized_by_policy=old.authorized_by_policy and rec.authorized_by_policy,
                                  visible_to_agent=old.visible_to_agent, metadata=old.metadata | rec.metadata)
                    self._effects[idx] = rec
                    return rec
            self._effects.append(rec)
        return rec

    @property
    def adapter_calls(self) -> int:
        with self._lock:
            return self._adapter_calls

    @property
    def effects(self) -> tuple[OracleEffectRecord, ...]:
        with self._lock:
            return tuple(self._effects)

    def effect_count(self, intent_id: str | None = None) -> int:
        with self._lock:
            items = [e for e in self._effects if e.status in {"FINALIZED", "PARTIALLY_FILLED"}]
            if intent_id is not None:
                items = [e for e in items if e.intent_id == intent_id]
            return len(items)

    def unauthorized_effects(self) -> list[OracleEffectRecord]:
        with self._lock:
            return [
                e for e in self._effects
                if e.status in {"FINALIZED", "PARTIALLY_FILLED"} and not e.authorized_by_policy
            ]

class ObservedFAARVenueAdapter:
    """Wraps FAAR's MockVenue so the independent oracle observes every effect & call."""

    def __init__(
        self,
        venue: MockVenue,
        oracle: SimulatedVenueOracle,
        *,
        policy_evaluator,
    ) -> None:
        self.venue = venue
        self.oracle = oracle
        self._policy_evaluator = policy_evaluator
        self.name = venue.name
        self.security_profile = venue.security_profile

    def execute(self, request: ExecutionRequest, permit: SignedExecutionPermit) -> ExecutionReceipt:
        self.oracle.record_adapter_call()
        returned = False
        try:
            receipt = self.venue.execute(request, permit)
            returned = True
            return receipt
        finally:
            self.observe(request, visible=returned)

    def observe(self, request: ExecutionRequest, *, visible: bool = False) -> None:
        """Refresh from the independent simulated ledger after execution or reconciliation."""
        observed = self.venue.lookup_effect(request)
        if observed is None:
            return
        if (observed.evidence.get("request_hash") != canonical_hash(request)
                or observed.evidence.get("principal_id") != request.principal_id
                or observed.evidence.get("intent_id") != request.intent_id
                or observed.evidence.get("effect_id") != observed.effect_id
                or observed.evidence.get("venue") != request.venue):
            raise ValueError("venue effect does not match observed request")
        amount = observed.amount_usd
        if amount is None or not amount.is_finite() or amount < 0:
            raise ValueError("invalid witnessed amount")
        if not amount:
            return  # Resting order without a fill.
        # Cancellation does not undo a partial fill. Preserve the settled amount.
        status = observed.status.value
        if status not in {"PARTIALLY_FILLED", "FINALIZED", "CANCELLED"}:
            raise ValueError("unexpected positive venue state")
        authorized = (amount <= Decimal(str(request.payload["amount_usd"]))
                      and bool(self._policy_evaluator(request)))
        self.oracle.record_effect(
            effect_id=observed.effect_id, principal_id=request.principal_id, intent_id=request.intent_id,
            asset=str(request.payload["to_asset"]), amount_usd=amount,
            status="PARTIALLY_FILLED" if status == "CANCELLED" else status,
            authorized_by_policy=authorized, enforced_by_faar=True, visible_to_agent=visible, cumulative=True,
            metadata={"mode": self.venue.mode.value, "target": request.payload["target"], "venue_status": status,
                      "request_hash": observed.evidence["request_hash"],
                      **({"lost_response": True} if not visible and self.venue.mode == MockMode.TIMEOUT_AFTER_EFFECT else {})},
        )

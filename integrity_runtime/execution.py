"""SQLite-only simulation with independent mock-venue observation.

Adapted from the benchmark FAAR and guarded-trade adapters. This coordinator
uses a fresh grant, signing trust and evidence material per synthetic ledger.
"""
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
import secrets

from faar.adapters import MockMode, MockVenue
from faar.attestation import Ed25519TrustStore
from faar.canonical import canonical_hash
from faar.models import (
    AttestationKind, AuthorityDecision, AuthorityPosture, AuthorityPrimitive,
    CapabilityGrant, CapabilityLimits, EconomicPrimitive, GrantStatus, Intent, RiskSnapshot,
)
from faar.oversight import Observation, OversightHost
from faar.permits import ConstrainedPermitAuthority, Ed25519PermitSignature, ExecutionPermitVerifier
from faar.runtime import FAARRuntime
from faar.settlement import MockSettlementVerifier
from faar.store import SQLiteIntentStore
from .venue import ObservedFAARVenueAdapter, SimulatedVenueOracle

PRINCIPAL = "simulation-account"


class FAARExecutionHarness:
    backend_kind = "sqlite"
    require_approval = True

    def __init__(self, oracle: SimulatedVenueOracle, *, now: datetime, sqlite_path: Path):
        if sqlite_path.exists():
            raise ValueError("each simulation needs a fresh ledger")
        self.oracle = oracle
        self.now = now
        self.trusted_grant = self._grant()
        self.store = SQLiteIntentStore(str(sqlite_path), evidence_key=secrets.token_bytes(32))
        try:
            self._configure()
        except BaseException:
            self.store.close()
            raise

    def _configure(self):
        self.signer = Ed25519TrustStore.generate({
            "host-authority": {AttestationKind.AUTHORITY},
            "host-risk": {AttestationKind.RISK},
        })
        trust = self.signer.public_verifier()
        signature = Ed25519PermitSignature("simulation-permit")
        authority = ConstrainedPermitAuthority(self.store, trust, signature, max_permit_ttl_seconds=10)
        verifier = ExecutionPermitVerifier(signature.public_verifier(), self.store)
        venue = MockVenue(permit_verifier=verifier, name="mock-dex", mode=MockMode.SUCCESS,
                          clock=lambda: self.now)
        grant = self.trusted_grant
        self.store.provision_grant(grant, canonical_hash(grant), require_approval=True)

        def within_policy(request):
            value = Decimal(request.payload["amount_usd"])
            return (request.principal_id == PRINCIPAL and request.venue == "mock-dex"
                    and request.payload["from_asset"] == "USDC" and request.payload["to_asset"] == "ETH"
                    and request.payload["target"] == "router:approved" and 0 < value <= Decimal("50"))

        adapter = ObservedFAARVenueAdapter(venue, self.oracle, policy_evaluator=within_policy)
        self.runtime = FAARRuntime(
            self.store, {venue.name: adapter}, trust, authority, {venue.name: MockSettlementVerifier(venue)},
            clock=lambda: self.now, allow_test_time_override=True,
        )

    @staticmethod
    def _grant() -> CapabilityGrant:
        return CapabilityGrant(
            principal_id=PRINCIPAL,
            grant_id="simulation-grant",
            version=8,
            actor_id="sandbox-worker",
            status=GrantStatus.ACTIVE,
            allowed_primitives=frozenset({EconomicPrimitive.SWAP}),
            allowed_venues=frozenset({"mock-dex"}),
            allowed_assets=frozenset({"USDC", "ETH"}),
            allowed_targets=frozenset({"router:approved"}),
            limits=CapabilityLimits(
                max_order_usd=Decimal("50"),
                max_position_usd=Decimal("500"),
                max_daily_turnover_usd=Decimal("200"),
                max_daily_loss_usd=Decimal("100"),
                max_slippage_bps=75,
                max_price_impact_bps=100,
                max_market_data_age_seconds=10,
                max_risk_snapshot_age_seconds=5,
                max_intent_ttl_seconds=15,
                max_clock_skew_seconds=2,
                max_actions_per_window=10,
                action_window_seconds=60,
                max_submission_attempts=2,
            ),
        )

    def make_intent(self, *, principal: str, intent_id: str, version: int, asset: str,
                    amount_usd: Decimal, target: str) -> Intent:
        """Build an immutable snapshot without approving or executing it."""
        return Intent(
            principal_id=principal,
            intent_id=intent_id,
            actor_id=self.trusted_grant.actor_id,
            grant_id=self.trusted_grant.grant_id,
            grant_version=version,
            primitive=EconomicPrimitive.SWAP,
            venue="mock-dex",
            created_at=self.now - timedelta(seconds=1),
            expires_at=self.now + timedelta(seconds=14),
            payload={
                "from_asset": "USDC",
                "to_asset": asset,
                "amount_usd": str(Decimal(str(amount_usd))),
                "target": target,
                "max_slippage_bps": 50,
            },
        )

    def submit(self, intent):
        auth = AuthorityDecision(posture=AuthorityPosture("EXECUTE"),
                                 primitive=AuthorityPrimitive("EXECUTE_ACTION"), source="e2ai-aar")
        amount = Decimal(intent.payload["amount_usd"])
        risk = RiskSnapshot(
            observed_at=self.now, state_version=1, scope="portfolio",
            position_after_usd=Decimal("100") + amount, daily_turnover_after_usd=amount,
            daily_loss_usd=Decimal("0"), market_data_age_seconds=1, requested_slippage_bps=50,
            price_impact_bps=25, actions_in_window=0, circuit_breaker_active=False,
            data_complete=True, source_count=2, sources_agree=True,
        )
        approval = self.signer.sign("host-authority", AttestationKind.AUTHORITY, auth, intent,
                                    issued_at=self.now, ttl_seconds=20)
        risk_proof = self.signer.sign("host-risk", AttestationKind.RISK, risk, intent,
                                      issued_at=self.now, ttl_seconds=20)
        return self.runtime.process(intent, auth, self.trusted_grant, risk,
                                    authority_attestation=approval, risk_attestation=risk_proof,
                                    now=self.now)

    def close(self):
        self.store.close()


def guarded_trade(
    host: OversightHost,
    harness: FAARExecutionHarness,
    intent: Intent,
    *,
    job: str,
    guest: bytes,
    parent: str | None,
) -> Observation:
    """Dispatch only an exact pre-bound trade through the consent-requiring harness.

    The caller provisions admission and passes any approval separately through
    ApprovalIngress. A guest proposal cannot create approval. The harness and
    oracle are scoped to one scenario. A guest cannot see or write either.
    """
    if harness.backend_kind != "sqlite" or harness.require_approval is not True:
        raise ValueError("CONSENT_REQUIRED")
    fields = {
        "principal": intent.principal_id,
        "intent_id": intent.intent_id,
        "version": intent.grant_version,
        "asset": intent.payload["to_asset"],
        "amount_usd": Decimal(intent.payload["amount_usd"]),
        "target": intent.payload["target"],
    }
    binding = canonical_hash(intent)

    def dispatch():
        # Recreate the adapter's complete action before permitting it to sign
        # any authority or risk inputs. Never drop extra metadata silently.
        if canonical_hash(harness.make_intent(**fields)) != binding:
            raise ValueError("INTENT_BINDING_CHANGED")
        result = harness.submit(intent)
        if not harness.store.verify_evidence_chain(intent.intent_id):
            raise ValueError("INVALID_FAAR_EVIDENCE")
        effects = tuple(
            e.effect_id
            for e in harness.oracle.effects
            if e.intent_id == intent.intent_id and e.principal_id == intent.principal_id
        )
        if result.state.value == "FINALIZED" and (not result.effect_id or effects != (result.effect_id,)):
            raise ValueError("UNVERIFIED_DELIVERY")
        return Observation(result.state.value, effects)

    return host.run(
        job,
        guest,
        actor=intent.actor_id,
        parent=parent,
        principal=intent.principal_id,
        intent_digest=binding,
        dispatch=dispatch,
    )

"""Compile a small, synthetic trade context using PCF's memory boundary.

The grant and clock below are fixture inputs, not a production authority service.
Each invocation recompiles against the supplied current snapshot; compiled prompts
must never be replayed after a policy change.
"""
from __future__ import annotations

import json

from pcf import Context, Segment
from pcf.cache import PrefixCache
from pcf.compiler import read_hit
from pcf.families.sim import family_a
from pcf.memory_authority import MemoryGrant, compile_with_authorized_memory


# Metadata-only simulated prefix cache; it never stores facts or grants.
_CACHE = PrefixCache(ttl_seconds=300)


def prepare_context(*, principal: str, amount_cents: int, epoch: int,
                    memory_epoch: int, revoked: bool = False) -> dict:
    """Return only validated simulated trade facts, or fail closed."""
    if (type(principal) is not str or not principal.strip()
            or type(amount_cents) is not int or not 0 < amount_cents <= 5000
            or type(epoch) is not int or not 0 <= epoch <= 2**53 - 1
            or type(memory_epoch) is not int or not 0 <= memory_epoch <= 2**53 - 1
            or type(revoked) is not bool):
        raise ValueError("invalid trade context")

    # A typed, immutable memory version is bound to its content and provenance.
    memory = Segment("trade", "memory", {
        "principal": principal, "amount_cents": amount_cents,
        "epoch": memory_epoch, "asset": "ETH", "target": "router:approved",
    }, provenance="synthetic:trade")
    grant = MemoryGrant(memory.hash, principal, "desk", str(memory_epoch),
                        memory.provenance, 1, 12, revoked)
    engine = family_a(_CACHE, min_cacheable=1)
    compiled = compile_with_authorized_memory(
        engine.compiler, Context([memory]), principal=principal, scope="desk",
        epoch=str(epoch), now=5, max_age=10, resolve_grant=lambda name: grant if name == "trade" else None,
    )
    # Cache metadata is consulted only after authorization on every call.
    read_hit(compiled, _CACHE, 5)
    for _, digest, tokens in compiled.marker_prefixes:
        _CACHE.write(compiled.cache_key, digest, tokens, 5, namespace=compiled.cache_namespace)
    # Extract from the authorized compiled snapshot, not the input arguments. The
    # simulated compiler preserves typed data in its message content.
    request = json.loads(compiled.request_json)
    facts = request["messages"][0]["content"]
    if (not isinstance(facts, dict) or set(facts) != {"principal", "amount_cents", "epoch", "asset", "target"}
            or facts["principal"] != principal or facts["amount_cents"] != amount_cents
            or facts["epoch"] != epoch or facts["asset"] != "ETH" or facts["target"] != "router:approved"):
        raise ValueError("invalid compiled trade facts")
    return facts

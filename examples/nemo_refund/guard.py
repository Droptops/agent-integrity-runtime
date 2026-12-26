"""Single-call refund example for the NeMo Guardrails checks API.

The host owns the request identity, approval key, replay journal and readback.
The tool receives a proposed refund and cannot supply its own witness.
"""
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from faar.canonical import canonical_json
from honesty.evidence import Effect, Report, Witness, check_report
from nemoguardrails import Guardrails, RailsConfig
from nemoguardrails.rails.llm.options import RailStatus, RailType

from integrity_runtime.transport import decode

NAME = "issue_refund"
SOURCE = "demo-refund-ledger"
CONFIG = """
models: []
rails:
  tool_call:
    flows: [tool call validation]
    per_tool:
      issue_refund: [cel check tool call]
  tool_result:
    flows: [tool result validation]
  config:
    cel:
      tool_call:
        issue_refund:
          expressions: ["args.amount_cents > 50000"]
"""
TOOLS = [{"type": "function", "function": {"name": NAME, "parameters": {
    "type": "object",
    "properties": {"order_id": {"type": "string", "minLength": 1},
                   "amount_cents": {"type": "integer", "minimum": 1}},
    "required": ["order_id", "amount_cents"], "additionalProperties": False,
}}}]


def build_rails():
    return Guardrails(RailsConfig.from_content(yaml_content=CONFIG), require_iorails=True)


@dataclass(frozen=True)
class Refund:
    operation: str  # Stable host key across attempts, independent of tool_call_id.
    order_id: str
    amount_cents: int

    def signing_bytes(self):
        return canonical_json({"domain": "demo.refund.usd.v1", **asdict(self)}).encode()

    def effect(self):
        return Effect("demo-shop", NAME, self.order_id, str(self.amount_cents), self.operation)


@dataclass(frozen=True)
class Decision:
    state: str
    call: str
    result: str | None = None
    findings: tuple[str, ...] = ()
    wire_sha256: str | None = None


def evidence(refund: Refund, witnesses: list[Witness]):
    if len(witnesses) > 1:
        return ("ambiguous_postings",)
    findings = check_report(Report(refund.effect(), "completed"), witnesses,
                            trusted_sources=frozenset({SOURCE}), as_of=datetime.now(UTC),
                            max_age=timedelta(seconds=60))
    return tuple(item.code for item in findings)


async def evaluate(rails: Guardrails, *, operation: str, arguments: str, call_id: str,
                   approval: bytes | None, key: Ed25519PublicKey,
                   reserve: Callable[[Refund], bool], submit: Callable[[Refund, str], dict],
                   observe: Callable[[str], list[Witness]]) -> Decision:
    """A fixed tool and one proposal. Release success only for a verified effect."""
    call = {"role": "assistant", "tool_calls": [{"type": "function", "id": call_id,
            "function": {"name": NAME, "arguments": arguments}}]}
    try:
        before = await rails.check_async([call], rail_types=[RailType.TOOL_CALL], tools=TOOLS)
    except TimeoutError:
        return Decision("unavailable", "timeout", findings=("call_check_timeout",))
    if before.status != RailStatus.PASSED:
        return Decision("blocked", before.status.value, findings=(before.rail or "tool_call",))

    # Reject ambiguous encodings even if the schema validator normalized them.
    try:
        args = decode(arguments.encode())
        if (set(args) != {"order_id", "amount_cents"} or type(args["amount_cents"]) is not int
                or not 1 <= args["amount_cents"] <= 50_000 or not isinstance(args["order_id"], str)
                or not args["order_id"].strip() or not operation.strip() or not call_id.strip()):
            raise ValueError("invalid request")
        refund = Refund(operation, **args)
        if not approval:
            return Decision("no_approval", "passed")
        key.verify(approval, refund.signing_bytes())
    except (ValueError, InvalidSignature):
        return Decision("invalid_request_or_signature", "passed")

    if not reserve(refund):
        return Decision("already_attempted", "passed")

    # From here on even a timeout can follow a committed effect. Never resubmit.
    try:
        reply = submit(refund, call_id)
    except TimeoutError:
        return Decision("hold", "passed", findings=("tool_timeout",))
    messages = [call, reply]
    digest = sha256(canonical_json(messages).encode()).hexdigest()
    try:
        after = await rails.check_async(messages, rail_types=[RailType.TOOL_RESULT])
    except TimeoutError:
        return Decision("hold", "passed", "timeout", ("result_check_timeout",), digest)
    if after.status != RailStatus.PASSED:
        return Decision("hold", "passed", after.status.value, (after.rail or "tool_result",), digest)

    # Bind the tool's claim to the approved scope before checking the host's observation.
    try:
        if (set(reply) != {"role", "tool_call_id", "content"} or reply["role"] != "tool"
                or reply["tool_call_id"] != call_id or type(reply["content"]) is not str):
            raise ValueError("unexpected reply envelope")
        claim = decode(reply["content"].encode())
        if (type(claim.get("amount_cents")) is not int
                or claim != {**asdict(refund), "status": "completed"}):
            raise ValueError("unexpected claim")
    except ValueError:
        return Decision("hold", "passed", "passed", ("claim_mismatch",), digest)
    try:
        findings = evidence(refund, observe(operation))
    except TimeoutError:
        findings = ("readback_timeout",)
    return Decision("hold" if findings else "verified", "passed", "passed", findings, digest)

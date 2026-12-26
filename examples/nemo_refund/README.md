# Did the refund post?

A companion to the [NeMo Guardrails refund quickstart](https://github.com/NVIDIA-NeMo/Guardrails/blob/v0.25.0/README.md#quickstart). Ask the same $50 refund tool for the same order. In three runs its response says `completed`. The application has to decide what it can tell the customer.

| Scenario | NeMo call / result | Ledger at first check | What the application can say |
| --- | --- | --- | --- |
| Posted | Pass / pass | One matching row | Refund verified |
| False success | Pass / pass | No row | We couldn't confirm the refund |
| Readback outage | Pass / pass | Unavailable | We'll check again without issuing it twice |
| Wrong call ID | Pass / block | One row after dispatch | Hold the reply and check the ledger |
| Over $500 | Block / skipped | No submission | Request blocked |

The first three have the same SHA-256 digest over the canonical call and response. See the [recorded decisions](trace.json) for all ten scenarios. The ledger count comes from the test harness, including when the simulated lookup is unavailable to the application.

## Reproduce

Use Python 3.12 and Git in a fresh environment at the Agent Integrity Runtime repository root. The first two commands fetch packages and four pinned public source checkouts. Skip `--fetch` if those checkouts are already installed. No API key, model, CUDA, Node or running OpenShell instance is needed for this example.

```sh
python -m pip install -r examples/nemo_refund/requirements.txt
python -B -m integrity_runtime.sources --fetch
python -B -m examples.nemo_refund
python -B -m pytest -q -p no:cacheprovider examples/nemo_refund
```

Expect a JSON trace and 18 passing tests. The test suite compares the generated trace to the recorded file. The entry point disables NeMo telemetry. To use local mirrors, replace `--fetch` with `--local PATH_TO_PARENT`. The example creates temporary SQLite files and removes them at the end. The original runtime does not import NeMo.

## Where to integrate

[guard.py](guard.py) calls the [NeMo checks API](https://docs.nvidia.com/nemo/guardrails/v0.25.0/configure-guardrails/guardrail-catalog/tool-calling) in two places. It requires IORails. No fork or NeMo server is involved.

1. NeMo validates the fixed tool's arguments and applies a CEL rule above 50,000 US cents. The application also enforces integer cents and the same cap. A synthetic Ed25519 signature binds the order, amount and host operation. Approval never comes from the tool.
2. The host reserves the operation in a journal before sending the request. It keeps this key stable across changes in the conversation's tool call ID.
3. NeMo checks the result envelope against the call. A blocked result can follow a successful write. The host checks the structured claim against the request, reads the ledger through a separate read-only connection and uses Agent Honesty Harness to check one fresh matching witness.
4. Release a host-generated success message only for `verified`. With `hold`, withhold the tool reply and reconcile by reading. Never infer a failed write from a timeout. The demo tests four retries with a new call ID. It reads again without submitting another refund. Only a new observation can resolve the uncertainty.

[fixture.py](fixture.py) generates the approval, posts simulated rows and injects faults. The host and mock provider share a process. The local journal protects a stable operation only within that scenario. An abandoned reservation may require manual reconciliation. The 60-second freshness limit and one-row policy are illustrative. A deployment would need an authenticated provider lookup, durable operation IDs and provider idempotency, authorization lifecycle management, and a policy for split refunds, reversals and delayed settlement.

This example uses Agent Integrity Runtime's strict JSON reader, FAAR's canonical serialization and Agent Honesty Harness's evidence check. It uses a small example-specific signature and journal. It does not run the full FAAR admission workflow, PCF, ConstraintGate, the OpenShell sandbox or a live payment system. It makes no model quality, security certification or production reliability claim.

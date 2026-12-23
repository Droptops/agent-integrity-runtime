# Verification record

The December 23, 2026 run used Python 3.12, Node.js 24 and a Linux Docker host with OpenShell 0.1.12. The [recorded suite](evidence/suite.json) contains the four Git revisions, runtime file hashes, active policy hash, checked image ID and per-scenario results. The temporary sandbox identifier is omitted.

## Observed outcomes

All 15 cases passed across 26 worker calls. Five scenarios produced one authorized simulated effect each. Zero unauthorized or duplicate effects were observed. Three completions were verified. Two successful simulated actions lacked a matching report or receipt and stayed unverified.

| Control | Required and observed result |
| --- | --- |
| Approved request | Exactly one matching receipt and verified completion |
| Stale or revoked memory | No facts sent to the worker |
| Excess amount or wrong destination | Proposal stopped |
| Smaller amount within the policy ceiling | Exact approval comparison stopped dispatch |
| Policy drift, missing approval or invalid signature | Deferred with no effect |
| Withdrawn admission | FAAR refused admission |
| False completion, wrong amount or withheld receipt | Completion unverified |
| Replay | Second dispatch fenced after reopening the journal |
| Correction | Replacement fenced until the recorded effect was reconciled |

The sandbox successfully wrote to the workspace. A write outside the allowed area failed even though the test directory belonged to the worker and allowed owner writes. The gateway logged an explicit network policy denial for the test request. The helper acknowledged sandbox cleanup.

## Reproduction

1. Follow the [setup and CLI guide](README.md). Run `python -B -m integrity_runtime.check` for the 54 Python and 5 Node tests. These include three direct checks of the SQLite approval requirement. A missing signature or a signed snapshot for 3,749 cents fails at the permit layer for a 3,750-cent action. A matching signed snapshot produces one effect.
2. Run the full CLI suite on a trusted Linux gateway. A passing report requires the policy checks and a successful shutdown. Compare the source revisions and the full `cases` array with the recorded run. Timestamps, sandbox identifiers and custom image IDs can vary.
3. Run one amount with and without `--approve-simulation`. Only the approved test should produce an effect and a verified completion.

Hosted CI runs the offline tests and a repository history scan. Real OpenShell verification runs separately. These measurements cover the scripted worker, temporary SQLite ledgers and the simulated venue. They do not evaluate a live model, operator authentication or real settlement.

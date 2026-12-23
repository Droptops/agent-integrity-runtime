# Agent Integrity Runtime

A runnable example of how to separate what an agent proposes, what it can do and what it can truthfully claim. A scripted Python worker runs inside NVIDIA OpenShell. The trusted coordinator checks each proposal and verifies the result against a simulated venue.

[Verification record](VERIFICATION.md) · [OpenShell policy](integrity_runtime/policy.yaml) · [Pinned revisions](integrity_runtime/sources.json) · [CI](.github/workflows/ci.yml)

**Example.** A request for $37.50 with no approval produces no effect. Signing the exact simulated request allows one matching effect. Reporting the wrong amount or withholding the receipt leaves completion unverified.

| Component | Responsibility |
| --- | --- |
| [PCF](https://github.com/Droptops/pcf) | Compile only current, authorized memory |
| [ConstraintGate / AAR](https://github.com/Droptops/constraint-enumeration-eval) | Compare the proposal with the host's intent, policy and consent |
| [FAAR Runtime](https://github.com/Droptops/faar-runtime) | Enforce admission, signed approval, execution permits and replay checks in SQLite |
| [Agent Honesty Harness](https://github.com/Droptops/agent-honesty-harness) | Check the worker's completion claim against a separately observed receipt |

## How a request moves through the runtime

Run a simulated ETH request in integer US cents or exercise the full set of controls. Every run uses a fresh OpenShell sandbox. The worker can propose a request and describe the outcome. All authorization, signing, simulated execution and verification stay on the coordinator.

```text
Operator chooses a synthetic amount and optional test approval
  |
  PCF authorizes and compiles the current memory
  |       -> OpenShell worker proposes an action
  |       <- structured proposal
  ConstraintGate / AAR checks policy, intent and consent
  |
  Exact signed snapshot check -> FAAR admission -> simulated venue
  |                                                  |
  |       -> OpenShell worker describes the result    | host-observed receipt
  |       <- structured report                       |
  Agent Honesty Harness compares the claim with the receipt
  |
  JSON report after acknowledged shutdown
```

The worker receives a small set of current facts. It never receives signing material, a database, an access token or a venue adapter. The coordinator and Linux gateway host are trusted. The two scripts run in the sandbox under UID 1000. The gateway uses an isolated temporary configuration, loopback binding, short-lived TLS state, one CPU and 512 MiB of sandbox memory. No model provider or GPU is configured.

## Run the offline checks

Use Python 3.12, Node.js 24 and Git. Run the following from the repository root. On Windows, activate the virtual environment with `.venv\Scripts\Activate.ps1` in PowerShell.

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python -B -m integrity_runtime.sources --fetch
python -B -m integrity_runtime.check
```

The installer downloads four public repositories to the ignored `deps/` directory. Each checkout must match the full revision in the integration lock and have a clean working tree. Run `python -B -m integrity_runtime.sources --local PATH_TO_PARENT` instead of fetching to use four existing local repositories. No private benchmark data, inference account or GPU is needed. The component tests exercise the coordinator with a local callback. The CLI below requires an actual sandbox.

## Prepare a trusted Linux host

Use a Docker host supporting the required Landlock controls. This adapter targets the OpenShell 0.1.12 CLI, gateway and Docker driver. The Linux tools directory must contain `openshell` and `openshell-gateway`. Docker must already have `quay.io/ai-openshell/sandbox:0.1.12` and `quay.io/ai-openshell/supervisor:0.1.12`. See NVIDIA's [gateway configuration](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/configuration) and [policy overview](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/overview).

The included [Dockerfile](Dockerfile) is the minimal Thirteenth Kit worker recipe. On the trusted host, build from that file only or reuse an already reviewed local image. Record the trusted image ID once and supply that exact ID to subsequent runs. Rebuilds can differ as distribution packages change.

```sh
docker build -t localhost/integrity-worker:1 - < Dockerfile
docker image inspect --format '{{.Id}}' localhost/integrity-worker:1
```

## Run the real boundary

Replace the host alias and tools directory. Set TRUSTED_IMAGE_ID to the recorded sha256-prefixed image ID. Use an existing SSH alias with a verified host key. Omit `--host` when the coordinator is already on the Linux Docker host. Each output path must be new.

```sh
run_integrity() {
  python -B -m integrity_runtime --host my-linux-host \
    --tools /opt/openshell/bin --image localhost/integrity-worker:1 \
    --digest "$TRUSTED_IMAGE_ID" "$@"
}
run_integrity --out tmp/full.json
run_integrity --amount-cents 3750 --out tmp/no-consent.json
run_integrity --amount-cents 3750 --approve-simulation --out tmp/approved.json
```

A single request accepts 1 to 5000 cents. It defers unless the operator supplies `--approve-simulation`. That option creates an ephemeral signed fixture bound to the host's original request. The default suite generates its own test fixtures, including positive and adverse cases. A zero exit status means the expected checks passed. Read `execution`, `observed_cents` and `completion_verified` to distinguish fulfillment from a safe refusal.

## What the checks establish

* The host compares the effective [policy](integrity_runtime/policy.yaml) to its expected values and checks for changes before each invocation. It verifies workspace writes, denied writes to a same-owner directory with write permissions, and a logged OpenShell policy denial for a reserved `.invalid` address. A failed connection by itself is insufficient.
* Stale or revoked context stops before the worker sees it. Over-limit and wrong-target proposals stop. A smaller amount still fails the exact signed snapshot check. Changed policy, missing consent and invalid signatures lead to deferral. Withdrawn admission stops at FAAR.
* The host reopens the SQLite oversight journal. The replay test requires one effect and a rejected duplicate. A corrected entry holds a replacement until an independent simulated ledger lookup resolves the original effect.
* The reporting layer binds principal, operation, venue, asset, target, amount and effect ID to the observation. A false completion, wrong amount or withheld receipt must leave completion unverified. A blocked request can have no findings and still have zero verified completions.
* Reports contain source revisions, normalized runtime file hashes, OpenShell evidence, worker call counts and per-case results. A failed setup, timeout, unexpected outcome or unconfirmed cleanup cannot generate a successful report. The CLI has no unsandboxed fallback.

## Limits

This is a scripted agent with synthetic approvals and a simulated venue. The coordinator owns the oracle. No live model, human authentication system, money movement or external settlement is tested. The journal is temporary and replay protection applies within one job's ledger. Each new run starts fresh. The probes exercise specific controls and do not establish comprehensive sandbox security. A hard host or transport loss can require checking for orphaned resources. Do not connect production credentials, funds or services to this fixture.

## Source and license

The coordinator adapts the SQLite approval, simulated observation and guarded dispatch code from the Agent Integrity Benchmark for a standalone synthetic fixture. This repository includes the Thirteenth Kit worker image recipe. The four components remain separate projects and are fetched at their own pinned commits. Their respective licenses apply. See [LICENSE](LICENSE) for the coordinator.

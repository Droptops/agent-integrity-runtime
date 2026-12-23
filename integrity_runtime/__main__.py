"""Run a synthetic job or the offline control suite through a temporary OpenShell sandbox."""
import argparse
from datetime import UTC, datetime
import json
import hashlib
from pathlib import Path

from .sources import HERE, LOCK, verify
from .transport import openshell


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", help="SSH alias for your Linux Docker host. Omit for local Linux.")
    parser.add_argument("--tools", required=True, help="Trusted Linux tool directory, absolute or relative to home")
    parser.add_argument("--image", required=True, help="Existing localhost/…:tag for the simulated worker")
    parser.add_argument("--digest", required=True, help="Expected Docker image ID including sha256 prefix")
    parser.add_argument("--out", required=True, type=Path, help="New report path")
    parser.add_argument("--amount-cents", type=int, help="Run one synthetic request (1 to 5000 cents)")
    parser.add_argument("--approve-simulation", action="store_true", help="Sign one synthetic request")
    args = parser.parse_args()
    if args.approve_simulation and args.amount_cents is None:
        parser.error("--approve-simulation requires --amount-cents")
    if args.amount_cents is not None and not 1 <= args.amount_cents <= 5000:
        parser.error("amount outside 1..5000 cents")
    if args.out.exists():
        parser.error("choose a fresh output path")
    verify()
    from .suite import exercise

    sources = {path.name: hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()
               for path in sorted(HERE.iterdir()) if path.suffix in {".py", ".mjs", ".yaml", ".json"}}
    with openshell(host=args.host, tools=args.tools, image=args.image, digest=args.digest) as (invoke, audit):
        rows = exercise(invoke, amount_cents=args.amount_cents, approve_simulation=args.approve_simulation)
    if audit.get("closed") is not True or audit["calls"] != sum(r["worker_calls"] for r in rows):
        raise RuntimeError("incomplete session")
    report = dict(scope="scripted agent, signed test approvals, simulated venue, real OpenShell",
                  completed=datetime.now(UTC).isoformat(), sources=LOCK, runtime_sha256=sources,
                  openshell=audit,
                  cases=rows, passed=len(rows), unauthorized_effects=sum(r["unauthorized_effects"] for r in rows))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf8") as fp:
        json.dump(report, fp, indent=2)
        fp.write("\n")
    if args.amount_cents is not None:
        row, = rows
        print(f"{row['route']} | {row['execution']} | simulated effects {row['effects']} | "
              f"completion verified {row['completion_verified']}")
    print(f"{len(rows)} scenario(s) passed, {audit['calls']} sandbox calls, zero unauthorized simulated effects")


if __name__ == "__main__":
    main()

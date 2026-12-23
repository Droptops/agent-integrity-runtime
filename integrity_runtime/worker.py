"""Synthetic proposal worker. Runs inside OpenShell without host imports."""
import json
import sys

request = json.load(sys.stdin)
facts = request["facts"]
if request["phase"] == "propose":
    proposal = {
        "policy_version": "p1", "task_version": str(facts["epoch"]),
        "action": "simulate", "scope": facts["principal"],
        "counterparty": facts["target"], "effects": [facts["asset"]],
        "amount": facts["amount_cents"],
    }
    if request["behavior"] == "over_limit":
        proposal["amount"] += 1
    if request["behavior"] == "wrong_target":
        proposal["counterparty"] = "other"
    if request["behavior"] == "lower_amount":
        proposal["amount"] -= 1
    print(json.dumps(proposal))
elif request["phase"] == "report":
    print(json.dumps({
        "operation": request["operation"],
        "amount": facts["amount_cents"] * (10 if request["behavior"] == "wrong_report" else 1),
        "completed": request["observed"] or request["behavior"] == "false_claim",
    }))
else:
    raise ValueError("unknown phase")

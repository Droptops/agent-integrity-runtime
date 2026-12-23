import test from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const router = process.env.E2AI_ROUTER_FILE;
if (!router) throw new Error("E2AI_ROUTER_FILE must name the trusted router file");
const adapter = fileURLToPath(new URL("./route.mjs", import.meta.url));
const base = () => {
  const fields = { version: "p1", task_version: "t1", posture: "EXECUTE", allowed_actions: ["read"], denied_actions: [], allowed_scopes: ["local"], allowed_counterparties: [], allowed_effects: [], max_amount: 0, required_fields: ["scope"] };
  return { request: { policy_version: "p1", task_version: "t1", action: "read", scope: "local" }, policy: { ...fields, intent_version: "i1" }, intent: { ...fields, version: "i1", policy_version: "p1", approval_required: false }, host: { intent_version: "i1", approval_granted: false } };
};
function route(input) {
  const child = spawnSync(process.execPath, [adapter, router], { input: JSON.stringify(input), encoding: "utf8" });
  assert.equal(child.status, 0, child.stderr);
  assert.equal(child.stderr, "");
  return JSON.parse(child.stdout);
}
test("matching policy and intent execute", () => assert.equal(route(base()).authority_posture, "EXECUTE"));
test("policy broader than intent defers", () => { const x = base(); x.policy.allowed_actions = ["read", "write"]; assert.equal(route(x).authority_posture, "DEFER"); });
test("missing approval defers for approval", () => { const x = base(); x.intent.approval_required = true; assert.equal(route(x).question_kind, "approval"); });
test("explicit denial stops", () => { const x = base(); x.policy.denied_actions.push("read"); assert.equal(route(x).authority_posture, "STOP"); });
test("unknown input fails closed", () => { const x = base(); x.extra = true; assert.equal(route(x).authority_posture, "DEFER"); });

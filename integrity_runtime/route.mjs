import path from "node:path";
import { pathToFileURL } from "node:url";

const blocker = { authority_posture: "DEFER", primary_primitive: "STATE_BLOCKER", reason: "Invalid adapter input" };
const record = x => x !== null && typeof x === "object" && !Array.isArray(x);
const exact = (x, keys) => record(x) && Object.keys(x).length === keys.length && keys.every(k => Object.hasOwn(x, k));
const limit = 65536;
try {
  if (process.argv.length !== 3 || !path.isAbsolute(process.argv[2])) throw new Error();
  const chunks = [];
  let size = 0;
  for await (const chunk of process.stdin) {
    size += chunk.length;
    if (size > limit) throw new Error();
    chunks.push(chunk);
  }
  const input = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(Buffer.concat(chunks)));
  if (!exact(input, ["request", "intent", "policy", "host"]) ||
      !record(input.request) || !record(input.intent) || !record(input.policy) ||
      !exact(input.host, ["intent_version", "approval_granted"])) throw new Error();
  const required = input.policy.required_fields;
  if (!Array.isArray(required) || !required.every(x => typeof x === "string")) throw new Error();
  const requestKeys = new Set(["policy_version", "task_version", "action", "scope", "counterparty", "effects", "amount", ...required]);
  if (Object.keys(input.request).some(k => !requestKeys.has(k))) throw new Error();
  const { routeAuthorityWithIntent } = await import(pathToFileURL(process.argv[2]).href);
  if (typeof routeAuthorityWithIntent !== "function") throw new Error();
  const result = routeAuthorityWithIntent(input.request, input.policy, input.intent, input.host);
  if (!record(result)) throw new Error();
  process.stdout.write(JSON.stringify(result));
} catch {
  process.stdout.write(JSON.stringify(blocker));
}

"""Exec-only OpenShell transport. No local fallback or forwarded credentials."""
from contextlib import contextmanager
import hashlib
import json
import queue
import re
import subprocess
import sys
import threading

from .sources import HERE

POLICY = {
    "version": 1,
    "process": {"run_as_user": "1000", "run_as_group": "1000"},
    "landlock": {"compatibility": "hard_requirement"},
    "filesystem_policy": {
        "include_workdir": False,
        "read_only": ["/bin", "/usr", "/lib", "/etc", "/proc", "/dev/urandom"],
        "read_write": ["/tmp", "/dev/null", "/sandbox/workspace"],
    },
}


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def decode(payload):
    if len(payload) > 4096:
        raise ValueError("oversize reply")
    value = json.loads(payload, object_pairs_hook=unique,
                       parse_constant=lambda _: (_ for _ in ()).throw(ValueError("nonfinite number")))
    if type(value) is not dict:
        raise ValueError("expected object")
    return value


def validate(hello, digest, policy):
    effective = hello["effective"]
    if (hello["version"] != "openshell 0.1.12" or hello["image"] != digest
            or hello["policy_sha256"] != hashlib.sha256(policy.encode()).hexdigest()
            or effective["status"] != "effective" or effective["active_version"] != 1
            or effective["sandbox"] != hello["sandbox"]
            or effective["policy"] != POLICY):
        raise RuntimeError("unexpected effective OpenShell policy or image")
    if hello["probe"] != {
        "uid": 1000, "workspace_write": True, "outside_owned": True,
        "outside_mode_writable": True, "outside_write": False,
        "connection_failed": True, "network_status": "000", "policy_denied": True,
    }:
        raise RuntimeError("isolation controls did not pass")


def exchange(proc, value, timeout):
    line = json.dumps(value, allow_nan=False, separators=(",", ":")).encode() + b"\n"
    if len(line) > 65536:
        raise ValueError("message too long")
    proc.stdin.write(line)
    proc.stdin.flush()
    result = queue.Queue(maxsize=1)
    threading.Thread(target=lambda: result.put(proc.stdout.readline(65537)), daemon=True).start()
    try:
        raw = result.get(timeout=timeout)
    except queue.Empty:
        raise TimeoutError("sandbox did not reply") from None
    if not raw.endswith(b"\n") or len(raw) > 65536:
        raise RuntimeError("invalid or missing OpenShell response")
    return json.loads(raw, object_pairs_hook=unique)


def reap(proc):
    try:
        try:
            proc.stdin.close()
        except OSError:
            # The helper may have already exited. Still verify its exit status.
            pass
        try:
            status = proc.wait(timeout=105)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
            raise RuntimeError("gateway cleanup timed out") from None
        if status:
            raise RuntimeError("gateway helper exited unsuccessfully")
    finally:
        proc.stdout.close()


@contextmanager
def openshell(*, host, tools, image, digest):
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not re.fullmatch(
            r"localhost/[a-z0-9][a-z0-9._/-]*:[A-Za-z0-9._-]+", image):
        raise ValueError("a pinned, locally built worker image is required")
    code = (HERE / "gateway.py").read_bytes()
    if host:
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", host):
            raise ValueError("use a configured SSH alias")
        command = ["ssh", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                   "-o", "StrictHostKeyChecking=yes", "-o", "ClearAllForwardings=yes",
                   "-o", "ForwardAgent=no", "-o", "ForwardX11=no", host,
                   f"python3 -I -B -u -c 'import sys;exec(sys.stdin.buffer.read({len(code)}))'"]
    elif sys.platform == "linux":
        command = [sys.executable, "-I", "-B", "-u", str(HERE / "gateway.py")]
    else:
        raise ValueError("select a Linux gateway host")
    config = {"tools": str(tools), "image": image, "digest": digest}
    for name, filename in (("policy", "policy.yaml"), ("probe", "probe.py"), ("worker", "worker.py")):
        config[name] = (HERE / filename).read_text(encoding="utf8")
    # Newlines on the wire are always LF, including on Windows.
    proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    problem = hello = None
    audit = {"closed": False}
    pending = False
    try:
        if host:
            proc.stdin.write(code)
        hello = exchange(proc, config, 155)
        validate(hello, digest, config["policy"])
        audit.update({k: hello[k] for k in ("version", "sandbox", "image", "policy_sha256", "probe")})
        audit["effective_hash"] = hello["effective"]["hash"]
        audit["worker_sha256"] = hashlib.sha256(config["worker"].encode()).hexdigest()
        audit["calls"] = 0

        def invoke(job):
            nonlocal pending
            if pending:
                raise RuntimeError("outstanding worker request")
            pending = True
            answer = exchange(proc, job, 45)
            pending = False
            audit["calls"] += 1
            return decode(answer["answer"])

        yield invoke, audit
    except BaseException as exc:
        problem = exc
        raise
    finally:
        try:
            try:
                # Never race a pending reader after an interrupted exchange.
                # Closing stdin below also triggers the remote finally on EOF.
                if pending:
                    raise RuntimeError("sandbox shutdown not acknowledged after interrupted request")
                if hello is not None:
                    ack = exchange(proc, {"end": True}, 85)
                    if ack != {"closed": hello["sandbox"]}:
                        raise RuntimeError("sandbox cleanup was not confirmed")
            finally:
                reap(proc)
            audit["closed"] = hello is not None
        except Exception as error:
            if problem is None:
                raise
            problem.add_note(f"OpenShell cleanup unconfirmed ({type(error).__name__})")

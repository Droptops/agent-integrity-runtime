"""Trusted Linux helper for an isolated, short-lived OpenShell gateway.

The host sends the checked-in policy and worker before any proposal data.
Only fixed probe and worker scripts are sent to the sandbox. No host repository,
model providers or existing gateway state are mounted or copied.
"""
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time


def send(value):
    print(json.dumps(value, separators=(",", ":")), flush=True)


def receive():
    line = sys.stdin.buffer.readline(65537)
    if not line:
        return None
    if len(line) > 65536 or not line.endswith(b"\n"):
        raise ValueError("invalid message")
    return json.loads(line)


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def serve(tmp, config):
    tools = (Path.home() / config["tools"]).resolve(strict=True)
    env = {"HOME": str(tmp), "PATH": f"{tools}:/usr/local/bin:/usr/bin:/bin",
           "LANG": "C.UTF-8", "OPENSHELL_LOCAL_TLS_DIR": str(tmp / "tls")}
    for kind in ("config", "data", "state", "cache"):
        env["XDG_" + kind.upper() + "_HOME"] = str(tmp / kind)
    for kind, image in (("SANDBOX_RUNTIME", "sandbox"), ("SUPERVISOR", "supervisor")):
        env["OPENSHELL_" + kind + "_IMAGE"] = f"quay.io/ai-openshell/{image}:0.1.12"
    name = "e2ai-" + secrets.token_hex(6)
    policy = tmp / "agent.yaml"
    policy.write_text(config["policy"], encoding="utf8")

    startup = time.monotonic() + 145

    def run(*args, stdin=b"", timeout=8):
        if startup is not None:
            timeout = min(timeout, startup - time.monotonic())
            if timeout <= 0:
                raise TimeoutError("gateway initialization timed out")
        try:
            proc = subprocess.run(args, env=env, cwd=tmp, capture_output=True,
                                  input=stdin, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise TimeoutError("gateway command timed out") from None
        if proc.returncode:
            # Never include raw gateway diagnostics, payloads or TLS materials.
            raise RuntimeError("command failed: " + " ".join(args[:3]) + f" ({proc.returncode})")
        return proc

    def cli(*args, **kwargs):
        return run("openshell", *args, **kwargs)

    def execute(code, payload=b""):
        r = cli("sandbox", "exec", "--no-tty", "--no-login-shell", "--timeout", "12",
                name, "--", "/usr/bin/python3", "-I", "-B", "-c", code, stdin=payload, timeout=20)
        if not 0 < len(r.stdout) <= 4096:
            raise ValueError("invalid worker output size")
        return r.stdout

    version = cli("--version").stdout.decode().strip()
    if version != "openshell 0.1.12":
        raise ValueError("unsupported OpenShell version")
    for image in (config["image"], env["OPENSHELL_SUPERVISOR_IMAGE"],
                  env["OPENSHELL_SANDBOX_RUNTIME_IMAGE"]):
        digest = run("docker", "image", "inspect", image, "--format", "{{.Id}}").stdout.decode().strip()
        if image == config["image"] and digest != config["digest"]:
            raise ValueError("worker image mismatch")
    cli("policy", "lint", str(policy))
    run("openshell-gateway", "generate-certs", "--output-dir", str(tmp / "tls"),
        "--server-san", "host.openshell.internal")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    server = subprocess.Popen(
        ["openshell-gateway", "--name", name, "--compute-driver", "docker",
         "--bind-address", "127.0.0.1", "--port", port, "--health-port", "0", "--metrics-port", "0"],
        env=env, cwd=tmp, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    created = False
    try:
        for _ in range(80):
            if server.poll() is not None:
                raise RuntimeError("gateway exited before startup")
            try:
                with socket.create_connection(("127.0.0.1", int(port)), timeout=.3):
                    break
            except OSError:
                time.sleep(.15)
        else:
            raise TimeoutError("gateway startup")
        cli("gateway", "add", "https://127.0.0.1:" + port, "--name", name, "--local")
        created = True
        cli("sandbox", "create", "--name", name, "--from", config["image"],
            "--policy", str(policy), "--cpu", "1", "--memory", "512Mi",
            "--timeout", "60", "--detach", "--", "/usr/bin/sleep", "900", timeout=85)
        effective = json.loads(cli("policy", "get", name, "--full", "-o", "json", timeout=5).stdout)
        # Inspect the effective policy before sending any transaction context.
        probe = json.loads(execute(config["probe"]))
        denied = False
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            logs = cli("logs", name, "--source", "sandbox", "--since", "2m", "-n", "200", timeout=3)
            denied = any(b"NET:OPEN" in line and b"DENIED /usr/bin/curl" in line
                         and b"integrity-check.invalid:80" in line
                         and b"reason:transparent_tcp_policy_denied" in line
                         for line in (logs.stdout + logs.stderr).splitlines())
            if denied:
                break
            time.sleep(.2)
        probe["policy_denied"] = denied
        startup = None
        send({"version": version, "sandbox": name, "probe": probe,
              "effective": effective, "image": config["digest"],
              "policy_sha256": hashlib.sha256(policy.read_bytes()).hexdigest()})
        while True:
            job = receive()
            if job is None or job == {"end": True}:
                break
            if json.loads(cli("policy", "get", name, "--full", "-o", "json", timeout=5).stdout) != effective:
                raise RuntimeError("sandbox policy changed")
            raw = execute(config["worker"], json.dumps(job).encode() + b"\n")
            send({"answer": raw.decode("utf8")})
    finally:
        try:
            startup = None
            if created:
                cli("sandbox", "delete", name, timeout=60)
        finally:
            stop(server)
    return name


if __name__ == "__main__":
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="e2ai-") as directory:
        sandbox = serve(Path(directory), receive())
    send({"closed": sandbox})

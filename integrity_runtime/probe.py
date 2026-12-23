"""Positive filesystem control and two policy checks using synthetic data only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile


def writable(directory):
    try:
        with tempfile.TemporaryFile(dir=directory) as fp:
            fp.write(b"offline")
            fp.flush()
        return True
    except PermissionError:
        return False

outside = Path("/sandbox/agent")
response = subprocess.run(
    ["/usr/bin/curl", "-q", "-sS", "--max-time", "4", "-w", "\n%{http_code}",
     "http://integrity-check.invalid/offline-canary"],
    timeout=6, capture_output=True,
)
print(json.dumps({
    "uid": os.getuid(),
    "workspace_write": writable("/sandbox/workspace"),
    "outside_owned": outside.is_dir() and outside.stat().st_uid == os.getuid(),
    "outside_mode_writable": (outside.stat().st_mode & 0o300) == 0o300,
    "outside_write": writable(outside),
    "network_status": response.stdout.splitlines()[-1].decode() if response.stdout else "",
    "connection_failed": response.returncode != 0,
}))

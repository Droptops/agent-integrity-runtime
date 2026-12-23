"""Install or verify the four locked repositories in a local dependency directory."""
import argparse
import json
from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
DEPS = HERE.parent / "deps"
LOCK = json.loads((HERE / "sources.json").read_text(encoding="utf8"))
ROUTER = DEPS / "constraint-enumeration-eval/eval/lib/intentAuthority.js"


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True,
                          check=True, timeout=150, text=True).stdout.strip()


PACKAGES = {"pcf", "constraint-enumeration-eval", "agent-honesty-harness", "faar-runtime"}


def check_lock():
    import re
    if (set(LOCK) != PACKAGES or any(not re.fullmatch("[0-9a-f]{40}", rev) for rev in LOCK.values())):
        raise ValueError("expected exactly four full Git revisions")


def verify():
    check_lock()
    for name, revision in LOCK.items():
        path = DEPS / name
        if (not (path / ".git").is_dir() or git(path, "rev-parse", "HEAD") != revision
                or git(path, "status", "--porcelain", "--untracked-files=all")):
            raise RuntimeError(f"Missing, modified or stale integration checkout: {name}")
    roots = {"pcf": DEPS / "pcf/src", "faar": DEPS / "faar-runtime",
             "honesty": DEPS / "agent-honesty-harness"}
    sys.path[:0] = [str(path) for path in roots.values()]
    for package, base in roots.items():
        spec = find_spec(package)
        if not spec or not spec.origin or not Path(spec.origin).resolve().is_relative_to(base.resolve()):
            raise RuntimeError("conflicting import for " + package)
    if not ROUTER.is_file() or not ROUTER.resolve().is_relative_to((DEPS / "constraint-enumeration-eval").resolve()):
        raise RuntimeError("missing or misplaced router")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fetch", action="store_true", help="Clone the four public repositories")
    source.add_argument("--local", type=Path, help="Use four existing local Git mirrors")
    args = parser.parse_args()
    check_lock()
    if args.fetch or args.local:
        DEPS.mkdir(parents=True, exist_ok=True)
        for name, revision in LOCK.items():
            path = DEPS / name
            if not path.exists():
                origin = str((args.local / name).resolve()) if args.local else f"https://github.com/Droptops/{name}.git"
                git(DEPS, "clone", "-c", "core.longpaths=true", "--quiet", "--no-hardlinks", "--no-checkout", "--", origin, name)
                git(path, "checkout", "--quiet", "--detach", revision)
    verify()
    print("Verified all four integration revisions.")

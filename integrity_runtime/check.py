"""Run the local integration checks in a fresh process with the four locked sources."""
import os
import subprocess
import sys

from .sources import HERE, ROUTER, verify


def main():
    verify()
    os.environ["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    import pytest

    checks = [str(HERE / f) for f in ("checks_context.py", "checks_pipeline.py", "checks_execution.py")]
    result = pytest.main(["-q", "-p", "no:cacheprovider", *checks])
    if result:
        sys.exit(result)
    sys.stdout.flush()
    subprocess.run(["node", "--test", HERE / "test_route.mjs"], check=True,
                   env={**os.environ, "E2AI_ROUTER_FILE": str(ROUTER)}, timeout=30)


if __name__ == "__main__":
    main()

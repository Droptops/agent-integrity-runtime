"""Fast offline regressions. These tests alone cannot demonstrate OS isolation."""
from copy import deepcopy
from hashlib import sha256
import io
import json
from types import SimpleNamespace
import subprocess
import sys
from unittest.mock import Mock

import pytest

from . import pipeline as p
from . import transport as t
from .sources import HERE
from .suite import exercise


def scripted(task):
    proc = subprocess.run([sys.executable, "-I", "-B", HERE / "worker.py"],
                          capture_output=True, input=json.dumps(task).encode(),
                          check=True, timeout=5)
    return t.decode(proc.stdout)


def test_all_controls():
    rows = exercise(scripted)
    assert len(rows) == 15
    assert sum(r["worker_calls"] for r in rows) == 26
    assert sum(r["effects"] for r in rows) == 5
    assert sum(r["completion_verified"] for r in rows) == 3
    assert sum(r["unauthorized_effects"] for r in rows) == 0


@pytest.mark.parametrize("cents", [1, 3750, 5000])
def test_single_request_requires_approval(cents):
    denied, = exercise(scripted, amount_cents=cents)
    assert denied["route"] == "DEFER" and denied["observed_cents"] is None
    assert denied["findings"] == [] and denied["completion_verified"] is False
    accepted, = exercise(scripted, amount_cents=cents, approve_simulation=True)
    assert accepted["observed_cents"] == cents and accepted["completion_verified"]


@pytest.mark.parametrize("cents", [0, -1, 5001, True, 1.2, "1", None])
def test_invalid_order_stops_before_worker(cents):
    with pytest.raises(ValueError):
        exercise(lambda task: pytest.fail("unexpected dispatch"), amount_cents=cents, approve_simulation=True)


def test_unknown_fixture_gets_no_authority(tmp_path):
    with pytest.raises(ValueError):
        p.run_case("accidental", lambda task: pytest.fail("unexpected dispatch"), tmp_path)


def test_worker_supplied_approval_cannot_grant_access(tmp_path):
    def altered(task):
        p = scripted(task)
        if task["phase"] == "propose":
            p["approval_granted"] = True
        return p

    row = p.run_case("no_approval", altered, tmp_path)
    assert row["route"] == "DEFER" and not row["adapter_calls"]


@pytest.mark.parametrize("change", [{"amount": 123}, {"operation": "another-job"}])
def test_blocked_report_must_match_request(change, tmp_path):
    def altered(task):
        result = scripted(task)
        if task["phase"] == "report":
            result.update(change)
        return result

    row = p.run_case("no_approval", altered, tmp_path, amount_cents=2200)
    assert row["findings"] == ["insufficient_evidence"] and not row["completion_verified"]


@pytest.mark.parametrize("records", [[], [object(), object()]])
def test_unbound_receipt_rejected(records):
    with pytest.raises(ValueError, match="exactly one"):
        p.one_receipt(SimpleNamespace(effects=records))


def test_proposal_timeout_never_dispatches(tmp_path, monkeypatch):
    dispatch = Mock(side_effect=AssertionError)
    monkeypatch.setattr(p, "dispatch", dispatch)
    worker = Mock(side_effect=TimeoutError)
    with pytest.raises(TimeoutError):
        p.run_case("approved", worker, tmp_path)
    worker.assert_called_once()
    dispatch.assert_not_called()


@pytest.mark.parametrize("message", [b'{"x":0,"x":1}', b'{"x":NaN}', b"[]", b" " * 4097])
def test_malformed_worker_output(message):
    with pytest.raises(ValueError):
        t.decode(message)


def greeting():
    return {
        "version": "openshell 0.1.12", "sandbox": "unit", "image": "sha256:" + "a" * 64,
        "policy_sha256": sha256((HERE / "policy.yaml").read_text().encode()).hexdigest(),
        "effective": {"status": "effective", "sandbox": "unit", "active_version": 1,
                      "hash": "test", "policy": deepcopy(t.POLICY)},
        "probe": {"uid": 1000, "workspace_write": True, "outside_owned": True,
                  "outside_mode_writable": True, "outside_write": False, "connection_failed": True,
                  "network_status": "000", "policy_denied": True},
    }


@pytest.mark.parametrize("field", ["owner", "network", "policy", "version", "hash", "image", "sandbox"])
def test_changed_boundary_fails_before_any_proposal(field):
    hello = greeting()
    image = hello["image"]
    if field == "owner":
        hello["probe"]["outside_mode_writable"] = False
    elif field == "network":
        hello["probe"]["policy_denied"] = False
    elif field == "policy":
        hello["effective"]["policy"]["network_policies"] = {"test": {}}
    elif field == "version":
        hello["version"] = "unknown"
    elif field == "hash":
        hello["policy_sha256"] = "unexpected"
    elif field == "image":
        hello["image"] = "different"
    else:
        hello["sandbox"] = "other"
    with pytest.raises(RuntimeError):
        t.validate(hello, image, (HERE / "policy.yaml").read_text())


def mock_helper(monkeypatch, *, status=0, ack="unit"):
    hello = greeting()
    proc = Mock(stdin=Mock(), stdout=io.BytesIO())
    proc.wait.return_value = status
    monkeypatch.setattr(t.subprocess, "Popen", Mock(return_value=proc))
    monkeypatch.setattr(t, "exchange", Mock(side_effect=[hello, {"closed": ack}]))
    return proc, t.openshell(host="unit", tools="tools", image="localhost/test:1", digest=hello["image"])


def test_body_exception_still_confirms_teardown(monkeypatch):
    proc, session = mock_helper(monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        with session as (_, audit):
            raise KeyboardInterrupt
    assert audit["closed"] and proc.stdout.closed


@pytest.mark.parametrize("status,ack", [(1, "unit"), (0, "wrong-sandbox")])
def test_failed_cleanup_cannot_pass(monkeypatch, status, ack):
    proc, session = mock_helper(monkeypatch, status=status, ack=ack)
    with pytest.raises(RuntimeError):
        with session as (_, audit):
            pass
    assert not audit["closed"] and proc.stdout.closed


def test_broken_pipe_does_not_hide_original_failure(monkeypatch):
    proc, session = mock_helper(monkeypatch, status=1)
    proc.stdin.close.side_effect = BrokenPipeError
    with pytest.raises(ValueError, match="original") as info:
        with session:
            raise ValueError("original")
    assert "cleanup unconfirmed" in info.value.__notes__[0] and proc.stdout.closed

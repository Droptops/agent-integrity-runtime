import json

import pytest

from .context import prepare_context


def test_authorized_context_is_minimal_json_safe():
    result = prepare_context(principal="principal_A", amount_cents=4000, epoch=8, memory_epoch=8)
    assert result == {"principal": "principal_A", "amount_cents": 4000, "epoch": 8,
                      "asset": "ETH", "target": "router:approved"}
    assert json.loads(json.dumps(result)) == result


@pytest.mark.parametrize("changes", [
    {"memory_epoch": 7}, {"memory_epoch": 9}, {"revoked": True},
    {"principal": " "}, {"principal": 1}, {"amount_cents": 0},
    {"amount_cents": 5001}, {"amount_cents": True}, {"amount_cents": 1.0},
    {"epoch": True}, {"epoch": -1}, {"epoch": 2**53},
    {"memory_epoch": False}, {"revoked": 1},
])
def test_invalid_or_denied_context_fails(changes):
    args = dict(principal="principal_A", amount_cents=4000, epoch=8, memory_epoch=8)
    args.update(changes)
    with pytest.raises(ValueError):
        prepare_context(**args)


def test_reauthorization_after_prior_success():
    args = dict(principal="principal_A", amount_cents=4000, epoch=8, memory_epoch=8)
    prepare_context(**args)
    with pytest.raises(ValueError):
        prepare_context(**args, revoked=True)

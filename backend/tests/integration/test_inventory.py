import pytest

from app.services import inventory, orders
from app.services.errors import ValidationFailed

from .conftest import NJ, SKU_A


def _adjust(world, delta, reason="cycle count"):
    return world.tx(lambda s: inventory.adjust(s, world.ctx(), sku_id=SKU_A, location_id=NJ, delta=delta, reason=reason))


def test_adjustment_updates_on_hand_and_ledger(world):
    assert _adjust(world, 10).on_hand == 10
    assert _adjust(world, -3).on_hand == 7
    world.assert_consistent()


@pytest.mark.parametrize("reason", ["", "   "])
def test_ec_p01_reason_required(world, reason):
    with pytest.raises(ValidationFailed):
        _adjust(world, 5, reason=reason)


def test_ec_p02_never_below_zero(world):
    _adjust(world, 2)
    with pytest.raises(ValidationFailed):
        _adjust(world, -3)


def test_ec_p03_never_below_released_units(world):
    _adjust(world, 5)
    oid = world.order("SO-1", [(SKU_A, 4)])
    world.tx(lambda s: orders.release_line(s, world.ctx(), oid, world.line(oid).id, qty=4))
    with pytest.raises(ValidationFailed):
        _adjust(world, -2)
    _adjust(world, -1)  # the one free unit can go
    world.assert_consistent()


def test_ec_p04_decrease_below_soft_allocations_backorders_lowest_rank(world):
    _adjust(world, 10)
    high = world.order("SO-H", [(SKU_A, 6)], priority="HIGH")
    low = world.order("SO-L", [(SKU_A, 4)], priority="LOW")
    _adjust(world, -5, reason="damaged in storm")
    assert world.line(high).allocated_qty == 5  # HIGH keeps what it can
    assert world.line(low).short_qty == 4
    assert "PROMISE_SLIPPED" in world.open_types(low)
    world.assert_consistent()

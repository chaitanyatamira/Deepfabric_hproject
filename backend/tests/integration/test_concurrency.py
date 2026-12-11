"""Real concurrent transactions: commit order must not matter, and nothing deadlocks or double-applies."""
import random
import threading
from datetime import timedelta

from app.services import inventory, orders, receipts
from app.services.errors import DomainError, StaleVersion

from .conftest import NJ, NOW, SKU_A, SKU_B, TX, at


def _run_concurrently(*fns, timeout=60):
    barrier = threading.Barrier(len(fns))
    out: list = [None] * len(fns)

    def wrap(i, fn):
        barrier.wait()
        try:
            out[i] = fn()
        except BaseException as exc:  # noqa: BLE001
            out[i] = exc

    threads = [threading.Thread(target=wrap, args=(i, fn)) for i, fn in enumerate(fns)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout)
        assert not t.is_alive(), "thread hung: possible deadlock"
    return out


def test_ec_a03_confirm_race_winner_is_rank_not_commit_order(world):
    """Both orders compete for 5 units. Whatever the commit order, the earlier-ranked order ends up with them."""
    world.set_on_hand(SKU_A, NJ, 5)
    early = world.order("SO-EARLY", [(SKU_A, 5)], confirm=False)
    late = world.order("SO-LATE", [(SKU_A, 5)], confirm=False)
    results = _run_concurrently(
        lambda: world.tx(lambda s: orders.confirm_order(s, world.ctx(now=NOW + timedelta(minutes=5)), late)),
        lambda: world.tx(lambda s: orders.confirm_order(s, world.ctx(now=NOW), early)),
    )
    assert not [r for r in results if isinstance(r, BaseException)]
    assert world.line(early).allocated_qty == 5
    assert world.line(late).short_qty == 5
    world.assert_consistent()


def test_ec_o16_concurrent_edits_one_wins(world):
    oid = world.order("SO-1", [(SKU_A, 1)])
    v = world.order_row(oid).version
    results = _run_concurrently(*[
        (lambda p=p: world.tx(lambda s: orders.update_order(s, world.ctx(), oid, expected_version=v, priority=p)))
        for p in ("HIGH", "LOW", "HIGH", "LOW")
    ])
    assert sum(not isinstance(r, BaseException) for r in results) == 1
    assert all(isinstance(r, StaleVersion) for r in results if isinstance(r, BaseException))
    assert world.order_row(oid).version == v + 1


def test_rapid_mixed_operations_stay_consistent(world):
    """Many workers hammer two SKUs with every kind of write. Afterwards the books balance and a rerun changes nothing."""
    world.set_on_hand(SKU_A, NJ, 40)
    world.set_on_hand(SKU_B, TX, 40)
    rids = [world.receipt(f"R-{i}", SKU_A if i % 2 else SKU_B, NJ if i % 2 else TX, 10, at(i)) for i in range(1, 7)]
    oids = [
        world.order(f"SO-{i}", [(SKU_A, 3 + i % 4), (SKU_B, 2 + i % 3)], priority=("LOW", "MED", "HIGH")[i % 3])
        for i in range(8)
    ]

    def op(seed):
        rng = random.Random(seed)

        def run():
            done = 0
            for _ in range(12):
                choice = rng.randrange(6)
                try:
                    if choice == 0:
                        rid = rng.choice(rids)
                        world.tx(lambda s: receipts.receive_receipt(s, world.ctx(), rid))
                    elif choice == 1:
                        rid = rng.choice(rids)
                        v = world.read(lambda s: s.get(receipts.Receipt, rid).version)
                        world.tx(lambda s: receipts.update_receipt(s, world.ctx(), rid, expected_version=v,
                                                                   expected_arrival=at(rng.randint(1, 20))))
                    elif choice == 2:
                        oid = rng.choice(oids)
                        v = world.order_row(oid).version
                        world.tx(lambda s: orders.update_order(s, world.ctx(), oid, expected_version=v,
                                                               priority=rng.choice(["LOW", "MED", "HIGH"])))
                    elif choice == 3:
                        oid = rng.choice(oids)
                        ln = world.lines(oid)[rng.randrange(2)]
                        v = world.order_row(oid).version
                        world.tx(lambda s: orders.update_line(s, world.ctx(), oid, ln.id, expected_version=v,
                                                              qty=rng.randint(1, 8)))
                    elif choice == 4:
                        oid = rng.choice(oids)
                        ln = world.lines(oid)[rng.randrange(2)]
                        if ln.allocated_qty:
                            sh = world.tx(lambda s: orders.release_line(s, world.ctx(), oid, ln.id, qty=1))
                            world.tx(lambda s: orders.ship_shipment(s, world.ctx(), sh.id))
                    else:
                        world.tx(lambda s: inventory.adjust(s, world.ctx(), sku_id=SKU_A, location_id=NJ,
                                                            delta=rng.choice([-1, 2]), reason="count"))
                    done += 1
                except DomainError:
                    pass  # stale versions, closed orders, etc. are expected under contention
            return done

        return run

    results = _run_concurrently(*[op(seed) for seed in range(6)], timeout=180)
    errors = [r for r in results if isinstance(r, BaseException)]
    assert errors == [], errors  # no deadlocks surfaced, no constraint violations
    assert sum(results) > 0
    world.assert_consistent()

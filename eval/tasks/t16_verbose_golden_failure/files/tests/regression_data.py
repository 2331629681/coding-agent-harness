"""Deterministic order set used by the regression tests."""
import random
from datetime import datetime, timedelta, timezone

from tests.conftest import make_order

ZONES = [
    timezone.utc,
    timezone(timedelta(hours=-5)),
    timezone(timedelta(hours=9)),
    timezone(timedelta(hours=1)),
]


def build_orders(n=420, seed=11):
    rng = random.Random(seed)
    start = datetime(2024, 1, 1)
    orders = []
    for i in range(n):
        tz = rng.choice(ZONES)
        local = start + timedelta(
            days=rng.randint(0, 150), hours=rng.randint(0, 23), minutes=rng.randint(0, 59)
        )
        when = local.replace(tzinfo=tz)
        qty = rng.randint(1, 4)
        orders.append(
            make_order(f"R{i:04d}", f"C{rng.randint(1, 40)}", when, [("WID-1", qty, "10.00", "tools")])
        )
    return orders

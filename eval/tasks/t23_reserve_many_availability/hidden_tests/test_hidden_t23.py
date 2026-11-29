from datetime import datetime, timedelta

import pytest

from minishop.errors import OutOfStockError, ValidationError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def inv():
    i = Inventory(reservation_ttl_minutes=10)
    i.set_stock("A", 5)
    i.set_stock("B", 3)
    return i


def test_reserve_many_ok():
    i = inv()
    ids = i.reserve_many([("A", 2), ("B", 3), ("A", 1)], NOW)
    assert len(ids) == 3
    assert i.reservation(ids[1]).sku == "B" and i.reservation(ids[1]).quantity == 3
    assert i.available("A") == 2 and i.available("B") == 0


def test_reserve_many_atomic_and_aggregated():
    i = inv()
    with pytest.raises(OutOfStockError) as exc:
        i.reserve_many([("A", 3), ("B", 1), ("A", 3)], NOW)
    assert exc.value.sku == "A" and exc.value.requested == 6 and exc.value.available == 5
    assert i.available("A") == 5 and i.available("B") == 3
    assert i.reserved("A") == 0 and i.reserved("B") == 0


def test_first_failing_sku_reported_and_invalid_qty():
    i = inv()
    with pytest.raises(OutOfStockError) as exc:
        i.reserve_many([("B", 9), ("A", 9)], NOW)
    assert exc.value.sku == "B"
    with pytest.raises(ValidationError):
        i.reserve_many([("A", 0)], NOW)


def test_reserve_many_expires_old():
    i = inv()
    i.reserve("A", 5, NOW)
    later = NOW + timedelta(minutes=11)
    assert len(i.reserve_many([("A", 5)], later)) == 1


def test_availability(cart):
    inventory = Inventory()
    inventory.set_stock("WID-1", 20)
    inventory.set_stock("BOK-3", 5)
    svc = OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inventory)
    assert svc.availability(cart) == {
        "WID-1": {"requested": 3, "available": 20, "ok": True},
        "BOK-3": {"requested": 2, "available": 5, "ok": True},
    }
    inventory.reserve("BOK-3", 4, NOW)
    out = svc.availability(cart)
    assert out["BOK-3"] == {"requested": 2, "available": 1, "ok": False}
    assert out["WID-1"]["ok"] is True

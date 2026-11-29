import os
import re
from datetime import datetime

import pytest

from minishop import models, orders, reports, status
from minishop.errors import InvalidTransitionError
from minishop.inventory import Inventory
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def test_constants():
    assert (status.PENDING, status.PAID, status.SHIPPED) == ("pending", "paid", "shipped")
    assert (status.DELIVERED, status.CANCELLED, status.REFUNDED) == ("delivered", "cancelled", "refunded")
    assert status.ALL_STATUSES == ("pending", "paid", "shipped", "delivered", "cancelled", "refunded")
    assert status.COUNTED == ("paid", "shipped", "delivered")
    assert status.TRANSITIONS["paid"] == {"shipped", "cancelled", "refunded"}
    assert status.TRANSITIONS["cancelled"] == set()


def test_same_objects():
    assert models.ORDER_STATUSES is status.ALL_STATUSES
    assert orders.TRANSITIONS is status.TRANSITIONS
    assert reports.COUNTED_STATUSES is status.COUNTED


def test_no_literals_left():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pattern = re.compile(r"[\"'](pending|paid|shipped|delivered|cancelled|refunded)[\"']")
    for name in ("models.py", "orders.py", "reports.py"):
        with open(os.path.join(root, "minishop", name), encoding="utf-8") as fh:
            assert pattern.findall(fh.read()) == [], name


def test_behaviour_unchanged(cart, customer):
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 20)
    svc = orders.OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inv)
    o = svc.create_order(customer, cart, NOW)
    assert o.status == "pending"
    svc.mark_paid(o.id)
    svc.ship(o.id)
    with pytest.raises(InvalidTransitionError):
        svc.cancel(o.id)
    svc.deliver(o.id)
    assert svc.revenue() == o.total
    svc.refund(o.id)
    assert o.status == "refunded"
    assert svc.revenue() == 0
    o2 = svc.create_order(customer, cart, NOW)
    svc.cancel(o2.id)
    r = reports.SalesReport(svc.all_orders())
    assert r.order_count() == 0
    assert r.cancellation_rate() == 0.5 and r.refund_rate() == 0.5
    assert models.Order("X", "C", []).status == "pending"

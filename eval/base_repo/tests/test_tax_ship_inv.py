from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from minishop.errors import OutOfStockError, ValidationError
from minishop.inventory import Inventory
from minishop.models import OrderLine
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator, split_shipments
from minishop.tax import TaxCalculator, effective_rate

NOW = datetime(2024, 5, 10, 12, 0)


def test_tax_rates_and_exempt():
    t = TaxCalculator()
    assert t.tax_on_amount("100.00", "CA") == Decimal("7.25")
    assert t.line_tax(Decimal("50"), "NY", "clothing") == Decimal("0.00")
    assert t.line_tax(Decimal("50"), "NY", "tools") == Decimal("4.44")
    assert t.line_tax(Decimal("50"), "CA", "books", taxable=False) == Decimal("0.00")
    assert t.tax_included_in("120.00", "EU") == Decimal("20.00")
    with pytest.raises(ValidationError):
        t.rate_for("ZZ")


def test_order_tax_on_priced_lines(cart):
    res = PricingEngine().price(cart, today=date(2024, 5, 10))
    t = TaxCalculator()
    # only the widgets (30.00) are taxable
    assert t.order_tax(res.lines, "CA") == Decimal("2.18")
    assert t.order_tax_on_total(res.lines, "CA") == Decimal("2.18")
    assert effective_rate(Decimal("100"), Decimal("7.25")) == pytest.approx(7.25)


def test_shipping_quotes():
    s = ShippingCalculator(free_threshold="100", handling_fee="1.00")
    assert s.billable_kg(0.2) == 1
    assert s.billable_kg(2.1) == 3
    assert s.base_rate("CA", 2.1) == Decimal("5.60")
    assert s.quote("CA", 2.1, Decimal("50")) == Decimal("6.60")
    assert s.quote("CA", 2.1, Decimal("100")) == Decimal("0.00")
    assert s.quote("NY", 1.0, Decimal("100"), "express") == Decimal("16.99")
    assert s.quote("TX", 0, Decimal("5")) == Decimal("0.00")
    assert s.amount_to_free_shipping(Decimal("40")) == Decimal("60.00")
    assert s.estimate_delivery(date(2024, 3, 1), "CA") == date(2024, 3, 6)


def test_split_shipments():
    ships = split_shipments([("a", 3), ("b", 3), ("c", 2), ("d", 1)], 5)
    assert sum(len(s) for s in ships) == 4
    with pytest.raises(ValidationError):
        split_shipments([("x", 9)], 5)


def test_inventory_reserve_commit():
    inv = Inventory(low_stock_threshold=3, reservation_ttl_minutes=10)
    inv.set_stock("A", 10)
    rid = inv.reserve("A", 4, NOW)
    assert inv.available("A") == 6 and inv.on_hand("A") == 10
    inv.commit(rid)
    assert inv.on_hand("A") == 6 and inv.available("A") == 6
    with pytest.raises(OutOfStockError):
        inv.reserve("A", 7, NOW)


def test_inventory_expiry_and_low_stock():
    inv = Inventory(low_stock_threshold=3, reservation_ttl_minutes=10)
    inv.set_stock("A", 5)
    inv.set_stock("B", 50)
    inv.reserve("A", 5, NOW)
    assert inv.available("A") == 0
    assert inv.expire_reservations(NOW + timedelta(minutes=9)) == []
    assert inv.expire_reservations(NOW + timedelta(minutes=10)) == ["R00001"]
    assert inv.available("A") == 5
    assert inv.low_stock() == []
    inv.set_stock("A", 3)
    assert inv.low_stock() == ["A"]
    assert inv.reorder_suggestions(10) == {"A": 7}


def test_inventory_atomic_apply():
    inv = Inventory()
    inv.set_stock("A", 5)
    inv.set_stock("B", 1)
    lines = [OrderLine("A", "A", 2, Decimal("1")), OrderLine("B", "B", 2, Decimal("1"))]
    with pytest.raises(OutOfStockError):
        inv.apply_order_lines(lines, NOW)
    assert inv.on_hand("A") == 5 and inv.available("A") == 5

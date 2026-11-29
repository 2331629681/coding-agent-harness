from datetime import datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.errors import InvalidTransitionError, OutOfStockError, ValidationError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


@pytest.fixture
def service():
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 5)
    pricing = PricingEngine(discounts=[PercentDiscount("TEN", 10)])
    return OrderService(pricing, TaxCalculator(), ShippingCalculator(), inv)


def test_create_order_totals(service, cart, customer):
    order = service.create_order(customer, cart, NOW)
    assert order.subtotal == Decimal("61.00")
    assert order.discount_total == Decimal("6.10")
    # widgets after discount: 27.00 taxed at 7.25% -> 1.96
    assert order.tax_total == Decimal("1.96")
    assert order.shipping > 0
    assert order.total == Decimal("61.00") - Decimal("6.10") + Decimal("1.96") + order.shipping
    assert service.inventory.on_hand("WID-1") == 17


def test_lifecycle_and_cancel(service, cart, customer):
    order = service.create_order(customer, cart, NOW)
    service.mark_paid(order.id)
    service.ship(order.id)
    with pytest.raises(InvalidTransitionError):
        service.cancel(order.id)
    o2 = service.create_order(customer, cart, NOW)
    before = service.inventory.on_hand("BOK-3")
    service.cancel(o2.id)
    assert service.inventory.on_hand("BOK-3") == before + 2
    assert o2.status == "cancelled"


def test_refunds(service, cart, customer):
    order = service.create_order(customer, cart, NOW)
    service.mark_paid(order.id)
    assert service.refund(order.id, "10.00") == Decimal("10.00")
    with pytest.raises(ValidationError):
        service.refund(order.id, order.total)
    service.refund(order.id)
    assert order.status == "refunded"
    assert service.revenue() == Decimal("0.00")


def test_out_of_stock_leaves_state(service, catalog, customer):
    c = Cart()
    c.add(catalog["BOK-3"], 6)
    with pytest.raises(OutOfStockError):
        service.create_order(customer, c, NOW)
    assert service.inventory.on_hand("BOK-3") == 5
    assert service.all_orders() == []

from datetime import datetime
from decimal import Decimal

import pytest

from minishop.errors import ValidationError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def make_service():
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 5)
    pricing = PricingEngine(discounts=[PercentDiscount("TEN", 10)])
    return OrderService(pricing, TaxCalculator(), ShippingCalculator(), inv)


def test_refund_remaining_after_partial(cart, customer):
    svc = make_service()
    order = svc.create_order(customer, cart, NOW)
    svc.mark_paid(order.id)
    assert svc.refund(order.id, "10.00") == Decimal("10.00")
    rest = svc.refund(order.id)
    assert rest == order.total - Decimal("10.00")
    assert order.status == "refunded"
    assert svc.refunded_amount(order.id) == order.total
    assert svc.revenue() == Decimal("0.00")
    with pytest.raises(Exception) as exc:
        svc.refund(order.id)
    assert isinstance(exc.value, (ValidationError,)) or exc.type.__name__ == "InvalidTransitionError"


def test_full_refund_without_amount(cart, customer):
    svc = make_service()
    order = svc.create_order(customer, cart, NOW)
    svc.mark_paid(order.id)
    assert svc.refund(order.id) == order.total
    assert order.status == "refunded"

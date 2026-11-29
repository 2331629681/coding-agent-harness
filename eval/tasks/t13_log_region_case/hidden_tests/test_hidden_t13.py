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
    inv.set_stock("WID-1", 50)
    inv.set_stock("BOK-3", 50)
    pricing = PricingEngine(discounts=[PercentDiscount("TEN", 10)])
    return OrderService(pricing, TaxCalculator(), ShippingCalculator(), inv)


@pytest.mark.parametrize("raw,canon", [("wa", "WA"), ("Wa", "WA"), (" ny ", "NY"), ("tx", "TX")])
def test_region_is_normalised(cart, customer, raw, canon):
    svc = make_service()
    order = svc.create_order(customer, cart, NOW, region=raw)
    assert order.region == canon
    # only the widgets are taxable; their net after the 10% discount is 27.00
    assert order.tax_total == TaxCalculator().tax_on_amount("27.00", canon)
    assert order.tax_total > 0
    assert order.shipping == ShippingCalculator().quote(canon, cart.total_weight(), Decimal("54.90"))
    assert order.shipping > 0


def test_unknown_region_rejected(cart, customer):
    svc = make_service()
    with pytest.raises(ValidationError):
        svc.create_order(customer, cart, NOW, region="ZZ")
    assert svc.inventory.on_hand("WID-1") == 50
    assert svc.inventory.reserved("WID-1") == 0
    assert svc.all_orders() == []

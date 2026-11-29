from datetime import date, datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.errors import CouponError, OutOfStockError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import Coupon, CouponRegistry, PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)
TODAY = date(2024, 5, 10)


def make_service(max_uses=2):
    reg = CouponRegistry()
    reg.register(Coupon("SAVE10", PercentDiscount("SAVE10", 10), max_uses=max_uses))
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 5)
    svc = OrderService(PricingEngine(registry=reg), TaxCalculator(), ShippingCalculator(), inv)
    return svc, reg


def test_price_is_free(cart):
    _, reg = make_service(max_uses=1)
    eng = PricingEngine(registry=reg)
    for _ in range(5):
        res = eng.price(cart, coupons=["SAVE10"], today=TODAY)
        assert res.discount_total == Decimal("6.10")
    assert reg.get("SAVE10").used == 0


def test_create_order_consumes_once(cart, customer):
    svc, reg = make_service(max_uses=2)
    svc.create_order(customer, cart, NOW, coupons=["save10", "SAVE10"])
    assert reg.get("SAVE10").used == 1
    svc.create_order(customer, cart, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 2
    with pytest.raises(CouponError):
        svc.create_order(customer, cart, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 2
    assert len(svc.all_orders()) == 2


def test_failed_order_does_not_consume(catalog, customer):
    svc, reg = make_service()
    c = Cart()
    c.add(catalog["BOK-3"], 6)
    with pytest.raises(OutOfStockError):
        svc.create_order(customer, c, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 0

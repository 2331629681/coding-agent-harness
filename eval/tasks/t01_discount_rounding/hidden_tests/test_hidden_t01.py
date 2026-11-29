from decimal import Decimal

from minishop.cart import Cart
from minishop.money import percent_of
from minishop.pricing import PercentDiscount, PricingEngine
from datetime import date


def test_percent_of_rounds_half_up():
    assert percent_of("19.99", 15) == Decimal("3.00")
    assert percent_of("0.05", 10) == Decimal("0.01")
    assert percent_of("100.00", 7.25) == Decimal("7.25")


def test_discount_on_cart(catalog):
    c = Cart()
    c.add(catalog["TSH-4"], 1)
    res = PricingEngine(discounts=[PercentDiscount("D15", 15)]).price(c, today=date(2024, 5, 1))
    assert res.discount_total == Decimal("3.00")
    assert res.total == Decimal("16.99")

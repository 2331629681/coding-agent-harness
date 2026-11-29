from datetime import date
from decimal import Decimal

from minishop.pricing import PercentDiscount, PricingEngine

TODAY = date(2024, 5, 10)


def test_fresh_engines_are_independent(cart):
    a = PricingEngine()
    a.add_discount(PercentDiscount("TEN", 10))
    b = PricingEngine()
    assert b.discounts == []
    assert b.price(cart, today=TODAY).discount_total == Decimal("0.00")
    assert a.price(cart, today=TODAY).discount_total == Decimal("6.10")


def test_caller_list_not_mutated(cart):
    given = [PercentDiscount("TEN", 10)]
    e = PricingEngine(discounts=given)
    e.add_discount(PercentDiscount("FIVE", 5))
    assert len(given) == 1
    assert len(e.discounts) == 2
    assert len(PricingEngine().discounts) == 0

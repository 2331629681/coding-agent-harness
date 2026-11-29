from datetime import date
from decimal import Decimal

from minishop.pricing import Coupon, CouponRegistry, PercentDiscount, PricingEngine

TODAY = date(2024, 5, 10)


def make_engine():
    reg = CouponRegistry()
    reg.register(Coupon("WELCOME10", PercentDiscount("WELCOME10", 10)))
    return PricingEngine(registry=reg), reg


def test_duplicate_different_case(cart):
    eng, reg = make_engine()
    res = eng.price(cart, coupons=["welcome10", "WELCOME10"], today=TODAY)
    assert res.discount_total == Decimal("6.10")
    assert any("duplicate" in w for w in res.warnings)
    assert reg.get("WELCOME10").used == 1


def test_duplicate_with_spaces(cart):
    eng, reg = make_engine()
    res = eng.price(cart, coupons=["WELCOME10", " welcome10 "], today=TODAY)
    assert res.discount_total == Decimal("6.10")
    assert reg.get("WELCOME10").used == 1

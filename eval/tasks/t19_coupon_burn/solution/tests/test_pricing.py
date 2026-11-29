from datetime import date, datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.config import Config
from minishop.errors import CouponError
from minishop.pricing import (
    BulkTierDiscount, BuyXGetYDiscount, Coupon, CouponRegistry, FixedDiscount,
    FlashSale, LoyaltyDiscount, PercentDiscount, PriceBook, PricingEngine,
    allocate_discount, bundle_price, convert_currency, explain,
    psychological_price, round_to_nearest,
)

TODAY = date(2024, 5, 10)


def test_percent_discount(cart):
    eng = PricingEngine(discounts=[PercentDiscount("TEN", 10)])
    res = eng.price(cart, today=TODAY)
    assert res.subtotal == Decimal("61.00")
    assert res.discount_total == Decimal("6.10")
    assert res.total == Decimal("54.90")
    assert res.applied == ["TEN"]


def test_percent_discount_min_subtotal_and_category(cart):
    eng = PricingEngine(discounts=[PercentDiscount("BIG", 10, min_subtotal=100)])
    assert eng.price(cart, today=TODAY).discount_total == Decimal("0.00")
    eng = PricingEngine(discounts=[PercentDiscount("BK", 20, categories=["books"])])
    assert eng.price(cart, today=TODAY).discount_total == Decimal("6.20")


def test_fixed_discount_spreads_exactly(cart):
    eng = PricingEngine(discounts=[FixedDiscount("OFF5", "5.00")])
    res = eng.price(cart, today=TODAY)
    assert res.discount_total == Decimal("5.00")
    assert sum(l.discount for l in res.lines) == Decimal("5.00")


def test_bulk_tiers(catalog):
    c = Cart()
    c.add(catalog["WID-1"], 10)
    d = BulkTierDiscount("BULK", [(5, 5), (10, 10), (20, 15)], sku="WID-1")
    assert d.percent_for(4) == 0
    assert d.percent_for(10) == Decimal(10)
    res = PricingEngine(discounts=[d]).price(c, today=TODAY)
    assert res.discount_total == Decimal("10.00")


def test_buy_x_get_y(catalog):
    c = Cart()
    c.add(catalog["WID-1"], 7)
    d = BuyXGetYDiscount("B2G1", "WID-1", 2, 1)
    assert d.free_units(7) == 2
    assert PricingEngine(discounts=[d]).price(c, today=TODAY).discount_total == Decimal("20.00")


def test_loyalty_and_stacking(cart, gold_customer):
    eng = PricingEngine(discounts=[PercentDiscount("TEN", 10), LoyaltyDiscount()])
    res = eng.price(cart, customer=gold_customer, today=TODAY)
    assert res.discount_total > Decimal("6.10")
    assert set(res.applied) == {"TEN", "LOYALTY"}


def test_non_stacking_picks_best(cart):
    cfg = Config({"pricing": {"stack_discounts": "false"}})
    eng = PricingEngine(cfg, [PercentDiscount("TEN", 10), PercentDiscount("TWENTY", 20)])
    res = eng.price(cart, today=TODAY)
    assert res.applied == ["TWENTY"]
    assert res.discount_total == Decimal("12.20")


def test_discount_cap(cart):
    eng = PricingEngine(discounts=[PercentDiscount("HALF", 40), PercentDiscount("MORE", 40)])
    res = eng.price(cart, today=TODAY)
    assert res.discount_total == Decimal("30.50")
    assert res.warnings


def test_flash_sale_window(cart):
    start, end = datetime(2024, 5, 10, 9), datetime(2024, 5, 10, 17)
    eng = PricingEngine(discounts=[FlashSale("FLASH", 10, start, end)])
    assert eng.price(cart, now=datetime(2024, 5, 10, 12)).discount_total == Decimal("6.10")
    assert eng.price(cart, now=datetime(2024, 5, 10, 17)).discount_total == Decimal("0.00")


def test_coupons(cart, customer):
    reg = CouponRegistry()
    reg.register(Coupon("SAVE10", PercentDiscount("SAVE10", 10), date(2024, 5, 1), date(2024, 5, 31), max_uses=1))
    reg.register(Coupon("VIP", PercentDiscount("VIP", 5), members_only=True))
    eng = PricingEngine(registry=reg)
    res = eng.price(cart, coupons=["save10"], today=TODAY)
    assert res.discount_total == Decimal("6.10")
    assert reg.get("SAVE10").used == 0
    reg.redeem("SAVE10")
    with pytest.raises(CouponError):
        eng.price(cart, coupons=["SAVE10"], today=TODAY)
    with pytest.raises(CouponError):
        eng.price(cart, coupons=["VIP"], customer=customer, today=TODAY)
    with pytest.raises(CouponError):
        eng.price(cart, coupons=["NOPE"], today=TODAY)
    assert reg.active_on(date(2024, 6, 15)) == []


def test_price_book():
    pb = PriceBook()
    pb.set_price("A", "10", date(2024, 1, 1))
    pb.set_price("A", "12", date(2024, 3, 1))
    pb.set_price("A", "11", date(2024, 2, 1))
    assert pb.price_on("A", date(2024, 1, 31)) == Decimal("10.00")
    assert pb.price_on("A", date(2024, 2, 1)) == Decimal("11.00")
    assert pb.price_on("A", date(2024, 12, 1)) == Decimal("12.00")
    assert len(pb.changes_between("A", date(2024, 2, 1), date(2024, 3, 1))) == 2


def test_misc_helpers(cart):
    assert psychological_price("12.30") == Decimal("12.99")
    assert psychological_price("12.995") == Decimal("13.99")
    assert convert_currency("10.00", "0.9", 2) == Decimal("9.18")
    assert bundle_price(["10.00", "20.00"], 10) == Decimal("27.00")
    assert allocate_discount(["10", "10", "10"], "10") == [Decimal("3.33"), Decimal("3.33"), Decimal("3.34")]
    assert round_to_nearest("1.23") == Decimal("1.25")
    text = explain(PricingEngine(discounts=[PercentDiscount("TEN", 10)]).price(cart, today=TODAY))
    assert "Total: $54.90" in text

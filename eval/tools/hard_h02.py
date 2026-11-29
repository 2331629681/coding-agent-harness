"""h02: coupon rejections (diagnosis, 3 independent bugs)."""
import random
from datetime import date, timedelta

import hard_logs as hl

HIDDEN = '''from datetime import date, datetime
from decimal import Decimal

import pytest

from minishop.errors import CouponError
from minishop.models import Customer
from minishop.pricing import Coupon, CouponRegistry, FixedDiscount, PercentDiscount, PricingEngine

DAY = date(2024, 3, 31)


def engine_with(coupon):
    reg = CouponRegistry()
    reg.register(coupon)
    return PricingEngine(registry=reg)


def test_coupon_valid_through_last_day(cart):
    c = Coupon("MARCH10", PercentDiscount("MARCH10", 10), valid_until=DAY)
    eng = engine_with(c)
    res = eng.price(cart, coupons=["march10"], today=DAY)
    assert res.discount_total > 0
    with pytest.raises(CouponError):
        eng.price(cart, coupons=["MARCH10"], today=date(2024, 4, 1))


def test_coupon_valid_on_first_day(cart):
    c = Coupon("APR", PercentDiscount("APR", 10), valid_from=date(2024, 4, 1))
    eng = engine_with(c)
    assert eng.price(cart, coupons=["APR"], today=date(2024, 4, 1)).discount_total > 0
    with pytest.raises(CouponError):
        eng.price(cart, coupons=["APR"], today=DAY)


@pytest.mark.parametrize("tier,member", [("standard", False), ("silver", True), ("gold", True), ("platinum", True)])
def test_members_only_coupon_all_loyalty_tiers(cart, tier, member):
    c = Coupon("VIP", PercentDiscount("VIP", 10), members_only=True)
    eng = engine_with(c)
    cust = Customer("CX", "Pat", "p@example.com", tier)
    assert cust.is_member() is member
    if member:
        assert eng.price(cart, coupons=["VIP"], customer=cust, today=DAY).discount_total > 0
    else:
        with pytest.raises(CouponError):
            eng.price(cart, coupons=["VIP"], customer=cust, today=DAY)


def test_minimum_subtotal_is_inclusive(catalog):
    from minishop.cart import Cart
    c = Cart()
    c.add(catalog["WID-1"], 5)  # exactly 50.00
    assert c.subtotal() == Decimal("50.00")
    fixed = PricingEngine(discounts=[FixedDiscount("F5", 5, min_subtotal=50)])
    assert fixed.price(c, today=DAY).discount_total == Decimal("5.00")
    pct = PricingEngine(discounts=[PercentDiscount("P10", 10, min_subtotal=50)])
    assert pct.price(c, today=DAY).discount_total == Decimal("5.00")
    below = PricingEngine(discounts=[FixedDiscount("F5", 5, min_subtotal=50.01)])
    assert below.price(c, today=DAY).discount_total == Decimal("0.00")
'''

PROMPT = (
    "Support is flooded with complaints about coupons: customers say a coupon was rejected on the very day they "
    "were told it runs until, some loyalty members say their members-only coupon does not work, and others "
    "say a fixed-amount coupon gave them nothing although they spent exactly the advertised minimum. "
    "logs/app.log (request-tagged; logs/access.log has the HTTP side) covers the last weeks, and "
    "data/coupon_campaigns.csv lists the campaigns as marketing configured them. The logs also contain lots "
    "of legitimate coupon rejections (really expired, usage limits, non-members), so be careful. Find every "
    "cause and fix the code. Business rules: a coupon is usable from its start date through its end date "
    "inclusive; 'members only' means any loyalty tier (silver, gold and platinum), not just the top tiers; "
    "a minimum subtotal means a subtotal of at least that amount."
)


def register(api):
    crng = random.Random(202)
    coupons = []
    names = ["SPRING", "WELCOME", "VIP", "FLASH", "BACK", "MARCH", "BUNDLE", "LOYAL", "SAVE", "EXTRA"]
    for i in range(48):
        code = f"{crng.choice(names)}{crng.choice([5, 10, 15, 20, 25])}{chr(65 + i % 26)}"
        kind = crng.choice(["percent", "percent", "fixed"])
        start = date(2024, 2, 15) + timedelta(days=crng.randint(0, 25))
        end = start + timedelta(days=crng.randint(6, 40))
        coupons.append(dict(code=code, kind=kind, value=crng.choice([5, 10, 15, 20]),
                            start=start, end=end, members=crng.random() < 0.3,
                            minsub=crng.choice([0, 0, 25, 50, 75, 100]),
                            max_uses=crng.choice(["", "", "500", "250"])))
    seen = set()
    for c in coupons:
        while c["code"] in seen:
            c["code"] += "X"
        seen.add(c["code"])
    used = {c["code"]: 0 for c in coupons}

    def hook(ctx):
        rng = ctx.rng
        tier = rng.choice(hl.TIERS)
        today = ctx.t.date()
        c = rng.choice(coupons)
        gross = round(rng.uniform(15, 220), 2)
        if c["kind"] == "fixed" and c["minsub"] and rng.random() < 0.3:
            gross = float(c["minsub"])
        ctx.log("INFO ", f"auth: customer {ctx.cid} tier={tier}", -30)
        ctx.log("DEBUG", f"pricing: priced cart {ctx.cid} subtotal={gross:.2f} discounts=0 total={gross:.2f}", 15)
        if rng.random() < 0.35:
            ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} coupons=- total={gross:.2f}", 60)
            return
        code = c["code"]
        is_member = tier in ("gold", "platinum")  # as implemented
        reason = None
        if today < c["start"]:
            reason = f"not valid until {c['start']}"
        elif today >= c["end"]:
            reason = f"expired on {c['end']}"
        elif c["max_uses"] and used[code] >= int(c["max_uses"]):
            reason = "usage limit reached"
        elif c["members"] and not is_member:
            reason = "members only"
        if reason:
            ctx.log("WARN ", f"coupons: coupon {code} rejected: {reason}", 25)
            ctx.status = 422
            return
        used[code] += 1
        below = (c["kind"] == "fixed" and gross <= c["minsub"]) or (c["kind"] == "percent" and gross < c["minsub"])
        if below:
            ctx.log("INFO ", f"coupons: coupon {code} accepted but no discount applied "
                             f"(minimum subtotal {c['minsub']:.2f})", 25)
            ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} coupons={code} total={gross:.2f}", 60)
        else:
            ctx.log("INFO ", f"coupons: coupon {code} applied", 25)
            ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} coupons={code} "
                             f"total={gross * 0.9:.2f}", 60)

    app, acc, _ = hl.generate(202, hl.DAY0 - timedelta(days=14), 7000, hook, gap_ms=(20000, 600000),
                              checkout_share=0.18, order_start=40000)
    lines = ["code,type,value,valid_from,valid_until,members_only,min_subtotal,max_uses"]
    for c in coupons:
        lines.append(f"{c['code']},{c['kind']},{c['value']},{c['start']},{c['end']},"
                     f"{'yes' if c['members'] else 'no'},{c['minsub']:.2f},{c['max_uses']}")
    files = {
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "data/coupon_campaigns.csv": "\n".join(lines) + "\n",
        "minishop/pricing.py": api.patch(
            "minishop/pricing.py",
            ("if self.valid_until is not None and today > self.valid_until:",
             "if self.valid_until is not None and today >= self.valid_until:"),
            ("        if ctx.subtotal < self.min_subtotal or not lines:",
             "        if ctx.subtotal <= self.min_subtotal or not lines:")),
        "minishop/models.py": api.patch(
            "minishop/models.py",
            ('return self.tier in ("silver", "gold", "platinum")',
             'return self.tier in ("gold", "platinum")')),
    }
    api.add(
        "h02_coupon_rejections", "hard_diagnosis",
        "~2MB app.log + access.log + campaign CSV; 3 independent boundary/tier bugs across pricing.py and models.py, signal ~1% of lines",
        PROMPT, HIDDEN, files=files,
        solution=api.restore("minishop/pricing.py", "minishop/models.py"))

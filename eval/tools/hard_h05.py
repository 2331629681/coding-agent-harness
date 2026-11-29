"""h05: discount cap overshoot by a cent (diagnosis; evidence produced by running the real engine)."""
import os
import sys
from datetime import timedelta
from decimal import Decimal

import hard_logs as hl

HIDDEN = '''import random
from datetime import datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.config import Config
from minishop.inventory import Inventory
from minishop.models import Customer, Product
from minishop.orders import OrderService
from minishop.pricing import FixedDiscount, PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def capped_engine(cap, discounts):
    cfg = Config({"pricing": {"max_discount_percent": str(cap)}})
    return PricingEngine(config=cfg, discounts=discounts)


def cart_of(specs):
    c = Cart()
    for i, (price, qty) in enumerate(specs):
        c.add(Product(f"S{i}", f"Item {i}", price, "tools"), qty)
    return c


def check_invariants(res, subtotal, cap):
    limit = (subtotal * Decimal(cap) / 100).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
    total = sum((l.discount for l in res.lines), Decimal("0.00"))
    assert total == res.discount_total
    assert total <= limit
    for l in res.lines:
        assert Decimal("0.00") <= l.discount <= l.gross, (l.sku, l.discount, l.gross)
    assert res.total == subtotal - total


def test_cap_is_exact_and_lines_stay_in_range():
    eng = capped_engine(50, [PercentDiscount("P30", 30), FixedDiscount("F2", 2)])
    cart = cart_of([("1.00", 2), ("1.00", 2), ("0.01", 1)])
    res = eng.price(cart)
    assert cart.subtotal() == Decimal("4.01")
    assert res.discount_total == Decimal("2.01")
    assert res.warnings
    check_invariants(res, cart.subtotal(), 50)


def test_cap_property_many_random_carts():
    rng = random.Random(77)
    prices = ["0.01", "0.05", "0.10", "0.99", "1.99", "3.33", "9.99", "24.99"]
    capped = 0
    for _ in range(600):
        specs = [(rng.choice(prices), rng.randint(1, 5)) for _ in range(rng.randint(2, 5))]
        cap = rng.choice([10, 25, 33, 40, 50])
        eng = capped_engine(cap, [PercentDiscount("A", rng.choice([30, 50, 60, 80])),
                                  FixedDiscount("F", rng.choice([1, 2, 5]))])
        cart = cart_of(specs)
        res = eng.price(cart)
        if res.warnings:
            capped += 1
            limit = (cart.subtotal() * Decimal(cap) / 100).quantize(Decimal("0.01"), rounding="ROUND_HALF_UP")
            assert res.discount_total == limit
        check_invariants(res, cart.subtotal(), cap)
    assert capped > 50


def test_uncapped_orders_unchanged():
    eng = capped_engine(50, [PercentDiscount("P10", 10)])
    cart = cart_of([("10.00", 2), ("0.01", 1)])
    res = eng.price(cart)
    assert not res.warnings
    assert res.discount_total == Decimal("2.00")


def test_cap_through_order_service(customer):
    inv = Inventory()
    for i in range(3):
        inv.set_stock(f"S{i}", 100)
    cfg = Config({"pricing": {"max_discount_percent": "50"}})
    eng = PricingEngine(config=cfg, discounts=[PercentDiscount("P30", 30), FixedDiscount("F2", 2)])
    svc = OrderService(eng, TaxCalculator(), ShippingCalculator(), inv)
    order = svc.create_order(customer, cart_of([("1.00", 2), ("1.00", 2), ("0.01", 1)]), NOW)
    assert order.discount_total == Decimal("2.01")
    for line in order.lines:
        assert Decimal("0.00") <= line.discount <= line.gross
        assert line.net >= 0
    assert order.subtotal - order.discount_total == Decimal("2.00")


def test_non_stacking_mode_also_capped():
    cfg = Config({"pricing": {"max_discount_percent": "10", "stack_discounts": "false"}})
    eng = PricingEngine(config=cfg, discounts=[PercentDiscount("P80", 80), FixedDiscount("F2", 2)])
    cart = cart_of([("1.00", 2), ("1.00", 2), ("0.01", 1)])
    res = eng.price(cart)
    check_invariants(res, cart.subtotal(), 10)
    assert res.discount_total == Decimal("0.40")
'''

PROMPT = (
    "Our margin dashboard flags a few orders every week whose total discount is a cent above the configured "
    "maximum (production caps total discounts at 35% of the order subtotal), and the ledger sometimes shows an "
    "order line that is discounted by more than the line is worth (negative net). logs/app.log is the pricing/"
    "checkout log of the last weeks (request-tagged; logs/access.log has the HTTP side), data/orders_export.csv is "
    "the order export finance uses. Discount capping is frequent and normally fine, so the log is full of "
    "capping lines; only a handful of orders are wrong. Find out which orders are affected and why, and fix the "
    "code. Required behaviour: when the cap applies, the order's total discount must equal the cap amount "
    "exactly (the percentage of the subtotal rounded half-up to cents), every line's discount must stay "
    "between 0 and the line's gross amount, and the sum of the line discounts must equal the reported "
    "discount total. Orders whose discounts are under the cap are not touched."
)


def register(api):
    base = os.path.join(api.EVAL, "base_repo")
    sys.path.insert(0, base)
    for name in [n for n in sys.modules if n == "minishop" or n.startswith("minishop.")]:
        del sys.modules[name]
    from minishop.cart import Cart
    from minishop.config import Config
    from minishop.models import Customer, Product
    from minishop.pricing import FixedDiscount, LoyaltyDiscount, PercentDiscount, PricingEngine, percent_of
    sys.path.remove(base)

    catalog = []
    import random
    prng = random.Random(505)
    for i in range(36):
        p = prng.choice(["0.01", "0.01", "0.02", "0.03", "0.05", "0.05", "0.10", "0.10", "0.25", "0.99", "1.49", "1.99", "2.99", "4.99",
                         "7.50", "9.99", "14.99", "24.99", "39.00"])
        catalog.append(Product(f"SKU-{i + 1:02d}", f"Item {i + 1}", p,
                               prng.choice(["tools", "books", "clothing", "groceries"])))
    cfg = Config({"pricing": {"max_discount_percent": "35"}})
    engine = PricingEngine(config=cfg, discounts=[
        PercentDiscount("SPRING", 20), FixedDiscount("FIVE", 5), LoyaltyDiscount()])
    rows = []

    def hook(ctx):
        rng = ctx.rng
        cart = Cart()
        for p in rng.sample(catalog, rng.randint(2, 6)):
            cart.add(p, rng.randint(1, 6))
        tier = rng.choice(hl.TIERS)
        cust = Customer(ctx.cid, "n", "e@x", tier)
        res = engine.price(cart, customer=cust)
        sub = cart.subtotal()
        ctx.log("DEBUG", f"pricing: priced cart {ctx.cid} subtotal={sub} discounts={len(res.applied)} total={res.total}", 20)
        capped = bool(res.warnings)
        if capped:
            ctx.log("WARN ", f"pricing: discount capped at 35% order={ctx.order_id} subtotal={sub} "
                             f"discount={res.discount_total}", 30)
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} "
                         f"subtotal={sub} discount={res.discount_total}", 40)
        ctx.access_extra = f" order={ctx.order_id}"
        cap = percent_of(sub, Decimal(35))
        bad = res.discount_total > cap or any(l.discount > l.gross for l in res.lines)
        iso = ctx.t.strftime("%Y-%m-%dT%H:%M:%S+00:00")
        for l in res.lines:
            rows.append(f"{ctx.order_id},{ctx.cid},{iso},paid,{rng.choice(['CA', 'NY', 'TX', 'WA'])},{l.sku},"
                        f"{l.name},{l.quantity},{l.unit_price},{l.category},{l.discount},0.00")
        if bad:
            ctx.log("WARN ", f"ledger: order {ctx.order_id} discount {res.discount_total} exceeds cap {cap}",
                    3 * 3600 * 1000)

    app, acc, _ = hl.generate(505, hl.DAY0 + timedelta(days=90), 6500, hook, gap_ms=(2000, 30000),
                              checkout_share=0.45, order_start=120000)
    hdr = "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax"
    files = {
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "data/orders_export.csv": hdr + "\n" + "\n".join(rows) + "\n",
    }
    api.add(
        "h05_discount_cap_cents", "hard_diagnosis",
        "~2MB logs full of benign cap lines + 1MB export; a rare 1-cent overshoot in an allocation routine; needs a data script then code reasoning",
        PROMPT, HIDDEN, files=files,
        solution={"minishop/pricing.py": SOLUTION_PRICING(api)})


def SOLUTION_PRICING(api):
    return api.patch(
        "minishop/pricing.py",
        ('''        warnings.append(f"discount capped at {self.max_discount_percent}%")
        scaled = []
        for line in lines:
            scaled.append(to_money(line.discount * cap / total))
        diff = cap - sum(scaled, ZERO)
        if scaled:
            scaled[-1] += diff
        for line, new in zip(lines, scaled):
            line.discount = max(new, ZERO)
''', '''        warnings.append(f"discount capped at {self.max_discount_percent}%")
        # exact proportional shares (largest remainder), never beyond a line's own discount
        exact = [line.discount * cap / total for line in lines]
        scaled = [min(s.quantize(Decimal("0.01"), rounding="ROUND_FLOOR"), line.discount)
                  for s, line in zip(exact, lines)]
        diff = cap - sum(scaled, ZERO)
        order = sorted(range(len(lines)), key=lambda i: exact[i] - scaled[i], reverse=True)
        cent = Decimal("0.01")
        while diff > 0:
            progressed = False
            for i in order:
                if diff <= 0:
                    break
                if scaled[i] + cent <= lines[i].discount:
                    scaled[i] += cent
                    diff -= cent
                    progressed = True
            if not progressed:
                break
        for line, new in zip(lines, scaled):
            line.discount = new
'''))

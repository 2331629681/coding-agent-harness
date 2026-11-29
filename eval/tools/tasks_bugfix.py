from framework import add, bug, patch, base_text


def build():
    # ---------------------------------------------------------------- t01
    bug(
        "t01_discount_rounding", "bugfix",
        "symptom only; money helpers are used by pricing, tax, reports",
        "A customer reported that a 15% discount on a single $19.99 T-Shirt shows -$2.99 in the cart, "
        "but 15% of 19.99 is 2.9985 and the shop rounds half-up to cents everywhere, so the discount "
        "should be $3.00. Find the cause in the code and fix it. Percentage discounts must round "
        "half-up to the cent.",
        '''from decimal import Decimal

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
''',
        "minishop/money.py",
        "from decimal import Decimal, ROUND_HALF_UP, InvalidOperation",
        "from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP, InvalidOperation",
        "    return to_money(Decimal(amount) * Decimal(str(percent)) / Decimal(100))",
        "    return (Decimal(amount) * Decimal(str(percent)) / Decimal(100)).quantize(CENT, rounding=ROUND_DOWN)",
    )

    # ---------------------------------------------------------------- t02
    bug(
        "t02_cart_merge_alias", "bugfix",
        "symptom only; aliasing bug hides in cart merge",
        "Users report that after a guest cart is merged into their logged-in cart, changing quantities "
        "in the merged cart also changes the guest cart object that the session still holds. "
        "After the fix, merging must leave the source cart completely independent of the target cart "
        "(later changes to either cart must not affect the other).",
        '''from minishop.cart import Cart


def test_merge_does_not_alias(catalog):
    guest = Cart()
    guest.add(catalog["GAD-2"], 1)
    user = Cart()
    user.add(catalog["WID-1"], 1)
    user.merge(guest)
    assert user.get("GAD-2").quantity == 1
    user.add(catalog["GAD-2"], 2)
    assert user.get("GAD-2").quantity == 3
    assert guest.get("GAD-2").quantity == 1
    user.set_quantity("GAD-2", 9)
    assert guest.get("GAD-2").quantity == 1
    guest.set_quantity("GAD-2", 4)
    assert user.get("GAD-2").quantity == 9


def test_merge_sums_existing(catalog):
    a = Cart()
    a.add(catalog["WID-1"], 2)
    b = Cart()
    b.add(catalog["WID-1"], 3)
    a.merge(b)
    assert a.get("WID-1").quantity == 5
    assert b.get("WID-1").quantity == 3
''',
        "minishop/cart.py",
        "                self._items[item.sku] = CartItem(**item.__dict__)",
        "                self._items[item.sku] = item",
    )

    # ---------------------------------------------------------------- t03
    bug(
        "t03_price_book_boundary", "bugfix",
        "symptom only; boundary of time-versioned lookup",
        "Merchandising says that when a price change is scheduled for a given date, the old price is "
        "still shown on that very date and the new price only appears the day after. A price "
        "effective on date D must apply on D itself (and until the next scheduled change). "
        "Fix the lookup in the price book.",
        '''from datetime import date
from decimal import Decimal

import pytest

from minishop.errors import ValidationError
from minishop.pricing import PriceBook


def make():
    pb = PriceBook()
    pb.set_price("A", "10.00", date(2024, 1, 1))
    pb.set_price("A", "12.00", date(2024, 3, 1))
    return pb


def test_effective_on_exact_date():
    pb = make()
    assert pb.price_on("A", date(2024, 3, 1)) == Decimal("12.00")
    assert pb.price_on("A", date(2024, 1, 1)) == Decimal("10.00")


def test_between_and_after():
    pb = make()
    assert pb.price_on("A", date(2024, 2, 29)) == Decimal("10.00")
    assert pb.price_on("A", date(2030, 1, 1)) == Decimal("12.00")


def test_before_first_price_raises():
    with pytest.raises(ValidationError):
        make().price_on("A", date(2023, 12, 31))
''',
        "minishop/pricing.py",
        "        idx = bisect.bisect_right(dates, day)",
        "        idx = bisect.bisect_left(dates, day)",
    )

    # ---------------------------------------------------------------- t04
    bug(
        "t04_engine_shared_discounts", "bugfix",
        "symptom only; mutable default argument",
        "In our test runs we noticed that after one PricingEngine instance gets an extra discount via "
        "add_discount(), other PricingEngine instances created later (without any discounts) also "
        "apply that discount. Engines must never share discount lists with each other or mutate a "
        "list passed in by the caller. Find and fix the cause.",
        '''from datetime import date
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
''',
        "minishop/pricing.py",
        "    def __init__(self, config=None, discounts=None, registry=None):",
        "    def __init__(self, config=None, discounts=[], registry=None):",
        "        self.discounts = list(discounts or [])",
        "        self.discounts = discounts",
    )

    # ---------------------------------------------------------------- t05
    bug(
        "t05_flash_sale_end", "bugfix",
        "symptom only; half-open time window",
        "Support says the 'FLASH' sale is still being applied to orders placed at exactly the minute "
        "the sale is advertised to end (e.g. a sale running 09:00 to 17:00 still discounts an order "
        "timestamped 17:00:00). A flash sale must be active from its start (inclusive) up to but not "
        "including its end. Fix it.",
        '''from datetime import datetime
from decimal import Decimal

from minishop.pricing import FlashSale, PricingEngine

START = datetime(2024, 5, 10, 9, 0)
END = datetime(2024, 5, 10, 17, 0)


def test_window_edges():
    sale = FlashSale("FLASH", 10, START, END)
    assert sale.is_active(START) is True
    assert sale.is_active(datetime(2024, 5, 10, 16, 59, 59)) is True
    assert sale.is_active(END) is False
    assert sale.is_active(datetime(2024, 5, 10, 8, 59, 59)) is False
    assert sale.is_active(None) is False


def test_engine_respects_end(cart):
    eng = PricingEngine(discounts=[FlashSale("FLASH", 10, START, END)])
    assert eng.price(cart, now=END).discount_total == Decimal("0.00")
    assert eng.price(cart, now=START).discount_total == Decimal("6.10")
''',
        "minishop/pricing.py",
        "        return self.start <= now < self.end",
        "        return self.start <= now <= self.end",
    )

    # ---------------------------------------------------------------- t06
    bug(
        "t06_top_products_ties", "bugfix",
        "symptom only; sort stability / tie-breaking in report helpers",
        "Two exports of the same sales data produced the 'top products' table with tied products in "
        "different orders (it depends on the order the orders were loaded). The ranking must be "
        "deterministic: highest value first, and when values are tied, SKUs in ascending alphabetical "
        "order. This applies to ranking by revenue and by units, and to the generic ranking helper "
        "used by the reports.",
        '''from decimal import Decimal

from minishop.reports import SalesReport, top_n
from tests.conftest import make_order, utc


def orders(order):
    base = {
        "A": make_order("OA", "C1", utc(2024, 3, 1), [("AAA", 2, "5.00", "x")]),
        "B": make_order("OB", "C2", utc(2024, 3, 2), [("BBB", 2, "5.00", "x")]),
        "C": make_order("OC", "C3", utc(2024, 3, 3), [("CCC", 2, "5.00", "x")]),
        "D": make_order("OD", "C4", utc(2024, 3, 4), [("DDD", 1, "5.00", "x")]),
    }
    return [base[k] for k in order]


def test_ties_alphabetical_for_any_load_order():
    for order in ("CBAD", "ABCD", "DCBA", "BDCA"):
        r = SalesReport(orders(order))
        assert [s for s, _ in r.top_products(3, "units")] == ["AAA", "BBB", "CCC"]
        assert [s for s, _ in r.top_products(3, "revenue")] == ["AAA", "BBB", "CCC"]
        assert r.top_products(4, "units")[-1] == ("DDD", 1)


def test_top_n_directions():
    data = {"b": 3, "a": 3, "c": 3, "d": 1}
    assert top_n(data, 3) == [("a", 3), ("b", 3), ("c", 3)]
    assert top_n({"b": 1, "a": 1, "c": 0}, 2, reverse=False) == [("c", 0), ("a", 1)]
''',
        "minishop/reports.py",
        '''    items = sorted(mapping.items(), key=lambda kv: (kv[1], kv[0]), reverse=reverse)
    if not reverse:
        return items[:n]
    # for descending values keep keys ascending among equal values
    items.sort(key=lambda kv: kv[0])
    items.sort(key=lambda kv: kv[1], reverse=True)
    return items[:n]''',
        '''    items = sorted(mapping.items(), key=lambda kv: kv[1], reverse=reverse)
    return items[:n]''',
    )

    # ---------------------------------------------------------------- t07
    bug(
        "t07_quarter_edge", "bugfix",
        "symptom only; quarter boundary arithmetic used by quarterly report",
        "The quarterly revenue report lists a 'Q5' bucket for December orders, and orders from the "
        "last month of every quarter (March, June, September) are counted in the following quarter. "
        "Quarters are the usual calendar ones (Jan-Mar = 1, Apr-Jun = 2, Jul-Sep = 3, Oct-Dec = 4). "
        "Fix the bug.",
        '''from datetime import date
from decimal import Decimal

from minishop.dates import quarter_of
from minishop.reports import SalesReport
from tests.conftest import make_order, utc


def test_quarter_of_every_month():
    expected = [1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4]
    assert [quarter_of(date(2024, m, 1)) for m in range(1, 13)] == expected
    assert quarter_of(date(2024, 3, 31)) == 1
    assert quarter_of(date(2024, 12, 31)) == 4


def test_revenue_by_quarter():
    orders = [
        make_order("O1", "C1", utc(2024, 3, 31), [("A", 1, "10.00", "x")]),
        make_order("O2", "C1", utc(2024, 4, 1), [("A", 1, "20.00", "x")]),
        make_order("O3", "C1", utc(2024, 12, 15), [("A", 1, "30.00", "x")]),
    ]
    q = SalesReport(orders).revenue_by_quarter()
    assert q == {(2024, 1): Decimal("10.00"), (2024, 2): Decimal("20.00"), (2024, 4): Decimal("30.00")}
''',
        "minishop/dates.py",
        "    return (d.month - 1) // 3 + 1",
        "    return d.month // 3 + 1",
    )

    # ---------------------------------------------------------------- t08
    bug(
        "t08_coupon_dup_case", "bugfix",
        "symptom only; key normalisation in coupon handling",
        "A customer typed the same coupon twice, once as 'welcome10' and once as 'WELCOME10', and got "
        "the discount applied twice (and the coupon's usage counter went up by two). Coupon codes are "
        "case-insensitive everywhere else, and a duplicate in one request must be ignored with a "
        "warning that contains the word 'duplicate' and the coupon redeemed only once. Fix it.",
        '''from datetime import date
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
''',
        "minishop/pricing.py",
        "            key = code.strip().upper()\n            if key in seen:",
        "            key = code.strip()\n            if key in seen:",
    )

    # ---------------------------------------------------------------- t09 (latent bug in base)
    add(
        "t09_float_weight_shipping", "bugfix",
        "symptom only; float accumulation across cart and shipping modules",
        "A customer with 30 different pen-cap items in the cart, each weighing exactly 0.1 kg "
        "(3 kg total), is quoted shipping for 4 kg instead of 3 kg. Shipping is billed per started "
        "kilogram, so exactly 3 kg must be billed as 3 kg. Find the cause and fix it. "
        "(Example: region CA, 3 kg, subtotal below the free-shipping threshold, standard method, "
        "no handling fee -> base 4.00 + 2 x 0.80 = 5.60.)",
        '''from decimal import Decimal

from minishop.cart import Cart
from minishop.models import Product
from minishop.shipping import ShippingCalculator


def thirty_items():
    c = Cart()
    for i in range(30):
        c.add(Product(f"CAP-{i}", f"Cap {i}", "1.00", "office", 0.1), 1)
    return c


def test_quote_three_kg():
    cart = thirty_items()
    calc = ShippingCalculator(free_threshold="100", handling_fee="0")
    assert calc.quote("CA", cart.total_weight(), cart.subtotal()) == Decimal("5.60")


def test_real_extra_weight_still_rounds_up():
    calc = ShippingCalculator(free_threshold="100", handling_fee="0")
    assert calc.quote("CA", 3.01, Decimal("10")) == Decimal("6.40")
    assert calc.quote("CA", 0.2, Decimal("10")) == Decimal("4.00")
''',
        solution={
            "minishop/shipping.py": patch(
                "minishop/shipping.py",
                ("        return max(1, math.ceil(weight_kg))", "        return max(1, math.ceil(round(weight_kg, 6)))"),
            )
        },
    )

    # ---------------------------------------------------------------- t10
    bug(
        "t10_moving_average_window", "bugfix",
        "symptom only; off-by-one in statistics helper used by dashboard",
        "The dashboard's 7-day moving average looks over-smoothed. Checking by hand, each point seems "
        "to average 8 days instead of 7. A trailing moving average with window w must average the "
        "current value and the previous w-1 values (fewer at the start of the series). Fix it.",
        '''from datetime import date
from decimal import Decimal

from minishop.reports import SalesReport, moving_average
from tests.conftest import make_order, utc


def test_windows():
    assert moving_average([1, 2, 3, 4, 5], 3) == [1.0, 1.5, 2.0, 3.0, 4.0]
    assert moving_average([4, 8], 1) == [4.0, 8.0]
    assert moving_average([2, 4, 6], 10) == [2.0, 3.0, 4.0]


def test_daily_moving_average():
    orders = [
        make_order("O1", "C1", utc(2024, 3, 1), [("A", 1, "10.00", "x")]),
        make_order("O2", "C1", utc(2024, 3, 2), [("A", 1, "20.00", "x")]),
        make_order("O3", "C1", utc(2024, 3, 3), [("A", 1, "60.00", "x")]),
    ]
    r = SalesReport(orders)
    out = r.daily_moving_average(window=2)
    assert [round(v, 2) for _, v in out] == [10.0, 15.0, 40.0]
''',
        "minishop/reports.py",
        "        start = max(0, i - window + 1)",
        "        start = max(0, i - window)",
    )

    # ---------------------------------------------------------------- t11
    bug(
        "t11_human_size_boundary", "bugfix",
        "symptom only; unit boundary in text helper",
        "The log viewer shows files of exactly 1 KB as '1024 B' and files of exactly 1 MB as "
        "'1024.0 KB'. Sizes of exactly 1024 of a unit must be shown in the next unit "
        "('1.0 KB', '1.0 MB', '1.0 GB'), while 1023 bytes stays '1023 B'. Fix the helper.",
        '''from minishop.textutils import human_size


def test_boundaries():
    assert human_size(0) == "0 B"
    assert human_size(1023) == "1023 B"
    assert human_size(1024) == "1.0 KB"
    assert human_size(1536) == "1.5 KB"
    assert human_size(1024 * 1024 - 1) in ("1024.0 KB", "1023.999 KB", "1024.0 KB")
    assert human_size(1024 * 1024) == "1.0 MB"
    assert human_size(1024 ** 3) == "1.0 GB"
    assert human_size(5 * 1024 ** 3) == "5.0 GB"
''',
        "minishop/textutils.py",
        "        if size < 1024 or unit == units[-1]:",
        "        if size <= 1024 or unit == units[-1]:",
    )

    # ---------------------------------------------------------------- t12
    bug(
        "t12_refund_remaining", "bugfix",
        "symptom only; touches orders + models (totals) and refund bookkeeping",
        "Support issued a partial refund of $10.00 on an order, and then tried to refund the rest "
        "using the default 'refund everything remaining' action (no amount given). It failed with "
        "'refund exceeds order total'. Calling refund without an amount must refund exactly what "
        "has not yet been refunded, mark the order refunded once fully refunded, and a further "
        "refund must be rejected with ValidationError. Fix it.",
        '''from datetime import datetime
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
''',
        "minishop/orders.py",
        "        amount = remaining if amount is None else to_money(amount)",
        "        amount = order.total if amount is None else to_money(amount)",
    )

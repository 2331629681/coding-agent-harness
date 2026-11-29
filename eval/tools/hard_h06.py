"""h06: refund tracking across Order / OrderService / CSV / reports (long spec, feature)."""
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import hard_logs as hl
from hard_tasks_1 import m2

HIDDEN = '''import csv
import os
from datetime import datetime
from decimal import Decimal

import pytest

from minishop.csv_io import ORDER_COLUMNS, export_orders, import_orders
from minishop.errors import InvalidTransitionError, ValidationError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PricingEngine
from minishop.reports import SalesReport, render_summary
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)
D = Decimal


class Rec:
    def __init__(self):
        self.events = []

    def append(self, event, **fields):
        self.events.append((event, fields))


@pytest.fixture
def svc():
    inv = Inventory()
    for sku in ("WID-1", "BOK-3", "GAD-2"):
        inv.set_stock(sku, 500)
    return OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inv, event_log=Rec())


def paid_order(svc, cart, customer):
    order = svc.create_order(customer, cart, NOW)
    svc.mark_paid(order.id)
    return order


def test_new_order_has_no_refunds(svc, cart, customer):
    order = svc.create_order(customer, cart, NOW)
    assert order.refunded == D("0.00")
    assert order.net_total == order.total


def test_partial_refunds_accumulate_on_order(svc, cart, customer):
    order = paid_order(svc, cart, customer)
    total = order.total
    assert svc.refund(order.id, "10.00", reason="damaged") == D("10.00")
    assert order.refunded == D("10.00") and order.status == "paid"
    assert order.net_total == total - D("10.00")
    assert svc.refund(order.id, 5.5) == D("5.50")
    assert order.refunded == D("15.50")
    assert svc.refunded_amount(order.id) == D("15.50")
    assert svc.refund(order.id) == total - D("15.50")
    assert order.refunded == total and order.status == "refunded"
    assert order.net_total == D("0.00")


def test_refund_validation_leaves_state_untouched(svc, cart, customer):
    order = paid_order(svc, cart, customer)
    for bad in ("0", "-1.00"):
        with pytest.raises(ValidationError):
            svc.refund(order.id, bad)
    with pytest.raises(ValidationError):
        svc.refund(order.id, order.total + D("0.01"))
    with pytest.raises(ValidationError):
        svc.refund(order.id, "1.00", reason="changed my mind")
    assert order.refunded == D("0.00") and order.status == "paid"
    assert svc.refunded_amount(order.id) == D("0.00")
    assert not [e for e in svc.event_log.events if e[0] == "order_refund"]


@pytest.mark.parametrize("reason", ["damaged", "not_as_described", "late", "customer_request", "other"])
def test_all_reasons_accepted(svc, cart, customer, reason):
    order = paid_order(svc, cart, customer)
    svc.refund(order.id, "1.00", reason=reason)


def test_refund_only_for_paid_shipped_delivered(svc, cart, customer):
    pending = svc.create_order(customer, cart, NOW)
    with pytest.raises(InvalidTransitionError):
        svc.refund(pending.id, "1.00")
    cancelled = svc.create_order(customer, cart, NOW)
    svc.cancel(cancelled.id, NOW)
    with pytest.raises(InvalidTransitionError):
        svc.refund(cancelled.id)
    shipped = paid_order(svc, cart, customer)
    svc.ship(shipped.id)
    assert svc.refund(shipped.id, "2.00") == D("2.00")
    svc.deliver(shipped.id)
    assert svc.refund(shipped.id, "3.00") == D("3.00")
    assert shipped.refunded == D("5.00") and shipped.status == "delivered"
    done = paid_order(svc, cart, customer)
    svc.refund(done.id)
    with pytest.raises(InvalidTransitionError):
        svc.refund(done.id, "1.00")


def test_refund_events(svc, cart, customer):
    order = paid_order(svc, cart, customer)
    svc.refund(order.id, "10.00", reason="late")
    svc.refund(order.id, "4.00")
    refunds = [f for e, f in svc.event_log.events if e == "order_refund"]
    assert refunds[0] == {"order": order.id, "amount": "10.00", "reason": "late",
                          "remaining": str(order.total - D("10.00"))}
    assert refunds[1] == {"order": order.id, "amount": "4.00", "remaining": str(order.total - D("14.00"))}


def test_revenue_is_net_of_refunds(svc, cart, customer):
    a = paid_order(svc, cart, customer)
    b = paid_order(svc, cart, customer)
    svc.refund(a.id, "7.00")
    svc.refund(b.id)
    assert svc.revenue() == a.total - D("7.00")


def test_csv_roundtrip_with_refunds(svc, cart, customer):
    a = paid_order(svc, cart, customer)
    b = paid_order(svc, cart, customer)
    svc.refund(a.id, "7.25")
    svc.refund(b.id)
    assert "refunded" in ORDER_COLUMNS
    res = import_orders(export_orders(svc.all_orders()))
    assert res.ok
    got = {o.id: o for o in res.items}
    assert got[a.id].refunded == D("7.25") and got[a.id].status == "paid"
    assert got[b.id].refunded == b.total and got[b.id].status == "refunded"
    assert got[a.id].net_total == got[a.id].total - D("7.25")


def test_csv_legacy_and_bad_refunded(svc, cart, customer):
    order = paid_order(svc, cart, customer)
    text = export_orders([order])
    rows = [l.split(",") for l in text.strip().split("\\n")]
    idx = rows[0].index("refunded")
    legacy = "\\n".join(",".join(c for i, c in enumerate(r) if i != idx) for r in rows) + "\\n"
    res = import_orders(legacy)
    assert res.ok and res.items[0].refunded == D("0.00")
    for r in rows[1:]:
        r[idx] = "-3.00"
    bad = import_orders("\\n".join(",".join(r) for r in rows) + "\\n")
    assert len(bad.errors) == len(rows) - 1 and all("refunded" in e.message for e in bad.errors)
    assert bad.items == []


def test_report_net_revenue_and_summary(svc, cart, customer):
    a = paid_order(svc, cart, customer)
    b = paid_order(svc, cart, customer)
    c = paid_order(svc, cart, customer)
    d = svc.create_order(customer, cart, NOW)  # pending, ignored everywhere
    svc.refund(a.id, "10.00")
    svc.refund(b.id)
    rep = SalesReport(svc.all_orders())
    assert rep.total_revenue() == a.total + c.total
    assert rep.net_revenue() == a.total + c.total - D("10.00")
    s = rep.refund_summary()
    assert s["refunded_total"] == D("10.00") + b.total
    assert s["partial_orders"] == 1 and s["full_orders"] == 1
    assert s["refund_share"] == round(float((D("10.00") + b.total) / (a.total + b.total + c.total)), 4)
    text = render_summary(rep)
    lines = text.split("\\n")
    shipping_idx = [i for i, l in enumerate(lines) if l.startswith("Shipping:")][0]
    assert lines[shipping_idx + 1] == "Net revenue:   $" + f"{rep.net_revenue():,.2f}"
    assert lines[shipping_idx + 2] == "Refunded:      $" + f"{s['refunded_total']:,.2f}" + " (2 orders)"


def test_summary_unchanged_without_refunds_and_singular(svc, cart, customer):
    a = paid_order(svc, cart, customer)
    text = render_summary(SalesReport(svc.all_orders()))
    assert "Refunded" not in text and "Net revenue" not in text
    svc.refund(a.id, "1.00")
    text = render_summary(SalesReport(svc.all_orders()))
    assert text.endswith("(1 order)")
    empty = SalesReport([]).refund_summary()
    assert empty == {"refunded_total": D("0.00"), "partial_orders": 0, "full_orders": 0, "refund_share": 0.0}


def test_sample_export_aggregates():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "orders_refunds_sample.csv")
    totals, refunded, status = {}, {}, {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            oid = row["order_id"]
            line = D(row["unit_price"]) * int(row["quantity"]) - D(row["discount"]) + D(row["tax"])
            totals[oid] = totals.get(oid, D("0")) + line
            refunded[oid] = D(row["refunded"])
            status[oid] = row["status"]
    res = import_orders(path)
    assert res.ok
    rep = SalesReport(res.items)
    counted = [o for o in totals if status[o] in ("paid", "shipped", "delivered")]
    assert rep.total_revenue() == sum((totals[o] for o in counted), D("0"))
    assert rep.net_revenue() == sum((totals[o] - refunded[o] for o in counted), D("0"))
    inc = [o for o in totals if status[o] in ("paid", "shipped", "delivered", "refunded")]
    s = rep.refund_summary()
    assert s["refunded_total"] == sum((refunded[o] for o in inc), D("0"))
    assert s["full_orders"] == sum(1 for o in totals if status[o] == "refunded")
    assert s["partial_orders"] == sum(1 for o in inc if status[o] != "refunded" and 0 < refunded[o] < totals[o])
'''

PROMPT = (
    "Add proper refund tracking to minishop. Today refunds live only inside OrderService (a private dict), so "
    "orders, CSV exports and reports know nothing about them. Requirements:\n"
    "1. models.Order gets a `refunded` field (Decimal, default 0.00, after the existing fields) and a read-only "
    "property `net_total` = total - refunded.\n"
    "2. `OrderService.refund(order_id, amount=None, reason=None)`: only orders whose status is paid, shipped or "
    "delivered can be refunded (anything else, including pending, cancelled and refunded, raises "
    "InvalidTransitionError). `reason` may be None or one of damaged, not_as_described, late, customer_request, "
    "other; any other value raises ValidationError. amount=None refunds the whole remaining balance; amounts are "
    "rounded to cents, must be positive and must not exceed the remaining balance (ValidationError). A failed "
    "refund changes nothing and logs nothing. A successful refund adds to `order.refunded` (keep "
    "`refunded_amount()` consistent), moves the order to status refunded only when the refunded amount equals "
    "the order total (a partial refund leaves the status alone), writes an `order_refund` event with the fields "
    "order, amount (string), remaining (string, balance left after this refund) and, only when a reason was given, "
    "reason, and returns the refunded amount. `revenue()` subtracts `order.refunded` for the orders it counts.\n"
    "3. CSV: export_orders/import_orders gain a `refunded` column (listed in csv_io.ORDER_COLUMNS, repeated on every "
    "row of an order, the first row of an order wins on import). Files without the column still import with "
    "0.00. A negative or non-money `refunded` value makes that row a row error (the row is skipped) whose message mentions refunded.\n"
    "4. reports.SalesReport: `net_revenue()` = total_revenue() minus the refunded amounts of the counted orders; "
    "`refund_summary()` returns a dict with keys refunded_total (Decimal, sum of `refunded` over orders whose "
    "status is paid, shipped, delivered or refunded), partial_orders (those orders, excluding status refunded, "
    "with 0 < refunded < total), full_orders (orders with status refunded) and refund_share (float rounded to 4 "
    "places: refunded_total divided by the sum of order totals over the same set of orders; 0.0 if that sum is "
    "zero). An empty report yields Decimal('0.00'), 0, 0, 0.0.\n"
    "5. `render_summary` appends, directly after the Shipping line and only when refunded_total is greater than "
    "zero, two lines: `Net revenue:   {money}` and `Refunded:      {money} ({n})` where n is the number of orders "
    "with refunded > 0 written as '1 order' or 'N orders' (textutils.pluralize). Money is formatted like the other "
    "summary lines. Reports without refunds look exactly as before.\n"
    "data/orders_refunds_sample.csv is a realistic export with the new column; the CLI `report` command should "
    "work on it and show the new lines."
)


def register(api):
    rng = random.Random(606)
    prods = [("WID-1", "Widget", "10.00", "tools"), ("GAD-2", "Gadget", "24.99", "tools"),
             ("BOK-3", "Book", "15.50", "books"), ("TSH-4", "T-Shirt", "19.99", "clothing"),
             ("APL-5", "Apple Box", "8.25", "groceries")]
    t = datetime(2024, 1, 1, tzinfo=timezone.utc)
    hdr = ("order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,"
           "discount,tax,refunded")
    rows = [hdr]
    for n in range(3200):
        t += timedelta(minutes=rng.randint(3, 40))
        oid = f"O-{30000 + n}"
        lines = []
        total = Decimal("0")
        for sku, name, price, cat in rng.sample(prods, rng.randint(1, 4)):
            qty = rng.randint(1, 5)
            gross = Decimal(price) * qty
            disc = m2(gross * rng.choice([0, 0, 10, 20]) / 100)
            tax = m2((gross - disc) * Decimal("0.0725"))
            lines.append((sku, name, qty, price, cat, disc, tax))
            total += gross - disc + tax
        status = rng.choices(["paid", "shipped", "delivered", "cancelled", "pending", "refunded"],
                             [30, 20, 30, 6, 5, 9])[0]
        if status == "refunded":
            refunded = total
        elif status in ("paid", "shipped", "delivered") and rng.random() < 0.15:
            refunded = m2(total * Decimal(rng.randint(5, 90)) / 100)
        else:
            refunded = Decimal("0.00")
        for sku, name, qty, price, cat, disc, tax in lines:
            rows.append(f"{oid},C{rng.randint(1, 900):04d},{t.isoformat()},{status},{rng.choice(['CA', 'NY', 'TX'])},"
                        f"{sku},{name},{qty},{price},{cat},{disc},{tax},{m2(refunded)}")
    files = {"data/orders_refunds_sample.csv": "\n".join(rows) + "\n"}

    solution = {
        "minishop/models.py": api.patch(
            "minishop/models.py",
            ("    coupon_codes: List[str] = field(default_factory=list)\n\n    @property\n    def subtotal",
             "    coupon_codes: List[str] = field(default_factory=list)\n    refunded: Decimal = ZERO\n\n"
             "    @property\n    def subtotal"),
            ("    def item_count(self):\n        return sum(l.quantity for l in self.lines)",
             "    @property\n    def net_total(self):\n        return self.total - self.refunded\n\n"
             "    def item_count(self):\n        return sum(l.quantity for l in self.lines)")),
        "minishop/orders.py": api.patch(
            "minishop/orders.py",
            ('class OrderService:',
             'REFUNDABLE_STATUSES = ("paid", "shipped", "delivered")\n'
             'REFUND_REASONS = ("damaged", "not_as_described", "late", "customer_request", "other")\n\n\n'
             'class OrderService:'),
            ('''    def refund(self, order_id, amount=None):
        """Refund the full order or a partial amount; returns refunded amount."""
        order = self.get(order_id)
        already = self._refunds.get(order_id, ZERO)
        remaining = order.total - already
        amount = remaining if amount is None else to_money(amount)
        if amount <= 0:
            raise ValidationError("refund amount must be positive")
        if amount > remaining:
            raise ValidationError("refund exceeds order total")
        self._refunds[order_id] = already + amount
        if self._refunds[order_id] == order.total:
            self.transition(order_id, "refunded")
        self._log("order_refund", order=order_id, amount=str(amount))
        return amount''',
             '''    def refund(self, order_id, amount=None, reason=None):
        """Refund the full order or a partial amount; returns refunded amount."""
        order = self.get(order_id)
        if order.status not in REFUNDABLE_STATUSES:
            raise InvalidTransitionError(f"{order.id}: cannot refund an order that is {order.status}")
        if reason is not None and reason not in REFUND_REASONS:
            raise ValidationError(f"unknown refund reason {reason}")
        already = order.refunded
        remaining = order.total - already
        amount = remaining if amount is None else to_money(amount)
        if amount <= 0:
            raise ValidationError("refund amount must be positive")
        if amount > remaining:
            raise ValidationError("refund exceeds order total")
        order.refunded = already + amount
        self._refunds[order_id] = order.refunded
        if order.refunded == order.total:
            self.transition(order_id, "refunded")
        fields = {"order": order_id, "amount": str(amount), "remaining": str(order.total - order.refunded)}
        if reason is not None:
            fields["reason"] = reason
        self._log("order_refund", **fields)
        return amount'''),
            ('''                total += order.total - self._refunds.get(order.id, ZERO)''',
             '''                total += order.total - order.refunded''')),
        "minishop/csv_io.py": api.patch(
            "minishop/csv_io.py",
            ('    "sku", "name", "quantity", "unit_price", "category", "discount", "tax",\n]',
             '    "sku", "name", "quantity", "unit_price", "category", "discount", "tax", "refunded",\n]'),
            ('            created = parse_datetime(_require(row, "created_at"))\n',
             '            created = parse_datetime(_require(row, "created_at"))\n'
             '            refunded = parse_money(row.get("refunded") or "0")\n'
             '            if refunded < 0:\n'
             '                raise ValidationError("refunded cannot be negative")\n'),
            ('                region=row.get("region") or "CA",\n            )',
             '                region=row.get("region") or "CA",\n                refunded=refunded,\n            )'),
            ('                    f"{line.tax:.2f}",\n                ]',
             '                    f"{line.tax:.2f}",\n                    f"{o.refunded:.2f}",\n                ]')),
        "minishop/reports.py": api.patch(
            "minishop/reports.py",
            ("from .textutils import pad_table", "from .textutils import pad_table, pluralize"),
            ('''    def total_units(self):''',
             '''    def net_revenue(self):
        return self.total_revenue() - sum((o.refunded for o in self.orders), ZERO)

    def refund_summary(self):
        rated = [o for o in self.all_orders
                 if o.status in ("paid", "shipped", "delivered", "refunded")]
        refunded_total = sum((o.refunded for o in rated), ZERO)
        base = sum((o.total for o in rated), ZERO)
        return {
            "refunded_total": refunded_total,
            "partial_orders": sum(1 for o in rated if o.status != "refunded" and 0 < o.refunded < o.total),
            "full_orders": sum(1 for o in rated if o.status == "refunded"),
            "refund_share": round(float(refunded_total / base), 4) if base else 0.0,
        }

    def total_units(self):'''),
            ('''    lines.append(f"Shipping:      {format_money(ship['total'], symbol)}")
''',
             '''    lines.append(f"Shipping:      {format_money(ship['total'], symbol)}")
    refunds = report.refund_summary()
    if refunds["refunded_total"] > 0:
        refunded_orders = sum(1 for o in report.all_orders if o.refunded > 0)
        lines.append(f"Net revenue:   {format_money(report.net_revenue(), symbol)}")
        lines.append(f"Refunded:      {format_money(refunds['refunded_total'], symbol)} "
                     f"({pluralize(refunded_orders, 'order')})")
''')),
    }
    api.add(
        "h06_refund_tracking", "hard_feature",
        "Long 5-part spec with many precise edge cases (error types, event fields, formats) across models/orders/csv_io/reports; 800KB sample export",
        PROMPT, HIDDEN, files=files, solution=solution)

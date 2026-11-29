"""h03: EU tax-inclusive totals (multimodule: models / tax / csv_io / orders / reports)."""
import math
import random
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

import hard_logs as hl
from hard_tasks_1 import m2, ship_quote

PRODUCTS = {
    "WID-1": ("Widget", "10.00", "tools", True),
    "GAD-2": ("Gadget", "24.99", "tools", True),
    "BOK-3": ("Book", "15.50", "books", False),
    "TSH-4": ("T-Shirt", "19.99", "clothing", True),
    "APL-5": ("Apple Box", "8.25", "groceries", True),
}
WEIGHT = {"WID-1": 0.5, "GAD-2": 1.2, "BOK-3": 0.4, "TSH-4": 0.3, "APL-5": 2.0}
RATE = {"CA": "7.25", "NY": "8.875", "TX": "6.25", "WA": "6.5", "OR": "0", "EU": "20"}
EXEMPT = {"NY": {"clothing"}, "TX": {"groceries"}, "CA": {"groceries"}}

HIDDEN = '''from datetime import datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.csv_io import ORDER_COLUMNS, export_orders, import_orders
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PercentDiscount, PricingEngine
from minishop.reports import SalesReport
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def service(discounts=()):
    inv = Inventory()
    for sku in ("WID-1", "BOK-3", "GAD-2", "TSH-4", "APL-5"):
        inv.set_stock(sku, 500)
    return OrderService(PricingEngine(discounts=list(discounts)), TaxCalculator(),
                        ShippingCalculator(), inv)


def test_eu_customer_pays_goods_plus_shipping_only(cart, customer):
    svc = service()
    order = svc.create_order(customer, cart, NOW, region="EU")
    # widgets 30.00 are taxable (VAT 20% included = 5.00), books 31.00 are not taxable
    assert order.tax_total == Decimal("5.00")
    assert order.subtotal == Decimal("61.00")
    # 2.3 kg -> 3 kg billed in the intl zone: 15.00 + 2 * 3.50
    assert order.shipping == Decimal("22.00")
    assert order.total == Decimal("83.00")


def test_non_inclusive_regions_still_add_tax(cart, customer):
    svc = service()
    order = svc.create_order(customer, cart, NOW, region="CA")
    assert order.tax_total == Decimal("2.18")
    assert order.total == Decimal("61.00") + Decimal("2.18") + order.shipping


def test_eu_discount_total(cart, customer):
    svc = service([PercentDiscount("TEN", 10)])
    order = svc.create_order(customer, cart, NOW, region="EU")
    # net after 10%: widgets 27.00 (VAT inside: 4.50), books 27.90 -> goods 54.90
    assert order.tax_total == Decimal("4.50")
    assert order.total == Decimal("54.90") + order.shipping


def test_eu_refund_is_amount_paid(cart, customer):
    svc = service()
    order = svc.create_order(customer, cart, NOW, region="EU")
    svc.mark_paid(order.id)
    assert svc.refund(order.id, "20.00") == Decimal("20.00")
    assert svc.refund(order.id) == Decimal("63.00")
    assert order.status == "refunded"
    assert svc.revenue(statuses=("refunded",)) == Decimal("0.00")


def test_eu_revenue_report(cart, customer):
    svc = service()
    o1 = svc.create_order(customer, cart, NOW, region="EU")
    o2 = svc.create_order(customer, cart, NOW, region="EU")
    svc.mark_paid(o1.id)
    svc.mark_paid(o2.id)
    rep = SalesReport(svc.all_orders())
    assert rep.total_revenue() == Decimal("166.00")
    assert rep.tax_summary() == {"EU": Decimal("10.00")}
    assert rep.shipping_summary()["total"] == Decimal("44.00")


def test_csv_roundtrip_keeps_totals(cart, customer, catalog):
    svc = service([PercentDiscount("TEN", 10)])
    c2 = Cart()
    c2.add(catalog["GAD-2"], 2)
    originals = [
        svc.create_order(customer, cart, NOW, region="EU"),
        svc.create_order(customer, cart, NOW, region="CA"),
        svc.create_order(customer, c2, NOW, region="NY", method="express"),
        svc.create_order(customer, c2, NOW, region="EU", method="express"),
    ]
    assert "shipping" in ORDER_COLUMNS
    result = import_orders(export_orders(originals))
    assert result.ok
    assert len(result.items) == len(originals)
    for want, got in zip(originals, result.items):
        assert got.id == want.id and got.region == want.region
        assert got.shipping == want.shipping
        assert got.tax_total == want.tax_total
        assert got.total == want.total
    rep_a = SalesReport([o for o in originals if True], statuses=("pending",))
    rep_b = SalesReport(result.items, statuses=("pending",))
    assert rep_a.total_revenue() == rep_b.total_revenue()
    assert rep_a.shipping_summary() == rep_b.shipping_summary()


def test_legacy_csv_without_shipping_column(cart, customer):
    svc = service()
    order = svc.create_order(customer, cart, NOW, region="CA")
    text = export_orders([order])
    rows = [l.split(",") for l in text.strip().split("\\n")]
    idx = rows[0].index("shipping")
    legacy = "\\n".join(",".join(c for i, c in enumerate(r) if i != idx) for r in rows) + "\\n"
    result = import_orders(legacy)
    assert result.ok
    assert result.items[0].shipping == Decimal("0.00")
    assert result.items[0].tax_total == order.tax_total
'''

PROMPT = (
    "Our payment gateway keeps capturing less money than the shop says it charged for orders shipped to the EU, "
    "and finance also cannot reproduce the revenue figures when they re-import an exported orders CSV into the "
    "report tool: the totals of the re-imported orders differ from the live ones. logs/app.log (request-tagged) "
    "and logs/access.log cover two weeks, data/gateway_settlements.csv is the gateway's settlement export "
    "(what was really captured per order), and data/orders_export_week10.csv is one of the CSV exports that "
    "finance imports. The logs contain many unrelated warnings. Find the causes and fix the code. Required "
    "behaviour: in tax-inclusive regions (currently only EU) prices already contain VAT, so the customer pays "
    "goods minus discounts plus shipping and the order's tax_total only reports the VAT portion contained in "
    "the goods; in all other regions tax is added on top as today. This must hold everywhere an order total is "
    "used (creating orders, refunds, revenue reports, orders loaded from CSV). Exporting orders to CSV and "
    "importing them again must reproduce each order's shipping, tax_total and total exactly, while CSV files "
    "written by older versions (without a shipping column) must still import, with shipping 0.00."
)


def tax_for(region, category, taxable, net):
    if not taxable or category in EXEMPT.get(region, ()):
        return m2(0)
    rate = Decimal(RATE[region])
    if region == "EU":
        return m2(net - net / (1 + rate / 100))
    return m2(net * rate / 100)


def register(api):
    settle = []
    export_rows = []

    def hook(ctx):
        rng = ctx.rng
        region = rng.choice(hl.REGIONS)
        skus = rng.sample(sorted(PRODUCTS), rng.randint(1, 3))
        disc_pct = rng.choice([0, 0, 0, 10, 20])
        lines = []
        weight = 0.0
        goods = Decimal("0")
        tax = Decimal("0")
        for sku in skus:
            qty = rng.randint(1, 4)
            name, price, cat, taxable = PRODUCTS[sku]
            gross = Decimal(price) * qty
            disc = m2(gross * disc_pct / 100)
            net = gross - disc
            t = tax_for(region, cat, taxable, net)
            lines.append((sku, name, qty, price, cat, disc, t))
            weight += WEIGHT[sku] * qty
            goods += net
            tax += t
        ship = ship_quote(region, weight, goods, "standard", Decimal("0"))
        eu_taxable = region == "EU" and tax > 0
        paid = goods + ship + (tax if region != "EU" else 0)
        app_total = goods + ship + tax
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} region={region} "
                         f"lines={len(lines)} total={app_total}", 40)
        ctx.access_extra = f" order={ctx.order_id}"
        late = 3600 * 1000 + rng.randint(0, 3600 * 1000)
        status = rng.choice(["paid", "paid", "paid", "shipped", "delivered"])
        iso = ctx.t.strftime("%Y-%m-%dT%H:%M:%S+00:00")
        if rng.random() < 0.08:
            ctx.log("WARN ", f"payments: capture for {ctx.order_id} pending 3-D secure, will retry", late)
            return
        settle.append(f"{ctx.order_id},{region},{goods},{tax},{ship},{paid}")
        for sku, name, qty, price, cat, disc, t in lines:
            export_rows.append(f"{ctx.order_id},{ctx.cid},{iso},{status},{region},{sku},{name},{qty},{price},{cat},{disc},{t}")
        if app_total != paid:
            ctx.log("WARN ", f"payments: capture mismatch order={ctx.order_id} app_total={app_total} "
                             f"captured={paid}", late)
        elif rng.random() < 0.5:
            ctx.log("INFO ", f"payments: captured {paid} for {ctx.order_id}", late)

    app, acc, _ = hl.generate(303, hl.DAY0 + timedelta(days=60), 7000, hook, gap_ms=(2000, 30000),
                              checkout_share=0.2, order_start=70000)
    # reporting tool noise: import mismatches are rare, they appear once per exported file
    app.append("2024-05-06 06:00:10.114 WARN  [-] reports: import orders_export_week10.csv: revenue "
               "does not match live ledger (csv 41210.55 vs ledger 44815.65)")
    app.sort()
    files = {
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "data/gateway_settlements.csv": "order_id,region,goods_net,vat_in_goods,shipping,captured\n" + "\n".join(settle) + "\n",
        "data/orders_export_week10.csv": ",".join(
            ["order_id", "customer_id", "created_at", "status", "region", "sku", "name", "quantity",
             "unit_price", "category", "discount", "tax"]) + "\n" + "\n".join(export_rows) + "\n",
    }
    solution = {
        "minishop/tax.py": api.patch(
            "minishop/tax.py",
            ("# Categories exempt from tax in specific regions.",
             "# Regions whose shelf prices already include tax.\nINCLUSIVE_REGIONS = (\"EU\",)\n\n"
             "# Categories exempt from tax in specific regions."),
            ('inclusive_regions=("EU",)', "inclusive_regions=INCLUSIVE_REGIONS")),
        "minishop/models.py": api.patch(
            "minishop/models.py",
            ("from .money import ZERO, to_money\n",
             "from .money import ZERO, to_money\nfrom .tax import INCLUSIVE_REGIONS\n"),
            ("        return self.subtotal - self.discount_total + self.tax_total + self.shipping",
             "        tax = ZERO if self.region in INCLUSIVE_REGIONS else self.tax_total\n"
             "        return self.subtotal - self.discount_total + tax + self.shipping")),
        "minishop/csv_io.py": api.patch(
            "minishop/csv_io.py",
            ('    "sku", "name", "quantity", "unit_price", "category", "discount", "tax",\n]',
             '    "sku", "name", "quantity", "unit_price", "category", "discount", "tax", "shipping",\n]'),
            ("                region=row.get(\"region\") or \"CA\",\n            )",
             "                region=row.get(\"region\") or \"CA\",\n"
             "                shipping=parse_money(row.get(\"shipping\") or \"0\"),\n            )"),
            ("                    f\"{line.tax:.2f}\",\n                ]",
             "                    f\"{line.tax:.2f}\",\n                    f\"{o.shipping:.2f}\",\n                ]")),
    }
    api.add(
        "h03_eu_vat_inclusive", "hard_multimodule",
        "~2MB logs + settlement CSV + 4k-row orders export; cause spans models/tax/csv_io/reports, no failing test to follow",
        PROMPT, HIDDEN, files=files, solution=solution)

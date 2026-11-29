"""Hard tasks h01..h05 (diagnosis-heavy)."""
import random
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP

import hard_logs as hl


def m2(x):
    return Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------------------
# h01 shipping invoice drift
# ---------------------------------------------------------------------------
ZONE = {"CA": "west", "OR": "west", "WA": "west", "TX": "central", "NY": "east", "EU": "intl"}
RATES = {"west": (4, "0.80"), "central": (5, "1.00"), "east": (6, "1.20"), "intl": (15, "3.50")}


def ship_quote(region, weight, goods, method, handling, zone_override=None, double_handling=False):
    import math
    zone = (zone_override or {}).get(region, ZONE[region])
    base, per = RATES[zone]
    kg = max(1, math.ceil(weight))
    if method == "standard" and goods >= 100:
        return m2(0)
    charge = Decimal(base) + Decimal(per) * (kg - 1) + handling
    if method == "express":
        charge += Decimal("9.99") + (handling if double_handling else 0)
    return m2(charge)


def h01(api):
    handling = Decimal("2.50")
    inv_rows = []

    def hook(ctx):
        rng = ctx.rng
        a = hl.pick_checkout(rng)
        region = rng.choice(["CA"] * 30 + ["NY"] * 20 + ["TX"] * 18 + ["WA"] * 14 + ["OR"] * 4 + ["EU"] * 14)
        method = "express" if rng.random() < 0.07 else "standard"
        gross = Decimal(str(a["gross"]))
        pct = rng.choice([0, 0, 0, 10, 15, 20, 30, 40])
        goods = m2(gross * (100 - pct) / 100)
        charged = ship_quote(region, a["weight"], gross, method, handling,
                             zone_override={"OR": "central"}, double_handling=True)
        invoiced = ship_quote(region, a["weight"], goods, method, handling)
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid} region={region} "
                         f"method={method} goods={goods} shipping={charged}", 40)
        ctx.log("DEBUG", f"pricing: priced cart {ctx.cid} subtotal={gross} discounts={1 if pct else 0} total={goods}", 20)
        ctx.access_extra = f" order={ctx.order_id}"
        r = rng.random()
        late = 5 * 3600 * 1000 + rng.randint(0, 3600 * 1000)
        if r < 0.10:
            ctx.log("WARN ", f"recon: order {ctx.order_id} carrier invoice not received yet, will retry", late)
            return
        inv_rows.append(f"{ctx.order_id},{region},{method},{a['weight']},{goods},{invoiced}")
        if charged != invoiced:
            ctx.log("WARN ", f"recon: order {ctx.order_id} shipping mismatch charged={charged} "
                             f"invoiced={invoiced} diff={charged - invoiced}", late)
        else:
            ctx.log("DEBUG", f"recon: order {ctx.order_id} shipping matched", late)

    app, acc, _ = hl.generate(101, hl.DAY0, 7000, hook, gap_ms=(2000, 30000),
                              checkout_share=0.16, order_start=20000)
    csv = "order_id,region,method,weight_kg,goods_total,invoiced_shipping\n" + "\n".join(inv_rows) + "\n"

    files = {
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "data/carrier_invoices.csv": csv,
        "minishop/shipping.py": api.patch(
            "minishop/shipping.py",
            ('"OR": "west",', '"OR": "central",')),
        "minishop/orders.py": api.patch(
            "minishop/orders.py",
            ("            region, cart.total_weight(), result.total, method\n        )\n",
             "            region, cart.total_weight(), result.subtotal, method\n        )\n"
             "        if method == \"express\" and shipping > 0:\n"
             "            shipping += self.shipping.handling_fee\n")),
    }
    hidden = '''from datetime import datetime
from decimal import Decimal

from minishop.cart import Cart
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def service(discounts=(), handling="2.50"):
    inv = Inventory()
    for sku in ("WID-1", "BOK-3", "GAD-2"):
        inv.set_stock(sku, 500)
    return OrderService(PricingEngine(discounts=list(discounts)), TaxCalculator(),
                        ShippingCalculator(handling_fee=handling), inv)


def gadget_cart(catalog, qty):
    c = Cart()
    c.add(catalog["GAD-2"], qty)  # 1.2 kg and 24.99 each
    return c


def test_express_charges_handling_once():
    calc = ShippingCalculator(handling_fee="2.50")
    assert calc.quote("CA", 2.0, Decimal("50.00"), "express") == Decimal("17.29")
    assert calc.quote("CA", 2.0, Decimal("50.00"), "standard") == Decimal("7.30")
    assert calc.quote("NY", 1.0, Decimal("500.00"), "express") == Decimal("18.49")


def test_express_order_end_to_end(catalog, customer):
    svc = service()
    order = svc.create_order(customer, gadget_cart(catalog, 5), NOW, region="CA", method="express")
    # 6.0 kg -> 4.00 + 5*0.80 = 8.00, + 2.50 handling + 9.99 express
    assert order.shipping == Decimal("20.49")


def test_free_shipping_uses_amount_after_discount(catalog, customer):
    svc = service([PercentDiscount("OFF30", 30)])
    # 5 x 24.99 = 124.95 before discount, 87.46 after the 30% discount -> not free
    order = svc.create_order(customer, gadget_cart(catalog, 5), NOW, region="CA")
    assert order.shipping == Decimal("10.50")


def test_free_shipping_still_granted_when_discounted_total_reaches_threshold(catalog, customer):
    svc = service([PercentDiscount("OFF10", 10)])
    # 5 x 24.99 = 124.95, 10% off -> 112.46 >= 100 -> free
    order = svc.create_order(customer, gadget_cart(catalog, 5), NOW, region="CA")
    assert order.shipping == Decimal("0.00")


def test_oregon_ships_at_west_rates(catalog, customer):
    calc = ShippingCalculator()
    assert calc.zone_for("OR") == calc.zone_for("WA") == "west"
    assert calc.quote("OR", 2.0, Decimal("50.00")) == Decimal("4.80")
    svc = service(handling="0.00")
    order = svc.create_order(customer, gadget_cart(catalog, 2), NOW, region="OR")
    assert order.shipping == Decimal("5.60")  # 2.4 kg -> 3 kg billed: 4.00 + 2*0.80
'''
    api.add(
        "h01_shipping_invoice_drift", "hard_diagnosis",
        "~2MB app.log + ~1MB access.log + invoice CSV; 3 independent shipping bugs in 2 modules, correlate by order id",
        "Finance reconciles what we charge customers for shipping against the carrier's invoices every night. "
        "Since the beginning of March the reconciliation job (see the `recon:` lines in logs/app.log, the order "
        "lines carry the charged amount; logs/access.log has the request side; data/carrier_invoices.csv holds the "
        "carrier's invoice per order) keeps reporting mismatches, but the logs are mostly noise and the job also "
        "emits harmless warnings. There is more than one independent cause. Work out which groups of orders are "
        "systematically over- or under-charged, and fix the code so that shipping charged to the customer equals "
        "the carrier's invoice. The invoice amounts follow the published rate structure: zone base rate plus per "
        "started kg, the handling fee exactly once per order, the express surcharge exactly once for express "
        "orders, and free shipping only for standard delivery when the merchandise value the customer actually "
        "pays (after discounts, before tax) reaches the free-shipping threshold; every region belongs to the "
        "same zone as its geographic neighbours on the same coast. Production runs with a 2.50 handling fee.",
        hidden, files=files,
        solution=api.restore("minishop/shipping.py", "minishop/orders.py"))



def register(api):
    h01(api)

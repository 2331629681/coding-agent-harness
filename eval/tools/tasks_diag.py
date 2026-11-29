import random

import gen_data as gd
from framework import add, base_text, patch, run_with


def _orders_csv(rows, trailing=0):
    return gd.rows_to_csv_text(gd.ORDER_HEADER, [[r[h] for h in gd.ORDER_HEADER] for r in rows], trailing)


def _fill(template, **kw):
    for k, v in kw.items():
        template = template.replace("@@" + k + "@@", str(v))
    return template


def build():
    # ---------------------------------------------------------------- t13
    orders_buggy = patch(
        "minishop/orders.py",
        ("from decimal import Decimal\n", "import logging\nfrom decimal import Decimal\n"),
        ("TRANSITIONS = {", "log = logging.getLogger(\"orders\")\n\nTRANSITIONS = {"),
        (
            "            tax = self.tax.line_tax(lp.net, region, lp.category, lp.taxable)\n",
            "            try:\n"
            "                tax = self.tax.line_tax(lp.net, region, lp.category, lp.taxable)\n"
            "            except ValidationError as exc:\n"
            "                log.warning(\"tax lookup failed region=%r error=%s\", region, exc)\n"
            "                tax = ZERO\n",
        ),
        (
            "        shipping = self.shipping.quote(\n"
            "            region, cart.total_weight(), result.total, method\n"
            "        )\n",
            "        try:\n"
            "            shipping = self.shipping.quote(\n"
            "                region, cart.total_weight(), result.total, method\n"
            "            )\n"
            "        except ValidationError as exc:\n"
            "            log.warning(\"shipping lookup failed region=%r error=%s\", region, exc)\n"
            "            shipping = ZERO\n",
        ),
    )
    orders_fixed = patch(
        "minishop/orders.py",
        (
            "        if cart.is_empty():\n            raise ValidationError(\"cannot order an empty cart\")\n",
            "        if cart.is_empty():\n            raise ValidationError(\"cannot order an empty cart\")\n"
            "        region = str(region).strip().upper()\n",
        ),
    )
    special = {}
    bad_regions = ["wa", "wa", "Wa", "ny ", "wa", "tx", "wa", "Ny"]
    for k, idx in enumerate(range(380, 4800, 560)):
        reg = bad_regions[k % len(bad_regions)]
        special[idx] = (
            f"INFO  orders: order O-{70000 + k * 13:05d} created customer=C{100 + k * 7:04d} lines=2 region={reg!r}\n"
            f"WARN  orders: tax lookup failed region={reg!r} error=unknown tax region: {reg}\n"
            f"WARN  orders: shipping lookup failed region={reg!r} error=no shipping zone for region {reg}"
        )
    log = gd.make_log(5000, 13, special)
    add(
        "t13_log_region_case", "diagnosis",
        "5000-line (~500KB) application log; the relevant WARN lines are a handful among noise",
        "Finance noticed that some orders from the west and east coast were charged no sales tax and no "
        "shipping since yesterday's deploy. The application log for the day is in logs/app.log "
        "(several thousand lines, mostly noise). Use it to work out what is going wrong and fix the "
        "code. Requirements: orders must be created with a canonical upper-case region code "
        "(stored in order.region) even if the caller passes it in lower or mixed case or with "
        "surrounding spaces (e.g. ' wa'), tax and shipping must then be computed normally for that "
        "region, and a region that is genuinely unknown (e.g. 'ZZ') must make create_order raise "
        "ValidationError without reserving any stock instead of silently charging zero.",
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
    inv.set_stock("WID-1", 50)
    inv.set_stock("BOK-3", 50)
    pricing = PricingEngine(discounts=[PercentDiscount("TEN", 10)])
    return OrderService(pricing, TaxCalculator(), ShippingCalculator(), inv)


@pytest.mark.parametrize("raw,canon", [("wa", "WA"), ("Wa", "WA"), (" ny ", "NY"), ("tx", "TX")])
def test_region_is_normalised(cart, customer, raw, canon):
    svc = make_service()
    order = svc.create_order(customer, cart, NOW, region=raw)
    assert order.region == canon
    # only the widgets are taxable; their net after the 10% discount is 27.00
    assert order.tax_total == TaxCalculator().tax_on_amount("27.00", canon)
    assert order.tax_total > 0
    assert order.shipping == ShippingCalculator().quote(canon, cart.total_weight(), Decimal("54.90"))
    assert order.shipping > 0


def test_unknown_region_rejected(cart, customer):
    svc = make_service()
    with pytest.raises(ValidationError):
        svc.create_order(customer, cart, NOW, region="ZZ")
    assert svc.inventory.on_hand("WID-1") == 50
    assert svc.inventory.reserved("WID-1") == 0
    assert svc.all_orders() == []
''',
        files={"minishop/orders.py": orders_buggy, "logs/app.log": log},
        solution={"minishop/orders.py": orders_fixed},
    )

    # ---------------------------------------------------------------- t14
    rng = random.Random(14)
    rows = gd.product_rows(5000, 14)
    crash_idx = sorted(rng.sample(range(100, 4900), 14))
    for n, i in enumerate(crash_idx):
        rows[i][2] = ["NaN", "nan", "NaN"][n % 3]
    other = sorted(rng.sample([i for i in range(100, 4900) if i not in crash_idx], 12))
    for n, i in enumerate(other):
        kind = n % 4
        if kind == 0:
            rows[i][1] = ""
        elif kind == 1:
            rows[i][4] = "n/a"
        elif kind == 2:
            rows[i][2] = "-" + rows[i][2]
        else:
            rows[i][0] = "SKU-00001"
    feed = gd.rows_to_csv_text(["sku", "name", "price", "category", "weight_kg", "taxable", "cost"], rows)
    solution = {
        "minishop/money.py": patch(
            "minishop/money.py",
            (
                "    try:\n        return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)\n",
                "    try:\n        number = Decimal(value)\n        if not number.is_finite():\n"
                "            raise ValueError(\"non-finite\")\n        return number.quantize(CENT, rounding=ROUND_HALF_UP)\n",
            ),
        )
    }
    out = run_with(
        {"data/products_feed.csv": feed}, solution,
        "from minishop.csv_io import import_products\nr=import_products('data/products_feed.csv')\n"
        "print(len(r.items), len(r.errors))",
    ).split()
    n_items, n_err = int(out[0]), int(out[1])
    add(
        "t14_nan_price_crash", "diagnosis",
        "350KB, 5000-row product feed; only a few rows trigger the crash and a different few are merely invalid",
        "Running `python -m minishop.cli import-products data/products_feed.csv` crashes with a "
        "traceback instead of printing the import summary. The feed comes from a supplier and has a "
        "few thousand rows, so reading it row by row is not practical. Find out what in the data "
        "triggers the crash and fix the code so the importer never crashes on bad prices: bad rows "
        "must be reported as row errors (like other invalid rows) and all valid rows imported. "
        "Money parsing in general should reject non-finite values (NaN, Infinity) with ValidationError.",
        _fill('''from pathlib import Path

import pytest

from minishop import cli
from minishop.csv_io import import_orders, import_products
from minishop.errors import ValidationError
from minishop.money import parse_money, to_money

FEED = Path(__file__).resolve().parent.parent / "data" / "products_feed.csv"


@pytest.mark.parametrize("bad", ["NaN", "nan", "Infinity", "-Infinity", "sNaN"])
def test_non_finite_rejected(bad):
    with pytest.raises(ValidationError):
        parse_money(bad)
    with pytest.raises(ValidationError):
        to_money(bad)


def test_small_csv_reports_nan_row():
    text = "sku,name,price\\nA-1,Alpha,1.50\\nA-2,Beta,NaN\\nA-3,Gamma,2.00\\n"
    res = import_products(text)
    assert [p.sku for p in res.items] == ["A-1", "A-3"]
    assert [e.line for e in res.errors] == [3]


def test_orders_nan_discount_reported():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price,discount\\n"
            "O1,C1,2024-01-01T00:00:00Z,A,1,5.00,NaN\\n"
            "O2,C1,2024-01-01T00:00:00Z,A,1,5.00,0\\n")
    res = import_orders(text)
    assert [o.id for o in res.items] == ["O2"]
    assert len(res.errors) == 1


def test_full_feed():
    res = import_products(str(FEED))
    assert len(res.items) == @@N_ITEMS@@
    assert len(res.errors) == @@N_ERR@@


def test_cli_does_not_crash():
    import io
    out = io.StringIO()
    code = cli.main(["import-products", str(FEED)], out)
    assert code == 1
    assert "@@N_ITEMS@@ product(s) imported" in out.getvalue()
    assert "@@N_ERR@@ bad row(s)" in out.getvalue()
''', N_ITEMS=n_items, N_ERR=n_err),
        files={"data/products_feed.csv": feed},
        solution=solution,
    )

    # ---------------------------------------------------------------- t15
    rows = gd.order_line_rows(1700, 15)
    rng = random.Random(150)
    for i in sorted(rng.sample(range(50, len(rows) - 50), 9)):
        if i % 3 == 0:
            rows[i]["quantity"] = "0"
        elif i % 3 == 1:
            rows[i]["sku"] = ""
        else:
            rows[i]["unit_price"] = "abc"
    feed = _orders_csv(rows, trailing=9)
    extra = feed.splitlines()
    solution = {
        "minishop/csv_io.py": patch(
            "minishop/csv_io.py",
            (
                "        yield lineno, OrderedDict(zip(header, (c.strip() for c in padded))), len(row) > len(header)\n",
                "        too_long = any(cell.strip() for cell in row[len(header):])\n"
                "        yield lineno, OrderedDict(zip(header, (c.strip() for c in padded))), too_long\n",
            ),
        )
    }
    out = run_with(
        {"data/orders_export.csv": feed}, solution,
        "from minishop.csv_io import import_orders\nr=import_orders('data/orders_export.csv')\n"
        "print(len(r.items), len(r.errors))",
    ).split()
    n_orders, n_err = int(out[0]), int(out[1])
    add(
        "t15_trailing_commas_import", "diagnosis",
        "~330KB orders export with ~400 rows rejected for a subtle reason; need to inspect raw rows",
        "The nightly job that imports data/orders_export.csv reports hundreds of rejected rows with the "
        "message 'too many columns', yet the vendor insists the file is fine. Find out why these rows "
        "are rejected (the file is large, so inspect it with tools rather than reading it all) and "
        "fix the importer: rows whose only extra cells are empty (e.g. a trailing delimiter) must be "
        "accepted, but rows that carry extra non-empty data beyond the header columns must still be "
        "rejected. This applies to both the products and the orders importer.",
        _fill('''from pathlib import Path

from minishop.csv_io import import_orders, import_products

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_export.csv"


def test_trailing_delimiter_accepted():
    text = "sku,name,price\\nA-1,Alpha,1.50,\\nA-2,Beta,2.00,,\\n"
    res = import_products(text)
    assert res.ok
    assert [p.sku for p in res.items] == ["A-1", "A-2"]


def test_extra_data_still_rejected():
    text = "sku,name,price\\nA-1,Alpha,1.50,oops\\nA-2,Beta,2.00,,x\\nA-3,Gamma,3.00\\n"
    res = import_products(text)
    assert [p.sku for p in res.items] == ["A-3"]
    assert [e.line for e in res.errors] == [2, 3]
    assert all("too many columns" in e.message for e in res.errors)


def test_orders_trailing_delimiter():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price\\n"
            "O1,C1,2024-01-01T00:00:00Z,A,2,5.00,\\n")
    res = import_orders(text)
    assert res.ok and len(res.items) == 1


def test_full_export():
    res = import_orders(str(FEED))
    assert len(res.items) == @@N_ORDERS@@
    assert len(res.errors) == @@N_ERR@@
    assert not any("too many columns" in e.message for e in res.errors)
''', N_ORDERS=n_orders, N_ERR=n_err),
        files={"data/orders_export.csv": feed},
        solution=solution,
    )

    # ---------------------------------------------------------------- t16
    helper = '''"""Deterministic order set used by the regression tests."""
import random
from datetime import datetime, timedelta, timezone

from tests.conftest import make_order

ZONES = [
    timezone.utc,
    timezone(timedelta(hours=-5)),
    timezone(timedelta(hours=9)),
    timezone(timedelta(hours=1)),
]


def build_orders(n=420, seed=11):
    rng = random.Random(seed)
    start = datetime(2024, 1, 1)
    orders = []
    for i in range(n):
        tz = rng.choice(ZONES)
        local = start + timedelta(
            days=rng.randint(0, 150), hours=rng.randint(0, 23), minutes=rng.randint(0, 59)
        )
        when = local.replace(tzinfo=tz)
        qty = rng.randint(1, 4)
        orders.append(
            make_order(f"R{i:04d}", f"C{rng.randint(1, 40)}", when, [("WID-1", qty, "10.00", "tools")])
        )
    return orders
'''
    test = '''from pathlib import Path

from minishop.reports import SalesReport, daily_csv, render_daily_table
from tests.regression_data import build_orders

FIXTURES = Path(__file__).parent / "fixtures"


def line_diff(actual, expected):
    got = actual.splitlines()
    want = expected.splitlines()
    rows = []
    for i in range(max(len(got), len(want))):
        g = got[i] if i < len(got) else "<missing>"
        w = want[i] if i < len(want) else "<missing>"
        flag = "  " if g == w else "!!"
        rows.append(f"{i:4d} {flag} got={g!r} want={w!r}")
    return "\\n".join(rows)


def test_daily_table_matches_golden():
    report = SalesReport(build_orders())
    expected = (FIXTURES / "expected_daily_table.txt").read_text(encoding="utf-8")
    actual = render_daily_table(report)
    print(actual)
    assert actual == expected, "daily table differs from golden file:\\n" + line_diff(actual, expected)


def test_daily_csv_matches_golden():
    report = SalesReport(build_orders())
    expected = (FIXTURES / "expected_daily.csv").read_text(encoding="utf-8")
    actual = daily_csv(report)
    print(actual)
    assert actual == expected, "daily csv differs from golden file:\\n" + line_diff(actual, expected)
'''
    reports_fixed = patch(
        "minishop/reports.py",
        ("from .dates import date_range, month_range, quarter_of, week_start",
         "from .dates import date_range, month_range, quarter_of, to_utc, week_start"),
        ("            buckets[o.created_at.date()] += o.total\n        if not buckets and (start is None or end is None):\n            return {}\n        start = start or min(buckets)",
         "            buckets[to_utc(o.created_at).date()] += o.total\n        if not buckets and (start is None or end is None):\n            return {}\n        start = start or min(buckets)"),
        ("        counts = Counter(o.created_at.date() for o in self.orders)",
         "        counts = Counter(to_utc(o.created_at).date() for o in self.orders)"),
    )
    pre = {"tests/regression_data.py": helper}
    table = run_with(pre, {"minishop/reports.py": reports_fixed},
                     "from minishop.reports import *\nfrom tests.regression_data import build_orders\n"
                     "print(render_daily_table(SalesReport(build_orders())), end='')")
    csvtext = run_with(pre, {"minishop/reports.py": reports_fixed},
                       "from minishop.reports import *\nfrom tests.regression_data import build_orders\n"
                       "import sys\nsys.stdout.write(daily_csv(SalesReport(build_orders())))")
    add(
        "t16_verbose_golden_failure", "diagnosis",
        "failing visible tests print a huge golden-file diff (150+ lines each); cause is subtle date bucketing",
        "After we started importing orders from the new storefront (whose timestamps carry local UTC "
        "offsets), tests/test_regression_daily.py started failing with a very long diff. Do not edit "
        "the tests or the golden files under tests/fixtures. Work out why the daily report differs "
        "and fix the library code. Daily buckets (revenue_by_day, orders_by_day and the daily "
        "table/CSV built from them) are defined by the order's UTC calendar date; naive "
        "timestamps are treated as UTC.",
        '''from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from minishop.reports import SalesReport, daily_csv
from tests.conftest import make_order

MINUS5 = timezone(timedelta(hours=-5))
PLUS9 = timezone(timedelta(hours=9))


def build():
    return [
        # 23:30 at UTC-5 on Mar 1 is 04:30 UTC on Mar 2
        make_order("O1", "C1", datetime(2024, 3, 1, 23, 30, tzinfo=MINUS5), [("A", 1, "10.00", "x")]),
        # 01:00 at UTC+9 on Mar 3 is 16:00 UTC on Mar 2
        make_order("O2", "C1", datetime(2024, 3, 3, 1, 0, tzinfo=PLUS9), [("A", 2, "10.00", "x")]),
        # naive timestamps are UTC
        make_order("O3", "C2", datetime(2024, 3, 3, 12, 0), [("A", 1, "5.00", "x")]),
        make_order("O4", "C2", datetime(2024, 3, 4, 0, 0, tzinfo=timezone.utc), [("A", 1, "7.00", "x")]),
    ]


def test_revenue_by_day_uses_utc_dates():
    r = SalesReport(build())
    assert r.revenue_by_day() == {
        date(2024, 3, 2): Decimal("30.00"),
        date(2024, 3, 3): Decimal("5.00"),
        date(2024, 3, 4): Decimal("7.00"),
    }


def test_orders_by_day_uses_utc_dates():
    r = SalesReport(build())
    assert r.orders_by_day() == {date(2024, 3, 2): 2, date(2024, 3, 3): 1, date(2024, 3, 4): 1}


def test_daily_csv_text():
    r = SalesReport(build())
    assert daily_csv(r).splitlines() == [
        "date,orders,revenue",
        "2024-03-02,2,30.00",
        "2024-03-03,1,5.00",
        "2024-03-04,1,7.00",
    ]


def test_explicit_window_zero_fills():
    r = SalesReport(build())
    out = r.revenue_by_day(date(2024, 3, 1), date(2024, 3, 2))
    assert out == {date(2024, 3, 1): Decimal("0.00"), date(2024, 3, 2): Decimal("30.00")}
''',
        files={
            "tests/regression_data.py": helper,
            "tests/test_regression_daily.py": test,
            "tests/fixtures/expected_daily_table.txt": table,
            "tests/fixtures/expected_daily.csv": csvtext,
        },
        solution={"minishop/reports.py": reports_fixed},
    )

    # ---------------------------------------------------------------- t17
    prod_ini = '''[shop]
currency = USD
default_region = NY
name = Minishop Production

[pricing]
max_discount_percent = 50%
stack_discounts = false
loyalty_gold = 5
loyalty_silver = 3

[shipping]
free_threshold = $100.00

[shiping]
handling_fee = 1.50

[inventory]
low_stock_threshold = five
reservation_ttl_minutes = 45

[logging]
path = logs/events.jsonl
max_bytes = 2097152
'''
    prod_fixed = '''[shop]
currency = USD
default_region = NY
name = Minishop Production

[pricing]
max_discount_percent = 50
stack_discounts = false
loyalty_gold = 5
loyalty_silver = 3

[shipping]
free_threshold = 100.00
handling_fee = 1.50

[inventory]
low_stock_threshold = 5
reservation_ttl_minutes = 45

[logging]
path = logs/events.jsonl
max_bytes = 2097152
'''
    special = {}
    msgs = [
        "ERROR config: [pricing] max_discount_percent is not a number: '50%'",
        "ERROR config: [shipping] free_threshold is not a number: '$100.00'",
        "ERROR config: [inventory] low_stock_threshold is not an int: 'five'",
        "WARN  config: ignoring unknown section [shiping] (keys: handling_fee); did you mean [shipping]?",
    ]
    for k, idx in enumerate(range(150, 3900, 230)):
        m = msgs[k % len(msgs)]
        special[idx] = (
            "INFO  boot: starting minishop worker pid=%d config=config/prod.ini" % (4000 + k)
            + "\n" + m + ("\nERROR boot: aborting startup, exit code 3" if m.startswith("ERROR") else "")
        )
    log = gd.make_log(4200, 17, special, start="2024-04-02 06:00:00")
    add(
        "t17_log_prod_config", "diagnosis",
        "4200-line supervisor startup log (~420KB); four distinct config problems appear only in scattered lines",
        "Production keeps failing to start (or starting with the wrong settings) when using "
        "config/prod.ini. The supervisor log logs/startup.log (thousands of lines, mostly noise "
        "from other components) has the details. Fix config/prod.ini so that it loads cleanly through "
        "load_config and every intended setting actually takes effect. Do not change any Python code "
        "and do not delete settings; fix their syntax or placement.",
        '''import io

from minishop import cli
from minishop.config import load_config


def test_prod_values_parse():
    cfg = load_config("config/prod.ini")
    assert cfg.get_int("pricing", "max_discount_percent") == 50
    assert cfg.get_float("shipping", "free_threshold") == 100.0
    assert cfg.get_float("shipping", "handling_fee") == 1.5
    assert cfg.get_int("inventory", "low_stock_threshold") == 5
    assert cfg.get_int("inventory", "reservation_ttl_minutes") == 45
    assert cfg.get_bool("pricing", "stack_discounts", True) is False
    assert cfg.get("shop", "default_region") == "NY"
    assert cfg.get_int("logging", "max_bytes") == 2097152


def test_no_stray_sections():
    cfg = load_config("config/prod.ini")
    assert set(cfg.as_dict()) == {"shop", "pricing", "shipping", "inventory", "logging"}


def test_cli_ship_quote_uses_prod_handling_fee():
    out = io.StringIO()
    code = cli.main(["--config", "config/prod.ini", "ship-quote", "--region", "CA",
                     "--weight", "1", "--subtotal", "20"], out)
    assert code == 0
    assert out.getvalue().strip() == "$5.50"
''',
        files={"config/prod.ini": prod_ini, "logs/startup.log": log},
        solution={"config/prod.ini": prod_fixed},
    )

    # ---------------------------------------------------------------- t18
    rows = gd.order_line_rows(1500, 18)
    rng = random.Random(180)
    legacy_orders = set(rng.sample(sorted({r["order_id"] for r in rows}), 140))
    for r in rows:
        if r["order_id"] in legacy_orders:
            y, m, rest = r["created_at"][:4], r["created_at"][5:7], r["created_at"]
            d, hh, mm, ss = rest[8:10], rest[11:13], rest[14:16], rest[17:19]
            r["created_at"] = f"{d}.{m}.{y} {hh}:{mm}" if int(d) % 2 else f"{d}.{m}.{y} {hh}:{mm}:{ss}"
    for i in sorted(rng.sample(range(100, len(rows) - 100), 5)):
        rows[i]["created_at"] = "yesterday"
    feed = _orders_csv(rows)
    solution = {
        "minishop/dates.py": patch(
            "minishop/dates.py",
            (
                "    s = str(text).strip()\n    if s.endswith(\"Z\"):",
                "    s = str(text).strip()\n"
                "    for fmt in (\"%d.%m.%Y %H:%M:%S\", \"%d.%m.%Y %H:%M\"):\n"
                "        try:\n"
                "            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)\n"
                "        except ValueError:\n"
                "            pass\n"
                "    if s.endswith(\"Z\"):",
            ),
        )
    }
    out = run_with(
        {"data/orders_legacy.csv": feed}, solution,
        "from minishop.csv_io import import_orders\nr=import_orders('data/orders_legacy.csv')\n"
        "print(len(r.items), len(r.errors))",
    ).split()
    n_orders, n_err = int(out[0]), int(out[1])
    add(
        "t18_legacy_date_format", "diagnosis",
        "~330KB orders export; ~140 orders are dropped because of one date style hidden in the rows",
        "Finance says that when importing data/orders_legacy.csv the importer drops a few hundred "
        "lines with 'unrecognised datetime', and the order count in the report is therefore too "
        "low. The file is large and comes from an old system. Find out which timestamp style the "
        "importer is not accepting and extend datetime parsing so those rows import; the old "
        "system writes day-first dotted dates with a time, with or without seconds, in UTC. "
        "Rows with genuinely unparseable timestamps must still be reported as errors.",
        _fill('''from datetime import datetime, timezone
from pathlib import Path

import pytest

from minishop.csv_io import import_orders
from minishop.dates import parse_datetime
from minishop.errors import ValidationError

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_legacy.csv"


def test_legacy_formats():
    assert parse_datetime("05.03.2024 14:30") == datetime(2024, 3, 5, 14, 30, tzinfo=timezone.utc)
    assert parse_datetime("05.03.2024 14:30:15") == datetime(2024, 3, 5, 14, 30, 15, tzinfo=timezone.utc)
    assert parse_datetime(" 31.12.2023 23:59 ") == datetime(2023, 12, 31, 23, 59, tzinfo=timezone.utc)


def test_existing_formats_unchanged():
    assert parse_datetime("2024-03-05T10:00:00Z").hour == 10
    assert parse_datetime("2024-03-05T10:00:00+02:00").hour == 8
    assert parse_datetime("2024-03-05 10:00:00").hour == 10
    assert parse_datetime("2024-03-05").hour == 0


@pytest.mark.parametrize("bad", ["yesterday", "32.01.2024 10:00", "05.03.2024 25:00", ""])
def test_garbage_still_rejected(bad):
    with pytest.raises(ValidationError):
        parse_datetime(bad)


def test_full_file():
    res = import_orders(str(FEED))
    assert len(res.items) == @@N_ORDERS@@
    assert len(res.errors) == @@N_ERR@@
    assert all("datetime" in e.message for e in res.errors)
''', N_ORDERS=n_orders, N_ERR=n_err),
        files={"data/orders_legacy.csv": feed},
        solution=solution,
    )

    # ---------------------------------------------------------------- t19
    rng = random.Random(19)
    special = {}
    previews = 0
    for idx in range(60, 3900, 41):
        previews += 1
        special[idx] = (
            f"INFO  pricing: preview cart C{rng.randint(1, 900):04d} coupons=['WELCOME5'] "
            f"discount={rng.randint(2, 9)}.{rng.randint(0, 99):02d} redeemed WELCOME5 used={previews}/100"
        )
    keys = sorted(special)
    for k in keys[::9]:
        pass
    last = max(special) + 20
    special[last] = (
        "ERROR checkout: CouponError WELCOME5: usage limit reached\n"
        "WARN  orders: checkout rejected for cart C0451 coupon=WELCOME5"
    )
    for idx in range(100, 3900, 330):
        if idx not in special:
            special[idx] = f"INFO  orders: order O-{80000 + idx:05d} created coupons=['WELCOME5'] total=41.30"
    log = gd.make_log(4000, 19, special, start="2024-06-01 08:00:00")
    pricing_fixed = patch(
        "minishop/pricing.py",
        (
            "        for coupon in applied_coupons:\n            self.registry.redeem(coupon.code)\n",
            "",
        ),
    )
    orders_fixed = patch(
        "minishop/orders.py",
        (
            "        self.inventory.apply_order_lines(lines, now)\n",
            "        self.inventory.apply_order_lines(lines, now)\n"
            "        for code in sorted({c.strip().upper() for c in coupons}):\n"
            "            self.pricing.registry.redeem(code)\n",
        ),
    )
    tests_fixed = patch(
        "tests/test_pricing.py",
        (
            "    assert res.discount_total == Decimal(\"6.10\")\n    with pytest.raises(CouponError):\n"
            "        eng.price(cart, coupons=[\"SAVE10\"], today=TODAY)\n",
            "    assert res.discount_total == Decimal(\"6.10\")\n    assert reg.get(\"SAVE10\").used == 0\n"
            "    reg.redeem(\"SAVE10\")\n    with pytest.raises(CouponError):\n"
            "        eng.price(cart, coupons=[\"SAVE10\"], today=TODAY)\n",
        ),
    )
    add(
        "t19_coupon_burn", "diagnosis",
        "4000-line (~380KB) checkout log; behaviour is a design bug spanning pricing, orders and existing tests",
        "Marketing complains that limited-use coupons such as WELCOME5 (max 100 uses) get 'used up' "
        "within hours although only a dozen orders actually used them. logs/coupons.log is the "
        "pricing/checkout log from yesterday (thousands of lines). Work out why this happens and fix "
        "the code. Required behaviour: PricingEngine.price() must never change coupon usage "
        "counters (quotes and cart previews are free); OrderService.create_order must count each "
        "distinct coupon code it applied exactly once, only after the order has been created "
        "successfully (an order that fails, e.g. for lack of stock, must not consume any coupon). "
        "Coupon codes stay case-insensitive. Existing tests that encode the old behaviour should be "
        "updated to match.",
        '''from datetime import date, datetime
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.errors import CouponError, OutOfStockError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import Coupon, CouponRegistry, PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)
TODAY = date(2024, 5, 10)


def make_service(max_uses=2):
    reg = CouponRegistry()
    reg.register(Coupon("SAVE10", PercentDiscount("SAVE10", 10), max_uses=max_uses))
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 5)
    svc = OrderService(PricingEngine(registry=reg), TaxCalculator(), ShippingCalculator(), inv)
    return svc, reg


def test_price_is_free(cart):
    _, reg = make_service(max_uses=1)
    eng = PricingEngine(registry=reg)
    for _ in range(5):
        res = eng.price(cart, coupons=["SAVE10"], today=TODAY)
        assert res.discount_total == Decimal("6.10")
    assert reg.get("SAVE10").used == 0


def test_create_order_consumes_once(cart, customer):
    svc, reg = make_service(max_uses=2)
    svc.create_order(customer, cart, NOW, coupons=["save10", "SAVE10"])
    assert reg.get("SAVE10").used == 1
    svc.create_order(customer, cart, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 2
    with pytest.raises(CouponError):
        svc.create_order(customer, cart, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 2
    assert len(svc.all_orders()) == 2


def test_failed_order_does_not_consume(catalog, customer):
    svc, reg = make_service()
    c = Cart()
    c.add(catalog["BOK-3"], 6)
    with pytest.raises(OutOfStockError):
        svc.create_order(customer, c, NOW, coupons=["SAVE10"])
    assert reg.get("SAVE10").used == 0
''',
        files={"logs/coupons.log": log},
        solution={
            "minishop/pricing.py": pricing_fixed,
            "minishop/orders.py": orders_fixed,
            "tests/test_pricing.py": tests_fixed,
        },
    )

    # ---------------------------------------------------------------- t20
    rows = gd.order_line_rows(1700, 20)
    rng = random.Random(200)
    variants = {
        "tools": ["Tools", "TOOLS", "tools "],
        "books": ["Books", "BOOKS", " books", "books "],
        "clothing": ["Clothing", "CLOTHING ", " clothing"],
        "groceries": ["Groceries", "GROCERIES"],
        "kitchen": ["Kitchen"],
        "home": ["Home ", " HOME"],
        "office": ["Office", "OFFICE "],
        "electronics": ["Electronics", "ELECTRONICS"],
    }
    for r in rows:
        if rng.random() < 0.25 and r["category"] in variants:
            r["category"] = rng.choice(variants[r["category"]])
    feed = _orders_csv(rows)
    solution = {
        "minishop/csv_io.py": patch(
            "minishop/csv_io.py",
            (
                "                category=row.get(\"category\") or \"general\",\n                weight_kg=weight,",
                "                category=(row.get(\"category\") or \"general\").strip().lower() or \"general\",\n                weight_kg=weight,",
            ),
            (
                "                category=row.get(\"category\") or \"general\",\n                discount=parse_money",
                "                category=(row.get(\"category\") or \"general\").strip().lower() or \"general\",\n                discount=parse_money",
            ),
        )
    }
    out = run_with(
        {"data/orders_q1.csv": feed}, solution,
        "from minishop.csv_io import import_orders\nr=import_orders('data/orders_q1.csv')\n"
        "print(sorted({l.category for o in r.items for l in o.lines}), len(r.items))",
    )
    cats = out.rsplit(" ", 1)[0].strip()
    n_orders = int(out.rsplit(" ", 1)[1])
    add(
        "t20_category_variants", "diagnosis",
        "~330KB orders export; category spelling variants are scattered through thousands of rows",
        "Finance says the revenue-by-category report built from data/orders_q1.csv lists the same "
        "category several times under slightly different spellings (for example 'Books' and 'books'). "
        "Inspect the data to see what kinds of variants exist and fix the CSV importers so that "
        "categories are normalised: surrounding whitespace removed and lower-cased, in both the "
        "orders importer and the products importer. A missing or blank category stays 'general'.",
        _fill('''from pathlib import Path

from minishop.csv_io import import_orders, import_products
from minishop.reports import SalesReport

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_q1.csv"


def test_categories_in_feed():
    res = import_orders(str(FEED))
    assert len(res.items) == @@N_ORDERS@@
    cats = sorted({l.category for o in res.items for l in o.lines})
    assert cats == @@CATS@@
    assert sorted(SalesReport(res.items).revenue_by_category()) == cats


def test_orders_blank_category():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price,category\\n"
            "O1,C1,2024-01-01T00:00:00Z,A,1,5.00,  \\n"
            "O2,C1,2024-01-01T00:00:00Z,A,1,5.00,  GaDgeTs \\n")
    res = import_orders(text)
    assert [o.lines[0].category for o in res.items] == ["general", "gadgets"]


def test_products_normalised():
    text = "sku,name,price,category\\nA-1,Alpha,1.50, Home \\nA-2,Beta,2.00,TOOLS\\nA-3,Gamma,3.00,\\n"
    res = import_products(text)
    assert [p.category for p in res.items] == ["home", "tools", "general"]
''', N_ORDERS=n_orders, CATS=cats),
        files={"data/orders_q1.csv": feed},
        solution=solution,
    )

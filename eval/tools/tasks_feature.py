from framework import add, base_text, patch


def build():
    # ---------------------------------------------------------------- t21
    add(
        "t21_ship_date_cutoff", "feature",
        "spans dates + shipping; must understand business-day helpers and delivery estimates",
        "Add shipping cut-off logic.\n"
        "1. In minishop/dates.py add `next_business_day(d, holidays=())`: the first business day "
        "strictly after date `d`, skipping Saturdays, Sundays and any date in `holidays`.\n"
        "2. In minishop/shipping.py add to ShippingCalculator the method "
        "`ship_date_for(self, order_time, cutoff_hour=14, holidays=())` taking a datetime and "
        "returning the date the order ships: the order's own date if that date is a business day "
        "(not a weekend, not in holidays) and `order_time.hour < cutoff_hour`; otherwise "
        "`next_business_day` of the order's date.\n"
        "3. Add `estimate_delivery_for_order(self, order_time, region, method='standard', "
        "cutoff_hour=14, holidays=())` returning `estimate_delivery(...)` computed from the ship date "
        "above (same holidays).",
        '''from datetime import date, datetime

from minishop.dates import next_business_day
from minishop.shipping import ShippingCalculator


def test_next_business_day():
    assert next_business_day(date(2024, 3, 1)) == date(2024, 3, 4)
    assert next_business_day(date(2024, 3, 2)) == date(2024, 3, 4)
    assert next_business_day(date(2024, 3, 4)) == date(2024, 3, 5)
    assert next_business_day(date(2024, 3, 1), holidays=[date(2024, 3, 4)]) == date(2024, 3, 5)
    assert next_business_day(date(2024, 3, 1), holidays=[date(2024, 3, 4), date(2024, 3, 5)]) == date(2024, 3, 6)


def test_ship_date_for():
    calc = ShippingCalculator()
    assert calc.ship_date_for(datetime(2024, 3, 1, 13, 59)) == date(2024, 3, 1)
    assert calc.ship_date_for(datetime(2024, 3, 1, 14, 0)) == date(2024, 3, 4)
    assert calc.ship_date_for(datetime(2024, 3, 2, 9, 0)) == date(2024, 3, 4)
    assert calc.ship_date_for(datetime(2024, 3, 4, 9, 0), holidays=[date(2024, 3, 4)]) == date(2024, 3, 5)
    assert calc.ship_date_for(datetime(2024, 3, 1, 16, 0), cutoff_hour=17) == date(2024, 3, 1)
    assert calc.ship_date_for(datetime(2024, 3, 1, 9, 0), cutoff_hour=8) == date(2024, 3, 4)


def test_estimate_delivery_for_order():
    calc = ShippingCalculator()
    assert calc.estimate_delivery_for_order(datetime(2024, 3, 1, 15, 0), "CA") == date(2024, 3, 7)
    assert calc.estimate_delivery_for_order(datetime(2024, 3, 1, 9, 0), "CA", "express") == date(2024, 3, 4)
    assert calc.estimate_delivery_for_order(
        datetime(2024, 3, 1, 9, 0), "CA", holidays=[date(2024, 3, 5)]
    ) == date(2024, 3, 7)
''',
        solution={
            "minishop/dates.py": base_text("minishop/dates.py")
            + '''

def next_business_day(d, holidays=()):
    """First business day strictly after d."""
    holidays = set(holidays)
    current = d + timedelta(days=1)
    while is_weekend(current) or current in holidays:
        current += timedelta(days=1)
    return current
''',
            "minishop/shipping.py": patch(
                "minishop/shipping.py",
                ("from .dates import add_business_days", "from .dates import add_business_days, is_weekend, next_business_day"),
                (
                    "    def amount_to_free_shipping(self, subtotal):",
                    "    def ship_date_for(self, order_time, cutoff_hour=14, holidays=()):\n"
                    "        day = order_time.date()\n"
                    "        if (\n"
                    "            not is_weekend(day)\n"
                    "            and day not in set(holidays)\n"
                    "            and order_time.hour < cutoff_hour\n"
                    "        ):\n"
                    "            return day\n"
                    "        return next_business_day(day, holidays)\n\n"
                    "    def estimate_delivery_for_order(\n"
                    "        self, order_time, region, method=\"standard\", cutoff_hour=14, holidays=()\n"
                    "    ):\n"
                    "        ship = self.ship_date_for(order_time, cutoff_hour, holidays)\n"
                    "        return self.estimate_delivery(ship, region, method, holidays)\n\n"
                    "    def amount_to_free_shipping(self, subtotal):",
                ),
            ),
        },
    )

    # ---------------------------------------------------------------- t22
    reports_new = base_text("minishop/reports.py") + '''

def revenue_by_category_csv(report):
    """CSV text: category,revenue,share sorted by revenue (desc), then name."""
    by_cat = report.revenue_by_category()
    shares = report.category_share()
    ordered = sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["category", "revenue", "share"])
    for cat, revenue in ordered:
        writer.writerow([cat, f"{revenue:.2f}", f"{shares.get(cat, 0.0):.4f}"])
    return buf.getvalue()
'''
    cli_new = patch(
        "minishop/cli.py",
        (
            "from .reports import SalesReport, render_summary, render_top_products",
            "from .reports import SalesReport, render_summary, render_top_products, revenue_by_category_csv",
        ),
        (
            "    p.add_argument(\"--top\", type=int, default=5)\n",
            "    p.add_argument(\"--top\", type=int, default=5)\n"
            "    p.add_argument(\"--by-category\", action=\"store_true\", help=\"print revenue by category as csv\")\n",
        ),
        (
            "    print(render_summary(report), file=out)\n    print(\"\", file=out)\n"
            "    print(render_top_products(report, args.top), file=out)\n",
            "    if args.by_category:\n"
            "        out.write(revenue_by_category_csv(report))\n"
            "    else:\n"
            "        print(render_summary(report), file=out)\n"
            "        print(\"\", file=out)\n"
            "        print(render_top_products(report, args.top), file=out)\n",
        ),
    )
    add(
        "t22_category_csv_report", "feature",
        "spans reports + cli; needs to learn report aggregation helpers and cli structure",
        "Add a revenue-by-category CSV export.\n"
        "1. In minishop/reports.py add `revenue_by_category_csv(report)` returning CSV text (header "
        "`category,revenue,share`, LF line endings, one row per category). Revenue is the report's "
        "revenue_by_category value formatted with two decimals; share is that category's fraction "
        "of total (as in report.category_share()) formatted with four decimals. Rows are sorted by "
        "revenue descending, ties by category name ascending. A report with no orders yields just "
        "the header line.\n"
        "2. In minishop/cli.py give the `report` command a `--by-category` flag. With the flag the "
        "command prints exactly that CSV text (and nothing else on stdout) for the orders in the "
        "file; without it the existing output is unchanged. Exit code behaviour stays the same.",
        '''import io

from minishop import cli
from minishop.csv_io import export_orders
from minishop.reports import SalesReport, revenue_by_category_csv
from tests.conftest import make_order, utc


def orders():
    return [
        make_order("O1", "C1", utc(2024, 3, 1), [("A", 2, "10.00", "tools")]),
        make_order("O2", "C2", utc(2024, 3, 2), [("B", 1, "45.00", "books"), ("C", 1, "10.00", "tools")]),
        make_order("O3", "C3", utc(2024, 3, 3), [("E", 9, "9.00", "toys")], status="cancelled"),
        make_order("O4", "C1", utc(2024, 3, 4), [("D", 3, "5.00", "food")]),
    ]


EXPECTED = (
    "category,revenue,share\\n"
    "books,45.00,0.5000\\n"
    "tools,30.00,0.3333\\n"
    "food,15.00,0.1667\\n"
)


def test_csv_text():
    assert revenue_by_category_csv(SalesReport(orders())) == EXPECTED


def test_tie_and_empty():
    tie = [make_order("O1", "C1", utc(2024, 3, 1), [("A", 1, "10.00", "zeta"), ("B", 1, "10.00", "alpha")])]
    assert revenue_by_category_csv(SalesReport(tie)).splitlines() == [
        "category,revenue,share", "alpha,10.00,0.5000", "zeta,10.00,0.5000"]
    assert revenue_by_category_csv(SalesReport([])) == "category,revenue,share\\n"


def test_cli_flag(tmp_path):
    p = tmp_path / "orders.csv"
    p.write_text(export_orders(orders()), encoding="utf-8")
    out = io.StringIO()
    assert cli.main(["report", str(p), "--by-category"], out) == 0
    assert out.getvalue() == EXPECTED


def test_cli_default_unchanged(tmp_path):
    p = tmp_path / "orders.csv"
    p.write_text(export_orders(orders()), encoding="utf-8")
    out = io.StringIO()
    assert cli.main(["report", str(p)], out) == 0
    assert "Orders:        3" in out.getvalue()
    assert "category,revenue,share" not in out.getvalue()
''',
        solution={"minishop/reports.py": reports_new, "minishop/cli.py": cli_new},
    )

    # ---------------------------------------------------------------- t23
    inv_new = patch(
        "minishop/inventory.py",
        (
            "    def release(self, res_id):",
            "    def reserve_many(self, items, now):\n"
            "        \"\"\"Reserve several (sku, quantity) pairs atomically.\"\"\"\n"
            "        self.expire_reservations(now)\n"
            "        wanted = {}\n"
            "        for sku, quantity in items:\n"
            "            if quantity <= 0:\n"
            "                raise ValidationError(\"quantity must be positive\")\n"
            "            wanted[sku] = wanted.get(sku, 0) + quantity\n"
            "        for sku, quantity in wanted.items():\n"
            "            avail = self.available(sku)\n"
            "            if quantity > avail:\n"
            "                raise OutOfStockError(sku, quantity, avail)\n"
            "        return [self.reserve(sku, quantity, now) for sku, quantity in items]\n\n"
            "    def release(self, res_id):",
        ),
    )
    orders_new = patch(
        "minishop/orders.py",
        (
            "    # -- lifecycle -------------------------------------------------------",
            "    def availability(self, cart):\n"
            "        \"\"\"Per-SKU stock check for the items in a cart.\"\"\"\n"
            "        report = {}\n"
            "        for item in cart.items:\n"
            "            available = self.inventory.available(item.sku)\n"
            "            report[item.sku] = {\n"
            "                \"requested\": item.quantity,\n"
            "                \"available\": available,\n"
            "                \"ok\": item.quantity <= available,\n"
            "            }\n"
            "        return report\n\n"
            "    # -- lifecycle -------------------------------------------------------",
        ),
    )
    add(
        "t23_reserve_many_availability", "feature",
        "spans inventory + orders; atomicity and aggregation semantics",
        "Add bulk reservation and a cart availability check.\n"
        "1. In minishop/inventory.py add `Inventory.reserve_many(self, items, now)` where `items` is "
        "a list of `(sku, quantity)` pairs. It expires old reservations first (like `reserve`), "
        "then reserves every pair and returns the list of reservation ids in the same order as "
        "`items`. It is atomic: if the pairs cannot all be satisfied it raises OutOfStockError and "
        "creates no reservation at all. Quantities for the same SKU repeated in `items` are added "
        "together for the availability check, and the OutOfStockError carries that SKU's total "
        "requested quantity and its available quantity. The first SKU (in order of first "
        "appearance) that cannot be satisfied is the one reported. A quantity <= 0 raises "
        "ValidationError.\n"
        "2. In minishop/orders.py add `OrderService.availability(self, cart)` returning a dict "
        "keyed by SKU with `{'requested': <cart quantity>, 'available': <inventory.available(sku)>, "
        "'ok': <requested <= available>}` for each item in the cart.",
        '''from datetime import datetime, timedelta

import pytest

from minishop.errors import OutOfStockError, ValidationError
from minishop.inventory import Inventory
from minishop.orders import OrderService
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def inv():
    i = Inventory(reservation_ttl_minutes=10)
    i.set_stock("A", 5)
    i.set_stock("B", 3)
    return i


def test_reserve_many_ok():
    i = inv()
    ids = i.reserve_many([("A", 2), ("B", 3), ("A", 1)], NOW)
    assert len(ids) == 3
    assert i.reservation(ids[1]).sku == "B" and i.reservation(ids[1]).quantity == 3
    assert i.available("A") == 2 and i.available("B") == 0


def test_reserve_many_atomic_and_aggregated():
    i = inv()
    with pytest.raises(OutOfStockError) as exc:
        i.reserve_many([("A", 3), ("B", 1), ("A", 3)], NOW)
    assert exc.value.sku == "A" and exc.value.requested == 6 and exc.value.available == 5
    assert i.available("A") == 5 and i.available("B") == 3
    assert i.reserved("A") == 0 and i.reserved("B") == 0


def test_first_failing_sku_reported_and_invalid_qty():
    i = inv()
    with pytest.raises(OutOfStockError) as exc:
        i.reserve_many([("B", 9), ("A", 9)], NOW)
    assert exc.value.sku == "B"
    with pytest.raises(ValidationError):
        i.reserve_many([("A", 0)], NOW)


def test_reserve_many_expires_old():
    i = inv()
    i.reserve("A", 5, NOW)
    later = NOW + timedelta(minutes=11)
    assert len(i.reserve_many([("A", 5)], later)) == 1


def test_availability(cart):
    inventory = Inventory()
    inventory.set_stock("WID-1", 20)
    inventory.set_stock("BOK-3", 5)
    svc = OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inventory)
    assert svc.availability(cart) == {
        "WID-1": {"requested": 3, "available": 20, "ok": True},
        "BOK-3": {"requested": 2, "available": 5, "ok": True},
    }
    inventory.reserve("BOK-3", 4, NOW)
    out = svc.availability(cart)
    assert out["BOK-3"] == {"requested": 2, "available": 1, "ok": False}
    assert out["WID-1"]["ok"] is True
''',
        solution={"minishop/inventory.py": inv_new, "minishop/orders.py": orders_new},
    )

    # ---------------------------------------------------------------- t24
    config_new = patch(
        "minishop/config.py",
        ("import os\n\nfrom .errors import ConfigError", "import os\nfrom decimal import Decimal, InvalidOperation\n\nfrom .errors import ConfigError"),
        (
            "    def get_bool(self, section, key, default=False):",
            "    def get_decimal(self, section, key, default=None):\n"
            "        raw = self.get(section, key)\n"
            "        if raw is None:\n"
            "            return default\n"
            "        try:\n"
            "            return Decimal(str(raw).strip())\n"
            "        except InvalidOperation:\n"
            "            raise ConfigError(f\"[{section}] {key} is not a decimal: {raw!r}\")\n\n"
            "    def get_bool(self, section, key, default=False):",
        ),
    ) + '''

def load_layered(paths, overrides=None):
    """Load several config files in order; later files override earlier keys."""
    data = {}
    for path in paths:
        if not os.path.exists(path):
            raise ConfigError(f"config file not found: {path}")
        ext = os.path.splitext(path)[1].lower()
        if ext == ".ini":
            layer = _read_ini(path)
        elif ext == ".json":
            layer = _read_json(path)
        else:
            raise ConfigError(f"unsupported config type: {ext}")
        merge_into(data, layer)
    cfg = Config(data)
    if overrides:
        merge_into(cfg._data, overrides)
    return cfg
'''
    cli_new = patch(
        "minishop/cli.py",
        ("from .config import load_config", "from .config import load_layered"),
        (
            "    parser.add_argument(\"--config\", default=None, help=\"path to .ini or .json config\")",
            "    parser.add_argument(\"--config\", action=\"append\", default=None, help=\"path to .ini or .json config (repeatable)\")",
        ),
        ("        cfg = load_config(args.config)", "        cfg = load_layered(args.config or [])"),
    )
    add(
        "t24_layered_config", "feature",
        "spans config + cli; must follow how ini/json readers and argparse wiring work",
        "Add layered configuration.\n"
        "1. In minishop/config.py add `Config.get_decimal(self, section, key, default=None)` returning "
        "a `decimal.Decimal` built from the string value (the `default` is returned unchanged when "
        "the key is missing; an invalid number raises ConfigError).\n"
        "2. In minishop/config.py add a module-level `load_layered(paths, overrides=None)` that loads "
        "each path in order (.ini or .json, as `load_config` does) and merges them key by key so that "
        "later files override earlier ones while keeping keys that only an earlier file defines; "
        "`overrides` is applied last. A missing file raises ConfigError, an empty `paths` list "
        "returns the defaults.\n"
        "3. In minishop/cli.py make the global `--config` option repeatable and use "
        "`load_layered` so that `minishop --config a.ini --config b.json config-show` shows the "
        "merged configuration. With no `--config` the behaviour is unchanged.",
        '''import io
import json
from decimal import Decimal

import pytest

from minishop import cli
from minishop.config import Config, load_layered
from minishop.errors import ConfigError


def test_get_decimal():
    cfg = Config({"shipping": {"free_threshold": "100.10", "bad": "x1"}})
    assert cfg.get_decimal("shipping", "free_threshold") == Decimal("100.10")
    assert isinstance(cfg.get_decimal("shipping", "free_threshold"), Decimal)
    assert cfg.get_decimal("shipping", "missing") is None
    assert cfg.get_decimal("shipping", "missing", Decimal("1")) == Decimal("1")
    with pytest.raises(ConfigError):
        cfg.get_decimal("shipping", "bad")


def write(tmp_path):
    a = tmp_path / "a.ini"
    a.write_text("[shop]\\nname = Base\\ncurrency = EUR\\n[pricing]\\nmax_discount_percent = 30\\n")
    b = tmp_path / "b.json"
    b.write_text(json.dumps({"shop": {"name": "Override"}, "shipping": {"handling_fee": 2}}))
    return str(a), str(b)


def test_load_layered_order(tmp_path):
    a, b = write(tmp_path)
    cfg = load_layered([a, b])
    assert cfg.get("shop", "name") == "Override"
    assert cfg.get("shop", "currency") == "EUR"
    assert cfg.get_int("pricing", "max_discount_percent") == 30
    assert cfg.get_float("shipping", "handling_fee") == 2.0
    cfg2 = load_layered([b, a])
    assert cfg2.get("shop", "name") == "Base"
    assert load_layered([a, b], overrides={"shop": {"name": "CLI"}}).get("shop", "name") == "CLI"


def test_load_layered_edge_cases(tmp_path):
    assert load_layered([]).get("shop", "name") == "Minishop"
    with pytest.raises(ConfigError):
        load_layered([str(tmp_path / "nope.ini")])


def test_cli_repeatable_config(tmp_path):
    a, b = write(tmp_path)
    out = io.StringIO()
    assert cli.main(["--config", a, "--config", b, "config-show"], out) == 0
    text = out.getvalue()
    assert "name = Override" in text
    assert "currency = EUR" in text
    assert "handling_fee = 2" in text
    out = io.StringIO()
    assert cli.main(["config-show"], out) == 0
    assert "name = Minishop" in out.getvalue()
''',
        solution={"minishop/config.py": config_new, "minishop/cli.py": cli_new},
    )

    # ---------------------------------------------------------------- t25
    eventlog_new = patch(
        "minishop/eventlog.py",
        ("from .dates import parse_datetime", "from .dates import parse_datetime\nfrom .errors import ValidationError"),
        (
            "    def read(self):\n        return read_events(self.path)\n",
            "    def read(self):\n        return read_events(self.path)\n\n"
            "    def read_all(self):\n        return read_all_events(self.path)\n",
        ),
    ) + '''

def read_all_events(path):
    """Events from the rotated file (older) followed by the current file."""
    return read_events(path + ".1") + read_events(path)


def summarize_events(events, bucket="day"):
    """Count events per UTC time bucket; keys sorted ascending."""
    formats = {"day": "%Y-%m-%d", "hour": "%Y-%m-%dT%H"}
    if bucket not in formats:
        raise ValidationError(f"unknown bucket: {bucket}")
    counts = {}
    for ev in events:
        key = parse_datetime(ev["ts"]).strftime(formats[bucket])
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))
'''
    cli_new = patch(
        "minishop/cli.py",
        (
            "from .errors import ShopError",
            "from .errors import ShopError\nfrom .eventlog import read_all_events, summarize_events",
        ),
        (
            "    sub.add_parser(\"config-show\", help=\"print effective configuration\")",
            "    p = sub.add_parser(\"events-summary\", help=\"count events per time bucket\")\n"
            "    p.add_argument(\"path\")\n"
            "    p.add_argument(\"--bucket\", choices=[\"day\", \"hour\"], default=\"day\")\n\n"
            "    sub.add_parser(\"config-show\", help=\"print effective configuration\")",
        ),
        (
            "COMMANDS = {",
            "def cmd_events_summary(args, cfg, out):\n"
            "    counts = summarize_events(read_all_events(args.path), args.bucket)\n"
            "    for key, n in counts.items():\n"
            "        print(f\"{key} {n}\", file=out)\n"
            "    return 0\n\n\n"
            "COMMANDS = {\n    \"events-summary\": cmd_events_summary,",
        ),
    )
    add(
        "t25_event_log_summary", "feature",
        "spans eventlog + cli; rotation semantics and timezone handling must be understood",
        "Add event summaries.\n"
        "1. In minishop/eventlog.py add a module-level `read_all_events(path)` that returns the "
        "events of the rotated file `path + '.1'` (if it exists; it holds the older events) followed "
        "by the events of `path`, and an `EventLog.read_all()` method that does this for the log's "
        "own path. Malformed lines are skipped as in `read_events`.\n"
        "2. Add module-level `summarize_events(events, bucket='day')` returning a dict that maps a "
        "time bucket string to the number of events in it, sorted by key. The bucket is computed "
        "from each event's `ts` converted to UTC: `'day'` -> `YYYY-MM-DD`, `'hour'` -> "
        "`YYYY-MM-DDTHH`. Any other bucket value raises ValidationError.\n"
        "3. In minishop/cli.py add a command `events-summary PATH [--bucket day|hour]` (default day) "
        "that prints one line per bucket in the form `<bucket> <count>` using `read_all_events`, and "
        "returns 0.",
        '''import io
import json

import pytest

from minishop import cli
from minishop.errors import ValidationError
from minishop.eventlog import EventLog, read_all_events, summarize_events


def rec(ts, event="e"):
    return json.dumps({"ts": ts, "event": event})


def write_logs(tmp_path):
    base = tmp_path / "ev.jsonl"
    (tmp_path / "ev.jsonl.1").write_text(
        rec("2024-03-01T23:30:00-05:00", "old1") + "\\nnot json\\n" + rec("2024-03-02T10:00:00+00:00", "old2") + "\\n"
    )
    base.write_text(
        rec("2024-03-02T10:59:59Z", "new1") + "\\n" + rec("2024-03-03T00:00:00+00:00", "new2")
        + "\\n\\n" + rec("2024-03-03T00:30:00+00:00", "new3") + "\\n"
    )
    return str(base)


def test_read_all_order(tmp_path):
    path = write_logs(tmp_path)
    assert [e["event"] for e in read_all_events(path)] == ["old1", "old2", "new1", "new2", "new3"]
    assert [e["event"] for e in EventLog(path).read_all()] == ["old1", "old2", "new1", "new2", "new3"]


def test_read_all_without_rotated_file(tmp_path):
    p = tmp_path / "only.jsonl"
    p.write_text(rec("2024-03-02T10:00:00Z") + "\\n")
    assert len(read_all_events(str(p))) == 1
    assert read_all_events(str(tmp_path / "missing.jsonl")) == []


def test_summarize(tmp_path):
    events = read_all_events(write_logs(tmp_path))
    assert summarize_events(events) == {"2024-03-02": 3, "2024-03-03": 2}
    assert summarize_events(events, "hour") == {
        "2024-03-02T04": 1, "2024-03-02T10": 2, "2024-03-03T00": 2}
    assert summarize_events([]) == {}
    with pytest.raises(ValidationError):
        summarize_events(events, "week")


def test_cli(tmp_path):
    path = write_logs(tmp_path)
    out = io.StringIO()
    assert cli.main(["events-summary", path], out) == 0
    assert out.getvalue().splitlines() == ["2024-03-02 3", "2024-03-03 2"]
    out = io.StringIO()
    assert cli.main(["events-summary", path, "--bucket", "hour"], out) == 0
    assert out.getvalue().splitlines() == ["2024-03-02T04 1", "2024-03-02T10 2", "2024-03-03T00 2"]
''',
        solution={"minishop/eventlog.py": eventlog_new, "minishop/cli.py": cli_new},
    )

    # ---------------------------------------------------------------- t26
    text_new = base_text("minishop/textutils.py") + '''

def parse_query(text):
    """Split a search string into ({key: value}, [terms])."""
    filters = {}
    terms = []
    for token in text.split():
        key, sep, value = token.partition(":")
        if sep and value and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            filters[key.lower()] = value
        else:
            terms.append(token)
    return filters, terms
'''
    orders_new = patch(
        "minishop/orders.py",
        (
            "from .money import ZERO, to_money",
            "from .money import ZERO, to_money\nfrom .textutils import parse_query",
        ),
        (
            "    def add_note(self, order_id, text):",
            "    def search(self, query):\n"
            "        \"\"\"Orders matching a query like 'status:paid customer:C1 gift'.\"\"\"\n"
            "        filters, terms = parse_query(query)\n"
            "        for key in filters:\n"
            "            if key not in (\"status\", \"customer\", \"region\"):\n"
            "                raise ValidationError(f\"unknown filter: {key}\")\n"
            "        found = []\n"
            "        for order in self._orders.values():\n"
            "            if \"status\" in filters and order.status != filters[\"status\"].lower():\n"
            "                continue\n"
            "            if \"customer\" in filters and order.customer_id.lower() != filters[\"customer\"].lower():\n"
            "                continue\n"
            "            if \"region\" in filters and order.region.lower() != filters[\"region\"].lower():\n"
            "                continue\n"
            "            parts = [order.id] + order.notes\n"
            "            parts += [l.sku for l in order.lines] + [l.name for l in order.lines]\n"
            "            haystack = \" \".join(parts).lower()\n"
            "            if all(t.lower() in haystack for t in terms):\n"
            "                found.append(order)\n"
            "        return found\n\n"
            "    def add_note(self, order_id, text):",
        ),
    )
    add(
        "t26_order_search", "feature",
        "spans textutils + orders; query semantics (filters vs terms, case rules) given precisely",
        "Add order search.\n"
        "1. In minishop/textutils.py add `parse_query(text)` returning a tuple `(filters, terms)`. The "
        "text is split on whitespace; a token of the form `key:value` (key made of letters, digits "
        "and underscores and not starting with a digit; value non-empty; split at the FIRST colon) is "
        "a filter stored as `filters[key.lower()] = value` (value unchanged, later duplicates win); "
        "every other token (including ones like `k:` or `:x`) is appended unchanged to `terms`. "
        "`parse_query('')` is `({}, [])`.\n"
        "2. In minishop/orders.py add `OrderService.search(self, query)` returning the matching orders "
        "in creation order. Supported filter keys: `status`, `customer` (the customer id) and "
        "`region`, each compared case-insensitively and exactly. Any other filter key raises "
        "ValidationError. Every term must be contained, case-insensitively, in the text made of the "
        "order id, its notes, and the sku and name of its lines (a term matches if it is found in "
        "any of these). An empty query returns all orders.",
        '''from datetime import datetime

import pytest

from minishop.errors import ValidationError
from minishop.inventory import Inventory
from minishop.models import Customer
from minishop.orders import OrderService
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator
from minishop.textutils import parse_query

NOW = datetime(2024, 5, 10, 12, 0)


def test_parse_query():
    assert parse_query("status:paid foo customer:C1 bar") == ({"status": "paid", "customer": "C1"}, ["foo", "bar"])
    assert parse_query("") == ({}, [])
    assert parse_query("   ") == ({}, [])
    assert parse_query("STATUS:Paid") == ({"status": "Paid"}, [])
    assert parse_query("a:b:c") == ({"a": "b:c"}, [])
    assert parse_query("k: :x 9a:b") == ({}, ["k:", ":x", "9a:b"])
    assert parse_query("region:ca region:ny") == ({"region": "ny"}, [])


@pytest.fixture
def svc_and_orders(cart):
    inv = Inventory()
    inv.set_stock("WID-1", 100)
    inv.set_stock("BOK-3", 100)
    svc = OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inv)
    c1 = Customer("C1", "Ann", "ann@example.com")
    c2 = Customer("C2", "Bob", "bob@example.com")
    o1 = svc.create_order(c1, cart, NOW, region="CA")
    o2 = svc.create_order(c2, cart, NOW, region="NY")
    o3 = svc.create_order(c1, cart, NOW, region="NY")
    svc.add_note(o1.id, "Gift wrap please")
    svc.add_note(o2.id, "call before delivery")
    svc.mark_paid(o1.id)
    return svc, (o1, o2, o3)


def ids(orders):
    return [o.id for o in orders]


def test_filters(svc_and_orders):
    svc, (o1, o2, o3) = svc_and_orders
    assert ids(svc.search("status:paid")) == [o1.id]
    assert ids(svc.search("STATUS:PENDING")) == [o2.id, o3.id]
    assert ids(svc.search("customer:c1")) == [o1.id, o3.id]
    assert ids(svc.search("region:ny")) == [o2.id, o3.id]
    assert ids(svc.search("customer:C1 region:NY")) == [o3.id]


def test_terms(svc_and_orders):
    svc, (o1, o2, o3) = svc_and_orders
    assert ids(svc.search("gift")) == [o1.id]
    assert ids(svc.search("GIFT WRAP")) == [o1.id]
    assert ids(svc.search("widget")) == [o1.id, o2.id, o3.id]
    assert ids(svc.search("bok-3 status:pending")) == [o2.id, o3.id]
    assert ids(svc.search("o-0002")) == [o2.id]
    assert ids(svc.search("gift delivery")) == []
    assert svc.search("nomatch") == []
    assert ids(svc.search("")) == [o1.id, o2.id, o3.id]


def test_unknown_filter(svc_and_orders):
    svc, _ = svc_and_orders
    with pytest.raises(ValidationError):
        svc.search("color:red")
''',
        solution={"minishop/textutils.py": text_new, "minishop/orders.py": orders_new},
    )

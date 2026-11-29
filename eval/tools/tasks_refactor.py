from framework import add, base_text, patch

SEP = "# ---------------------------------------------------------------------------\n"


def swap_def(text, name, new_src):
    start = text.index(f"def {name}(")
    end = text.find("\n\n\n", start)
    if end == -1:
        end = len(text)
    return text[:start] + new_src.rstrip("\n") + text[end:]


def build():
    # ---------------------------------------------------------------- t27
    tax_text = base_text("minishop/tax.py")
    assert "tax_on_amount" in tax_text and "tax_included_in" in tax_text
    tax_new = tax_text.replace("tax_on_amount", "tax_exclusive").replace("tax_included_in", "tax_inclusive")
    tax_new = tax_new.replace(
        "from decimal import Decimal\n", "import warnings\nfrom decimal import Decimal\n", 1
    )
    tax_new = patch(
        "minishop/tax.py",
        text=tax_new,
        *[
            (
                "    def line_tax(self, net_amount, region, category=\"general\", taxable=True):",
                "    def tax_on_amount(self, amount, region):\n"
                "        \"\"\"Deprecated alias of tax_exclusive.\"\"\"\n"
                "        warnings.warn(\n"
                "            \"tax_on_amount is deprecated, use tax_exclusive\", DeprecationWarning, stacklevel=2\n"
                "        )\n"
                "        return self.tax_exclusive(amount, region)\n\n"
                "    def tax_included_in(self, gross, region):\n"
                "        \"\"\"Deprecated alias of tax_inclusive.\"\"\"\n"
                "        warnings.warn(\n"
                "            \"tax_included_in is deprecated, use tax_inclusive\", DeprecationWarning, stacklevel=2\n"
                "        )\n"
                "        return self.tax_inclusive(gross, region)\n\n"
                "    def line_tax(self, net_amount, region, category=\"general\", taxable=True):",
            )
        ],
    )
    tests_new = base_text("tests/test_tax_ship_inv.py").replace("tax_on_amount", "tax_exclusive").replace(
        "tax_included_in", "tax_inclusive"
    )
    add(
        "t27_rename_tax_methods", "refactor",
        "rename must be applied consistently across module internals and tests while old names keep working",
        "Refactor the tax API naming. In minishop/tax.py rename `TaxCalculator.tax_on_amount` to "
        "`tax_exclusive` and `TaxCalculator.tax_included_in` to `tax_inclusive` (same arguments, same "
        "results). Keep the old names as thin deprecated aliases that still return the same values "
        "but emit a `DeprecationWarning` (use `warnings.warn(..., DeprecationWarning, stacklevel=2)`). "
        "All internal callers and existing tests must be switched to the new names so that normal use "
        "of the library (line_tax, order_tax, order_tax_on_total, apply_to_lines, grand_total) emits "
        "no DeprecationWarning, and no code or test outside the alias definitions may reference the "
        "old names any more.",
        '''import glob
import os
import warnings
from datetime import date
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.pricing import PricingEngine
from minishop.tax import TaxCalculator


def test_new_names_work():
    t = TaxCalculator()
    assert t.tax_exclusive("100.00", "CA") == Decimal("7.25")
    assert t.tax_exclusive("50", "NY") == Decimal("4.44")
    assert t.tax_inclusive("120.00", "EU") == Decimal("20.00")


def test_old_names_deprecated_but_working():
    t = TaxCalculator()
    with pytest.warns(DeprecationWarning):
        assert t.tax_on_amount("100.00", "CA") == Decimal("7.25")
    with pytest.warns(DeprecationWarning):
        assert t.tax_included_in("120.00", "EU") == Decimal("20.00")


def test_normal_use_is_warning_free(cart):
    res = PricingEngine().price(cart, today=date(2024, 5, 10))
    t = TaxCalculator()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert t.line_tax(Decimal("50"), "NY", "tools") == Decimal("4.44")
        assert t.line_tax(Decimal("120"), "EU", "tools") == Decimal("20.00")
        assert t.order_tax(res.lines, "CA") == Decimal("2.18")
        assert t.order_tax_on_total(res.lines, "CA") == Decimal("2.18")
        assert t.order_tax_on_total(res.lines, "EU") == t.tax_inclusive(Decimal("30.00"), "EU")
        assert t.apply_to_lines(res.lines, "CA")["WID-1"] == Decimal("2.18")
        assert t.grand_total(res.lines, "CA") == Decimal("63.18")


def test_no_stale_references():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    stale = []
    for path in glob.glob(os.path.join(root, "minishop", "*.py")) + glob.glob(os.path.join(root, "tests", "test_*.py")):
        name = os.path.basename(path)
        if name == "tax.py" or name.startswith("test_hidden"):
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if "tax_on_amount" in text or "tax_included_in" in text:
            stale.append(name)
    assert stale == []
''',
        solution={"minishop/tax.py": tax_new, "tests/test_tax_ship_inv.py": tests_new},
    )

    # ---------------------------------------------------------------- t28
    csv_text = base_text("minishop/csv_io.py")
    csv_text = swap_def(
        csv_text, "export_products",
        '''def rows_to_csv(header, rows):
    """Render a header and rows as CSV text with LF line endings."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def export_products(products):
    return rows_to_csv(
        PRODUCT_COLUMNS,
        [
            [
                p.sku,
                p.name,
                f"{p.price:.2f}",
                p.category,
                p.weight_kg,
                "true" if p.taxable else "false",
                "" if p.cost is None else f"{p.cost:.2f}",
            ]
            for p in products
        ],
    )''',
    )
    csv_text = swap_def(
        csv_text, "export_orders",
        '''def export_orders(orders):
    rows = []
    for o in orders:
        for line in o.lines:
            rows.append(
                [
                    o.id,
                    o.customer_id,
                    o.created_at.isoformat(),
                    o.status,
                    o.region,
                    line.sku,
                    line.name,
                    line.quantity,
                    f"{line.unit_price:.2f}",
                    line.category,
                    f"{line.discount:.2f}",
                    f"{line.tax:.2f}",
                ]
            )
    return rows_to_csv(ORDER_COLUMNS, rows)''',
    )
    rep = base_text("minishop/reports.py")
    rep = rep.replace("import csv\nimport io\nimport math\n", "import math\n", 1)
    rep = rep.replace(
        "from .errors import ValidationError\n", "from .csv_io import rows_to_csv\nfrom .errors import ValidationError\n", 1
    )
    rep = swap_def(
        rep, "daily_csv",
        '''def daily_csv(report, start=None, end=None):
    """CSV text with date,orders,revenue columns."""
    series = report.revenue_by_day(start, end)
    counts = report.orders_by_day(start, end)
    rows = [[d.isoformat(), counts.get(d, 0), f"{v:.2f}"] for d, v in series.items()]
    return rows_to_csv(["date", "orders", "revenue"], rows)''',
    )
    rep = swap_def(
        rep, "orders_csv",
        '''def orders_csv(orders):
    """CSV export of orders, one row per order."""
    rows = [
        [
            o.id,
            o.customer_id,
            o.created_at.isoformat() if o.created_at else "",
            o.status,
            o.region,
            f"{o.subtotal:.2f}",
            f"{o.discount_total:.2f}",
            f"{o.tax_total:.2f}",
            f"{o.shipping:.2f}",
            f"{o.total:.2f}",
        ]
        for o in orders
    ]
    header = ["id", "customer", "created", "status", "region", "subtotal", "discount", "tax", "shipping", "total"]
    return rows_to_csv(header, rows)''',
    )
    assert "csv.writer" not in rep
    add(
        "t28_dedupe_csv_writers", "refactor",
        "four near-duplicate CSV writers across csv_io and reports must be unified without changing output",
        "The CSV writing code is duplicated in four places (csv_io.export_products, "
        "csv_io.export_orders, reports.daily_csv, reports.orders_csv). Refactor: add "
        "`rows_to_csv(header, rows)` to minishop/csv_io.py, returning CSV text (header row first, "
        "then every row, LF line endings, standard csv quoting) and make all four functions use it. "
        "After the refactor `csv.writer` must be used only inside `rows_to_csv` (nowhere else in the "
        "minishop package), and the output of the four existing functions must stay byte-for-byte the "
        "same as before.",
        '''import glob
import os
from datetime import date
from decimal import Decimal

from minishop.csv_io import export_orders, export_products, rows_to_csv
from minishop.models import Product
from minishop.reports import SalesReport, daily_csv, orders_csv
from tests.conftest import make_order, utc


def test_rows_to_csv():
    assert rows_to_csv(["a", "b"], [[1, "x,y"], ["q\\"r", ""]]) == 'a,b\\n1,"x,y"\\n"q""r",\\n'
    assert rows_to_csv(["only"], []) == "only\\n"


def test_export_products_unchanged():
    ps = [Product("A-1", "Alpha, big", "1.5", "tools", 0.5, True, cost="0.75"),
          Product("A-2", "Beta", "2", "books", 0.0, False)]
    assert export_products(ps) == (
        "sku,name,price,category,weight_kg,taxable,cost\\n"
        'A-1,"Alpha, big",1.50,tools,0.5,true,0.75\\n'
        "A-2,Beta,2.00,books,0.0,false,\\n"
    )


def orders():
    return [
        make_order("O1", "C1", utc(2024, 3, 1), [("A", 2, "10.00", "tools"), ("B", 1, "5.50", "books")], shipping="4.00"),
        make_order("O2", "C2", utc(2024, 3, 3), [("A", 1, "10.00", "tools")]),
    ]


def test_export_orders_unchanged():
    lines = export_orders(orders()).splitlines()
    assert lines[0] == "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax"
    assert lines[1] == "O1,C1,2024-03-01T12:00:00+00:00,paid,CA,A,A,2,10.00,tools,0.00,0.00"
    assert len(lines) == 4


def test_report_csvs_unchanged():
    text = orders_csv(orders())
    assert text.splitlines() == [
        "id,customer,created,status,region,subtotal,discount,tax,shipping,total",
        "O1,C1,2024-03-01T12:00:00+00:00,paid,CA,25.50,0.00,0.00,4.00,29.50",
        "O2,C2,2024-03-03T12:00:00+00:00,paid,CA,10.00,0.00,0.00,0.00,10.00",
    ]
    r = SalesReport(orders())
    assert daily_csv(r).splitlines() == [
        "date,orders,revenue",
        "2024-03-01,1,29.50",
        "2024-03-02,0,0.00",
        "2024-03-03,1,10.00",
    ]
    assert orders_csv([]) == "id,customer,created,status,region,subtotal,discount,tax,shipping,total\\n"


def test_csv_writer_only_in_helper():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hits = {}
    for path in glob.glob(os.path.join(root, "minishop", "*.py")):
        with open(path, encoding="utf-8") as fh:
            n = fh.read().count("csv.writer")
        if n:
            hits[os.path.basename(path)] = n
    assert hits == {"csv_io.py": 1}
''',
        solution={"minishop/csv_io.py": csv_text, "minishop/reports.py": rep},
    )

    # ---------------------------------------------------------------- t29
    rep = base_text("minishop/reports.py")
    head = SEP + "# statistics helpers\n" + SEP
    start = rep.index(head)
    end = rep.index(SEP + "# SalesReport\n")
    block = rep[rep.index("def mean(values):"):end].rstrip("\n") + "\n"
    stats_src = (
        '"""Plain statistics helpers (no dependency on the rest of the package)."""\n'
        "import math\nfrom collections import Counter\n\nfrom .errors import ValidationError\n\n\n"
        + block
    )
    rep_new = rep[:start] + rep[end:]
    rep_new = rep_new.replace(
        "from .textutils import pad_table\n",
        "from .stats import (\n    cumulative,\n    growth_rate,\n    histogram,\n    mean,\n    median,\n    moving_average,\n"
        "    percentile,\n    stdev,\n    top_n,\n)\nfrom .textutils import pad_table\n",
        1,
    )
    assert "def median(" not in rep_new and "from .stats import" in rep_new
    add(
        "t29_extract_stats_module", "refactor",
        "must move ~100 lines of helpers out of a 600-line module and keep every import path working",
        "Extract the generic statistics helpers from minishop/reports.py into a new module "
        "minishop/stats.py: `mean`, `median`, `percentile`, `stdev`, `moving_average`, `growth_rate`, "
        "`cumulative`, `histogram` and `top_n`. They must be defined in stats.py (not copied) and "
        "imported into reports.py so that `from minishop.reports import median` and the other old "
        "import paths keep working and refer to the very same function objects. stats.py must not "
        "import from reports.py. Behaviour of every function stays exactly the same.",
        '''import inspect
from decimal import Decimal

import pytest

from minishop import reports, stats
from minishop.errors import ValidationError

NAMES = ["mean", "median", "percentile", "stdev", "moving_average", "growth_rate",
         "cumulative", "histogram", "top_n"]


@pytest.mark.parametrize("name", NAMES)
def test_defined_in_stats_and_reexported(name):
    fn = getattr(stats, name)
    assert fn.__module__ == "minishop.stats"
    assert getattr(reports, name) is fn


def test_reports_no_longer_defines_them():
    src = inspect.getsource(reports)
    for name in NAMES:
        assert f"def {name}(" not in src


def test_stats_does_not_import_reports():
    assert "import reports" not in inspect.getsource(stats)
    assert "from .reports" not in inspect.getsource(stats)


def test_behaviour_unchanged():
    assert stats.mean([1, 2, 3, 4]) == 2.5 and stats.mean([]) == 0.0
    assert stats.median([5, 1, 3]) == 3 and stats.median([1, 2, 3, 4]) == 2.5
    assert stats.percentile([10, 20], 25) == 12.5
    with pytest.raises(ValidationError):
        stats.percentile([1], 101)
    assert stats.stdev([2, 4, 4, 4, 5, 5, 7, 9]) == pytest.approx(2.13809, rel=1e-4)
    assert stats.moving_average([1, 2, 3, 4], 2) == [1.0, 1.5, 2.5, 3.5]
    assert stats.growth_rate(Decimal("100"), Decimal("150")) == 0.5
    assert stats.growth_rate(0, 1) is None
    assert stats.cumulative([1, 2, 3]) == [1, 3, 6]
    assert stats.histogram([1, 9, 10, 25], 10) == {0: 2, 10: 1, 20: 1}
    assert stats.top_n({"a": 1, "b": 3, "c": 3}, 2) == [("b", 3), ("c", 3)]


def test_report_still_uses_helpers():
    from tests.conftest import make_order, utc
    r = reports.SalesReport([make_order("O1", "C1", utc(2024, 3, 1), [("A", 2, "10.00", "x")])])
    assert r.top_products(1) == [("A", Decimal("20.00"))]
    assert r.order_value_percentile(50) == 20.0
    assert reports.order_value_buckets(r.orders, 10) == {20: 1}
''',
        solution={"minishop/stats.py": stats_src, "minishop/reports.py": rep_new},
    )

    # ---------------------------------------------------------------- t30
    status_src = '''"""Order status constants shared by models, orders and reports."""

PENDING = "pending"
PAID = "paid"
SHIPPED = "shipped"
DELIVERED = "delivered"
CANCELLED = "cancelled"
REFUNDED = "refunded"

ALL_STATUSES = (PENDING, PAID, SHIPPED, DELIVERED, CANCELLED, REFUNDED)

# statuses that count towards revenue
COUNTED = (PAID, SHIPPED, DELIVERED)

TRANSITIONS = {
    PENDING: {PAID, CANCELLED},
    PAID: {SHIPPED, CANCELLED, REFUNDED},
    SHIPPED: {DELIVERED, REFUNDED},
    DELIVERED: {REFUNDED},
    CANCELLED: set(),
    REFUNDED: set(),
}
'''
    models_new = patch(
        "minishop/models.py",
        ("from .money import ZERO, to_money\n", "from .money import ZERO, to_money\nfrom .status import ALL_STATUSES, PENDING\n"),
        ('ORDER_STATUSES = ("pending", "paid", "shipped", "delivered", "cancelled", "refunded")', "ORDER_STATUSES = ALL_STATUSES"),
        ('    status: str = "pending"', "    status: str = PENDING"),
    )
    orders_new = patch(
        "minishop/orders.py",
        (
            "from .money import ZERO, to_money\n",
            "from .money import ZERO, to_money\n"
            "from .status import CANCELLED, COUNTED, DELIVERED, PAID, REFUNDED, SHIPPED, TRANSITIONS\n",
        ),
        (
            'TRANSITIONS = {\n    "pending": {"paid", "cancelled"},\n    "paid": {"shipped", "cancelled", "refunded"},\n'
            '    "shipped": {"delivered", "refunded"},\n    "delivered": {"refunded"},\n    "cancelled": set(),\n'
            '    "refunded": set(),\n}\n\n\n',
            "",
        ),
        ('        return self.transition(order_id, "paid")', "        return self.transition(order_id, PAID)"),
        ('        return self.transition(order_id, "shipped")', "        return self.transition(order_id, SHIPPED)"),
        ('        return self.transition(order_id, "delivered")', "        return self.transition(order_id, DELIVERED)"),
        ('        self.transition(order_id, "cancelled")', "        self.transition(order_id, CANCELLED)"),
        ('            self.transition(order_id, "refunded")', "            self.transition(order_id, REFUNDED)"),
        ('    def revenue(self, statuses=("paid", "shipped", "delivered")):', "    def revenue(self, statuses=COUNTED):"),
    )
    reports_new = patch(
        "minishop/reports.py",
        ("from .textutils import pad_table\n", "from .status import CANCELLED, COUNTED, PENDING, REFUNDED\nfrom .textutils import pad_table\n"),
        ('COUNTED_STATUSES = ("paid", "shipped", "delivered")', "COUNTED_STATUSES = COUNTED"),
        ('o.status == "refunded"', "o.status == REFUNDED"),
        ('o.status == "cancelled"', "o.status == CANCELLED"),
        ('        if o.status != "pending":', "        if o.status != PENDING:"),
        ('        if o.status == "pending" and', "        if o.status == PENDING and"),
    )
    add(
        "t30_status_constants", "refactor",
        "magic status strings and the transition table are spread across models, orders and reports",
        "Order status strings are scattered as literals across minishop/models.py, minishop/orders.py "
        "and minishop/reports.py. Refactor: create minishop/status.py defining the string constants "
        "`PENDING`, `PAID`, `SHIPPED`, `DELIVERED`, `CANCELLED`, `REFUNDED` (values 'pending', 'paid', "
        "'shipped', 'delivered', 'cancelled', 'refunded'), the tuple `ALL_STATUSES` (in that order), "
        "the tuple `COUNTED` (paid, shipped, delivered) and the `TRANSITIONS` dict now living in "
        "orders.py. Then make `models.ORDER_STATUSES`, `orders.TRANSITIONS` and "
        "`reports.COUNTED_STATUSES` the very same objects as `status.ALL_STATUSES`, "
        "`status.TRANSITIONS` and `status.COUNTED`, and replace every raw status literal "
        "('pending', 'paid', 'shipped', 'delivered', 'cancelled', 'refunded') in models.py, orders.py "
        "and reports.py by the constants. Behaviour must not change.",
        '''import os
import re
from datetime import datetime

import pytest

from minishop import models, orders, reports, status
from minishop.errors import InvalidTransitionError
from minishop.inventory import Inventory
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

NOW = datetime(2024, 5, 10, 12, 0)


def test_constants():
    assert (status.PENDING, status.PAID, status.SHIPPED) == ("pending", "paid", "shipped")
    assert (status.DELIVERED, status.CANCELLED, status.REFUNDED) == ("delivered", "cancelled", "refunded")
    assert status.ALL_STATUSES == ("pending", "paid", "shipped", "delivered", "cancelled", "refunded")
    assert status.COUNTED == ("paid", "shipped", "delivered")
    assert status.TRANSITIONS["paid"] == {"shipped", "cancelled", "refunded"}
    assert status.TRANSITIONS["cancelled"] == set()


def test_same_objects():
    assert models.ORDER_STATUSES is status.ALL_STATUSES
    assert orders.TRANSITIONS is status.TRANSITIONS
    assert reports.COUNTED_STATUSES is status.COUNTED


def test_no_literals_left():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    pattern = re.compile(r"[\\"'](pending|paid|shipped|delivered|cancelled|refunded)[\\"']")
    for name in ("models.py", "orders.py", "reports.py"):
        with open(os.path.join(root, "minishop", name), encoding="utf-8") as fh:
            assert pattern.findall(fh.read()) == [], name


def test_behaviour_unchanged(cart, customer):
    inv = Inventory()
    inv.set_stock("WID-1", 20)
    inv.set_stock("BOK-3", 20)
    svc = orders.OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inv)
    o = svc.create_order(customer, cart, NOW)
    assert o.status == "pending"
    svc.mark_paid(o.id)
    svc.ship(o.id)
    with pytest.raises(InvalidTransitionError):
        svc.cancel(o.id)
    svc.deliver(o.id)
    assert svc.revenue() == o.total
    svc.refund(o.id)
    assert o.status == "refunded"
    assert svc.revenue() == 0
    o2 = svc.create_order(customer, cart, NOW)
    svc.cancel(o2.id)
    r = reports.SalesReport(svc.all_orders())
    assert r.order_count() == 0
    assert r.cancellation_rate() == 0.5 and r.refund_rate() == 0.5
    assert models.Order("X", "C", []).status == "pending"
''',
        solution={
            "minishop/status.py": status_src,
            "minishop/models.py": models_new,
            "minishop/orders.py": orders_new,
            "minishop/reports.py": reports_new,
        },
    )

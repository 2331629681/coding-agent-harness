"""h09: messy orders export (diagnosis/multimodule): money formats, status case, duplicates, regions."""
import io
import os
import random
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

import hard_logs as hl
from hard_tasks_1 import m2

HIDDEN = '''import io
import os
from datetime import datetime
from decimal import Decimal

import pytest

from minishop import cli
from minishop.csv_io import import_orders, import_products
from minishop.errors import ValidationError
from minishop.money import parse_money
from minishop.reports import SalesReport

D = Decimal
HEADER = "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax\\n"


@pytest.mark.parametrize("text,want", [
    ("12.5", "12.50"), ("$1,234.50", "1234.50"), ("1,234", "1234.00"), ("12,5", "12.50"),
    ("12,50", "12.50"), ("0,99", "0.99"), ("1.234,50", "1234.50"), ("1,234,567", "1234567.00"),
    ("1.234.567,89", "1234567.89"), ("-12,50", "-12.50"), (" $ 7,25 ", "7.25"), ("1,299.00", "1299.00"),
    ("1,299", "1299.00"), ("1234,5", "1234.50"), ("100", "100.00"),
])
def test_parse_money_formats(text, want):
    assert parse_money(text) == D(want)


@pytest.mark.parametrize("text", ["1,2,3", "1,23,456", "12,345,67", "abc", "", "1.2.3", "--5", "12,"])
def test_parse_money_rejects(text):
    with pytest.raises(ValidationError):
        parse_money(text)


def test_products_with_decimal_comma(tmp_path):
    text = 'sku,name,price,category,weight_kg,taxable,cost\\nA-1,Alpha,"12,50",tools,1,true,"7,25"\\n'
    res = import_products(text)
    assert res.ok and res.items[0].price == D("12.50") and res.items[0].cost == D("7.25")


def test_status_and_region_are_normalised():
    text = HEADER + (
        "o1,C1,2024-03-01T10:00:00+00:00,PAID,ca,WID-1,Widget,1,10.00,tools,0.00,0.73\\n"
        "o2,C1,2024-03-01T11:00:00+00:00, Shipped ,  ny ,WID-1,Widget,1,10.00,tools,0.00,0.89\\n"
        "o3,C1,2024-03-01T12:00:00+00:00,Delivered,Tx,WID-1,Widget,1,10.00,tools,0.00,0.63\\n"
        "o4,C1,2024-03-01T13:00:00+00:00,,wa,WID-1,Widget,1,10.00,tools,0.00,0.65\\n"
    )
    res = import_orders(text)
    assert res.ok
    assert [o.status for o in res.items] == ["paid", "shipped", "delivered", "pending"]
    assert [o.region for o in res.items] == ["CA", "NY", "TX", "WA"]
    rep = SalesReport(res.items)
    assert rep.order_count() == 3
    assert rep.tax_summary() == {"CA": D("0.73"), "NY": D("0.89"), "TX": D("0.63")}


def test_unknown_status_is_a_row_error():
    text = HEADER + (
        "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,1,10.00,tools,0.00,0.73\\n"
        "o2,C1,2024-03-01T10:00:00+00:00,on hold,CA,WID-1,Widget,1,10.00,tools,0.00,0.73\\n"
    )
    res = import_orders(text)
    assert [o.id for o in res.items] == ["o1"]
    assert len(res.errors) == 1 and res.errors[0].line == 3 and "status" in res.errors[0].message


def test_exact_duplicate_rows_are_ignored_and_counted():
    row1 = "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,2,10.00,tools,0.00,1.45\\n"
    row2 = "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,BOK-3,Book,1,15.50,books,0.00,0.00\\n"
    bad = "o2,C2,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,0,10.00,tools,0.00,0.00\\n"
    res = import_orders(HEADER + row1 + row2 + row1 + "o3,C3,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,1,10.00,tools,0.00,0.73\\n"
                        + bad + bad + row2.replace("1.45", "1.45"))
    assert [o.id for o in res.items] == ["o1", "o3"]
    assert [l.sku for l in res.items[0].lines] == ["WID-1", "BOK-3"]
    assert res.items[0].item_count() == 3
    assert res.duplicates == 3
    assert len(res.errors) == 1 and res.errors[0].line == 6


def test_same_sku_twice_with_different_values_is_kept():
    a = "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,1,10.00,tools,0.00,0.73\\n"
    b = "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,2,10.00,tools,0.00,1.45\\n"
    res = import_orders(HEADER + a + b)
    assert res.duplicates == 0 and res.items[0].item_count() == 3


def test_cli_report_mentions_duplicates(tmp_path):
    row = "o1,C1,2024-03-01T10:00:00+00:00,paid,CA,WID-1,Widget,1,\\"10,00\\",tools,0.00,0.73\\n"
    path = tmp_path / "o.csv"
    path.write_text(HEADER + row + row, encoding="utf-8")
    buf = io.StringIO()
    assert cli.main(["report", str(path)], out=buf) == 0
    out = buf.getvalue()
    assert "Revenue:       $10.73" in out
    assert out.rstrip("\\n").endswith("1 duplicate row ignored")
    path.write_text(HEADER + row + row + row, encoding="utf-8")
    buf = io.StringIO()
    cli.main(["report", str(path)], out=buf)
    assert "2 duplicate rows ignored" in buf.getvalue()
    path.write_text(HEADER + row, encoding="utf-8")
    buf = io.StringIO()
    cli.main(["report", str(path)], out=buf)
    assert "duplicate" not in buf.getvalue()


def test_march_export_matches_finance():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    expected = {}
    with open(os.path.join(root, "data", "finance_expected.txt"), encoding="utf-8") as fh:
        for line in fh:
            if "=" in line:
                k, v = line.strip().split("=", 1)
                expected[k] = v
    res = import_orders(os.path.join(root, "data", "orders_march.csv"))
    rep = SalesReport(res.items)
    assert rep.order_count() == int(expected["counted_orders"])
    assert rep.total_revenue() == D(expected["revenue"])
    assert res.duplicates == int(expected["duplicate_rows"])
    assert len(res.errors) == int(expected["bad_rows"])
    for region, tax in rep.tax_summary().items():
        assert tax == D(expected["tax_" + region]), region
    assert set("tax_" + r for r in rep.tax_summary()) == {k for k in expected if k.startswith("tax_")}
'''

PROMPT = (
    "Finance says our order report disagrees with their ledger for March. data/orders_march.csv is the export that "
    "was fed to the report tool (`python -m minishop.cli report data/orders_march.csv`), data/finance_expected.txt "
    "holds the figures finance considers correct, logs/importer.log lists the rows the importer rejected and "
    "logs/app.log is the (noisy) application log of the reconciliation job, which only says that the numbers do not "
    "match. The export comes from several systems, so it is messy, and the cause is not one single thing. Find all "
    "causes and fix the code so that importing the file reproduces finance's numbers (counted orders, revenue, tax by "
    "region, number of duplicate rows, number of rejected rows). Required behaviour:\n"
    "- money values accept the formats found in the wild: '$' and surrounding spaces are ignored; if both ',' and '.' "
    "occur the right-most one is the decimal mark and the other is a thousands separator; a lone comma is a decimal "
    "mark when exactly one comma is present and 1-2 digits follow it ('12,50', '12,5'), otherwise commas are "
    "thousands separators and each group after the first must have exactly three digits ('1,234', '1,234,567'); a "
    "leading '-' is allowed; anything else (e.g. '1,2,3', '12,', empty) raises ValidationError.\n"
    "- order status is trimmed and lower-cased on import (an empty status still means pending); a status that is not "
    "one of the known order statuses makes the row a row error whose message mentions 'status'. Region is trimmed "
    "and upper-cased (empty still means CA).\n"
    "- rows that are exact duplicates of an earlier row of the same file (all columns equal after trimming, checked "
    "before anything else, valid or not) are ignored and counted in a new `ImportResult.duplicates` attribute (int, "
    "default 0); rows that merely share an order id and sku but differ in any value are kept. The `report` CLI "
    "command prints, after the top-products table and before any error summary, a line `1 duplicate row ignored` / "
    "`N duplicate rows ignored` when the count is greater than zero."
)


def register(api):
    rng = random.Random(909)
    prods = [("WID-1", "Widget", "10.00", "tools"), ("GAD-2", "Gadget", "24.99", "tools"),
             ("BOK-3", "Book", "15.50", "books"), ("TSH-4", "T-Shirt", "19.99", "clothing"),
             ("APL-5", "Apple Box", "8.25", "groceries"), ("LMP-7", "Lamp", "39.00", "home"),
             ("HDP-10", "Headphones", "89.90", "audio"), ("LAP-11", "Laptop", "1299.00", "electronics"),
             ("CAM-12", "Camera", "1849.50", "electronics"), ("PEN-8", "Pen", "1.20", "office")]
    rates = {"CA": "0.0725", "NY": "0.08875", "TX": "0.0625", "WA": "0.065", "OR": "0"}
    counted = ("paid", "shipped", "delivered")
    t = datetime(2024, 3, 1, tzinfo=timezone.utc)

    def money_text(value, style):
        """Render a Decimal as the export would; style 'dot' or 'comma'."""
        s = f"{value:.2f}"
        if style == "comma":
            ip, fp = s.split(".")
            if len(ip) > 3:
                ip = ip[:-3] + "." + ip[-3:] if rng.random() < 0.5 else ip
            return '"' + ip + "," + fp + '"'
        if value >= 1000 and rng.random() < 0.6:
            ip, fp = s.split(".")
            return '"' + ip[:-3] + "," + ip[-3:] + "." + fp + '"'
        return s

    hdr = "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax"
    out_rows = [hdr]
    revenue = Decimal("0")
    tax_by_region = defaultdict(lambda: Decimal("0"))
    counted_orders = 0
    dup_rows = 0
    bad_rows = 0
    for n in range(5200):
        t += timedelta(minutes=rng.randint(2, 12))
        oid = f"O-{80000 + n}"
        cid = f"C{rng.randint(1, 900):04d}"
        status = rng.choices(["paid", "shipped", "delivered", "cancelled", "pending", "refunded"],
                             [30, 20, 32, 6, 6, 6])[0]
        region = rng.choice(["CA", "NY", "TX", "WA", "OR"])
        shown_status, shown_region = status, region
        if rng.random() < 0.05:
            shown_status = rng.choice([status.upper(), status.capitalize(), " " + status + " "])
        if rng.random() < 0.05:
            shown_region = rng.choice([region.lower(), " " + region, region.capitalize()])
        comma_style = rng.random() < 0.04
        total = Decimal("0")
        tax_sum = Decimal("0")
        emitted = []
        good_lines = 0
        for sku, name, price, cat in rng.sample(prods, rng.randint(1, 4)):
            qty = rng.randint(1, 4)
            gross = Decimal(price) * qty
            disc = m2(gross * rng.choice([0, 0, 10, 20]) / 100)
            tax = m2((gross - disc) * Decimal(rates[region]))
            bad = rng.random() < 0.004
            if bad:
                qty_text = rng.choice(["0", "", "x"])
                bad_rows += 1
            else:
                qty_text = str(qty)
                good_lines += 1
                total += gross - disc + tax
                tax_sum += tax
            style = "comma" if comma_style else "dot"
            row = (f"{oid},{cid},{t.isoformat()},{shown_status},{shown_region},{sku},{name},{qty_text},"
                   f"{money_text(Decimal(price), style)},{cat},{money_text(disc, style)},{money_text(tax, style)}")
            emitted.append(row)
            if rng.random() < 0.012:
                emitted.append(row)       # exact duplicate (re-export overlap)
                dup_rows += 1
        out_rows.extend(emitted)
        if status in counted and good_lines:
            counted_orders += 1
            revenue += total
            tax_by_region[region] += tax_sum
    # an order whose only rows were all bad would not be an order; ensure accounting stays consistent
    csv_text = "\n".join(out_rows) + "\n"

    # Run the *pristine* importer to produce the importer log and the (wrong) figure the report shows today.
    base = os.path.join(api.EVAL, "base_repo")
    sys.path.insert(0, base)
    for name in [n for n in sys.modules if n == "minishop" or n.startswith("minishop.")]:
        del sys.modules[name]
    from minishop.csv_io import import_orders
    from minishop.reports import SalesReport
    res = import_orders(csv_text)
    wrong = SalesReport(res.items)
    wrong_revenue = wrong.total_revenue()
    wrong_orders = wrong.order_count()
    sys.path.remove(base)
    for name in [n for n in sys.modules if n == "minishop" or n.startswith("minishop.")]:
        del sys.modules[name]

    # recompute expected figures with the same rules the reference solution applies (bad rows excluded)
    importer_lines = []
    for err in res.errors:
        ts = (datetime(2024, 4, 2, 2, 0, 0) + timedelta(seconds=err.line // 40)).strftime("%Y-%m-%d %H:%M:%S")
        importer_lines.append(f"{ts}.{err.line % 1000:03d} WARN  importer: line {err.line}: {err.message}")

    def hook(ctx):
        r = ctx.rng
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid}", 40)
        if r.random() < 0.05:
            ctx.log("WARN ", f"importer: skipped empty line in feed {r.choice(['shopA', 'shopB', 'pos'])}", 41)

    app, acc, _ = hl.generate(909, hl.DAY0 + timedelta(days=31), 7000, hook, gap_ms=(2000, 30000),
                              checkout_share=0.18, order_start=95000)
    app.append(f"2024-04-02 02:10:11.402 WARN  [-] reconcile: march export: report shows {wrong_orders} counted "
               f"orders / revenue {wrong_revenue}, finance ledger differs (see data/finance_expected.txt)")
    app.sort()
    expected = [f"counted_orders={counted_orders}", f"revenue={revenue}", f"duplicate_rows={dup_rows}",
                f"bad_rows={bad_rows}"] + [f"tax_{r}={tax_by_region[r]}" for r in sorted(tax_by_region)]
    files = {
        "logs/app.log": hl.text_of(app),
        "logs/importer.log": hl.text_of(importer_lines),
        "data/orders_march.csv": csv_text,
        "data/finance_expected.txt": "# figures from the finance ledger, March 2024\n" + "\n".join(expected) + "\n",
    }

    solution = {
        "minishop/money.py": api.patch(
            "minishop/money.py",
            ('''    cleaned = str(text).strip().replace("$", "").replace(",", "")
    if not cleaned:
        raise ValidationError("empty money value")
    return to_money(cleaned)''', '''    cleaned = "".join(str(text).replace("$", "").split())
    if not cleaned:
        raise ValidationError("empty money value")
    sign = ""
    if cleaned[0] == "-":
        sign, cleaned = "-", cleaned[1:]
    if not cleaned or not (cleaned[0].isdigit() or cleaned[0] in ".,"):
        raise ValidationError(f"not a money value: {text!r}")
    has_comma, has_dot = "," in cleaned, "." in cleaned
    if has_comma and has_dot:
        if cleaned.rfind(",") > cleaned.rfind("."):
            thousands, decimal = ".", ","
        else:
            thousands, decimal = ",", "."
        head, _, tail = cleaned.rpartition(decimal)
        if decimal in head or not tail.isdigit() or not _groups_ok(head.split(thousands)):
            raise ValidationError(f"not a money value: {text!r}")
        cleaned = head.replace(thousands, "") + "." + tail
    elif has_comma:
        parts = cleaned.split(",")
        if len(parts) == 2 and 1 <= len(parts[1]) <= 2 and parts[0].isdigit() and parts[1].isdigit():
            cleaned = parts[0] + "." + parts[1]
        elif _groups_ok(parts):
            cleaned = "".join(parts)
        else:
            raise ValidationError(f"not a money value: {text!r}")
    return to_money(sign + cleaned)


def _groups_ok(parts):
    """First group 1+ digits, every following group exactly three digits."""
    if not parts or not parts[0].isdigit():
        return False
    return all(len(p) == 3 and p.isdigit() for p in parts[1:])'''),
        ),
        "minishop/csv_io.py": api.patch(
            "minishop/csv_io.py",
            ("from .models import Order, OrderLine, Product\n",
             "from .models import ORDER_STATUSES, Order, OrderLine, Product\n"),
            ("class ImportResult:\n    items: list = field(default_factory=list)\n    errors: list = field(default_factory=list)\n",
             "class ImportResult:\n    items: list = field(default_factory=list)\n    errors: list = field(default_factory=list)\n"
             "    duplicates: int = 0\n"),
            ('''    result = ImportResult()
    grouped = OrderedDict()
    for lineno, row, too_long in _read_rows(source):
        try:
            if too_long:
                raise ValidationError("too many columns")
            order_id = _require(row, "order_id")''',
             '''    result = ImportResult()
    grouped = OrderedDict()
    seen_rows = set()
    for lineno, row, too_long in _read_rows(source):
        fingerprint = tuple(row.items())
        if fingerprint in seen_rows:
            result.duplicates += 1
            continue
        seen_rows.add(fingerprint)
        try:
            if too_long:
                raise ValidationError("too many columns")
            order_id = _require(row, "order_id")
            status = (row.get("status") or "pending").lower()
            if status not in ORDER_STATUSES:
                raise ValidationError(f"unknown status {row.get('status')!r}")'''),
            ('''                status=row.get("status") or "pending",''', '''                status=status,'''),
            ('''                region=row.get("region") or "CA",''', '''                region=(row.get("region") or "CA").upper(),'''),
        ),
        "minishop/cli.py": api.patch(
            "minishop/cli.py",
            ("from .money import format_money, parse_money\n",
             "from .money import format_money, parse_money\nfrom .textutils import pluralize\n"),
            ('''    print(render_top_products(report, args.top), file=out)
''', '''    print(render_top_products(report, args.top), file=out)
    if result.duplicates:
        print(f"{pluralize(result.duplicates, 'duplicate row')} ignored", file=out)
'''),
        ),
    }
    api.add(
        "h09_messy_orders_export", "hard_multimodule",
        "1.6MB export with 4 independent data-format problems + 2MB noisy logs; fixes in money/csv_io/cli; verify against finance figures",
        PROMPT, HIDDEN, files=files, solution=solution)

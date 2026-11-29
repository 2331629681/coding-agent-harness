"""h08: customer segment report + CLI command (feature, long precise spec)."""
import random
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from hard_tasks_1 import m2

HIDDEN = '''import csv
import io
import os
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

import pytest

from minishop import cli
from minishop.csv_io import export_orders
from minishop.errors import ValidationError
from minishop.models import Order, OrderLine
from minishop.money import format_money
from minishop.reports import SalesReport, render_segments, segments_csv
from minishop.textutils import pad_table

D = Decimal
TODAY = date(2024, 3, 31)
ORDER = ["vip", "new", "active", "at_risk", "lapsed"]


def mk(oid, cust, days_ago, total, status="paid", hour=12):
    when = datetime(2024, 3, 31, hour, 0, tzinfo=timezone.utc) - timedelta(days=days_ago)
    return Order(id=oid, customer_id=cust, lines=[OrderLine("WID-1", "Widget", 1, D(total), "tools")],
                 status=status, created_at=when, region="CA")


def scenario():
    return [
        # vip: three orders, 600.00 in total, last one long ago
        mk("a1", "V1", 200, "200.00"), mk("a2", "V1", 150, "200.00"), mk("a3", "V1", 120, "200.00"),
        # just below the vip total -> falls through to recency (last order 10 days ago -> active)
        mk("b1", "V2", 40, "200.00"), mk("b2", "V2", 20, "200.00"), mk("b3", "V2", 10, "99.99"),
        # vip needs three *counted* orders: two of three are cancelled -> only one counted, 20 days ago -> new
        mk("c1", "V3", 20, "900.00"), mk("c2", "V3", 22, "900.00", "cancelled"), mk("c3", "V3", 23, "900.00", "pending"),
        # new: single order within recent window (bounds inclusive)
        mk("d1", "N1", 5, "10.00"), mk("d2", "N2", 30, "20.00"),
        # at risk: single order 31 and exactly 90 days ago
        mk("e1", "R1", 31, "30.00"), mk("e2", "R2", 90, "40.00"),
        # lapsed: 91 days
        mk("f1", "L1", 91, "50.00"),
        # active: two orders, last 3 days ago
        mk("g1", "A1", 60, "60.00"), mk("g2", "A1", 3, "70.00"),
        # future orders are ignored altogether; the customer then only has the old order
        mk("h1", "F1", 100, "15.00"), mk("h2", "F1", -2, "999.00"),
        mk("h3", "F2", -1, "5.00"),
        # same calendar day as today counts (recency 0)
        mk("i1", "T1", 0, "12.34", hour=23),
    ]


def test_customer_segments_membership():
    seg = SalesReport(scenario()).customer_segments(TODAY)
    assert list(seg) == ORDER
    assert seg["vip"] == ["V1"]
    assert seg["new"] == ["N1", "N2", "T1", "V3"]
    assert seg["active"] == ["A1", "V2"]
    assert seg["at_risk"] == ["R1", "R2"]
    assert seg["lapsed"] == ["F1", "L1"]


def test_parameters_recent_days_and_vip_threshold():
    rep = SalesReport(scenario())
    seg = rep.customer_segments(TODAY, recent_days=10)
    assert seg == {"vip": ["V1"], "new": ["N1", "T1"], "active": ["A1", "V2"],
                   "at_risk": ["N2", "V3"], "lapsed": ["F1", "L1", "R1", "R2"]}
    # V2 has three counted orders worth exactly 499.99
    seg = rep.customer_segments(TODAY, recent_days=10, vip_min_total=D("499.99"))
    assert seg["vip"] == ["V1", "V2"]
    assert seg["new"] == ["N1", "T1"]
    assert seg["active"] == ["A1"]
    assert rep.customer_segments(TODAY, vip_min_total="499.995")["vip"] == ["V1"]
    with pytest.raises(ValidationError):
        rep.customer_segments(TODAY, recent_days=0)
    with pytest.raises(ValidationError):
        rep.customer_segments("2024-03-31")


def test_empty_report_has_all_segments():
    rep = SalesReport([])
    assert rep.customer_segments(TODAY) == {k: [] for k in ORDER}
    rows = rep.segment_summary(TODAY)
    assert [r["segment"] for r in rows] == ORDER
    assert all(r["customers"] == 0 and r["revenue"] == D("0.00") and r["share"] == D("0.0000")
               and r["avg_order"] == D("0.00") and r["orders"] == 0 for r in rows)


def test_segment_summary_numbers():
    rows = {r["segment"]: r for r in SalesReport(scenario()).segment_summary(TODAY)}
    # counted, non-future revenue
    total = (D("600.00") + D("200.00") + D("200.00") + D("99.99") + D("900.00") + D("10.00") + D("20.00")
             + D("30.00") + D("40.00") + D("50.00") + D("60.00") + D("70.00") + D("15.00") + D("12.34"))
    assert rows["vip"]["revenue"] == D("600.00") and rows["vip"]["orders"] == 3 and rows["vip"]["customers"] == 1
    assert rows["vip"]["avg_order"] == D("200.00")
    assert rows["new"]["customers"] == 4 and rows["new"]["orders"] == 4
    assert rows["new"]["revenue"] == D("900.00") + D("10.00") + D("20.00") + D("12.34")
    assert rows["active"]["orders"] == 5 and rows["active"]["revenue"] == D("200.00") + D("200.00") + D("99.99") + D("60.00") + D("70.00")
    assert rows["active"]["avg_order"] == (rows["active"]["revenue"] / 5).quantize(D("0.01"), ROUND_HALF_UP)
    assert rows["at_risk"]["revenue"] == D("70.00") and rows["at_risk"]["customers"] == 2
    assert rows["lapsed"]["revenue"] == D("65.00") and rows["lapsed"]["customers"] == 2
    for r in rows.values():
        assert r["share"] == (r["revenue"] / total).quantize(D("0.0001"), ROUND_HALF_UP)
    assert sum(r["revenue"] for r in rows.values()) == total


def test_share_rounds_half_up_not_bankers():
    orders = [mk("x1", "N1", 1, "12.25"), mk("x2", "L1", 200, "87.75")]
    rows = {r["segment"]: r for r in SalesReport(orders).segment_summary(TODAY)}
    assert rows["new"]["share"] == D("0.1225")
    text = render_segments(SalesReport(orders), TODAY)
    new_line = [l for l in text.split("\\n") if l.startswith("new")][0]
    assert "12.3%" in new_line  # 12.25 -> 12.3 (half-up), float formatting would give 12.2
    assert "87.8%" in [l for l in text.split("\\n") if l.startswith("lapsed")][0]


def test_render_and_csv_exact_format():
    rep = SalesReport(scenario())
    rows = rep.segment_summary(TODAY)
    want = pad_table(
        ["segment", "customers", "revenue", "share", "avg_order"],
        [[r["segment"], r["customers"], format_money(r["revenue"]),
          f"{(r['share'] * 100).quantize(D('0.1'), ROUND_HALF_UP)}%", format_money(r["avg_order"])] for r in rows])
    assert render_segments(rep, TODAY) == want
    assert render_segments(rep, TODAY, symbol="EUR ") == pad_table(
        ["segment", "customers", "revenue", "share", "avg_order"],
        [[r["segment"], r["customers"], format_money(r["revenue"], "EUR "),
          f"{(r['share'] * 100).quantize(D('0.1'), ROUND_HALF_UP)}%", format_money(r["avg_order"], "EUR ")] for r in rows])
    out = segments_csv(rep, TODAY)
    lines = out.split("\\n")
    assert lines[0] == "segment,customers,orders,revenue,share,avg_order"
    assert lines[-1] == "" and len(lines) == 7
    first = lines[1].split(",")
    assert first == ["vip", "1", "3", "600.00", f"{rows[0]['share']:.4f}", "200.00"]
    assert "\\r" not in out


def run_cli(*argv):
    buf = io.StringIO()
    code = cli.main(list(argv), out=buf)
    return code, buf.getvalue()


def test_cli_segments(tmp_path):
    path = tmp_path / "orders.csv"
    path.write_text(export_orders(scenario()), encoding="utf-8")
    rep = SalesReport(__import__("minishop.csv_io", fromlist=["x"]).import_orders(str(path)).items)
    code, out = run_cli("segments", str(path), "--today", "2024-03-31")
    assert code == 0 and out.rstrip("\\n") == render_segments(rep, TODAY)
    code, out = run_cli("segments", str(path), "--today", "2024-03-31", "--format", "csv", "--recent-days", "10",
                        "--vip-min", "499.99")
    assert code == 0 and out == segments_csv(rep, TODAY, recent_days=10, vip_min_total="499.99")
    code, out = run_cli("segments", str(path), "--today", "31/03/2024")
    assert code == 2 and out.startswith("error:")
    code, out = run_cli("segments", str(path), "--today", "2024-03-31", "--recent-days", "0")
    assert code == 2 and out.startswith("error:")


def test_cli_reports_bad_rows_after_table(tmp_path):
    text = export_orders(scenario()[:4])
    text += "z9,C9,not-a-date,paid,CA,WID-1,Widget,1,5.00,tools,0.00,0.00\\n"
    path = tmp_path / "orders.csv"
    path.write_text(text, encoding="utf-8")
    code, out = run_cli("segments", str(path), "--today", "2024-03-31")
    assert code == 1
    assert out.startswith("segment") and "bad row" in out


def test_sample_file_matches_independent_reference():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "orders_2024q1.csv")
    today = date(2024, 3, 20)
    totals, status, when, cust = defaultdict(D), {}, {}, {}
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            oid = row["order_id"]
            totals[oid] += D(row["unit_price"]) * int(row["quantity"]) - D(row["discount"]) + D(row["tax"])
            status[oid] = row["status"]
            when[oid] = datetime.fromisoformat(row["created_at"]).date()
            cust[oid] = row["customer_id"]
    per = {}
    for oid, t in totals.items():
        if status[oid] not in ("paid", "shipped", "delivered") or when[oid] > today:
            continue
        s = per.setdefault(cust[oid], [0, D("0"), when[oid]])
        s[0] += 1
        s[1] += t
        s[2] = max(s[2], when[oid])
    want = {k: [] for k in ORDER}
    for c, (n, tot, last) in per.items():
        rec = (today - last).days
        if tot >= 500 and n >= 3:
            seg = "vip"
        elif n == 1 and rec <= 30:
            seg = "new"
        elif rec <= 30:
            seg = "active"
        elif rec <= 90:
            seg = "at_risk"
        else:
            seg = "lapsed"
        want[seg].append(c)
    code, out = run_cli("segments", path, "--today", "2024-03-20", "--format", "csv")
    assert code == 0
    got = {r["segment"]: int(r["customers"]) for r in csv.DictReader(io.StringIO(out))}
    assert got == {k: len(v) for k, v in want.items()}
    assert sum(got.values()) == len(per) > 300
    assert SalesReport(__import__("minishop.csv_io", fromlist=["x"]).import_orders(path).items).customer_segments(today) == {
        k: sorted(v) for k, v in want.items()}
'''

PROMPT = (
    "Add customer segmentation to the sales reports and expose it on the CLI. All new report code goes in "
    "minishop/reports.py, the command in minishop/cli.py.\n"
    "1. `SalesReport.customer_segments(today, recent_days=30, vip_min_total='500')` returns a dict with exactly the "
    "keys vip, new, active, at_risk, lapsed (in this order), each mapping to the sorted list of customer ids in "
    "that segment. `today` must be a datetime.date (anything else, including strings, raises ValidationError); "
    "recent_days must be >= 1 (ValidationError); vip_min_total is anything money-like (to_money). Only the report's "
    "counted orders (its status filter) are considered, and orders created after `today` (compare the order's "
    "created_at.date() with today) are ignored entirely, so a customer who only has such orders appears nowhere. "
    "For each remaining customer let n = number of orders, total = sum of order totals, recency = (today - date of the "
    "customer's latest order) in days. The segment is the first rule that matches: vip if total >= vip_min_total and "
    "n >= 3 (whatever the recency); new if n == 1 and recency <= recent_days; active if recency <= recent_days; "
    "at_risk if recency <= 3 * recent_days; lapsed otherwise.\n"
    "2. `SalesReport.segment_summary(today, recent_days=30, vip_min_total='500')` returns a list of five dicts, one per "
    "segment in the order above, even if empty, with keys segment, customers (int), orders (int, orders of the "
    "segment's customers), revenue (Decimal, their total), share (Decimal: revenue divided by the revenue of all "
    "segmented customers, quantized to 4 decimals, ROUND_HALF_UP; 0.0000 when there is no revenue) and avg_order "
    "(Decimal money: revenue / orders rounded half-up to cents; 0.00 when there are no orders).\n"
    "3. `render_segments(report, today, recent_days=30, vip_min_total='500', symbol='$')` returns "
    "textutils.pad_table(['segment', 'customers', 'revenue', 'share', 'avg_order'], rows) with revenue and avg_order "
    "formatted by format_money(..., symbol) and share as a percentage with one decimal rounded HALF-UP from the "
    "exact Decimal share (for example 12.25% shows as '12.3%', which float formatting would get wrong) followed by "
    "'%'. `segments_csv(report, today, recent_days=30, vip_min_total='500')` returns CSV text (LF line endings, "
    "header segment,customers,orders,revenue,share,avg_order; revenue and avg_order with two decimals, share with "
    "four decimals, a trailing newline).\n"
    "4. CLI: `minishop segments PATH --today YYYY-MM-DD [--recent-days N] [--vip-min AMOUNT] [--format table|csv]` "
    "(defaults 30, 500, table). It imports PATH like the `report` command, prints the table or the CSV, and when "
    "the import had bad rows prints the usual error summary after it and returns 1; invalid arguments (bad date "
    "format, recent-days < 1) are reported like other ShopErrors ('error: ...', exit code 2). `--today` accepts the "
    "date formats of dates.parse_date.\n"
    "data/orders_2024q1.csv is a sizeable real-looking export you can try the command on."
)


def register(api):
    rng = random.Random(808)
    prods = [("WID-1", "Widget", "10.00", "tools"), ("GAD-2", "Gadget", "24.99", "tools"),
             ("BOK-3", "Book", "15.50", "books"), ("TSH-4", "T-Shirt", "19.99", "clothing"),
             ("APL-5", "Apple Box", "8.25", "groceries"), ("LMP-7", "Lamp", "39.00", "home"),
             ("HDP-10", "Headphones", "89.90", "audio")]
    t = datetime(2023, 12, 1, tzinfo=timezone.utc)
    hdr = "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax"
    rows = [hdr]
    custs = [f"C{i:04d}" for i in range(1, 700)]
    weights = [rng.choice([1, 1, 1, 2, 5, 12]) for _ in custs]
    for n in range(6500):
        t += timedelta(minutes=rng.randint(5, 25))
        cid = rng.choices(custs, weights)[0]
        status = rng.choices(["paid", "shipped", "delivered", "cancelled", "pending", "refunded"],
                             [30, 20, 32, 6, 4, 8])[0]
        for sku, name, price, cat in rng.sample(prods, rng.randint(1, 4)):
            qty = rng.randint(1, 5)
            gross = Decimal(price) * qty
            disc = m2(gross * rng.choice([0, 0, 10, 20]) / 100)
            tax = m2((gross - disc) * Decimal("0.0725"))
            rows.append(f"O-{50000 + n},{cid},{t.isoformat()},{status},{rng.choice(['CA', 'NY', 'TX'])},"
                        f"{sku},{name},{qty},{price},{cat},{disc},{tax}")
    files = {"data/orders_2024q1.csv": "\n".join(rows) + "\n"}

    reports = api.patch(
        "minishop/reports.py",
        ("from collections import Counter, defaultdict\nfrom datetime import date, timedelta\nfrom decimal import Decimal\n",
         "from collections import Counter, defaultdict\nfrom datetime import date, datetime, timedelta\n"
         "from decimal import Decimal, ROUND_HALF_UP\n"),
        ("    # -- money breakdowns --------------------------------------------------\n",
         SEG_METHODS + "    # -- money breakdowns --------------------------------------------------\n"),
        ("def render_top_products(report, n=5, by=\"revenue\", symbol=\"$\"):", SEG_FUNCS +
         "def render_top_products(report, n=5, by=\"revenue\", symbol=\"$\"):"),
    )
    cli_py = api.patch(
        "minishop/cli.py",
        ("from .reports import SalesReport, render_summary, render_top_products\n",
         "from .dates import parse_date\nfrom .reports import (\n    SalesReport, render_segments, render_summary, render_top_products, segments_csv,\n)\n"),
        ('    sub.add_parser("config-show", help="print effective configuration")\n',
         '    p = sub.add_parser("segments", help="customer segments of an orders csv")\n'
         '    p.add_argument("path")\n'
         '    p.add_argument("--today", required=True)\n'
         '    p.add_argument("--recent-days", type=int, default=30)\n'
         '    p.add_argument("--vip-min", default="500")\n'
         '    p.add_argument("--format", choices=["table", "csv"], default="table")\n\n'
         '    sub.add_parser("config-show", help="print effective configuration")\n'),
        ("def cmd_ship_quote(args, cfg, out):",
         'def cmd_segments(args, cfg, out):\n'
         '    today = parse_date(args.today)\n'
         '    result = import_orders(args.path)\n'
         '    report = SalesReport(result.items)\n'
         '    if args.format == "csv":\n'
         '        out.write(segments_csv(report, today, args.recent_days, args.vip_min))\n'
         '    else:\n'
         '        print(render_segments(report, today, args.recent_days, args.vip_min), file=out)\n'
         '    if not result.ok:\n'
         '        print(summarize_errors(result), file=out)\n'
         '        return 1\n'
         '    return 0\n\n\n'
         'def cmd_ship_quote(args, cfg, out):'),
        ('    "config-show": cmd_config_show,\n', '    "config-show": cmd_config_show,\n    "segments": cmd_segments,\n'),
    )
    api.add(
        "h08_customer_segments", "hard_feature",
        "Long precise spec (4 parts: segmentation rules, half-up percent formatting, CSV format, CLI error paths) + 1.3MB sample export to try it on",
        PROMPT, HIDDEN, files=files, solution={"minishop/reports.py": reports, "minishop/cli.py": cli_py})


SEG_METHODS = '''    # -- customer segments -----------------------------------------------
    SEGMENTS = ("vip", "new", "active", "at_risk", "lapsed")

    def _segment_stats(self, today, recent_days, vip_min_total):
        if isinstance(today, datetime) or not isinstance(today, date):
            raise ValidationError("today must be a date")
        if recent_days < 1:
            raise ValidationError("recent_days must be at least 1")
        vip_min = to_money(vip_min_total)
        per = {}
        for o in self.orders:
            day = o.created_at.date()
            if day > today:
                continue
            s = per.setdefault(o.customer_id, [0, ZERO, day])
            s[0] += 1
            s[1] += o.total
            s[2] = max(s[2], day)
        result = {}
        for cid, (n, total, last) in per.items():
            recency = (today - last).days
            if total >= vip_min and n >= 3:
                seg = "vip"
            elif n == 1 and recency <= recent_days:
                seg = "new"
            elif recency <= recent_days:
                seg = "active"
            elif recency <= 3 * recent_days:
                seg = "at_risk"
            else:
                seg = "lapsed"
            result[cid] = (seg, n, total)
        return result

    def customer_segments(self, today, recent_days=30, vip_min_total="500"):
        out = {name: [] for name in self.SEGMENTS}
        for cid, (seg, _n, _total) in self._segment_stats(today, recent_days, vip_min_total).items():
            out[seg].append(cid)
        for ids in out.values():
            ids.sort()
        return out

    def segment_summary(self, today, recent_days=30, vip_min_total="500"):
        stats = self._segment_stats(today, recent_days, vip_min_total)
        rows = {name: {"segment": name, "customers": 0, "orders": 0, "revenue": ZERO} for name in self.SEGMENTS}
        for seg, n, total in stats.values():
            row = rows[seg]
            row["customers"] += 1
            row["orders"] += n
            row["revenue"] += total
        grand = sum((r["revenue"] for r in rows.values()), ZERO)
        out = []
        for name in self.SEGMENTS:
            row = rows[name]
            share = (row["revenue"] / grand).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if grand else Decimal("0.0000")
            avg = to_money(row["revenue"] / row["orders"]) if row["orders"] else ZERO
            row["share"] = share
            row["avg_order"] = avg
            out.append(row)
        return out

'''

SEG_FUNCS = '''def _percent_text(share):
    return f"{(share * 100).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP)}%"


def render_segments(report, today, recent_days=30, vip_min_total="500", symbol="$"):
    rows = [
        [r["segment"], r["customers"], format_money(r["revenue"], symbol),
         _percent_text(r["share"]), format_money(r["avg_order"], symbol)]
        for r in report.segment_summary(today, recent_days, vip_min_total)
    ]
    return pad_table(["segment", "customers", "revenue", "share", "avg_order"], rows)


def segments_csv(report, today, recent_days=30, vip_min_total="500"):
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\\n")
    writer.writerow(["segment", "customers", "orders", "revenue", "share", "avg_order"])
    for r in report.segment_summary(today, recent_days, vip_min_total):
        writer.writerow([r["segment"], r["customers"], r["orders"], f"{r['revenue']:.2f}",
                         f"{r['share']:.4f}", f"{r['avg_order']:.2f}"])
    return buf.getvalue()


'''

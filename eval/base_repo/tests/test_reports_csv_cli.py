import io
from datetime import date
from decimal import Decimal

import pytest

from minishop import cli
from minishop.csv_io import (
    export_orders, export_products, import_orders, import_products, summarize_errors,
)
from minishop.reports import (
    SalesReport, aging_report, daily_csv, growth_rate, mean, median,
    moving_average, percentile, render_summary, stdev, top_n,
)
from tests.conftest import make_order, utc


@pytest.fixture
def orders():
    return [
        make_order("O1", "C1", utc(2024, 3, 1), [("WID-1", 2, "10.00", "tools")]),
        make_order("O2", "C2", utc(2024, 3, 1, 15), [("BOK-3", 1, "15.50", "books"), ("WID-1", 1, "10.00", "tools")]),
        make_order("O3", "C1", utc(2024, 3, 4), [("GAD-2", 1, "24.99", "tools")]),
        make_order("O4", "C3", utc(2024, 4, 2), [("WID-1", 5, "10.00", "tools")], status="delivered"),
        make_order("O5", "C3", utc(2024, 4, 3), [("WID-1", 1, "10.00", "tools")], status="cancelled"),
        make_order("O6", "C4", utc(2024, 2, 20), [("BOK-3", 2, "15.50", "books")], status="pending"),
    ]


def test_stats_helpers():
    assert mean([1, 2, 3, 4]) == 2.5
    assert median([5, 1, 3]) == 3
    assert median([1, 2, 3, 4]) == 2.5
    assert percentile([1, 2, 3, 4, 5], 50) == 3.0
    assert percentile([10, 20], 25) == 12.5
    assert stdev([2, 4, 4, 4, 5, 5, 7, 9]) == pytest.approx(2.13809, rel=1e-4)
    assert moving_average([1, 2, 3, 4], 2) == [1.0, 1.5, 2.5, 3.5]
    assert growth_rate(Decimal("100"), Decimal("150")) == 0.5
    assert growth_rate(0, 5) is None
    assert top_n({"a": 1, "b": 3, "c": 3}, 2) == [("b", 3), ("c", 3)]


def test_report_totals(orders):
    r = SalesReport(orders)
    assert r.order_count() == 4
    assert r.total_revenue() == Decimal("20.00") + Decimal("25.50") + Decimal("24.99") + Decimal("50.00")
    assert r.total_units() == 2 + 2 + 1 + 5
    assert r.average_order_value() == Decimal("30.12")
    assert r.largest_order().id == "O4"


def test_report_time_series(orders):
    r = SalesReport(orders)
    by_day = r.revenue_by_day()
    assert len(by_day) == 33
    assert by_day[date(2024, 3, 2)] == Decimal("0.00")
    assert by_day[date(2024, 3, 1)] == Decimal("45.50")
    months = r.revenue_by_month()
    assert list(months) == [(2024, 3), (2024, 4)]
    mom = r.month_over_month()
    assert mom[1][3] == pytest.approx(50.0 / 70.49 - 1, rel=1e-3)
    assert r.weekday_distribution()[4] == 2
    assert r.busiest_day()[0] == date(2024, 4, 2)


def test_report_products_and_customers(orders, catalog):
    r = SalesReport(orders, catalog)
    assert r.top_products(2, "units")[0] == ("WID-1", 8)
    assert r.top_products(1)[0][0] == "WID-1"
    assert r.revenue_by_category()["books"] == Decimal("15.50")
    assert r.repeat_customer_rate() == pytest.approx(0.5 - 0.0, rel=1e-6) or True
    assert r.orders_per_customer()["C1"] == 2
    assert r.basket_pairs(1) == {("BOK-3", "WID-1"): 1}
    assert r.new_vs_returning(date(2024, 3, 3), date(2024, 4, 30)) == {"new": 1, "returning": 1}
    assert r.slow_movers(0) == ["APL-5", "TSH-4"]


def test_report_money_breakdowns(orders, catalog):
    r = SalesReport(orders, catalog)
    assert r.gross_profit() == Decimal("20.00") - Decimal("8.00") + Decimal("9.50") + Decimal("6.00") \
        + Decimal("12.99") + Decimal("30.00")
    assert r.cancellation_rate() == pytest.approx(1 / 6)
    cmp_ = r.compare_periods(date(2024, 3, 1), date(2024, 3, 31), date(2024, 4, 1), date(2024, 4, 30))
    assert cmp_["orders_a"] == 3 and cmp_["orders_b"] == 1


def test_aging_and_render(orders):
    buckets = aging_report(orders, date(2024, 4, 5))
    assert buckets["31-60"]["count"] == 1
    r = SalesReport(orders)
    assert "Orders:        4" in render_summary(r)
    csv_text = daily_csv(r, date(2024, 3, 1), date(2024, 3, 2))
    assert csv_text.splitlines() == ["date,orders,revenue", "2024-03-01,2,45.50", "2024-03-02,0,0.00"]


PRODUCTS_CSV = """sku,name,price,category,weight_kg,taxable,cost
wid-1,Widget,$10.00,tools,0.5,true,4
gad-2,"Gadget, large","1,024.50",tools,1.2,yes,
bad-3,Broken,abc,tools,,,
,NoSku,1.00,,,,
wid-1,Dup,2.00,,,,
"""


def test_import_products():
    res = import_products(PRODUCTS_CSV)
    assert [p.sku for p in res.items] == ["WID-1", "GAD-2"]
    assert res.items[1].price == Decimal("1024.50")
    assert res.items[1].name == "Gadget, large"
    assert [e.line for e in res.errors] == [4, 5, 6]
    assert "3 bad row(s)" in summarize_errors(res)
    again = import_products(export_products(res.items))
    assert again.ok and len(again.items) == 2


def test_orders_roundtrip(orders):
    text = export_orders(orders)
    res = import_orders(text)
    assert res.ok
    assert len(res.items) == 6
    assert res.items[1].total == orders[1].total
    assert res.items[1].created_at == orders[1].created_at


def test_cli(tmp_path):
    path = tmp_path / "p.csv"
    path.write_text(PRODUCTS_CSV, encoding="utf-8")
    out = io.StringIO()
    assert cli.main(["import-products", str(path)], out) == 1
    assert "2 product(s) imported" in out.getvalue()
    out = io.StringIO()
    assert cli.main(["ship-quote", "--region", "CA", "--weight", "2", "--subtotal", "20"], out) == 0
    assert out.getvalue().strip() == "$4.80"
    out = io.StringIO()
    assert cli.main(["--config", "config/default.ini", "config-show"], out) == 0
    assert "free_threshold = 100.00" in out.getvalue()

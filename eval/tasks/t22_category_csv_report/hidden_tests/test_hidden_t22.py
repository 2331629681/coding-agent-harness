import io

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
    "category,revenue,share\n"
    "books,45.00,0.5000\n"
    "tools,30.00,0.3333\n"
    "food,15.00,0.1667\n"
)


def test_csv_text():
    assert revenue_by_category_csv(SalesReport(orders())) == EXPECTED


def test_tie_and_empty():
    tie = [make_order("O1", "C1", utc(2024, 3, 1), [("A", 1, "10.00", "zeta"), ("B", 1, "10.00", "alpha")])]
    assert revenue_by_category_csv(SalesReport(tie)).splitlines() == [
        "category,revenue,share", "alpha,10.00,0.5000", "zeta,10.00,0.5000"]
    assert revenue_by_category_csv(SalesReport([])) == "category,revenue,share\n"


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

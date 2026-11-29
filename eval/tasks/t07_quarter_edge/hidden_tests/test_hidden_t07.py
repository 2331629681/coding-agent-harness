from datetime import date
from decimal import Decimal

from minishop.dates import quarter_of
from minishop.reports import SalesReport
from tests.conftest import make_order, utc


def test_quarter_of_every_month():
    expected = [1, 1, 1, 2, 2, 2, 3, 3, 3, 4, 4, 4]
    assert [quarter_of(date(2024, m, 1)) for m in range(1, 13)] == expected
    assert quarter_of(date(2024, 3, 31)) == 1
    assert quarter_of(date(2024, 12, 31)) == 4


def test_revenue_by_quarter():
    orders = [
        make_order("O1", "C1", utc(2024, 3, 31), [("A", 1, "10.00", "x")]),
        make_order("O2", "C1", utc(2024, 4, 1), [("A", 1, "20.00", "x")]),
        make_order("O3", "C1", utc(2024, 12, 15), [("A", 1, "30.00", "x")]),
    ]
    q = SalesReport(orders).revenue_by_quarter()
    assert q == {(2024, 1): Decimal("10.00"), (2024, 2): Decimal("20.00"), (2024, 4): Decimal("30.00")}

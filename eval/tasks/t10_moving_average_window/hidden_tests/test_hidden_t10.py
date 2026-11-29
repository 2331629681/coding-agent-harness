from datetime import date
from decimal import Decimal

from minishop.reports import SalesReport, moving_average
from tests.conftest import make_order, utc


def test_windows():
    assert moving_average([1, 2, 3, 4, 5], 3) == [1.0, 1.5, 2.0, 3.0, 4.0]
    assert moving_average([4, 8], 1) == [4.0, 8.0]
    assert moving_average([2, 4, 6], 10) == [2.0, 3.0, 4.0]


def test_daily_moving_average():
    orders = [
        make_order("O1", "C1", utc(2024, 3, 1), [("A", 1, "10.00", "x")]),
        make_order("O2", "C1", utc(2024, 3, 2), [("A", 1, "20.00", "x")]),
        make_order("O3", "C1", utc(2024, 3, 3), [("A", 1, "60.00", "x")]),
    ]
    r = SalesReport(orders)
    out = r.daily_moving_average(window=2)
    assert [round(v, 2) for _, v in out] == [10.0, 15.0, 40.0]

from datetime import date, datetime, timedelta, timezone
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

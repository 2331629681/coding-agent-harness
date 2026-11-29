from datetime import date

import pytest

from minishop import dates
from minishop.errors import ValidationError


def test_parse_date_formats():
    assert dates.parse_date("2024-03-05") == date(2024, 3, 5)
    assert dates.parse_date("2024/03/05") == date(2024, 3, 5)
    assert dates.parse_date("05.03.2024") == date(2024, 3, 5)
    with pytest.raises(ValidationError):
        dates.parse_date("March 5")


def test_parse_datetime_offsets():
    dt = dates.parse_datetime("2024-03-05T10:00:00+02:00")
    assert dt.hour == 8 and dt.utcoffset().total_seconds() == 0
    assert dates.parse_datetime("2024-03-05T10:00:00Z").hour == 10
    assert dates.parse_datetime("2024-03-05 10:00:00").hour == 10


def test_business_days():
    fri = date(2024, 3, 1)
    assert dates.add_business_days(fri, 1) == date(2024, 3, 4)
    assert dates.add_business_days(fri, 5, holidays=[date(2024, 3, 5)]) == date(2024, 3, 11)
    assert dates.business_days_between(date(2024, 3, 1), date(2024, 3, 8)) == 5


def test_month_helpers():
    assert dates.end_of_month(date(2024, 2, 10)) == date(2024, 2, 29)
    assert dates.add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert dates.add_months(date(2024, 11, 30), 3) == date(2025, 2, 28)
    assert dates.month_range(date(2023, 11, 5), date(2024, 2, 1)) == [
        (2023, 11), (2023, 12), (2024, 1), (2024, 2)]
    assert dates.quarter_of(date(2024, 7, 1)) == 3
    assert dates.week_start(date(2024, 3, 6)) == date(2024, 3, 4)

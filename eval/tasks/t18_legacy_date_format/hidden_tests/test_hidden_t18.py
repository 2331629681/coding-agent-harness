from datetime import datetime, timezone
from pathlib import Path

import pytest

from minishop.csv_io import import_orders
from minishop.dates import parse_datetime
from minishop.errors import ValidationError

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_legacy.csv"


def test_legacy_formats():
    assert parse_datetime("05.03.2024 14:30") == datetime(2024, 3, 5, 14, 30, tzinfo=timezone.utc)
    assert parse_datetime("05.03.2024 14:30:15") == datetime(2024, 3, 5, 14, 30, 15, tzinfo=timezone.utc)
    assert parse_datetime(" 31.12.2023 23:59 ") == datetime(2023, 12, 31, 23, 59, tzinfo=timezone.utc)


def test_existing_formats_unchanged():
    assert parse_datetime("2024-03-05T10:00:00Z").hour == 10
    assert parse_datetime("2024-03-05T10:00:00+02:00").hour == 8
    assert parse_datetime("2024-03-05 10:00:00").hour == 10
    assert parse_datetime("2024-03-05").hour == 0


@pytest.mark.parametrize("bad", ["yesterday", "32.01.2024 10:00", "05.03.2024 25:00", ""])
def test_garbage_still_rejected(bad):
    with pytest.raises(ValidationError):
        parse_datetime(bad)


def test_full_file():
    res = import_orders(str(FEED))
    assert len(res.items) == 1498
    assert len(res.errors) == 5
    assert all("datetime" in e.message for e in res.errors)

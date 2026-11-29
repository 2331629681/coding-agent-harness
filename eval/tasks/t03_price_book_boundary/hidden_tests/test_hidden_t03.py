from datetime import date
from decimal import Decimal

import pytest

from minishop.errors import ValidationError
from minishop.pricing import PriceBook


def make():
    pb = PriceBook()
    pb.set_price("A", "10.00", date(2024, 1, 1))
    pb.set_price("A", "12.00", date(2024, 3, 1))
    return pb


def test_effective_on_exact_date():
    pb = make()
    assert pb.price_on("A", date(2024, 3, 1)) == Decimal("12.00")
    assert pb.price_on("A", date(2024, 1, 1)) == Decimal("10.00")


def test_between_and_after():
    pb = make()
    assert pb.price_on("A", date(2024, 2, 29)) == Decimal("10.00")
    assert pb.price_on("A", date(2030, 1, 1)) == Decimal("12.00")


def test_before_first_price_raises():
    with pytest.raises(ValidationError):
        make().price_on("A", date(2023, 12, 31))

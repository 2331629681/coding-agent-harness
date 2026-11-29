from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.errors import ValidationError
from minishop.money import format_money, parse_money, split_evenly, to_money


def test_to_money_rounds_half_up():
    assert to_money("2.675") == Decimal("2.68")
    assert to_money(1.005) == Decimal("1.01")
    assert to_money(3) == Decimal("3.00")


def test_parse_and_format():
    assert parse_money("$1,234.5") == Decimal("1234.50")
    assert format_money(Decimal("-5")) == "-$5.00"
    assert format_money("1234567.891") == "$1,234,567.89"


def test_split_evenly():
    parts = split_evenly("10.00", 3)
    assert sum(parts) == Decimal("10.00")
    assert sorted(parts) == [Decimal("3.33"), Decimal("3.33"), Decimal("3.34")]


def test_cart_add_merge_and_totals(catalog, cart):
    assert cart.subtotal() == Decimal("61.00")
    cart.add(catalog["WID-1"], 1)
    assert cart.get("WID-1").quantity == 4
    assert cart.total_quantity() == 6
    assert cart.total_weight() == pytest.approx(0.5 * 4 + 0.4 * 2)
    assert cart.categories() == ["books", "tools"]


def test_cart_set_quantity_and_remove(catalog, cart):
    cart.set_quantity("BOK-3", 0)
    assert "BOK-3" not in cart
    with pytest.raises(ValidationError):
        cart.remove("BOK-3")
    with pytest.raises(ValidationError):
        cart.add(catalog["WID-1"], 0)


def test_cart_roundtrip_and_merge(catalog, cart):
    other = Cart.from_dict(cart.to_dict())
    assert other.subtotal() == cart.subtotal()
    other.add(catalog["GAD-2"], 1)
    cart.merge(other)
    assert cart.get("WID-1").quantity == 6
    assert cart.get("GAD-2").quantity == 1
    assert other.get("WID-1").quantity == 3

from decimal import Decimal

from minishop.cart import Cart
from minishop.models import Product
from minishop.shipping import ShippingCalculator


def thirty_items():
    c = Cart()
    for i in range(30):
        c.add(Product(f"CAP-{i}", f"Cap {i}", "1.00", "office", 0.1), 1)
    return c


def test_quote_three_kg():
    cart = thirty_items()
    calc = ShippingCalculator(free_threshold="100", handling_fee="0")
    assert calc.quote("CA", cart.total_weight(), cart.subtotal()) == Decimal("5.60")


def test_real_extra_weight_still_rounds_up():
    calc = ShippingCalculator(free_threshold="100", handling_fee="0")
    assert calc.quote("CA", 3.01, Decimal("10")) == Decimal("6.40")
    assert calc.quote("CA", 0.2, Decimal("10")) == Decimal("4.00")

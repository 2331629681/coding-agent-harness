from datetime import datetime
from decimal import Decimal

from minishop.pricing import FlashSale, PricingEngine

START = datetime(2024, 5, 10, 9, 0)
END = datetime(2024, 5, 10, 17, 0)


def test_window_edges():
    sale = FlashSale("FLASH", 10, START, END)
    assert sale.is_active(START) is True
    assert sale.is_active(datetime(2024, 5, 10, 16, 59, 59)) is True
    assert sale.is_active(END) is False
    assert sale.is_active(datetime(2024, 5, 10, 8, 59, 59)) is False
    assert sale.is_active(None) is False


def test_engine_respects_end(cart):
    eng = PricingEngine(discounts=[FlashSale("FLASH", 10, START, END)])
    assert eng.price(cart, now=END).discount_total == Decimal("0.00")
    assert eng.price(cart, now=START).discount_total == Decimal("6.10")

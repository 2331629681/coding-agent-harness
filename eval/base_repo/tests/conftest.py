from datetime import datetime, timezone
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.models import Address, Customer, Order, OrderLine, Product


@pytest.fixture
def catalog():
    items = [
        Product("WID-1", "Widget", "10.00", "tools", 0.5, True, cost="4.00"),
        Product("GAD-2", "Gadget", "24.99", "tools", 1.2, True, cost="12.00"),
        Product("BOK-3", "Book", "15.50", "books", 0.4, False, cost="6.00"),
        Product("TSH-4", "T-Shirt", "19.99", "clothing", 0.3, True, cost="7.50"),
        Product("APL-5", "Apple Box", "8.25", "groceries", 2.0, True, cost="3.00"),
    ]
    return {p.sku: p for p in items}


@pytest.fixture
def customer():
    return Customer("C001", "Ada", "ada@example.com", "standard",
                    Address("1 Main St", "Springfield", "CA", "90001"))


@pytest.fixture
def gold_customer():
    return Customer("C002", "Grace", "grace@example.com", "gold")


@pytest.fixture
def cart(catalog):
    c = Cart()
    c.add(catalog["WID-1"], 3)
    c.add(catalog["BOK-3"], 2)
    return c


def make_order(oid, customer_id, when, lines, status="paid", region="CA", shipping="0.00"):
    return Order(
        id=oid,
        customer_id=customer_id,
        lines=[
            OrderLine(sku, sku, qty, Decimal(price), cat)
            for sku, qty, price, cat in lines
        ],
        status=status,
        created_at=when,
        region=region,
        shipping=Decimal(shipping),
    )


def utc(y, m, d, h=12, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)

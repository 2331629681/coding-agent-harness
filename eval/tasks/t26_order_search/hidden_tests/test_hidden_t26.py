from datetime import datetime

import pytest

from minishop.errors import ValidationError
from minishop.inventory import Inventory
from minishop.models import Customer
from minishop.orders import OrderService
from minishop.pricing import PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator
from minishop.textutils import parse_query

NOW = datetime(2024, 5, 10, 12, 0)


def test_parse_query():
    assert parse_query("status:paid foo customer:C1 bar") == ({"status": "paid", "customer": "C1"}, ["foo", "bar"])
    assert parse_query("") == ({}, [])
    assert parse_query("   ") == ({}, [])
    assert parse_query("STATUS:Paid") == ({"status": "Paid"}, [])
    assert parse_query("a:b:c") == ({"a": "b:c"}, [])
    assert parse_query("k: :x 9a:b") == ({}, ["k:", ":x", "9a:b"])
    assert parse_query("region:ca region:ny") == ({"region": "ny"}, [])


@pytest.fixture
def svc_and_orders(cart):
    inv = Inventory()
    inv.set_stock("WID-1", 100)
    inv.set_stock("BOK-3", 100)
    svc = OrderService(PricingEngine(), TaxCalculator(), ShippingCalculator(), inv)
    c1 = Customer("C1", "Ann", "ann@example.com")
    c2 = Customer("C2", "Bob", "bob@example.com")
    o1 = svc.create_order(c1, cart, NOW, region="CA")
    o2 = svc.create_order(c2, cart, NOW, region="NY")
    o3 = svc.create_order(c1, cart, NOW, region="NY")
    svc.add_note(o1.id, "Gift wrap please")
    svc.add_note(o2.id, "call before delivery")
    svc.mark_paid(o1.id)
    return svc, (o1, o2, o3)


def ids(orders):
    return [o.id for o in orders]


def test_filters(svc_and_orders):
    svc, (o1, o2, o3) = svc_and_orders
    assert ids(svc.search("status:paid")) == [o1.id]
    assert ids(svc.search("STATUS:PENDING")) == [o2.id, o3.id]
    assert ids(svc.search("customer:c1")) == [o1.id, o3.id]
    assert ids(svc.search("region:ny")) == [o2.id, o3.id]
    assert ids(svc.search("customer:C1 region:NY")) == [o3.id]


def test_terms(svc_and_orders):
    svc, (o1, o2, o3) = svc_and_orders
    assert ids(svc.search("gift")) == [o1.id]
    assert ids(svc.search("GIFT WRAP")) == [o1.id]
    assert ids(svc.search("widget")) == [o1.id, o2.id, o3.id]
    assert ids(svc.search("bok-3 status:pending")) == [o2.id, o3.id]
    assert ids(svc.search("o-0002")) == [o2.id]
    assert ids(svc.search("gift delivery")) == []
    assert svc.search("nomatch") == []
    assert ids(svc.search("")) == [o1.id, o2.id, o3.id]


def test_unknown_filter(svc_and_orders):
    svc, _ = svc_and_orders
    with pytest.raises(ValidationError):
        svc.search("color:red")

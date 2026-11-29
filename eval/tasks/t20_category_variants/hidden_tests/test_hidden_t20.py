from pathlib import Path

from minishop.csv_io import import_orders, import_products
from minishop.reports import SalesReport

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_q1.csv"


def test_categories_in_feed():
    res = import_orders(str(FEED))
    assert len(res.items) == 1700
    cats = sorted({l.category for o in res.items for l in o.lines})
    assert cats == ['books', 'clothing', 'electronics', 'groceries', 'home', 'kitchen', 'office', 'tools']
    assert sorted(SalesReport(res.items).revenue_by_category()) == cats


def test_orders_blank_category():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price,category\n"
            "O1,C1,2024-01-01T00:00:00Z,A,1,5.00,  \n"
            "O2,C1,2024-01-01T00:00:00Z,A,1,5.00,  GaDgeTs \n")
    res = import_orders(text)
    assert [o.lines[0].category for o in res.items] == ["general", "gadgets"]


def test_products_normalised():
    text = "sku,name,price,category\nA-1,Alpha,1.50, Home \nA-2,Beta,2.00,TOOLS\nA-3,Gamma,3.00,\n"
    res = import_products(text)
    assert [p.category for p in res.items] == ["home", "tools", "general"]

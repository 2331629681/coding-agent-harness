from pathlib import Path

from minishop.csv_io import import_orders, import_products

FEED = Path(__file__).resolve().parent.parent / "data" / "orders_export.csv"


def test_trailing_delimiter_accepted():
    text = "sku,name,price\nA-1,Alpha,1.50,\nA-2,Beta,2.00,,\n"
    res = import_products(text)
    assert res.ok
    assert [p.sku for p in res.items] == ["A-1", "A-2"]


def test_extra_data_still_rejected():
    text = "sku,name,price\nA-1,Alpha,1.50,oops\nA-2,Beta,2.00,,x\nA-3,Gamma,3.00\n"
    res = import_products(text)
    assert [p.sku for p in res.items] == ["A-3"]
    assert [e.line for e in res.errors] == [2, 3]
    assert all("too many columns" in e.message for e in res.errors)


def test_orders_trailing_delimiter():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price\n"
            "O1,C1,2024-01-01T00:00:00Z,A,2,5.00,\n")
    res = import_orders(text)
    assert res.ok and len(res.items) == 1


def test_full_export():
    res = import_orders(str(FEED))
    assert len(res.items) == 1699
    assert len(res.errors) == 9
    assert not any("too many columns" in e.message for e in res.errors)

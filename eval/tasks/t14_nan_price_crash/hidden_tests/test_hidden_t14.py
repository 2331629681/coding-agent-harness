from pathlib import Path

import pytest

from minishop import cli
from minishop.csv_io import import_orders, import_products
from minishop.errors import ValidationError
from minishop.money import parse_money, to_money

FEED = Path(__file__).resolve().parent.parent / "data" / "products_feed.csv"


@pytest.mark.parametrize("bad", ["NaN", "nan", "Infinity", "-Infinity", "sNaN"])
def test_non_finite_rejected(bad):
    with pytest.raises(ValidationError):
        parse_money(bad)
    with pytest.raises(ValidationError):
        to_money(bad)


def test_small_csv_reports_nan_row():
    text = "sku,name,price\nA-1,Alpha,1.50\nA-2,Beta,NaN\nA-3,Gamma,2.00\n"
    res = import_products(text)
    assert [p.sku for p in res.items] == ["A-1", "A-3"]
    assert [e.line for e in res.errors] == [3]


def test_orders_nan_discount_reported():
    text = ("order_id,customer_id,created_at,sku,quantity,unit_price,discount\n"
            "O1,C1,2024-01-01T00:00:00Z,A,1,5.00,NaN\n"
            "O2,C1,2024-01-01T00:00:00Z,A,1,5.00,0\n")
    res = import_orders(text)
    assert [o.id for o in res.items] == ["O2"]
    assert len(res.errors) == 1


def test_full_feed():
    res = import_products(str(FEED))
    assert len(res.items) == 4974
    assert len(res.errors) == 26


def test_cli_does_not_crash():
    import io
    out = io.StringIO()
    code = cli.main(["import-products", str(FEED)], out)
    assert code == 1
    assert "4974 product(s) imported" in out.getvalue()
    assert "26 bad row(s)" in out.getvalue()

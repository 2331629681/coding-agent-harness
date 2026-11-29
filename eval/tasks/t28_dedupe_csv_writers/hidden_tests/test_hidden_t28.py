import glob
import os
from datetime import date
from decimal import Decimal

from minishop.csv_io import export_orders, export_products, rows_to_csv
from minishop.models import Product
from minishop.reports import SalesReport, daily_csv, orders_csv
from tests.conftest import make_order, utc


def test_rows_to_csv():
    assert rows_to_csv(["a", "b"], [[1, "x,y"], ["q\"r", ""]]) == 'a,b\n1,"x,y"\n"q""r",\n'
    assert rows_to_csv(["only"], []) == "only\n"


def test_export_products_unchanged():
    ps = [Product("A-1", "Alpha, big", "1.5", "tools", 0.5, True, cost="0.75"),
          Product("A-2", "Beta", "2", "books", 0.0, False)]
    assert export_products(ps) == (
        "sku,name,price,category,weight_kg,taxable,cost\n"
        'A-1,"Alpha, big",1.50,tools,0.5,true,0.75\n'
        "A-2,Beta,2.00,books,0.0,false,\n"
    )


def orders():
    return [
        make_order("O1", "C1", utc(2024, 3, 1), [("A", 2, "10.00", "tools"), ("B", 1, "5.50", "books")], shipping="4.00"),
        make_order("O2", "C2", utc(2024, 3, 3), [("A", 1, "10.00", "tools")]),
    ]


def test_export_orders_unchanged():
    lines = export_orders(orders()).splitlines()
    assert lines[0] == "order_id,customer_id,created_at,status,region,sku,name,quantity,unit_price,category,discount,tax"
    assert lines[1] == "O1,C1,2024-03-01T12:00:00+00:00,paid,CA,A,A,2,10.00,tools,0.00,0.00"
    assert len(lines) == 4


def test_report_csvs_unchanged():
    text = orders_csv(orders())
    assert text.splitlines() == [
        "id,customer,created,status,region,subtotal,discount,tax,shipping,total",
        "O1,C1,2024-03-01T12:00:00+00:00,paid,CA,25.50,0.00,0.00,4.00,29.50",
        "O2,C2,2024-03-03T12:00:00+00:00,paid,CA,10.00,0.00,0.00,0.00,10.00",
    ]
    r = SalesReport(orders())
    assert daily_csv(r).splitlines() == [
        "date,orders,revenue",
        "2024-03-01,1,29.50",
        "2024-03-02,0,0.00",
        "2024-03-03,1,10.00",
    ]
    assert orders_csv([]) == "id,customer,created,status,region,subtotal,discount,tax,shipping,total\n"


def test_csv_writer_only_in_helper():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    hits = {}
    for path in glob.glob(os.path.join(root, "minishop", "*.py")):
        with open(path, encoding="utf-8") as fh:
            n = fh.read().count("csv.writer")
        if n:
            hits[os.path.basename(path)] = n
    assert hits == {"csv_io.py": 1}

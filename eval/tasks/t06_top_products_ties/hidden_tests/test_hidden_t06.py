from decimal import Decimal

from minishop.reports import SalesReport, top_n
from tests.conftest import make_order, utc


def orders(order):
    base = {
        "A": make_order("OA", "C1", utc(2024, 3, 1), [("AAA", 2, "5.00", "x")]),
        "B": make_order("OB", "C2", utc(2024, 3, 2), [("BBB", 2, "5.00", "x")]),
        "C": make_order("OC", "C3", utc(2024, 3, 3), [("CCC", 2, "5.00", "x")]),
        "D": make_order("OD", "C4", utc(2024, 3, 4), [("DDD", 1, "5.00", "x")]),
    }
    return [base[k] for k in order]


def test_ties_alphabetical_for_any_load_order():
    for order in ("CBAD", "ABCD", "DCBA", "BDCA"):
        r = SalesReport(orders(order))
        assert [s for s, _ in r.top_products(3, "units")] == ["AAA", "BBB", "CCC"]
        assert [s for s, _ in r.top_products(3, "revenue")] == ["AAA", "BBB", "CCC"]
        assert r.top_products(4, "units")[-1] == ("DDD", 1)


def test_top_n_directions():
    data = {"b": 3, "a": 3, "c": 3, "d": 1}
    assert top_n(data, 3) == [("a", 3), ("b", 3), ("c", 3)]
    assert top_n({"b": 1, "a": 1, "c": 0}, 2, reverse=False) == [("c", 0), ("a", 1)]

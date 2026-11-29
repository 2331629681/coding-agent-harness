import inspect
from decimal import Decimal

import pytest

from minishop import reports, stats
from minishop.errors import ValidationError

NAMES = ["mean", "median", "percentile", "stdev", "moving_average", "growth_rate",
         "cumulative", "histogram", "top_n"]


@pytest.mark.parametrize("name", NAMES)
def test_defined_in_stats_and_reexported(name):
    fn = getattr(stats, name)
    assert fn.__module__ == "minishop.stats"
    assert getattr(reports, name) is fn


def test_reports_no_longer_defines_them():
    src = inspect.getsource(reports)
    for name in NAMES:
        assert f"def {name}(" not in src


def test_stats_does_not_import_reports():
    assert "import reports" not in inspect.getsource(stats)
    assert "from .reports" not in inspect.getsource(stats)


def test_behaviour_unchanged():
    assert stats.mean([1, 2, 3, 4]) == 2.5 and stats.mean([]) == 0.0
    assert stats.median([5, 1, 3]) == 3 and stats.median([1, 2, 3, 4]) == 2.5
    assert stats.percentile([10, 20], 25) == 12.5
    with pytest.raises(ValidationError):
        stats.percentile([1], 101)
    assert stats.stdev([2, 4, 4, 4, 5, 5, 7, 9]) == pytest.approx(2.13809, rel=1e-4)
    assert stats.moving_average([1, 2, 3, 4], 2) == [1.0, 1.5, 2.5, 3.5]
    assert stats.growth_rate(Decimal("100"), Decimal("150")) == 0.5
    assert stats.growth_rate(0, 1) is None
    assert stats.cumulative([1, 2, 3]) == [1, 3, 6]
    assert stats.histogram([1, 9, 10, 25], 10) == {0: 2, 10: 1, 20: 1}
    assert stats.top_n({"a": 1, "b": 3, "c": 3}, 2) == [("b", 3), ("c", 3)]


def test_report_still_uses_helpers():
    from tests.conftest import make_order, utc
    r = reports.SalesReport([make_order("O1", "C1", utc(2024, 3, 1), [("A", 2, "10.00", "x")])])
    assert r.top_products(1) == [("A", Decimal("20.00"))]
    assert r.order_value_percentile(50) == 20.0
    assert reports.order_value_buckets(r.orders, 10) == {20: 1}

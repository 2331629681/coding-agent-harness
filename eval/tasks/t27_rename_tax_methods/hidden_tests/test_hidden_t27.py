import glob
import os
import warnings
from datetime import date
from decimal import Decimal

import pytest

from minishop.cart import Cart
from minishop.pricing import PricingEngine
from minishop.tax import TaxCalculator


def test_new_names_work():
    t = TaxCalculator()
    assert t.tax_exclusive("100.00", "CA") == Decimal("7.25")
    assert t.tax_exclusive("50", "NY") == Decimal("4.44")
    assert t.tax_inclusive("120.00", "EU") == Decimal("20.00")


def test_old_names_deprecated_but_working():
    t = TaxCalculator()
    with pytest.warns(DeprecationWarning):
        assert t.tax_on_amount("100.00", "CA") == Decimal("7.25")
    with pytest.warns(DeprecationWarning):
        assert t.tax_included_in("120.00", "EU") == Decimal("20.00")


def test_normal_use_is_warning_free(cart):
    res = PricingEngine().price(cart, today=date(2024, 5, 10))
    t = TaxCalculator()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert t.line_tax(Decimal("50"), "NY", "tools") == Decimal("4.44")
        assert t.line_tax(Decimal("120"), "EU", "tools") == Decimal("20.00")
        assert t.order_tax(res.lines, "CA") == Decimal("2.18")
        assert t.order_tax_on_total(res.lines, "CA") == Decimal("2.18")
        assert t.order_tax_on_total(res.lines, "EU") == t.tax_inclusive(Decimal("30.00"), "EU")
        assert t.apply_to_lines(res.lines, "CA")["WID-1"] == Decimal("2.18")
        assert t.grand_total(res.lines, "CA") == Decimal("63.18")


def test_no_stale_references():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    stale = []
    for path in glob.glob(os.path.join(root, "minishop", "*.py")) + glob.glob(os.path.join(root, "tests", "test_*.py")):
        name = os.path.basename(path)
        if name == "tax.py" or name.startswith("test_hidden"):
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        if "tax_on_amount" in text or "tax_included_in" in text:
            stale.append(name)
    assert stale == []

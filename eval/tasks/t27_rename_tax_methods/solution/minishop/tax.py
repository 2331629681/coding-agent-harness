"""Sales tax calculation by region."""
import warnings
from decimal import Decimal

from .errors import ValidationError
from .money import ZERO, to_money

# Combined rates in percent by region code.
TAX_RATES = {
    "CA": Decimal("7.25"),
    "NY": Decimal("8.875"),
    "TX": Decimal("6.25"),
    "WA": Decimal("6.5"),
    "OR": Decimal("0"),
    "EU": Decimal("20"),
}

# Categories exempt from tax in specific regions.
EXEMPT_CATEGORIES = {
    "NY": {"clothing"},
    "TX": {"groceries"},
    "CA": {"groceries"},
}


class TaxCalculator:
    def __init__(self, rates=None, exempt=None, inclusive_regions=("EU",)):
        self.rates = dict(TAX_RATES if rates is None else rates)
        self.exempt = {k: set(v) for k, v in (EXEMPT_CATEGORIES if exempt is None else exempt).items()}
        self.inclusive_regions = set(inclusive_regions)

    def rate_for(self, region):
        try:
            return self.rates[region]
        except KeyError:
            raise ValidationError(f"unknown tax region: {region}")

    def is_exempt(self, region, category):
        return category in self.exempt.get(region, ())

    def is_inclusive(self, region):
        return region in self.inclusive_regions

    def tax_exclusive(self, amount, region):
        """Tax for an amount that does not yet include tax."""
        rate = self.rate_for(region)
        return to_money(Decimal(amount) * rate / Decimal(100))

    def tax_inclusive(self, gross, region):
        """Tax portion of a tax-inclusive gross amount."""
        rate = self.rate_for(region)
        net = Decimal(gross) / (Decimal(1) + rate / Decimal(100))
        return to_money(Decimal(gross) - net)

    def tax_on_amount(self, amount, region):
        """Deprecated alias of tax_exclusive."""
        warnings.warn(
            "tax_on_amount is deprecated, use tax_exclusive", DeprecationWarning, stacklevel=2
        )
        return self.tax_exclusive(amount, region)

    def tax_included_in(self, gross, region):
        """Deprecated alias of tax_inclusive."""
        warnings.warn(
            "tax_included_in is deprecated, use tax_inclusive", DeprecationWarning, stacklevel=2
        )
        return self.tax_inclusive(gross, region)

    def line_tax(self, net_amount, region, category="general", taxable=True):
        if not taxable or self.is_exempt(region, category):
            return ZERO
        if self.is_inclusive(region):
            return self.tax_inclusive(net_amount, region)
        return self.tax_exclusive(net_amount, region)

    def order_tax(self, lines, region):
        """Sum of per-line taxes; lines are PricingResult lines."""
        total = ZERO
        for line in lines:
            total += self.line_tax(line.net, region, line.category, line.taxable)
        return total

    def order_tax_on_total(self, lines, region):
        """Tax computed once on the sum of taxable nets (no per-line rounding)."""
        base = ZERO
        for line in lines:
            if line.taxable and not self.is_exempt(region, line.category):
                base += line.net
        if self.is_inclusive(region):
            return self.tax_inclusive(base, region)
        return self.tax_exclusive(base, region)

    def apply_to_lines(self, lines, region):
        """Return {sku: tax} for each line."""
        return {
            l.sku: self.line_tax(l.net, region, l.category, l.taxable) for l in lines
        }

    def grand_total(self, lines, region, shipping=ZERO):
        net = sum((l.net for l in lines), ZERO)
        tax = self.order_tax(lines, region)
        if self.is_inclusive(region):
            return net + shipping
        return net + tax + shipping


def effective_rate(net, tax):
    """Observed tax rate in percent."""
    if net == 0:
        return 0.0
    return float(tax / net * 100)


def summarize_tax_by_region(orders):
    """Total tax collected per region for Order objects."""
    out = {}
    for order in orders:
        out[order.region] = out.get(order.region, ZERO) + order.tax_total
    return out

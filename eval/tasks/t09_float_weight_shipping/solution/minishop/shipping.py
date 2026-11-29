"""Shipping rates and delivery estimates."""
import math
from decimal import Decimal

from .dates import add_business_days
from .errors import ValidationError
from .money import ZERO, to_money

ZONES = {
    "CA": "west",
    "OR": "west",
    "WA": "west",
    "TX": "central",
    "NY": "east",
    "EU": "intl",
}

# zone -> (base price, price per started kg)
ZONE_RATES = {
    "west": (Decimal("4.00"), Decimal("0.80")),
    "central": (Decimal("5.00"), Decimal("1.00")),
    "east": (Decimal("6.00"), Decimal("1.20")),
    "intl": (Decimal("15.00"), Decimal("3.50")),
}

# zone -> business days in transit by method
TRANSIT_DAYS = {
    "standard": {"west": 3, "central": 4, "east": 5, "intl": 10},
    "express": {"west": 1, "central": 2, "east": 2, "intl": 5},
}

EXPRESS_SURCHARGE = Decimal("9.99")


class ShippingCalculator:
    def __init__(self, free_threshold=Decimal("100.00"), handling_fee=Decimal("0.00")):
        self.free_threshold = to_money(free_threshold)
        self.handling_fee = to_money(handling_fee)

    @classmethod
    def from_config(cls, config):
        return cls(
            free_threshold=to_money(config.get_float("shipping", "free_threshold", 100)),
            handling_fee=to_money(config.get_float("shipping", "handling_fee", 0)),
        )

    def zone_for(self, region):
        try:
            return ZONES[region]
        except KeyError:
            raise ValidationError(f"no shipping zone for region {region}")

    def billable_kg(self, weight_kg):
        """Weight rounded up to whole kilograms (minimum 1)."""
        if weight_kg < 0:
            raise ValidationError("weight cannot be negative")
        return max(1, math.ceil(round(weight_kg, 6)))

    def base_rate(self, region, weight_kg):
        zone = self.zone_for(region)
        base, per_kg = ZONE_RATES[zone]
        kg = self.billable_kg(weight_kg)
        return to_money(base + per_kg * (kg - 1))

    def quote(self, region, weight_kg, subtotal, method="standard"):
        """Shipping charge for an order."""
        if method not in TRANSIT_DAYS:
            raise ValidationError(f"unknown shipping method {method}")
        if weight_kg == 0:
            return ZERO
        if method == "standard" and subtotal >= self.free_threshold:
            return ZERO
        charge = self.base_rate(region, weight_kg) + self.handling_fee
        if method == "express":
            charge += EXPRESS_SURCHARGE
        return to_money(charge)

    def estimate_delivery(self, ship_date, region, method="standard", holidays=()):
        zone = self.zone_for(region)
        days = TRANSIT_DAYS[method][zone]
        return add_business_days(ship_date, days, holidays)

    def amount_to_free_shipping(self, subtotal):
        remaining = self.free_threshold - subtotal
        return remaining if remaining > 0 else ZERO


def split_shipments(items, max_weight_kg):
    """Greedy split of (sku, weight) pairs into shipments under max weight."""
    shipments = []
    current = []
    current_weight = 0.0
    for sku, weight in sorted(items, key=lambda p: -p[1]):
        if weight > max_weight_kg:
            raise ValidationError(f"{sku} exceeds max shipment weight")
        if current_weight + weight > max_weight_kg:
            shipments.append(current)
            current = []
            current_weight = 0.0
        current.append(sku)
        current_weight += weight
    if current:
        shipments.append(current)
    return shipments

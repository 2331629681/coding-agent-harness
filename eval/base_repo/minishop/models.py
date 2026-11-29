"""Core data models for minishop."""
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from .money import ZERO, to_money

ORDER_STATUSES = ("pending", "paid", "shipped", "delivered", "cancelled", "refunded")


@dataclass
class Product:
    sku: str
    name: str
    price: Decimal
    category: str = "general"
    weight_kg: float = 0.0
    taxable: bool = True
    tags: List[str] = field(default_factory=list)
    cost: Optional[Decimal] = None

    def __post_init__(self):
        self.price = to_money(self.price)
        if self.cost is not None:
            self.cost = to_money(self.cost)

    def margin(self):
        """Gross margin as a fraction of price, or None if cost unknown."""
        if self.cost is None or self.price == 0:
            return None
        return float((self.price - self.cost) / self.price)


@dataclass
class Address:
    line1: str
    city: str
    region: str
    postal_code: str = ""
    country: str = "US"

    def one_line(self):
        parts = [self.line1, self.city, self.region, self.postal_code, self.country]
        return ", ".join(p for p in parts if p)


@dataclass
class Customer:
    id: str
    name: str
    email: str
    tier: str = "standard"
    address: Optional[Address] = None
    created: Optional[date] = None

    def is_member(self):
        return self.tier in ("silver", "gold", "platinum")


@dataclass
class CartItem:
    sku: str
    name: str
    unit_price: Decimal
    quantity: int = 1
    category: str = "general"
    weight_kg: float = 0.0
    taxable: bool = True

    def line_total(self):
        return to_money(self.unit_price * self.quantity)


@dataclass
class OrderLine:
    sku: str
    name: str
    quantity: int
    unit_price: Decimal
    category: str = "general"
    discount: Decimal = ZERO
    tax: Decimal = ZERO

    @property
    def gross(self):
        return to_money(self.unit_price * self.quantity)

    @property
    def net(self):
        return self.gross - self.discount

    @property
    def total(self):
        return self.net + self.tax


@dataclass
class Order:
    id: str
    customer_id: str
    lines: List[OrderLine]
    status: str = "pending"
    created_at: Optional[datetime] = None
    region: str = "CA"
    shipping: Decimal = ZERO
    notes: List[str] = field(default_factory=list)
    coupon_codes: List[str] = field(default_factory=list)

    @property
    def subtotal(self):
        return sum((l.gross for l in self.lines), ZERO)

    @property
    def discount_total(self):
        return sum((l.discount for l in self.lines), ZERO)

    @property
    def tax_total(self):
        return sum((l.tax for l in self.lines), ZERO)

    @property
    def total(self):
        return self.subtotal - self.discount_total + self.tax_total + self.shipping

    def item_count(self):
        return sum(l.quantity for l in self.lines)

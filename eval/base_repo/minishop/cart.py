"""Shopping cart."""
from decimal import Decimal

from .errors import ValidationError
from .models import CartItem
from .money import ZERO, to_money


class Cart:
    def __init__(self, items=None):
        self._items = {}
        for item in items or []:
            self._items[item.sku] = item

    def __len__(self):
        return len(self._items)

    def __contains__(self, sku):
        return sku in self._items

    @property
    def items(self):
        return list(self._items.values())

    def is_empty(self):
        return not self._items

    def get(self, sku):
        return self._items.get(sku)

    def add(self, product, quantity=1):
        """Add a product (or increase quantity if already present)."""
        if quantity <= 0:
            raise ValidationError("quantity must be positive")
        existing = self._items.get(product.sku)
        if existing is not None:
            existing.quantity += quantity
            return existing
        item = CartItem(
            sku=product.sku,
            name=product.name,
            unit_price=product.price,
            quantity=quantity,
            category=product.category,
            weight_kg=product.weight_kg,
            taxable=product.taxable,
        )
        self._items[product.sku] = item
        return item

    def remove(self, sku):
        if sku not in self._items:
            raise ValidationError(f"{sku} not in cart")
        del self._items[sku]

    def set_quantity(self, sku, quantity):
        """Set the quantity; zero removes the item."""
        if quantity < 0:
            raise ValidationError("quantity cannot be negative")
        if sku not in self._items:
            raise ValidationError(f"{sku} not in cart")
        if quantity == 0:
            del self._items[sku]
        else:
            self._items[sku].quantity = quantity

    def clear(self):
        self._items.clear()

    def subtotal(self):
        total = ZERO
        for item in self._items.values():
            total += item.line_total()
        return total

    def total_quantity(self):
        return sum(i.quantity for i in self._items.values())

    def total_weight(self):
        return sum(i.weight_kg * i.quantity for i in self._items.values())

    def categories(self):
        return sorted({i.category for i in self._items.values()})

    def merge(self, other):
        """Merge another cart into this one, summing quantities."""
        for item in other.items:
            mine = self._items.get(item.sku)
            if mine is None:
                self._items[item.sku] = CartItem(**item.__dict__)
            else:
                mine.quantity += item.quantity
        return self

    def to_dict(self):
        return {
            "items": [
                {
                    "sku": i.sku,
                    "name": i.name,
                    "unit_price": str(i.unit_price),
                    "quantity": i.quantity,
                    "category": i.category,
                    "weight_kg": i.weight_kg,
                    "taxable": i.taxable,
                }
                for i in self._items.values()
            ]
        }

    @classmethod
    def from_dict(cls, data):
        items = []
        for raw in data.get("items", []):
            items.append(
                CartItem(
                    sku=raw["sku"],
                    name=raw["name"],
                    unit_price=to_money(Decimal(raw["unit_price"])),
                    quantity=int(raw["quantity"]),
                    category=raw.get("category", "general"),
                    weight_kg=float(raw.get("weight_kg", 0.0)),
                    taxable=bool(raw.get("taxable", True)),
                )
            )
        return cls(items)

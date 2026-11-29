"""Inventory tracking with time-limited reservations."""
from dataclasses import dataclass
from datetime import datetime, timedelta

from .errors import OutOfStockError, ValidationError
from .money import ZERO, to_money


@dataclass
class Reservation:
    id: str
    sku: str
    quantity: int
    expires_at: datetime
    committed: bool = False


@dataclass
class StockMovement:
    sku: str
    delta: int
    reason: str
    at: datetime = None


class Inventory:
    def __init__(self, low_stock_threshold=5, reservation_ttl_minutes=30):
        self._stock = {}
        self._reservations = {}
        self._movements = []
        self._next_res = 1
        self.low_stock_threshold = low_stock_threshold
        self.ttl = timedelta(minutes=reservation_ttl_minutes)

    # -- basic stock -----------------------------------------------------
    def set_stock(self, sku, quantity, at=None):
        if quantity < 0:
            raise ValidationError("stock cannot be negative")
        old = self._stock.get(sku, 0)
        self._stock[sku] = quantity
        self._movements.append(StockMovement(sku, quantity - old, "set", at))

    def add_stock(self, sku, quantity, reason="restock", at=None):
        if quantity <= 0:
            raise ValidationError("restock quantity must be positive")
        self._stock[sku] = self._stock.get(sku, 0) + quantity
        self._movements.append(StockMovement(sku, quantity, reason, at))

    def on_hand(self, sku):
        return self._stock.get(sku, 0)

    def reserved(self, sku):
        return sum(
            r.quantity
            for r in self._reservations.values()
            if r.sku == sku and not r.committed
        )

    def available(self, sku):
        return self.on_hand(sku) - self.reserved(sku)

    def skus(self):
        return sorted(self._stock)

    # -- reservations ----------------------------------------------------
    def reserve(self, sku, quantity, now):
        if quantity <= 0:
            raise ValidationError("quantity must be positive")
        self.expire_reservations(now)
        avail = self.available(sku)
        if quantity > avail:
            raise OutOfStockError(sku, quantity, avail)
        res_id = f"R{self._next_res:05d}"
        self._next_res += 1
        self._reservations[res_id] = Reservation(
            res_id, sku, quantity, now + self.ttl
        )
        return res_id

    def reserve_many(self, items, now):
        """Reserve several (sku, quantity) pairs atomically."""
        self.expire_reservations(now)
        wanted = {}
        for sku, quantity in items:
            if quantity <= 0:
                raise ValidationError("quantity must be positive")
            wanted[sku] = wanted.get(sku, 0) + quantity
        for sku, quantity in wanted.items():
            avail = self.available(sku)
            if quantity > avail:
                raise OutOfStockError(sku, quantity, avail)
        return [self.reserve(sku, quantity, now) for sku, quantity in items]

    def release(self, res_id):
        res = self._reservations.pop(res_id, None)
        if res is None:
            raise ValidationError(f"unknown reservation {res_id}")
        return res

    def commit(self, res_id, at=None):
        """Turn a reservation into a real stock decrement."""
        res = self._reservations.get(res_id)
        if res is None:
            raise ValidationError(f"unknown reservation {res_id}")
        if res.committed:
            raise ValidationError(f"reservation {res_id} already committed")
        if res.quantity > self.on_hand(res.sku):
            raise OutOfStockError(res.sku, res.quantity, self.on_hand(res.sku))
        self._stock[res.sku] -= res.quantity
        res.committed = True
        self._movements.append(StockMovement(res.sku, -res.quantity, "sale", at))
        return res

    def expire_reservations(self, now):
        """Drop uncommitted reservations whose expiry has passed."""
        dead = [
            rid
            for rid, r in self._reservations.items()
            if not r.committed and r.expires_at <= now
        ]
        for rid in dead:
            del self._reservations[rid]
        return sorted(dead)

    def reservation(self, res_id):
        return self._reservations.get(res_id)

    # -- reporting -------------------------------------------------------
    def low_stock(self):
        """SKUs whose available quantity is at or below the threshold."""
        out = []
        for sku in self.skus():
            if self.available(sku) <= self.low_stock_threshold:
                out.append(sku)
        return out

    def out_of_stock(self):
        return [s for s in self.skus() if self.available(s) <= 0]

    def movements(self, sku=None):
        if sku is None:
            return list(self._movements)
        return [m for m in self._movements if m.sku == sku]

    def net_movement(self, sku):
        return sum(m.delta for m in self._movements if m.sku == sku)

    def reorder_suggestions(self, target_level):
        """Map sku -> units needed to reach target_level of available stock."""
        out = {}
        for sku in self.skus():
            need = target_level - self.available(sku)
            if need > 0:
                out[sku] = need
        return out

    def stock_value(self, products):
        """Total value of on-hand stock at cost (falls back to price)."""
        total = ZERO
        for sku, qty in self._stock.items():
            product = products.get(sku)
            if product is None:
                continue
            unit = product.cost if product.cost is not None else product.price
            total += to_money(unit * qty)
        return total

    def snapshot(self):
        return {sku: {"on_hand": self.on_hand(sku), "available": self.available(sku)} for sku in self.skus()}

    def apply_order_lines(self, lines, now):
        """Reserve and commit every order line atomically.

        If any line cannot be satisfied nothing is committed.
        """
        reserved = []
        try:
            for line in lines:
                reserved.append(self.reserve(line.sku, line.quantity, now))
        except OutOfStockError:
            for rid in reserved:
                self.release(rid)
            raise
        for rid in reserved:
            self.commit(rid, at=now)
        return reserved

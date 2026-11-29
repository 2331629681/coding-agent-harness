"""Order creation and lifecycle."""
from decimal import Decimal

from .errors import InvalidTransitionError, ShopError, ValidationError
from .models import Order, OrderLine
from .money import ZERO, to_money
from .textutils import parse_query

TRANSITIONS = {
    "pending": {"paid", "cancelled"},
    "paid": {"shipped", "cancelled", "refunded"},
    "shipped": {"delivered", "refunded"},
    "delivered": {"refunded"},
    "cancelled": set(),
    "refunded": set(),
}


class OrderService:
    def __init__(self, pricing, tax, shipping, inventory, event_log=None):
        self.pricing = pricing
        self.tax = tax
        self.shipping = shipping
        self.inventory = inventory
        self.event_log = event_log
        self._orders = {}
        self._counter = 0
        self._refunds = {}

    # -- helpers ---------------------------------------------------------
    def _log(self, event, **fields):
        if self.event_log is not None:
            self.event_log.append(event, **fields)

    def _next_id(self):
        self._counter += 1
        return f"O-{self._counter:04d}"

    def get(self, order_id):
        try:
            return self._orders[order_id]
        except KeyError:
            raise ValidationError(f"unknown order {order_id}")

    def all_orders(self):
        return list(self._orders.values())

    # -- creation --------------------------------------------------------
    def create_order(
        self, customer, cart, now, coupons=(), region="CA", method="standard"
    ):
        if cart.is_empty():
            raise ValidationError("cannot order an empty cart")
        result = self.pricing.price(
            cart, coupons=coupons, customer=customer, today=now.date(), now=now
        )
        lines = []
        for lp in result.lines:
            tax = self.tax.line_tax(lp.net, region, lp.category, lp.taxable)
            lines.append(
                OrderLine(
                    sku=lp.sku,
                    name=lp.name,
                    quantity=lp.quantity,
                    unit_price=lp.unit_price,
                    category=lp.category,
                    discount=lp.discount,
                    tax=tax,
                )
            )
        shipping = self.shipping.quote(
            region, cart.total_weight(), result.total, method
        )
        self.inventory.apply_order_lines(lines, now)
        order = Order(
            id=self._next_id(),
            customer_id=customer.id,
            lines=lines,
            created_at=now,
            region=region,
            shipping=shipping,
            coupon_codes=list(coupons),
        )
        self._orders[order.id] = order
        self._log("order_created", order=order.id, total=str(order.total))
        return order

    # -- lifecycle -------------------------------------------------------
    def transition(self, order_id, new_status):
        order = self.get(order_id)
        if new_status not in TRANSITIONS:
            raise ValidationError(f"unknown status {new_status}")
        if new_status not in TRANSITIONS[order.status]:
            raise InvalidTransitionError(
                f"{order.id}: {order.status} -> {new_status} not allowed"
            )
        old = order.status
        order.status = new_status
        self._log("order_status", order=order.id, old=old, new=new_status)
        return order

    def mark_paid(self, order_id):
        return self.transition(order_id, "paid")

    def ship(self, order_id):
        return self.transition(order_id, "shipped")

    def deliver(self, order_id):
        return self.transition(order_id, "delivered")

    def cancel(self, order_id, now=None):
        """Cancel and put the stock back."""
        order = self.get(order_id)
        self.transition(order_id, "cancelled")
        for line in order.lines:
            self.inventory.add_stock(line.sku, line.quantity, reason="cancel", at=now)
        return order

    def refund(self, order_id, amount=None):
        """Refund the full order or a partial amount; returns refunded amount."""
        order = self.get(order_id)
        already = self._refunds.get(order_id, ZERO)
        remaining = order.total - already
        amount = remaining if amount is None else to_money(amount)
        if amount <= 0:
            raise ValidationError("refund amount must be positive")
        if amount > remaining:
            raise ValidationError("refund exceeds order total")
        self._refunds[order_id] = already + amount
        if self._refunds[order_id] == order.total:
            self.transition(order_id, "refunded")
        self._log("order_refund", order=order_id, amount=str(amount))
        return amount

    def refunded_amount(self, order_id):
        return self._refunds.get(order_id, ZERO)

    # -- queries ---------------------------------------------------------
    def by_status(self, status):
        return [o for o in self._orders.values() if o.status == status]

    def by_customer(self, customer_id):
        return [o for o in self._orders.values() if o.customer_id == customer_id]

    def revenue(self, statuses=("paid", "shipped", "delivered")):
        total = ZERO
        for order in self._orders.values():
            if order.status in statuses:
                total += order.total - self._refunds.get(order.id, ZERO)
        return total

    def search(self, query):
        """Orders matching a query like 'status:paid customer:C1 gift'."""
        filters, terms = parse_query(query)
        for key in filters:
            if key not in ("status", "customer", "region"):
                raise ValidationError(f"unknown filter: {key}")
        found = []
        for order in self._orders.values():
            if "status" in filters and order.status != filters["status"].lower():
                continue
            if "customer" in filters and order.customer_id.lower() != filters["customer"].lower():
                continue
            if "region" in filters and order.region.lower() != filters["region"].lower():
                continue
            parts = [order.id] + order.notes
            parts += [l.sku for l in order.lines] + [l.name for l in order.lines]
            haystack = " ".join(parts).lower()
            if all(t.lower() in haystack for t in terms):
                found.append(order)
        return found

    def add_note(self, order_id, text):
        order = self.get(order_id)
        order.notes.append(text)
        return order

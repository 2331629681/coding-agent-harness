"""Order status constants shared by models, orders and reports."""

PENDING = "pending"
PAID = "paid"
SHIPPED = "shipped"
DELIVERED = "delivered"
CANCELLED = "cancelled"
REFUNDED = "refunded"

ALL_STATUSES = (PENDING, PAID, SHIPPED, DELIVERED, CANCELLED, REFUNDED)

# statuses that count towards revenue
COUNTED = (PAID, SHIPPED, DELIVERED)

TRANSITIONS = {
    PENDING: {PAID, CANCELLED},
    PAID: {SHIPPED, CANCELLED, REFUNDED},
    SHIPPED: {DELIVERED, REFUNDED},
    DELIVERED: {REFUNDED},
    CANCELLED: set(),
    REFUNDED: set(),
}

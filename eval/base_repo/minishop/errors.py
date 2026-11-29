"""Exception hierarchy for minishop."""


class ShopError(Exception):
    """Base class for all minishop errors."""


class ValidationError(ShopError):
    """Raised when user supplied data is invalid."""


class OutOfStockError(ShopError):
    """Raised when inventory cannot satisfy a request."""

    def __init__(self, sku, requested, available):
        super().__init__(f"{sku}: requested {requested}, available {available}")
        self.sku = sku
        self.requested = requested
        self.available = available


class InvalidTransitionError(ShopError):
    """Raised when an order status change is not allowed."""


class CouponError(ShopError):
    """Raised when a coupon cannot be applied."""


class ConfigError(ShopError):
    """Raised when configuration is missing or malformed."""

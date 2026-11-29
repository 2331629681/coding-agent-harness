"""Pricing engine: discounts, coupons, loyalty tiers, flash sales, price books."""
import bisect
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from .errors import CouponError, ValidationError
from .money import ZERO, percent_of, split_evenly, to_money


@dataclass
class LinePrice:
    sku: str
    name: str
    quantity: int
    unit_price: Decimal
    category: str = "general"
    taxable: bool = True
    discount: Decimal = ZERO
    applied: list = field(default_factory=list)

    @property
    def gross(self):
        return to_money(self.unit_price * self.quantity)

    @property
    def net(self):
        return self.gross - self.discount

    def add_discount(self, amount, label):
        """Add a discount, never letting the line go below zero."""
        amount = to_money(amount)
        if amount <= 0:
            return ZERO
        room = self.gross - self.discount
        amount = min(amount, room)
        if amount <= 0:
            return ZERO
        self.discount += amount
        self.applied.append(label)
        return amount


@dataclass
class PricingResult:
    lines: list
    subtotal: Decimal
    discount_total: Decimal
    total: Decimal
    applied: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def line(self, sku):
        for l in self.lines:
            if l.sku == sku:
                return l
        return None


@dataclass
class PricingContext:
    customer: object = None
    today: date = None
    now: datetime = None
    subtotal: Decimal = ZERO


class Discount:
    """Base class. Subclasses implement apply(lines, ctx) -> Decimal added."""

    priority = 100

    def __init__(self, code):
        self.code = code

    def apply(self, lines, ctx):
        raise NotImplementedError

    def describe(self):
        return self.code


def _matches(line, categories, skus):
    if categories and line.category not in categories:
        return False
    if skus and line.sku not in skus:
        return False
    return True


class PercentDiscount(Discount):
    priority = 50

    def __init__(self, code, percent, min_subtotal=0, categories=None, skus=None):
        super().__init__(code)
        if not (0 < Decimal(str(percent)) <= 100):
            raise ValidationError("percent must be in (0, 100]")
        self.percent = Decimal(str(percent))
        self.min_subtotal = to_money(min_subtotal)
        self.categories = set(categories or [])
        self.skus = set(skus or [])

    def apply(self, lines, ctx):
        if ctx.subtotal < self.min_subtotal:
            return ZERO
        total = ZERO
        for line in lines:
            if not _matches(line, self.categories, self.skus):
                continue
            total += line.add_discount(percent_of(line.net, self.percent), self.code)
        return total


class FixedDiscount(Discount):
    """A fixed amount off the whole order, spread across lines by value."""

    priority = 80

    def __init__(self, code, amount, min_subtotal=0):
        super().__init__(code)
        self.amount = to_money(amount)
        self.min_subtotal = to_money(min_subtotal)

    def apply(self, lines, ctx):
        if ctx.subtotal < self.min_subtotal or not lines:
            return ZERO
        target = min(self.amount, sum((l.net for l in lines), ZERO))
        if target <= 0:
            return ZERO
        base = sum((l.net for l in lines), ZERO)
        shares = []
        allocated = ZERO
        for line in lines[:-1]:
            share = to_money(target * line.net / base)
            shares.append(share)
            allocated += share
        shares.append(target - allocated)
        total = ZERO
        for line, share in zip(lines, shares):
            total += line.add_discount(share, self.code)
        return total


class BulkTierDiscount(Discount):
    """Percent off a line when quantity reaches a tier threshold."""

    priority = 20

    def __init__(self, code, tiers, sku=None, category=None):
        super().__init__(code)
        if not tiers:
            raise ValidationError("tiers required")
        self.tiers = sorted((int(q), Decimal(str(p))) for q, p in tiers)
        self.sku = sku
        self.category = category

    def percent_for(self, quantity):
        pct = Decimal(0)
        for min_qty, percent in self.tiers:
            if quantity >= min_qty:
                pct = percent
        return pct

    def apply(self, lines, ctx):
        total = ZERO
        for line in lines:
            if self.sku and line.sku != self.sku:
                continue
            if self.category and line.category != self.category:
                continue
            pct = self.percent_for(line.quantity)
            if pct > 0:
                total += line.add_discount(percent_of(line.net, pct), self.code)
        return total


class BuyXGetYDiscount(Discount):
    """Buy `buy` units, get `get` units free (repeats)."""

    priority = 10

    def __init__(self, code, sku, buy, get):
        super().__init__(code)
        if buy <= 0 or get <= 0:
            raise ValidationError("buy and get must be positive")
        self.sku = sku
        self.buy = buy
        self.get = get

    def free_units(self, quantity):
        group = self.buy + self.get
        return (quantity // group) * self.get

    def apply(self, lines, ctx):
        total = ZERO
        for line in lines:
            if line.sku != self.sku:
                continue
            free = self.free_units(line.quantity)
            if free:
                total += line.add_discount(line.unit_price * free, self.code)
        return total


class LoyaltyDiscount(Discount):
    """Percent off for members, by tier."""

    priority = 60

    def __init__(self, percents=None, code="LOYALTY"):
        super().__init__(code)
        self.percents = dict(percents or {"silver": 3, "gold": 5, "platinum": 8})

    def apply(self, lines, ctx):
        customer = ctx.customer
        if customer is None:
            return ZERO
        pct = self.percents.get(customer.tier)
        if not pct:
            return ZERO
        total = ZERO
        for line in lines:
            total += line.add_discount(percent_of(line.net, pct), self.code)
        return total


class FlashSale(Discount):
    """Time-boxed percent discount, active for start <= now < end."""

    priority = 30

    def __init__(self, code, percent, start, end, category=None):
        super().__init__(code)
        self.percent = Decimal(str(percent))
        self.start = start
        self.end = end
        self.category = category

    def is_active(self, now):
        if now is None:
            return False
        return self.start <= now <= self.end

    def apply(self, lines, ctx):
        if not self.is_active(ctx.now):
            return ZERO
        total = ZERO
        for line in lines:
            if self.category and line.category != self.category:
                continue
            total += line.add_discount(percent_of(line.net, self.percent), self.code)
        return total


@dataclass
class Coupon:
    code: str
    discount: Discount
    valid_from: date = None
    valid_until: date = None
    max_uses: int = None
    used: int = 0
    members_only: bool = False

    def check(self, today, customer=None):
        """Raise CouponError if the coupon cannot be used right now."""
        if self.valid_from is not None and today < self.valid_from:
            raise CouponError(f"{self.code}: not valid until {self.valid_from}")
        if self.valid_until is not None and today > self.valid_until:
            raise CouponError(f"{self.code}: expired on {self.valid_until}")
        if self.max_uses is not None and self.used >= self.max_uses:
            raise CouponError(f"{self.code}: usage limit reached")
        if self.members_only and (customer is None or not customer.is_member()):
            raise CouponError(f"{self.code}: members only")


class CouponRegistry:
    def __init__(self):
        self._coupons = {}

    def register(self, coupon):
        key = coupon.code.upper()
        if key in self._coupons:
            raise ValidationError(f"duplicate coupon {coupon.code}")
        self._coupons[key] = coupon
        return coupon

    def get(self, code):
        coupon = self._coupons.get(code.strip().upper())
        if coupon is None:
            raise CouponError(f"unknown coupon {code}")
        return coupon

    def redeem(self, code):
        coupon = self.get(code)
        coupon.used += 1
        return coupon

    def codes(self):
        return sorted(self._coupons)

    def active_on(self, today):
        out = []
        for coupon in self._coupons.values():
            try:
                coupon.check(today)
            except CouponError:
                continue
            out.append(coupon.code)
        return sorted(out)


class PricingEngine:
    """Combine automatic discounts, loyalty and coupons for a cart."""

    def __init__(self, config=None, discounts=None, registry=None):
        self.config = config
        self.discounts = list(discounts or [])
        self.registry = registry or CouponRegistry()
        if config is not None:
            self.max_discount_percent = Decimal(
                str(config.get_float("pricing", "max_discount_percent", 50))
            )
            self.stack = config.get_bool("pricing", "stack_discounts", True)
        else:
            self.max_discount_percent = Decimal(50)
            self.stack = True

    def add_discount(self, discount):
        self.discounts.append(discount)

    def _build_lines(self, cart):
        return [
            LinePrice(
                sku=i.sku,
                name=i.name,
                quantity=i.quantity,
                unit_price=i.unit_price,
                category=i.category,
                taxable=i.taxable,
            )
            for i in cart.items
        ]

    def _collect(self, coupons, ctx):
        chosen = list(self.discounts)
        applied_coupons = []
        warnings = []
        seen = set()
        for code in coupons:
            key = code.strip().upper()
            if key in seen:
                warnings.append(f"{code}: duplicate coupon ignored")
                continue
            seen.add(key)
            coupon = self.registry.get(code)
            coupon.check(ctx.today, ctx.customer)
            chosen.append(coupon.discount)
            applied_coupons.append(coupon)
        chosen.sort(key=lambda d: d.priority)
        return chosen, applied_coupons, warnings

    def price(self, cart, coupons=(), customer=None, today=None, now=None):
        if today is None:
            today = (now or datetime.now()).date()
        subtotal = cart.subtotal()
        ctx = PricingContext(customer=customer, today=today, now=now, subtotal=subtotal)
        discounts, applied_coupons, warnings = self._collect(coupons, ctx)
        lines = self._build_lines(cart)
        applied = []

        if self.stack:
            for d in discounts:
                if d.apply(lines, ctx) > 0:
                    applied.append(d.code)
        else:
            best_total, best_lines, best_code = ZERO, None, None
            for d in discounts:
                trial = self._build_lines(cart)
                amount = d.apply(trial, ctx)
                if amount > best_total:
                    best_total, best_lines, best_code = amount, trial, d.code
            if best_lines is not None:
                lines = best_lines
                applied.append(best_code)

        self._enforce_cap(lines, subtotal, warnings)
        discount_total = sum((l.discount for l in lines), ZERO)
        for coupon in applied_coupons:
            self.registry.redeem(coupon.code)
        return PricingResult(
            lines=lines,
            subtotal=subtotal,
            discount_total=discount_total,
            total=subtotal - discount_total,
            applied=applied,
            warnings=warnings,
        )

    def _enforce_cap(self, lines, subtotal, warnings):
        """Scale discounts down so they never exceed the configured cap."""
        cap = percent_of(subtotal, self.max_discount_percent)
        total = sum((l.discount for l in lines), ZERO)
        if total <= cap or total == 0:
            return
        warnings.append(f"discount capped at {self.max_discount_percent}%")
        scaled = []
        for line in lines:
            scaled.append(to_money(line.discount * cap / total))
        diff = cap - sum(scaled, ZERO)
        if scaled:
            scaled[-1] += diff
        for line, new in zip(lines, scaled):
            line.discount = max(new, ZERO)


class PriceBook:
    """Time-versioned prices: price_on(sku, day) returns the effective price."""

    def __init__(self):
        self._dates = {}
        self._prices = {}

    def set_price(self, sku, price, effective):
        dates = self._dates.setdefault(sku, [])
        prices = self._prices.setdefault(sku, [])
        idx = bisect.bisect_left(dates, effective)
        if idx < len(dates) and dates[idx] == effective:
            prices[idx] = to_money(price)
            return
        dates.insert(idx, effective)
        prices.insert(idx, to_money(price))

    def price_on(self, sku, day):
        dates = self._dates.get(sku)
        if not dates:
            raise ValidationError(f"no prices for {sku}")
        idx = bisect.bisect_right(dates, day)
        if idx == 0:
            raise ValidationError(f"{sku} has no price on {day}")
        return self._prices[sku][idx - 1]

    def history(self, sku):
        return list(zip(self._dates.get(sku, []), self._prices.get(sku, [])))

    def changes_between(self, sku, start, end):
        """Price changes whose effective date is in [start, end]."""
        return [(d, p) for d, p in self.history(sku) if start <= d <= end]


def psychological_price(price, ending=Decimal("0.99")):
    """Round a price up to the next X.99 ending."""
    price = to_money(price)
    whole = int(price)
    candidate = Decimal(whole) + ending
    if candidate < price:
        candidate += 1
    return to_money(candidate)


def convert_currency(amount, rate, fee_percent=0):
    """Convert using a rate, then apply an optional fee percent."""
    converted = to_money(Decimal(amount) * Decimal(str(rate)))
    if fee_percent:
        converted += percent_of(converted, fee_percent)
    return to_money(converted)


def margin_after_discount(price, cost, discount):
    """Gross margin fraction after discount; 0.0 when nothing is left."""
    net = to_money(price) - to_money(discount)
    if net <= 0:
        return 0.0
    return float((net - to_money(cost)) / net)


def bundle_price(prices, bundle_percent):
    """Price for a bundle: sum of items minus bundle_percent."""
    total = sum((to_money(p) for p in prices), ZERO)
    return total - percent_of(total, bundle_percent)


def unit_savings(line):
    """Savings per unit for a priced line."""
    if line.quantity == 0:
        return ZERO
    return to_money(line.discount / line.quantity)


def best_coupon(engine_factory, cart, codes, customer=None, today=None):
    """Return the coupon code (from codes) giving the largest discount.

    engine_factory builds a fresh PricingEngine so usage counters on the
    real registry are not consumed while comparing.
    """
    best_code, best_amount = None, ZERO
    for code in codes:
        engine = engine_factory()
        try:
            result = engine.price(cart, coupons=[code], customer=customer, today=today)
        except CouponError:
            continue
        if result.discount_total > best_amount:
            best_code, best_amount = code, result.discount_total
    return best_code


def allocate_discount(amounts, total_discount):
    """Allocate total_discount proportionally over amounts (cents exact)."""
    amounts = [to_money(a) for a in amounts]
    base = sum(amounts, ZERO)
    if base <= 0:
        return [ZERO for _ in amounts]
    total_discount = min(to_money(total_discount), base)
    shares = [to_money(total_discount * a / base) for a in amounts]
    diff = total_discount - sum(shares, ZERO)
    if shares:
        shares[-1] += diff
    return shares


def tiered_percent(subtotal, tiers):
    """tiers: list of (threshold, percent). Highest matching threshold wins."""
    pct = 0
    for threshold, percent in sorted(tiers):
        if subtotal >= to_money(threshold):
            pct = percent
    return pct


class PromotionCalendar:
    """Named date windows during which extra discounts are switched on."""

    def __init__(self):
        self._windows = []

    def add(self, name, start, end, discount):
        if end < start:
            raise ValidationError("promotion ends before it starts")
        self._windows.append((name, start, end, discount))

    def active(self, day):
        """Promotions whose window contains day (both ends inclusive)."""
        return [w for w in self._windows if w[1] <= day <= w[2]]

    def discounts_for(self, day):
        return [w[3] for w in self.active(day)]

    def names_for(self, day):
        return sorted(w[0] for w in self.active(day))

    def next_start(self, day):
        """Earliest promotion start strictly after day, or None."""
        future = [w[1] for w in self._windows if w[1] > day]
        return min(future) if future else None

    def install(self, engine, day):
        """Add every active promotion discount to the engine."""
        for discount in self.discounts_for(day):
            engine.add_discount(discount)
        return len(self.active(day))


def explain(result, symbol="$"):
    """Human readable breakdown of a PricingResult."""
    from .money import format_money

    rows = []
    for line in result.lines:
        text = f"{line.name} x{line.quantity} @ {format_money(line.unit_price, symbol)}"
        text += f" = {format_money(line.gross, symbol)}"
        if line.discount:
            tags = ",".join(sorted(set(line.applied)))
            text += f" (-{format_money(line.discount, symbol)} {tags})"
        rows.append(text)
    rows.append(f"Subtotal: {format_money(result.subtotal, symbol)}")
    rows.append(f"Discounts: {format_money(result.discount_total, symbol)}")
    rows.append(f"Total: {format_money(result.total, symbol)}")
    for warning in result.warnings:
        rows.append(f"! {warning}")
    return "\n".join(rows)


def effective_discount_percent(result):
    """Overall discount as a percentage of subtotal (0.0 for empty carts)."""
    if result.subtotal == 0:
        return 0.0
    return float(result.discount_total / result.subtotal * 100)


def cheapest_line(result):
    """Line with the lowest net value, or None."""
    if not result.lines:
        return None
    return min(result.lines, key=lambda l: l.net)


def price_floor(cost, min_margin):
    """Lowest price that still achieves min_margin (fraction) on cost."""
    if not (0 <= min_margin < 1):
        raise ValidationError("min_margin must be in [0, 1)")
    return to_money(Decimal(cost) / (Decimal(1) - Decimal(str(min_margin))))


def markup_price(cost, markup_percent):
    """Price obtained by marking up cost by markup_percent."""
    cost = to_money(cost)
    return cost + percent_of(cost, markup_percent)


def round_to_nearest(amount, step=Decimal("0.05")):
    """Round to the nearest multiple of step (half up)."""
    amount = Decimal(amount)
    step = Decimal(step)
    units = (amount / step).quantize(Decimal(1), rounding="ROUND_HALF_UP")
    return to_money(units * step)

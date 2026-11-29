"""Sales reporting: statistics helpers and the SalesReport aggregator."""
import csv
import io
import math
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal

from .dates import date_range, month_range, quarter_of, week_start
from .errors import ValidationError
from .money import ZERO, format_money, to_money
from .textutils import pad_table

COUNTED_STATUSES = ("paid", "shipped", "delivered")


# ---------------------------------------------------------------------------
# statistics helpers
# ---------------------------------------------------------------------------

def mean(values):
    values = list(values)
    if not values:
        return 0.0
    return sum(values) / len(values)


def median(values):
    values = sorted(values)
    n = len(values)
    if n == 0:
        return 0.0
    mid = n // 2
    if n % 2:
        return values[mid]
    return (values[mid - 1] + values[mid]) / 2


def percentile(values, pct):
    """Linear-interpolated percentile (pct in 0..100)."""
    if not 0 <= pct <= 100:
        raise ValidationError("percentile must be within 0..100")
    values = sorted(values)
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    rank = (pct / 100.0) * (len(values) - 1)
    low = int(math.floor(rank))
    high = int(math.ceil(rank))
    if low == high:
        return float(values[low])
    frac = rank - low
    return float(values[low] + (values[high] - values[low]) * frac)


def stdev(values):
    """Sample standard deviation (n - 1 denominator)."""
    values = list(values)
    n = len(values)
    if n < 2:
        return 0.0
    m = mean(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (n - 1))


def moving_average(values, window):
    """Trailing moving average; the first window-1 points use what exists."""
    if window <= 0:
        raise ValidationError("window must be positive")
    out = []
    for i in range(len(values)):
        start = max(0, i - window + 1)
        chunk = values[start : i + 1]
        out.append(sum(chunk) / len(chunk))
    return out


def growth_rate(previous, current):
    """Fractional growth from previous to current; None if previous is zero."""
    if previous == 0:
        return None
    return float((current - previous) / previous)


def cumulative(values):
    total = 0
    out = []
    for v in values:
        total += v
        out.append(total)
    return out


def histogram(values, bucket_size):
    """Count values per bucket; keys are bucket lower bounds."""
    if bucket_size <= 0:
        raise ValidationError("bucket_size must be positive")
    counts = Counter()
    for v in values:
        counts[int(v // bucket_size) * bucket_size] += 1
    return dict(sorted(counts.items()))


def top_n(mapping, n, reverse=True):
    """Top n (key, value) pairs; ties are broken by key for stable output."""
    items = sorted(mapping.items(), key=lambda kv: (kv[1], kv[0]), reverse=reverse)
    if not reverse:
        return items[:n]
    # for descending values keep keys ascending among equal values
    items.sort(key=lambda kv: kv[0])
    items.sort(key=lambda kv: kv[1], reverse=True)
    return items[:n]


# ---------------------------------------------------------------------------
# SalesReport
# ---------------------------------------------------------------------------

class SalesReport:
    """Aggregations over a collection of Order objects."""

    def __init__(self, orders, products=None, statuses=COUNTED_STATUSES):
        self.all_orders = list(orders)
        self.products = products or {}
        self.statuses = tuple(statuses)
        self.orders = [o for o in self.all_orders if o.status in self.statuses]

    # -- totals ----------------------------------------------------------
    def order_count(self):
        return len(self.orders)

    def total_revenue(self):
        total = ZERO
        for o in self.orders:
            total += o.total
        return total

    def total_units(self):
        return sum(o.item_count() for o in self.orders)

    def average_order_value(self):
        if not self.orders:
            return ZERO
        return to_money(self.total_revenue() / len(self.orders))

    def median_order_value(self):
        return median([float(o.total) for o in self.orders])

    def order_value_percentile(self, pct):
        return percentile([float(o.total) for o in self.orders], pct)

    def largest_order(self):
        if not self.orders:
            return None
        return max(self.orders, key=lambda o: (o.total, o.id))

    # -- time series -----------------------------------------------------
    def revenue_by_day(self, start=None, end=None):
        """Mapping date -> revenue, zero-filled between start and end."""
        buckets = defaultdict(lambda: ZERO)
        for o in self.orders:
            buckets[o.created_at.date()] += o.total
        if not buckets and (start is None or end is None):
            return {}
        start = start or min(buckets)
        end = end or max(buckets)
        return {d: buckets.get(d, ZERO) for d in date_range(start, end)}

    def orders_by_day(self, start=None, end=None):
        counts = Counter(o.created_at.date() for o in self.orders)
        if not counts and (start is None or end is None):
            return {}
        start = start or min(counts)
        end = end or max(counts)
        return {d: counts.get(d, 0) for d in date_range(start, end)}

    def revenue_by_month(self):
        buckets = defaultdict(lambda: ZERO)
        for o in self.orders:
            key = (o.created_at.year, o.created_at.month)
            buckets[key] += o.total
        if not buckets:
            return {}
        first, last = min(buckets), max(buckets)
        start = date(first[0], first[1], 1)
        end = date(last[0], last[1], 1)
        return {ym: buckets.get(ym, ZERO) for ym in month_range(start, end)}

    def revenue_by_quarter(self):
        buckets = defaultdict(lambda: ZERO)
        for o in self.orders:
            d = o.created_at.date()
            buckets[(d.year, quarter_of(d))] += o.total
        return dict(sorted(buckets.items()))

    def revenue_by_week(self, first_weekday=0):
        buckets = defaultdict(lambda: ZERO)
        for o in self.orders:
            buckets[week_start(o.created_at.date(), first_weekday)] += o.total
        return dict(sorted(buckets.items()))

    def weekday_distribution(self):
        """Orders per weekday, index 0 = Monday."""
        counts = [0] * 7
        for o in self.orders:
            counts[o.created_at.weekday()] += 1
        return counts

    def hourly_distribution(self):
        counts = [0] * 24
        for o in self.orders:
            counts[o.created_at.hour] += 1
        return counts

    def busiest_day(self):
        by_day = self.revenue_by_day()
        if not by_day:
            return None
        best = max(by_day.items(), key=lambda kv: (kv[1], -kv[0].toordinal()))
        return best

    def daily_moving_average(self, window=7, start=None, end=None):
        series = self.revenue_by_day(start, end)
        days = list(series)
        values = [float(series[d]) for d in days]
        return list(zip(days, moving_average(values, window)))

    def month_over_month(self):
        """List of (year, month, revenue, growth) with growth vs prior month."""
        by_month = self.revenue_by_month()
        out = []
        prev = None
        for ym, revenue in by_month.items():
            growth = growth_rate(prev, revenue) if prev is not None else None
            out.append((ym[0], ym[1], revenue, growth))
            prev = revenue
        return out

    # -- products and categories ----------------------------------------
    def units_by_sku(self):
        counts = Counter()
        for o in self.orders:
            for line in o.lines:
                counts[line.sku] += line.quantity
        return dict(counts)

    def revenue_by_sku(self):
        totals = defaultdict(lambda: ZERO)
        for o in self.orders:
            for line in o.lines:
                totals[line.sku] += line.net
        return dict(totals)

    def revenue_by_category(self):
        totals = defaultdict(lambda: ZERO)
        for o in self.orders:
            for line in o.lines:
                totals[line.category] += line.net
        return dict(totals)

    def category_share(self):
        """Category revenue as fractions of total net revenue."""
        by_cat = self.revenue_by_category()
        total = sum(by_cat.values(), ZERO)
        if total == 0:
            return {}
        return {c: float(v / total) for c, v in by_cat.items()}

    def top_products(self, n=5, by="revenue"):
        if by == "revenue":
            data = self.revenue_by_sku()
        elif by == "units":
            data = self.units_by_sku()
        else:
            raise ValidationError(f"unknown ranking: {by}")
        return top_n(data, n)

    def slow_movers(self, max_units=1):
        """SKUs known to the catalogue that sold at most max_units."""
        sold = self.units_by_sku()
        out = []
        for sku in sorted(self.products):
            if sold.get(sku, 0) <= max_units:
                out.append(sku)
        return out

    def basket_pairs(self, min_count=2):
        """Pairs of SKUs bought together at least min_count times."""
        pairs = Counter()
        for o in self.orders:
            skus = sorted({line.sku for line in o.lines})
            for i in range(len(skus)):
                for j in range(i + 1, len(skus)):
                    pairs[(skus[i], skus[j])] += 1
        return {p: c for p, c in sorted(pairs.items()) if c >= min_count}

    # -- customers -------------------------------------------------------
    def customer_totals(self):
        totals = defaultdict(lambda: ZERO)
        for o in self.orders:
            totals[o.customer_id] += o.total
        return dict(totals)

    def orders_per_customer(self):
        return dict(Counter(o.customer_id for o in self.orders))

    def top_customers(self, n=5):
        return top_n(self.customer_totals(), n)

    def repeat_customer_rate(self):
        """Fraction of customers with more than one counted order."""
        per_customer = self.orders_per_customer()
        if not per_customer:
            return 0.0
        repeat = sum(1 for c in per_customer.values() if c > 1)
        return repeat / len(per_customer)

    def customer_lifetime_value(self, customer_id):
        return self.customer_totals().get(customer_id, ZERO)

    def first_order_dates(self):
        first = {}
        for o in sorted(self.orders, key=lambda o: o.created_at):
            first.setdefault(o.customer_id, o.created_at.date())
        return first

    def new_vs_returning(self, start, end):
        """Count orders in [start, end] from new vs returning customers."""
        first = self.first_order_dates()
        new = returning = 0
        for o in self.orders:
            d = o.created_at.date()
            if d < start or d > end:
                continue
            if first[o.customer_id] >= start:
                new += 1
            else:
                returning += 1
        return {"new": new, "returning": returning}

    def cohort_retention(self):
        """Map cohort month -> {months_since: distinct active customers}."""
        first = self.first_order_dates()
        cohorts = defaultdict(lambda: defaultdict(set))
        for o in self.orders:
            d = o.created_at.date()
            f = first[o.customer_id]
            cohort = (f.year, f.month)
            offset = (d.year - f.year) * 12 + (d.month - f.month)
            cohorts[cohort][offset].add(o.customer_id)
        result = {}
        for cohort in sorted(cohorts):
            result[cohort] = {
                off: len(custs) for off, custs in sorted(cohorts[cohort].items())
            }
        return result

    # -- money breakdowns --------------------------------------------------
    def discount_summary(self):
        gross = sum((o.subtotal for o in self.orders), ZERO)
        discount = sum((o.discount_total for o in self.orders), ZERO)
        rate = float(discount / gross) if gross else 0.0
        return {"gross": gross, "discount": discount, "rate": rate}

    def tax_summary(self):
        by_region = defaultdict(lambda: ZERO)
        for o in self.orders:
            by_region[o.region] += o.tax_total
        return dict(sorted(by_region.items()))

    def shipping_summary(self):
        total = sum((o.shipping for o in self.orders), ZERO)
        free = sum(1 for o in self.orders if o.shipping == 0)
        return {"total": total, "free_orders": free, "orders": len(self.orders)}

    def coupon_usage(self):
        usage = Counter()
        for o in self.orders:
            for code in o.coupon_codes:
                usage[code.upper()] += 1
        return dict(sorted(usage.items()))

    def refund_rate(self):
        """Share of all orders (any status) that ended refunded."""
        if not self.all_orders:
            return 0.0
        refunded = sum(1 for o in self.all_orders if o.status == "refunded")
        return refunded / len(self.all_orders)

    def cancellation_rate(self):
        if not self.all_orders:
            return 0.0
        cancelled = sum(1 for o in self.all_orders if o.status == "cancelled")
        return cancelled / len(self.all_orders)

    # -- margin ----------------------------------------------------------
    def gross_profit(self):
        """Net line revenue minus cost for products with known cost."""
        profit = ZERO
        for o in self.orders:
            for line in o.lines:
                product = self.products.get(line.sku)
                if product is None or product.cost is None:
                    continue
                profit += line.net - to_money(product.cost * line.quantity)
        return profit

    def margin_by_category(self):
        revenue = defaultdict(lambda: ZERO)
        cost = defaultdict(lambda: ZERO)
        for o in self.orders:
            for line in o.lines:
                product = self.products.get(line.sku)
                if product is None or product.cost is None:
                    continue
                revenue[line.category] += line.net
                cost[line.category] += to_money(product.cost * line.quantity)
        out = {}
        for cat, rev in revenue.items():
            out[cat] = float((rev - cost[cat]) / rev) if rev else 0.0
        return dict(sorted(out.items()))

    # -- period comparison ---------------------------------------------
    def between(self, start, end):
        """A new report restricted to orders dated in [start, end]."""
        subset = [
            o for o in self.all_orders if start <= o.created_at.date() <= end
        ]
        return SalesReport(subset, self.products, self.statuses)

    def compare_periods(self, start_a, end_a, start_b, end_b):
        a = self.between(start_a, end_a)
        b = self.between(start_b, end_b)
        rev_a, rev_b = a.total_revenue(), b.total_revenue()
        return {
            "revenue_a": rev_a,
            "revenue_b": rev_b,
            "orders_a": a.order_count(),
            "orders_b": b.order_count(),
            "revenue_growth": growth_rate(rev_a, rev_b),
        }

    def last_n_days(self, today, days):
        start = today - timedelta(days=days)
        return self.between(start, today)


# ---------------------------------------------------------------------------
# receivables aging
# ---------------------------------------------------------------------------

AGING_BUCKETS = (("0-7", 0, 7), ("8-30", 8, 30), ("31-60", 31, 60), ("60+", 61, None))


def aging_report(orders, today):
    """Bucket unpaid (pending) orders by age in days since creation."""
    buckets = {name: {"count": 0, "amount": ZERO} for name, _, _ in AGING_BUCKETS}
    for o in orders:
        if o.status != "pending":
            continue
        age = (today - o.created_at.date()).days
        if age < 0:
            continue
        for name, low, high in AGING_BUCKETS:
            if age >= low and (high is None or age <= high):
                buckets[name]["count"] += 1
                buckets[name]["amount"] += o.total
                break
    return buckets


def overdue_orders(orders, today, grace_days=14):
    """Pending orders older than grace_days, oldest first."""
    late = [
        o
        for o in orders
        if o.status == "pending" and (today - o.created_at.date()).days > grace_days
    ]
    return sorted(late, key=lambda o: (o.created_at, o.id))


# ---------------------------------------------------------------------------
# rendering
# ---------------------------------------------------------------------------

def render_summary(report, symbol="$"):
    """Plain-text summary block."""
    lines = [
        f"Orders:        {report.order_count()}",
        f"Units sold:    {report.total_units()}",
        f"Revenue:       {format_money(report.total_revenue(), symbol)}",
        f"Avg order:     {format_money(report.average_order_value(), symbol)}",
    ]
    disc = report.discount_summary()
    lines.append(f"Discounts:     {format_money(disc['discount'], symbol)} ({disc['rate'] * 100:.1f}%)")
    ship = report.shipping_summary()
    lines.append(f"Shipping:      {format_money(ship['total'], symbol)}")
    return "\n".join(lines)


def render_top_products(report, n=5, by="revenue", symbol="$"):
    rows = []
    for rank, (sku, value) in enumerate(report.top_products(n, by), start=1):
        shown = format_money(value, symbol) if by == "revenue" else str(value)
        rows.append([rank, sku, shown])
    return pad_table(["#", "SKU", by], rows)


def render_daily_table(report, start=None, end=None, symbol="$"):
    series = report.revenue_by_day(start, end)
    counts = report.orders_by_day(start, end)
    rows = [
        [d.isoformat(), counts.get(d, 0), format_money(v, symbol)]
        for d, v in series.items()
    ]
    return pad_table(["date", "orders", "revenue"], rows)


def daily_csv(report, start=None, end=None):
    """CSV text with date,orders,revenue columns."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["date", "orders", "revenue"])
    series = report.revenue_by_day(start, end)
    counts = report.orders_by_day(start, end)
    for d, v in series.items():
        writer.writerow([d.isoformat(), counts.get(d, 0), f"{v:.2f}"])
    return buf.getvalue()


def orders_csv(orders):
    """CSV export of orders, one row per order."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        ["id", "customer", "created", "status", "region", "subtotal", "discount", "tax", "shipping", "total"]
    )
    for o in orders:
        writer.writerow(
            [
                o.id,
                o.customer_id,
                o.created_at.isoformat() if o.created_at else "",
                o.status,
                o.region,
                f"{o.subtotal:.2f}",
                f"{o.discount_total:.2f}",
                f"{o.tax_total:.2f}",
                f"{o.shipping:.2f}",
                f"{o.total:.2f}",
            ]
        )
    return buf.getvalue()


def render_cohorts(report):
    data = report.cohort_retention()
    if not data:
        return "(no data)"
    width = max(max(offs) for offs in data.values()) + 1
    headers = ["cohort"] + [f"m{i}" for i in range(width)]
    rows = []
    for (year, month), offs in data.items():
        rows.append([f"{year}-{month:02d}"] + [offs.get(i, 0) for i in range(width)])
    return pad_table(headers, rows)


def render_aging(buckets, symbol="$"):
    rows = [
        [name, b["count"], format_money(b["amount"], symbol)]
        for name, b in buckets.items()
    ]
    return pad_table(["age", "orders", "amount"], rows)


def build_dashboard(report, today, symbol="$"):
    """Everything above in one text blob."""
    parts = [
        "== Summary ==",
        render_summary(report, symbol),
        "",
        "== Top products ==",
        render_top_products(report, 5, "revenue", symbol),
        "",
        "== Last 7 days ==",
        render_daily_table(report, today - timedelta(days=6), today, symbol),
        "",
        "== Aging ==",
        render_aging(aging_report(report.all_orders, today), symbol),
    ]
    return "\n".join(parts)


def order_value_buckets(orders, bucket_size=50):
    """Histogram of order totals: lower bound -> number of orders."""
    return histogram([float(o.total) for o in orders], bucket_size)


def daily_run_rate(report, days=30):
    """Average revenue per calendar day over the last `days` days with data."""
    series = report.revenue_by_day()
    if not series:
        return ZERO
    last = max(series)
    window = [v for d, v in series.items() if (last - d).days < days]
    return to_money(sum(window, ZERO) / len(window))


def weekly_summary(report, first_weekday=0):
    """Rows of (week_start, orders, revenue) sorted by week."""
    revenue = report.revenue_by_week(first_weekday)
    orders = Counter(week_start(o.created_at.date(), first_weekday) for o in report.orders)
    return [(start, orders.get(start, 0), value) for start, value in revenue.items()]


def revenue_by_category_csv(report):
    """CSV text: category,revenue,share sorted by revenue (desc), then name."""
    by_cat = report.revenue_by_category()
    shares = report.category_share()
    ordered = sorted(by_cat.items(), key=lambda kv: (-kv[1], kv[0]))
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(["category", "revenue", "share"])
    for cat, revenue in ordered:
        writer.writerow([cat, f"{revenue:.2f}", f"{shares.get(cat, 0.0):.4f}"])
    return buf.getvalue()

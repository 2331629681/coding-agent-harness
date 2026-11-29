"""Plain statistics helpers (no dependency on the rest of the package)."""
import math
from collections import Counter

from .errors import ValidationError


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

"""Money helpers. All amounts are Decimal quantized to cents."""
from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

from .errors import ValidationError

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def to_money(value):
    """Convert int/str/float/Decimal to a Decimal rounded half-up to cents."""
    if isinstance(value, float):
        value = Decimal(str(value))
    try:
        number = Decimal(value)
        if not number.is_finite():
            raise ValueError("non-finite")
        return number.quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        raise ValidationError(f"not a money value: {value!r}")


def parse_money(text):
    """Parse strings like '$1,234.50' or '12.5' into Decimal money."""
    if text is None:
        raise ValidationError("empty money value")
    cleaned = str(text).strip().replace("$", "").replace(",", "")
    if not cleaned:
        raise ValidationError("empty money value")
    return to_money(cleaned)


def format_money(value, symbol="$"):
    value = to_money(value)
    sign = "-" if value < 0 else ""
    return f"{sign}{symbol}{abs(value):,.2f}"


def percent_of(amount, percent):
    """Return percent% of amount rounded to cents."""
    return to_money(Decimal(amount) * Decimal(str(percent)) / Decimal(100))


def split_evenly(total, parts):
    """Split total into `parts` amounts that sum exactly to total."""
    if parts <= 0:
        raise ValidationError("parts must be positive")
    total = to_money(total)
    base = (total / parts).quantize(CENT, rounding=ROUND_HALF_UP)
    amounts = [base] * parts
    diff = total - base * parts
    step = CENT if diff > 0 else -CENT
    i = 0
    while diff != 0:
        amounts[i % parts] += step
        diff -= step
        i += 1
    return amounts


def sum_money(values):
    total = ZERO
    for v in values:
        total += to_money(v)
    return total

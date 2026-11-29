"""Date and time helpers."""
import calendar
from datetime import date, datetime, timedelta, timezone

from .errors import ValidationError

_DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%d.%m.%Y")


def parse_date(text):
    """Parse a date in one of the supported formats."""
    if isinstance(text, datetime):
        return text.date()
    if isinstance(text, date):
        return text
    s = str(text).strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValidationError(f"unrecognised date: {text!r}")


def parse_datetime(text):
    """Parse ISO-8601 text into an aware UTC datetime.

    Accepts 'Z' suffix, +HH:MM offsets, or naive text (assumed UTC).
    """
    s = str(text).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    s = s.replace(" ", "T", 1) if "T" not in s and " " in s else s
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        raise ValidationError(f"unrecognised datetime: {text!r}")
    return to_utc(dt)


def to_utc(dt):
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_date(d, fmt="%Y-%m-%d"):
    return d.strftime(fmt)


def is_weekend(d):
    return d.weekday() >= 5


def add_business_days(start, n, holidays=()):
    """Return the date n business days after start (n may be negative)."""
    holidays = set(holidays)
    step = 1 if n >= 0 else -1
    remaining = abs(n)
    current = start
    while remaining > 0:
        current += timedelta(days=step)
        if is_weekend(current) or current in holidays:
            continue
        remaining -= 1
    return current


def business_days_between(a, b, holidays=()):
    """Count business days in the half-open interval [a, b)."""
    holidays = set(holidays)
    if b < a:
        return -business_days_between(b, a, holidays)
    count = 0
    cur = a
    while cur < b:
        if not is_weekend(cur) and cur not in holidays:
            count += 1
        cur += timedelta(days=1)
    return count


def days_between(a, b):
    """Whole days from a to b (positive when b is later)."""
    return (b - a).days


def start_of_month(d):
    return d.replace(day=1)


def end_of_month(d):
    last = calendar.monthrange(d.year, d.month)[1]
    return d.replace(day=last)


def add_months(d, months):
    """Add months, clamping the day to the target month length."""
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def month_range(start, end):
    """List (year, month) tuples from start to end inclusive."""
    out = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def quarter_of(d):
    return (d.month - 1) // 3 + 1


def week_start(d, first_weekday=0):
    """Return the start of the week containing d (0=Monday)."""
    offset = (d.weekday() - first_weekday) % 7
    return d - timedelta(days=offset)


def date_range(start, end):
    """Inclusive list of dates from start to end."""
    out = []
    cur = start
    while cur <= end:
        out.append(cur)
        cur += timedelta(days=1)
    return out


def age_in_days(d, today=None):
    today = today or date.today()
    return (today - d).days


def is_leap_year(year):
    return calendar.isleap(year)


def next_business_day(d, holidays=()):
    """First business day strictly after d."""
    holidays = set(holidays)
    current = d + timedelta(days=1)
    while is_weekend(current) or current in holidays:
        current += timedelta(days=1)
    return current

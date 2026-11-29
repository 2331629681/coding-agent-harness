"""CSV import/export for products and orders."""
import csv
import io
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal

from .dates import parse_datetime
from .errors import ValidationError
from .models import Order, OrderLine, Product
from .money import format_money, parse_money
from .textutils import parse_bool

PRODUCT_COLUMNS = ["sku", "name", "price", "category", "weight_kg", "taxable", "cost"]
ORDER_COLUMNS = [
    "order_id", "customer_id", "created_at", "status", "region",
    "sku", "name", "quantity", "unit_price", "category", "discount", "tax",
]


@dataclass
class RowError:
    line: int
    message: str
    raw: str = ""


@dataclass
class ImportResult:
    items: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    @property
    def ok(self):
        return not self.errors


def _open_text(source):
    """Return text for a path, file object or raw string."""
    if hasattr(source, "read"):
        data = source.read()
    elif isinstance(source, str) and "\n" in source:
        data = source
    else:
        with open(source, encoding="utf-8-sig", newline="") as fh:
            data = fh.read()
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    if data.startswith(chr(0xFEFF)):
        data = data[1:]
    return data


def _normalize_header(name):
    return name.strip().lower().replace(" ", "_")


def _read_rows(source):
    """Yield (line_number, dict) for each non-blank data row."""
    text = _open_text(source)
    reader = csv.reader(io.StringIO(text))
    header = None
    for row in reader:
        lineno = reader.line_num
        if not any(cell.strip() for cell in row):
            continue
        if header is None:
            header = [_normalize_header(c) for c in row]
            continue
        padded = row + [""] * (len(header) - len(row))
        yield lineno, OrderedDict(zip(header, (c.strip() for c in padded))), len(row) > len(header)


def _require(row, column):
    value = row.get(column, "")
    if value == "":
        raise ValidationError(f"missing {column}")
    return value


def _parse_int(text, column, minimum=None):
    try:
        value = int(text)
    except ValueError:
        raise ValidationError(f"{column} is not an integer: {text!r}")
    if minimum is not None and value < minimum:
        raise ValidationError(f"{column} must be >= {minimum}: {value}")
    return value


def import_products(source):
    """Parse a products CSV; bad rows are collected as RowError entries."""
    result = ImportResult()
    seen = set()
    for lineno, row, too_long in _read_rows(source):
        try:
            if too_long:
                raise ValidationError("too many columns")
            sku = _require(row, "sku").upper()
            if sku in seen:
                raise ValidationError(f"duplicate sku {sku}")
            price = parse_money(_require(row, "price"))
            if price < 0:
                raise ValidationError("negative price")
            weight_text = row.get("weight_kg", "")
            weight = float(weight_text) if weight_text else 0.0
            cost_text = row.get("cost", "")
            cost = parse_money(cost_text) if cost_text else None
            product = Product(
                sku=sku,
                name=_require(row, "name"),
                price=price,
                category=row.get("category") or "general",
                weight_kg=weight,
                taxable=parse_bool(row.get("taxable"), True),
                cost=cost,
            )
        except (ValidationError, ValueError) as exc:
            result.errors.append(RowError(lineno, str(exc), ",".join(row.values())))
            continue
        seen.add(sku)
        result.items.append(product)
    return result


def rows_to_csv(header, rows):
    """Render a header and rows as CSV text with LF line endings."""
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buf.getvalue()


def export_products(products):
    return rows_to_csv(
        PRODUCT_COLUMNS,
        [
            [
                p.sku,
                p.name,
                f"{p.price:.2f}",
                p.category,
                p.weight_kg,
                "true" if p.taxable else "false",
                "" if p.cost is None else f"{p.cost:.2f}",
            ]
            for p in products
        ],
    )


def import_orders(source):
    """Parse an orders CSV (one row per line item) into Order objects."""
    result = ImportResult()
    grouped = OrderedDict()
    for lineno, row, too_long in _read_rows(source):
        try:
            if too_long:
                raise ValidationError("too many columns")
            order_id = _require(row, "order_id")
            line = OrderLine(
                sku=_require(row, "sku").upper(),
                name=row.get("name") or _require(row, "sku"),
                quantity=_parse_int(_require(row, "quantity"), "quantity", 1),
                unit_price=parse_money(_require(row, "unit_price")),
                category=row.get("category") or "general",
                discount=parse_money(row.get("discount") or "0"),
                tax=parse_money(row.get("tax") or "0"),
            )
            created = parse_datetime(_require(row, "created_at"))
        except ValidationError as exc:
            result.errors.append(RowError(lineno, str(exc), ",".join(row.values())))
            continue
        entry = grouped.get(order_id)
        if entry is None:
            grouped[order_id] = Order(
                id=order_id,
                customer_id=_require(row, "customer_id"),
                lines=[line],
                status=row.get("status") or "pending",
                created_at=created,
                region=row.get("region") or "CA",
            )
        else:
            entry.lines.append(line)
    result.items = list(grouped.values())
    return result


def export_orders(orders):
    rows = []
    for o in orders:
        for line in o.lines:
            rows.append(
                [
                    o.id,
                    o.customer_id,
                    o.created_at.isoformat(),
                    o.status,
                    o.region,
                    line.sku,
                    line.name,
                    line.quantity,
                    f"{line.unit_price:.2f}",
                    line.category,
                    f"{line.discount:.2f}",
                    f"{line.tax:.2f}",
                ]
            )
    return rows_to_csv(ORDER_COLUMNS, rows)


def summarize_errors(result, limit=10):
    """Short multi-line description of import problems."""
    if result.ok:
        return "no errors"
    lines = [f"{len(result.errors)} bad row(s):"]
    for err in result.errors[:limit]:
        lines.append(f"  line {err.line}: {err.message}")
    if len(result.errors) > limit:
        lines.append(f"  ... and {len(result.errors) - limit} more")
    return "\n".join(lines)

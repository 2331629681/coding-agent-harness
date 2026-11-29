"""Deterministic generators for large log/CSV artifacts."""
import random
from datetime import datetime, timedelta

SKUS = [
    ("WID-1", "Widget", "10.00", "tools", "0.5", "4.00"),
    ("GAD-2", "Gadget", "24.99", "tools", "1.2", "12.00"),
    ("BOK-3", "Book", "15.50", "books", "0.4", "6.00"),
    ("TSH-4", "T-Shirt", "19.99", "clothing", "0.3", "7.50"),
    ("APL-5", "Apple Box", "8.25", "groceries", "2.0", "3.00"),
    ("MUG-6", "Mug", "7.50", "kitchen", "0.35", "2.10"),
    ("LMP-7", "Desk Lamp", "34.00", "home", "1.8", "15.00"),
    ("PEN-8", "Pen Set", "5.99", "office", "0.1", "1.40"),
    ("NTB-9", "Notebook", "4.25", "office", "0.25", "1.10"),
    ("HDP-10", "Headphones", "59.90", "electronics", "0.6", "28.00"),
]

REGIONS = ["CA", "NY", "TX", "WA", "OR"]
COMPONENTS = ["http", "cart", "pricing", "orders", "inventory", "shipping", "session", "cache", "worker"]
PATHS = ["/cart", "/cart/add", "/checkout", "/products", "/products/{sku}", "/orders/{oid}", "/api/quote", "/health"]


def _ts(start, i, rng):
    return start + timedelta(seconds=i * 7 + rng.randint(0, 6), milliseconds=rng.randint(0, 999))


def noise_line(rng, ts, i):
    """One realistic INFO/DEBUG line; never contains problem markers."""
    comp = rng.choice(COMPONENTS)
    sku = rng.choice(SKUS)[0]
    cust = f"C{rng.randint(1, 900):04d}"
    oid = f"O-{rng.randint(1, 99999):05d}"
    kind = rng.random()
    if comp == "http":
        path = rng.choice(PATHS).format(sku=sku, oid=oid)
        code = rng.choice([200, 200, 200, 200, 201, 204, 301, 304])
        msg = f"GET {path} status={code} dur_ms={rng.randint(2, 480)} req={rng.getrandbits(32):08x}"
        level = "INFO"
    elif comp == "cart":
        msg = f"cart {cust} add sku={sku} qty={rng.randint(1, 5)} items={rng.randint(1, 9)}"
        level = "DEBUG" if kind < 0.5 else "INFO"
    elif comp == "pricing":
        sub = f"{rng.randint(5, 400)}.{rng.randint(0, 99):02d}"
        msg = f"priced cart {cust} subtotal={sub} discounts={rng.randint(0, 3)} total={sub}"
        level = "DEBUG"
    elif comp == "orders":
        msg = f"order {oid} created customer={cust} lines={rng.randint(1, 6)} region={rng.choice(REGIONS)}"
        level = "INFO"
    elif comp == "inventory":
        msg = f"stock check sku={sku} on_hand={rng.randint(5, 400)} reserved={rng.randint(0, 6)}"
        level = "DEBUG"
    elif comp == "shipping":
        msg = f"quote zone={rng.choice(['west', 'east', 'central'])} kg={rng.randint(1, 9)} method=standard"
        level = "DEBUG"
    elif comp == "session":
        msg = f"session {rng.getrandbits(40):010x} refreshed ttl=1800"
        level = "DEBUG"
    elif comp == "cache":
        msg = f"cache {'hit' if kind < 0.7 else 'miss'} key=product:{sku} size={rng.randint(200, 4000)}"
        level = "DEBUG"
    else:
        msg = f"worker-{rng.randint(1, 4)} heartbeat queue_depth={rng.randint(0, 25)}"
        level = "INFO"
    return f"{ts.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} {level:<5} {comp}: {msg}"


def make_log(n_lines, seed, special, start="2024-03-05 00:00:00", spurious_warn=0.01):
    """Build a log with `special` {line_index: text} inserted among noise.

    Occasional benign WARN lines are included so WARN alone is not a giveaway.
    """
    rng = random.Random(seed)
    t0 = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
    lines = []
    for i in range(n_lines):
        ts = _ts(t0, i, rng)
        if i in special:
            text = special[i]
            for sub in text.split("\n"):
                lines.append(f"{ts.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} {sub}")
            continue
        if rng.random() < spurious_warn:
            lines.append(
                f"{ts.strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]} WARN  http: slow request dur_ms={rng.randint(900, 2400)} "
                f"path={rng.choice(PATHS).format(sku='WID-1', oid='O-00001')}"
            )
            continue
        lines.append(noise_line(rng, ts, i))
    return "\n".join(lines) + "\n"


def product_rows(n, seed):
    """Plain, valid product rows (sku, name, price, category, weight, taxable, cost)."""
    rng = random.Random(seed)
    adjectives = ["Classic", "Deluxe", "Compact", "Travel", "Studio", "Eco", "Pro", "Mini", "Outdoor", "Vintage"]
    nouns = ["Widget", "Gadget", "Lamp", "Mug", "Bottle", "Cable", "Stand", "Case", "Tray", "Clock", "Bag", "Pad"]
    cats = ["tools", "home", "kitchen", "office", "electronics", "books", "clothing", "groceries"]
    rows = []
    for i in range(n):
        price = rng.randint(199, 99999) / 100
        cost = round(price * rng.uniform(0.3, 0.7), 2)
        rows.append(
            [
                f"SKU-{i + 1:05d}",
                f"{rng.choice(adjectives)} {rng.choice(nouns)} {rng.randint(1, 99)}",
                f"{price:.2f}",
                rng.choice(cats),
                f"{rng.uniform(0.05, 12):.2f}",
                rng.choice(["true", "true", "true", "false"]),
                f"{cost:.2f}",
            ]
        )
    return rows


def order_line_rows(n_orders, seed, start="2024-01-01"):
    """Rows for orders csv: one row per line. Returns list of dict rows."""
    rng = random.Random(seed)
    t0 = datetime.strptime(start, "%Y-%m-%d")
    rows = []
    for i in range(n_orders):
        oid = f"ORD-{i + 1:06d}"
        cust = f"C{rng.randint(1, 600):04d}"
        when = t0 + timedelta(minutes=rng.randint(0, 60 * 24 * 90))
        region = rng.choice(REGIONS)
        status = rng.choice(["paid", "paid", "shipped", "delivered", "delivered", "pending", "cancelled"])
        for _ in range(rng.randint(1, 3)):
            sku, name, price, cat, _w, _c = rng.choice(SKUS)
            rows.append(
                dict(
                    order_id=oid, customer_id=cust, created_at=when.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    status=status, region=region, sku=sku, name=name, quantity=str(rng.randint(1, 4)),
                    unit_price=price, category=cat, discount="0.00", tax="0.00",
                )
            )
    return rows


ORDER_HEADER = [
    "order_id", "customer_id", "created_at", "status", "region",
    "sku", "name", "quantity", "unit_price", "category", "discount", "tax",
]


def rows_to_csv_text(header, rows, trailing_comma_every=0, line_ending="\n"):
    out = [",".join(header)]
    for i, r in enumerate(rows):
        cells = [_q(c) for c in r]
        line = ",".join(cells)
        if trailing_comma_every and i % trailing_comma_every == 0:
            line += ","
        out.append(line)
    return line_ending.join(out) + line_ending


def _q(cell):
    cell = str(cell)
    if "," in cell or '"' in cell:
        return '"' + cell.replace('"', '""') + '"'
    return cell

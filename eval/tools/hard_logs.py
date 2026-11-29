"""Deterministic synthetic log generator shared by the hard tasks.

Everything is driven by a seeded random.Random so the output is byte-stable.
A task supplies a `checkout_hook(rng, ctx)` that decides what a checkout request
writes (order-created line, anomaly lines, extra rows for side files).
"""
import random
from datetime import datetime, timedelta

REGIONS = ["CA"] * 30 + ["NY"] * 20 + ["TX"] * 15 + ["WA"] * 12 + ["OR"] * 8 + ["EU"] * 15
SKUS = ["WID-1", "GAD-2", "BOK-3", "TSH-4", "APL-5", "PEN-8", "LMP-7", "NTB-9", "HDP-10"]
TIERS = ["standard"] * 60 + ["silver"] * 20 + ["gold"] * 15 + ["platinum"] * 5
MODULES_DEBUG = [
    "cache: cache hit key=product:{sku} size={n}",
    "cache: cache miss key=product:{sku}",
    "pricing: priced cart {cid} subtotal={m} discounts={d} total={m}",
    "inventory: stock check sku={sku} on_hand={n} reserved={d}",
    "shipping: quote zone={zone} kg={d} method=standard",
    "db: query products took {n}ms rows={d}",
]
# frequent, harmless noise that looks alarming
HERRINGS = [
    ("WARN ", "db: slow query took {n}ms table=orders (threshold 800ms)"),
    ("WARN ", "http: upstream timeout contacting payments-gw, retry {d}/3 ok"),
    ("WARN ", "cache: eviction storm evicted={n} keys in 2ms"),
    ("WARN ", "inventory: low stock sku={sku} available={d}"),
    ("ERROR", "payments: card declined code=51 customer={cid}"),
    ("ERROR", "worker: job export-nightly retry {d} after lock wait"),
    ("WARN ", "auth: session for {cid} refreshed after clock skew {d}s"),
    ("WARN ", "mail: smtp relay greylisted, queued msg={n}"),
]
PATHS_BROWSE = ["/products", "/products/{sku}", "/search?q={sku}", "/categories", "/cart"]


def fmt_ts(t):
    return t.strftime("%Y-%m-%d %H:%M:%S.") + f"{t.microsecond // 1000:03d}"


class Ctx:
    """Everything a checkout hook needs; also collects side-file rows."""

    def __init__(self, rng, t, rid, cid, order_no):
        self.rng = rng
        self.t = t
        self.rid = rid
        self.cid = cid
        self.order_no = order_no
        self.app = []      # (offset_ms, level, text)
        self.status = 201
        self.access_extra = ""
        self.rows = []     # rows for side files, hook-defined

    @property
    def order_id(self):
        return f"O-{self.order_no:05d}"

    def log(self, level, text, offset_ms=0):
        self.app.append((offset_ms, level, text))


def generate(seed, start, n_requests, checkout_hook, gap_ms=(400, 6000),
             checkout_share=0.35, order_start=10000, herring_rate=0.06):
    """Return (app_lines, access_lines, hook_rows)."""
    rng = random.Random(seed)
    t = start
    app, access, rows = [], [], []
    order_no = order_start
    for i in range(n_requests):
        t += timedelta(milliseconds=rng.randint(*gap_ms))
        rid = f"req-{rng.getrandbits(32):08x}"
        cid = f"C{rng.randint(1, 900):04d}"
        sku = rng.choice(SKUS)
        roll = rng.random()
        dur = rng.randint(4, 380)
        ip = f"10.{rng.randint(0, 9)}.{rng.randint(0, 255)}.{rng.randint(1, 254)}"
        if roll < checkout_share:
            order_no += rng.randint(1, 3)
            ctx = Ctx(rng, t, rid, cid, order_no)
            ctx.log("INFO ", "cart: checkout started cart=%s items=%d" % (cid, rng.randint(1, 8)))
            checkout_hook(ctx)
            for off, lvl, text in ctx.app:
                app.append((t + timedelta(milliseconds=off), lvl, text, rid))
            access.append((t, f"{fmt_ts(t)} {rid} POST /checkout {ctx.status} {dur + 120}ms "
                              f"cust={cid} ip={ip}{ctx.access_extra}"))
            rows.extend(ctx.rows)
        else:
            if roll < checkout_share + 0.3:
                path = rng.choice(PATHS_BROWSE).format(sku=sku)
                method = "GET"
            else:
                path = "/cart/items"
                method = "POST"
                n = rng.randint(1, 5)
                app.append((t, "INFO ", f"cart: cart {cid} add sku={sku} qty={n} items={rng.randint(1, 9)}", rid))
            for _ in range(rng.randint(1, 3)):
                tmpl = rng.choice(MODULES_DEBUG)
                text = tmpl.format(sku=sku, n=rng.randint(1, 4000), cid=cid,
                                   m=f"{rng.uniform(5, 400):.2f}", d=rng.randint(0, 9),
                                   zone=rng.choice(["west", "central", "east"]))
                app.append((t + timedelta(milliseconds=rng.randint(1, 60)), "DEBUG", text, rid))
            status = 200 if rng.random() > 0.015 else rng.choice([404, 429, 500])
            access.append((t, f"{fmt_ts(t)} {rid} {method} {path} {status} {dur}ms cust={cid} ip={ip}"))
        if rng.random() < herring_rate:
            lvl, tmpl = rng.choice(HERRINGS)
            app.append((t + timedelta(milliseconds=rng.randint(1, 90)), lvl,
                        tmpl.format(sku=sku, n=rng.randint(1, 4000), cid=cid, d=rng.randint(1, 3)), rid))
        if i % 40 == 0:
            app.append((t + timedelta(milliseconds=5), "INFO ",
                        f"worker: worker-{rng.randint(1, 4)} heartbeat queue_depth={rng.randint(0, 40)}", "-"))
    app.sort(key=lambda x: x[0])
    access.sort(key=lambda x: x[0])
    app_lines = [f"{fmt_ts(ts)} {lvl} [{rid}] {text}" for ts, lvl, text, rid in app]
    return app_lines, [l for _, l in access], rows


def pick_checkout(rng):
    """Common random attributes of a checkout."""
    region = rng.choice(REGIONS)
    tier = rng.choice(TIERS)
    method = "express" if rng.random() < 0.18 else "standard"
    weight = round(rng.uniform(0.3, 9.0), 2)
    gross = round(rng.uniform(12, 260), 2)
    return dict(region=region, tier=tier, method=method, weight=weight, gross=gross)


def text_of(lines):
    return "\n".join(lines) + "\n"


DAY0 = datetime(2024, 3, 1, 0, 0, 0)

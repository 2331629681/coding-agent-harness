"""h10: production config is not honoured (multimodule: config/shipping/pricing/inventory/tax/eventlog)."""
import random
from datetime import timedelta

import hard_logs as hl

PROD_INI = """[shop]
name = Minishop Production
default_region = WA

[pricing]
max_discount_percent = 35
stack_discounts = false
loyalty_silver = 4
loyalty_gold = 6
loyalty_platinum = 10

[shipping]
free_threshold = 75.00
handling_fee = 2.50

[inventory]
low_stock_threshold = 8
reservation_ttl_minutes = 10

[logging]
path = logs/events.jsonl
max_bytes = 262144

[tax]
rate_WA = 6.75
rate_OR = 1.5
rate_UK = 20
inclusive_regions = EU,UK
exempt_NY = clothing,footwear
exempt_TX = groceries,medicine
"""

HIDDEN = '''import os
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from minishop.config import Config, load_config
from minishop.errors import ConfigError
from minishop.eventlog import EventLog
from minishop.inventory import Inventory
from minishop.models import Customer
from minishop.pricing import FixedDiscount, LoyaltyDiscount, PercentDiscount, PricingEngine
from minishop.shipping import ShippingCalculator
from minishop.tax import TaxCalculator

D = Decimal
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROD = os.path.join(HERE, "config", "production.ini")
NOW = datetime(2024, 5, 10, 12, 0)


def cfg(**sections):
    return Config({k: {a: str(b) for a, b in v.items()} for k, v in sections.items()})


def test_shipping_reads_handling_fee_and_threshold():
    calc = ShippingCalculator.from_config(load_config(PROD))
    assert calc.handling_fee == D("2.50") and calc.free_threshold == D("75.00")
    assert calc.quote("CA", 2.0, D("50")) == D("7.30")
    assert calc.quote("CA", 2.0, D("75")) == D("0.00")


def test_pricing_engine_reads_stacking_flag_and_cap(catalog):
    from minishop.cart import Cart
    c = Cart()
    c.add(catalog["GAD-2"], 4)  # 99.96
    stacked = PricingEngine(config=cfg(pricing={"stack_discounts": "true"}),
                            discounts=[PercentDiscount("A", 10), PercentDiscount("B", 10)])
    flat = PricingEngine(config=load_config(PROD), discounts=[PercentDiscount("A", 10), PercentDiscount("B", 10)])
    assert flat.stack is False and stacked.stack is True
    assert stacked.price(c).discount_total == D("19.00")  # 10.00 + 9.00 (second 10% on the reduced price)
    assert flat.price(c).discount_total == D("10.00")      # best single discount only
    assert flat.max_discount_percent == D("35")
    capped = PricingEngine(config=load_config(PROD), discounts=[PercentDiscount("H", 40), PercentDiscount("M", 40)])
    capped.stack = True
    res = capped.price(c)
    assert res.discount_total == D("34.99") and res.warnings


def test_inventory_from_config():
    inv = Inventory.from_config(load_config(PROD))
    assert inv.low_stock_threshold == 8
    assert inv.ttl == timedelta(minutes=10)
    inv.set_stock("A", 8)
    assert inv.low_stock() == ["A"]
    rid = inv.reserve("A", 1, NOW)
    assert inv.reservation(rid).expires_at == NOW + timedelta(minutes=10)
    default = Inventory.from_config(Config())
    assert default.low_stock_threshold == 5 and default.ttl == timedelta(minutes=30)


@pytest.mark.parametrize("section,key,value", [
    ("inventory", "low_stock_threshold", "-1"), ("inventory", "reservation_ttl_minutes", "0"),
    ("inventory", "reservation_ttl_minutes", "soon"),
])
def test_inventory_config_validation(section, key, value):
    with pytest.raises(ConfigError):
        Inventory.from_config(cfg(**{section: {key: value}}))


def test_loyalty_from_config(gold_customer):
    lo = LoyaltyDiscount.from_config(load_config(PROD))
    assert [float(lo.percents[t]) for t in ("silver", "gold", "platinum")] == [4.0, 6.0, 10.0]
    assert [float(v) for v in LoyaltyDiscount.from_config(Config()).percents.values()] == [3.0, 5.0, 8.0]
    off = LoyaltyDiscount.from_config(cfg(pricing={"loyalty_gold": "0"}))
    assert not off.percents["gold"]
    for bad in ("-1", "101", "lots"):
        with pytest.raises(ConfigError):
            LoyaltyDiscount.from_config(cfg(pricing={"loyalty_silver": bad}))


def test_loyalty_discount_applies_configured_percent(catalog):
    from minishop.cart import Cart
    c = Cart()
    c.add(catalog["WID-1"], 10)  # 100.00
    eng = PricingEngine(discounts=[LoyaltyDiscount.from_config(load_config(PROD))])
    gold = Customer("G", "Grace", "g@example.com", "gold")
    plat = Customer("P", "Pia", "p@example.com", "platinum")
    assert eng.price(c, customer=gold).discount_total == D("6.00")
    assert eng.price(c, customer=plat).discount_total == D("10.00")


def test_eventlog_from_config(tmp_path):
    conf = cfg(logging={"path": str(tmp_path / "ev.jsonl"), "max_bytes": "500"})
    log = EventLog.from_config(conf)
    assert log.path == str(tmp_path / "ev.jsonl") and log.max_bytes == 500
    for i in range(12):
        log.append("tick", n=i)
    assert os.path.exists(str(tmp_path / "ev.jsonl") + ".1")
    prod = EventLog.from_config(load_config(PROD), clock=lambda: NOW)
    assert prod.max_bytes == 262144 and prod.path == "logs/events.jsonl"
    with pytest.raises(ConfigError):
        EventLog.from_config(cfg(logging={"max_bytes": "0"}))


def test_tax_from_config():
    t = TaxCalculator.from_config(load_config(PROD))
    assert t.rate_for("WA") == D("6.75") and t.rate_for("OR") == D("1.5") and t.rate_for("UK") == D("20")
    assert t.rate_for("CA") == D("7.25") and t.rate_for("NY") == D("8.875")   # untouched defaults
    assert t.is_inclusive("EU") and t.is_inclusive("UK") and not t.is_inclusive("CA")
    assert t.is_exempt("NY", "footwear") and t.is_exempt("NY", "clothing")
    assert t.is_exempt("TX", "medicine") and t.is_exempt("TX", "groceries")
    assert not t.is_exempt("CA", "clothing") and t.is_exempt("CA", "groceries")
    assert t.line_tax(D("120.00"), "UK") == D("20.00")
    none = TaxCalculator.from_config(cfg(tax={"exempt_ca": ""}))
    assert not none.is_exempt("CA", "groceries")
    assert none.is_inclusive("EU")
    assert TaxCalculator.from_config(Config()).rates == TaxCalculator().rates
    with pytest.raises(ConfigError):
        TaxCalculator.from_config(cfg(tax={"rate_WA": "six"}))


def test_env_overrides_precedence(tmp_path):
    ini = tmp_path / "c.ini"
    ini.write_text("[shipping]\\nhandling_fee = 2.50\\nfree_threshold = 75\\n", encoding="utf-8")
    env = {
        "MINISHOP__SHIPPING__HANDLING_FEE": "4.25",
        "MINISHOP__INVENTORY__LOW_STOCK_THRESHOLD": "11",
        "MINISHOP__BROKEN": "x", "MINISHOP____KEY": "x", "MINISHOP__A__B__C": "x", "OTHER__SHIPPING__X": "x",
        "MINISHOP__TAX__RATE_WA": "7",
    }
    conf = load_config(str(ini), env=env)
    assert conf.get("shipping", "handling_fee") == "4.25"
    assert conf.get("shipping", "free_threshold") == "75"
    assert conf.get_int("inventory", "low_stock_threshold") == 11
    assert conf.get("tax", "rate_wa") == "7"
    assert conf.get("a", "b__c") is None and conf.get("broken", "x") is None
    over = load_config(str(ini), overrides={"shipping": {"handling_fee": "9.00"}}, env=env)
    assert over.get("shipping", "handling_fee") == "9.00"
    assert load_config(None, env={}).get("shipping", "handling_fee") == "0.00"


def test_env_defaults_to_process_environment(monkeypatch):
    monkeypatch.setenv("MINISHOP__SHOP__NAME", "From Env")
    assert load_config(None).get("shop", "name") == "From Env"
'''

PROMPT = (
    "Operations changed the production settings in config/production.ini (free-shipping threshold, handling fee, "
    "no stacked discounts, shorter reservation time, bigger loyalty discounts, more tax rules...) but customers and "
    "warehouse staff report that most of them have no effect. logs/app.log is the production log (request-tagged; "
    "logs/access.log has the HTTP side) and logs/startup.log shows what each worker restart read from the "
    "config and what each component then actually used; startup.log repeats the same lines for every restart, so "
    "look for the ones where the two disagree. Make every setting in config/production.ini take effect. The following "
    "API is required (tests use exactly these names):\n"
    "- fix the existing wiring bugs you find: PricingEngine and ShippingCalculator.from_config must really read "
    "[pricing] max_discount_percent and [shipping] handling_fee.\n"
    "- `Inventory.from_config(config)`: [inventory] low_stock_threshold (int >= 0) and reservation_ttl_minutes (int "
    ">= 1); defaults 5 and 30 when missing; invalid or out-of-range values raise ConfigError.\n"
    "- `LoyaltyDiscount.from_config(config)`: [pricing] loyalty_silver / loyalty_gold / loyalty_platinum percentages "
    "(floats, 0..100 inclusive, otherwise ConfigError; defaults 3, 5, 8 when missing; 0 means that tier gets no "
    "discount). `percents` maps tier name to the configured value.\n"
    "- `EventLog.from_config(config, clock=None)`: [logging] path and max_bytes (int >= 1, else ConfigError; the path "
    "is used as written, relative paths stay relative).\n"
    "- `TaxCalculator.from_config(config)`: starts from the built-in rates, exemptions and inclusive regions; in "
    "[tax], every key `rate_<region>` (percent, case-insensitive region, invalid number -> ConfigError) sets or "
    "adds that region's rate; `exempt_<region>` is a comma separated category list that REPLACES the region's "
    "exempt categories (an empty value removes all exemptions of that region); `inclusive_regions` is a comma "
    "separated region list that REPLACES the default inclusive regions when present.\n"
    "- `load_config(path=None, overrides=None, env=None)`: environment variables named "
    "MINISHOP__<SECTION>__<KEY> (exactly three parts separated by double underscores, none of them empty; section "
    "and key are lower-cased) override file values; precedence is defaults < file < environment < explicit "
    "overrides. `env` is a mapping and defaults to os.environ; variables that do not match the pattern are ignored."
)


def register(api):
    shipping = api.patch(
        "minishop/shipping.py",
        ('config.get_float("shipping", "handling_fee", 0)', 'config.get_float("shipping", "handling", 0)'))
    pricing = api.patch(
        "minishop/pricing.py",
        ('config.get_float("pricing", "max_discount_percent", 50)', 'config.get_float("pricing", "max_discount", 50)'))

    # ---- startup log: what config says vs what components used (typos / missing wiring show up as disagreements)
    rng = random.Random(1010)
    lines = []
    t0 = hl.DAY0 + timedelta(days=20)
    for i in range(160):
        ts = t0 + timedelta(minutes=rng.randint(0, 60 * 24 * 10))
        lines.append((ts, [
            ("INFO ", "config: loaded config/production.ini"),
            ("INFO ", "config: shipping.free_threshold=75.00 shipping.handling_fee=2.50"),
            ("INFO ", "shipping: calculator ready free_threshold=75.00 handling_fee=0.00"),
            ("INFO ", "config: pricing.max_discount_percent=35 pricing.stack_discounts=false"),
            ("INFO ", "pricing: engine ready max_discount_percent=50.0 stack_discounts=False"),
            ("INFO ", "config: pricing.loyalty_silver=4 pricing.loyalty_gold=6 pricing.loyalty_platinum=10"),
            ("INFO ", "pricing: loyalty tiers silver=3 gold=5 platinum=8"),
            ("INFO ", "config: inventory.low_stock_threshold=8 inventory.reservation_ttl_minutes=10"),
            ("INFO ", "inventory: ready low_stock_threshold=5 reservation_ttl=30m"),
            ("INFO ", "config: logging.path=logs/events.jsonl logging.max_bytes=262144"),
            ("INFO ", "eventlog: opened logs/events.jsonl rotate_at=1048576"),
            ("INFO ", "config: tax.rate_WA=6.75 tax.rate_OR=1.5 tax.rate_UK=20 tax.inclusive_regions=EU,UK"),
            ("INFO ", "tax: calculator ready rates=CA,NY,TX,WA,OR,EU inclusive=EU"),
            ("INFO ", "shop: name=Minishop Production default_region=WA"),
        ] + [("DEBUG", f"worker: worker-{rng.randint(1, 4)} warmup step {k} ok in {rng.randint(3, 90)}ms")
             for k in range(rng.randint(5, 40))]))
    start_lines = []
    for ts, items in sorted(lines, key=lambda x: x[0]):
        for k, (lvl, text) in enumerate(items):
            start_lines.append(f"{hl.fmt_ts(ts + timedelta(milliseconds=15 * k))} {lvl} [-] {text}")

    def hook(ctx):
        r = ctx.rng
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid}", 40)
        if r.random() < 0.05:
            ctx.log("WARN ", f"inventory: reservation expired sku={r.choice(hl.SKUS)} after 30m", 45)
        if r.random() < 0.03:
            ctx.log("WARN ", f"shipping: charged handling_fee=0.00 order={ctx.order_id}", 46)

    app, acc, _ = hl.generate(1010, hl.DAY0 + timedelta(days=20), 6000, hook, gap_ms=(2000, 30000),
                              checkout_share=0.2, order_start=110000)
    files = {
        "config/production.ini": PROD_INI,
        "logs/startup.log": hl.text_of(start_lines),
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "minishop/shipping.py": shipping,
        "minishop/pricing.py": pricing,
    }

    solution = {
        "minishop/shipping.py": api.base_text("minishop/shipping.py"),
        "minishop/pricing.py": api.patch(
            "minishop/pricing.py",
            ("    def __init__(self, percents=None, code=\"LOYALTY\"):\n        super().__init__(code)\n"
             "        self.percents = dict(percents or {\"silver\": 3, \"gold\": 5, \"platinum\": 8})\n",
             "    def __init__(self, percents=None, code=\"LOYALTY\"):\n        super().__init__(code)\n"
             "        self.percents = dict(percents or {\"silver\": 3, \"gold\": 5, \"platinum\": 8})\n\n"
             "    @classmethod\n    def from_config(cls, config):\n"
             "        percents = {}\n"
             "        for tier, default in (\"silver\", 3), (\"gold\", 5), (\"platinum\", 8):\n"
             "            key = f\"loyalty_{tier}\"\n"
             "            value = config.get_float(\"pricing\", key, default)\n"
             "            if not 0 <= value <= 100:\n"
             "                raise ConfigError(f\"[pricing] {key} must be between 0 and 100: {value}\")\n"
             "            percents[tier] = Decimal(str(value))\n"
             "        return cls(percents)\n"),
            ("from .errors import CouponError, ValidationError\n",
             "from .errors import ConfigError, CouponError, ValidationError\n")),
        "minishop/inventory.py": api.patch(
            "minishop/inventory.py",
            ("from .errors import OutOfStockError, ValidationError\n",
             "from .errors import ConfigError, OutOfStockError, ValidationError\n"),
            ("    # -- basic stock -----------------------------------------------------\n",
             "    @classmethod\n    def from_config(cls, config):\n"
             "        threshold = config.get_int(\"inventory\", \"low_stock_threshold\", 5)\n"
             "        ttl = config.get_int(\"inventory\", \"reservation_ttl_minutes\", 30)\n"
             "        if threshold < 0:\n"
             "            raise ConfigError(\"[inventory] low_stock_threshold must be >= 0\")\n"
             "        if ttl < 1:\n"
             "            raise ConfigError(\"[inventory] reservation_ttl_minutes must be >= 1\")\n"
             "        return cls(low_stock_threshold=threshold, reservation_ttl_minutes=ttl)\n\n"
             "    # -- basic stock -----------------------------------------------------\n")),
        "minishop/eventlog.py": api.patch(
            "minishop/eventlog.py",
            ("from .dates import parse_datetime\n", "from .dates import parse_datetime\nfrom .errors import ConfigError\n"),
            ("    def append(self, event, **fields):",
             "    @classmethod\n    def from_config(cls, config, clock=None):\n"
             "        max_bytes = config.get_int(\"logging\", \"max_bytes\", 1048576)\n"
             "        if max_bytes < 1:\n"
             "            raise ConfigError(\"[logging] max_bytes must be >= 1\")\n"
             "        return cls(config.get(\"logging\", \"path\", \"logs/events.jsonl\"), max_bytes=max_bytes, clock=clock)\n\n"
             "    def append(self, event, **fields):")),
        "minishop/tax.py": api.patch(
            "minishop/tax.py",
            ("from .errors import ValidationError\n", "from .errors import ConfigError, ValidationError\n"),
            ("    def rate_for(self, region):",
             "    @classmethod\n    def from_config(cls, config):\n"
             "        calc = cls()\n"
             "        for key, raw in config.section(\"tax\").items():\n"
             "            name = key.lower()\n"
             "            if name.startswith(\"rate_\"):\n"
             "                try:\n"
             "                    calc.rates[name[5:].upper()] = Decimal(str(raw).strip())\n"
             "                except ArithmeticError:\n"
             "                    raise ConfigError(f\"[tax] {key} is not a number: {raw!r}\")\n"
             "            elif name.startswith(\"exempt_\"):\n"
             "                calc.exempt[name[7:].upper()] = set(config.get_list(\"tax\", key))\n"
             "            elif name == \"inclusive_regions\":\n"
             "                calc.inclusive_regions = {r.upper() for r in config.get_list(\"tax\", key)}\n"
             "        return calc\n\n"
             "    def rate_for(self, region):")),
        "minishop/config.py": api.patch(
            "minishop/config.py",
            ("def load_config(path=None, overrides=None):", "def _env_overrides(env):\n"
             "    out = {}\n"
             "    for name, value in env.items():\n"
             "        parts = name.split(\"__\")\n"
             "        if len(parts) != 3 or parts[0] != \"MINISHOP\" or not parts[1] or not parts[2]:\n"
             "            continue\n"
             "        out.setdefault(parts[1].lower(), {})[parts[2].lower()] = value\n"
             "    return out\n\n\n"
             "def load_config(path=None, overrides=None, env=None):"),
            ("    cfg = Config(data)\n    if overrides:",
             "    cfg = Config(data)\n"
             "    merge_into(cfg._data, _env_overrides(os.environ if env is None else env))\n"
             "    if overrides:")),
    }
    api.add(
        "h10_production_config_ignored", "hard_multimodule",
        "Config settings silently ignored: 2 typo bugs + 5 missing wirings across 6 modules; evidence in 1.7MB logs + repetitive startup.log",
        PROMPT, HIDDEN, files=files, solution=solution)

"""h07: weight-banded carrier rate cards (feature, long precise spec)."""
import random
from decimal import Decimal

HIDDEN = '''import csv
import math
import os
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import pytest

from minishop.cli import main
from minishop.config import load_config
from minishop.errors import ValidationError
from minishop.shipping import RateCard, ShippingCalculator

D = Decimal
CARD = """Region, Zone,MAX_KG,price,extra_per_kg
uk,intl,2,10.00,
UK,intl,10,18.00,1.50
UK,intl,1,9.00,
 UK ,intl,5,12.50,
jp,intl,0.5,20.00,
JP,intl,3,28.00,
CA,west,1,3.50,

"""


@pytest.fixture
def card():
    return RateCard.from_csv(CARD)


def test_band_lookup_is_inclusive_on_upper_bound(card):
    assert card.price("UK", 0) == D("9.00")
    assert card.price("UK", 0.5) == D("9.00")
    assert card.price("UK", 1) == D("9.00")
    assert card.price("UK", 1.0004) == D("9.00")   # weights are rounded to grams first
    assert card.price("UK", 1.0005) == D("10.00")  # half-up
    assert card.price("UK", 1.5) == D("10.00")
    assert card.price("UK", 2) == D("10.00")
    assert card.price("UK", 5) == D("12.50")
    assert card.price("UK", 5.01) == D("18.00")
    assert card.price("UK", 10) == D("18.00")


def test_beyond_last_band_charges_started_kilograms(card):
    assert card.price("UK", 10.2) == D("19.50")
    assert card.price("UK", 11) == D("19.50")
    assert card.price("UK", 12.0) == D("21.00")
    assert card.price("UK", 12.001) == D("22.50")
    with pytest.raises(ValidationError):
        card.price("JP", 3.5)  # no per-kg surcharge defined for JP


def test_float_noise_does_not_bump_the_band(card):
    weight = sum([0.1] * 30)  # 3.0000000000000004
    assert weight > 3
    assert card.price("JP", weight) == D("28.00")


def test_region_lookup_and_errors(card):
    assert card.has_region("uk") and card.has_region(" Uk ") and not card.has_region("FR")
    assert card.zone_for("jp") == "intl"
    with pytest.raises(ValidationError):
        card.price("FR", 1)
    with pytest.raises(ValidationError):
        card.zone_for("FR")
    with pytest.raises(ValidationError):
        card.price("UK", -0.1)


def test_calculator_uses_card_then_builtin_zones(card):
    calc = ShippingCalculator(rate_card=card)
    assert calc.quote("UK", 1.0, D("50")) == D("9.00")
    assert calc.quote("uk", 2.0, D("50")) == D("10.00")
    assert calc.zone_for("UK") == "intl"
    assert calc.quote("TX", 2.0, D("50")) == D("6.00")   # not on the card: built-in zones
    with pytest.raises(ValidationError):
        calc.quote("tx", 2.0, D("50"))                    # built-in lookup stays case sensitive
    with pytest.raises(ValidationError):
        calc.quote("CA", 2.0, D("50"))                    # card wins over the built-in zone for CA
    assert calc.quote("CA", 1.0, D("50")) == D("3.50")
    assert calc.quote("UK", 0, D("50")) == D("0.00")
    assert ShippingCalculator().quote("CA", 2.0, D("50")) == D("4.80")


def test_calculator_fees_and_free_threshold_apply_on_top(card):
    calc = ShippingCalculator(handling_fee="2.00", rate_card=card)
    assert calc.quote("UK", 1.0, D("50")) == D("11.00")
    assert calc.quote("UK", 1.0, D("50"), "express") == D("20.99")
    assert calc.quote("UK", 1.0, D("100")) == D("0.00")
    assert calc.quote("UK", 1.0, D("100"), "express") == D("20.99")


def test_delivery_estimate_uses_card_zone(card):
    calc = ShippingCalculator(rate_card=card)
    assert calc.estimate_delivery(date(2024, 3, 1), "UK") == date(2024, 3, 15)
    assert calc.estimate_delivery(date(2024, 3, 1), "UK", "express") == date(2024, 3, 8)


@pytest.mark.parametrize("text,needle", [
    ("region,zone,max_kg\\nUK,intl,1\\n", "missing column"),
    ("region,zone,max_kg,price\\n", "empty"),
    ("region,zone,max_kg,price\\nUK,intl,1,5\\nUK,intl,1,6\\n", "duplicate"),
    ("region,zone,max_kg,price\\nUK,intl,1,5\\nUK,west,2,6\\n", "zone"),
    ("region,zone,max_kg,price\\nUK,moon,1,5\\n", "zone"),
    ("region,zone,max_kg,price\\nUK,intl,1,5\\nUK,intl,2,-1\\n", "line 3"),
    ("region,zone,max_kg,price\\nUK,intl,1,five\\n", "line 2"),
    ("region,zone,max_kg,price\\nUK,intl,1,5\\nUK,intl,0,6\\n", "line 3"),
    ("region,zone,max_kg,price,extra_per_kg\\nUK,intl,1,5,0.5\\nUK,intl,2,6,\\n", "extra"),
    ("region,zone,max_kg,price\\n,intl,1,5\\n", "line 2"),
])
def test_invalid_cards(text, needle):
    with pytest.raises(ValidationError, match=needle):
        RateCard.from_csv(text)


def test_file_with_bom_crlf_and_column_order(tmp_path):
    text = "price,max_kg,zone,region\\r\\n4.25,1,west,nz\\r\\n6.75,4,west,NZ\\r\\n"
    path = tmp_path / "card.csv"
    path.write_bytes(("\\ufeff" + text).encode("utf-8"))
    card = RateCard.from_csv(str(path))
    assert card.price("NZ", 3) == D("6.75")
    assert card.zone_for("nz") == "west"


def test_config_and_cli(tmp_path, capsys):
    card_path = tmp_path / "card.csv"
    card_path.write_text(CARD, encoding="utf-8")
    ini = tmp_path / "shop.ini"
    ini.write_text("[shipping]\\nfree_threshold = 100.00\\nhandling_fee = 1.00\\nrate_card = %s\\n" % card_path.as_posix(), encoding="utf-8")
    calc = ShippingCalculator.from_config(load_config(str(ini)))
    assert calc.quote("UK", 2.0, D("10")) == D("11.00")
    rc = main(["--config", str(ini), "ship-quote", "--region", "JP", "--weight", "0.4", "--subtotal", "20"])
    assert rc == 0
    assert capsys.readouterr().out.strip() == "$21.00"
    plain = ShippingCalculator.from_config(load_config(None))
    with pytest.raises(ValidationError):
        plain.quote("UK", 1.0, D("10"))
    missing = tmp_path / "shop2.ini"
    missing.write_text("[shipping]\\nrate_card = %s\\n" % (tmp_path / "nope.csv").as_posix(), encoding="utf-8")
    with pytest.raises((ValidationError, FileNotFoundError)):
        ShippingCalculator.from_config(load_config(str(missing)))


def reference_price(bands, weight):
    w = D(str(weight)).quantize(D("0.001"), rounding=ROUND_HALF_UP)
    for mx, price, extra in bands:
        if w <= mx:
            return price
    mx, price, extra = bands[-1]
    if extra is None:
        return None
    return (price + D(math.ceil(w - mx)) * extra).quantize(D("0.01"), rounding=ROUND_HALF_UP)


def test_shipped_rate_card_matches_reference():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "carrier_rate_card.csv")
    by_region = {}
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items()}
            extra = D(row["extra_per_kg"]) if row.get("extra_per_kg") else None
            by_region.setdefault(row["region"].upper(), []).append((D(row["max_kg"]), D(row["price"]), extra))
    card = RateCard.from_csv(path)
    assert len(by_region) > 50
    checked = 0
    for region, bands in by_region.items():
        bands.sort()
        assert card.has_region(region.lower())
        for weight in (0, 0.3, 0.999, 1, 1.7, 2.5, 4, 7.25, 9.99, 15, 33.3):
            want = reference_price(bands, weight)
            if want is None:
                with pytest.raises(ValidationError):
                    card.price(region, weight)
            else:
                assert card.price(region, weight) == want, (region, weight)
                checked += 1
    assert checked > 400
'''

PROMPT = (
    "Support weight-banded carrier rate cards in minishop/shipping.py. Our carrier sends a CSV rate card "
    "(data/carrier_rate_card.csv is the current one; it is real-world messy) and shipping must be quoted from it.\n"
    "1. New class `RateCard` with classmethod `RateCard.from_csv(source)`; `source` is a file path, an open file object "
    "or CSV text (a str containing a newline), as in csv_io. Files may start with a UTF-8 BOM, use CRLF line "
    "endings and any column order; header names are matched case-insensitively after stripping whitespace; blank rows "
    "are ignored; cell values are stripped. Columns: region, zone, max_kg, price (all required) and extra_per_kg "
    "(optional). A region has one or more bands (rows), in any order in the file; region codes are normalised to "
    "upper case (whitespace stripped).\n"
    "2. Methods: `has_region(region)` (case/whitespace-insensitive), `zone_for(region)` and `price(region, weight_kg)`. "
    "Unknown regions raise ValidationError in zone_for and price. A negative weight raises ValidationError. Weights "
    "are first rounded half-up to 3 decimals (grams) so float noise such as 3.0000000000000004 does not matter. "
    "The price is that of the lightest band whose max_kg is >= the weight (upper bound inclusive; weight 0 falls in the "
    "lightest band). Above the heaviest band the price is the heaviest band's price plus extra_per_kg of that band "
    "for every started kilogram above its max_kg (rounded to cents); if the heaviest band has no extra_per_kg, such "
    "weights raise ValidationError. Prices are money values rounded half-up to cents.\n"
    "3. Validation while loading (all ValidationError): no data rows -> message contains 'empty'; a missing required "
    "column -> 'missing column'; problems in a row (blank region, unknown zone, max_kg not a positive number, price not "
    "a non-negative money value, extra_per_kg not a non-negative money value) -> message contains 'line N' with N the "
    "1-based line number in the file counting the header as line 1 (unknown-zone messages should also contain the "
    "word 'zone'); the same (region, max_kg) twice -> 'duplicate'; one region listed with different zones -> 'zone'; "
    "extra_per_kg on a band that is not the heaviest of its region -> 'extra'. Valid zones are the ones in the "
    "built-in zone tables (west, central, east, intl).\n"
    "4. `ShippingCalculator(free_threshold=..., handling_fee=..., rate_card=None)`: for regions on the card, "
    "`zone_for` and the base rate come from the card (the card wins over the built-in tables, so `estimate_delivery` "
    "uses the card's zone); all other regions behave exactly as before (built-in lookups stay case sensitive). "
    "Handling fee, express surcharge, the free-shipping rule and the zero-weight rule apply on top as before.\n"
    "5. `ShippingCalculator.from_config(config)` loads a card when `[shipping] rate_card` is set (a file path); a path "
    "that cannot be read raises ValidationError. The `ship-quote` CLI command must therefore work for card regions "
    "when given a config with that key."
)


def register(api):
    rng = random.Random(707)
    builtin = {"CA", "OR", "WA", "TX", "NY", "EU"}
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    codes = []
    while len(codes) < 120:
        c = rng.choice(letters) + rng.choice(letters)
        if c not in builtin and c not in codes:
            codes.append(c)
    rows = []
    for code in codes:
        zone = rng.choice(["west", "central", "east", "intl"])
        base = Decimal(rng.randint(300, 1800)) / 100
        maxes = sorted(rng.sample([0.5, 1, 2, 3, 5, 8, 12, 20], rng.randint(3, 6)))
        extra_last = rng.random() < 0.7
        price = base
        shown = code.lower() if rng.random() < 0.3 else code
        for i, mx in enumerate(maxes):
            price += Decimal(rng.randint(100, 600)) / 100
            extra = f"{Decimal(rng.randint(50, 250)) / 100:.2f}" if (i == len(maxes) - 1 and extra_last) else ""
            rows.append((shown if rng.random() < 0.9 else f" {code} ", zone, mx, f"{price:.2f}", extra))
    rng.shuffle(rows)
    lines = ["Region,Zone,Max_KG,Price,Extra_Per_Kg"]
    for r, z, mx, p, e in rows:
        lines.append(f"{r},{z},{mx},{p},{e}")
    text = "﻿" + "\r\n".join(lines) + "\r\n"
    files = {"data/carrier_rate_card.csv": text.encode("utf-8")}

    shipping = api.patch(
        "minishop/shipping.py",
        ("import math\nfrom decimal import Decimal\n",
         "import csv\nimport io\nimport math\nfrom decimal import Decimal, InvalidOperation, ROUND_HALF_UP\n"),
        ("class ShippingCalculator:\n    def __init__(self, free_threshold=Decimal(\"100.00\"), handling_fee=Decimal(\"0.00\")):\n"
         "        self.free_threshold = to_money(free_threshold)\n        self.handling_fee = to_money(handling_fee)\n",
         RATECARD + "\n\nclass ShippingCalculator:\n"
         "    def __init__(self, free_threshold=Decimal(\"100.00\"), handling_fee=Decimal(\"0.00\"), rate_card=None):\n"
         "        self.free_threshold = to_money(free_threshold)\n        self.handling_fee = to_money(handling_fee)\n"
         "        self.rate_card = rate_card\n"),
        ('''    @classmethod
    def from_config(cls, config):
        return cls(
            free_threshold=to_money(config.get_float("shipping", "free_threshold", 100)),
            handling_fee=to_money(config.get_float("shipping", "handling_fee", 0)),
        )

    def zone_for(self, region):
        try:''', '''    @classmethod
    def from_config(cls, config):
        card = None
        card_path = config.get("shipping", "rate_card")
        if card_path:
            try:
                card = RateCard.from_csv(card_path)
            except OSError as exc:
                raise ValidationError(f"cannot read rate card {card_path}: {exc}")
        return cls(
            free_threshold=to_money(config.get_float("shipping", "free_threshold", 100)),
            handling_fee=to_money(config.get_float("shipping", "handling_fee", 0)),
            rate_card=card,
        )

    def zone_for(self, region):
        if self.rate_card is not None and self.rate_card.has_region(region):
            return self.rate_card.zone_for(region)
        try:'''),
        ('''    def base_rate(self, region, weight_kg):
        zone = self.zone_for(region)''', '''    def base_rate(self, region, weight_kg):
        if self.rate_card is not None and self.rate_card.has_region(region):
            return self.rate_card.price(region, weight_kg)
        zone = self.zone_for(region)'''),
    )
    api.add(
        "h07_carrier_rate_card", "hard_feature",
        "Very long precise spec (5 parts, ~15 edge cases incl. error messages, rounding, BOM/CRLF) + 120-region messy rate card",
        PROMPT, HIDDEN, files=files, solution={"minishop/shipping.py": shipping})


RATECARD = '''class RateCard:
    """Weight-banded carrier prices per region."""

    REQUIRED = ("region", "zone", "max_kg", "price")

    def __init__(self, bands, zones):
        self._bands = bands   # region -> list of (max_kg, price, extra) sorted by max_kg
        self._zones = zones   # region -> zone

    @staticmethod
    def _norm(region):
        return str(region).strip().upper()

    @classmethod
    def from_csv(cls, source):
        if hasattr(source, "read"):
            text = source.read()
        elif isinstance(source, str) and "\\n" in source:
            text = source
        else:
            with open(source, encoding="utf-8-sig", newline="") as fh:
                text = fh.read()
        if isinstance(text, bytes):
            text = text.decode("utf-8-sig")
        text = text.lstrip("\\ufeff")
        reader = csv.reader(io.StringIO(text))
        header = None
        raw = {}
        zones = {}
        seen = set()
        valid_zones = set(TRANSIT_DAYS["standard"])
        for row in reader:
            lineno = reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if header is None:
                header = [c.strip().lower() for c in row]
                for name in cls.REQUIRED:
                    if name not in header:
                        raise ValidationError(f"missing column {name}")
                continue
            cells = dict(zip(header, (c.strip() for c in row + [""] * (len(header) - len(row)))))
            region = cells["region"].upper()
            if not region:
                raise ValidationError(f"line {lineno}: blank region")
            zone = cells["zone"].lower()
            if zone not in valid_zones:
                raise ValidationError(f"line {lineno}: unknown zone {cells['zone']!r}")
            try:
                max_kg = Decimal(cells["max_kg"])
            except InvalidOperation:
                raise ValidationError(f"line {lineno}: max_kg is not a number")
            if not max_kg.is_finite() or max_kg <= 0:
                raise ValidationError(f"line {lineno}: max_kg must be positive")
            price = cls._money(cells["price"], lineno, "price")
            extra = None
            if cells.get("extra_per_kg"):
                extra = cls._money(cells["extra_per_kg"], lineno, "extra_per_kg")
            if (region, max_kg) in seen:
                raise ValidationError(f"line {lineno}: duplicate band {region} {max_kg}")
            seen.add((region, max_kg))
            if zones.setdefault(region, zone) != zone:
                raise ValidationError(f"line {lineno}: region {region} listed with different zones")
            raw.setdefault(region, []).append((max_kg, price, extra))
        if not raw:
            raise ValidationError("empty rate card")
        bands = {}
        for region, items in raw.items():
            items.sort(key=lambda b: b[0])
            for item in items[:-1]:
                if item[2] is not None:
                    raise ValidationError(f"{region}: extra_per_kg is only allowed on the heaviest band")
            bands[region] = items
        return cls(bands, zones)

    @staticmethod
    def _money(text, lineno, column):
        try:
            value = to_money(text)
        except ValidationError:
            raise ValidationError(f"line {lineno}: {column} is not a money value")
        if value < 0:
            raise ValidationError(f"line {lineno}: {column} cannot be negative")
        return value

    def has_region(self, region):
        return self._norm(region) in self._bands

    def zone_for(self, region):
        try:
            return self._zones[self._norm(region)]
        except KeyError:
            raise ValidationError(f"region {region} not on the rate card")

    def price(self, region, weight_kg):
        key = self._norm(region)
        if key not in self._bands:
            raise ValidationError(f"region {region} not on the rate card")
        if weight_kg < 0:
            raise ValidationError("weight cannot be negative")
        w = Decimal(str(weight_kg)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        bands = self._bands[key]
        for max_kg, price, _extra in bands:
            if w <= max_kg:
                return price
        max_kg, price, extra = bands[-1]
        if extra is None:
            raise ValidationError(f"{key}: weight {weight_kg} exceeds the heaviest band")
        return to_money(price + Decimal(math.ceil(w - max_kg)) * extra)
'''

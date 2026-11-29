import io
import json
from decimal import Decimal

import pytest

from minishop import cli
from minishop.config import Config, load_layered
from minishop.errors import ConfigError


def test_get_decimal():
    cfg = Config({"shipping": {"free_threshold": "100.10", "bad": "x1"}})
    assert cfg.get_decimal("shipping", "free_threshold") == Decimal("100.10")
    assert isinstance(cfg.get_decimal("shipping", "free_threshold"), Decimal)
    assert cfg.get_decimal("shipping", "missing") is None
    assert cfg.get_decimal("shipping", "missing", Decimal("1")) == Decimal("1")
    with pytest.raises(ConfigError):
        cfg.get_decimal("shipping", "bad")


def write(tmp_path):
    a = tmp_path / "a.ini"
    a.write_text("[shop]\nname = Base\ncurrency = EUR\n[pricing]\nmax_discount_percent = 30\n")
    b = tmp_path / "b.json"
    b.write_text(json.dumps({"shop": {"name": "Override"}, "shipping": {"handling_fee": 2}}))
    return str(a), str(b)


def test_load_layered_order(tmp_path):
    a, b = write(tmp_path)
    cfg = load_layered([a, b])
    assert cfg.get("shop", "name") == "Override"
    assert cfg.get("shop", "currency") == "EUR"
    assert cfg.get_int("pricing", "max_discount_percent") == 30
    assert cfg.get_float("shipping", "handling_fee") == 2.0
    cfg2 = load_layered([b, a])
    assert cfg2.get("shop", "name") == "Base"
    assert load_layered([a, b], overrides={"shop": {"name": "CLI"}}).get("shop", "name") == "CLI"


def test_load_layered_edge_cases(tmp_path):
    assert load_layered([]).get("shop", "name") == "Minishop"
    with pytest.raises(ConfigError):
        load_layered([str(tmp_path / "nope.ini")])


def test_cli_repeatable_config(tmp_path):
    a, b = write(tmp_path)
    out = io.StringIO()
    assert cli.main(["--config", a, "--config", b, "config-show"], out) == 0
    text = out.getvalue()
    assert "name = Override" in text
    assert "currency = EUR" in text
    assert "handling_fee = 2" in text
    out = io.StringIO()
    assert cli.main(["config-show"], out) == 0
    assert "name = Minishop" in out.getvalue()

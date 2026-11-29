import json

import pytest

from minishop.config import Config, load_config
from minishop.errors import ConfigError


def test_defaults():
    cfg = Config()
    assert cfg.get("shop", "currency") == "USD"
    assert cfg.get_int("inventory", "low_stock_threshold") == 5


def test_ini_and_overrides(tmp_path):
    p = tmp_path / "c.ini"
    p.write_text("[shipping]\nfree_threshold = 75.5\n")
    cfg = load_config(str(p), overrides={"shop": {"currency": "EUR"}})
    assert cfg.get_float("shipping", "free_threshold") == 75.5
    assert cfg.get("shop", "currency") == "EUR"
    assert cfg.get("shop", "name") == "Minishop"


def test_json_and_errors(tmp_path):
    p = tmp_path / "c.json"
    p.write_text(json.dumps({"pricing": {"stack_discounts": False, "tags": "a, b"}}))
    cfg = load_config(str(p))
    assert cfg.get_bool("pricing", "stack_discounts", True) is False
    assert cfg.get_list("pricing", "tags") == ["a", "b"]
    with pytest.raises(ConfigError):
        load_config(str(tmp_path / "missing.ini"))
    bad = tmp_path / "bad.json"
    bad.write_text("{oops")
    with pytest.raises(ConfigError):
        load_config(str(bad))


def test_default_config_file_loads():
    cfg = load_config("config/default.ini")
    assert cfg.get_int("pricing", "max_discount_percent") == 50
    assert cfg.get_float("shipping", "free_threshold") == 100.0

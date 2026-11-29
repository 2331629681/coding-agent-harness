import io

from minishop import cli
from minishop.config import load_config


def test_prod_values_parse():
    cfg = load_config("config/prod.ini")
    assert cfg.get_int("pricing", "max_discount_percent") == 50
    assert cfg.get_float("shipping", "free_threshold") == 100.0
    assert cfg.get_float("shipping", "handling_fee") == 1.5
    assert cfg.get_int("inventory", "low_stock_threshold") == 5
    assert cfg.get_int("inventory", "reservation_ttl_minutes") == 45
    assert cfg.get_bool("pricing", "stack_discounts", True) is False
    assert cfg.get("shop", "default_region") == "NY"
    assert cfg.get_int("logging", "max_bytes") == 2097152


def test_no_stray_sections():
    cfg = load_config("config/prod.ini")
    assert set(cfg.as_dict()) == {"shop", "pricing", "shipping", "inventory", "logging"}


def test_cli_ship_quote_uses_prod_handling_fee():
    out = io.StringIO()
    code = cli.main(["--config", "config/prod.ini", "ship-quote", "--region", "CA",
                     "--weight", "1", "--subtotal", "20"], out)
    assert code == 0
    assert out.getvalue().strip() == "$5.50"

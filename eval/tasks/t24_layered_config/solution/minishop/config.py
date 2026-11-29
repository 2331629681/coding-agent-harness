"""Configuration loading from .ini or .json files."""
import configparser
import copy
import json
import os
from decimal import Decimal, InvalidOperation

from .errors import ConfigError
from .textutils import parse_bool

DEFAULTS = {
    "shop": {"currency": "USD", "default_region": "CA", "name": "Minishop"},
    "pricing": {"max_discount_percent": "50", "stack_discounts": "true"},
    "shipping": {"free_threshold": "100.00", "handling_fee": "0.00"},
    "inventory": {"low_stock_threshold": "5", "reservation_ttl_minutes": "30"},
    "logging": {"path": "logs/events.jsonl", "max_bytes": "1048576"},
}


class Config:
    """Typed accessor around a nested dict of string values."""

    def __init__(self, data=None):
        self._data = copy.deepcopy(DEFAULTS)
        if data:
            merge_into(self._data, data)

    def get(self, section, key, default=None):
        try:
            return self._data[section][key]
        except KeyError:
            return default

    def get_int(self, section, key, default=0):
        raw = self.get(section, key)
        if raw is None:
            return default
        try:
            return int(str(raw).strip())
        except ValueError:
            raise ConfigError(f"[{section}] {key} is not an int: {raw!r}")

    def get_float(self, section, key, default=0.0):
        raw = self.get(section, key)
        if raw is None:
            return default
        try:
            return float(str(raw).strip())
        except ValueError:
            raise ConfigError(f"[{section}] {key} is not a number: {raw!r}")

    def get_decimal(self, section, key, default=None):
        raw = self.get(section, key)
        if raw is None:
            return default
        try:
            return Decimal(str(raw).strip())
        except InvalidOperation:
            raise ConfigError(f"[{section}] {key} is not a decimal: {raw!r}")

    def get_bool(self, section, key, default=False):
        return parse_bool(self.get(section, key), default)

    def get_list(self, section, key, default=None):
        raw = self.get(section, key)
        if raw is None:
            return list(default or [])
        return [p.strip() for p in str(raw).split(",") if p.strip()]

    def section(self, name):
        return dict(self._data.get(name, {}))

    def as_dict(self):
        return copy.deepcopy(self._data)


def merge_into(base, extra):
    """Recursively merge `extra` into `base` (in place)."""
    for key, value in extra.items():
        if isinstance(value, dict):
            node = base.setdefault(key, {})
            merge_into(node, value)
        else:
            base[key] = value
    return base


def _read_ini(path):
    parser = configparser.ConfigParser()
    with open(path, encoding="utf-8") as fh:
        parser.read_file(fh)
    return {s: dict(parser.items(s)) for s in parser.sections()}


def _read_json(path):
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except json.JSONDecodeError as exc:
            raise ConfigError(f"bad json in {path}: {exc}")
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be an object")
    return {
        s: {k: str(v) for k, v in vals.items()} if isinstance(vals, dict) else vals
        for s, vals in data.items()
    }


def load_config(path=None, overrides=None):
    """Load config from `path` (.ini/.json). Missing path => defaults."""
    data = {}
    if path is not None:
        if not os.path.exists(path):
            raise ConfigError(f"config file not found: {path}")
        ext = os.path.splitext(path)[1].lower()
        if ext == ".ini":
            data = _read_ini(path)
        elif ext == ".json":
            data = _read_json(path)
        else:
            raise ConfigError(f"unsupported config type: {ext}")
    cfg = Config(data)
    if overrides:
        merge_into(cfg._data, overrides)
    return cfg


def load_layered(paths, overrides=None):
    """Load several config files in order; later files override earlier keys."""
    data = {}
    for path in paths:
        if not os.path.exists(path):
            raise ConfigError(f"config file not found: {path}")
        ext = os.path.splitext(path)[1].lower()
        if ext == ".ini":
            layer = _read_ini(path)
        elif ext == ".json":
            layer = _read_json(path)
        else:
            raise ConfigError(f"unsupported config type: {ext}")
        merge_into(data, layer)
    cfg = Config(data)
    if overrides:
        merge_into(cfg._data, overrides)
    return cfg

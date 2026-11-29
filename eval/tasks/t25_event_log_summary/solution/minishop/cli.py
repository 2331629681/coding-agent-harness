"""Command line interface for minishop."""
import argparse
import sys
from decimal import Decimal

from .config import load_config
from .csv_io import import_orders, import_products, summarize_errors
from .errors import ShopError
from .eventlog import read_all_events, summarize_events
from .money import format_money, parse_money
from .reports import SalesReport, render_summary, render_top_products
from .shipping import ShippingCalculator


def build_parser():
    parser = argparse.ArgumentParser(prog="minishop")
    parser.add_argument("--config", default=None, help="path to .ini or .json config")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("import-products", help="validate a products csv")
    p.add_argument("path")

    p = sub.add_parser("report", help="summarize an orders csv")
    p.add_argument("path")
    p.add_argument("--top", type=int, default=5)

    p = sub.add_parser("ship-quote", help="quote shipping")
    p.add_argument("--region", required=True)
    p.add_argument("--weight", type=float, required=True)
    p.add_argument("--subtotal", required=True)
    p.add_argument("--method", default="standard")

    p = sub.add_parser("events-summary", help="count events per time bucket")
    p.add_argument("path")
    p.add_argument("--bucket", choices=["day", "hour"], default="day")

    sub.add_parser("config-show", help="print effective configuration")
    return parser


def cmd_import_products(args, cfg, out):
    result = import_products(args.path)
    print(f"{len(result.items)} product(s) imported", file=out)
    if not result.ok:
        print(summarize_errors(result), file=out)
        return 1
    return 0


def cmd_report(args, cfg, out):
    result = import_orders(args.path)
    report = SalesReport(result.items)
    print(render_summary(report), file=out)
    print("", file=out)
    print(render_top_products(report, args.top), file=out)
    if not result.ok:
        print(summarize_errors(result), file=out)
        return 1
    return 0


def cmd_ship_quote(args, cfg, out):
    calc = ShippingCalculator.from_config(cfg)
    charge = calc.quote(args.region, args.weight, parse_money(args.subtotal), args.method)
    print(format_money(charge), file=out)
    return 0


def cmd_config_show(args, cfg, out):
    data = cfg.as_dict()
    for section in sorted(data):
        print(f"[{section}]", file=out)
        for key in sorted(data[section]):
            print(f"{key} = {data[section][key]}", file=out)
    return 0


def cmd_events_summary(args, cfg, out):
    counts = summarize_events(read_all_events(args.path), args.bucket)
    for key, n in counts.items():
        print(f"{key} {n}", file=out)
    return 0


COMMANDS = {
    "events-summary": cmd_events_summary,
    "import-products": cmd_import_products,
    "report": cmd_report,
    "ship-quote": cmd_ship_quote,
    "config-show": cmd_config_show,
}


def main(argv=None, out=None):
    out = out or sys.stdout
    args = build_parser().parse_args(argv)
    try:
        cfg = load_config(args.config)
        return COMMANDS[args.command](args, cfg, out)
    except ShopError as exc:
        print(f"error: {exc}", file=out)
        return 2


if __name__ == "__main__":
    sys.exit(main())

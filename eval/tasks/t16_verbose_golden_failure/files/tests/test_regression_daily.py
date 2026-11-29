from pathlib import Path

from minishop.reports import SalesReport, daily_csv, render_daily_table
from tests.regression_data import build_orders

FIXTURES = Path(__file__).parent / "fixtures"


def line_diff(actual, expected):
    got = actual.splitlines()
    want = expected.splitlines()
    rows = []
    for i in range(max(len(got), len(want))):
        g = got[i] if i < len(got) else "<missing>"
        w = want[i] if i < len(want) else "<missing>"
        flag = "  " if g == w else "!!"
        rows.append(f"{i:4d} {flag} got={g!r} want={w!r}")
    return "\n".join(rows)


def test_daily_table_matches_golden():
    report = SalesReport(build_orders())
    expected = (FIXTURES / "expected_daily_table.txt").read_text(encoding="utf-8")
    actual = render_daily_table(report)
    print(actual)
    assert actual == expected, "daily table differs from golden file:\n" + line_diff(actual, expected)


def test_daily_csv_matches_golden():
    report = SalesReport(build_orders())
    expected = (FIXTURES / "expected_daily.csv").read_text(encoding="utf-8")
    actual = daily_csv(report)
    print(actual)
    assert actual == expected, "daily csv differs from golden file:\n" + line_diff(actual, expected)

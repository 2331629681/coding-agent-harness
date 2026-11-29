import io
import json

import pytest

from minishop import cli
from minishop.errors import ValidationError
from minishop.eventlog import EventLog, read_all_events, summarize_events


def rec(ts, event="e"):
    return json.dumps({"ts": ts, "event": event})


def write_logs(tmp_path):
    base = tmp_path / "ev.jsonl"
    (tmp_path / "ev.jsonl.1").write_text(
        rec("2024-03-01T23:30:00-05:00", "old1") + "\nnot json\n" + rec("2024-03-02T10:00:00+00:00", "old2") + "\n"
    )
    base.write_text(
        rec("2024-03-02T10:59:59Z", "new1") + "\n" + rec("2024-03-03T00:00:00+00:00", "new2")
        + "\n\n" + rec("2024-03-03T00:30:00+00:00", "new3") + "\n"
    )
    return str(base)


def test_read_all_order(tmp_path):
    path = write_logs(tmp_path)
    assert [e["event"] for e in read_all_events(path)] == ["old1", "old2", "new1", "new2", "new3"]
    assert [e["event"] for e in EventLog(path).read_all()] == ["old1", "old2", "new1", "new2", "new3"]


def test_read_all_without_rotated_file(tmp_path):
    p = tmp_path / "only.jsonl"
    p.write_text(rec("2024-03-02T10:00:00Z") + "\n")
    assert len(read_all_events(str(p))) == 1
    assert read_all_events(str(tmp_path / "missing.jsonl")) == []


def test_summarize(tmp_path):
    events = read_all_events(write_logs(tmp_path))
    assert summarize_events(events) == {"2024-03-02": 3, "2024-03-03": 2}
    assert summarize_events(events, "hour") == {
        "2024-03-02T04": 1, "2024-03-02T10": 2, "2024-03-03T00": 2}
    assert summarize_events([]) == {}
    with pytest.raises(ValidationError):
        summarize_events(events, "week")


def test_cli(tmp_path):
    path = write_logs(tmp_path)
    out = io.StringIO()
    assert cli.main(["events-summary", path], out) == 0
    assert out.getvalue().splitlines() == ["2024-03-02 3", "2024-03-03 2"]
    out = io.StringIO()
    assert cli.main(["events-summary", path, "--bucket", "hour"], out) == 0
    assert out.getvalue().splitlines() == ["2024-03-02T04 1", "2024-03-02T10 2", "2024-03-03T00 2"]

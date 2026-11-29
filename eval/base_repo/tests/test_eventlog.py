from datetime import datetime, timezone

from minishop.eventlog import EventLog, count_by_event, filter_events, read_events


def test_append_and_read(tmp_path):
    ticks = iter(range(10))
    log = EventLog(str(tmp_path / "e.jsonl"),
                   clock=lambda: datetime(2024, 1, 1, 0, 0, next(ticks), tzinfo=timezone.utc))
    log.append("a", x=1)
    log.append("b")
    log.append("a", x=2)
    events = log.read()
    assert [e["event"] for e in events] == ["a", "b", "a"]
    assert count_by_event(events) == {"a": 2, "b": 1}
    since = datetime(2024, 1, 1, 0, 0, 1, tzinfo=timezone.utc)
    assert len(filter_events(events, since=since)) == 2
    assert len(filter_events(events, name="a")) == 2


def test_rotation_and_malformed(tmp_path):
    path = tmp_path / "e.jsonl"
    log = EventLog(str(path), max_bytes=100)
    for i in range(10):
        log.append("tick", n=i)
    assert (tmp_path / "e.jsonl.1").exists()
    path.write_text('{"event": "ok"}\nnot json\n\n')
    assert read_events(str(path)) == [{"event": "ok"}]

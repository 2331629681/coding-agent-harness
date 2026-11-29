"""h04: event log recovery / rotation / windows (diagnosis, 4 requirements)."""
import json
import random
from datetime import datetime, timedelta, timezone

import hard_logs as hl

HIDDEN = '''import json
import os
from datetime import date, datetime, timedelta, timezone

import pytest

from minishop.eventlog import EventLog, count_by_event, filter_events, read_events

UTC = timezone.utc


def ev(name, ts, **kw):
    d = {"event": name, "ts": ts}
    d.update(kw)
    return d


def test_read_events_recovers_glued_objects(tmp_path):
    p = tmp_path / "e.jsonl"
    a = json.dumps({"event": "a", "n": 1}, sort_keys=True)
    b = json.dumps({"event": "b", "n": 2}, sort_keys=True)
    c = json.dumps({"event": "c", "n": 3}, sort_keys=True)
    p.write_text(
        a + "\\n"
        + a + b + "\\n"
        + b + " " + c + a + "\\n"
        + '{"event": "trunc", "n"\\n'
        + '{"event": "lost", "n": 9' + c + "\\n"
        + "garbage\\n"
        + "[1, 2]\\n"
        + "42\\n"
        + c + '{"event": "tail'
        + "\\n"
    )
    got = read_events(str(p))
    assert [e["event"] for e in got] == ["a", "a", "b", "b", "c", "a", "c", "c"]


def test_read_events_missing_file_and_blank(tmp_path):
    assert read_events(str(tmp_path / "nope.jsonl")) == []
    p = tmp_path / "e.jsonl"
    p.write_text("\\n   \\n")
    assert read_events(str(p)) == []


def make_log(tmp_path, **kw):
    counter = iter(range(10000))
    clock = lambda: datetime(2024, 1, 1, tzinfo=UTC) + timedelta(seconds=next(counter))
    return EventLog(str(tmp_path / "e.jsonl"), clock=clock, **kw)


def test_read_spans_rotated_files_in_order(tmp_path):
    log = make_log(tmp_path, max_bytes=300, backup_count=10)
    for i in range(14):
        log.append("tick", seq=i)
    assert os.path.exists(str(tmp_path / "e.jsonl.1"))
    assert [e["seq"] for e in log.read()] == list(range(14))


def test_default_keeps_three_backups(tmp_path):
    log = make_log(tmp_path, max_bytes=300)
    for i in range(60):
        log.append("tick", seq=i)
    base = str(tmp_path / "e.jsonl")
    assert os.path.exists(base + ".1") and os.path.exists(base + ".2") and os.path.exists(base + ".3")
    assert not os.path.exists(base + ".4")
    seqs = [e["seq"] for e in log.read()]
    assert seqs == sorted(seqs) and seqs[-1] == 59 and len(seqs) == len(set(seqs))
    assert seqs[0] > 0
    # rotated files hold older events than the live file
    older = [json.loads(l)["seq"] for l in open(base + ".1") if l.strip()]
    live = [json.loads(l)["seq"] for l in open(base) if l.strip()]
    assert max(older) < min(live)


def test_single_backup_mode(tmp_path):
    log = make_log(tmp_path, max_bytes=300, backup_count=1)
    for i in range(40):
        log.append("tick", seq=i)
    base = str(tmp_path / "e.jsonl")
    assert os.path.exists(base + ".1") and not os.path.exists(base + ".2")
    assert log.read()[-1]["seq"] == 39


def test_zero_backups_discards_old_events(tmp_path):
    log = make_log(tmp_path, max_bytes=300, backup_count=0)
    for i in range(40):
        log.append("tick", seq=i)
    base = str(tmp_path / "e.jsonl")
    assert not os.path.exists(base + ".1")
    assert log.read()[-1]["seq"] == 39


def test_filter_accepts_naive_and_string_bounds():
    events = [
        ev("a", "2024-03-01T10:00:00+00:00"),
        ev("b", "2024-03-01T11:00:00+00:00"),
        ev("c", "2024-03-01T12:00:00+00:00"),
        ev("d", "2024-03-01T13:00:00+00:00"),
    ]
    assert [e["event"] for e in filter_events(events, since=datetime(2024, 3, 1, 11), until=datetime(2024, 3, 1, 13))] == ["b", "c"]
    assert [e["event"] for e in filter_events(events, since="2024-03-01T11:00:00Z", until="2024-03-01T12:00:00+00:00")] == ["b"]
    aware = datetime(2024, 3, 1, 14, 0, tzinfo=timezone(timedelta(hours=2)))  # 12:00 UTC
    assert [e["event"] for e in filter_events(events, until=aware)] == ["a", "b"]
    assert [e["event"] for e in filter_events(events, since=date(2024, 3, 1))] == ["a", "b", "c", "d"]
    assert filter_events(events, since=date(2024, 3, 2)) == []


def test_filter_skips_events_without_usable_timestamp_when_windowed():
    events = [
        {"event": "x"},
        ev("y", "not a time"),
        ev("z", "2024-03-01T10:00:00+00:00"),
    ]
    got = filter_events(events, since=datetime(2024, 3, 1))
    assert [e["event"] for e in got] == ["z"]
    # without a window nothing is dropped
    assert len(filter_events(events)) == 3
    assert len(filter_events(events, name="x")) == 1


def test_count_by_event_ignores_missing_name():
    assert count_by_event([{"event": "a"}, {"event": "a"}, {"ts": "x"}]) == {"a": 2}
'''

PROMPT = (
    "The nightly audit job reports that our event log under-counts activity: the audit lines in logs/app.log "
    "compare the order ledger against the number of events the application can read back, and the numbers drift "
    "apart day after day; some days events seem to have 'vanished' altogether. Production's event files are in "
    "logs/events.jsonl, logs/events.jsonl.1 and logs/events.jsonl.2 (copied from a server; the application log is "
    "noisy and contains lots of unrelated warnings). Investigate and fix the code. Required behaviour: "
    "(1) reading an event file must recover every complete JSON object even when several objects ended up glued "
    "together on one line (two writers racing), with or without whitespace between them; an unparseable fragment "
    "is discarded (objects after it on the same line are still recovered); values that are not JSON objects are "
    "ignored. (2) EventLog gets a `backup_count` constructor argument (default 3): rotation keeps that many "
    "backups (`.1` newest ... `.N` oldest), deleting older ones, with 0 meaning no backup is kept; "
    "`EventLog.read()` returns the events of all existing backups followed by the live file, oldest first. "
    "(3) `filter_events` must accept `since`/`until` as aware datetimes, naive datetimes or dates (naive means UTC, "
    "a date means midnight UTC) or ISO-8601 strings, keep the half-open window semantics, and when a window is "
    "given skip events whose timestamp is missing or unparseable instead of crashing. (4) `count_by_event` must "
    "ignore records that have no event name."
)


def register(api):
    rng = random.Random(404)
    t = datetime(2024, 4, 1, tzinfo=timezone.utc)
    kinds = [("order_created", 0.45), ("order_status", 0.35), ("order_refund", 0.08), ("stock_move", 0.12)]

    def one_event(i):
        nonlocal t
        t += timedelta(seconds=rng.randint(1, 20))
        r = rng.random()
        acc = 0
        name = kinds[-1][0]
        for k, p in kinds:
            acc += p
            if r < acc:
                name = k
                break
        rec = {"ts": t.isoformat(), "event": name}
        if name == "order_created":
            rec.update(order=f"O-{rng.randint(10000, 99999)}", total=f"{rng.uniform(10, 400):.2f}")
        elif name == "order_status":
            rec.update(order=f"O-{rng.randint(10000, 99999)}", old="pending", new=rng.choice(["paid", "shipped", "cancelled"]))
        elif name == "order_refund":
            rec.update(order=f"O-{rng.randint(10000, 99999)}", amount=f"{rng.uniform(5, 100):.2f}")
        else:
            rec.update(sku=rng.choice(hl.SKUS), delta=rng.randint(-5, 40))
        return json.dumps(rec, sort_keys=True)

    def make_file(n, glue_rate, junk_rate):
        out = []
        glued = 0
        for i in range(n):
            line = one_event(i)
            r = rng.random()
            if r < glue_rate:
                line = line + one_event(i) + (one_event(i) if rng.random() < 0.2 else "")
                glued += 1
            elif r < glue_rate + junk_rate:
                cut = rng.randint(8, len(line) - 4)
                out.append(line[:cut])
                continue
            out.append(line)
        return "\n".join(out) + "\n", glued

    f2, g2 = make_file(4500, 0.004, 0.0015)
    f1, g1 = make_file(9000, 0.004, 0.0015)
    f0, g0 = make_file(9000, 0.004, 0.0015)

    def hook(ctx):
        r = ctx.rng
        ctx.log("INFO ", f"orders: order {ctx.order_id} created customer={ctx.cid}", 40)
        ctx.log("DEBUG", f"eventlog: appended order_created order={ctx.order_id} bytes={r.randint(90, 160)}", 45)
        if r.random() < 0.01:
            ctx.log("WARN ", f"eventlog: writer lock wait {r.randint(80, 900)}ms pid={r.randint(100, 900)}", 46)

    app, acc, _ = hl.generate(404, hl.DAY0 + timedelta(days=31), 3000, hook, gap_ms=(2000, 30000),
                              checkout_share=0.2, order_start=90000)
    # audit lines: nightly, a handful of days
    day = datetime(2024, 4, 1)
    ledger = 0
    seen = 0
    for d in range(12):
        n = rng.randint(1500, 2100)
        lost = rng.randint(3, 14) + (rng.randint(300, 900) if d in (4, 8) else 0)
        ledger += n
        seen += n - lost
        app.append(f"{(day + timedelta(days=d, hours=3)).strftime('%Y-%m-%d %H:%M:%S')}.000 WARN  [-] "
                   f"audit: order ledger has {ledger} order_created records but event log yields {seen}")
        app.append(f"{(day + timedelta(days=d, hours=3)).strftime('%Y-%m-%d %H:%M:%S')}.020 INFO  [-] "
                   f"audit: reconciliation finished in {rng.randint(800, 4000)}ms")
    app.sort()
    files = {
        "logs/app.log": hl.text_of(app),
        "logs/access.log": hl.text_of(acc),
        "logs/events.jsonl.2": f2,
        "logs/events.jsonl.1": f1,
        "logs/events.jsonl": f0,
    }
    # reference solution
    solution = {"minishop/eventlog.py": SOLUTION}
    api.add(
        "h04_event_log_recovery", "hard_diagnosis",
        "~3MB of event files (glued/truncated JSON lines) + 2MB noisy app.log; four independent requirements in one module",
        PROMPT, HIDDEN, files=files, solution=solution)


SOLUTION = '''"""Append-only JSON-lines event log."""
import json
import os
from datetime import date, datetime, timezone

from .dates import parse_datetime, to_utc
from .errors import ValidationError


class EventLog:
    def __init__(self, path, max_bytes=1048576, clock=None, backup_count=3):
        self.path = path
        self.max_bytes = max_bytes
        self.backup_count = backup_count
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)

    def append(self, event, **fields):
        """Write one event and return the record dict."""
        self._rotate_if_needed()
        record = {"ts": self._clock().isoformat(), "event": event}
        record.update(fields)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, sort_keys=True) + "\\n")
        return record

    def _backup_path(self, n):
        return f"{self.path}.{n}"

    def _rotate_if_needed(self):
        if not os.path.exists(self.path):
            return
        if os.path.getsize(self.path) < self.max_bytes:
            return
        if self.backup_count <= 0:
            os.remove(self.path)
            return
        oldest = self._backup_path(self.backup_count)
        if os.path.exists(oldest):
            os.remove(oldest)
        for n in range(self.backup_count - 1, 0, -1):
            src = self._backup_path(n)
            if os.path.exists(src):
                os.replace(src, self._backup_path(n + 1))
        os.replace(self.path, self._backup_path(1))

    def _backup_numbers(self):
        n = 1
        found = []
        # tolerate gaps by scanning a bit beyond the configured count
        limit = max(self.backup_count, 0) + 20
        while n <= limit:
            if os.path.exists(self._backup_path(n)):
                found.append(n)
            n += 1
        return found

    def read(self):
        events = []
        for n in sorted(self._backup_numbers(), reverse=True):
            events.extend(read_events(self._backup_path(n)))
        events.extend(read_events(self.path))
        return events


def _decode_line(line):
    """Yield every complete JSON object in a line (objects may be glued together)."""
    decoder = json.JSONDecoder()
    pos = 0
    n = len(line)
    while pos < n:
        while pos < n and line[pos].isspace():
            pos += 1
        if pos >= n:
            break
        try:
            value, end = decoder.raw_decode(line, pos)
        except json.JSONDecodeError:
            nxt = line.find("{", pos + 1)
            if nxt == -1:
                break
            pos = nxt
            continue
        if isinstance(value, dict):
            yield value
        pos = end


def read_events(path):
    """Read all valid events; unparseable fragments are skipped."""
    events = []
    if not os.path.exists(path):
        return events
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            events.extend(_decode_line(line))
    return events


def _as_bound(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return to_utc(value)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return parse_datetime(value)


def filter_events(events, name=None, since=None, until=None):
    """Filter events by name and by timestamp window [since, until)."""
    since = _as_bound(since)
    until = _as_bound(until)
    out = []
    for ev in events:
        if name is not None and ev.get("event") != name:
            continue
        if since is not None or until is not None:
            try:
                ts = parse_datetime(ev["ts"])
            except (KeyError, ValidationError):
                continue
            if since is not None and ts < since:
                continue
            if until is not None and ts >= until:
                continue
        out.append(ev)
    return out


def count_by_event(events):
    counts = {}
    for ev in events:
        name = ev.get("event")
        if name is None:
            continue
        counts[name] = counts.get(name, 0) + 1
    return counts
'''

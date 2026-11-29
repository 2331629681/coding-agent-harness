"""Append-only JSON-lines event log."""
import json
import os
from datetime import datetime, timezone

from .dates import parse_datetime
from .errors import ValidationError


class EventLog:
    def __init__(self, path, max_bytes=1048576, clock=None):
        self.path = path
        self.max_bytes = max_bytes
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
            fh.write(json.dumps(record, sort_keys=True) + "\n")
        return record

    def _rotate_if_needed(self):
        if not os.path.exists(self.path):
            return
        if os.path.getsize(self.path) < self.max_bytes:
            return
        rotated = self.path + ".1"
        if os.path.exists(rotated):
            os.remove(rotated)
        os.replace(self.path, rotated)

    def read(self):
        return read_events(self.path)

    def read_all(self):
        return read_all_events(self.path)


def read_events(path):
    """Read all valid events; malformed lines are skipped."""
    events = []
    if not os.path.exists(path):
        return events
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return events


def filter_events(events, name=None, since=None, until=None):
    """Filter events by name and by timestamp window [since, until)."""
    out = []
    for ev in events:
        if name is not None and ev.get("event") != name:
            continue
        if since is not None or until is not None:
            ts = parse_datetime(ev["ts"])
            if since is not None and ts < since:
                continue
            if until is not None and ts >= until:
                continue
        out.append(ev)
    return out


def count_by_event(events):
    counts = {}
    for ev in events:
        counts[ev.get("event")] = counts.get(ev.get("event"), 0) + 1
    return counts


def read_all_events(path):
    """Events from the rotated file (older) followed by the current file."""
    return read_events(path + ".1") + read_events(path)


def summarize_events(events, bucket="day"):
    """Count events per UTC time bucket; keys sorted ascending."""
    formats = {"day": "%Y-%m-%d", "hour": "%Y-%m-%dT%H"}
    if bucket not in formats:
        raise ValidationError(f"unknown bucket: {bucket}")
    counts = {}
    for ev in events:
        key = parse_datetime(ev["ts"]).strftime(formats[bucket])
        counts[key] = counts.get(key, 0) + 1
    return dict(sorted(counts.items()))

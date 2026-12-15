"""Device-independent line framing, numeric parsing and local session recording."""

import csv
import math
import re
from collections import deque
from datetime import UTC, datetime
from pathlib import Path


class Lines:
    """Frame LF or CRLF input, discarding oversize messages through the next LF."""

    def __init__(self, limit=1024):
        self.partial = bytearray()
        self.limit = limit
        self.overflow = False

    def feed(self, data):
        parts = data.split(b"\n")
        for i, part in enumerate(parts):
            if not self.overflow:
                if len(self.partial) + len(part) > self.limit:
                    self.overflow = True
                else:
                    self.partial.extend(part)
            if i < len(parts) - 1:
                yield None if self.overflow else bytes(self.partial).rstrip(b"\r")
                self.partial.clear()
                self.overflow = False

    def unfinished(self):
        return self.overflow or bool(self.partial)


def parse(raw, names=()):
    if raw is None:
        raise ValueError("Frame too long")
    try:
        s = raw.decode("ascii").strip()
    except UnicodeDecodeError:
        raise ValueError("Non-ASCII byte") from None
    parts = s.split(",")
    if len(parts) > 4:
        raise ValueError("More than 4 channels")
    values = {}
    named = "=" in s
    for i, field in enumerate(parts, 1):
        if named:
            name, sep, token = field.partition("=")
            name = name.strip()
            if not sep or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,21}", name):
                raise ValueError("Invalid label")
        else:
            name, token = f"CH{i}", field
        if name in values:
            raise ValueError("Duplicate label")
        token = token.strip()
        if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", token):
            raise ValueError("Invalid number")
        val = float(token)
        if not math.isfinite(val) or abs(val) > 1e100:
            raise ValueError("Out of range")
        values[name] = val
    if names and set(names) != set(values):
        raise ValueError("Channels changed")
    order = names or tuple(values)
    return order, tuple(values[k] for k in order)


class Session:
    def __init__(self, capacity=50000):
        self.names = ()
        self.samples = deque(maxlen=capacity)
        self.total = self.rejected = 0
        self.recent = deque(maxlen=8)

    def accept(self, raw, elapsed, stamp=None):
        self.total += 1
        try:
            self.names, values = parse(raw, self.names)
        except ValueError as exc:
            self.rejected += 1
            self.recent.append((self.total, str(exc)))
            return None
        utc = stamp or datetime.now(UTC).isoformat(timespec="milliseconds")
        record = (utc, round(elapsed, 6), *values)
        self.samples.append(record)
        return record

    @property
    def header(self):
        return ["timestamp_utc", "elapsed_s", *("value_" + n for n in self.names)]


class Recorder:
    """Create a new CSV only. Do not truncate earlier sessions."""

    def __init__(self, path):
        self.file = Path(path).open("x", newline="", encoding="utf-8-sig")  # noqa: SIM115 - owned until Recorder.close()
        self.writer = csv.writer(self.file)
        self.wrote = False

    def add(self, header, record):
        if not self.wrote:
            self.writer.writerow(header)
            self.wrote = True
        self.writer.writerow(record)

    def close(self):
        self.file.close()


def snapshot(path, session):
    log = Recorder(path)
    try:
        for row in session.samples:
            log.add(session.header, row)
    finally:
        log.close()


def synthetic(i):
    """Repeatable signals for exploring the app without any device."""
    t = i / 10
    a = (
        23.1
        + 1.5 * math.sin(0.46 * t)
        + 0.45 * math.sin(t * 1.45)
        + 0.05 * math.sin(11 * t)
    )
    b = (
        45
        + 4 * math.sin(0.32 * t + 1)
        + 1.7 * math.cos(0.77 * t)
        + 0.2 * math.cos(9 * t)
    )
    c = (
        3.31
        + 0.04 * math.sin(1.12 * t)
        + 0.012 * math.sin(6.7 * t)
        + 0.006 * math.sin(13 * t)
    )
    return f"Temp_C={a:.2f},Humidity_pct={b:.2f},Supply_V={c:.3f}".encode("ascii")


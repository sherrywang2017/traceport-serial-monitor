import csv
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import serial
from app import QApplication, Window
from capture import Lines, Recorder, Session, parse, snapshot


class CaptureTests(unittest.TestCase):
    def test_split_and_recovery(self):
        f = Lines(limit=6)
        self.assertEqual(list(f.feed(b"123")), [])
        self.assertEqual(list(f.feed(b"4\r\n5\n0000000")), [b"1234", b"5"])
        self.assertEqual(list(f.feed(b"012\n7\n")), [None, b"7"])
        self.assertFalse(f.unfinished())

    def test_named_and_positional(self):
        keys, vals = parse(b"a=-1.2, b=5e-2")
        self.assertEqual(vals, (-1.2, 0.05))
        self.assertEqual(parse(b"b=3,a=1", keys)[1], (1.0, 3.0))
        self.assertEqual(parse(b"1,2,3,4")[0], ("CH1", "CH2", "CH3", "CH4"))
        with self.assertRaises(ValueError):
            parse(b"a=4", keys)

    def test_invalid(self):
        for msg in (
            None,
            b"",
            b"nan",
            b"inf",
            b"\xff",
            b"1e500",
            b"a=1,a=1",
            b"1,2,3,4,5",
            b"X=1,3",
            b"@=1",
            b"1,",
        ):
            with self.subTest(msg=msg), self.assertRaises(ValueError):
                parse(msg)

    def test_recording_vs_buffer(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "all.csv"
            s = Session(2)
            with closing(Recorder(p)) as log:
                for j in range(4):
                    record = s.accept(str(j).encode(), j)
                    log.add(s.header, record)
            self.assertEqual(len(s.samples), 2)
            with self.assertRaises(FileExistsError):
                snapshot(p, s)
            with p.open(encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(len(rows), 5)
            self.assertEqual(rows[0], ["timestamp_utc", "elapsed_s", "value_CH1"])
            snapshot(Path(tmp) / "last.csv", s)
            self.assertEqual(
                len(
                    (Path(tmp) / "last.csv")
                    .read_text(encoding="utf-8-sig")
                    .splitlines()
                ),
                3,
            )

    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_serial_loopback(self):
        w = Window()
        self.addCleanup(w.close)
        w.mode.setCurrentIndex(1)
        w.port.setCurrentText("TEST")
        with serial.serial_for_url("loop://", timeout=0) as device:
            with patch("app.serial.Serial", return_value=device):
                w.toggle()
            device.write(b"a=1,b=")
            w.poll()
            self.assertEqual(w.session.total, 0)
            device.write(b"2\r\nbad\nb=4,a=3\nhalf")
            w.poll()
            w.render()
            self.assertEqual(w.session.samples[-1][2:], (3.0, 4.0))
            self.assertEqual(w.session.rejected, 1)
            w.stop()
            self.assertEqual(w.session.rejected, 2)
            self.assertFalse(device.is_open)

    def test_replay_and_freeze(self):
        w = Window()
        self.addCleanup(w.close)
        w.mode.setCurrentIndex(2)
        w.replay = (Path(__file__).parent / "examples/readings.txt").open("rb")
        w.begin()
        w.poll()
        w.render()
        w.toggle_freeze()
        w.poll()
        w.render()
        self.assertEqual(len(w.chart.points), 1)
        self.assertEqual(len(w.session.samples), 2)
        w.toggle_freeze()
        for _ in range(10):
            if w.running:
                w.poll()
        self.assertFalse(w.running)
        self.assertEqual((w.session.total, w.session.rejected), (10, 1))
        self.assertEqual(len(w.chart.points), 9)

    def test_demo_csv(self):
        with TemporaryDirectory() as tmp:
            w = Window()
            self.addCleanup(w.close)
            w.toggle()
            w.choose = lambda: str(Path(tmp) / "demo.csv")
            w.toggle_log()
            for _ in range(12):
                w.poll()
            w.stop()
            self.assertEqual(
                len(Path(w.choose()).read_text(encoding="utf-8-sig").splitlines()), 13
            )
            self.assertEqual(w.session.names, ("Temp_C", "Humidity_pct", "Supply_V"))

"""TracePort: read-only acquisition and replay for small text streams."""

import sys
from datetime import datetime
from pathlib import Path
from time import monotonic

import serial
from capture import Lines, Recorder, Session, snapshot, synthetic
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from serial.tools.list_ports import comports

PALETTE = ["#4fe3c2", "#ffba70", "#a5a3ff", "#7acaff"]
STYLE = """
QWidget {color:#e9f1fa;font-family:"Segoe UI";font-size:14px}
QWidget#window {background:#0c1522}
QFrame#panel {background:#131f30;border:1px solid #27364b;border-radius:12px}
QLabel#brand {font-weight:700;font-size:27px}
QLabel#tag {color:#91a7c1;font-size:12px;font-weight:600;letter-spacing:1px}
QLabel#muted {color:#a0b4cc;font-size:13px}
QLabel#head {font-size:18px;font-weight:600}
QLabel#status {color:#53e8bb;background:#103934;border-radius:12px;padding:6px 14px;font-weight:600}
QComboBox,QPushButton {background:#1c2b40;border:1px solid #34455e;padding:8px 13px;border-radius:7px}
QComboBox QAbstractItemView {background:#152335;color:white;selection-background-color:#27536b}
QPushButton {font-weight:600}
QPushButton:hover {background:#2b425c}
QPushButton:disabled,QComboBox:disabled {color:#8193aa;background:#142132}
QPushButton#primary {background:#57e0be;color:#092821;border-color:#57e0be}
QPushButton#primary:hover {background:#9af4e1}
QPushButton#stop {background:#432d36;color:#ffb7a6;border-color:#764955}
"""


def text(s, tag=""):
    l = QLabel(s)
    l.setTextFormat(Qt.TextFormat.PlainText)
    l.setObjectName(tag)
    return l


def button(s, action, tag=""):
    b = QPushButton(s)
    b.setObjectName(tag)
    b.clicked.connect(action)
    return b


def box(parent, horizontal=True, panel=False, stretch=0):
    w = QFrame()
    w.setObjectName("panel" if panel else "")
    layout = (QHBoxLayout if horizontal else QVBoxLayout)(w)
    pad = 16 if panel else 0
    layout.setContentsMargins(pad, pad, pad, pad)
    layout.setSpacing(12)
    parent.addWidget(w, stretch)
    return layout


def fmt(x):
    return f"{x:.6g}"


class Scope(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumHeight(225)
        self.points, self.labels, self.span = [], (), 30

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Segoe UI", 10))
        w, h = self.width(), self.height()
        if not self.points:
            p.setPen(QColor("#a2b7d2"))
            p.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Start a demo, open a recording or connect a serial port.",
            )
            p.end()
            return
        left, right = 108, w - 28
        band = (h - 30) / len(self.labels)
        start = max(0.0, self.points[-1][1] - self.span)
        for n in range(7):
            x = left + (right - left) * n / 6
            p.setPen(QPen(QColor("#26374d"), 1))
            p.drawLine(QPointF(x, 0), QPointF(x, h - 30))
            p.setPen(QColor("#92a7c1"))
            p.drawText(
                QRectF(x - 32, h - 24, 64, 22),
                Qt.AlignmentFlag.AlignCenter,
                f"{start + self.span * n / 6:.1f}s",
            )
        for i, name in enumerate(self.labels):
            color = QColor(PALETTE[i])
            top = band * i + 9
            bottom = band * (i + 1) - 12
            values = [r[i + 2] for r in self.points]
            lo, hi = min(values), max(values)
            pad = max((hi - lo) * 0.1, abs(hi) * 1e-9, 1e-12)
            lo -= pad
            hi += pad
            for y, title in [(top, fmt(hi)), (bottom, fmt(lo))]:
                p.setPen(QPen(QColor("#26374d"), 1))
                p.drawLine(QPointF(left, y), QPointF(right, y))
                p.setPen(QColor("#8fa5be"))
                p.drawText(
                    QRectF(0, y - 10, 95, 20),
                    Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                    title,
                )
            p.setPen(color)
            p.drawText(
                QRectF(0, (top + bottom) / 2 - 12, 96, 24),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                name if len(name) <= 12 else name[:11] + "…",
            )
            line = QPainterPath()
            for j, row in enumerate(self.points):
                x = left + (row[1] - start) / self.span * (right - left)
                y = bottom - (values[j] - lo) / (hi - lo) * (bottom - top)
                if j:
                    line.lineTo(x, y)
                else:
                    line.moveTo(x, y)
            p.setPen(QPen(color, 2.1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(line)
            p.setBrush(color)
            p.drawEllipse(line.currentPosition(), 3, 3)
        p.end()


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("window")
        self.setStyleSheet(STYLE)
        self.setWindowTitle("TracePort  |  Serial monitor")
        self.resize(1180, 850)
        self.device = self.replay = self.logger = None
        self.session, self.lines = Session(), Lines()
        self.running = self.frozen = False
        self.clock = QTimer(self)
        self.clock.timeout.connect(self.poll)
        self.redraw = QTimer(self)
        self.redraw.timeout.connect(self.render)
        self.redraw.start(150)
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(14)
        bar = box(root)
        bar.addWidget(text("TracePort", "brand"))
        bar.addWidget(text("   /   SERIAL MONITOR", "tag"))
        bar.addStretch()
        self.badge = text("Idle", "status")
        bar.addWidget(self.badge)
        self.record = button("Record CSV", self.toggle_log)
        self.export = button("Export snapshot", self.save)
        bar.addWidget(self.record)
        bar.addWidget(self.export)
        control = box(root, panel=True)
        self.mode = QComboBox()
        self.mode.addItems(["Demo signal", "Serial port", "Replay file"])
        self.mode.currentIndexChanged.connect(self.controls)
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(110)
        self.scan = button("Scan", self.scan_ports)
        self.rate = QComboBox()
        self.rate.addItems(["9600", "19200", "38400", "57600", "115200", "230400"])
        self.rate.setCurrentText("115200")
        self.rate.setEditable(True)
        self.rate.setMinimumWidth(110)
        self.params = text("8N1   /   LF or CRLF", "muted")
        for c in [
            text("Source", "tag"),
            self.mode,
            self.port,
            self.scan,
            self.rate,
            self.params,
        ]:
            control.addWidget(c)
        self.detail = text("", "muted")
        control.addWidget(self.detail)
        control.addStretch()
        self.freeze = button("Freeze view", self.toggle_freeze)
        self.go = button("Start", self.toggle, "primary")
        control.addWidget(self.freeze)
        control.addWidget(self.go)
        cards = box(root)
        self.cards = []
        for i, color in enumerate(PALETTE):
            col = box(cards, False, True, 1)
            col.setSpacing(3)
            name, value, bounds = (
                text("Channel", "tag"),
                text("—"),
                text("No data", "muted"),
            )
            value.setStyleSheet(f"font-size:29px;font-weight:700;color:{color}")
            for c in [name, value, bounds]:
                col.addWidget(c)
            self.cards.append((col.parentWidget(), name, value, bounds))
        graph = box(root, False, True, 1)
        title = box(graph)
        title.addWidget(text("Signal history", "head"))
        title.addWidget(text("   Independent scales   /   elapsed time", "muted"))
        title.addStretch()
        self.span = QComboBox()
        self.span.addItems(["10 seconds", "30 seconds", "60 seconds"])
        self.span.setCurrentIndex(1)
        title.addWidget(self.span)
        self.chart = Scope()
        graph.addWidget(self.chart, 1)
        foot = box(root, panel=True)
        self.stats = text("")
        self.bad = button("Rejected  0", self.errors)
        self.note = text("No recording active", "muted")
        foot.addWidget(self.stats)
        foot.addWidget(self.bad)
        foot.addStretch()
        foot.addWidget(self.note)
        self.scan_ports()
        self.controls()
        self.render()

    def scan_ports(self):
        previous = self.port.currentText()
        self.port.clear()
        self.port.addItems([x.device for x in comports()])
        if previous:
            self.port.setCurrentText(previous)
        self.port.lineEdit().setPlaceholderText("COM port")

    def controls(self):
        mode = self.mode.currentIndex()
        for w in [self.port, self.scan, self.rate, self.params]:
            w.setVisible(mode == 1)
            w.setEnabled(not self.running)
        self.detail.setText(
            [
                "Synthetic sensor data   /   10 Hz",
                "",
                "Text file   /   10 lines per second",
            ][mode]
        )
        self.mode.setEnabled(not self.running)
        self.go.setText(
            "Stop" if self.running else ["Start demo", "Connect", "Open file"][mode]
        )
        self.go.setObjectName("stop" if self.running else "primary")
        self.go.style().polish(self.go)
        self.freeze.setEnabled(self.running)
        self.record.setEnabled(self.running)
        self.freeze.setText("Resume view" if self.frozen else "Freeze view")

    def toggle(self):
        if self.running:
            self.stop()
            return
        if (
            self.session.total
            and QMessageBox.question(
                self,
                "New session",
                "Replace the current in-memory session? Export a snapshot first if needed.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        mode = self.mode.currentIndex()
        try:
            if mode == 1:
                port = self.port.currentText().strip()
                rate = int(self.rate.currentText())
                if not port or not 0 < rate <= 4000000:
                    raise ValueError("Select a port and enter a valid baud rate.")
                self.device = serial.Serial(port, rate, timeout=0)
            elif mode == 2:
                path = QFileDialog.getOpenFileName(
                    self,
                    "Open a recording",
                    "",
                    "Text (*.txt *.log *.csv);;All files (*)",
                )[0]
                if not path:
                    return
                self.replay = Path(path).open("rb")  # noqa: SIM115 - stop() closes it across timer ticks
            self.begin()
        except (OSError, ValueError) as exc:
            self.stop("Open failed")
            QMessageBox.warning(self, "Source unavailable", str(exc))

    def begin(self):
        self.session, self.lines = Session(), Lines()
        self.running, self.frozen = True, False
        self.origin = self.last_flush = monotonic()
        self.badge.setText(["Demo", "Connected", "Replay"][self.mode.currentIndex()])
        self.note.setText("No recording active")
        self.clock.start(20 if self.device is not None else 100)
        self.controls()
        self.render()

    def stop(self, reason="Stopped"):
        self.clock.stop()
        self.running = self.frozen = False
        if self.lines.unfinished():
            self.session.total += 1
            self.session.rejected += 1
            self.session.recent.append((self.session.total, "Incomplete final line"))
            self.lines = Lines()
        for handle in (self.device, self.replay):
            if handle is not None:
                try:
                    handle.close()
                except OSError as exc:
                    self.note.setText(str(exc)[:52])
        self.device = self.replay = None
        self.stop_log()
        self.badge.setText(reason)
        self.controls()
        self.render()

    def ingest(self, raw, elapsed):
        row = self.session.accept(raw, elapsed)
        if self.logger and row:
            self.logger.add(self.session.header, row)

    def poll(self):
        try:
            now = monotonic()
            if self.device is not None:
                for raw in self.lines.feed(self.device.read(8192)):
                    self.ingest(raw, now - self.origin)
            elif self.replay is not None:
                raw = self.replay.readline(1026)
                if not raw:
                    self.stop("Replay complete")
                    return
                if len(raw) > 1024 and not raw.endswith(b"\n"):
                    raise ValueError("Replay line exceeds 1024 bytes.")
                raw = raw.removesuffix(b"\n").removesuffix(b"\r")
                self.ingest(raw if len(raw) <= 1024 else None, self.session.total / 10)
            else:
                self.ingest(synthetic(self.session.total), self.session.total / 10)
            if self.logger and now - self.last_flush >= 1:
                self.logger.file.flush()
                self.last_flush = now
        except (OSError, ValueError) as exc:
            self.stop("Interrupted")
            QMessageBox.warning(self, "Capture interrupted", str(exc))

    def toggle_freeze(self):
        self.frozen = not self.frozen
        self.controls()

    def errors(self):
        details = "\n".join(f"Line {n}  ·  {msg}" for n, msg in self.session.recent)
        QMessageBox.information(
            self, "Recent rejections", details or "No rejected messages."
        )

    def choose(self):
        name = datetime.now().strftime("trace-%Y%m%d-%H%M%S.csv")
        path = QFileDialog.getSaveFileName(
            self,
            "Choose a new CSV",
            name,
            "CSV (*.csv)",
            options=QFileDialog.Option.DontUseNativeDialog,
        )[0]
        return path + ".csv" if path and not path.lower().endswith(".csv") else path

    def stop_log(self):
        if self.logger:
            try:
                self.logger.close()
                self.note.setText("Recording closed")
            except OSError as exc:
                self.note.setText("Write failed: " + str(exc)[:40])
            self.logger = None
        self.record.setText("Record CSV")

    def toggle_log(self):
        if self.logger:
            self.stop_log()
            return
        path = self.choose()
        if path and self.running:
            try:
                self.logger = Recorder(path)
                self.note.setText("Recording  /  " + Path(path).name[:34])
                self.record.setText("End recording")
            except OSError as exc:
                QMessageBox.warning(self, "Cannot record", str(exc))

    def save(self):
        path = self.choose()
        if path:
            try:
                snapshot(path, self.session)
                if not self.logger:
                    self.note.setText("Saved  /  " + Path(path).name[:34])
            except OSError as exc:
                QMessageBox.warning(self, "Cannot save", str(exc))

    def render(self):
        s = self.session
        self.export.setEnabled(bool(s.samples))
        self.stats.setText(
            f"Received   {s.total:,}      /      Buffered   {len(s.samples):,}"
        )
        self.bad.setText(f"Rejected   {s.rejected:,}")
        if self.frozen:
            return
        span = int(self.span.currentText().split()[0])
        window = []
        for r in reversed(s.samples):
            if s.samples[-1][1] - r[1] > span:
                break
            window.append(r)
        window.reverse()
        stride = max(1, (len(window) + 1799) // 1800)
        self.chart.points = window[::stride]
        if window and self.chart.points[-1] is not window[-1]:
            self.chart.points.append(window[-1])
        self.chart.labels, self.chart.span = s.names, span
        self.chart.update()
        for i, (panel, name, value, bounds) in enumerate(self.cards):
            panel.setVisible(i < len(s.names))
            if i < len(s.names):
                values = [r[i + 2] for r in window]
                name.setText(s.names[i])
                value.setText(fmt(values[-1]))
                bounds.setText(
                    f"Min   {fmt(min(values))}      /      Max   {fmt(max(values))}"
                )

    def closeEvent(self, event):
        self.stop()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = Window()
    window.show()
    if "--self-test" in sys.argv:
        window.toggle()
        window.clock.stop()
        for _ in range(15):
            window.poll()
        window.render()
        window.grab()
        window.stop()
        sys.exit(0 if len(window.session.samples) == 15 else 1)
    if "--demo" in sys.argv:
        window.toggle()
    sys.exit(app.exec())


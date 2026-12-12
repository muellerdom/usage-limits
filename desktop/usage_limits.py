"""Tray and settings for Windows and Linux."""
from pathlib import Path
import sys
import time

import providers as p

if __name__ == "__main__" and "--claude-status" in sys.argv:
    try:
        p.capture(sys.stdin.buffer)
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        pass
    sys.exit(0)

from PySide6.QtCore import Qt, QTimer, QThreadPool, Signal, QRunnable
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QFont
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QSpinBox, QSystemTrayIcon, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget, QHeaderView, QScrollArea,
)

RESOURCES = Path(__file__).resolve().parents[1] / "Resources"
LOGOS = {p.AGY: "antigravity", p.COMBINED: "antigravity", p.CODEX: "openai", p.CLAUDE: "claude"}
MODES = ["Off", "Always", "At or below"]


def show_percent(mode, value, threshold):
    return mode == "Always" or (mode == "At or below" and value is not None and value <= threshold + 1e-9)


def icon(name, value, text=None):
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    color = QColor("#91939c") if value is None else QColor.fromHsv(round(value * 1.25), 185, 225)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        if text:
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(0, 6, 64, 52, 12, 12)
            painter.setPen(Qt.black)
            font = QFont("Sans Serif")
            font.setBold(True)
            font.setPixelSize(23 if len(text) <= 3 else 18)
            painter.setFont(font)
            painter.drawText(pix.rect(), Qt.AlignCenter, text)
        else:
            if name in LOGOS:
                QSvgRenderer(str(RESOURCES / (LOGOS[name] + ".svg"))).render(painter)
            else:
                painter.setFont(QFont("Sans Serif", 34, QFont.Bold))
                painter.drawText(pix.rect(), Qt.AlignCenter, name[:1].upper())
            painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
            painter.fillRect(pix.rect(), QColor("#91939c"))
            painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
            painter.fillRect(0, 0, round((value or 0) * 0.64), 64, color)
            if name == p.COMBINED:
                painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
                painter.fillRect(46, 9, 18, 5, color)
                painter.fillRect(53, 2, 5, 19, color)
    return QIcon(pix)


class Fetch(QRunnable):
    def __init__(self, name, source, done):
        super().__init__()
        self.name, self.source, self.done = name, source, done

    def run(self):
        try:
            result = p.read(self.name, self.source)
        except Exception:
            # Never include CLI output, local paths or feed contents in messages.
            result = {}
        self.done.emit(self.name, self.source, result)


class Window(QWidget):
    fetched = Signal(str, object, object)

    def __init__(self, config=p.ROOT / "settings.json", start=True):
        super().__init__()
        self.config = config
        try:
            with config.open("rb") as f:
                saved = p.bounded(f, 1048576)
        except (OSError, ValueError):
            saved = {}
        self.sources = saved.get("feeds", {})
        names = [*p.BUILTINS, *self.sources]
        self.order = list(dict.fromkeys(n for n in saved.get("order", []) + names if n in names))
        self.enabled = set(saved.get("enabled", [p.AGY, p.CODEX, p.CLAUDE]))
        self.windows = saved.get("windows", {})
        self.limits, self.last, self.updated, self.trays = {}, {}, {}, {}
        self.busy = set()
        self.has_tray = start and QSystemTrayIcon.isSystemTrayAvailable()
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.fetched.connect(self.receive)
        self.setWindowTitle("Usage Limits")
        self.resize(625, 410)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Provider / limit", "Remaining", "Reset", "Checked"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setColumnWidth(2, 145)
        self.tabs.addTab(self.tree, "Overview")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.tabs.addTab(self.scroll, "Providers")
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.button(actions, "Add Provider…", self.add)
        self.button(actions, "Refresh", lambda: self.refresh(force=True))
        actions.addStretch()
        actions.addWidget(QLabel("Percentage"))
        self.mode = QComboBox()
        self.mode.addItems(MODES)
        self.mode.setCurrentText(saved.get("mode", "At or below"))
        self.threshold = QSpinBox()
        self.threshold.setRange(0, 100)
        self.threshold.setSuffix("%")
        self.threshold.setValue(saved.get("threshold", 20))
        self.mode.currentTextChanged.connect(self.save)
        self.threshold.valueChanged.connect(self.save)
        actions.addWidget(self.mode)
        actions.addWidget(self.threshold)
        self.notice = QLabel()
        self.notice.setAlignment(Qt.AlignRight)
        layout.addWidget(self.notice)
        self.reset = QTimer(self, singleShot=True)
        self.reset.timeout.connect(self.hint)
        self.hint()
        self.menu = QMenu(self)
        self.menu.addAction("Overview", lambda: self.open_tab(0))
        self.menu.addAction("Providers…", lambda: self.open_tab(1))
        self.menu.addAction("Refresh Usage", lambda: self.refresh(force=True))
        self.menu.addSeparator()
        self.menu.addAction("Quit Usage Limits", QApplication.quit)
        self.menu.aboutToShow.connect(lambda: self.refresh(opening=True))
        self.rows()
        self.paint_readings()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        if start:
            self.timer.start(5000)
            self.refresh()

    def hint(self):
        self.notice.setStyleSheet("color: palette(placeholder-text)")
        self.notice.setText("Changes are saved automatically")

    def save(self):
        self.reset.stop()
        try:
            p.store(self.config, dict(feeds=self.sources, order=self.order, enabled=sorted(self.enabled),
                                      windows=self.windows, mode=self.mode.currentText(),
                                      threshold=self.threshold.value()))
        except OSError:
            self.notice.setStyleSheet("color: #cf4949")
            self.notice.setText("Could not save settings")
        else:
            self.notice.setStyleSheet("color: #45b962")
            self.notice.setText("✓  Saved")
            self.reset.start(2000)
        self.paint_readings()

    @staticmethod
    def button(layout, text, callback, enabled=True):
        button = QPushButton(text)
        button.setEnabled(enabled)
        button.clicked.connect(lambda: callback())
        layout.addWidget(button)

    def rows(self):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        for i, name in enumerate(self.order):
            line = QHBoxLayout()
            layout.addLayout(line)
            check = QCheckBox(name.replace("&", "&&"))
            check.setChecked(name in self.enabled)
            check.toggled.connect(lambda on, n=name: self.toggle(n, on))
            line.addWidget(check)
            line.addStretch()
            if name in self.sources:
                self.button(line, "Remove…", lambda n=name: self.remove(n))
            window = QComboBox()
            window.addItems(["Weekly", "5 hours"])
            window.setCurrentIndex(int(self.windows.get(name) == "fiveHour"))
            window.currentIndexChanged.connect(lambda index, n=name: self.select(n, index))
            line.addWidget(window)
            self.button(line, "↑", lambda idx=i: self.move(idx, -1), i > 0)
            self.button(line, "↓", lambda idx=i: self.move(idx, 1), i + 1 < len(self.order))
        layout.addStretch()
        self.scroll.setWidget(panel)

    def select(self, name, index):
        self.windows[name] = ("weekly", "fiveHour")[index]
        self.save()

    def move(self, i, step):
        self.order[i], self.order[i+step] = self.order[i+step], self.order[i]
        self.rows()
        self.save()

    def toggle(self, name, on):
        if on:
            self.enabled.add(name)
            self.last.pop(self.source_name(name), None)
        else:
            self.enabled.discard(name)
        self.save()
        self.refresh()

    def remove(self, name):
        if QMessageBox.question(self, "Remove Provider", "Remove this provider and keep its source?") != QMessageBox.Yes:
            return
        self.enabled.discard(name)
        self.order.remove(name)
        for mapping in (self.sources, self.windows, self.limits, self.updated, self.last):
            mapping.pop(name, None)
        self.rows()
        self.save()

    def add(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add Provider")
        form = QFormLayout(dialog)
        name, source = QLineEdit(), QLineEdit()
        name.setMaxLength(32)
        source.setPlaceholderText("Local path or direct HTTPS URL")
        form.addRow("Name", name)
        form.addRow("Usage JSON", source)
        form.addRow(QLabel('Remaining percentages, e.g. {"weekly": 72, "fiveHour": 41}'))
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: source.setText(QFileDialog.getOpenFileName(dialog, "Usage JSON", "", "*.json")[0]))
        form.addRow(browse)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        while dialog.exec():
            title, path = name.text().strip(), source.text().strip()
            try:
                if not title or not title.isprintable() or title.casefold() in {n.casefold() for n in self.order}:
                    raise ValueError("Choose a unique provider name")
                p.validate_source(path)
            except ValueError as error:
                QMessageBox.warning(self, "Check provider", str(error))
                continue
            self.sources[title] = path
            self.order.append(title)
            self.toggle(title, True)
            self.rows()
            break

    @staticmethod
    def source_name(name):
        return p.AGY if name == p.COMBINED else name

    def refresh(self, force=False, opening=False):
        now = time.time()
        for name in {self.source_name(n) for n in self.enabled}:
            interval = 15 if opening else 30 if name == p.CLAUDE else 60
            age = now - self.last.get(name, 0)
            if name in self.busy or (not force and 0 <= age < interval - 0.5):
                continue
            self.busy.add(name)
            self.last[name] = now
            self.pool.start(Fetch(name, self.sources.get(name), self.fetched))
        self.paint_readings()

    def receive(self, name, source, result):
        self.busy.discard(name)
        if source != self.sources.get(name):
            self.last.pop(name, None)
            return
        for key in ([p.AGY, p.COMBINED] if name == p.AGY else [name]):
            self.limits[key] = result.get(key, [])
            self.updated[key] = time.strftime("%H:%M:%S")
        self.paint_readings()

    def tray(self, key, image, tip):
        if key not in self.trays:
            tray = QSystemTrayIcon(self)
            tray.setContextMenu(self.menu)
            tray.activated.connect(self.activate)
            self.trays[key] = tray
        tray = self.trays[key]
        tray.setIcon(image)
        tray.setToolTip(tip)
        tray.show()

    def activate(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.open_tab(0)

    def paint_readings(self):
        self.threshold.setVisible(self.mode.currentText() == "At or below")
        self.tree.clear()
        wanted = set()
        for name in self.order:
            if name not in self.enabled:
                continue
            limits = self.limits.get(name, [])
            window = self.windows.get(name, "weekly")
            value = min((v for limit in limits if limit.window == window
                         and (v := limit.value()) is not None), default=None)
            label = p.percentage(value)
            image = icon(name, value)
            checked = "Refreshing…" if self.source_name(name) in self.busy else self.updated.get(name, "")
            row = QTreeWidgetItem(self.tree, [name, label, p.WINDOWS[window], checked])
            row.setIcon(0, image)
            for limit in limits:
                title = (limit.pool + " " + p.WINDOWS[limit.window]).strip()
                QTreeWidgetItem(row, [title, p.percentage(limit.value()), limit.countdown()])
            if not limits and checked != "Refreshing…":
                QTreeWidgetItem(row, ["Unavailable"])
            row.setExpanded(True)
            if self.has_tray:
                tip = f"{name} · {p.WINDOWS[window]} · {label}"
                self.tray((name, False), image, tip)
                wanted.add((name, False))
                if show_percent(self.mode.currentText(), value, self.threshold.value()):
                    self.tray((name, True), icon(name, value, label), tip)
                    wanted.add((name, True))
        if not self.enabled:
            QTreeWidgetItem(self.tree, ["Enable a provider in Providers"])
            if self.has_tray:
                self.tray(None, icon("Usage", None), "Usage Limits")
                wanted.add(None)
        for key in self.trays.keys() - wanted:
            tray = self.trays.pop(key)
            tray.hide()
            tray.deleteLater()

    def open_tab(self, index):
        self.tabs.setCurrentIndex(index)
        self.refresh(opening=True)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event):
        if self.has_tray and event.spontaneous():
            self.hide()
            event.ignore()
        else:
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Usage Limits")
    window = Window()
    app.setQuitOnLastWindowClosed(not window.has_tray)
    window.show()
    sys.exit(app.exec())

"""Tray and settings for Windows and Linux."""
import base64
import os
from pathlib import Path
import sys
import tempfile
import time

import providers as p
try:
    from linux_panel import StatusPanel
except ImportError:
    StatusPanel = None

if __name__ == "__main__" and "--claude-status" in sys.argv:
    try:
        p.capture(sys.stdin.buffer)
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        pass
    sys.exit(0)


def install_desktop_entry(applications_dir=None, executable=None):
    """Install a Linux .desktop launcher so Usage Limits appears in desktop search."""
    if applications_dir is None:
        data_home = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local/share"))
        applications_dir = data_home / "applications"
    applications_dir = Path(applications_dir)
    applications_dir.mkdir(parents=True, exist_ok=True)
    script = Path(__file__).resolve()
    # Resolving the venv symlink would launch system Python without the app's packages.
    python_bin = Path(executable or sys.executable).absolute()
    icon_path = (script.parents[1] / "Resources/usage-limits.svg").resolve()
    entry = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Usage Limits\n"
        "Comment=Check remaining AI usage quotas in the top bar\n"
        f'Exec="{python_bin}" "{script}"\n'
        f"Icon={icon_path}\n"
        "Terminal=false\n"
        "Categories=Utility;\n"
        "Keywords=quota;usage;limits;codex;claude;antigravity;ai;\n"
        "StartupWMClass=usage-limits\n"
    )
    target = applications_dir / "usage-limits.desktop"
    target.write_text(entry, encoding="utf-8")
    return target


if __name__ == "__main__" and "--install-desktop" in sys.argv:
    print(install_desktop_entry())
    sys.exit(0)

from PySide6.QtCore import Qt, QTimer, QThreadPool, Signal, QRunnable, QBuffer, QByteArray, QIODevice, QRectF
from PySide6.QtGui import QAction, QIcon, QPixmap, QPainter, QColor, QFont, QFontMetrics, QPen, QCursor
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton,
    QSpinBox, QSystemTrayIcon, QTabWidget, QProgressBar,
    QVBoxLayout, QWidget, QScrollArea, QStackedLayout,
)

RESOURCES = Path(__file__).resolve().parents[1] / "Resources"
LOGOS = {p.AGY: "antigravity", p.COMBINED: "antigravity", p.CODEX: "openai", p.CLAUDE: "claude"}
MODES = ["Off", "Always", "At or below"]


def show_percent(mode, value, threshold):
    return mode == "Always" or (mode == "At or below" and value is not None and value <= threshold + 1e-9)


def logo_pixmap(name, value, size=64):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    color = QColor("#91939c") if value is None else QColor.fromHsv(round(value * 1.25), 185, 225)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        if name in LOGOS:
            QSvgRenderer(str(RESOURCES / (LOGOS[name] + ".svg"))).render(painter)
        else:
            painter.setFont(QFont("Sans Serif", round(size * 0.53), QFont.Bold))
            painter.drawText(pix.rect(), Qt.AlignCenter, name[:1].upper())
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(pix.rect(), QColor("#91939c"))
        painter.setCompositionMode(QPainter.CompositionMode_SourceAtop)
        painter.fillRect(0, 0, round((value or 0) * size / 100), size, color)
        if name == p.COMBINED:
            painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
            scale = size / 64
            painter.fillRect(round(46 * scale), round(9 * scale), round(18 * scale), max(2, round(5 * scale)), color)
            painter.fillRect(round(53 * scale), round(2 * scale), max(2, round(5 * scale)), round(19 * scale), color)
    return pix


def icon(name, value, text=None):
    if not text:
        return QIcon(logo_pixmap(name, value, 64))
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    color = QColor("#91939c") if value is None else QColor.fromHsv(round(value * 1.25), 185, 225)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(color)
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(0, 6, 64, 52, 12, 12)
        painter.setPen(Qt.black)
        font = QFont("Sans Serif")
        font.setBold(True)
        font.setPixelSize(23 if len(text) <= 3 else 18)
        painter.setFont(font)
        painter.drawText(pix.rect(), Qt.AlignCenter, text)
    return QIcon(pix)


def pixmap_png(pix):
    raw = QByteArray()
    buf = QBuffer(raw)
    buf.open(QIODevice.WriteOnly)
    pix.save(buf, "PNG")
    return bytes(raw)


def ring_pixmap(value, size=32):
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    pad = size * 0.16
    rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)
    stroke = max(2.0, size * 0.125)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(145, 147, 156, 90), stroke, Qt.SolidLine, Qt.RoundCap))
        painter.drawEllipse(rect)
        if value is not None and value > 0:
            color = QColor.fromHsv(round(value * 1.25), 185, 225)
            painter.setPen(QPen(color, stroke, Qt.SolidLine, Qt.RoundCap))
            painter.drawArc(rect, 90 * 16, -round(value * 3.6 * 16))
    return pix


def ring_icon(value):
    return QIcon(ring_pixmap(value, 32))


def waybar_groups(items):
    """Waybar caps each tray item at four times its height."""
    groups = []
    for item in items:
        if not groups or item[2] or groups[-1][-1][2] or len(groups[-1]) == 3:
            groups.append([])
        groups[-1].append(item)
    return groups or [[]]


def panel_strip(items, path, gap=10):
    """Render all enabled providers into one HiDPI top-bar strip SVG for the panel."""
    scale = 2
    height = 18
    label_gap = 4
    font = QFont("Sans Serif")
    font.setBold(True)
    font.setPixelSize(12 * scale)
    metrics = QFontMetrics(font)
    parts = []
    total_w = 0
    for index, (name, value, label) in enumerate(items):
        if index:
            total_w += gap
        x = total_w
        total_w += height
        text_x = None
        if label:
            text_x = total_w + label_gap
            text_w = (metrics.horizontalAdvance(label) + scale - 1) // scale
            total_w = text_x + text_w
        parts.append((name, value, label, x, text_x))
    width = max(height, total_w)
    pix = QPixmap(width * scale, height * scale)
    pix.fill(Qt.transparent)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setFont(font)
        painter.setPen(QColor("#f2f2f2"))
        for name, value, label, x, text_x in parts:
            painter.drawPixmap(x * scale, 0, logo_pixmap(name, value, height * scale))
            if label and text_x is not None:
                painter.drawText(
                    QRectF(text_x * scale, 0, (width - text_x) * scale, height * scale),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    label,
                )
    encoded = base64.b64encode(pixmap_png(pix)).decode("ascii")
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<image width="{width}" height="{height}" href="data:image/png;base64,{encoded}"/>'
        f"</svg>"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(svg, encoding="utf-8")
    return path


class TrayFlyout(QDialog):
    """Windows Quick Settings-style panel, independent of the settings window."""

    def __init__(self, owner):
        super().__init__(owner, Qt.Popup | Qt.FramelessWindowHint)
        self.owner = owner
        self.setWindowTitle("Usage Limits")
        self.setAttribute(Qt.WA_TranslucentBackground)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        surface = QFrame()
        surface.setObjectName("surface")
        outer.addWidget(surface)
        layout = QVBoxLayout(surface)
        layout.setContentsMargins(1, 1, 1, 1)
        layout.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll)
        footer = QFrame()
        footer.setObjectName("footer")
        actions = QHBoxLayout(footer)
        actions.setContentsMargins(20, 6, 12, 6)
        actions.addWidget(QLabel("Usage Limits"))
        actions.addStretch()
        for glyph, label, action in [
            ("\ue72c", "Refresh usage", lambda: owner.refresh(force=True)),
            ("\ue713", "Provider settings", self.settings),
        ]:
            button = owner.button(actions, glyph, action)
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setFixedSize(34, 34)
            button.setAutoDefault(False)
        layout.addWidget(footer)
        self.footer = footer

    def settings(self):
        self.hide()
        self.owner.open_tab(1)

    def show_for(self, name):
        self.selected = name
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        self.area = screen.availableGeometry().adjusted(12, 12, -12, -12)
        dark = self.palette().window().color().lightness() < 128
        bg, footer, tile, edge, track, muted = (
            ("#2c2c2c", "#252525", "#383838", "#494949", "#707070", "#d0d0d0") if dark else
            ("#f3f3f3", "#ebebeb", "#fdfdfd", "#dedede", "#cdcdcd", "#595959")
        )
        self.setStyleSheet(f"""
            QFrame#surface {{ background: {bg}; border: 1px solid {edge}; border-radius: 12px; }}
            QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QFrame#footer {{ background: {footer}; border-top: 1px solid {edge};
                border-bottom-left-radius: 11px; border-bottom-right-radius: 11px; }}
            QPushButton {{ border: 1px solid {edge}; border-radius: 5px; background: {tile};
                font: 600 16px "Segoe UI"; }}
            QFrame#footer QPushButton {{ background: transparent; border: 0;
                font: 16px "Segoe Fluent Icons"; }}
            QPushButton:hover, QFrame#footer QPushButton:hover {{ background: {edge}; }}
            QPushButton:checked {{ background: palette(highlight); color: palette(highlighted-text);
                border-color: palette(highlight); }}
            QPushButton:focus {{ border: 2px solid palette(window-text); }}
            QLabel#secondary {{ color: {muted}; font-size: 12px; }}
            QProgressBar {{ border: none; background: {track}; border-radius: 2px; }}
            QProgressBar::chunk {{ background: palette(highlight); border-radius: 2px; }}
        """)
        self.tiles = {}
        body = QWidget()
        content = QVBoxLayout(body)
        content.setContentsMargins(18, 20, 18, 18)
        content.setSpacing(16)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        content.addLayout(grid)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        for provider in self.owner.order:
            if provider not in self.owner.enabled:
                continue
            row, col = divmod(len(self.tiles), 3)
            button = QPushButton()
            button.setCheckable(True)
            button.setAutoDefault(False)
            button.setFixedHeight(46)
            button.clicked.connect(lambda _, n=provider: self.select(n))
            caption = QLabel()
            caption.setAlignment(Qt.AlignCenter)
            caption.setTextFormat(Qt.PlainText)
            caption.setText(caption.fontMetrics().elidedText(provider, Qt.ElideRight, 92))
            caption.setToolTip(provider)
            grid.addWidget(button, 2 * row, col)
            grid.addWidget(caption, 2 * row + 1, col)
            self.tiles[provider] = button
        # All pages contribute to the size hint, even when not selected.
        self.details = QStackedLayout()
        content.addLayout(self.details)
        content.addStretch()
        self.scroll.setWidget(body)
        self.update_values()
        self.show()
        self.raise_()

    def select(self, name):
        self.selected = name
        for provider, button in self.tiles.items():
            button.setChecked(provider == name)
        self.details.setCurrentWidget(self.pages[name])

    def update_values(self):
        w = self.owner
        for name, button in self.tiles.items():
            window, value = w.tray_value(name)
            button.setText(p.percentage(value))
            tip = f"{name} · {p.WINDOWS[window]} · {button.text()} remaining"
            button.setToolTip(tip)
            button.setAccessibleName(tip)
        while self.details.count():
            self.details.takeAt(0).widget().deleteLater()
        self.pages = {name: self.detail_page(name) for name in self.tiles or [None]}
        for page in self.pages.values():
            self.details.addWidget(page)
        self.select(self.selected)
        body = self.scroll.widget()
        body.layout().activate()
        height = body.sizeHint().height() + self.footer.sizeHint().height() + 8
        self.setFixedSize(min(360, self.area.width()), min(height, 480, self.area.height()))
        self.move(self.area.right() - self.width() + 1, self.area.bottom() - self.height() + 1)

    def detail_page(self, name):
        w = self.owner
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignTop)
        limits = w.limits.get(name, [])
        if not limits:
            message = "Refreshing…" if w.source_name(name) in w.busy else "Usage unavailable"
            layout.addWidget(QLabel(message if name else "Enable a provider in settings"))
        for limit in limits:
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 3, 0, 0)
            title = (limit.pool + " " + p.WINDOWS[limit.window]).strip()
            label = QLabel()
            label.setTextFormat(Qt.PlainText)
            label.setText(label.fontMetrics().elidedText(title, Qt.ElideRight, 125))
            label.setToolTip(title)
            row.addWidget(label, 1)
            reset = QLabel(limit.countdown())
            reset.setObjectName("secondary")
            row.addWidget(reset)
            row.addSpacing(8)
            value = limit.value()
            row.addWidget(QLabel(p.percentage(value)))
            layout.addWidget(line)
            bar = QProgressBar()
            bar.setAccessibleName(title + " remaining")
            bar.setRange(0, 1000)
            bar.setValue(round((value or 0) * 10))
            bar.setTextVisible(False)
            bar.setFixedHeight(4)
            layout.addWidget(bar)
        return page


class Fetch(QRunnable):
    def __init__(self, name, source, done):
        super().__init__()
        self.name, self.source, self.done = name, source, done

    def run(self):
        try:
            result = p.read(self.name, self.source)
        except Exception:
            result = {}
        self.done.emit(self.name, self.source, result)


class Window(QWidget):
    fetched = Signal(str, object, object)

    def __init__(self, config=p.ROOT / "settings.json", start=True):
        super().__init__()
        self.config = config
        try:
            with config.open("rb") as f:
                saved = p.read_json_object(f, p.MAX_CLI_BYTES)
        except (OSError, ValueError):
            saved = {}
        self.sources = saved.get("feeds", {})
        names = [*p.BUILTINS, *self.sources]
        self.order = list(dict.fromkeys(n for n in saved.get("order", []) + names if n in names))
        self.enabled = set(saved.get("enabled", [p.AGY, p.CODEX, p.CLAUDE]))
        self.windows = saved.get("windows", {})
        self.limits = {}
        self.last = {}
        self.updated = {}
        self.trays = {}
        self.busy = set()
        self.has_tray = start and QSystemTrayIcon.isSystemTrayAvailable()
        self.flyout = TrayFlyout(self) if self.has_tray and sys.platform == "win32" else None
        self.panel_menu = sys.platform.startswith("linux") and self.has_tray
        desktops = os.environ.get("XDG_CURRENT_DESKTOP", "").lower().split(":")
        self.waybar = "hyprland" in desktops or (not any(desktops) and bool(os.getenv("HYPRLAND_INSTANCE_SIGNATURE")))
        self.panels = []
        self.panel_icon_dir = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "usage-limits"
        self.panel_icon_seq = 0
        self.panel_icons = {}
        if self.panel_menu and StatusPanel is not None and ("gnome" in desktops or self.waybar):
            self.resize_panels(1)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(4)
        self.fetched.connect(self.receive)
        self.setWindowIcon(QIcon(str(RESOURCES / "usage-limits.svg")))
        self.setWindowTitle("Usage Limits")
        self.resize(410, 560)
        self.setMinimumSize(340, 320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 12)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        overview = QWidget()
        overview_layout = QVBoxLayout(overview)
        overview_layout.setContentsMargins(4, 14, 4, 4)
        heading = QHBoxLayout()
        title = QLabel("Usage overview")
        title.setStyleSheet("font-size: 19px; font-weight: 700;")
        heading.addWidget(title)
        heading.addStretch()
        self.button(heading, "Refresh", lambda: self.refresh(force=True))
        overview_layout.addLayout(heading)
        subtitle = QLabel("Remaining allowance")
        subtitle.setStyleSheet("color: palette(placeholder-text);")
        overview_layout.addWidget(subtitle)
        self.overview_scroll = QScrollArea()
        self.overview_scroll.setWidgetResizable(True)
        self.overview_scroll.setFrameShape(QScrollArea.NoFrame)
        overview_layout.addWidget(self.overview_scroll)
        self.tabs.addTab(overview, "Overview")
        settings = QWidget()
        settings_layout = QVBoxLayout(settings)
        settings_layout.setContentsMargins(4, 14, 4, 4)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        settings_layout.addWidget(self.scroll)
        self.tabs.addTab(settings, "Providers")
        if self.flyout or self.panel_menu:
            self.setWindowTitle("Usage Limits" if self.panel_menu else "Usage Limits · Providers")
            self.tabs.setCurrentWidget(settings)
            self.tabs.setTabVisible(0, False)
            self.tabs.tabBar().hide()
        actions = QHBoxLayout()
        settings_layout.addLayout(actions)
        self.button(actions, "Add Provider…", self.add)
        actions.addStretch()
        self.mode = None
        if sys.platform != "win32":
            percentage = QHBoxLayout()
            settings_layout.addLayout(percentage)
            percentage.addWidget(QLabel("Tray percentage"))
            percentage.addStretch()
            self.mode = QComboBox()
            self.mode.addItems(MODES)
            self.mode.setCurrentText(saved.get("mode", "At or below"))
            self.threshold = QSpinBox()
            self.threshold.setRange(0, 100)
            self.threshold.setSuffix("%")
            self.threshold.setValue(saved.get("threshold", 20))
            self.mode.currentTextChanged.connect(self.save)
            self.threshold.valueChanged.connect(self.save)
            percentage.addWidget(self.mode)
            percentage.addWidget(self.threshold)
        self.notice = QLabel()
        self.notice.setAlignment(Qt.AlignRight)
        settings_layout.addWidget(self.notice)
        self.reset = QTimer(self, singleShot=True)
        self.reset.timeout.connect(self.hint)
        self.hint()
        self.menu = QMenu(self)
        self.panel_rows = []
        if self.panel_menu:
            self.panel_end = self.menu.addSeparator()
            self.menu.addAction("Refresh Usage", lambda: self.refresh(force=True))
            self.menu.addAction("Add Provider…", self.add)
            self.menu.addAction("Settings…", lambda: self.open_tab(1))
        else:
            if not self.flyout:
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
        settings = dict(feeds=self.sources, order=self.order, enabled=sorted(self.enabled),
                        windows=self.windows)
        if self.mode is not None:
            settings.update(mode=self.mode.currentText(), threshold=self.threshold.value())
        try:
            p.store(self.config, settings)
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
        return button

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
            self.button(line, "↑", lambda idx=i: self.move(idx, -1), i > 0).setFixedWidth(30)
            self.button(line, "↓", lambda idx=i: self.move(idx, 1), i + 1 < len(self.order)).setFixedWidth(30)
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
        def choose_file():
            path, _ = QFileDialog.getOpenFileName(dialog, "Usage JSON", "", "*.json")
            if path:
                source.setText(path)

        browse.clicked.connect(choose_file)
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
            interval = 30 if name == p.CLAUDE else 60
            age = now - self.last.get(name, 0)
            if name in self.busy or (not force and 0 <= age < (15 if opening else interval) - 0.5):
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
            tray.activated.connect(lambda reason: self.activate(reason, key))
            self.trays[key] = tray
        tray = self.trays[key]
        tray.setIcon(image)
        tray.setToolTip(tip)
        tray.show()

    def activate(self, reason, key):
        if reason != QSystemTrayIcon.Trigger:
            return
        if self.panel_menu:
            self.menu.popup(QCursor.pos())
        elif self.flyout is None:
            self.open_tab(0)
        else:
            self.refresh(opening=True)
            self.flyout.show_for(key[0] if key else None)

    def tray_value(self, name):
        window = self.windows.get(name, "weekly")
        value = min((v for limit in self.limits.get(name, []) if limit.window == window
                     and (v := limit.value()) is not None), default=None)
        return window, value

    def resize_panels(self, count):
        while len(self.panels) > count:
            self.panels.pop().close()
            self.remove_panel_icon(len(self.panels))
        while len(self.panels) < count:
            try:
                panel = StatusPanel(on_open=lambda: self.refresh(opening=True), index=len(self.panels))
            except Exception as error:
                print(f"Using Qt tray icons: {error}", file=sys.stderr)
                self.cleanup_panel()
                return
            self.panels.append(panel)

    def remove_panel_icon(self, index):
        if index in self.panel_icons:
            _, path = self.panel_icons.pop(index)
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def cleanup_panel(self):
        self.resize_panels(0)

    def make_panel_svg(self, index, items):
        if not items:
            self.remove_panel_icon(index)
            return RESOURCES / "usage-limits.svg"
        key = tuple((name, None if value is None else round(value, 1), label) for name, value, label in items)
        old_key, old_path = self.panel_icons.get(index, (None, None))
        if old_key == key and old_path.is_file():
            return old_path
        self.panel_icon_seq += 1
        path = self.panel_icon_dir / f"tray-{os.getpid()}-{self.panel_icon_seq}.svg"
        panel_strip(items, path, gap=6 if self.waybar else 10)
        self.remove_panel_icon(index)
        self.panel_icons[index] = (key, path)
        return path

    def panel_entries(self):
        entries = []
        for name in self.order:
            if name not in self.enabled:
                continue
            if entries:
                entries.append(("", None, None))
            value = self.tray_value(name)[1]
            entries.append((name, logo_pixmap(name, value, 16), None))
            limits = self.limits.get(name, [])
            if not limits:
                busy = self.source_name(name) in self.busy
                entries.append(("Refreshing…" if busy else "Usage unavailable", None, None))
            for limit in limits:
                title = (limit.pool + " " + p.WINDOWS[limit.window]).strip()
                reading = limit.value()
                remaining = p.percentage(reading) + " left" if reading is not None else ""
                text = "  ·  ".join(filter(None, (title, remaining, limit.countdown())))
                entries.append((text, ring_pixmap(reading, 16), None))
        if not entries:
            entries.append(("No providers enabled", None, None))
        return entries

    def update_panel_menu(self):
        # GNOME exports ordinary actions over D-Bus. Keep them stable during refresh.
        rows = self.panel_entries()
        while len(self.panel_rows) > len(rows):
            action = self.panel_rows.pop()
            self.menu.removeAction(action)
            action.deleteLater()
        for index, (text, pix, _) in enumerate(rows):
            if index == len(self.panel_rows):
                action = QAction(self.menu)
                self.menu.insertAction(self.panel_end, action)
                self.panel_rows.append(action)
            action = self.panel_rows[index]
            action.setSeparator(not text)
            action.setText(text.replace("&", "&&"))
            if pix is not None:
                action.setIcon(QIcon(pix))
            elif not action.icon().isNull():
                action.setIcon(QIcon())

    def update_native_panels(self):
        items = []
        for name in self.order:
            if name not in self.enabled:
                continue
            _, value = self.tray_value(name)
            label = p.percentage(value)
            show = self.mode is not None and show_percent(self.mode.currentText(), value, self.threshold.value())
            items.append((name, value, label if show else None))
        groups = waybar_groups(items) if self.waybar else [items]
        self.resize_panels(len(groups))
        menu_items = []
        for text, pix, cb in self.panel_entries():
            if not text:
                menu_items.append({"separator": True})
            else:
                menu_items.append({
                    "separator": False,
                    "label": text,
                    "icon_png": pixmap_png(pix) if pix is not None else None,
                    "enabled": True,
                    "callback": cb,
                })
        menu_items.extend([
            {"separator": True},
            {"separator": False, "label": "Refresh Usage", "callback": lambda: self.refresh(force=True)},
            {"separator": False, "label": "Add Provider…", "callback": self.add},
            {"separator": False, "label": "Settings…", "icon_name": "preferences-system-symbolic",
             "callback": lambda: self.open_tab(1)},
            {"separator": True},
            {"separator": False, "label": "Quit Usage Limits", "callback": QApplication.quit},
        ])
        for index, panel in enumerate(self.panels):
            group = groups[index]
            title = "  ·  ".join(f"{name} {p.percentage(value)}" for name, value, _ in group)
            panel.update(self.make_panel_svg(index, group), title or "Usage Limits", menu_items)

    def paint_readings(self):
        if self.mode is not None:
            self.threshold.setVisible(self.mode.currentText() == "At or below")
        if not self.flyout and not self.panel_menu:
            self.paint_overview()
        if self.panel_menu:
            self.update_panel_menu()
        wanted = set()
        if self.panels:
            self.update_native_panels()
        if not self.panels:
            for name in self.order:
                if not self.has_tray or name not in self.enabled:
                    continue
                window, value = self.tray_value(name)
                label = p.percentage(value)
                image = icon(name, value)
                tip = f"{name} · {p.WINDOWS[window]} · {label}"
                self.tray((name, False), image, tip)
                wanted.add((name, False))
                if self.mode is not None and show_percent(self.mode.currentText(), value, self.threshold.value()):
                    self.tray((name, True), icon(name, value, label), tip)
                    wanted.add((name, True))
            if not self.enabled and self.has_tray:
                self.tray(None, self.windowIcon(), "Usage Limits")
                wanted.add(None)
        if self.flyout and self.flyout.isVisible():
            self.flyout.update_values()
        for key in self.trays.keys() - wanted:
            tray = self.trays.pop(key)
            tray.hide()
            tray.deleteLater()

    def paint_overview(self):
        panel = QWidget()
        cards = QVBoxLayout(panel)
        cards.setContentsMargins(0, 8, 0, 0)
        cards.setSpacing(10)
        for name in self.order:
            if name not in self.enabled:
                continue
            limits = self.limits.get(name, [])
            _, value = self.tray_value(name)
            image = icon(name, value)
            checked = "Refreshing…" if self.source_name(name) in self.busy else self.updated.get(name, "")
            card = QFrame()
            card.setObjectName("providerCard")
            card.setStyleSheet("QFrame#providerCard { background: palette(base); border: 1px solid palette(midlight); border-radius: 10px; }")
            content = QVBoxLayout(card)
            content.setContentsMargins(14, 10, 14, 10)
            content.setSpacing(5)
            header = QHBoxLayout()
            logo = QLabel()
            logo.setPixmap(image.pixmap(24, 24))
            header.addWidget(logo)
            provider = QLabel(name)
            provider.setStyleSheet("font-size: 15px; font-weight: 700;")
            header.addWidget(provider, 1)
            updated = QLabel(checked)
            updated.setStyleSheet("color: palette(placeholder-text); font-size: 11px;")
            header.addWidget(updated)
            content.addLayout(header)
            for limit in limits:
                reading = limit.value()
                line = QHBoxLayout()
                title = QLabel((limit.pool + " " + p.WINDOWS[limit.window]).strip())
                title.setStyleSheet("font-weight: 600;")
                line.addWidget(title)
                line.addStretch()
                countdown = limit.countdown()
                if countdown:
                    reset = QLabel(countdown)
                    reset.setStyleSheet("color: palette(placeholder-text); font-size: 11px;")
                    line.addWidget(reset)
                remaining = QLabel(p.percentage(reading) + " left")
                remaining.setStyleSheet("font-weight: 700;")
                line.addWidget(remaining)
                content.addLayout(line)
                bar = QProgressBar()
                bar.setAccessibleName(title.text() + " remaining")
                bar.setRange(0, 1000)
                bar.setValue(round(reading * 10) if reading is not None else 0)
                bar.setTextVisible(False)
                bar.setFixedHeight(6)
                color = QColor("#91939c") if reading is None else QColor.fromHsv(round(reading * 1.25), 185, 225)
                bar.setStyleSheet(f"QProgressBar {{ border: 0; border-radius: 3px; background: palette(midlight); }} QProgressBar::chunk {{ border-radius: 3px; background: {color.name()}; }}")
                content.addWidget(bar)
            if not limits:
                message = QLabel("Refreshing…" if checked == "Refreshing…" else "Usage unavailable")
                message.setStyleSheet("color: palette(placeholder-text);")
                content.addWidget(message)
            cards.addWidget(card)
        if not self.enabled:
            cards.addWidget(QLabel("Enable a provider in Providers"))
        cards.addStretch()
        self.overview_scroll.setWidget(panel)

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
            self.cleanup_panel()
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Usage Limits")
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("usage-limits")
    window = Window()
    app.aboutToQuit.connect(window.cleanup_panel)
    app.setQuitOnLastWindowClosed(not window.has_tray)
    if window.flyout and window.has_tray:
        window.flyout.show_for(next((n for n in window.order if n in window.enabled), None))
    elif not window.panel_menu:
        window.show()
    sys.exit(app.exec())

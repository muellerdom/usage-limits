import io
import os
import sys
from pathlib import Path
import tempfile
import time
import unittest
from xml.etree import ElementTree
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import providers as p
from usage_limits import QApplication, Window, icon, install_desktop_entry, show_percent, QSystemTrayIcon
from PySide6.QtWidgets import QLabel, QProgressBar


class Checks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication([])

    def test_threshold(self):
        for value, expected in [(20, True), (20.01, False), (0, True), (None, False)]:
            self.assertEqual(show_percent("At or below", value, 20), expected)
        self.assertFalse(show_percent("Off", 0, 20))
        self.assertTrue(show_percent("Always", 99, 20))
        self.assertIsNone(p.Limit("weekly", 42, 1).value())
        self.assertFalse(icon(p.COMBINED, 50).isNull())
        self.assertFalse(icon(p.CODEX, 20, "20%").isNull())

    def test_feed_and_claude(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "quota.json"
            p.capture(io.BytesIO(b'{"private":"discard","rate_limits":{"five_hour":{"used_percentage":87}}}'), path)
            self.assertNotIn("private", path.read_text())
            self.assertEqual(p.feed(str(path))[0].value(), 13)
            for data in ['{"weekly":true}', '{"weekly":101}', '{}', '[]', ' ' * 65537]:
                path.write_text(data)
                with self.assertRaises(ValueError):
                    p.feed(str(path))

    def test_https(self):
        for url in ["http://example.org", "https://user@example.org", "https://example.org/?token=test"]:
            with self.assertRaises(ValueError):
                p.validate_source(url)
        with patch("providers.http.client.HTTPSConnection") as conn:
            reply = io.BytesIO(b'{"weekly":72}')
            reply.status = 200
            conn.return_value.getresponse.return_value = reply
            self.assertEqual(p.feed("https://example.org/quota")[0].left, 72)
            reply.status = 302
            with self.assertRaises(ValueError):
                p.feed("https://example.org/quota")

    def test_builtins(self):
        data = {"command": {"data": {"groups": [
            {"name": name, "buckets": [{"window": "weekly", "remaining_fraction": fraction}]}
            for name, fraction in [("Claude", 0), ("Gemini Models", 0.04)]]}}}
        limits = p.antigravity(data)
        self.assertEqual(limits[p.AGY][0].left, 4)
        self.assertEqual(limits[p.COMBINED][0].left, 0)
        rpc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(
            b'{"id":1,"result":{}}\n{"id":2,"result":{"rateLimits":{"primary":{"usedPercent":87,"windowDurationMins":300}}}}\n'))
        self.assertEqual(p.codex(rpc)[p.CODEX][0].left, 13)
        self.assertIn(b"account/rateLimits/read", rpc.stdin.getvalue())

    def test_windows_flyout(self):
        with tempfile.TemporaryDirectory() as d:
            p.store(Path(d) / "settings.json", {"mode": "Always", "threshold": 100})
            with patch("usage_limits.sys.platform", "win32"), patch.object(
                    QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), patch.object(
                    Window, "refresh"), patch.object(Window, "tray"):
                w = Window(Path(d) / "settings.json")
            w.timer.stop()
            self.assertIsNone(w.mode)
            self.assertFalse(w.tabs.isTabVisible(0))
            self.assertNotIn("Overview", [action.text() for action in w.menu.actions()])
            with patch.object(w, "tray") as tray:
                w.paint_readings()
                self.assertEqual(tray.call_count, len(w.enabled))
                tray.reset_mock()
                w.limits[p.CODEX] = [p.Limit("weekly", 54)]
                w.paint_readings()
                calls = {call.args[0]: call.args[1] for call in tray.call_args_list}
                self.assertEqual(set(calls), {(name, False) for name in w.enabled})
                self.assertEqual(calls[p.CODEX, False].pixmap(64).toImage(),
                                 icon(p.CODEX, 54).pixmap(64).toImage())
            w.has_tray = False
            w.limits[p.CODEX] = [p.Limit("weekly", 54), p.Limit("fiveHour", 81)]
            w.windows[p.CODEX] = "fiveHour"
            panel = w.flyout
            with patch.object(w, "refresh"):
                w.activate(QSystemTrayIcon.Trigger, (p.CODEX, False))
                self.app.processEvents()
                self.assertTrue(panel.isVisible())
                self.assertFalse(w.isVisible())
                self.assertTrue(panel.area.contains(panel.geometry()))
                self.assertEqual(panel.tiles[p.CODEX].text(), "81%")
                size = panel.size()
                for name in [p.AGY, p.CODEX, p.CLAUDE, p.CODEX, p.CODEX]:
                    panel.tiles[name].click()
                    self.app.processEvents()
                    self.assertEqual(panel.size(), size)
                    self.assertEqual(panel.scroll.verticalScrollBar().maximum(), 0)
                    self.assertIs(panel.details.currentWidget(), panel.pages[name])
                self.assertEqual(len(panel.pages[p.CODEX].findChildren(QProgressBar)), 2)
                panel.tiles[p.AGY].click()
                self.assertEqual(panel.selected, p.AGY)
                self.assertEqual(panel.details.currentWidget().layout().count(), 1)
                w.receive(p.AGY, None, {p.AGY: [p.Limit("weekly", 0)]})
                self.assertEqual(panel.tiles[p.AGY].text(), "0%")
                self.assertEqual(panel.details.currentWidget().layout().count(), 2)
                panel.settings()
                self.assertFalse(panel.isVisible())
                self.assertEqual(w.tabs.currentIndex(), 1)
                w.enabled.clear()
                w.activate(QSystemTrayIcon.Trigger, None)
                self.assertFalse(panel.tiles)
                panel.reject()
                w.close()

    def test_desktop_launcher_preserves_venv(self):
        if os.name == "nt":
            self.skipTest("Linux launcher")
        with tempfile.TemporaryDirectory() as d:
            python = Path(d) / "my venv" / "bin" / "python"
            python.parent.mkdir(parents=True)
            python.symlink_to(sys.executable)
            entry = install_desktop_entry(d, python)
            self.assertIn(f'Exec="{python}" ', entry.read_text(encoding="utf-8"))

    @unittest.skipUnless(sys.platform == "linux" and os.getenv("DBUS_SESSION_BUS_ADDRESS"),
                         "requires a Linux session bus")
    def test_waybar_dbus_items(self):
        from linux_panel import Gio, StatusPanel
        if not Gio:
            self.skipTest("requires PyGObject")
        first = StatusPanel()
        self.addCleanup(first.close)
        second = StatusPanel(index=1)
        self.addCleanup(second.close)
        self.assertNotEqual(first.bus.get_unique_name(), second.bus.get_unique_name())
        second.update("/tmp/test.svg", "Codex 54%", [{"label": "Settings…", "separator": False}])
        self.assertEqual(second._sni_prop(None, None, None, None, "Id").unpack(), "usage-limits-1")
        self.assertEqual(len(second._node_variant(0, -1)[2]), 1)
        second.close()
        self.assertTrue(second.bus.is_closed())
        self.assertFalse(first.bus.is_closed())

    @patch("usage_limits.sys.platform", "linux")
    def test_waybar_panel(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(
                os.environ, {"XDG_CURRENT_DESKTOP": "Hyprland", "XDG_RUNTIME_DIR": d}), patch.object(
                QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), patch.object(
                Window, "refresh"), patch.object(Window, "tray") as tray, patch(
                "usage_limits.StatusPanel") as panel:
            w = Window(Path(d) / "settings.json")
            w.timer.stop()
            w.enabled = {p.AGY, p.CODEX, p.CLAUDE}
            w.mode.setCurrentText("Off")
            w.paint_readings()
            self.assertEqual(len(w.panels), 1)
            path, title, menu = panel.return_value.update.call_args.args
            self.assertEqual(int(ElementTree.parse(path).getroot().get("width")), 66)
            self.assertIn("Settings…", [item.get("label") for item in menu])
            w.limits[p.CODEX] = [p.Limit("weekly", 100)]
            w.mode.setCurrentText("Always")
            self.assertEqual(len(w.panels), 3)
            for _, path in w.panel_icons.values():
                svg = ElementTree.parse(path).getroot()
                self.assertLessEqual(int(svg.get("width")), 4 * int(svg.get("height")))
            w.mode.setCurrentText("Off")
            self.assertEqual(len(w.panels), 1)
            self.assertEqual(len(w.panel_icons), 1)
            tray.assert_not_called()
            w.close()
            self.assertFalse(w.panel_icons)

    @patch("usage_limits.sys.platform", "linux")
    def test_gnome_panel(self):
        for desktop in ("GNOME", "ubuntu:GNOME"):
            with self.subTest(desktop=desktop), tempfile.TemporaryDirectory() as d, patch.dict(
                    os.environ, {"XDG_CURRENT_DESKTOP": desktop, "XDG_RUNTIME_DIR": d}), patch.object(
                    QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), patch.object(
                    Window, "refresh"), patch.object(Window, "tray") as tray, patch(
                    "usage_limits.StatusPanel") as panel:
                w = Window(Path(d) / "settings.json")
                w.timer.stop()
                w.limits[p.CODEX] = [p.Limit("weekly", 13)]
                w.paint_readings()
                tray.assert_not_called()
                path, title, menu = panel.return_value.update.call_args.args
                self.assertTrue(path.is_file())
                self.assertIn("Codex 13%", title)
                self.assertIn("Settings…", [item.get("label") for item in menu])
                w.close()
                self.assertFalse(path.exists())

    @patch("usage_limits.sys.platform", "linux")
    @patch.dict(os.environ, {"XDG_CURRENT_DESKTOP": "KDE"})
    def test_linux_panel(self):
        with tempfile.TemporaryDirectory() as d, patch.object(
                QSystemTrayIcon, "isSystemTrayAvailable", return_value=True), patch.object(
                Window, "refresh"), patch.object(Window, "tray") as tray:
            w = Window(Path(d) / "settings.json")
            w.timer.stop()
            self.assertFalse(w.tabs.isTabVisible(0))
            self.assertEqual(w.tabs.currentIndex(), 1)
            tray.reset_mock()
            w.enabled = {p.CODEX}
            w.limits[p.CODEX] = [p.Limit("weekly", 54, time.time() + 3600),
                                 p.Limit("fiveHour", 81)]
            w.paint_readings()
            tray.assert_called_once()
            self.assertEqual(tray.call_args.args[0], (p.CODEX, False))
            header, weekly, short = w.panel_rows
            self.assertEqual(header.text(), p.CODEX)
            self.assertFalse(header.icon().isNull())
            self.assertFalse(weekly.icon().isNull())
            self.assertIn("54% left  ·  Resets in", weekly.text())
            self.assertIn("5 hours  ·  81% left", short.text())
            with patch.object(w.menu, "popup") as popup:
                w.activate(QSystemTrayIcon.Trigger, (p.CODEX, False))
                popup.assert_called_once()
            w.limits.clear()
            w.paint_readings()
            self.assertEqual(weekly.text(), "Usage unavailable")
            self.assertTrue(weekly.icon().isNull())
            self.assertNotIn(short, w.menu.actions())
            w.enabled.clear()
            w.paint_readings()
            self.assertEqual(header.text(), "No providers enabled")
            self.assertTrue(header.icon().isNull())
            desktop_file = install_desktop_entry(Path(d), "/usr/bin/python3")
            content = desktop_file.read_text(encoding="utf-8")
            self.assertIn("Name=Usage Limits", content)
            self.assertIn("usage-limits.svg", content)
            self.assertIn("Keywords=", content)
            w.close()

    @patch("usage_limits.sys.platform", "linux")
    def test_desktop(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d) / "settings.json"
            source = Path(__file__).resolve().parents[1] / "Resources/example.json"
            p.store(config, {"enabled": ["Sample"], "feeds": {"Sample": str(source)}})
            w = Window(config, start=False)
            self.assertFalse(w.windowIcon().pixmap(32).isNull())
            w.show()
            w.refresh()
            self.assertTrue(w.pool.waitForDone(3000))
            self.app.processEvents()
            labels = [label.text() for label in w.overview_scroll.widget().findChildren(QLabel)]
            self.assertIn("72% left", labels)
            self.assertIn("41% left", labels)
            self.assertEqual(len(w.overview_scroll.widget().findChildren(QProgressBar)), 2)
            w.select("Sample", 1)
            self.assertEqual(w.windows["Sample"], "fiveHour")
            w.tabs.setCurrentIndex(1)
            w.threshold.setValue(42)
            self.assertIn("Saved", w.notice.text())
            w.move(1, -1)
            w.refresh()
            self.assertFalse(w.busy)
            w.last["Sample"] = time.time() - 61
            w.refresh()
            self.assertTrue(w.busy)
            self.assertTrue(w.pool.waitForDone(3000))
            self.app.processEvents()
            copy = Window(config, start=False)
            self.assertEqual(copy.threshold.value(), 42)
            self.assertEqual(copy.order[0], p.COMBINED)
            self.assertEqual(copy.windows["Sample"], "fiveHour")
            w.close()
            copy.close()


if __name__ == "__main__":
    unittest.main()

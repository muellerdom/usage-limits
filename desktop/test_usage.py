import io
import os
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import providers as p
from usage_limits import QApplication, Window, icon, show_percent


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
            for data in ['{"weekly":true}', '{"weekly":101}', '{}', ' ' * 65537]:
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

    def test_desktop(self):
        with tempfile.TemporaryDirectory() as d:
            config = Path(d) / "settings.json"
            source = Path(__file__).resolve().parents[1] / "Resources/example.json"
            p.store(config, {"enabled": ["Sample"], "feeds": {"Sample": str(source)}})
            w = Window(config, start=False)
            w.show()
            w.refresh()
            self.assertTrue(w.pool.waitForDone(3000))
            self.app.processEvents()
            self.assertEqual(w.tree.topLevelItem(0).text(1), "72%")
            w.select("Sample", 1)
            self.assertEqual(w.tree.topLevelItem(0).text(1), "41%")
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

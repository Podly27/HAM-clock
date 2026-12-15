import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import clock


class ClockTests(unittest.TestCase):
    @patch("clock.subprocess.run")
    def test_confirm(self, run):
        view = Mock()
        clock.Clock.confirm(view, "close")
        view.close.assert_called_once()
        run.assert_not_called()
        for action in ("reboot", "poweroff"):
            run.reset_mock()
            clock.Clock.confirm(view, action)
            run.assert_called_once_with(["systemctl", action], check=True, timeout=30)

    @patch("clock.Thread")
    def test_manual_update(self, thread):
        view = Mock(installed=True, checking=False, timer="scheduled")
        view.check_updates.side_effect = lambda: clock.Clock.check_updates(view)
        clock.Clock.manual_update(view)
        clock.Clock.manual_update(view)
        view.root.after_cancel.assert_called_once_with("scheduled")
        thread.return_value.start.assert_called_once()
        view.dialog = False
        view.results.get_nowait.return_value = None
        clock.Clock.poll_update(view)
        self.assertFalse(view.checking)
        view.root.after.assert_called_with(3600000, view.check_updates)

    @patch("clock.subprocess.run")
    @patch("clock.urlopen")
    def test_download(self, fetch, run):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "clock.py"
            target.write_text("original")
            fetch.return_value = io.BytesIO(f"VERSION = {clock.VERSION}".encode())
            self.assertIsNone(clock.download_update(target))
            run.assert_not_called()
            data = b"VERSION = (999, 0, 0)"
            fetch.return_value = io.BytesIO(data)
            run.side_effect = OSError()
            with self.assertRaises(OSError):
                clock.download_update(target)
            self.assertEqual(list(target.parent.iterdir()), [target])
            run.side_effect = None
            fetch.return_value = io.BytesIO(data)
            candidate = clock.download_update(target)
            self.assertEqual(candidate.read_bytes(), data)
            self.assertEqual(target.read_text(), "original")


class LayoutTests(unittest.TestCase):
    def test_grid(self):
        for count in range(2, 9):
            tiles = list(clock.rectangles(count))
            self.assertEqual(len(tiles), count)
            self.assertAlmostEqual(sum(w * h for x, y, w, h in tiles), 800 * 360)
            for x, y, w, h in tiles:
                self.assertGreaterEqual(y, 120)
                self.assertLessEqual(y + h, 480)
                self.assertLessEqual(x + w, 800)

    def test_settings(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "layout.json"
            count, slots = clock.load_layout(config)
            self.assertEqual(count, 2)
            self.assertEqual([s[0] for s in slots[:2]], ["America/New_York", "UTC"])
            slots[7] = ["local", True, 4]
            with patch.object(clock, "CONFIG", config):
                clock.Clock.save(Mock(count=3, slots=slots))
            self.assertEqual(clock.load_layout(config), (3, slots))
            config.write_text("invalid")
            self.assertEqual(clock.load_layout(config)[0], 2)

    def test_offsets(self):
        for month, hour in ((1, 7), (7, 8)):
            now = clock.datetime(2026, month, 1, 12, tzinfo=clock.ZoneInfo("UTC"))
            self.assertEqual(clock.localize(now, "America/New_York").hour, hour)
            self.assertEqual(clock.localize(now, "UTC").hour, 12)
            self.assertEqual(clock.localize(now, "Asia/Kathmandu").minute, 45)


class BrightnessTests(unittest.TestCase):
    def test_schedule_and_restore(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            config = base / "brightness.json"
            device = base / "panel"
            device.mkdir()
            path = device / "brightness"
            path.write_text("197")
            (device / "max_brightness").write_text("255")
            light = clock.Backlight(base, config)
            light.apply(0)
            self.assertEqual(path.read_text(), "197")
            light.mode = 2
            light.day = 100
            light.night = 5
            light.boost = True
            light.save()
            light = clock.Backlight(base, config)
            for hour, expected in [(21, 255), (22, 13), (6, 13), (7, 255)]:
                light.apply(hour)
                self.assertEqual(int(path.read_text()), expected)
            light.boost_until = clock.monotonic() + 30
            light.apply(0)
            self.assertEqual(path.read_text(), "255")
            light.boost_until = 0
            light.apply(0)
            self.assertEqual(path.read_text(), "13")

    def test_no_device(self):
        with tempfile.TemporaryDirectory() as folder:
            light = clock.Backlight(Path(folder))
            light.apply(10)
            self.assertFalse(light.available)


class PaletteTests(unittest.TestCase):
    def test_colors(self):
        for i, (_, color) in enumerate(clock.COLORS):
            self.assertEqual(clock.resolve_color(i), color)
        for value in (True, -1, 6, "#xyz123", "white", None):
            self.assertIsNone(clock.resolve_color(value))
        self.assertEqual(clock.hsv_hex(1 / 3, 1, 0.5), "#008000")
        self.assertEqual(clock.hsv_hex(0.7, 0, 1), "#FFFFFF")
        self.assertEqual(clock.hsv_hex(0.1, 0.8, 0), "#000000")

    def test_mixed_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "layout.json"
            slots = [
                ["America/New_York", True, 0],
                ["UTC", True, "#008000"],
                ["Europe/London", True, 3],
            ]
            path.write_text(clock.json.dumps(dict(count=3, slots=slots)))
            count, loaded = clock.load_layout(path)
            self.assertEqual(count, 3)
            self.assertEqual(loaded[:3], slots)


class SkinTests(unittest.TestCase):
    def test_skin_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "skin.txt"
            view = Mock()
            self.assertIsNone(clock.load_skin(path))
            with patch.object(clock, "SKIN_CONFIG", path):
                for key in clock.SKINS:
                    self.assertTrue(clock.Clock.select_skin(view, key))
                    self.assertEqual(clock.load_skin(path), key)
                for key in (None, "unknown"):
                    clock.Clock.select_skin(view, key)
                    self.assertIsNone(clock.load_skin(path))

    def test_preview_navigation(self):
        keys = list(clock.SKINS)
        view = Mock(preview=keys[0])
        clock.Clock.browse(view, -1)
        self.assertEqual(view.preview, keys[-1])
        clock.Clock.browse(view, 1)
        self.assertEqual(view.preview, keys[0])
        clock.Clock.browse(view, None)
        self.assertNotEqual(view.preview, keys[0])


class CallsignTests(unittest.TestCase):
    def test_save_and_clear(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "callsign.txt"
            view = Mock(draft="OK1ABC/P")
            with patch.object(clock, "CALL_FILE", path):
                self.assertEqual(clock.load_callsign(path), "")
                clock.Clock.save_callsign(view)
                self.assertEqual(clock.load_callsign(path), "OK1ABC/P")
                view.draft = ""
                clock.Clock.save_callsign(view)
                self.assertEqual(clock.load_callsign(path), "")

    def test_length_and_backspace(self):
        view = Mock(draft="A" * clock.CALL_LIMIT)
        clock.Clock.type_call(view, "B")
        self.assertEqual(view.draft, "A" * clock.CALL_LIMIT)
        clock.Clock.type_call(view, "back")
        self.assertEqual(len(view.draft), clock.CALL_LIMIT - 1)

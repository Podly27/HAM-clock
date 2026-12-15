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
        view.root.destroy.assert_called_once()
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

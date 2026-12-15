import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import clock


class ClockTests(unittest.TestCase):
    @patch("clock.subprocess.run")
    @patch("clock.messagebox.askyesno")
    def test_power(self, confirm, run):
        view = Mock()
        for action in ("reboot", "poweroff"):
            run.reset_mock()
            confirm.return_value = False
            clock.Clock.power(view, action)
            run.assert_not_called()
            confirm.return_value = True
            clock.Clock.power(view, action)
            run.assert_called_once_with(["systemctl", action], check=True, timeout=30)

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

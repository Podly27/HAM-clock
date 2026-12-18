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

    @patch("clock.monotonic", return_value=60)
    def test_rotation(self, now):
        view = Mock(rotating=True, screen="home", skin="zulu", page_start=1)
        view.random_skin.return_value = "solar"
        clock.Clock.rotate_if_due(view)
        self.assertEqual(view.skin, "zulu")
        now.return_value = 61
        view.screen = "menu"
        clock.Clock.rotate_if_due(view)
        view.random_skin.assert_not_called()
        view.screen = "home"
        clock.Clock.rotate_if_due(view)
        clock.Clock.rotate_if_due(view)
        view.random_skin.assert_called_once_with("zulu")
        self.assertEqual(view.skin, "solar")

    @patch("clock.random.choice")
    def test_rotation_requires_configuration(self, choice):
        view = Mock(locator="", weather=Mock(place=None), camera=Mock(choice=None))
        clock.Clock.random_skin(view, "cw")
        options = choice.call_args.args[0]
        self.assertFalse({"cw", "iss", "weather", "camera"} & set(options))
        view.locator = "JO70"
        view.weather.place = {"name": "Praha"}
        view.camera.choice = {"file": "cheb"}
        clock.Clock.random_skin(view, "cw")
        self.assertEqual(set(choice.call_args.args[0]), set(clock.SKINS) - {"cw"})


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


class ClusterTests(unittest.TestCase):
    def test_sota(self):
        rows = clock.parse_spots(
            "SOTA",
            clock.json.dumps(
                [
                    {
                        "timeStamp": "2026-03-10T12:15:00Z",
                        "activatorCallsign": "DL/OK1ABC/P",
                        "summitCode": "DM/TH-001",
                        "frequency": 14.285,
                        "mode": "ssb",
                    }
                ]
            ),
        )
        self.assertEqual(
            (rows[0].mhz, rows[0].country, rows[0].mode), ("14.285", "DE", "SSB")
        )

    def test_tota(self):
        html = 'TOTA ref<tr data-spot-id="10" class="spot-live"><td>10.03.2026 12:15</td><td><strong>OK1ABC</strong></td><td>OKR-1234</td><td>7157.000 <strong>SSB</strong></td><td>SSB</td></tr>'
        spot = clock.parse_spots("TOTA", html)[0]
        self.assertEqual((spot.mhz, spot.country), ("7.157", "CZ"))
        self.assertFalse(spot.qrt)
        self.assertTrue(
            clock.parse_spots("TOTA", html.replace("spot-live", "spot-qrt"))[0].qrt
        )

    def test_pota(self):
        spot = clock.parse_spots(
            "POTA",
            '[{"spotTime":"2026-03-10T10:00:00","activator":"OK1ABC","frequency":"14074","mode":"FT8","reference":"PL-1234"}]',
        )[0]
        self.assertEqual((spot.country, spot.mhz), ("PL", "14.074"))

    def test_bota_qrt(self):
        stop = clock.parse_spots(
            "BOTA",
            '[{"type":"QRT","time":"2026-03-10T10:00:00Z","call":"G1ABC","freq":7.1,"mode":"SSB","references":[{"reference":"B/G-0001"}]}]',
        )[0]
        earlier = stop._replace(stamp=stop.stamp - 90, qrt=False)
        self.assertEqual(list(clock.visible_spots([earlier, stop], stop.stamp)), [])
        self.assertEqual(list(clock.visible_spots([earlier], stop.stamp + 7200)), [])

    def test_gma_only(self):
        sample = {
            "callsign": "DL1ABC",
            "frequency_mhz": 7.032,
            "mode": "CW",
            "comment": "GMA DA/AB-123",
            "spotted_utc": "2026-03-10T11:00:00Z",
        }
        rows = clock.parse_spots(
            "GMA", clock.json.dumps({"spots": [sample, dict(sample, comment="SIGMA")]})
        )
        self.assertEqual([r.ref for r in rows], ["DA/AB-123"])

    def test_filter(self):
        filters = {"BAND": {"20 m", "40 m"}, "MODE": {"DATA", "CW"}}
        spot = clock.Spot(0, "POTA", "OK1ABC", "", "14.074", "FT8", "CZ", False)
        for mode in ["FT8", "FT4", "RTTY", "PSK31", "CW"]:
            self.assertTrue(clock.passes_filter(spot._replace(mode=mode), filters))
        self.assertFalse(clock.passes_filter(spot._replace(mode="USB"), filters))
        self.assertFalse(clock.passes_filter(spot._replace(mhz="21.074"), filters))
        self.assertEqual(clock.mode_group("LSB"), "SSB")
        self.assertEqual(clock.mode_group("D-STAR"), "DV")
        self.assertEqual(clock.band_group("145.5"), "2 m")
        self.assertEqual(clock.band_group("433.5"), "70 cm")

    def test_failed_source_keeps_cache(self):
        feed = clock.Cluster()
        feed.rows["TOTA"] = ["old"]
        feed.inbox.put(("TOTA", None))
        feed.poll(set())
        self.assertIn("TOTA", feed.errors)
        self.assertEqual(feed.rows["TOTA"], ["old"])


class SolarTests(unittest.TestCase):
    XML = b"""<solar><solardata><updated>15 Dec 2026 1126 GMT</updated>
    <solarflux> 98 </solarflux>
    <calculatedconditions><band name="30m-20m" time="night">Good</band></calculatedconditions>
    <calculatedvhfconditions><phenomenon name="E-Skip" location="europe">Band Open</phenomenon></calculatedvhfconditions>
    </solardata></solar>"""

    def test_solar(self):
        stamp, data = clock.parse_solar(self.XML)
        self.assertEqual(stamp.isoformat(), "2026-12-15T11:26:00+00:00")
        self.assertEqual(data["solarflux"], "98")
        self.assertEqual(data["30m-20m", "night"], "Good")
        self.assertEqual(data["E-Skip", "europe"], "Band Open")
        with self.assertRaises(ValueError):
            clock.parse_solar(b"<html/>")

    @patch("clock.Thread")
    def test_cache(self, thread):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "cache"
            path.write_bytes(self.XML)
            feed = clock.SolarFeed(path)
            feed.poll(True)
            thread.assert_not_called()
            feed.due = 0
            feed.poll(True)
            feed.poll(True)
            thread.assert_called_once()
            feed.inbox.put(None)
            feed.poll(True)
            self.assertTrue(feed.failed)
            self.assertEqual(feed.values["solarflux"], "98")


class OrbitTests(unittest.TestCase):
    TLE = """1 25544U 98067A   26349.19297222  .00005459  00000+0  10397-3 0  9993
2 25544  51.6314 124.2510 0007076 130.5829 229.5777 15.49880384599816"""

    def test_grid(self):
        self.assertEqual(clock.maidenhead("jo70"), (50.5, 15))
        self.assertAlmostEqual(clock.maidenhead("JO70AA")[0], 50 + 1 / 48)
        self.assertAlmostEqual(clock.maidenhead("JO70AA00")[1], 14 + 1 / 240)
        for invalid in ("JO7", "SS00", "JO70ZA", "JO70AA1"):
            with self.assertRaises(ValueError):
                clock.maidenhead(invalid)

    def test_propagation(self):
        orbit = clock.ISSOrbit(self.TLE)
        lat, lon = orbit.subpoint(orbit.epoch + 27000)
        self.assertAlmostEqual(lat, -40.19354, places=3)
        self.assertAlmostEqual(lon, 174.87225, places=3)
        rise, end = orbit.next_pass(orbit.epoch, "JO70")
        self.assertAlmostEqual(rise, 1797310165.6, delta=1)
        self.assertTrue(rise < end < rise + 900)
        self.assertEqual(orbit.next_pass(rise + 30, "JO70")[0], rise + 30)
        self.assertIsNone(orbit.next_pass(orbit.epoch, "RR99"))
        with self.assertRaises(ValueError):
            clock.ISSOrbit(self.TLE.replace("124.2510", "124.2511"))


class WeatherTests(unittest.TestCase):
    def test_hours(self):
        details = dict(
            air_temperature=7.9,
            wind_speed=4.4,
            relative_humidity=85.6,
            air_pressure_at_sea_level=1026.4,
        )
        one = dict(
            summary=dict(symbol_code="cloudy"), details=dict(precipitation_amount=0)
        )
        data = dict(instant=dict(details=details), next_1_hours=one)
        series = [dict(time=f"2026-12-15T{h}:00:00Z", data=data) for h in range(10, 18)]
        with tempfile.TemporaryDirectory() as d:
            feed = clock.Weather(Path(d) / "cache")
            feed.data["hours"] = clock.forecast_hours(
                {"properties": {"timeseries": series}}
            )
            hours = feed.hours(
                clock.datetime(2026, 12, 15, 11, 30, tzinfo=clock.timezone.utc)
            )
            self.assertEqual(len(hours), 6)
            self.assertEqual(hours[0]["stamp"], feed.data["hours"][1]["stamp"])
            self.assertEqual(clock.weather_label(hours[0]["symbol"]), "Zataženo")

    def test_place_change_ignores_old_request(self):
        with tempfile.TemporaryDirectory() as d:
            feed = clock.Weather(Path(d) / "cache")
            first = dict(
                name="Praha",
                label="Praha",
                cc="CZ",
                lat=50,
                lon=14,
                zone="Europe/Prague",
            )
            other = dict(first, name="Brno", lat=49, lon=16)
            feed.choose(first)
            feed.data = {"hours": [1]}
            feed.choose(other)
            feed.inbox.put((first, {"hours": [1]}))
            feed.poll(False)
            self.assertFalse(feed.data)
            self.assertEqual(clock.Weather(feed.path).place, other)

    @patch("clock.weather_request", side_effect=OSError("offline"))
    def test_offline(self, request):
        with tempfile.TemporaryDirectory() as d:
            feed = clock.Weather(Path(d) / "cache")
            feed.place = {"lat": 50.123456, "lon": 14.234567}
            feed.data = {"hours": [1]}
            with patch("builtins.print"):
                feed.fetch(feed.place, feed.data)
            feed.poll(False)
            self.assertTrue(feed.failed)
            self.assertEqual(feed.data["hours"], [1])
            self.assertIn("lat=50.1235&lon=14.2346", request.call_args.args[0])


class CameraTests(unittest.TestCase):
    first = dict(name="Příklad", file="first", lat=50, lon=14, smer="S", vyska="500")
    second = dict(first, file="second", lat=50.1)

    def test_distance_and_search(self):
        self.assertEqual(
            clock.simple_name("Praha-Libuš"), clock.simple_name("PRAHA LIBUS")
        )
        found = clock.nearby(
            self.first, [dict(self.first, lat=52), self.second, self.first]
        )
        self.assertEqual([x["file"] for x in found], ["first", "second"])
        self.assertAlmostEqual(found[1]["km"], 11.12, places=2)
        with self.assertRaises(ValueError):
            clock.station(dict(self.first, file="../invalid"))

    def test_independent_slots(self):
        with tempfile.TemporaryDirectory() as d:
            paths = [Path(d) / f"{i}.json" for i in range(2)]
            for path, cam in zip(paths, [self.first, self.second]):
                clock.Camera(path).choose(cam)
            self.assertEqual(
                [clock.Camera(p).choice["file"] for p in paths], ["first", "second"]
            )
            config = Path(d) / "layout.json"
            slots = [["camera", False, 1], ["cluster", False, 0], ["UTC", True, 2]]
            config.write_text(clock.json.dumps(dict(count=3, slots=slots)))
            self.assertEqual(clock.load_layout(config)[1][:3], slots)

    def test_late_frame(self):
        with tempfile.TemporaryDirectory() as d:
            cam = clock.Camera(Path(d) / "camera.json")
            cam.choose(self.first)
            cam.choose(self.second)
            cam.inbox.put(("first", (b"old", 123, "gif")))
            cam.poll(False)
            self.assertIsNone(cam.frame)
            cam.inbox.put(("second", (b"fresh", 456, "gif")))
            cam.poll(False)
            cam.inbox.put(("second", None))
            cam.poll(False)
            self.assertTrue(cam.failed)
            self.assertEqual(cam.frame[0], b"fresh")


class SystemUpdateTests(unittest.TestCase):
    @patch("clock.package_transaction")
    def test_check_does_not_install(self, transaction):
        events = clock.Queue()
        transaction.side_effect = [([], False), (["sample;2;arm64;repo"], False)]
        clock.system_worker(events, [])
        self.assertEqual(
            [c.args[0] for c in transaction.call_args_list],
            ["RefreshCache", "GetUpdates"],
        )
        self.assertEqual(events.get()[0], "progress")
        self.assertEqual(events.get(), ("ready", ["sample;2;arm64;repo"]))

    @patch("clock.package_transaction")
    def test_confirmed_install_trusted_only(self, transaction):
        events = clock.Queue()
        packages = ["sample;2;arm64;repo"]
        transaction.return_value = ([], True)
        clock.system_worker(events, packages)
        self.assertEqual(
            transaction.call_args.args[:2], ("UpdatePackages", ("(tas)", (2, packages)))
        )
        self.assertEqual(events.get(), ("done", True))

    @patch("clock.package_transaction", side_effect=RuntimeError("offline"))
    def test_check_failed(self, transaction):
        events = clock.Queue()
        clock.system_worker(events, [])
        self.assertEqual(events.get(), ("error", "offline"))
        transaction.assert_called_once()

    @patch("clock.Thread")
    def test_block_concurrent_install(self, thread):
        view = Mock(system_busy=True)
        clock.Clock.start_system(view, True)
        view.system_busy = False
        view.system_state = "idle"
        clock.Clock.start_system(view, True)
        thread.assert_not_called()

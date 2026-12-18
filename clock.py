"""HAM-clock – místní čas podle systémových hodin."""

from datetime import datetime, timezone
from html import unescape
from typing import NamedTuple
from urllib.request import Request
import ast
import textwrap
import io
import unicodedata
from urllib.parse import urlencode
from urllib.error import HTTPError
from email.utils import parsedate_to_datetime
from types import SimpleNamespace
from fractions import Fraction
import xml.etree.ElementTree as ET
import colorsys
import random
import re
import base64
import json
import math
from time import monotonic
import zlib
from zoneinfo import ZoneInfo
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import sys
import tempfile
from threading import Thread
import tkinter as tk
from urllib.request import urlopen
from tkinter.font import Font

VERSION = (1, 12, 0)
SOURCE = "https://raw.githubusercontent.com/Podly27/HAM-clock/main/clock.py"
INSTALLED = Path.home() / ".local/share/ham-clock/clock.py"


def download_update(target):
    with urlopen(SOURCE, timeout=15) as response:
        data = response.read(1048577)
    if len(data) > 1048576:
        raise ValueError("Příliš velká aktualizace")
    tree = ast.parse(data)
    version = next(
        ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id == "VERSION"
    )
    if version <= VERSION:
        return None
    with tempfile.NamedTemporaryFile(
        dir=target.parent, suffix=".py", delete=False
    ) as f:
        candidate = Path(f.name)
        try:
            f.write(data)
            f.close()
            subprocess.run(
                [sys.executable, str(candidate), "--check"], check=True, timeout=20
            )
            return candidate
        except Exception:
            candidate.unlink(missing_ok=True)
            raise


DAYS = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")


def readings(now):
    return (
        now.strftime("%H:%M:%S"),
        f"{DAYS[now.weekday()]}   {now.day}. {now.month}. {now.year}",
    )


CONFIG = Path.home() / ".config/ham-clock/layout.json"
CALL_FILE = CONFIG.with_name("callsign.txt")
CALL_LIMIT = 16
CALL_ROWS = ("1234567890", "QWERTYUIOP", "ASDFGHJKL/", "ZXCVBNM-.")


def load_callsign(path):
    try:
        value = path.read_text().strip().upper()
    except (OSError, UnicodeError):
        return ""
    return (
        value
        if len(value) <= CALL_LIMIT and all(c in "".join(CALL_ROWS) for c in value)
        else ""
    )


SKIN_CONFIG = CONFIG.with_name("skin.txt")
# Stable key: title, background, panel, main ink, accent, radio motif.
SKINS = {
    "aurora": ("SDR Aurora", "#07152a", "#14324b", "#57efce", "#eb94ff", "spectrum"),
    "valve": ("Retro 20 m", "#221611", "#432a1a", "#ffcd79", "#ff7458", "tuner"),
    "zulu": ("Zulu Station", "#0c1731", "#18294b", "#91d7ff", "#ffac73", "dial"),
    "cw": ("CW Midnight", "#190f2c", "#341d49", "#f5a5d7", "#a9f5d6", "cw"),
}


FEEDS = {
    "SOTA": "https://api2.sota.org.uk/api/spots/100/all/all",
    "TOTA": "https://wwtota.com/cluster/?lang=cs",
    "BOTA": "https://api.wwbota.net/spots/?age=2",
    "GMA": "https://www.spottedham.com/api/v1/spots?source=cluster&limit=200",
    "POTA": "https://api.pota.app/spot/activator",
}
FILTER_FILE = CONFIG.with_name("activities.json")


# Broad worldwide display groups, not local transmit permissions.
BANDS = {
    "160 m": (1.8, 2),
    "80 m": (3.5, 4),
    "60 m": (5, 5.5),
    "40 m": (7, 7.3),
    "30 m": (10.1, 10.15),
    "20 m": (14, 14.35),
    "17 m": (18.068, 18.168),
    "15 m": (21, 21.45),
    "12 m": (24.89, 24.99),
    "10 m": (28, 29.7),
    "6 m": (50, 54),
    "4 m": (69.9, 70.5),
    "2 m": (144, 148),
    "70 cm": (420, 450),
    "23 cm": (1240, 1300),
}
OPTIONS = {
    "Aktivity": tuple(FEEDS),
    "BAND": (*BANDS, "Jiné"),
    "MODE": ("SSB", "CW", "DATA", "FM", "AM", "DV", "Jiné"),
}


def band_group(mhz):
    f = float(mhz)
    return next((k for k, (lo, hi) in BANDS.items() if lo <= f <= hi), "Jiné")


def mode_group(mode):
    label = re.sub(r"[^A-Z0-9]", "", mode.upper())
    if label in ("USB", "LSB", "SSB", "PH", "PHONE"):
        return "SSB"
    if label in ("CW", "CWR", "MORSE"):
        return "CW"
    if label in ("FM", "NFM", "WFM"):
        return "FM"
    if label == "AM":
        return "AM"
    if label in (
        "DV",
        "DMR",
        "DSTAR",
        "C4FM",
        "FUSION",
        "DVOICE",
        "DIGITALVOICE",
        "FREEDV",
        "YSF",
    ):
        return "DV"
    if label.startswith(
        (
            "DATA",
            "DIG",
            "FT",
            "JS8",
            "PSK",
            "BPSK",
            "RTTY",
            "MFSK",
            "JT",
            "WSPR",
            "OLIVIA",
            "Q65",
            "FSK",
            "MSK",
            "SSTV",
            "VARA",
            "PACKET",
            "APRS",
            "HELL",
            "ARDOP",
        )
    ):
        return "DATA"
    return "Jiné"


def load_filter(path):
    try:
        values = json.loads(path.read_text())
        if not isinstance(values, dict):
            values = {}
    except (ValueError, OSError):
        values = {}
    return {
        k: (
            ({v for v in options if v in values[k]} or set(options))
            if isinstance(values.get(k), list)
            else set(options)
        )
        for k, options in OPTIONS.items()
    }


def passes_filter(spot, filters):
    return (
        band_group(spot.mhz) in filters["BAND"]
        and mode_group(spot.mode) in filters["MODE"]
    )


# Most common activation prefixes. Unknown locations are left unflagged.
PREFIXES = {
    p: country
    for country, prefixes in {
        "CZ": "OK OL",
        "SK": "OM",
        "PL": "SP SQ SN SO 3Z HF",
        "DE": "DA DB DC DD DF DG DH DJ DK DL DM DN DO DP DR",
        "CH": "HB HB9",
        "LI": "HB0",
        "AT": "OE",
        "FR": "F TM",
        "IT": "I IK IN IV IW IZ IU IT IS",
        "ES": "EA EB EC ED EE EH",
        "PT": "CT CS",
        "GB": "G M 2E 2M 2W 2I GW GM GI MW MM MI GD GU GJ",
        "IE": "EI EJ",
        "BE": "ON OO OR OT OP",
        "NL": "PA PB PC PD PE PH PI",
        "SI": "S5",
        "HR": "9A",
        "HU": "HA HG",
        "RO": "YO YR",
        "BG": "LZ",
        "RS": "YU YT",
        "UA": "UR UT US UY UX",
        "GR": "SV SY",
        "DK": "OZ",
        "FI": "OH",
        "SE": "SM SA",
        "NO": "LA LB",
        "EE": "ES",
        "LV": "YL",
        "LT": "LY",
        "LU": "LX",
        "US": "K W N AA AB AC AD AE AF AG AI AJ AK AL",
        "CA": "VE VA VY",
        "JP": "JA JH JR JI JJ JK JL JM JN JO JP JQ JS 7K",
        "AU": "VK",
        "NZ": "ZL",
        "ZA": "ZS",
        "BR": "PY PU",
        "AR": "LU LW",
        "CL": "CE",
        "MX": "XE",
        "IN": "VU",
        "KR": "HL DS",
        "TW": "BV",
        "IL": "4X 4Z",
        "TR": "TA",
        "ID": "YB YC",
        "CN": "BY BG BD",
        "RU": "R UA RA",
    }.items()
    for p in prefixes.split()
}


def flag_code(kind, call, ref):
    if kind == "POTA" and ref.partition("-")[0] in FLAGS:
        return ref.partition("-")[0]
    prefix = ref.split("/")[0] if kind == "SOTA" else call.split("/")[0]
    if kind == "BOTA" and ref.startswith("B/"):
        prefix = ref[2:].split("-")[0]
    if kind == "TOTA" and ref.split("-")[0] in ("OKR", "OMR", "SPR"):
        return {"OKR": "CZ", "OMR": "SK", "SPR": "PL"}[ref.split("-")[0]]
    if prefix in PREFIXES:
        return PREFIXES[prefix]
    if re.match(r"^(K|W|N|A[A-L])[A-Z]?[0-9]", prefix):
        return "US"
    for p in (prefix[:3], prefix[:2], prefix[:1]):
        if p in PREFIXES and (len(p) > 1 or prefix[1:2].isdigit() or kind == "SOTA"):
            return PREFIXES[p]
    return ""


class Spot(NamedTuple):
    stamp: int
    kind: str
    call: str
    ref: str
    mhz: str
    mode: str
    country: str
    qrt: bool


def tota_rows(body):
    if "TOTA ref" not in body:
        raise ValueError("TOTA table missing")
    for attrs, row in re.findall(r"<tr([^>]*)>(.*?)</tr>", body, re.S | re.I):
        if "data-spot-id" not in attrs:
            continue
        cells = [
            unescape(re.sub("<[^>]+>", "", c)).strip()
            for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)
        ]
        if len(cells) >= 5:
            yield cells[:5] + ["spot-qrt" in attrs]


def parse_spots(kind, body):
    rows = list(tota_rows(body)) if kind == "TOTA" else json.loads(body)
    if kind == "GMA":
        rows = rows["spots"]
    if not isinstance(rows, list):
        raise ValueError("Invalid spot list")
    result = []
    for r in rows:
        try:
            qrt = False
            if kind == "TOTA":
                stamp, call, ref, freq, mode, qrt = r
                stamp = datetime.strptime(stamp, "%d.%m.%Y %H:%M").isoformat()
                freq = float(freq.split()[0]) / 1000
            elif kind == "SOTA":
                stamp, call, ref, freq, mode = (
                    r[k]
                    for k in (
                        "timeStamp",
                        "activatorCallsign",
                        "summitCode",
                        "frequency",
                        "mode",
                    )
                )
            elif kind == "POTA":
                if r.get("invalid"):
                    continue
                stamp, call, ref, freq, mode = (
                    r[k]
                    for k in ("spotTime", "activator", "reference", "frequency", "mode")
                )
                freq = float(freq) / 1000
            elif kind == "BOTA":
                stamp, call, freq, mode = (
                    r[k] for k in ("time", "call", "freq", "mode")
                )
                ref = (r.get("references") or [{}])[0].get("reference", "")
                qrt = r.get("type") == "QRT"
            else:
                comment = str(r.get("comment", "")).upper()
                if not re.search(r"\b(?:CQ)?GMA\b", comment):
                    continue
                stamp, call, freq, mode = (
                    r[k] for k in ("spotted_utc", "callsign", "frequency_mhz", "mode")
                )
                match = re.search(r"[A-Z0-9]{1,5}/[A-Z0-9]{1,5}-\d+", comment)
                ref = match[0] if match else r.get("ref", "")
            dt = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            seconds = int(
                (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
            )
            call = call.upper().strip()[:24]
            ref = (ref or "").upper()[:22]
            mode = (mode or "?").upper()[:10]
            qrt = qrt or bool(
                re.search(
                    r"\bQRT\b", str(r.get("comments") or r.get("comment") or ""), re.I
                )
                if isinstance(r, dict)
                else False
            )
            if not call or not 0 < float(freq) < 1e7:
                continue
            mhz = f"{float(freq):.6f}".rstrip("0").rstrip(".")
            result.append(
                Spot(
                    seconds, kind, call, ref, mhz, mode, flag_code(kind, call, ref), qrt
                )
            )
        except (
            ValueError,
            KeyError,
            AttributeError,
            IndexError,
            TypeError,
            OverflowError,
        ):
            continue
    return result


def visible_spots(rows, now):
    seen = set()
    for spot in sorted(rows, key=lambda s: s.stamp, reverse=True):
        key = spot.kind, spot.call
        if key in seen or not -300 <= now - spot.stamp <= 7200:
            continue
        seen.add(key)
        if not spot.qrt:
            yield spot


class Cluster:
    def __init__(self):
        self.rows = {}
        self.errors = set()
        self.pending = set()
        self.due = {}
        self.inbox = Queue()

    def fetch(self, kind):
        try:
            request = Request(
                FEEDS[kind],
                headers={
                    "User-Agent": "HAM-clock/1.8 (+https://github.com/Podly27/HAM-clock)",
                    "Accept": "application/json" if kind != "TOTA" else "text/html",
                },
            )
            with urlopen(request, timeout=12) as response:
                body = response.read(2000001)
            if len(body) > 2000000:
                raise ValueError("feed too large")
            data = parse_spots(kind, body.decode("utf-8-sig"))
        except Exception as exc:
            print(kind, exc, file=sys.stderr)
            data = None
        self.inbox.put((kind, data))

    def poll(self, kinds):
        while not self.inbox.empty():
            kind, data = self.inbox.get()
            self.pending.discard(kind)
            self.due[kind] = monotonic() + (
                120 if kind == "TOTA" or data is None else 60
            )
            if data is None:
                self.errors.add(kind)
            else:
                self.errors.discard(kind)
                if kind == "GMA":
                    # DX feed covers only the latest 200 reports across all activities.
                    cutoff = datetime.now(timezone.utc).timestamp() - 7200
                    data = list(
                        dict.fromkeys(
                            data
                            + [s for s in self.rows.get(kind, []) if s.stamp >= cutoff]
                        )
                    )
                self.rows[kind] = data
        for kind in kinds:
            if kind not in self.pending and monotonic() >= self.due.get(kind, 0):
                self.pending.add(kind)
                Thread(target=self.fetch, args=(kind,), daemon=True).start()


for key, title, sky, ink, accent in (
    ("outdoor", "Outdoor", "#2a566b", "#70ebce", "#ffd179"),
    ("SOTA", "SOTA · Vrcholy", "#295988", "#86dcff", "#ffcb63"),
    ("TOTA", "TOTA · Rozhledny", "#704859", "#ffba93", "#ffda82"),
    ("BOTA", "BOTA · Bunkry", "#556249", "#c7dc91", "#ffd581"),
    ("GMA", "GMA · Hory", "#503d79", "#c3aeff", "#f6b6ad"),
    ("POTA", "POTA · Parky", "#206258", "#84edac", "#ffca79"),
):
    SKINS[key] = (title, "#07121c", sky, ink, accent, "cluster")


SOLAR_URL = "https://www.hamqsl.com/solarxml.php"
SOLAR_KEYS = ("solar", "hf", "vhf")
SKINS.update(
    {
        "solar": (
            "Solar · Slunce",
            "#170e17",
            "#38202a",
            "#ffd385",
            "#ff9066",
            "solar",
        ),
        "hf": ("HF · Šíření KV", "#071922", "#102e40", "#70e6f4", "#ffd77b", "solar"),
        "vhf": ("VHF · Aurora", "#100f25", "#242045", "#8cefd3", "#d4b8ff", "solar"),
    }
)


def parse_solar(raw):
    if len(raw) > 65536 or b"<!DOCTYPE" in raw.upper():
        raise ValueError("Invalid solar XML")
    root = ET.fromstring(raw).find("solardata")
    if root is None:
        raise ValueError("Missing solardata")
    updated = root.findtext("updated", "").strip()
    match = re.fullmatch(
        r"(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})\s+(\d\d):?(\d\d)\s+(?:GMT|UTC)", updated
    )
    if not match:
        raise ValueError("Unknown solar timestamp")
    day, month, year, hour, minute = match.groups()
    months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
    stamp = datetime(
        int(year),
        months.index(month.lower()) + 1,
        int(day),
        int(hour),
        int(minute),
        tzinfo=timezone.utc,
    )
    values = {e.tag: (e.text or "").strip()[:28] for e in root if not len(e)}
    for e in root.findall("calculatedconditions/band"):
        values[e.get("name"), e.get("time")] = (e.text or "").strip()[:28]
    for e in root.findall("calculatedvhfconditions/phenomenon"):
        values[e.get("name"), e.get("location")] = (e.text or "").strip()[:28]
    if not any(v for k, v in values.items() if k not in ("updated", "source")):
        raise ValueError("Empty solar data")
    return stamp, values


class SolarFeed:
    def __init__(self, path=CONFIG.with_name("hamqsl.xml")):
        self.path = path
        self.stamp = None
        self.values = {}
        self.pending = self.failed = False
        self.inbox = Queue()
        self.due = 0
        try:
            self.stamp, self.values = parse_solar(path.read_bytes())
            age = datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
            if 0 <= age < 3600:
                self.due = monotonic() + 3600 - age
        except (OSError, ValueError, ET.ParseError):
            pass

    def fetch(self):
        try:
            req = Request(
                SOLAR_URL,
                headers={
                    "User-Agent": "HAM-clock/1.9 (+https://github.com/Podly27/HAM-clock)"
                },
            )
            with urlopen(req, timeout=12) as response:
                raw = response.read(65537)
            result = parse_solar(raw)
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_bytes(raw)
                tmp.replace(self.path)
            except OSError as error:
                print(error, file=sys.stderr)
        except Exception as error:
            print("HamQSL", error, file=sys.stderr)
            result = None
        self.inbox.put(result)

    def poll(self, active):
        if not self.inbox.empty():
            result = self.inbox.get()
            self.pending = False
            self.failed = result is None
            if result:
                self.stamp, self.values = result
        if active and not self.pending and monotonic() >= self.due:
            self.pending = True
            self.due = monotonic() + 3600
            Thread(target=self.fetch, daemon=True).start()


SKINS["iss"] = ("ISS · Přelet", "#061524", "#112c44", "#84e8ff", "#ffc56d", "iss")
LOCATOR = CONFIG.with_name("locator.txt")
ISS_SOURCES = (
    "https://celestrak.org/NORAD/elements/gp.php?CATNR=25544&FORMAT=TLE",
    "https://www.amsat.org/tle/current/nasabare.txt",
)


def maidenhead(code):
    code = code.strip().upper()
    if not re.fullmatch(r"[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?", code):
        raise ValueError("Invalid locator")
    lon, lat = -180, -90
    for i, step in enumerate((10, 1, 1 / 24, 1 / 240)[: len(code) // 2]):
        start = ord("A" if i % 2 == 0 else "0")
        lon += 2 * step * (ord(code[i * 2]) - start)
        lat += step * (ord(code[i * 2 + 1]) - start)
    return lat + step / 2, lon + step


def load_locator(path):
    try:
        code = path.read_text().strip().upper()
        maidenhead(code)
        return code
    except (OSError, ValueError):
        return ""


class ISSOrbit:
    def __init__(self, body):
        lines = body.splitlines()
        for a, b in zip(lines, lines[1:]):
            if a.startswith("1 25544") and b.startswith("2 25544"):
                break
        else:
            raise ValueError("ISS not found")
        for line in (a, b):
            if len(line) < 69 or sum(
                int(c) if c.isdigit() else int(c == "-") for c in line[:68]
            ) % 10 != int(line[68]):
                raise ValueError("Invalid TLE checksum")
        self.tle = a + "\n" + b + "\n"
        self.epoch = (
            datetime(2000 + int(a[18:20]), 1, 1, tzinfo=timezone.utc).timestamp()
            + (float(a[20:32]) - 1) * 86400
        )
        drag = float(a[53] + "." + a[54:59] + "e" + a[59:61])
        mean_motion = float(b[52:63])
        if not 14 < mean_motion < 17:
            raise ValueError("ISS mean motion")
        self.sat = SimpleNamespace()
        sgp4init(
            getgravconst("wgs72"),
            "i",
            "25544",
            self.epoch / 86400 + 7306,
            drag,
            0.0,
            0.0,
            float("0." + b[26:33]),
            math.radians(float(b[34:42])),
            math.radians(float(b[8:16])),
            math.radians(float(b[43:51])),
            mean_motion * math.pi / 720,
            math.radians(float(b[17:25])),
            self.sat,
        )
        self.position(self.epoch)

    def position(self, stamp):
        (x, y, z), _ = sgp4(self.sat, (stamp - self.epoch) / 60)
        if self.sat.error:
            raise ValueError("SGP4 error")
        theta = gstime(2440587.5 + stamp / 86400)
        return x * cos(theta) + y * sin(theta), y * cos(theta) - x * sin(theta), z

    def subpoint(self, stamp):
        x, y, z = self.position(stamp)
        radius = math.hypot(x, y)
        lat = atan2(z, radius)
        for _ in range(4):
            lat = atan2(
                z
                + 6378.137
                * 0.00669438
                * sin(lat)
                / sqrt(1 - 0.00669438 * sin(lat) ** 2),
                radius,
            )
        return math.degrees(lat), math.degrees(atan2(y, x))

    def next_pass(self, stamp, code):
        lat, lon = map(math.radians, maidenhead(code))
        n = 6378.137 / sqrt(1 - 0.00669438 * sin(lat) ** 2)
        ux, uy, uz = cos(lat) * cos(lon), cos(lat) * sin(lon), sin(lat)

        def above(t):
            x, y, z = self.position(t)
            return (x - n * ux) * ux + (y - n * uy) * uy + (
                z - n * (1 - 0.00669438) * uz
            ) * uz > 0

        # Search for a rise and the following set at geometric elevation 0°.
        def crossing(start, limit, target):
            lo = start
            while lo < limit:
                hi = lo + 20
                if above(hi) == target:
                    for _ in range(6):
                        mid = (hi + lo) / 2
                        if above(mid) == target:
                            hi = mid
                        else:
                            lo = mid
                    return hi
                lo = hi
            return None

        rise = stamp if above(stamp) else crossing(stamp, stamp + 86400, True)
        if rise is None:
            return None
        end = crossing(rise, rise + 1200, False)
        return (rise, end) if end else None


class ISSFeed:
    def __init__(self, path=CONFIG.with_name("iss.tle")):
        self.path = path
        self.orbit = None
        self.pending = False
        self.inbox = Queue()
        self.due = 0
        self.prediction = None
        self.refresh = 0
        self.last_code = None
        try:
            self.orbit = ISSOrbit(path.read_text())
            age = datetime.now(timezone.utc).timestamp() - path.stat().st_mtime
            if 0 <= age < 14400:
                self.due = monotonic() + 14400 - age
        except (OSError, ValueError):
            pass

    def fetch(self):
        for url in ISS_SOURCES:
            try:
                with urlopen(url, timeout=12) as response:
                    orbit = ISSOrbit(response.read(1000000).decode("ascii"))
                if (
                    abs(datetime.now(timezone.utc).timestamp() - orbit.epoch)
                    > 3 * 86400
                ):
                    raise ValueError("Old ISS elements")
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = self.path.with_suffix(".tmp")
                    tmp.write_text(orbit.tle)
                    tmp.replace(self.path)
                except OSError as error:
                    print(error, file=sys.stderr)
                self.inbox.put(orbit)
                return
            except Exception as error:
                print("ISS", error, file=sys.stderr)
        self.inbox.put(None)

    def poll(self, active):
        if not self.inbox.empty():
            orbit = self.inbox.get()
            self.pending = False
            if orbit:
                self.orbit = orbit
                self.refresh = 0
            else:
                self.due = monotonic() + 900
        if active and not self.pending and monotonic() >= self.due:
            self.due = monotonic() + 14400
            self.pending = True
            Thread(target=self.fetch, daemon=True).start()

    def predict(self, stamp, code):
        if (
            self.last_code != code
            or stamp >= self.refresh
            or stamp < self.refresh - 86400
        ):
            self.prediction = self.orbit.next_pass(stamp, code)
            self.last_code = code
            self.refresh = self.prediction[1] if self.prediction else stamp + 600
        return self.prediction


SKINS["weather"] = ("Počasí", "#071829", "#10344c", "#85e3ff", "#ffd174", "weather")
WEATHER_FILE = CONFIG.with_name("weather.json")
WEATHER_AGENT = "HAM-clock/1.10 github.com/Podly27/HAM-clock"


def weather_request(url, headers=None):
    req = Request(
        url,
        headers={
            "User-Agent": WEATHER_AGENT,
            "Accept": "application/json",
            **(headers or {}),
        },
    )
    with urlopen(req, timeout=12) as response:
        raw = response.read(1500001)
        if len(raw) > 1500000:
            raise ValueError("Oversized response")
        return json.loads(raw), response.headers


def search_places(query):
    url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
        dict(name=query.strip(), count=16, language="cs", format="json")
    )
    body, _ = weather_request(url)
    places = []
    for p in body.get("results", []):
        try:
            lat, lon = round(float(p["latitude"]), 4), round(float(p["longitude"]), 4)
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            zone = p["timezone"]
            ZoneInfo(zone)
            label = ", ".join(
                dict.fromkeys(
                    str(p[k])
                    for k in ("name", "admin2", "admin1", "country")
                    if p.get(k)
                )
            )
            places.append(
                dict(
                    name=p["name"],
                    label=label,
                    cc=p.get("country_code", ""),
                    lat=lat,
                    lon=lon,
                    zone=zone,
                )
            )
        except (ValueError, TypeError, KeyError):
            continue
    return places


def forecast_hours(body):
    values = []
    for entry in body["properties"]["timeseries"]:
        data = entry["data"]
        one = data.get("next_1_hours")
        if not one:
            continue
        info = data["instant"]["details"]
        time = datetime.fromisoformat(entry["time"].replace("Z", "+00:00"))
        values.append(
            dict(
                stamp=time.timestamp(),
                temp=float(info["air_temperature"]),
                wind=float(info["wind_speed"]),
                humidity=float(info["relative_humidity"]),
                pressure=float(info["air_pressure_at_sea_level"]),
                rain=float(one["details"]["precipitation_amount"]),
                symbol=one["summary"]["symbol_code"],
            )
        )
    if not values:
        raise ValueError("Missing forecast")
    return values


def weather_label(symbol):
    code = symbol.split("_")[0]
    for part, label in (
        ("thunder", "Bouřky"),
        ("sleet", "Déšť se sněhem"),
        ("snow", "Sněžení"),
        ("rainshowers", "Přeháňky"),
        ("rain", "Déšť"),
        ("fog", "Mlha"),
        ("partlycloudy", "Polojasno"),
        ("cloudy", "Zataženo"),
        ("fair", "Skoro jasno"),
        ("clearsky", "Jasno"),
    ):
        if part in code:
            return label
    return "Předpověď"


class Weather:
    def __init__(self, path=WEATHER_FILE):
        self.path = path
        self.place = None
        self.data = {}
        self.pending = self.failed = False
        self.inbox = Queue()
        self.retry = 0
        try:
            saved = json.loads(path.read_text())
            place = saved["place"]
            ZoneInfo(place["zone"])
            if all(k in place for k in ("name", "label", "cc", "lat", "lon")):
                self.place = place
                self.data = saved.get("data", {})
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def write(self, place, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(dict(place=place, data=data)))
        tmp.replace(self.path)

    def choose(self, place):
        if place != self.place:
            self.write(place, {})
            self.place = place
            self.data = {}
            self.retry = 0
            self.failed = False

    def fetch(self, place, cache):
        try:
            url = (
                "https://api.met.no/weatherapi/locationforecast/2.0/compact?"
                + urlencode({k: f"{place[k]:.4f}" for k in ("lat", "lon")})
            )
            headers = (
                {"If-Modified-Since": cache["modified"]}
                if cache.get("modified")
                else {}
            )
            try:
                body, meta = weather_request(url, headers)
                result = dict(
                    hours=forecast_hours(body), modified=meta.get("Last-Modified")
                )
            except HTTPError as exc:
                if exc.code != 304 or not cache:
                    raise
                meta = exc.headers
                result = cache.copy()
            now = datetime.now(timezone.utc).timestamp()
            expires = (
                parsedate_to_datetime(meta["Expires"]).timestamp()
                if meta.get("Expires")
                else now + 3600
            )
            result.update(
                expires=max(now + 600, expires) + random.uniform(1, 60), checked=now
            )
        except Exception as exc:
            print("MET Norway", exc, file=sys.stderr)
            result = None
        self.inbox.put((place, result))

    def poll(self, active):
        if not self.inbox.empty():
            place, result = self.inbox.get()
            self.pending = False
            if place == self.place:
                self.failed = result is None
                if result:
                    self.data = result
                    try:
                        self.write(place, result)
                    except OSError as exc:
                        print(exc, file=sys.stderr)
                else:
                    self.retry = monotonic() + 600
        if (
            active
            and self.place
            and not self.pending
            and monotonic() >= self.retry
            and datetime.now(timezone.utc).timestamp() >= self.data.get("expires", 0)
        ):
            self.pending = True
            Thread(target=self.fetch, args=(self.place, self.data), daemon=True).start()

    def hours(self, now):
        stamp = now.timestamp()
        return [v for v in self.data.get("hours", []) if v["stamp"] + 3600 > stamp][:6]


SKINS["camera"] = ("Webkamera", "#061829", "#143345", "#82e1ed", "#ffd174", "camera")
CAMERA_FILE = CONFIG.with_name("camera.json")
CHMI = "https://produkty.chmi.cz/webkamery/input_data/"


def station(raw):
    key = raw["file"]
    lat, lon = float(raw["lat"]), float(raw["lon"])
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", key) or not (
        -90 <= lat <= 90 and -180 <= lon <= 180
    ):
        raise ValueError("Invalid camera")
    return dict(
        file=key,
        lat=lat,
        lon=lon,
        name=str(raw["name"])[:70],
        smer=str(raw.get("smer", ""))[:12],
        vyska=str(raw.get("vyska", ""))[:10],
    )


def camera_catalog():
    raw, _ = weather_request(CHMI + "webcams.json")
    stations = []
    for item in raw:
        try:
            stations.append(station(item))
        except (ValueError, TypeError, KeyError):
            continue
    if not stations:
        raise ValueError("Empty camera list")
    return stations


def simple_name(text):
    return "".join(
        c for c in unicodedata.normalize("NFD", text.casefold()) if c.isalnum()
    )


def nearby(place, stations):
    result = []
    lat = math.radians(place["lat"])
    for cam in stations:
        other = math.radians(cam["lat"])
        delta = math.radians(cam["lon"] - place["lon"])
        a = (
            math.sin((other - lat) / 2) ** 2
            + math.cos(lat) * math.cos(other) * math.sin(delta / 2) ** 2
        )
        km = 12742 * math.asin(math.sqrt(min(1, a)))
        if km <= 100:
            result.append(dict(cam, km=km))
    return sorted(result, key=lambda c: c["km"])


def camera_frame(key):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", key):
        raise ValueError("Invalid camera")

    def download(suffix):
        with urlopen(
            Request(
                CHMI + "kam/" + suffix,
                headers={"User-Agent": "HAM-clock/1.11 github.com/Podly27/HAM-clock"},
            ),
            timeout=14,
        ) as response:
            raw = response.read(8000001)
            if len(raw) > 8000000:
                raise ValueError("Large camera frame")
            stamp = response.headers.get("Last-Modified")
            return raw, parsedate_to_datetime(stamp).timestamp() if stamp else None

    try:
        from PIL import Image
    except ImportError:
        try:
            from gi.repository import GdkPixbuf
        except ImportError:
            raw, stamp = download("thumbs/" + key + ".gif")
            if (
                not raw.startswith(b"GIF")
                or len(raw) < 10
                or max(int.from_bytes(raw[i : i + 2], "little") for i in (6, 8)) > 640
            ):
                raise ValueError("Invalid thumbnail")
            return raw, stamp, "gif"
        raw, stamp = download(key + ".jpg")
        loader = GdkPixbuf.PixbufLoader.new_with_type("jpeg")
        loader.connect(
            "size-prepared",
            lambda obj, w, h: obj.set_size(
                max(1, round(w * min(568 / w, 352 / h))),
                max(1, round(h * min(568 / w, 352 / h))),
            ),
        )
        loader.write(raw)
        loader.close()
        ok, png = loader.get_pixbuf().save_to_bufferv("png", [], [])
        if not ok:
            raise ValueError("JPEG decoding failed")
        return bytes(png), stamp, "png"
    raw, stamp = download(key + ".jpg")
    with Image.open(io.BytesIO(raw), formats=["JPEG"]) as pic:
        if pic.width * pic.height > 25000000:
            raise ValueError("Image too large")
        pic.thumbnail((568, 352))
        buf = io.BytesIO()
        pic.convert("RGB").save(buf, "PPM")
        return buf.getvalue(), stamp, "PPM"


class Camera:
    def __init__(self, path=CAMERA_FILE):
        self.path = path
        self.choice = None
        self.frame = None
        self.failed = self.pending = False
        self.inbox = Queue()
        self.due = 0
        try:
            self.choice = station(json.loads(path.read_text()))
        except (ValueError, TypeError, KeyError, OSError):
            pass

    def choose(self, item):
        choice = station(item)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(choice))
        tmp.replace(self.path)
        if choice != self.choice:
            self.choice = choice
            self.frame = None
            self.failed = False
            self.due = 0

    def fetch(self, key):
        try:
            frame = camera_frame(key)
        except Exception as error:
            print("ČHMÚ", error, file=sys.stderr)
            frame = None
        self.inbox.put((key, frame))

    def poll(self, active):
        if not self.inbox.empty():
            key, frame = self.inbox.get()
            self.pending = False
            if self.choice and key == self.choice["file"]:
                self.failed = frame is None
                if frame:
                    self.frame = frame
                self.due = monotonic() + (300 if frame else 90)
        if active and self.choice and not self.pending and monotonic() >= self.due:
            self.pending = True
            Thread(target=self.fetch, args=(self.choice["file"],), daemon=True).start()


def load_skin(path):
    try:
        key = path.read_text().strip()
        return key if key in SKINS or key == "random" else None
    except OSError:
        return None


COLORS = [
    ("Máta", "#65ecd0"),
    ("Modrá", "#79c6ff"),
    ("Jantar", "#ffcb74"),
    ("Růžová", "#ffaabb"),
    ("Fialová", "#c5afff"),
    ("Bílá", "#f0f7ff"),
]
DEFAULTS = [
    "America/New_York",
    "UTC",
    "Europe/London",
    "Asia/Tokyo",
    "Australia/Sydney",
    "America/Los_Angeles",
    "Asia/Kolkata",
    "Europe/Prague",
]
BG, TILE, ACCENT, WHITE = "#07121c", "#102537", "#65ecd0", "#f0f7ff"


def resolve_color(value):
    if type(value) is int and 0 <= value < len(COLORS):
        return COLORS[value][1]
    if isinstance(value, str) and re.fullmatch(r"#[a-fA-F0-9]{6}", value):
        return value
    return None


def hsv_hex(h, s, v):
    return (
        "#" + bytes(round(c * 255) for c in colorsys.hsv_to_rgb(h, s, v)).hex().upper()
    )


def load_layout(path):
    slots = [[name, False, i % len(COLORS)] for i, name in enumerate(DEFAULTS)]
    try:
        data = json.loads(path.read_text())
        count = data["count"]
        if type(count) is not int or not 2 <= count <= 8:
            return 2, slots
        for i, (name, analog, color) in enumerate(data["slots"][:8]):
            if name not in ("local", "cluster", "camera"):
                ZoneInfo(name)
            if type(analog) is bool and resolve_color(color) is not None:
                slots[i] = [name, analog, color]
        return count, slots
    except (OSError, KeyError, TypeError, ValueError):
        return 2, slots


def rectangles(count):
    rows = [count] if count <= 3 else [(count + 1) // 2, count // 2]
    for row, columns in enumerate(rows):
        for col in range(columns):
            yield col * 800 / columns, 120 + row * 360 / len(
                rows
            ), 800 / columns, 360 / len(rows)


def city(name):
    if name in ("camera", "cluster"):
        return "Vyberte hodiny"
    return "Místní čas" if name == "local" else name.split("/")[-1].replace("_", " ")


def localize(now, name):
    return now.astimezone(None if name == "local" else ZoneInfo(name))


def cities():
    def degrees(s, digits):
        s = s.lstrip("+")
        sign = -1 if s.startswith("-") else 1
        s = s.lstrip("-")
        return sign * (int(s[:digits]) + int(s[digits : digits + 2]) / 60)

    result = {}
    for line in Path("/usr/share/zoneinfo/zone.tab").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        _, coord, name, *_ = line.split()
        split = max(coord.rfind("+"), coord.rfind("-"))
        lat, lon = degrees(coord[:split], 2), degrees(coord[split:], 3)
        result[name] = ((lon + 180) * 760 / 360, (85 - lat) * 2)
    return result


LIGHT_CONFIG = CONFIG.with_name("brightness.json")


class Backlight:
    def __init__(self, base=Path("/sys/class/backlight"), config=LIGHT_CONFIG):
        self.config = config
        self.available = False
        self.saved = False
        self.boost_until = 0
        self.error = ""
        try:
            self.path = next(
                p for p in sorted(base.glob("*/brightness")) if os.access(p, os.W_OK)
            )
            self.maximum = int(self.path.with_name("max_brightness").read_text())
            if self.maximum <= 0:
                return
            self.current = int(self.path.read_text())
        except (StopIteration, OSError, ValueError):
            return
        self.available = True
        self.day = max(5, min(100, round(100 * self.current / self.maximum)))
        self.night = min(15, self.day)
        self.mode = 0
        self.boost = False
        try:
            day, night, mode, boost = json.loads(config.read_text())
            if (
                all(type(v) is int and 5 <= v <= 100 for v in (day, night))
                and type(mode) is int
                and mode in range(3)
                and type(boost) is bool
            ):
                self.day, self.night, self.mode, self.boost = day, night, mode, boost
                self.saved = True
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        try:
            self.config.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.config.with_suffix(".tmp")
            tmp.write_text(json.dumps([self.day, self.night, self.mode, self.boost]))
            tmp.replace(self.config)
            self.saved = True
            if self.error == "Jas nelze uložit":
                self.error = ""
        except OSError:
            self.error = "Jas nelze uložit"

    def apply(self, hour, preview=None):
        if not self.available or (not self.saved and preview is None):
            return
        night = self.mode == 1 or (self.mode == 2 and (hour >= 22 or hour < 7))
        value = self.night if night else self.day
        if self.boost and monotonic() < self.boost_until:
            value = 100
        if preview is not None:
            value = preview
        raw = max(1, round(self.maximum * value / 100))
        if raw != self.current:
            try:
                self.path.write_text(str(raw))
                self.current = raw
                self.error = ""
            except OSError:
                self.error = "Jas nelze změnit"
                self.available = False


def package_transaction(method, args, progress):
    """Run one PackageKit operation on a private worker event loop."""
    from gi.repository import Gio, GLib

    service = "org.freedesktop.PackageKit"
    interface = service + ".Transaction"
    context = GLib.MainContext.new()
    context.push_thread_default()
    subscriptions = []
    packages = {}
    errors = []
    finished = []
    restarts = []
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)

        def call(path, iface, name, params):
            return bus.call_sync(
                service,
                path,
                iface,
                name,
                params,
                None,
                Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
                60000,
                None,
            )

        path = call(
            "/org/freedesktop/PackageKit", service, "CreateTransaction", None
        ).unpack()[0]

        def signal(bus, sender, path, iface, name, params, data):
            values = params.unpack()
            if name == "Finished":
                finished.append(values[0])
            elif name == "ErrorCode":
                errors.append(values[1])
            elif name == "RequireRestart":
                restarts.append(values[0])
            elif name in ("Package", "Packages"):
                for info, pkg, _ in ([values] if name == "Package" else values[0]):
                    if method == "GetUpdates":
                        if info & 0xFFFF != 9:  # PK_INFO_ENUM_BLOCKED
                            packages[pkg] = None
                    else:
                        progress(pkg.split(";")[0])
            elif name == "PropertiesChanged":
                percent = values[1].get("Percentage")
                if percent is not None and 0 <= percent <= 100:
                    progress(f"{percent} %")
            elif name in ("Destroy", "NameOwnerChanged") and not finished:
                finished.append(0)

        for sender, iface, name, obj, arg in (
            (service, None, None, path, None),
            (
                "org.freedesktop.DBus",
                "org.freedesktop.DBus",
                "NameOwnerChanged",
                "/org/freedesktop/DBus",
                service,
            ),
        ):
            subscriptions.append(
                bus.signal_subscribe(
                    sender,
                    iface,
                    name,
                    obj,
                    arg,
                    Gio.DBusSignalFlags.NONE,
                    signal,
                    None,
                )
            )
        call(path, interface, "SetHints", GLib.Variant("(as)", (["interactive=true"],)))
        call(path, interface, method, GLib.Variant(*args))
        while not finished:
            context.iteration(True)
        if errors or finished[0] != 1:
            raise RuntimeError(errors[0] if errors else "PackageKit nedokončil operaci")
        return list(packages), bool(restarts)
    finally:
        for ident in subscriptions:
            bus.signal_unsubscribe(ident)
        context.pop_thread_default()


def system_worker(events, packages):
    def progress(text):
        events.put(("progress", text))

    try:
        if packages:
            # PK_TRANSACTION_FLAG_ENUM_ONLY_TRUSTED, encoded as a bitfield.
            _, restart = package_transaction(
                "UpdatePackages", ("(tas)", (2, packages)), progress
            )
            events.put(("done", restart or Path("/run/reboot-required").exists()))
        else:
            package_transaction("RefreshCache", ("(b)", (True,)), progress)
            progress("Zjišťuji dostupné balíčky…")
            ids, _ = package_transaction("GetUpdates", ("(t)", (0,)), progress)
            events.put(("ready", ids))
    except ImportError:
        events.put(("error", "Chybí python3-gi. Nainstalujte python3-gi a packagekit."))
    except Exception as exc:
        events.put(("error", " ".join(str(exc).split())[:190]))


class Clock:
    def __init__(self, root):
        self.root = root
        root.title("HAM-clock")
        root.geometry("800x480")
        root.after(500, lambda: root.attributes("-fullscreen", True))
        root.bind("<Escape>", lambda event: self.close())
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<F11>", self.toggle)
        self.panel = tk.Canvas(root, bg=BG, highlightthickness=0)
        self.panel.pack(fill="both", expand=True)
        self.panel.bind("<Configure>", self.resize)
        self.light = Backlight()
        self.dragging = None
        self.panel.bind("<ButtonPress-1>", self.press)
        self.panel.bind("<B1-Motion>", self.slide)
        self.panel.bind("<ButtonRelease-1>", self.tap)
        self.dialog = self.checking = False
        self.results = Queue()
        self.timer = None
        self.system_busy = False
        self.system_packages = []
        self.system_state = "idle"
        self.installed = Path(__file__).resolve() == INSTALLED
        self.update_status = ""
        self.version = "v" + ".".join(map(str, VERSION))
        self.notice = ""
        self.count, self.slots = load_layout(CONFIG)
        self.callsign = load_callsign(CALL_FILE)
        self.page_start = monotonic()
        self.camera = Camera()
        self.slot_cameras = [
            Camera(CONFIG.with_name(f"camera-{i+1}.json")) for i in range(8)
        ]
        self.weather = Weather()
        self.iss = ISSFeed()
        self.locator = load_locator(LOCATOR)
        self.solar = SolarFeed()
        self.cluster = Cluster()
        self.filters = load_filter(FILTER_FILE)
        self.flags = {}
        saved = load_skin(SKIN_CONFIG)
        self.rotating = saved == "random"
        self.skin = self.random_skin(None) if self.rotating else saved
        self.preview = self.skin or next(iter(SKINS))
        self.index = 0
        self.screen = "home"
        self.scale = 1
        self.left = self.top = 0
        self.fonts = {}
        self.places = cities()
        self.zones, self.grid = json.loads(zlib.decompress(base64.b64decode(GRID)))
        self.world = tk.PhotoImage(data=WORLD, format="gif")
        self.image = self.world
        self.tick()
        if self.installed and sys.argv[1:] != ["--check"]:
            self.timer = root.after(3000, self.check_updates)

    def resize(self, event):
        self.scale = min(event.width / 800, event.height / 480)
        self.left = (event.width - 800 * self.scale) / 2
        self.top = (event.height - 480 * self.scale) / 2
        self.fonts.clear()
        self.draw()

    def xy(self, x, y):
        return self.left + x * self.scale, self.top + y * self.scale

    def box(self, x, y, w, h, color, callback=None):
        self.panel.create_rectangle(
            *self.xy(x, y), *self.xy(x + w, y + h), fill=color, outline=""
        )
        if callback:
            self.hits.append((x, y, w, h, callback))

    def text(self, x, y, value, size, color=WHITE, width=790, mono=False):
        family = "DejaVu Sans Mono" if mono else "DejaVu Sans"
        pixels = max(1, round(size * self.scale))
        while True:
            key = family, pixels
            if key not in self.fonts:
                self.fonts[key] = Font(family=family, size=-pixels, weight="bold")
            font = self.fonts[key]
            if pixels <= 6 or font.measure(value) <= width * self.scale:
                break
            pixels -= 1
        self.panel.create_text(*self.xy(x, y), text=value, font=font, fill=color)

    def button(
        self, x, y, w, h, title, action, color="#1b4058", ink=WHITE, subtitle=None
    ):
        self.box(x + 3, y + 3, w - 6, h - 6, color, action)
        if subtitle:
            self.text(x + w / 2, y + h / 2 - 9, title, 22, ink, w - 20)
            self.text(x + w / 2, y + h / 2 + 15, subtitle, 11, "#c2dae8", w - 20)
        else:
            self.text(x + w / 2, y + h / 2, title, 21, ink, w - 20)

    def brightness_view(self):
        light = self.light
        if not light.available:
            self.text(400, 265, light.error or "Ovládání jasu není dostupné", 24)
        else:
            for i, label in enumerate(("Den", "Noc", "Auto 22–7 h")):
                self.button(
                    10 + i * 260,
                    126,
                    260,
                    65,
                    label,
                    lambda v=i: self.set_mode(v),
                    "#146761" if i == light.mode else "#1b4058",
                )
            for key, y, label in (("day", 230, "Den"), ("night", 306, "Noc")):
                value = getattr(light, key)
                self.text(69, y, label, 23)
                self.text(730, y, f"{value} %", 23)
                x = 145 + (value - 5) * 505 / 95
                self.box(145, y - 5, 505, 10, "#39576c")
                self.box(145, y - 5, x - 145, 10, ACCENT)
                self.panel.create_oval(
                    *self.xy(x - 18, y - 18),
                    *self.xy(x + 18, y + 18),
                    fill=ACCENT,
                    outline="",
                )
            self.button(
                10,
                346,
                780,
                62,
                "Zesvětlit na 30 s při dotyku • "
                + ("Zapnuto" if light.boost else "Vypnuto"),
                self.toggle_boost,
                "#146761" if light.boost else "#1b4058",
            )
        self.button(10, 410, 780, 66, "Hotovo", self.hide_menu)

    def set_mode(self, mode):
        self.light.mode = mode
        self.light.save()
        self.light.apply(datetime.now().hour)
        self.draw()

    def toggle_boost(self):
        self.light.boost = not self.light.boost
        self.set_mode(self.light.mode)

    def palette_view(self):
        # The spectrum is static. Cache it so dragging only redraws the controls.
        width, height = max(2, round(510 * self.scale)), max(2, round(162 * self.scale))
        if getattr(self, "spectrum_size", None) != (width, height):
            hues = [colorsys.hsv_to_rgb(x / (width - 1), 1, 1) for x in range(width)]
            row = self.hue_bytes(hues)
            pixels = bytearray()
            for y in range(height):
                t = y / (height - 1)
                ramp = [round(255 * (t + (1 - t) * n / 255)) for n in range(256)]
                pixels.extend(row.translate(bytes(ramp)))
            self.spectrum = tk.PhotoImage(
                data=f"P6\n{width} {height}\n255\n".encode() + pixels, format="PPM"
            )
            self.spectrum_size = (width, height)
        self.panel.create_image(*self.xy(24, 136), anchor="nw", image=self.spectrum)
        h, s, v = self.hsv
        color = hsv_hex(h, s, v)
        for i in range(102):
            self.box(24 + i * 5, 326, 5.5, 42, hsv_hex(h, s, i / 101))
        for x, y in ((24 + h * 510, 136 + (1 - s) * 162), (24 + v * 510, 347)):
            for r, ink in ((12, "black"), (10, "white")):
                self.panel.create_oval(
                    *self.xy(x - r, y - r), *self.xy(x + r, y + r), outline=ink, width=2
                )
        self.box(558, 136, 224, 232, TILE)
        name, analog, _ = self.slots[self.index]
        self.text(
            670, 160, "Cluster" if name == "cluster" else city(name), 20, color, 212
        )
        now = localize(
            datetime.now().astimezone(), "UTC" if name == "cluster" else name
        )
        if name == "cluster":
            self.text(670, 248, "14.285 SSB", 28, color, 205, True)
        elif analog:
            self.dial(670, 248, 62, now, color)
        else:
            self.text(670, 248, now.strftime("%H:%M:%S"), 40, color, 210, True)
        self.box(583, 330, 38, 24, color)
        self.text(690, 342, color, 21, WHITE, 140, True)
        self.button(10, 390, 310, 82, "Zrušit", lambda: self.show("style"))
        self.button(
            320, 390, 470, 82, "Použít barvu", lambda: self.choose(2, color), "#146761"
        )

    @staticmethod
    def hue_bytes(hues):
        return bytes(round(c * 255) for rgb in hues for c in rgb)

    def press(self, event):
        if self.screen == "palette":
            x, y = (event.x - self.left) / self.scale, (event.y - self.top) / self.scale
            if 8 <= x <= 550 and 121 <= y <= 382:
                self.dragging = "spectrum" if y < 312 else "value"
                self.slide(event)
            return
        if self.screen != "brightness" or not self.light.available:
            return
        y = (event.y - self.top) / self.scale
        x = (event.x - self.left) / self.scale
        if 110 <= x <= 685 and 193 <= y <= 343:
            self.dragging = "day" if y < 268 else "night"
            self.slide(event)

    def slide(self, event):
        if not self.dragging:
            return
        x = (event.x - self.left) / self.scale
        if self.screen == "palette":
            position = max(0, min(1, (x - 24) / 510))
            if self.dragging == "spectrum":
                self.hsv[0] = position
                self.hsv[1] = max(
                    0, min(1, 1 - ((event.y - self.top) / self.scale - 136) / 162)
                )
            else:
                self.hsv[2] = position
            self.draw()
            return
        value = max(5, min(100, round(5 + (x - 145) * 95 / 505)))
        setattr(self.light, self.dragging, value)
        self.light.apply(datetime.now().hour, value)
        self.draw()

    def tap(self, event):
        if self.dragging:
            self.slide(event)
            self.dragging = None
            if self.screen == "palette":
                return
            self.light.save()
            self.light.apply(datetime.now().hour)
            self.draw()
            return
        if self.screen != "brightness" and self.light.available and self.light.boost:
            self.light.boost_until = monotonic() + 30
            self.light.apply(datetime.now().hour)
        x, y = (event.x - self.left) / self.scale, (event.y - self.top) / self.scale
        for a, b, w, h, action in reversed(self.hits):
            if a <= x < a + w and b <= y < b + h:
                action()
                return
        if self.screen == "map" and 120 <= y < 420:
            self.map_select(event)

    def callsign_view(self):
        self.text(
            320, 150, self.draft or "Zadejte volací značku", 29, ACCENT, 600, True
        )
        self.text(716, 150, f"{len(self.draft)} / {CALL_LIMIT}", 17)
        for row, keys in enumerate(CALL_ROWS):
            for col, key in enumerate(keys):
                self.button(
                    10 + 78 * col,
                    180 + 57 * row,
                    78,
                    57,
                    key,
                    lambda k=key: self.type_call(k),
                )
        self.button(10, 408, 170, 68, "Zrušit", lambda: self.show("menu"))
        self.button(180, 408, 180, 68, "Vymazat", lambda: self.type_call("clear"))
        self.button(360, 408, 180, 68, "Smazat znak", lambda: self.type_call("back"))
        self.button(540, 408, 250, 68, "Uložit", self.save_callsign, "#146761")

    def type_call(self, key):
        if key == "clear":
            self.draft = ""
        elif key == "back":
            self.draft = self.draft[:-1]
        elif len(self.draft) < CALL_LIMIT:
            self.draft += key
        self.draw()

    def save_callsign(self):
        try:
            CALL_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = CALL_FILE.with_suffix(".tmp")
            tmp.write_text(self.draft)
            tmp.replace(CALL_FILE)
        except OSError:
            self.notice = "Značku nelze uložit"
            self.draw()
            return
        self.callsign = self.draft
        self.notice = ""
        self.hide_menu()

    def header_details(self, now, date_color, subtitle_color, subtitle):
        self.text(
            542, 30 if self.callsign else 44, readings(now)[1], 24, date_color, 326
        )
        if self.callsign:
            self.text(542, 66, self.callsign, 29, WHITE, 326, True)
        self.text(
            542,
            99 if self.callsign else 81,
            self.light.error or self.notice or subtitle,
            15,
            subtitle_color,
            330,
        )

    def show(self, screen):
        if screen == "filters":
            self.tab = "BAND" if self.skin in FEEDS else "Aktivity"
            self.selected = {k: v.copy() for k, v in self.filters.items()}
        if screen == "callsign":
            self.draft = self.callsign
        if screen == "palette":
            rgb = bytes.fromhex(resolve_color(self.slots[self.index][2])[1:])
            self.hsv = list(colorsys.rgb_to_hsv(*(c / 255 for c in rgb)))
        if screen == "brightness":
            self.light.boost_until = 0
            self.light.apply(datetime.now().hour)
        self.page_start = monotonic()
        self.screen = screen
        self.dialog = screen != "home"
        self.draw()

    def hide_menu(self):
        self.show("home")

    def save(self):
        try:
            CONFIG.parent.mkdir(parents=True, exist_ok=True)
            tmp = CONFIG.with_suffix(".tmp")
            tmp.write_text(json.dumps(dict(count=self.count, slots=self.slots)))
            tmp.replace(CONFIG)
            self.notice = ""
        except OSError:
            self.notice = "Nastavení se nepodařilo uložit"
        self.hide_menu()

    def choose(self, field, value):
        self.slots[self.index][field] = value
        self.save()

    def select_skin(self, key):
        try:
            SKIN_CONFIG.parent.mkdir(parents=True, exist_ok=True)
            tmp = SKIN_CONFIG.with_suffix(".tmp")
            tmp.write_text(key or "classic")
            tmp.replace(SKIN_CONFIG)
        except OSError:
            self.notice = "Vzhled se nepodařilo uložit"
            self.hide_menu()
            return False
        self.rotating = key == "random"
        self.skin = self.random_skin(self.skin) if self.rotating else key
        if self.skin:
            self.preview = self.skin
        self.notice = ""
        self.hide_menu()
        return True

    def random_skin(self, current):
        choices = [
            key
            for key in SKINS
            if key != current
            and (key != "camera" or self.camera.choice)
            and (key != "weather" or self.weather.place)
            and (key != "iss" or self.locator)
        ]
        return random.choice(choices) if choices else current

    def rotate_if_due(self):
        if (
            self.rotating
            and self.screen == "home"
            and monotonic() - self.page_start >= 60
        ):
            self.skin = self.random_skin(self.skin)
            self.preview = self.skin
            self.page_start = monotonic()

    def browse(self, step):
        keys = list(SKINS)
        self.preview = keys[(keys.index(self.preview) + step) % len(keys)]
        self.show("skins")

    def gallery(self, now):
        self.hits = []
        self.text(
            400,
            25,
            f"{SKINS[self.preview][0]}   ·   {list(SKINS).index(self.preview)+1} / {len(SKINS)}",
            22,
        )
        scale, left, top = self.scale, self.left, self.top
        self.left, self.top = self.xy(120, 49)
        self.scale *= 0.7
        try:
            self.render_skin(self.preview, now)
        finally:
            self.scale, self.left, self.top = scale, left, top
        self.button(5, 144, 106, 140, "‹", lambda: self.browse(-1))
        self.button(689, 144, 106, 140, "›", lambda: self.browse(1))
        self.button(8, 397, 222, 77, "Zpět", lambda: self.show("appearance"))
        self.button(
            230,
            397,
            220,
            77,
            "Zastavit" if self.rotating else "Náhodný",
            lambda: self.select_skin(self.skin if self.rotating else "random"),
            "#87394a" if self.rotating else "#1b4058",
            subtitle="Střídání po 1 minutě",
        )
        self.button(
            450,
            397,
            342,
            77,
            "Použít skin",
            (
                (lambda: self.edit_place(True))
                if self.preview == "camera"
                else (
                    self.edit_place
                    if self.preview == "weather"
                    else (
                        self.edit_locator
                        if self.preview == "iss"
                        else lambda: self.select_skin(self.preview)
                    )
                )
            ),
            "#146761",
        )

    def cluster_kinds(self):
        if self.screen == "skins":
            key = self.preview
        elif self.screen == "home":
            key = self.skin
            if not key and any(s[0] == "cluster" for s in self.slots[: self.count]):
                return self.filters["Aktivity"]
        else:
            return set()
        return (
            self.filters["Aktivity"]
            if key == "outdoor"
            else ({key} if key in FEEDS else set())
        )

    def filter_view(self):
        for i, k in enumerate(OPTIONS):
            count = len(self.selected[k])
            self.button(
                8 + i * 261,
                122,
                261,
                58,
                f"{k}  {count}/{len(OPTIONS[k])}",
                lambda tab=k: self.switch_tab(tab),
                "#176375" if self.tab == k else TILE,
                WHITE if count else "#ff9187",
            )
        choices = OPTIONS[self.tab]
        cols = 4 if self.tab == "BAND" else 3
        height = 224 / math.ceil(len(choices) / cols)
        width = 784 / cols
        for i, k in enumerate(choices):
            active = k in self.selected[self.tab]
            self.button(
                8 + i % cols * width,
                180 + i // cols * height,
                width,
                height,
                k,
                lambda key=k: self.flip(key),
                "#146761" if active else TILE,
                WHITE if active else "#98aec0",
            )
        self.button(8, 407, 155, 68, "Zrušit", self.hide_menu)
        self.button(163, 407, 145, 68, "Vše", lambda: self.flip("all"))
        self.button(308, 407, 165, 68, "Žádné", lambda: self.flip("none"))
        empty = next((k for k in OPTIONS if not self.selected[k]), None)
        self.button(
            473,
            407,
            318,
            68,
            "Vyber: " + empty if empty else "Uložit filtr",
            self.store_filter,
        )

    def switch_tab(self, tab):
        self.tab = tab
        self.draw()

    def flip(self, key):
        if key == "all":
            self.selected[self.tab] = set(OPTIONS[self.tab])
        elif key == "none":
            self.selected[self.tab].clear()
        else:
            self.selected[self.tab].symmetric_difference_update({key})
        self.draw()

    def store_filter(self):
        for tab, values in self.selected.items():
            if not values:
                self.switch_tab(tab)
                return
        try:
            FILTER_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = FILTER_FILE.with_suffix(".tmp")
            tmp.write_text(json.dumps({k: sorted(v) for k, v in self.selected.items()}))
            tmp.replace(FILTER_FILE)
            self.filters = self.selected
        except OSError:
            self.notice = "Filtr nelze uložit"
        self.hide_menu()

    def scene(self, kind, sky, light):
        # Illustrated landscape in a 260 x 132 canvas area.
        def polygon(points, color):
            self.panel.create_polygon(
                *(self.xy(x, y) for x, y in points), fill=color, outline=""
            )

        def line(points, color, width=2):
            self.panel.create_line(
                *(self.xy(x, y) for x, y in points),
                fill=color,
                width=max(1, width * self.scale),
            )

        self.box(0, 120, 260, 132, sky)
        self.panel.create_oval(
            *self.xy(159, 133), *self.xy(221, 195), fill=light, outline=""
        )
        polygon(
            [
                (0, 198),
                (50, 145),
                (90, 177),
                (129, 139),
                (190, 190),
                (230, 153),
                (260, 182),
                (260, 250),
                (0, 250),
            ],
            "#42627a",
        )
        polygon(
            [(100, 167), (129, 139), (160, 166), (136, 156), (128, 163), (119, 154)],
            "#eff4f7",
        )
        polygon(
            [
                (0, 199),
                (64, 165),
                (140, 206),
                (203, 183),
                (260, 196),
                (260, 252),
                (0, 252),
            ],
            "#214152",
        )
        dark = "#0b202e"
        polygon(
            [(0, 213), (89, 196), (179, 214), (260, 202), (260, 252), (0, 252)], dark
        )

        def pine(x, y, h):
            for i in range(3):
                top = y - h + i * h * 0.21
                d = h * (0.16 + 0.045 * i)
                polygon(
                    [(x, top), (x - d, top + h * 0.48), (x + d, top + h * 0.48)], dark
                )

        for x in (8, 28, 219, 245):
            pine(x, 225, 42 + x % 29)
        if kind == "BOTA":
            polygon(
                [(48, 210), (61, 177), (73, 171), (148, 171), (164, 207)], "#a49e88"
            )
            self.box(69, 182, 74, 8, dark)
            self.box(117, 192, 19, 17, dark)
        elif kind == "TOTA":
            for y in range(150, 205, 14):
                line([(75, y), (111, y + 14), (111, y), (75, y + 14), (75, y)], dark, 3)
            self.box(68, 142, 50, 12, dark)
            polygon([(62, 142), (93, 126), (124, 142)], dark)
        elif kind == "POTA":
            for x, h in ((55, 63), (86, 86), (118, 56), (144, 65), (189, 41)):
                pine(x, 216, h)
            polygon([(127, 197), (137, 197), (173, 222), (132, 222)], light)
        elif kind == "outdoor":
            for x in (47, 71, 188):
                pine(x, 212, 60)
            polygon([(77, 214), (112, 169), (171, 214)], light)
            polygon([(112, 169), (133, 214), (171, 214)], "#d77f51")
            polygon([(112, 184), (97, 214), (119, 214)], dark)
        else:
            line([(82, 206), (82, 149), (152, 207)], dark, 3)
            line([(82, 149), (37, 205)], dark)
            if kind == "SOTA":
                polygon([(83, 148), (117, 155), (83, 163)], light)
            else:
                for y in (144, 153, 162):
                    line([(60, y), (105, y)], dark, 3)
        self.text(130, 234, kind.upper(), 18, light, 246)

    def cluster_skin(self, kind, now, sky, ink, accent):
        self.scene(kind, sky, accent)
        utc = localize(now, "UTC")
        self.box(260, 120, 540, 132, TILE)
        self.text(530, 165, utc.strftime("%H:%M:%S"), 61, ink, 515, True)
        self.text(530, 222, "UTC   ·   " + readings(utc)[1], 19, WHITE, 510)
        self.spot_list(now, 0, 252, 800, 228, ink)
        if self.screen == "home":
            self.hits.append((0, 120, 800, 360, lambda: self.show("filters")))

    def spot_list(self, now, x, y, w, h, ink):
        kinds = self.cluster_kinds()
        broken = sorted(kinds & self.cluster.errors)
        pending = kinds & self.cluster.pending
        rows = list(
            visible_spots(
                [s for k in sorted(kinds) for s in self.cluster.rows.get(k, [])],
                now.timestamp(),
            )
        )
        unfiltered = bool(rows)
        rows = [s for s in rows if passes_filter(s, self.filters)]
        wide = w >= 700
        heading = "Outdoor  ·  MHz"
        if broken:
            heading = "Výpadek: " + ", ".join(broken)
        if wide and not broken:
            for pos, title in (
                (117, "ZNAČKA"),
                (262, "MHz"),
                (370, "MÓD"),
                (460, "AKCE"),
                (608, "REFERENCE"),
                (750, "UTC"),
            ):
                self.text(x + pos, y + 17, title, 14, ink)
        else:
            self.text(
                x + w / 2, y + 17, heading, 15, "#ffb789" if broken else ink, w - 14
            )
        if not rows:
            msg = (
                "Načítám…"
                if pending
                else (
                    "Mimo filtr"
                    if unfiltered
                    else "Zdroj nedostupný" if broken else "Bez spotů za 2 h"
                )
            )
            self.text(x + w / 2, y + h * 0.54, msg, 19, WHITE, w - 16)
            return
        n = max(1, int((h - 35) / (38 if wide else 68)))
        page = int((monotonic() - self.page_start) / 10) % math.ceil(len(rows) / n)
        height = (h - 36) / n
        for i, s in enumerate(rows[page * n : page * n + n]):
            cy = y + 33 + (i + 0.5) * height
            if i % 2 == 0:
                self.box(x + 5, cy - height / 2, w - 10, height - 1, "#162f44")
            stamp = datetime.fromtimestamp(s.stamp, timezone.utc).strftime("%H:%M")
            fy = cy if wide else cy - 13
            if s.country in FLAGS:
                size = max(1, round(self.scale * 3))
                key = s.country, size
                if key not in self.flags:
                    flag = tk.PhotoImage(data=FLAGS[s.country], format="gif")
                    self.flags[key] = flag.zoom(size).subsample(3)
                self.panel.create_image(*self.xy(x + 24, fy), image=self.flags[key])
            else:
                self.text(x + 24, fy, "?", 15)
            if wide:
                for pos, width, value, color in (
                    (117, 145, s.call, WHITE),
                    (262, 128, s.mhz, ink),
                    (370, 78, s.mode, WHITE),
                    (460, 88, s.kind, ink),
                    (608, 192, s.ref, WHITE),
                    (750, 84, stamp, WHITE),
                ):
                    self.text(x + pos, cy, value, 18, color, width)
            else:
                self.text(
                    x + (w + 37) / 2, fy, s.call + "  ·  " + s.kind, 19, ink, w - 50
                )
                self.text(
                    x + w / 2,
                    cy + 12,
                    f"{s.mhz}  {s.mode}  {stamp}Z",
                    17,
                    WHITE,
                    w - 16,
                )

    def edit_locator(self):
        self.locator_return = self.screen
        self.draft = self.locator
        self.show("locator")

    def save_locator(self):
        try:
            maidenhead(self.draft)
        except ValueError:
            return
        try:
            LOCATOR.parent.mkdir(parents=True, exist_ok=True)
            tmp = LOCATOR.with_suffix(".tmp")
            tmp.write_text(self.draft)
            tmp.replace(LOCATOR)
        except OSError:
            self.notice = "Lokátor nelze uložit"
            self.draw()
            return
        self.locator = self.draft
        self.select_skin("iss")

    def locator_view(self):
        size = len(self.draft)
        self.text(219, 149, "Lokátor  ·  4, 6 nebo 8 znaků", 21)
        self.text(590, 149, self.draft + "_" * (8 - size), 29, ACCENT, 360, True)
        rows = ("1234567890", "ABCDEFGHI", "JKLMNOPQR", "STUVWX")
        valid = (
            "ABCDEFGHIJKLMNOPQR"
            if size < 2
            else (
                "0123456789"
                if size in (2, 3, 6, 7)
                else "ABCDEFGHIJKLMNOPQRSTUVWX" if size < 6 else ""
            )
        )
        for row, keys in enumerate(rows):
            for col, k in enumerate(keys):
                enabled = k in valid
                self.button(
                    10 + 78 * col,
                    180 + 57 * row,
                    78,
                    57,
                    k,
                    (lambda key=k: self.type_call(key)) if enabled else None,
                    "#1b4058" if enabled else "#10202c",
                    WHITE if enabled else "#536375",
                )
        self.button(10, 408, 170, 68, "Zrušit", lambda: self.show(self.locator_return))
        self.button(180, 408, 180, 68, "Vymazat", lambda: self.type_call("clear"))
        self.button(360, 408, 180, 68, "Smazat znak", lambda: self.type_call("back"))
        self.button(
            540,
            408,
            250,
            68,
            "Použít ISS",
            self.save_locator,
            "#146761" if size in (4, 6, 8) else TILE,
        )

    def iss_view(self, now):
        if self.screen == "home":
            self.hits.append((0, 120, 800, 360, self.edit_locator))
        if getattr(self, "iss_scale", None) != self.scale:
            self.iss_scale = self.scale
            ratio = Fraction(self.scale).limit_denominator(10)
            picture = tk.PhotoImage(data=ORBIT_MAP, format="gif")
            self.orbit_image = picture
            if ratio != 1:
                src = picture
                # Upscale one axis at a time to limit peak memory on the Pi.
                factor = max(1, ratio.numerator)
                src = src.zoom(factor, 1).subsample(ratio.denominator, 1)
                self.orbit_image = src.zoom(1, factor).subsample(1, ratio.denominator)
        self.panel.create_image(*self.xy(400, 228), image=self.orbit_image)

        def project(coords):
            lat, lon = coords
            return 400 + lon * self.orbit_image.width() / (
                360 * self.scale
            ), 228 - lat * self.orbit_image.height() / (180 * self.scale)

        def dot(x, y, r, color):
            self.panel.create_oval(
                *self.xy(x - r, y - r), *self.xy(x + r, y + r), fill=color, outline=""
            )

        stamp = now.timestamp()
        orbit = self.iss.orbit
        utc = localize(now, "UTC")
        self.text(124, 371, utc.strftime("%H:%M:%S"), 40, WHITE, 220, True)
        self.text(124, 412, "UTC   ·   " + (self.locator or "ISS"), 18, ACCENT, 233)
        if self.locator:
            x, y = project(maidenhead(self.locator))
            dot(x, y, 7, BG)
            dot(x, y, 5, "#ffc56d")
        if not orbit or abs(orbit.epoch - stamp) > 3 * 86400:
            self.text(
                518,
                385,
                "Načítám dráhu ISS…" if self.iss.pending else "Dráha ISS nedostupná",
                22,
                WHITE,
                485,
            )
            self.text(400, 456, "Klepnutím na mapu změníte lokátor", 16, ACCENT)
            return
        for offset in range(-2700, 2701, 60):
            x, y = project(orbit.subpoint(stamp + offset))
            dot(x, y, 2, "#94ecff" if offset > 0 else "#547caa")
        x, y = project(orbit.subpoint(stamp))
        dot(x, y, 9, BG)
        dot(x, y, 6, "#ff786e")
        self.text(x + 26 if x < 755 else x - 26, y, "ISS", 16, WHITE)
        if self.locator:
            times = self.iss.predict(stamp, self.locator)
            if times:
                rise, end = times
                active = rise <= stamp
                target = end if active else rise
                event = datetime.fromtimestamp(target, timezone.utc)
                remaining = max(0, int(target - stamp))
                countdown = (
                    f"{remaining//3600:02}:{remaining//60%60:02}:{remaining%60:02}"
                )
                label = (
                    "ISS nad obzorem  ·  konec za " if active else "Další přelet za "
                )
                self.text(522, 365, label + countdown, 22, ACCENT, 511)
                self.text(
                    522,
                    407,
                    event.astimezone().strftime("%d. %m.  %H:%M:%S místní")
                    + "   /   "
                    + event.strftime("%H:%M:%S UTC"),
                    19,
                    WHITE,
                    521,
                )
            else:
                self.text(522, 385, "Bez přeletu v příštích 24 h", 22, WHITE, 495)
        else:
            self.text(522, 385, "Pro výpočet zadejte lokátor", 21, ACCENT, 498)
        epoch = datetime.fromtimestamp(orbit.epoch, timezone.utc)
        self.text(
            400,
            458,
            "ISS   ·   TLE "
            + epoch.strftime("%d. %m. %H:%M UTC")
            + "     /     "
            + ("Starší data" if stamp - orbit.epoch > 86400 else "SGP4")
            + "     /     Lokátor: klepněte na mapu",
            15,
            "#acc6db",
            770,
        )

    def solar_view(self, key, now, face, ink, accent):
        feed = self.solar

        def value(k):
            raw = feed.values.get(k, "")
            return "—" if raw.lower() in ("", "n/a", "norpt", "no report") else raw

        utc = localize(now, "UTC")
        self.text(151, 155, utc.strftime("%H:%M:%S"), 40, WHITE, 260, True)
        self.text(288, 157, "UTC", 16, ink)
        title = {
            "solar": "SLUNEČNÍ AKTIVITA",
            "hf": "PODMÍNKY ŠÍŘENÍ  /  KV",
            "vhf": "AURORA  /  SPORADICKÁ E",
        }[key]
        self.text(559, 155, title, 21, ink, 450)
        self.box(18, 187, 764, 2, face)
        if key == "solar":
            for radius, color in (
                (103, "#341c25"),
                (92, "#58252a"),
                (81, "#b74323"),
                (76, "#fa7327"),
                (63, "#ffa536"),
                (51, "#ffca50"),
            ):
                self.panel.create_oval(
                    *self.xy(132 - radius, 313 - radius),
                    *self.xy(132 + radius, 313 + radius),
                    fill=color,
                    outline="",
                )
            for i in range(24):
                angle = i * math.pi / 12

                def point(r):
                    return self.xy(132 + r * math.cos(angle), 313 + r * math.sin(angle))

                self.panel.create_line(
                    *point(87),
                    *point(101 if i % 2 == 0 else 94),
                    width=max(1, 2 * self.scale),
                    fill=accent,
                )
            self.text(132, 294, "SFI", 20, "#702812")
            self.text(132, 334, value("solarflux"), 42, "#401420", 118, True)
            for i, (name, field) in enumerate(
                (
                    ("Sluneční skvrny", "sunspots"),
                    ("X-ray", "xray"),
                    ("Vítr · km/s", "solarwind"),
                    ("A-index", "aindex"),
                    ("K-index", "kindex"),
                    ("Bz · nT", "magneticfield"),
                )
            ):
                x, y = 260 + i % 3 * 175, 204 + i // 3 * 113
                self.box(x, y, 167, 105, face)
                self.text(x + 83, y + 26, name, 16, ink, 150)
                self.text(x + 83, y + 66, value(field), 32, WHITE, 152, True)
        elif key == "hf":
            for x, label in ((121, "PÁSMO"), (319, "DEN"), (513, "NOC")):
                self.text(x, 210, label, 16, ink)
            for i, name in enumerate(("80m-40m", "30m-20m", "17m-15m", "12m-10m")):
                y = 249 + i * 50
                self.text(121, y, name.replace("m-", "–").replace("m", " m"), 23, WHITE)
                for x, period in ((319, "day"), (513, "night")):
                    raw = value((name, period))
                    label, color = {
                        "good": ("Dobré", "#70ebba"),
                        "fair": ("Průměrné", "#ffce75"),
                        "poor": ("Slabé", "#ff9386"),
                    }.get(raw.lower(), (raw, WHITE))
                    self.box(x - 93, y - 22, 186, 44, face)
                    self.box(x - 93, y - 22, 4, 44, color)
                    self.text(x, y, label, 20, color, 170)
            for i, (label, field) in enumerate(
                (("SFI", "solarflux"), ("K-index", "kindex"), ("Šum", "signalnoise"))
            ):
                self.text(699, 218 + i * 76, label, 15, ink)
                self.text(699, 250 + i * 76, value(field), 24, WHITE, 148, True)
        else:
            for i in range(88):
                x = 23 + i * 3
                y = 259 + 24 * math.sin(i / 15) + 12 * math.sin(i / 7)
                self.box(x, y, 3, 342 - y, ("#21445f", "#285775", "#305082")[i // 30])
                self.box(
                    x, y, 3, 6 + 10 * (1 + math.sin(i / 6)), ink if i < 50 else accent
                )
            self.panel.create_polygon(
                *(
                    self.xy(x, y)
                    for x, y in [
                        (22, 347),
                        (22, 313),
                        (76, 280),
                        (129, 327),
                        (211, 265),
                        (287, 327),
                        (287, 347),
                    ]
                ),
                fill="#191a35",
                outline="",
            )
            self.text(155, 364, "Geomagnetické pole", 16, accent)
            field = value("geomagfield")
            self.text(
                155,
                394,
                {"UNSETTLD": "Neklidné", "QUIET": "Klidné", "ACTIVE": "Aktivní"}.get(
                    field.upper(), field
                ),
                22,
                ink,
                257,
            )
            self.text(155, 420, "K-index  " + value("kindex"), 16, WHITE)
            for i, (label, area) in enumerate(
                (
                    ("Aurora · sever", "northern_hemi"),
                    ("Es · Evropa", "europe"),
                    ("Es · Evropa 6 m", "europe_6m"),
                    ("Es · Evropa 4 m", "europe_4m"),
                    ("Es · Sev. Amerika", "north_america"),
                )
            ):
                y = 201 + i * 46
                self.box(303, y, 480, 42, face)
                raw = value(("E-Skip" if i else "vhf-aurora", area))
                status = {"band closed": "Zavřeno", "band open": "Otevřeno"}.get(
                    raw.lower(), raw
                )
                self.text(424, y + 21, label, 18, WHITE, 232)
                self.text(
                    658, y + 21, status, 18, accent if status == "Zavřeno" else ink, 224
                )
        self.text(157, 457, "HAMQSL.com  ·  N0NBH", 16, ink)
        stale = feed.failed or (
            feed.stamp and (utc - feed.stamp).total_seconds() > 14400
        )
        if feed.stamp:
            status = (
                "Starší data  ·  " if stale else "Data  ·  "
            ) + feed.stamp.strftime("%d. %m. %Y   %H:%M UTC")
        else:
            status = "Data nedostupná" if feed.failed else "Načítám data…"
        self.text(555, 457, status, 16, "#ff977e" if stale else WHITE, 455)

    def camera_results(self, query):
        catalog = camera_catalog()
        needle = simple_name(query)
        direct = [
            item for item in catalog if needle and needle in simple_name(item["name"])
        ]
        try:
            places = search_places(query)
        except Exception:
            if not direct:
                raise
            places = []
        return catalog, direct + places

    def list_cameras(self, p):
        if "file" in p:
            try:
                (
                    self.camera
                    if self.camera_slot is None
                    else self.slot_cameras[self.camera_slot]
                ).choose(p)
            except OSError:
                self.notice = "Kameru nelze uložit"
                self.draw()
                return
            if self.camera_slot is None:
                self.select_skin("camera")
            else:
                self.choose(0, "camera")
            return
        self.previous_list = (self.found, self.page)
        self.found = nearby(p, self.catalog)
        self.page = 0
        self.search_hint = "Do 100 km není kamera ČHMÚ"
        self.draw()

    def previous_results(self):
        if self.camera_search and self.previous_list is not None:
            self.found, self.page = self.previous_list
            self.previous_list = None
            self.draw()
        else:
            self.show("place")

    def camera_view(self, now):
        if self.screen == "home":
            self.hits.append((0, 120, 800, 360, lambda: self.edit_place(True)))
        cam = self.camera
        if not cam.choice:
            self.text(400, 218, "Webkamery ČHMÚ", 34, ACCENT)
            self.text(400, 293, "Vyhledejte kameru nebo obec v Česku", 24)
            self.text(
                400,
                355,
                "Po výběru obce se kamery seřadí podle vzdálenosti",
                17,
                "#b2cadb",
            )
            return
        item = cam.choice
        self.box(580, 126, 214, 348, "#102d40")
        self.text(687, 156, "ČHMÚ", 18, ACCENT)
        self.text(687, 202, item["name"], 24, WHITE, 202)
        self.text(687, 241, f'{item["smer"]}  ·  {item["vyska"]} m', 17, "#c0d8e6", 194)
        self.text(
            687,
            362,
            now.astimezone(timezone.utc).strftime("%H:%M:%S UTC"),
            19,
            WHITE,
            194,
            True,
        )
        self.button(
            588,
            393,
            198,
            70,
            "Změnit kameru",
            lambda: self.edit_place(True) if self.screen == "home" else None,
        )
        self.camera_image(cam, 290, 300, 568, 352)
        if not cam.frame:
            return
        data, stamp, fmt = cam.frame
        late = cam.failed or (stamp and now.timestamp() - stamp > 1200)
        self.text(
            687,
            286,
            "Starší snímek" if late else "Náhled" if fmt == "gif" else "Snímek",
            16,
            "#ffbf77" if late else ACCENT,
        )
        label = (
            datetime.fromtimestamp(stamp, timezone.utc)
            .astimezone()
            .strftime("%d. %m.  %H:%M")
            if stamp
            else "Čas neznámý"
        )
        self.text(687, 314, label, 19, WHITE, 193)

    def slot_options(self):
        name = self.slots[self.index][0]
        self.text(400, 165, f"Obsah okna {self.index+1}", 24, ACCENT)
        for i, (label, action, active) in enumerate(
            (
                (
                    "Hodiny",
                    lambda: self.show("map"),
                    name not in ("camera", "cluster"),
                ),
                (
                    "Cluster",
                    lambda: (
                        self.show("filters")
                        if name == "cluster"
                        else self.choose(0, "cluster")
                    ),
                    name == "cluster",
                ),
                (
                    "Webkamera",
                    lambda: self.edit_place(True, self.index),
                    name == "camera",
                ),
            )
        ):
            self.button(
                8 + 261 * i,
                208,
                261,
                135,
                label,
                action,
                "#146761" if active else TILE,
                subtitle=(
                    "Filtr aktivit"
                    if active and i == 1
                    else "Změnit kameru" if active and i == 2 else None
                ),
            )
        if name == "cluster":
            self.button(8, 365, 392, 100, "Vzhled a barvy", lambda: self.show("style"))
            self.button(400, 365, 392, 100, "Zpět k hodinám", self.hide_menu)
        else:
            self.button(8, 365, 784, 100, "Zpět k hodinám", self.hide_menu)

    def camera_image(self, cam, x, y, w, h):
        if not cam.frame:
            msg = (
                "Vyberte kameru"
                if not cam.choice
                else "Kamera nedostupná" if cam.failed else "Načítám snímek…"
            )
            self.text(x, y, msg, 20, WHITE, w - 10)
            return
        data, stamp, fmt = cam.frame
        size = (self.scale, w, h)
        if getattr(cam, "raw", None) is not data or cam.size != size:
            try:
                photo = tk.PhotoImage(data=data, format=fmt)
                ratio = min(
                    w * self.scale / photo.width(), h * self.scale / photo.height()
                )
                n, d = max(
                    ((int(ratio * d), d) for d in range(1, 17)),
                    key=lambda pair: pair[0] / pair[1],
                )
                n = max(1, n)
                if n != d:
                    photo = photo.zoom(n, 1).subsample(d, 1).zoom(1, n).subsample(1, d)
                cam.photo = photo
                cam.size = size
                cam.raw = data
            except tk.TclError:
                cam.frame = None
                cam.failed = True
                return
        self.panel.create_image(*self.xy(x, y), image=cam.photo)

    def camera_tile(self, i, now, x, y, w, h, ink):
        cam = self.slot_cameras[i]
        self.box(x + 3, y + 3, w - 6, h - 6, TILE, lambda: self.open_slot(i))
        title = (
            cam.choice["name"] + " · " + cam.choice["smer"]
            if cam.choice
            else "Webkamera"
        )
        self.text(x + w / 2, y + 18, title, 18, ink, w - 16)
        self.camera_image(cam, x + w / 2, y + h / 2 + 3, w - 10, h - 62)
        stamp = cam.frame[1] if cam.frame else None
        label = (
            datetime.fromtimestamp(stamp, timezone.utc).astimezone().strftime("%H:%M")
            if stamp
            else "—"
        )
        late = cam.failed or (stamp and now.timestamp() - stamp > 1200)
        self.text(
            x + w / 2,
            y + h - 15,
            "ČHMÚ  ·  " + ("Starší  " if late else "") + label,
            14,
            "#ffbf77" if late else WHITE,
            w - 16,
        )

    def edit_place(self, camera=False, slot=None):
        self.camera_search = camera
        self.camera_slot = slot
        self.previous_list = None
        self.place_return = self.screen
        self.draft = ""
        self.search_hint = (
            "Název kamery nebo obce v Česku"
            if camera
            else "Zadejte obec bez diakritiky"
        )
        self.show("place")

    def place_keyboard(self):
        self.text(362, 150, self.draft or self.search_hint, 25, ACCENT, 700)
        for row, keys in enumerate(("QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM-")):
            for col, k in enumerate(keys):
                self.button(
                    10 + (10 - len(keys)) * 39 + 78 * col,
                    180 + 57 * row,
                    78,
                    57,
                    k,
                    lambda key=k: self.place_key(key),
                )
        self.button(10, 351, 185, 57, "Vymazat", lambda: self.place_key("clear"))
        self.button(195, 351, 370, 57, "Mezera", lambda: self.place_key(" "))
        self.button(565, 351, 225, 57, "Smazat znak", lambda: self.place_key("back"))
        self.button(10, 410, 323, 66, "Zrušit", lambda: self.show(self.place_return))
        ready = len(self.draft.strip()) >= 2
        self.button(
            333,
            410,
            457,
            66,
            "Vyhledat" if ready else "Zadejte alespoň 2 znaky",
            self.find_place if ready else None,
            "#146761" if ready else TILE,
        )

    def place_key(self, k):
        if k == "clear":
            self.draft = ""
        elif k == "back":
            self.draft = self.draft[:-1]
        elif len(self.draft) < 48:
            self.draft += k
        self.draw()

    def find_place(self):
        camera = self.camera_search
        query = self.draft.strip()
        jobs = Queue()
        self.place_jobs = jobs
        self.found = []
        self.page = 0
        self.search_hint = "Vyhledávám…"
        self.show("matches")

        def worker():
            try:
                jobs.put(self.camera_results(query) if camera else search_places(query))
            except Exception:
                jobs.put(None)

        def finish():
            if self.screen != "matches" or self.place_jobs is not jobs:
                return
            if jobs.empty():
                self.root.after(150, finish)
                return
            result = jobs.get()
            if camera and result is not None:
                self.catalog, result = result
            self.found = result or []
            self.search_hint = (
                "Vyhledávání nedostupné"
                if result is None
                else "Žádné výsledky. Zkuste jiný název."
            )
            self.draw()

        Thread(target=worker, daemon=True).start()
        self.root.after(150, finish)

    def place_matches(self):
        if not self.found:
            self.text(400, 265, self.search_hint, 24, WHITE, 750)
        for i, p in enumerate(self.found[self.page : self.page + 4]):
            self.button(
                8,
                124 + i * 70,
                784,
                70,
                p["name"] + "  ·  " + p["smer"] if "file" in p else p["label"],
                lambda choice=p: self.choose_place(choice),
                subtitle=(
                    (
                        "Kamera ČHMÚ · "
                        + p["vyska"]
                        + " m"
                        + (f" · {p['km']:.1f} km" if "km" in p else "")
                    )
                    if "file" in p
                    else f"{p['lat']:.4f}°,  {p['lon']:.4f}°   ·   {p['zone']}"
                ),
            )
        self.button(
            8,
            406,
            280,
            70,
            "Zpět na obce" if self.previous_list is not None else "Upravit název",
            self.previous_results,
        )
        self.button(
            288,
            406,
            178,
            70,
            "Předchozí",
            lambda: self.place_page(-4) if self.page else None,
        )
        self.button(
            466,
            406,
            148,
            70,
            "Další",
            lambda: self.place_page(4) if self.page + 4 < len(self.found) else None,
        )
        self.button(614, 406, 178, 70, "Zrušit", lambda: self.show(self.place_return))

    def place_page(self, step):
        self.page += step
        self.draw()

    def choose_place(self, p):
        if self.camera_search:
            self.list_cameras(p)
            return
        try:
            self.weather.choose(p)
        except OSError:
            self.notice = "Místo nelze uložit"
            self.draw()
            return
        self.select_skin("weather")

    def sky_icon(self, x, y, size, symbol):
        def circle(dx, dy, r, color):
            self.panel.create_oval(
                *self.xy(x + (dx - r) * size, y + (dy - r) * size),
                *self.xy(x + (dx + r) * size, y + (dy + r) * size),
                fill=color,
                outline="",
            )

        night = symbol.endswith("_night")
        if "cloudy" not in symbol or "partly" in symbol:
            circle(-0.28, -0.23, 0.52, "#cbe8ff" if night else "#ffce67")
            if night:
                circle(-0.11, -0.39, 0.43, "#10344c")
        if "clearsky" not in symbol:
            for dx, dy, r in (
                (-0.48, 0.08, 0.32),
                (-0.08, -0.10, 0.47),
                (0.39, 0.04, 0.36),
            ):
                circle(dx, dy, r, "#c8ebf9")
            self.box(
                x - 0.48 * size, y + 0.04 * size, 0.89 * size, 0.36 * size, "#c8ebf9"
            )
        if any(s in symbol for s in ("rain", "snow", "sleet")):
            for i in (-1, 0, 1):
                circle(i * 0.38, 0.7, 0.095, "white" if "snow" in symbol else "#60bbff")

    def weather_view(self, now):
        if self.screen == "home":
            self.hits.append((0, 120, 800, 360, self.edit_place))
        feed = self.weather
        place = feed.place
        hours = feed.hours(now)
        self.text(
            143,
            151,
            now.astimezone(timezone.utc).strftime("%H:%M:%S UTC"),
            24,
            WHITE,
            264,
            True,
        )
        self.text(
            532,
            151,
            (place["name"] + " · " + place["cc"]) if place else "Počasí",
            25,
            ACCENT,
            492,
        )
        if not place or not hours:
            msg = (
                "Vyberte místo pro předpověď"
                if not place
                else "Předpověď nedostupná" if feed.failed else "Načítám předpověď…"
            )
            self.text(400, 288, msg, 28)
            self.text(
                400,
                355,
                (
                    "Klepněte pro výběr místa"
                    if self.screen == "home"
                    else "Místo vyhledáte po klepnutí na Použít skin"
                ),
                19,
                ACCENT,
            )
        else:
            zone = ZoneInfo(place["zone"])
            v = hours[0]
            self.box(14, 183, 376, 125, "#10344c")
            self.sky_icon(90, 244, 63, v["symbol"])
            self.text(260, 227, f'{v["temp"]:.1f} °C', 47, WHITE, 226)
            self.text(260, 279, weather_label(v["symbol"]), 20, ACCENT, 229)
            for i, (label, val) in enumerate(
                (
                    ("Vítr", f'{v["wind"]:.1f} m/s'),
                    ("Vlhkost", f'{v["humidity"]:.0f} %'),
                    ("Tlak", f'{v["pressure"]:.0f} hPa'),
                    ("Srážky za 1 h", f'{v["rain"]:g} mm'),
                )
            ):
                x, y = 490 + 194 * (i % 2), 184 + 64 * (i // 2)
                self.text(x, y + 13, label, 15, "#9bcade")
                self.text(x, y + 39, val, 23, WHITE, 180)
            for i, v in enumerate(hours):
                x = 77 + 129 * i
                self.box(x - 62, 318, 124, 111, "#10344c")
                self.text(
                    x,
                    337,
                    datetime.fromtimestamp(v["stamp"], zone).strftime("%H:%M"),
                    17,
                    ACCENT,
                )
                self.sky_icon(x, 373, 26, v["symbol"])
                self.text(x, 411, f'{v["temp"]:.0f}°', 21)
        self.text(170, 454, "MET Norway  ·  CC BY 4.0", 15, "#a4c7de")
        if place:
            stale = feed.failed or now.timestamp() > feed.data.get(
                "expires", float("inf")
            )
            self.text(
                553,
                454,
                ("Starší data   ·   " if stale else "Čas předpovědi   ·   ")
                + place["zone"],
                16,
                "#ffbe75" if stale else ACCENT,
                450,
            )

    def render_skin(self, key, now):
        title, bg, face, ink, accent, design = SKINS[key]
        utc = localize(now, "UTC")
        self.box(0, 0, 800, 480, bg)
        self.box(0, 0, 800, 118, face)
        self.text(184, 58, now.strftime("%H:%M:%S"), 64, ink, 340, True)
        self.header_details(now, WHITE, ink, "MÍSTNÍ ČAS   /   " + title.upper())
        for y in (45, 59, 73):
            self.box(736, y, 38, 4, ink)
        self.box(0, 118, 800, 2, ink)
        if design == "camera":
            self.camera_view(now)
            return
        if design == "weather":
            self.weather_view(now)
            return
        if design == "iss":
            self.iss_view(now)
            return
        if design == "solar":
            self.solar_view(key, now, face, ink, accent)
            return
        if design == "cluster":
            self.cluster_skin(key, now, face, ink, accent)
            return
        if design == "dial":
            self.dial(187, 300, 143, utc, accent)
            for i, label in enumerate(("12", "3", "6", "9")):
                angle = i * math.pi / 2
                self.text(
                    187 + 106 * math.sin(angle),
                    300 - 106 * math.cos(angle),
                    label,
                    20,
                    WHITE,
                )
            self.text(560, 190, "UTC   /   ZULU", 24, accent)
            self.text(560, 277, utc.strftime("%H:%M:%S"), 78, ink, 435, True)
            self.text(560, 351, readings(utc)[1], 22, WHITE, 430)
            self.morse(560, 414, accent)
            return
        self.text(400, 158, "UTC   /   " + readings(utc)[1], 23, accent)
        self.text(400, 248, utc.strftime("%H:%M:%S"), 132, ink, 744, True)
        if design == "spectrum":
            for y in range(348, 451, 25):
                self.box(30, y, 740, 1, face)
            for i in range(148):
                height = 7 + random.Random(i).randrange(12)
                for center, amplitude in ((23, 42), (57, 78), (91, 53), (123, 66)):
                    height += amplitude * math.exp(-(((i - center) / 3.2) ** 2))
                self.box(
                    30 + i * 5, 450 - height, 4, height, ink if height < 42 else accent
                )
        elif design == "tuner":
            self.box(28, 337, 744, 116, face)
            for i in range(71):
                x = 50 + i * 10
                self.box(
                    x, 350, 2, 38 if i % 10 == 0 else 24 if i % 5 == 0 else 13, ink
                )
                if i % 10 == 0:
                    self.text(x, 416, f"{14+i*.005:.2f}", 17, ink)
            self.box(399, 329, 3, 121, accent)
            self.text(400, 466, "20 m   /   MHz", 13, ink)
        elif design == "cw":
            self.morse(400, 368, accent)
            self.text(400, 430, "C Q     ·     C Q     ·     D E     H A M", 22, ink)
        else:
            raise ValueError(design)

    def morse(self, cx, y, color):
        # CQ CQ
        bits = "0000000".join(
            [
                "000".join(
                    "0".join("111" if c == "-" else "1" for c in letter)
                    for letter in ("-.-.", "--.-")
                )
            ]
            * 2
        )
        for i, bit in enumerate(bits):
            if bit == "1":
                self.box(cx + (i - len(bits) / 2) * 5, y - 7, 5.2, 14, color)

    def layout(self, count):
        if self.skin and not self.select_skin(None):
            return
        self.count = count
        self.save()

    def open_slot(self, index):
        self.index = index
        self.show("slot")

    def tick(self):
        self.rotate_if_due()
        now = datetime.now().astimezone()
        if not self.dragging and sys.argv[1:] != ["--check"]:
            self.light.apply(now.hour)
        if sys.argv[1:] != ["--check"]:
            self.cluster.poll(self.cluster_kinds())
            self.solar.poll(
                (self.screen == "home" and self.skin in SOLAR_KEYS)
                or (self.screen == "skins" and self.preview in SOLAR_KEYS)
            )
            self.camera.poll(
                (self.screen == "home" and self.skin == "camera")
                or (self.screen == "skins" and self.preview == "camera")
            )
            for i, cam in enumerate(self.slot_cameras):
                cam.poll(
                    self.screen == "home"
                    and not self.skin
                    and i < self.count
                    and self.slots[i][0] == "camera"
                )
            self.weather.poll(
                (self.screen == "home" and self.skin == "weather")
                or (self.screen == "skins" and self.preview == "weather")
            )
            self.iss.poll(
                (self.screen == "home" and self.skin == "iss")
                or (self.screen == "skins" and self.preview == "iss")
            )
        if self.screen in ("home", "skins"):
            self.draw()
        else:
            self.panel.delete("header")
            self.header(now)
        self.root.after(1000 - now.microsecond // 1000, self.tick)

    def header(self, now):
        self.panel.addtag_all("existing")
        self.box(0, 0, 800, 118, "#0c2030")
        time, _ = readings(now)
        self.text(188, 58, time, 69, WHITE, 350, True)
        self.header_details(now, ACCENT, "#a3bdcf", "MÍSTNÍ ČAS   ·   HAM-clock")
        for y in (45, 59, 73):
            self.box(736, y, 38, 4, ACCENT)
        self.panel.addtag_withtag("header", "!existing")
        self.panel.dtag("all", "existing")

    def draw(self):
        self.panel.delete("all")
        self.hits = [
            (
                0,
                0,
                800,
                120,
                lambda: (
                    self.show("menu") if self.screen != "menu" else self.hide_menu()
                ),
            )
        ]
        now = datetime.now().astimezone()
        if self.screen == "skins":
            self.gallery(now)
            return
        if self.screen == "home" and self.skin:
            self.render_skin(self.skin, now)
            return
        self.header(now)
        if self.screen == "home":
            for i, bounds in enumerate(rectangles(self.count)):
                self.tile(i, now, *bounds)
        elif self.screen == "filters":
            self.filter_view()
        elif self.screen == "slot":
            self.slot_options()
        elif self.screen == "map":
            self.map_view()
        elif self.screen == "nearby":
            for i, name in enumerate(self.near):
                value = localize(now, name)
                offset = value.strftime("%z")
                title = f"{city(name)}   {value:%H:%M}   UTC{offset[:3]}:{offset[3:]}"
                self.button(
                    8 + i % 2 * 392,
                    128 + i // 2 * 68,
                    392,
                    68,
                    title,
                    lambda n=name: self.choose(0, n),
                    "#146761" if not i else "#1b4058",
                )
            self.button(8, 402, 784, 72, "Zpět na mapu", lambda: self.show("map"))
        elif self.screen == "brightness":
            self.brightness_view()
        elif self.screen == "place":
            self.place_keyboard()
        elif self.screen == "matches":
            self.place_matches()
        elif self.screen == "locator":
            self.locator_view()
        elif self.screen == "callsign":
            self.callsign_view()
        elif self.screen == "system":
            self.system_view()
        elif self.screen == "menu":
            actions = [
                ("Vzhled", "appearance"),
                ("Jas displeje", "brightness"),
                ("Moje značka", "callsign"),
                ("Aktualizovat", "update"),
                ("Aktualizovat systém RPi", "system"),
                ("Zavřít hodiny", "close"),
                ("Restartovat", "reboot"),
                ("Zpět k hodinám", "home"),
                ("Vypnout", "poweroff"),
            ]
            for i, (label, action) in enumerate(actions):
                command = {
                    "system": self.start_system,
                    "update": self.manual_update,
                }.get(action, lambda a=action: self.show(a))
                self.button(
                    7 + i % 3 * 262,
                    126 + i // 3 * 116,
                    262,
                    116,
                    label,
                    command,
                    (
                        "#87394a"
                        if action == "poweroff"
                        else "#146761" if action == "system" else "#1b4058"
                    ),
                    subtitle=(
                        (self.version + self.update_status)
                        if action == "update"
                        else None
                    ),
                )
        elif self.screen == "appearance":
            self.button(
                8,
                135,
                392,
                219,
                "Klasické",
                lambda: self.show("layout"),
                "#146761" if not self.skin else TILE,
                subtitle="2 až 8 vlastních oken",
            )
            self.button(
                400,
                135,
                392,
                219,
                "Skiny",
                lambda: self.show("skins"),
                "#146761" if self.skin else TILE,
                subtitle="Místní čas a UTC",
            )
            self.button(8, 365, 392, 104, "Filtr aktivit", lambda: self.show("filters"))
            self.button(400, 365, 392, 104, "Zpět", lambda: self.show("menu"))
        elif self.screen == "layout":
            self.text(400, 157, "Počet oken pod místním časem", 24)
            for i in range(8):
                n = i + 2
                self.button(
                    8 + i % 4 * 196,
                    196 + i // 4 * 134,
                    196,
                    134,
                    str(n) if n <= 8 else "Zpět",
                    (
                        (lambda v=n: self.layout(v))
                        if n <= 8
                        else lambda: self.show("appearance")
                    ),
                    "#146761" if self.count == n else "#1b4058",
                )
        elif self.screen == "style":
            name, analog, color = self.slots[self.index]
            if name == "cluster":
                self.button(
                    8, 128, 784, 84, "Filtr aktivit", lambda: self.show("filters")
                )
            for i, title in enumerate(
                () if name == "cluster" else ("Digitální", "Analogové")
            ):
                self.button(
                    8 + i * 392,
                    128,
                    392,
                    84,
                    title,
                    lambda v=i: self.choose(1, bool(v)),
                    "#146761" if i == analog else "#1b4058",
                )
            for i, (label, ink) in enumerate(COLORS):
                self.button(
                    8 + i % 3 * 261,
                    216 + i // 3 * 84,
                    261,
                    84,
                    label,
                    lambda v=i: self.choose(2, v),
                    ink if i == color else TILE,
                    BG if i == color else ink,
                )
            self.button(8, 392, 330, 80, "Zpět na mapu", lambda: self.show("map"))
            self.button(
                338,
                392,
                454,
                80,
                "Celá paleta",
                lambda: self.show("palette"),
                "#146761",
            )
        elif self.screen == "palette":
            self.palette_view()
        else:
            verb = {
                "reboot": "Restartovat",
                "poweroff": "Vypnout",
                "close": "Zavřít hodiny",
            }[self.screen]
            self.text(
                400,
                235,
                verb + ("?" if self.screen == "close" else " Raspberry Pi?"),
                32,
            )
            self.button(8, 316, 392, 140, "Zrušit", self.hide_menu)
            self.button(
                400, 316, 392, 140, verb, lambda: self.confirm(self.screen), "#87394a"
            )

    def tile(self, i, now, x, y, w, h):
        name, analog, color = self.slots[i]
        if name == "camera":
            self.camera_tile(i, now, x, y, w, h, resolve_color(color))
            return
        if name == "cluster":
            ink = resolve_color(color)
            self.box(x + 3, y + 3, w - 6, h - 6, TILE, lambda: self.open_slot(i))
            self.spot_list(now, x, y, w, h, ink)
            return
        value = localize(now, name)
        ink = resolve_color(color)
        cx = x + w / 2
        self.box(x + 3, y + 3, w - 6, h - 6, TILE, lambda: self.open_slot(i))
        self.text(cx, y + h * 0.12, city(name), min(30, h * 0.103), ink, w - 16)
        if analog:
            self.dial(cx, y + h * 0.51, min(w * 0.43, h * 0.319), value, ink)
        else:
            self.text(
                cx,
                y + h * 0.5,
                value.strftime("%H:%M:%S"),
                min(w * 0.182, h * 0.34),
                ink,
                w - 14,
                True,
            )
        offset = value.strftime("%z")
        suffix = "" if name == "UTC" else f"   UTC{offset[:3]}:{offset[3:]}"
        self.text(
            cx,
            y + h * 0.90,
            f"{value.day}. {value.month}. {value.year}" + suffix,
            min(19, h * 0.085),
            "#b9ccdc",
            w - 16,
        )

    def dial(self, x, y, r, value, ink):
        def point(a, length):
            angle = a * math.pi / 30
            return self.xy(
                x + r * length * math.sin(angle), y - r * length * math.cos(angle)
            )

        def line(a, start, end, width, color):
            self.panel.create_line(
                *point(a, start),
                *point(a, end),
                fill=color,
                width=max(1, width * r * self.scale),
                capstyle="round",
            )

        for a in range(60):
            major = a % 5 == 0
            line(
                a,
                0.87 if major else 0.96,
                1,
                0.032 if major else 0.009,
                ink if major else "#698699",
            )
        line(value.hour * 5 + value.minute / 12, 0, 0.49, 0.078, WHITE)
        line(value.minute + value.second / 60, 0, 0.77, 0.048, ink)
        line(value.second, -0.15, 0.84, 0.019, "#ff8065")

    def map_view(self):
        scale = max(1, round(4 * self.scale))
        if getattr(self, "image_scale", None) != scale:
            self.image_scale = scale
            if scale == 4:
                self.image = self.world
            else:
                factor = math.gcd(scale, 4)
                self.image = self.world.zoom(scale // factor).subsample(4 // factor)
        self.panel.create_image(*self.xy(400, 270), image=self.image)
        self.panel.tag_raise("header")

        def select(event):
            x = event.x - self.left - 400 * self.scale + self.image.width() / 2
            y = event.y - self.top - 270 * self.scale + self.image.height() / 2
            self.pick_zone(
                int(x * 760 / self.image.width()), int(y * 300 / self.image.height())
            )

        self.map_select = select
        for name, (x, y) in self.places.items():
            if 0 <= y < 300:
                px, py = self.xy(400, 270)
                px += (x - 380) * scale / 4
                py += (y - 150) * scale / 4
                active = name == self.slots[self.index][0]
                r = (5 if active else 1.4) * self.scale
                self.panel.create_oval(
                    px - r,
                    py - r,
                    px + r,
                    py + r,
                    fill="#ffcc58" if active else WHITE,
                    outline="",
                )
        self.text(
            400,
            405,
            f"Okno {self.index+1}   ·   {city(self.slots[self.index][0])}   ·   Klepni na mapu pro výběr pásma",
            15,
        )
        for i, (label, action) in enumerate(
            (
                ("Místní", lambda: self.choose(0, "local")),
                ("UTC", lambda: self.choose(0, "UTC")),
                (
                    ("Vzhled a barvy", lambda: self.show("style"))
                    if self.slots[self.index][0] not in ("camera", "cluster")
                    else ("New York", lambda: self.choose(0, "America/New_York"))
                ),
                ("Zpět", lambda: self.show("slot")),
            )
        ):
            self.button(i * 200, 420, 200, 60, label, action)

    def pick_zone(self, x, y):
        if not (0 <= x < 760 and 0 <= y < 300):
            return
        zone = self.zones[self.grid[y * 760 + x]]

        def distance(name):
            a, b = self.places[name]
            return min(abs(a - x), 760 - abs(a - x)) ** 2 + (b - y) ** 2

        self.near = []
        for name in [zone] + sorted(self.places, key=distance):
            if name in self.near or name.startswith("Etc/"):
                continue
            try:
                ZoneInfo(name)
            except KeyError:
                continue
            self.near.append(name)
            if len(self.near) == 8:
                break
        self.show("nearby")

    def close(self):
        if self.system_busy:
            return
        self.light.boost_until = 0
        self.light.apply(datetime.now().hour)
        self.root.destroy()

    def confirm(self, action):
        self.hide_menu()
        if action == "close":
            self.close()
            return
        try:
            subprocess.run(["systemctl", action], check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            print(error, file=sys.stderr)
            self.notice = "Příkaz se nezdařil"

    def start_system(self, install=False):
        if self.system_busy or (install and self.system_state != "confirm"):
            return
        self.system_busy = True
        self.system_state = "install" if install else "check"
        self.system_detail = "Čekám na systémovou službu…"
        self.system_events = Queue()
        self.show("system")
        Thread(
            target=system_worker,
            args=(self.system_events, self.system_packages if install else []),
            daemon=True,
        ).start()
        self.root.after(350, self.poll_system)

    def poll_system(self):
        while not self.system_events.empty():
            state, data = self.system_events.get()
            if state == "progress":
                self.system_detail = data
                continue
            self.system_busy = False
            if state == "ready":
                self.system_packages = sorted(data)
                self.system_offset = 0
                self.system_state = "confirm" if data else "current"
            elif state == "error":
                self.system_state = "error"
                self.system_detail = data
            else:
                self.system_state = "restart" if data else "done"
        self.draw()
        if self.system_busy:
            self.root.after(350, self.poll_system)

    def system_page(self, step):
        self.system_offset = (self.system_offset + step) % (
            (len(self.system_packages) + 3) // 4
        )
        self.draw()

    def system_view(self):
        state = self.system_state
        if self.system_busy:
            self.hits = []
            self.text(
                400,
                200,
                (
                    "Instaluji systémové balíčky…"
                    if state == "install"
                    else "Kontroluji aktualizace systému…"
                ),
                28,
            )
            self.text(400, 282, self.system_detail, 24, ACCENT, 750)
            self.text(
                400,
                380,
                "Nevypínejte Raspberry Pi. Vyčkejte na dokončení.",
                21,
                "#ffd385",
            )
            return
        if state == "confirm":
            total = len(self.system_packages)
            start = self.system_offset * 4
            self.text(400, 150, f"Dostupné aktualizace systému ({total})", 24, ACCENT)
            for i, pkg in enumerate(self.system_packages[start : start + 4]):
                name, _, rest = pkg.partition(";")
                self.text(
                    400,
                    191 + i * 32,
                    name + "   " + rest.partition(";")[0],
                    18,
                    WHITE,
                    750,
                )
            self.button(10, 307, 156, 62, "Předchozí", lambda: self.system_page(-1))
            self.text(
                400,
                338,
                f"{start+1}–{min(start+4,total)} z {total}  ·  Instalace všech balíčků",
                17,
                WHITE,
                440,
            )
            self.button(634, 307, 156, 62, "Další", lambda: self.system_page(1))
            self.button(10, 380, 350, 90, "Zrušit", self.hide_menu)
            self.button(
                360,
                380,
                430,
                90,
                "Nainstalovat vše",
                lambda: self.start_system(True),
                "#146761",
            )
            return
        messages = {
            "current": "Žádné dostupné aktualizace",
            "error": "Aktualizace se nezdařila",
            "done": "Aktualizace systému dokončena",
            "restart": "Systém doporučuje restart",
        }
        self.text(
            400, 184, messages[state], 28, ACCENT if state != "error" else "#ff9789"
        )
        if state == "error":
            for i, line in enumerate(textwrap.wrap(self.system_detail, 53)[:4]):
                self.text(400, 234 + 30 * i, line, 18, WHITE, 750)
        else:
            self.text(400, 276, "Raspberry Pi se automaticky nerestartuje.", 21)
        self.button(10, 370, 380, 98, "Zpět k hodinám", self.hide_menu)
        if state == "error":
            self.button(390, 370, 400, 98, "Znovu zkontrolovat", self.start_system)
        elif state in ("done", "restart"):
            self.button(390, 370, 400, 98, "Restartovat", lambda: self.show("reboot"))

    def manual_update(self):
        if not self.installed:
            self.update_status = "   ·   Aktualizace vyžaduje instalaci"
            self.draw()
            return
        self.update_status = "   ·   Kontroluji aktualizace…"
        self.draw()
        self.check_updates()

    def check_updates(self):
        if self.checking:
            return
        self.checking = True
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None

        def worker():
            try:
                self.results.put(download_update(INSTALLED))
            except Exception as error:
                print(error, file=sys.stderr)
                self.results.put(False)

        Thread(target=worker, daemon=True).start()
        self.root.after(500, self.poll_update)

    def poll_update(self):
        try:
            if self.dialog and self.screen != "menu":
                raise Empty
            candidate = self.results.get_nowait()
        except Empty:
            self.root.after(500, self.poll_update)
            return
        if candidate:
            try:
                os.replace(candidate, INSTALLED)
                os.execl(sys.executable, sys.executable, str(INSTALLED))
            except OSError as error:
                print(error, file=sys.stderr)
                candidate = False
        self.checking = False
        result = "Aktualizace nedostupná" if candidate is False else "Verze je aktuální"
        self.update_status = "   ·   " + result
        if self.screen == "menu":
            self.draw()
        self.timer = self.root.after(3600000, self.check_updates)

    def toggle(self, event):
        full = self.root.tk.getboolean(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not full)


# Map: Natural Earth; timezone boundaries © OpenStreetMap contributors, ODbL.
GRID = (
    b"eNrt3Wtz48aZL/CvsrVvT1wh7sDL8dixE3ucOR4nW3u2tlSQREscUaRDiePIn/6A4AVosAF0N/qO"
    b"fxX7mRFFURSvv/+DRuN//uc/v329+/N3H375P0H4n3/6j+argPhq0f6qaH+Rt7/I2l+k7S+S9hdx"
    b"+4uo/QV5G1pftP77Vfv8r9o/8VX7ur5q/5av2r//q/Yt+6p9m79q/zVfFcQvXRBfEbfheNe9e17u"
    b"Vnfln3/a75/aX//1X+V6v3ptn/VzuXlabW7+ulkv6/O/3e+2vy3//GH7crf9vb7gy6r88w+78mWz"
    b"fSt3L8fr2929ru7+/ON28/C2LHe3b8tN+zrfva6etk8lcd778vl2t7p/WN58Xb61v/HL4369bJ/x"
    b"Tbl5LndPL4/lF+Iavr1/3m5et8R5f93sv6yeLjfzv8un/esL8Sf/vHzZrvevy+Yyy6fytfre5na/"
    b"e7ic+891eb/6sn153RI//eluu1u+3L697Df3l8t+2i3vN8un7frt+aX53e825f3bjrgbNneP2135"
    b"sGzdr39/WW+JR2j73Pnjf385/omnH/h+uX5ZVQ9R+0L/9bh6XVZX/dK+5k+v27unx+36ub7k67rc"
    b"HB6in5dvT5/L9n30oXwo70+PTf3QPpab+7eH8nLGP15ev/ppuWvO+KF8vnssX5+ac/66u7qff9nu"
    b"Do8O8cv/Uu627ZtYPV/uiT/uQ7lbLR/L5/Z5P6x22y+X3/TL9pn8PfVDXBJP4e+225erp9U/y83d"
    b"dv9lSTwif9nuXm9+qu5R8ln08/JhtSmJe3i12ax+Wz60btcv5Xpdndu+1N/2m2W5bz8GZfXMbe6m"
    b"v7efH++rB434HZ9W57uUeOxv3u+Wy6fWlb6vyuaxehq176WfV61H7Kdt9cxd3a52rV93OO9p/8dm"
    b"eXqcTj/3z9V6s9q/tB+D1Ya4xDf72+rvbD8gZfX1avOwK5uXwLv1c/n61rrQ18sd+VP/Vb1XlL+3"
    b"zvjH+q3cbL+Qj+an31e/vt683+92y0377eevL+vlzfbXmw+tJ+r/rV6d5eb0KB/O+Lrcbcr9unld"
    b"lk+P5elWXF6D9yX5C19v/rZ93LTvgHfPL9X7wX353FxR9ZJ4eCxXxCO7K1+Pz8vz3fK2+tK+5q+r"
    b"J/3dV5/K2/W2uc1/35XN7fvHuiw3t2X5Wu5a1/Oxeg20b87Xu/3LS/UUbe7rf71ub9svo4/Ve8q+"
    b"fcY/t+uHLfH4fL/9ck+8+1bvYq/ES++7/XK3eVm2H8Mf9/9ePt9uz2+L5x99rOrDtnW5vy135A9+"
    b"Xd03q5d1+YV4Ov+4fbl5t3lYrpcvxLN8uTm9Ki9PyeXm+Oo7PyAvr7vDQ9ncje9e33bHF9rxjtzt"
    b"n/+1Iq/0dbclP9i+r54Kv5b/bt/M/X35W3U/tF9bj6vq3fV01acf/LDd3HU+Zr5bl3eXd5jLtVVv"
    b"irvT1R2foG9/vK231TOJfIPfvT7efFM+bV+r58hyvy4fe7/9vnoRkG9YPy1/v/nv7Y54Cn9Y/Wu/"
    b"XBMP5v/bV9/pv97DtXwq18vn9htI54Pnw3KzfV5tlsT79efqveBzSTw4/6982C1v209O4h3w6+X6"
    b"8EQkPphWz78uq/9t18TLZbt6WbZeuoeP/LL1IfvL9ult23kBfl5+2RKfHveVKNqX2f66at/Wj9v7"
    b"h+3htzXXertaV4948xayenl8Wjbvmh/fDqSpXv3tN/7VrtwQf9DT9rfPS+Ldqnpjum29E717eXwo"
    b"b8lPqb9u7lfVXXn+t7o7iJf9j6uX29Ybx9fVx1xzq8vDrSTeIN+9Pi43Ly3U7JZfWi+Yb/YVnzbH"
    b"d43Lx/G7Pw6Yaa51+bgrN7Sb+M/V5q56TZKv2/M3q8/s5eaBQMwP1W3b3z29VS/5/erly2q9Xrbw"
    b"0L5jPi23p69+Pb49rx9W1btJ65xf9pvVS+tueHi8L4m3so+P2+Vm9e/mT62eOi93+5fWb9yVd4+r"
    b"1nW+L1+qt+Xq7bkknj3r1+aJ8ZfqWh72L61zflrdVR+qLQVt1xUcm6+/Xq52+1fiDq6ekNWZzUWq"
    b"N8r9y/l1d3xiPD+f7vLTX7tbHZ4IBKRWn/clqZHvl7vn6ras1ySvqs/c5/198+u+X97uyPet96vq"
    b"+/c3f9tXj9kfxB1SIevycz+v3sr7x857/uO+rE7tM//+uXqnfGiz8PWx+mvuyTfP6i56rij4QtzS"
    b"99UftGs+uH/Y/16Sb9bVe271zrc7fqp8LO9Wvx7uztX9762P+/+uXpbHP+98ge+3m8r2684N+KM8"
    b"/Nrmaf64ev7tkbjMT+XLy+k9/3h/fLu+eVeu9u1H5qftvnyq/P762noyVi+YVQsk50/yo6v3L3dl"
    b"c+FvHssWmCtUlavW67my5Yp89/139XS7eb86oup0G76unpRPW/JD7cv5uXG6mavyedn+mZ/uP1fn"
    b"bFrP0+pueyJTzYfqn9bz5vAB/Lo6vced+LB5uPlhuyEhUL2A9uTHYvX+cX/zy/70+XS8AVWe2L1u"
    b"98+twLFZrYlnUnVHrsrq43RzX8UM4k3mU/V82d58c/gkIt9iPlafZ1+V+68+7g7vTeTNeju9ps5P"
    b"i/8qn5adaPK6XTd/77v7JXH5T9XDQb4RVp9iqz+I6/hb9VCcP0jON6kSVHVjf64euI4wf3ncPpN/"
    b"V+WgffX6JX7+u32VQ59L8swqaK+X1Tvt565aK+xWb/nVe8kbeb2vq4d9+wnx7uUSQZof/mH1+tp9"
    b"Rf62vPlnxd72g35Tve5vqjzw2H1pvlSvTfLT7Jflw/6uyiDr37p/031lk/1vy9ZNqhRS7sjP/oct"
    b"mYXeH96zybusfhJ07vLqqVQ+7Dtn7V6ry/1r3/6Nf98fQu52/7DdE28o5ef9jniwqhd+BaMv1WV3"
    b"7fvw/n5V2fW2+ghvZPBY+ejm45K8c6r79sfqfiiJF+3mM/EZ92Ol55f2zajupOfOlRw/cV/JF8nu"
    b"trpd7c/Gb6r3JPLpUiWn6n7bki/K6tV/T9yiVeft7v12Uz7t2u8ah5fX9qtDZmz/us+rKg28tj9J"
    b"/7a/bV/zh211N1eE2ndfqofs9um3ksxi7w8B7vB6IZ6vd3e79tc/nl16uTerV0778rer6h2OuN6P"
    b"1bPiuX0df6kS9Ov29+ad+v12va2STftBeP946o2dz/jh9/Jz9dojb/J3+zfy/bZ6Ney2X9osqGLA"
    b"6vhGeb6mj9WDRDzvPlaJ8/SGf1TUAR/3qy8tjP1weGSr59Lzb/sd+bftDjRe3W4773kHnzXQOLzC"
    b"Xom7cX+7f76t3LhqvQ8/HT73dsQfvX3ZlUvinNVu9bqq0v2KfMWW1XP0hfgVP6w2FTJfWp80u/2G"
    b"/Fj7ennGz+nD6eCO2/bDWd0R5W37SfdD+fzb+Ul+egrsyj/+KElV/q18K6t7qmzf8l+qu+r3svtp"
    b"UsmnfQt+XN1WUiau6+O2/vQriWfDd9Vt+O38wm2//ezbL8hP5fbml06Qql7db+W/qnf7Br3V86Py"
    b"/o642I+r55J8jlSvmg/HbmO3ZVU9Lf8oiTfU3c3y5fDOVZbPxCNSvSGviEezvHRMT3fm/nP1vOjc"
    b"c19X75TVa7W5W5oQud08lsTz9pG4xLerw2NOvNv/WOmVjMDvDv2K8tRhO13R+0fKu+J9ub6r7uJ1"
    b"++y/7Dflr3vy2fjzantTPSs2d1vy3X1XfQq8kJ8i7/er87v4pdlXXZwMRtUb8PfVM5VEd/2WWH1E"
    b"rh8bKX+zIu/en8vdtrp/H651Q9whLycKXv6m6uvtr1vyqXW3XLVfB4d20uvb6TmzP3RE1vVLrIqJ"
    b"Z6mdn0nlzcfyD+JB2h9ew8Qz9UP1cjl2Z88PwPbAdPLaq+fV78f3v8uF7o4P0unrihvV41NZfvWF"
    b"NE/1OvhY7tdb4la8VXhekjBbn0Lv+Zxvfy3Ji7z77XTfXW7Ux0pZj+Tb68Phtz1syRf/4+qVeGz+"
    b"svpMfP3L4XF6re6G1r3yffWWseto8vm37U0N2/aT+r9Wm/sqdz51311Wp5txuth31XtZ9ZIh/qIq"
    b"SDwviYf/p9We+J3vXvabu9XpZXr5u3+sfuXyJNvTXfrzsgrHZAT6rny+XZE9o3e7h4PnN4dP68/7"
    b"N/q3Pl3S7+mDfftYHhL/baf71/zE++3ufntLvmetXu+qd/RNzw8comC5uyvp3/5lf7cnw/CHA7g2"
    b"nWd8hfV1ubon7tJvy5fXvr/5x4Mwtp87T6JPb/ebZe9dsTkkZOKWlJV4iY/wd/u7p/WpP9U8srtf"
    b"t+unqxz7pbq5nVfWt/u7ddl9KW+flpub76s33c4DX93RN99vf1/Sb+6HKh5s/yj7/5Yf96sX+ne/"
    b"3i83h6bs6twGuvzOD8v1ofF7vPNPz7YflruH/eFtkbzo99WTYPdKUqp8fSRJ+3779lheUH51Qw5v"
    b"4NUn7HrZ+YD9uK/eYG7eHQT70nmHLjfrvgfwHxVAy9PbxuUHKrg+3ny33O4eTt85UOCw1bJ+r/3X"
    b"/rDlqXN+5bbn09OqOfPT2/b36ys4b6RrnfnPZuNhc+b78tAp/98//cf/LP70H1ynQPEpVHmKFJ9i"
    b"xadE5SlVfMoUn3KVp0LxKVgYHoHBERoekeERGxyJ4ZEaHpnBkRsehdkRLgyOwPAIDY/I4IinDZAV"
    b"ZAVZQVaQFWQFWUFWkBVkBVlBVpAVZKWewkT9gFqhVqgVaoVaoVaoFWqFWiWpNUzlDxsoqwOlugdw"
    b"C9wCt8AtcAvcArfA7RxxGyoyq4nBi14fTeuck+FgOBgOhoPhYDgYDoaDFTu49u7YSD0ccKybXoaP"
    b"4WP4GD6Gj+Fj+Bg+luFjJgT7DmVA1S9UA8qAcs8IczkDUAaUAWVAGVD2EsrSWOwDl0FOv9kMLnvN"
    b"5V7CJnJJ3KYxM50d5HJYyBngMrgMLoPLTnNZOZRtBjNQOc/JGp6DOVoMjwNch75nI5hlI1fnUA3m"
    b"Uagq6C+7CGiAGWAGmAFmppM2GHdGFJADWMawZkaz43Aeg7GK0cYvz+V7O76JP4ieywxmWR1nwBlw"
    b"BpwBZyvgHIX0YQrOfYg2ieZmLTnIE/v/WaZnExoWlbMr05qH5mmwDGlalqznwbayY3rWLWroGXqG"
    b"nueo5z4iswwbGK17AkffSsxRRA7I1MyI4unDt/6zl1rGChpe7hioQ9IqdA1BQ9AQtLeCjpKBEU4f"
    b"M6V0V82sA9K1V9S+r9lsi5q1qBuintVSGzbpGqKGqCFqf0Q9SGiwevIQtTRs7U6neg5rPXvZmYar"
    b"vXf1lXkNdLfhargarp6Fq7k5DVoLTfIAq8FqX3dAxAQQsNr2CSA2TBwBq8FqsNorVkfpaSQKBngt"
    b"PG8avMZMEF/W9uCiscACeehYg9YiFLZt/jVobQ+to6wZoDVozU7ri6hT6NpE81qdrWFs+3wt3daO"
    b"r53HY+u+nxmbYQ1fTx9ca+95MNPa1P6M3AO+5rIxYWQJ1q6vC76Gr5lYDWJrJXbGc4KuIWufD+cy"
    b"JGrW4x9q7WA7KGtlq1k7PNfaGUnbImxFYqYpWLaMmTrTmBQCWUPW7so6k3GCpme2QjWOKD6LI4rL"
    b"ELVLB0gUOXii11q2UdWa5Mw72joW7j1D1BC1uKhHLe2ZqaOcPkyaOpN0yplPwC0O9wJE+4Nonw+W"
    b"aMPyHEC0vYgWhTf2VQSiZSCaWdCedaahaHDa5V40CA1CTyS0jfskjh5FceZkvhDQkznTKhisbIYI"
    b"CA1CE4TmwjOmdyhDdCb1lEPRPs/gmIGgWfZChKDF9ezqqh5zFjNVgifZ9p1vk6CvbiOHqLFgHgRt"
    b"bRMagHZr6Tyligak3cAz2tBAtAk4G0D0bGdnMCKauV07gmPm65HcdrZpZ0MgGoieNaKtw7Siw7to"
    b"cDQo7QahwehZM9oYnymMjgo5A2RWQ2ieHrbQdRmc3QFGg9GYzSHb0dYYOzVu6RyW9tbPcPRsHW3c"
    b"zy1Hy/IzLG3G0lJdLtnS8YJvwNFwtAFHCyHacUhrhXaqbmizNDh9NeKgGcYZDUrPjtLWMFohpcFp"
    b"N0ltgs/1CPnGnCkdR+QAp6dzWtjSnntaqq9TvUMpquHqXlN3B0wNU9viaR2mVuVp+Np9U1+1jqe6"
    b"eaKjpfraI1N3fN1PbaWqjuP+4YyvUwljRsKepOzU3FCEbDibydg6nR0nxwFjH8f5/hgbmALihqvh"
    b"azetLc3QGnzNYm3q5Rwy9oipNbethywtMo505te4zcyeKbeF2Z3aM0BuH8l9oeNM29qstOYZc9h7"
    b"UQbBdXMb9HZnxjVtuEBt1cM2cuucdR2npxHbM0ikn4eV5obDxS2e2jdyYNzbXR89hrgKcEsHueUH"
    b"J1cBcwAcADcC8hmiuw1o53Z/vCjcMokzjYw+dLN7Ks/DeQyXeS6V6UC4RTD3FOhS0Z33jM7levHq"
    b"ONCnHtXRdJccKAfSne6WR8MjjMYvM2WYAzqhc4+EXo+iGVbwPMTgorrvTIfUG5kvWgNK1yfyHmkz"
    b"Cz0fljmTXhUrvff3TlR6V+Csf6/JeSxz0LuvMpc+pyX0S+k2DFlSv3J534DX4XV4HbNfNBMdXBfm"
    b"umiTPFkcB5XsOSPV82lUZ2L0CL/P5/FwXcbU8ynDNrJHIDu4Dq5r47s8r8PsMDvMbsDvs+U52D6J"
    b"7SJEZxljTFdJdh38t+G2gexgOyar+8NzAcJPmw0DtUPvULtZwc8W6IC7ENxVYH0K3l1AvK0DaAfc"
    b"tYEdWLcN8jImtHtMd6v4PtN9TudA90mUnz3XOfienMZc+a6q1z6V76A4+u6gO9gOvosPAb8H8yA8"
    b"bVi1fIxh0k86xKeKkfozPEa8MsCjBz8Z8lPwDsTPb667T5gH3NGH9xH1mALvGOcN0R6cN92Vn7vi"
    b"k0DNmGNLXobkMaNmfoqH5nHAJJMjOQ0o/oj3iBPwMwe9EdxbeoQlGxAfBeSY1RSbfL6NeFWUFya9"
    b"xZzXRXmQfl6EB+ndZn0SsQ9TTGcZ3u3BOnVqDRBvYXfe0sOn2oh42sCurq5PnYHghQSvU+/nFdmh"
    b"9/np3QfF+74mTS1xTrnXI+4fpvXuqugHFnqfPi0ecveg/a5Y8y6o3QW9O7i+ZNE6+WT2xAOz6/D6"
    b"5fcJej2G0b0dsLp9ZhcaMduwxew0wyfJ9bD9KE0T9mENLruvkooP5g11bWhPLByhO0i3FewuHsCp"
    b"MId0VVB3fb9V0eMuTUW6CM4Bdb+Rjka7PUMY6AJY7wP7FZ4VgHxwJOxDFc7D+DgWnKe+3rjA2pFA"
    b"unqoJ3YOF5HuJdRnpHQZUvdldRldKu8KfarO0UqHzm0ZSUoOCF1Q6aGFIxEbtiidYVIL30wYWB1W"
    b"R1PdrNWPbNYodHNO764Cqc3lljhdZ+d8yo6kMDs66a453TevC7s95hweON2GKS84bqpioCtDOoAu"
    b"DeueTUtvA73QaHNLeD6XRdp5J7VMJTox0x08B89n0EYHzz3heWJPG10xz7HvqCVIB9AnI30IyUl2"
    b"PYbOt21KeqGQ6OB55yCr+fWwjeWiPO9dPAY0B9E9m3vex3Mfic5LdWJ5x5nMcJlK+POMlsPonq+C"
    b"51jbxSKrw+fCPmdxMs3hY8MWm+dXclYt85n3zl2Aua04x/RzIB0wdwPmveuxx5TzZoLzNtDbIB8a"
    b"6J1ba3MpRofNuW3Oa2XdPldn8+lCLwDzgUktLsCcF+eqYQ6AA+e2gtw3nPNOZpFxnFNV2A4PI2qG"
    b"KZSzQlwc5hPWaoHMzWkdMueSuQ6Vy5C6UpoXkLn56eZJ0QybW+ZdnaeL4/BZ42nQjDmKOw3J0f3e"
    b"0GV9aZP7qHMfVB62R8Sgc8tELi7zEZ37fqjRNDqOA8fP/5riOTPRwXO2MaGRrZPnadwMpT7nhnoB"
    b"m8uxedvlPDY3Mdf8PFLK8N3lc/R519oiw6epLCIut830Iqsn2ubykDai4SFk7oHrIL6nzeaM01no"
    b"6yvaqPKwdbo6L6pPad9IFI50+lAB6TSTMHLxMVeMHy7XxrgckBc8JyGFA+JCGNc5hUXGcoksED8f"
    b"MTQtmuHalJM+hNOgfh6AuFs4l90ct7G5bgLhslEeckJcBsC713d1vm0QZ2C6ZmT3azu8knf7NKTv"
    b"bEEOk/KGutWqW9YMlTF5ty9nUN0CJ4D7GtLn/0/pdpvueo/NH2/DmmWEjnbAxwagbTe+D/id2vU+"
    b"f93+ns2zW7qQVo1rlR3wMXDLhvbgALgHHc1yivpPXVjThils+whtJeg2jOwhcPddThK2IW09re2u"
    b"qmUoW0TcBwWr0jWU7Y+256DstqpF53/LGiZa3LIFHQYDLWfOwdzKHpC2NmG7KW06v+PLP7YIW5Oz"
    b"Bbztu6+lGTu1o5nNMrpTSCY7G8JWtCBhwT50rIPSVbAMWdOkzatrF4TNo+mMMmyScxaOfz8L/Ra2"
    b"KUV3RxYdhwlhS5d1IFfYwsOErD0SdiAM7FClrw+vlLgzFBA74xjgtXpem2C2XGLD1+ZcrdLa9aB0"
    b"l7P0OESMTbP51fVnzTj7+TApu31++3uuTdIWMbZtvmYdqYGh0tA22vo8XPU1YWtDvp688ojrvmZc"
    b"0GS6r0OzxB5T9uk8GY1sCFuisiFsCNsaaasQ9lnV3SFjvkifrnmHa7KmnZcNDChbXxfbFkXzSttp"
    b"WUPYpjvYk43N3KOWpWpeXtOETRk6hD0XXQ+NZEa6FlU2fG2Pr6UfPWfE1rzGHpoZ4ruvWe1tu625"
    b"jZ0PDxm2zop5+Lo9I6TbwXbF2L2uNuRra2zt9gwRrikg0ljNi2s9xAath0l9tdcgaA1az2ACdnv0"
    b"sbo7ZOzSeKZ1vhgevvP6zOnz+bbxmqdtzUJrXnIfGN035kLrseEsq0+0ri/rAKtnPvmaZSGRoA1p"
    b"qd1q1bhWCWzgemB5Dom41r1rIwuw+ZANXis+rrvB7jUrr2nEHqM0bYzRmkbtPBgeOIa7nR1rVmLX"
    b"/y/YxhxmhLASWwWzldM6cKtrPdvONcuxadqXD1WeIqGTjhkikDWfrLuL4CWZO6pmlTWPsGFr+SMP"
    b"yWHM15GYrbv7PzK5+jx4fB34b2vTls7jZpy/1mVrYhTq29YuzrR2rY3tk63HDk7jla3Hjsh+PTvE"
    b"YV3LPgqk9brO7dM1z3FeTOj5/LWIrHm0DWGr07XxFUQO4k3I0afu9vepgk6vByFr2pgga1uFnWfk"
    b"v7YJuy3qvqGzgw1h2zdRxJf9GlV2rYW63HYKe/wo68M/b6GuVR9WvQfYKnCd5+QArs22pYFru3Dd"
    b"bVe3Yd1Fdt4aqoHdhTXr6MO00JgAa1uAfYD00OjbkVEVrovF9WBBdRvXTNDOT5eRgOsiUAds31rW"
    b"qnCt5EAyrVGEx2E7rqVOB7ET17Qmtdg0EtD6PHTQWojZuf61QsBrFmID12pwTRs0AMsGtiioiZFK"
    b"HoGcYQuuM42r79Eg3Td4gD3UzaZ+vwfM3TH0vctlZjTvWhTVNs69HgP2Gde2AlsZqu3AdRFJdrXN"
    b"uvYI2H3IBq7tBnbRGcC1aVzLnh5SJPThI65tAXameWlrHbhmHUNo5hkq1wyx+cAxrKNIh4csYMvC"
    b"dxvWNuJaOayN4fpg6vaQemQZm3FtyNepTa7O3JgTMrZ7o0lfi7obtja1I6MsW4852wlbp+6aumvr"
    b"IvOvaW2Lr3088LlsU8t2tqymts221uLq6Fq5RSTH1kU0PprGtYqTzb42o2zV00J81LWN3espHW3o"
    b"2pautVO6TuycElJ0hkw9F5nYmFPXWoWwzyP0SNdTp4KIKNv0VBFTuh4Sti5VdzvXNFUXne/TLjNu"
    b"adXHk3GU1o7qWsqEa8W6jgL5wrVl6b3210XBOcZ1DVqrozXv7GoeVisjtYrmdXDN4vMYI3Xfz8nk"
    b"tSir26PN4WCx8NvVsm2tytXBIrgqNntadwdb9vRrm3yt3dWcM0NoHe6TngchDVpbAmwrWtaZWlSr"
    b"gHV7HWxbxlRYo2Wt+wgyUm29OFzJImqXg6UpZ+UWEnuMyKLDhs71YdScHi4ysB0sYvuU3Za2LHWr"
    b"FnZvsYHVMpjNw23ZxD7v5diltqnJIsaYPWES9pnbBo+J7jq09XLbZ2bLnhli85jau0b/2kln1z+7"
    b"oJVooEzldbC4LraTW5TewSJlLxK8TS/xqRCippVefo8a3LTFuy6f0hHvN3VmEcJtBjgLxFUB3BTC"
    b"49a4nO8gwg0dPd0/hOujOAg+E4LHzPyGwLUJfNKafAuGIofgNHb3lvqIM6IwV41wEZhzQZxeFhIk"
    b"vhjA95Ri666UMierXFF8uEjF+TXT2S4lAu/6CmxRusrFAHUqPe4TOpQOpau2erDIgfRZID3mH5C6"
    b"FqmPinxRXMqF3jxK75P78Q5YKAa7aFPdhNV5DS+IdanFoNlt8jqv3RmcPlACGwo33YdLkcoHvCnM"
    b"D0G+0NViB+QB+e4pttDyk/0+wfHBQUIAPCPqY0DekUkv/ZCfxPbRInPqy0ipjwnPWGwDfR/szYE+"
    b"VllchfwY8Kch3lrY04k/5XpkW57H+jqb9CptH8L2sP2I7S8nKtCDWF5JTJZAeTGxi6lTvf1YwkAm"
    b"0J8JFlaUCfEgSIkilgea4kIq4EkHQSYjGAQ5UWrIN/9TnA5cSwPnEQQFUTzOBRKL7mjQHrpm2re5"
    b"XuiMBogHiAe0eBBLTgMzTAjDZSgnBOHCn3AQhAFTQWBwMDC4Fxa68WCkjGeEMLwqLIQPwuiqmIgN"
    b"LGmhW3LeeMBQ1G5f8CUxTA8QwVyKydgwFB1Eo8U5NgxFB5mxgemyiA6IDiaiA/IDtRxyA63YnxFi"
    b"7jIcKBKECWx9sCtL1PFgMDfQSypW1McLzh2Hr75NzRaZUHpQkijC7FzmkygEAkYw01KkRjJHX54Q"
    b"2WzRzhSqc0WMXIFcMTFXzCNaXEr9KXkshV2BwuaQEUSLc0ho/icvVjSlu2hQ/RsDBAvrd3XQmyqi"
    b"vsK3JWI8WwiUdGpRFjBkrNCvMGFIDBeXhJE7PviiBd8GjADFpblQ3WBB2x1C2tL9PMEC4QLhwnS4"
    b"sCNhRBFR7M0VFsWMY6CgFbXR4niqw8V4wkC6sGBHapO5olvi62J9rlC0CSOUPJjDRXIaSvJFJ0sM"
    b"Fg9DBLZjeJMzpuQL2euiJp1/Q2QMZAxkDAcnTUUJUSwPGtNCRsweMvqTRt8J2cKCbKE+Y1ADxGCe"
    b"oJa0r2RE0Rwq0qE8cXjfZNp7I+6MRHWmoKSLhDJoWSIiC0O+4AkULoQMNaGCJVkgNti6HwZvnAgn"
    b"RIqkNYQ3dSBSIFLQI8V8A4Udu2JYHS3648T0DRcJMoVfmUJdpIjllcE00V+K6yI5UoymhHosBgs5"
    b"1G+ruJRkYEQ5R1GWKmxMGkaSBUKFy6GiGzCmbJ9IZMyhQrBAsNAXLOJgqCBY0NMF99Qpg5GCOWGo"
    b"2kyBYDGfYDE9XfBkCDPh4rheFPEVZ6ogSpirHcN5gitLdMphmje1+BQtav0jW8wjTPCuCDUUJoI4"
    b"uioiWygSmXt+I1wgXGiaCDWcLKzKGE6tHiU7XvDFB4GsEbCXfMIJAQMBgzVg9OSGOGYrtHwhfQvG"
    b"pcRDg2HLhbJgITtPDIcKDUHDg80UogkEKcKuQ1eMbaqgpQumiCE9UiBeIF7oiBesecLS3OFoshCO"
    b"F+piRXbc/VptmkCsQKwQihXi0aI3VUjMFzHrWIxcIHEkU3DFCcnBwpOZT/MJFy4ECRn7ZXMFCjJa"
    b"1P9RtnkCeQJ5AnnC5y0VYqFCVY7Izmki504Q/AkDSULBiJPRYnxlqKt8ICdXTEkTcUqU/rzQV/jS"
    b"xHiYaA+lYSLRniWkBApkCQQKN8IEQ5DoFMQJxAnECcQJFZsnFM5uIjJEb5jIZZ8QI/TGB/4imBPY"
    b"LiEcJHpmQA3miuxcGLZNxOnUoiZN1CPOr4rURJFoDxRTg4dHu2b7nidc2SzBkibUpQhKqAhVDwQK"
    b"BAp1B9x2d8YTIoX8SKHohDhhe5ygpYvhnMEyzilg0hwo5olPGVuasCE+DMWIgTjBFywGrz2xMUeQ"
    b"iYJJ/HHRLj1ncxVntlCQ2eKMY+QJ5hEkkuc3cYeKy2ynMNQ4kCiQKCzbQRt5Quq+2YrjAyKFfxOd"
    b"dMSKiROpQnqckLTabEYJG02cSIJzaZLEof13LCYyRRIJhIrRYMGYM3izRRKfC0OsaC7cKRMSBddm"
    b"hAnpgaU4Eyy4Qe31ZofeCNEU0dDAtK4T/XtakwNSBFKEVce7s+4YFVbOdkqS69JJEdHCWHJgSBOI"
    b"Ei5FiSTtKdakCPrGiUju1KdujmgiRBMcaIUhM9T275TRrMBVVISJVjm81ZB5IruUoUTRGw1oiaL3"
    b"wlISBVu2CJIcWUI4UIyGDdfzAyVD1GVqgGBbxul8oRBZAlkCWQIxQjBL2JEZECYQJvRGCCJKxNeJ"
    b"QUmeaMWI4SxR9JRjgmjOiwyV8xg6pxNKepLEsVyni3aqGDvgHUNYECySk8UxUTSlyQJyosYsw4Sv"
    b"OcKKbGF0IFogWiBauLiFwqJokQ2eECgQKGTEiOs4Mb5lQTBTENfZTRTBUHpo5Yj2f2KTSWJqSRfX"
    b"pRsdGIrWVDElX5AJogkVaXD9P1rxc+MEQoVgoJCeKpAskCyQLJAsVIUKQ8kiYz4hUbieKHTmiNEL"
    b"cAeKSeGCNU7E9LOcThK9cUI0U2QGAgV/quhNCnWOaEqTHoZzROB8QX6wJEew7ZeNQIFAYXGgmFuc"
    b"CBAnECemxIk0dDRP6Ng6Qc0M3MljUqhgDxhkSAjGNkhc7flQeBEpaLli0nYJnVFicp6os4Pv+0Yg"
    b"Slg4vwlJAkkCSQIbJryd7ZQhRwjlCKGAYTxEqEgSV1shBHbDVhUjaLtPFBzlKkmY3WNicoC4lCYd"
    b"NFEi7bvIYIpIrU0SnW0PDKVODc2XyA/ejMMaJ+eBCIEIgQiBCOF0hEjjczEZITIECNFQcQkQXEnC"
    b"uwQhmBoGEgRTTmDe9hDJjhGxHwGCoZje71pinuCPEu6nCMQGMjZwxAfMZkKAQIAYChCaYgTCw1iC"
    b"qFt46bkgPDgWHuY+jWnKkDRBSUNmcHurg2B8SKOR5JAa2frAlSD6k0F2KX4kCKQFeloYTw1pflX0"
    b"JQXsVo3cgNyA3CBULJ+thNTAkyZ6I4XhvaktCgyh7sAgFBzIHal9mrSkMDSwXKuu5DCSFxAa5rOp"
    b"oU4Eg1FBYnLgOnI1mRmQG5AbHMgN2G96lvkBqUFpcrBxW4PxrJAW7f+0MZ8tegp7jOAYnEu4Orfb"
    b"dBacy+TY0B8gzqEhnXzFE6JCNwLQwkDWlxeyvkhx+R9mKHm33YEhL/QnB+Y4gdiA2OB9bFAWGrKw"
    b"pyAqGEsOGSLDjNZsDVgWQRLKCTX95ZTe0NAkh5ghQkgID9cJoWejg2L3U77sPa9bgqEyGfmKi8zk"
    b"wFUuUSGLRwuSw7zTA7Y5IDwgPFgQHqRniQDhAVscZh8f2mMoPHBtLlBS2Dc3SB6s67IO5IjO0Z9H"
    b"9qCmfz/jLwFHsT0tsEYGSRmBMR6YTAvUpUWREbj3aJCWEXpsL5QOqFeDmICY4EZM0JUPEBIQEhAS"
    b"TISE+tWXnMvokdzU5QLWbQvXWaG9JSFLJaWFmGH0hgmWkWXnEoulArF84ERSUBwIJucDDSEB2peX"
    b"CnjTwegGgglZAJsQkA28yQa6koHCCUgIBUgGSAa0ZNCkAoaiIxfwT0FSOGKxlVZHU0FORINLPoiN"
    b"5ATrNyZkOotgTjiW4lwAfrtCgZTNBhLDALYdIB94lA90pQM1sQHBQPJOCUgGc0sGBuIB7wYEBdFA"
    b"5jhmgkuJTUUCJ6YWWZ8GiuuCNODsZgLC6OpSwEAeQCZAJnA0ExiKBdheYEUOQBpwPw3wJwFtcYAh"
    b"BGjbUKBr5ItzwYYBe6JAIVIAdvNhgHNjgErqjwQAhACEAPdCQCsHYJOAiwEgA/9nyX9B9iMA2IP/"
    b"YGJBApjW8wf+3QwB4ULp7J/R3Q5Af9DfD/oLbwUA/U3QP5N3Avp1oj83rn29+Gd1v3PzgIbhHw5x"
    b"P5difjcigMvwh/6t1X8b/tKYP8z68b4/4A/4uwj/LvuBfuvQn4H8zpE/t9L7evcAGPZ+Ho8WXuYP"
    b"X5ty/Ids+FeSACyNAc5M/EcMcGxHYUmHCZAxQH/Q3136NxkgT/pKei5gvxb7Z4rRH+QZ2G9tp99t"
    b"9Q/Tn0H9OoraDJAT1B8u/gcBO1cBiiF/DxIA4xqg0skP/oP/nvGfMQF0Chf+84IonmpfzP2ZmhO6"
    b"/S7M6nfW+cPstwT7vaVYnAuL7Qcv2DT/h/VfBEPFwwjgcvMfIre//z+6HUCG8THtB/j3Hf8xL/1Z"
    b"SjFaQH/QH/R3Ffy9/rcd/MOFID9XaeWAUCgCyE4E/s0Jmt72xyQgn8IAQxCQ1etHDkAOmG0OSGTk"
    b"gCLsKa0wEMw0DCAHIAcgB1gXBqaU4STAHweKeScBSfSXsWswMoGNeWBwn131U4GQBJAEvEoCKsJA"
    b"bwQ4luhcsD0AOcDtHJBrDAI28b8p7swA0hIE5GUAb9JAZkcQKGSVov6Ii+F127IAZdsAsgCyALKA"
    b"nCyQmMkCRXIudkA/vTp1/J9C/zPeClDrYBbyB/+vM4A89PMHgSIjSvONZN5bAKTBv0Y/rQDsNm4M"
    b"kD3oV4wAgADgdACoYa9io8CI/CkZoBMEGvlLzgBUv3Oiv3sdwD6wz4N9i00P8bOVQJXzGcTfwX5d"
    b"ktYw5X0183e0Kn+Q+hfva4H/LKYgiewGoLHDD+wD+75jX8qewYLeP9o+vxQZ3k9ZxM56Qd26B+1V"
    b"0v742Z2OIf76Yp6zHsC/sr0FBcDXbXvV/f157m4guu4PnO+s84OiIP6F9W2Z2dMD/uplmshDfqd0"
    b"aE/hvmzf855gfO/a9w3iO6Vf+B5MyYHz3XM+pdiAfX3sL9QXXeLn3pkgXCygfROT98F9ZW39cBEA"
    b"++awf3h0FuFYSUbELx37JPvNOF//9HxgX29Df0r/HtaH9W1QvzfYL3QSX0q3v1Uu1xIuInqZctNq"
    b"93uFfy74Uw/wpbPNf/yFwD/m9HhGf5YAoMD+lOn6NPYP2j81iv5wEbcL6O/FNP1wkYgUuN959xMH"
    b"93Kj1Z84Tf7C7sJI/l7tC7q/gX6nzM77CxPTeohfBPQD/R6jn9H91/Svv8nZ4ucp+sHPYv4O+OXQ"
    b"H+h3F/3hIj0VoB/o1y9/RrKD/BLx38W6tLa+b+Tnpb7KA3Wh0W+Z+ckZP1C/ZvUP8v+C/s7501k/"
    b"UhJLvJ9B+15qX1j51953Ev22U1/vijxWqz9cZJeSd8nfY/rDZYtTsWvmfuF6Ceu3n8nXMmh9gN8Q"
    b"+DGrX3uPv+Y/vK/f+4Pk790MoMj71yv4KPV+xt/Yl4B+iN9i8afCBex3Svyx5a3+hvoX7x//k/ah"
    b"P6yf3/UTPRVu8oP7VOl3Crg/SP0gFN+Jl33pfGAfE3pAfXXd/RP0cw1FA/QzQeZPsD6gbwj6/I17"
    b"X80P6bsyq4ekfs39NuUb3HfKdR6Yw2I8usgP49OMX/u+KRKlj64+oA/oK5vCn8jUfhhEp8L6E1ZO"
    b"3pHkfWDfP+wftEgrwL4DB9O1u7lP9PXpoqeS/ziVR/KYhfFpffzeMrPZ+X2yp/G+Oz/HAuGT2wdA"
    b"fBB/Dr38hAX6XMpvRN9bDAI/vTI3l+mnEB+4N4B7wTn4k3VvM/EtFr9e3ds/Yf8I/YCnXCbra2R+"
    b"QVllM/Zsuo4c3Dsr/EHdn4lPnXtvURdfq/HH9/gF8kmoL8g5/PzT+UH9YepTOZ/0tfT9IP4U34tI"
    b"H8zXzPwp+9rKcb4b4p+58wnsJy5bnxQ+rajQfuFj4Tc+A++ddf/1/HuGVj5m60D5aOXb5PtkQPdD"
    b"wGdgvWnbh8dN3T0l0wd9KF+j8lXjXsz61oE/PE74IEovwcMgOxXPmZ94q3zJ1PcW+cPSp63Eoxv5"
    b"YZDbJHwwH8wH811hftJzok3YYSX+sPP51V5Mtv1IUSx+cN827qdGuG+J+WnSp8H/9GVGL95w/2L+"
    b"xObW/kgGYPS+PPRnXqOfawrPFO9zo7/GfqdoXTgT5Af5zZK/O9MH7Odif8KM/mPhQX9vEFCA/kni"
    b"lxIAAH9b4K+5xy8mf1MZgMH79JKNFcjfgv14C938B/2VtfrDWsZHHufsZRL0jxgOBNbMRwBAANAe"
    b"AM7wp0z1RwSYEgHOmwP6j747NQnURXTqTnEux9dPqCgJiM8Jql9Xl4JIgEhgWy4QDgIckUBOQghD"
    b"g2VWkUDuxoCZBoJjWUgrNsSCheBAHkAeMDgHqNk40CpIBKIbBfpCgZQowJkHWhmAVq5zwfjqPbIC"
    b"QQb/2+f/VHuZ6n8lSUCC+ieGAP4kYNT/xxCQOBsCzEz+9zUC5PShxP2tEi4m0Z8vBNSfnwuJI0xg"
    b"f9jf0Px/9fifyXSgw4s4TKVqn9X95Pwf+fKX4v/mesKeAvlrlr/0lr6r9JevfnH6c4UA0N9p+ntI"
    b"/Wv2KxM/cxl3/+GT8TAmu5+rlw/4A/6Gd/xVJ/8ZsV+F+JnszwD/C/fF4S/A/7P082HxU+wP+KPl"
    b"rzgBKNK+XPwPJwDL3J9gsg8v+53jf84+ZEK/cboU8h8/GBnEf/6+3C6/KfGTq/GD/CC/GvcD/Vpn"
    b"+0gQf3cJ/7A4lUH4Zz3YvyqAP+CvCP5cOcAd89MigHnuD8A/cZ380g/cNYp+mwNALjYkIV8e98+A"
    b"b48h6PuDfbT3YX1Yn/MgXQ6AX6b2SeKzn0SBD91rXdXTN+Eb0bx63B9LGFtYLOQ9/+o94L0E2YsJ"
    b"n3XWvVAHn8X1SmzfuJ5f+NC9pLEA70NS+KA9jfZsrjcG/NO5BfuMfZGGvqjrZTE/jAJAH9AXKSmg"
    b"77X2wyi8LmLGB/Qn894Q8/vUL9K+l8J8GvG9cH4UoY2Pw3M5q/xa88LTdXRDn14YrR/FTMwfkH4Y"
    b"JfTCpn0O94dROliyUzmngXNBEpCaBAykAQQBBAFJ6O8txvnvVAzI5Q4tIYD23eGG/1gCQApACkAK"
    b"wJR9y8NAVFBK3C7y9d+KALRNAL2r8bSumeD9GfWN7+PDe18cnL4IIXwIH8K3phz2AlQ4d5/P9jzA"
    b"V2p7Lt97IXvZumdYZWdwdg+N8EMDvMdUfegeurfO+FTUX8uegfdybS985N0wjk+Qh+bDODkVzN0B"
    b"6A0zvlNYVD9M8eYiopYfV71yxtvP+VzdkN6vFxR9nI4LXtoSO72SR7cenmf0fOvouBC9E6LXRnuF"
    b"XfpsktnZl84J4wxzbRq70wr8boHfszn4nUJ3SX6XWQiw65W7tXq3Ae4SCU+bi3OAe1PG+D754Lfg"
    b"O/iOdvyM8a6c8H1wP+2AG+dXRcrOtBLxXt+uol1mPpWm3/C8fk8WQ8VxxPtEdxf8Tpe8PrE3bfzU"
    b"8LAJ72rZPmXZS0N+786d70qa2fPDbgfegXfgfQ54H1Q8ZbUb1ukyZKFAvbekzb/dbnsSaMF7mIRU"
    b"vmMevLTe+7DdlQAebHfY7uNs71E88G4A8NbSXc7EGZrfSbpT/d53LFruPvwM7I5p8KA76M54Glxy"
    b"nsfqPEzvLcb77bXgI3BdDtdZqE5Du76pLhbPZp/jDBlurxuiejJzrndGrmdoVjpjq310vgwrqKmO"
    b"R5sdVofVYfURq6dKpZ7EV8UOqSenMmOr9zp9ocrpHbHr5XiSXpcghdOda66rUDv18LTOOd1Fptf4"
    b"5jO7m0hX2VSH0hWOJAPTwXTzTE9HfZ5MpHkX6eepLwqmwLDvXDp3pstYCVKU6UZxPiOh27nuY1Jw"
    b"FEWNdSrMnQa6Lz7vsTq/wdPFdWk03vmGZThntLqNPtdmc3TRwfN58JyO9FrltMJo8aakdnTP6zft"
    b"ACiXjPI0PBejKO+l+BSUpxFQbgDlpMyPRYHDYXKNJmddVka0a07j+HCByWWYPI0xCx0mh8mVmLxL"
    b"dGkSV9Ma55jJkibEVyk0Lqjxht8MBldH8iTlgDgXyWuD0woD0xl+7HjefDTOD/GeZrl0goPiGijO"
    b"tcSjgMX5Ge6AxXtBDowD48D4PDHeUnnMWVLlBhdiOFrimuepKEG4YOH3t5qCbjhfc1wauzsEN71Y"
    b"S2ZK4kA4q8ShcKzLAoQD4TYgPDVA8Pqn2yVsl8MF0rpBv2Bf/TwtTgUon4zybDFegp5C03XvN5R4"
    b"vFOy0CTKI88745M9XpcsapdJAGeajG6fyXsVnckDuR6Uj+l8eA/Pi5CnwJyX45NILsjxfpgD5XoG"
    b"dTdPqBwqt0Tl6Z/UzxO/gjhB8qyj8taPhVeFtqj59BNczmfzgLcYEHnD8qYYYHnq6qyV7FJ0iXwS"
    b"y8OMKO7MVilUwFyDyfmOSDq87AqVylwi78O4xSK/YjlIPmHVlPobnYJmOVjuLstTBo+nUjFOFTmt"
    b"9LXLqVg/fStLTwU4V4HzYGLRgfOOxo3hPCMKcM6Gcz6AD5fAZaIXDhp9yormfUKv+TzV5nxAj1Ot"
    b"OgfRZRK9j+nUH+i9FiAdSLcL6Vk2UHiRzsBzrkJtpeedf/uLsNoB91G8B9KKINmzfLAUl+Kx2/MF"
    b"UTxwe0vwVHNzQd19vCsBvAt2v5rtwm73cbEL2J3A9OAaKsC7lVNeGLrrw98F3UF3h+h+9rs5vE8v"
    b"F78D8fIQT4JesuDz4LqICj63SPCZQcEPs5sf77Trk413iuBlFyBe28R1fsOTU9MZDM+DdhHDNz+i"
    b"sfl+LXkoXqbkRabSgPFgvFWMZ5N81+p52C6ckjfEeerUGmBeFuZ7QZ9HRBm2fD5earx3zmO2fGFP"
    b"I16J4GmgH7Z3r/Sz8fM6RQnj1YLez348i9/DPD4VSyXftwSMEsoPKf4wipRnJo0SxGuRfJ50v2iK"
    b"K5pnnr/O1ZSH5+F5Nzw/SHpS7qzFDdhPIj58z238juzl8J5W3OC95Ab9sOzrksU6i2LeqzC+m4uv"
    b"D8OeqUPf6P6a+MZ5P1h6e+nSTc+9G6s61uu3PW+bvv5h92bb5ClReHgP2oP2FtKeDnwx1h8Li+ot"
    b"Qz5wrwb3QR/rzQK/z/amps/zK58B897bXp7ygznSvtu2p+he6QFOmZaqUep7JsyTP3Lp2w/27BXD"
    b"XrnumWUvo21/SQKdzQPmJuLwIR++h++t9306Z90fS55B+EaEn+fnIgf31gs/MyN8HdbX63op6nf/"
    b"wKmF8LqVduuetuw7h/AvPGdtzA827C+gz4tzcZX1xYLX9ULzcUi4M1+6PYrgT3qXhmdZ6Qaqh+qd"
    b"Uf3J9jMSfZ5dFZhep+lzBaafMiPHKOd7YT/F73phb5PpGYnvvunFBs3zDepz1aiX4/lR1E/2PGl5"
    b"Ux16EvWTMF/I6PRzyXz0AoM/1ev6yLTp4Xl43n7Pp7ogb5z0FM0zkx6en2j6fLDMlvNK6I5mPbvk"
    b"HdJ8WITOcn7U9EX/4Vk1kv6C9l7NNy17mzXfSF4q5+kzZgSa80JT8rUfrxWcB+cd5Py0xSpt43yf"
    b"2jn8DrxPgbwKubOgXZvcG5Hz9OD1yt17vnOj3TW4C+vdnNxzB+E+bHYdehedViPZ7MGUPV8Hf5Dr"
    b"Wuv2fF3Oqia+ULOkZadND7lD7pC7dr6Py53J8NC7ZYJnxnuf4PVOljHvdp8Fzz8fflZ4H5wZnxse"
    b"bT8X0XXp+P1wnla709xuId4VwN3mNSql+X2k5w61Q+1Qu3bJs6q9iMdLcipQvNOSD8LhocXt5vHu"
    b"y7T4KTuzOov3SYLXssw8bU2aeg2YQ+mzO9XtDd4p39Ci9165c0Gecc0bkYO9dszuBNzHZ85cN9uV"
    b"zZEZmQQPvAPvwLuZNvx0vCf0AsArhbw0vo95XdzvztC9yHzrwMtQO+Sus7/e6L1TRhvvg8UavPcK"
    b"nmkx+vpVmp/Lwny/XXXPnWnaDKvFi+Jc5B0A1u1J7tFiAblD7i7LPVoEsjruevk+J7tT/U64fJTb"
    b"wlDnAnumEezRImwXFpfX/2MtToB9+lrw8LqVXp+G9lGDU38F0x6q0SKa6HXW40c1Uu8Uw2C3eaKM"
    b"sjkyOIoruA6uG+J6jfROUcL1aBED7GrgHojTWxbXg9OY7nRGrHeITitdp8spPCaPFslY0XvgpgBM"
    b"d4vppKZtgTq1dCTd+e5CYEDpZpQeeY70q946mD5Dpms0OpvWuwrv47kEqMcDRm8KqC55hIbHCenR"
    b"IrUG6VS4q+V6tMjIkghLnXo5mYdThdFdMnq7TEM6U9++1+msRu+UhW6nKza6TqdrXbd9LlBHNx1M"
    b"t47pDC5nYfqEpjqY7j3Ta6LXJZA7+yVa5JRiCOeXckXy3pJIKNqEDqXbrnRBqjP266lAZ53aotfq"
    b"0aLQdjgl9NSvRnT40KsLsA6su4l1O6XOxXWJi8TQpA6ue9xVVzAFBljX53RY3Qmrc6idEeo9c+Jz"
    b"eVafpvY+rHcKzA6zw+wwO4fZjYDdNN2jgxmPZREPMF0L3eF2e9xOmxUTHS7YFAa3Tya7YsFrw7sm"
    b"soPtutdZV0x3brVHQSS9uz6R7YxkH++5Q+1QO8Nc9rpA7nbKPQpiP+weHT5s68Iymf1y4WMRs3sL"
    b"67TCyHZVgIfezYwoSHv43i0k34+FCvThYrrjzil3nXwPpg5H8C7n2Emm7S7H8BLkXqO9LnyNdn67"
    b"cwOe0e3AO/COlrv3cG+KFLxHAVG0ib1TegHf+xPME94DsWJI8SC8Ib5fGZ7q917EC3Denc67TsQH"
    b"MLyjhpfXi4+4r6rh+7DhO5c7Xpif71LKsOQNmt7o7qkW7KIKz8PzmqbQTCf9AOa12b4f6VxFseiN"
    b"sR6mN9WS78yqGZG706TXC3lW0gcQPUSfTsM8VzGFeS7RM1NfcgiY+RqR05r1gD1gLwx7QeKz477D"
    b"/Mngl0R6Btx3L6wJ9/KED94ba9dP972yeTeykW+d7wPw3gPe6yf+FN0bdf5k3ROQV9LpB/CnKB/C"
    b"h/CNCZ+V9/RSWGH8XuhLNL4p6EP5FqwTL9i/Z5Z+COSr8T2MD+NbDn05vNcyqQfHesL0HBjfpPE5"
    b"oS9P+RZQv5/1ppUvT/7QvuPaZyF/aJj8lmg/APYlOt8C63OvWDOjnr5e5ctAPwXg0WG/4LrMifuC"
    b"3X2IH+LnWtNSUk9/GvUJ7/OjX01Xn/knTMq/3rh6KVC/g6tfKkJ/KKtM9/7xU5yxSEZ/APPLHxaQ"
    b"Xyv7nejwG8X+pABAIL+39IldXjSwqNPf4T9bEAD+gX+dC9pL9D6//NXM5+Erpr0vIn+w3232axD/"
    b"JPbXC8W1Sqg7AARQP9Q/mz6/dernCAEM6O/JAGJJwbWpPpzbAMB/8F/z8awkup+WAHoDgQ34F4sB"
    b"KvDPFwMQACw66hWD9Vn8H1oxn79LfzH/T0gCAfjvPf/dmu8zc/0PhAF+/AsWTPgfjADR4ecQAhAC"
    b"tGwDKGQVxIBpBaHArVCg9rhZ6g6eFYXJJQokE/MAdzIIkAlmkwlc2DTg4hI+WoquLDApH1ieCwa3"
    b"EYhtG1CZDRAMEAzkxYGrDQfJvGYISckEfREB4cCecNAXEhyMBu18kMjNB4MhIUAymF0y0JUOEAz8"
    b"CQbtkp7KXDcaRMQFA+UBAenAp3TASXmlIcGHpGB860F/XBhyfH2x5osMaUFXWmgSg6vbEa7CQuh/"
    b"WIjC/FQQF/THBbWRYW5HAkBamPWaotiSgKygPCioSAvhpTi7ScG2oNAp2LpgZ16ozeFqUmjHhVBV"
    b"MZQUkBYsTQu2JQaEBZfCQn9iaOn9eCGf4kLUvRR2S0ZcUBMXOsFBRUgIrcsMjk4+Gs8M5sIDAgNL"
    b"YIgWF+rnlP9ZlhVOgSHUVEwEhqtsgMRgQ2KwaGqSgcDgUGqwMjAQqaH5wuvIgHWMEBg0Bwa1McGW"
    b"wKA2K0SBkaxgx4YHZIbh3NBKC1asY2pfZLgUo5nBph0Yoiicb2TQvw4SU/EtMRBLFrkQF8hDI/Bt"
    b"XIhwfGMJSSFaLJAV5rjfgtakYDYuBJriQoSkgKTgR1LQGxeMbFwg0oLe6ICNC9zD+7hg8vgGdiYE"
    b"+vHThkOCpfsqRBE2JSAezC4ehLbHgwDxAPHAXDxoIgJrmdvUI93pQPMsI85woHYbgsPpwIKEgHBg"
    b"wfKnbMnAuk0Hl3jQmxOQDZANZpwNTASEQH1AaGJBNMOZRggHXoYDnxMCFklFNPA3GvSIXzAYmD4y"
    b"2vUWgyhql3mubYRIgEhgYSSIEs8jgatpAJHAskggMRZcLuJfLNC6vaCP63q2IyATuJcNHEgEfeq3"
    b"YzOBaBqo3yDIHEAryAMu5YEoRSLQctQ0zXmgt1gSCqJMZx6QGAqinCjNeZ3v9v2EK3kgigoEAo5U"
    b"0HdhD1IBNhEgDpiPBu4tVsQbA7yLAsbiASf/r6YOYfsA0oAnaYAhEvSGAy7Rxwui2J4G5OSCThrg"
    b"Ltg6YFcYEAwEjMXtLBDgkMqIAmZjgv4MEB/0tTj951gM6388AlxP42G59IRoYGEKEEkARAywJwJE"
    b"cWhio0BTEAVURgHv0kAnCHBFgilBYDgNaMsAcXQutmUA5AALMoDsIBDF8VBBEEAQcCEIUMPB4jQM"
    b"JYCW+ckSahqT1D8uf0kbCCzTv+AUoAv+BeAfxcmpeIB/JZOCAH+X4N+JAILcb0qteq4iB/7D5p8C"
    b"/w7ymy9bJSXK8XLEeYA/4K/C/MoigPgsf6ELgv6gf99opH59jmCXnyQ/8dsCvWNY+8N77OqbG2QD"
    b"+OOJ4MdEH6nYB/Nt3AOAy/4MnJdDfMHCT/yIh/MCJaUXHK0Ywtck/GPJzsUo8we9D+PD+OzGH3a/"
    b"YKFdaWBuRHFOLyqEzzynp7vg52TY86eAWe3RO/lIYpFy3YP2A6fM4CHEmGFfkMU22HdLwFtkmj6y"
    b"xPRwvVe2F2G9edvLZ32ULOB6uF6O7Rd2qZ5b9BNlL4L6MeAzXtaTZXrOc2ywYy5I3yZ9Zhnou4J3"
    b"B/Q8jG8A7qHl4Xmfdsc1y/kkwBR8WN5Sy7O7fuynXWO8KOupP8d7kF5rCT9ler3ZGTfTevMw/CwN"
    b"3ykxa7F48o2Y4aUX43wH4W1ry3fLwdhaJtrwE/5g9k6hNtSTEIaH4S0yvOjo03USDZRBl49dQBnk"
    b"OUDP04cXYvgUxWOtfPDdIb5nzuC9AN7Hi1G3w+4u2L0pqu1O4ThXobq9U8B3N/keJTH8zm93rjLZ"
    b"8JMg34t73qk0E3vqvT80cJVAPBAPxM9L8kA8EG894CmKpxUa5dlRr1bxIpKPEqIA8oD8nCDPrHkt"
    b"iBedEi951ZrxK4HioXgoXqnieVCvoxWfpDYovoDhsV7NFL8zcN484q+m00RJxkz4fsfD8JhLM89e"
    b"vL4+/JS9Wu09zBQT4KMkPxW5iGfezRWMB+MtZ/wg6LUxnlZqt3fOUyR4IN4JxNsp9mHK2zKhhu70"
    b"jB3wUDwUD8U71ocXbrgnRbtYOSM+SomCZjwUL6z4zH2+U4q2ZWl6DU8rSvgOwUPw8gUvincpjBde"
    b"YDKB4CF4E4KP0oDhAp2iei4NE+aH2/GGTK/G8uygl4X5kTY8tSUfpWHz7/kLq0AfpdEw6VOg3jjq"
    b"M5BeseZVuB6kB+mNk752uC2uh+lhegtMf/3FcHHG9Xpx7wvsnZ4sf/Q5BfHU86inFKQ3QvrMI9Dr"
    b"UP1k0E/lPkDvCOgtnhgvoHeGIoX1cjU/4HqYHqZXOBhE3yr6p9pwi14f60F6Ozr0jeo7BZNvgHpf"
    b"uvSCnpfc0gfqgXptqOcy+VTUq/I8UA/Ua0H9pU/PJ/rU0FI283Q9G+4nwj5K46EZ9An9K8287wc6"
    b"N/OvrqrdpE/BfBuYn6FzbxPyB7kP5DuAfNvXtBkpaXougsBXp3wu2QP6gL4J6IsWFRNy5M/KGbW+"
    b"vDAQGW7kT3V+U1zp5I/051k7+8S/6OjPlPqONfUNAH8Q/aA+qK/Q+43yaYXV+5JXs5RRZM6+j5IF"
    b"sA/sS4a+Wu1fkf8IcqnevzpTDvodA38H+bRip/qHWvMSEsCF/Snsb5X9Mz+a/BLTgG3oh/whf4Xy"
    b"H0Y/fxCQ1NoH/AF/F/a7lVTU0r8f8UL052j6Tw8BkdIQIMv/DO63PQHIWGbnqtvfj/4U5jdo/sw3"
    b"7PeKP81Gv2Eb9iF+t8Sf5tfFOvbzO1+e+FXP48E6O/C+PO/3rpHpNvjFW/18kp+8I0CkUv0ywM+F"
    b"fT72W2X+/lk8rAvmp8pa/lC/mPqVwT81Dv90vFje5cfBrtxQPw38Uwqr+nuvQDb4udUvf8VMUewD"
    b"/AC/zEXx3W7wyymj03om9vojo+rXL35yr17XD3LLtPtuCu+b8n6mAPpGtZ9mvMUS7V/IX6C/787a"
    b"PLK131uyxXWhfWOy7MWgH8RwPpyPiTz+Ol/toj2sas+CU9Hv/FAe82vjS4I+s/6VHwc3xRr7FjNf"
    b"APvNT6Wu4t424QP3wP0Q6YeLftzXrjdg+wC0B+0V0l4m62dme+FJO0xuVyL8WNtkfRL1VNpHWSif"
    b"+MpxT7N8irn6lvF+BPndy3VYn7rFeouUD9Y7dtRbm1QvkfYcoBdEfQDTw/QwvSOm55uYz4t6dqvz"
    b"q55B9ppVr7xpf0X7+l8dsle4/A5UL0v1Xdtn2j2fRaNFDuVNer6A5l3TvDrRC2Jeg+gJx7tpee5F"
    b"c+ofYPspcN7NWfbSDe8n6UncS5yfI6h64uLjVzC20M70w+FykF7bLraaOQ/MW4/5XuSrgzyD4QF5"
    b"QB6Ql0h6ZsNrdXwgk/HyFsCE4q1VfOPoqz1jVbt9FpaPstjcsW+nYV7FwW8XjeQ9WxWzZ5HMgb1j"
    b"McsGhOclvBzH26F3AN4ZwCtBvBy/CyJetd9V9OB7AB9lyalgVs2cAW9L8c/wnEfCYu7IT7D85ed7"
    b"jK/yyLbhsN7pbXg/9ocdPWUpIG895FVYnkvwrjK+AOKBeCsQzzkrPv6TPbu6gvFgvOWEn4XjCbcz"
    b"zK+nf0N8H9ce0AtcmzrLa27Jn03ff8QppVPksbKNJ015xzRvTT8emndK87JFLxHzXKy3FvOBxDk1"
    b"kLy/krdU8DO0fM8EerYefcS5sA3PfBsRyNfzZNyUPHs/fgLula0+D8Vbo/gO5bOMLPm5HL+bkyWa"
    b"WFwEPAzvnOEnO14J3FulOJepy8mD8CA8CA/Cc/bkOY4/JeM4UnxTasipOP4040cJL6Mtj91b5wP4"
    b"rt0zitjJki9kKH6Y8pbZHXwH3yWjvbdwHfFVO98D6B16Z9C79XKfKd9NHRZWuAs/H7nL4DzvXPj6"
    b"q6ZA8DYJfoTvTaEaPhs1vBzIWzwJHn6H33XSnRvx8Dv8ju47+C4J8sqa78JD0so0iRcr0zBYHp33"
    b"WXTeu2rP2fzeqH0y3fWDveA5QevQuhao69R6AKwD62i2z0Trkw7h6i7WF74vIqkc6nkAqttDdWoL"
    b"nZvqcuRuEdDBdDAdTAfTwXQw3Y+mOp/V4fTZO52m9BrvcLo2pw/PVGcow04XFLt5mEPoELo2l/Mw"
    b"XfdS7gF8Dp8zDDdsPlugi8xmB9FnSfRT+xyzXiwheh5eF9k658e6HToH0J0E+hSkH51siOZ9Pqeq"
    b"XOmBUgPYHDaHzWFz2Bztc8jc0H6kXDYXxDi/zevLGWY5ZD5TmReM9lbaNB/0+ESXEz6fdCUgOUgO"
    b"koPkIDlIPkOSN47WxvI8ohQNIs/IX2RK5EA5UC63F04reUwUrSgPYHKY3H+T54npApPD5DA52uTs"
    b"O4LSUH4s+j3e+Ql4HB436fECHofH4XFnd/kEx8FxcNxajkd5eiogubcaB8nnTnJBlivWNwPLL+dB"
    b"5BA5FjYHyPWpHCK3V+TkcudokbvucRGM01i+0FRs2LsTIofIDRUmjAPkADlADpCjQ44OOTTuvMbz"
    b"jFKGXe6AwaFxaHxA5LV4gXFgHBiXM1/FdpED49XNQHccGofG7dZ4L8l7cT4riMPizlu88XgHvdoU"
    b"XizOBRQHxdEXB8Ul6bpbBr87F4pHRQCMA+MWY3xA4gwcz9Rz3FKJA+NeYLwGuYEmd8PwcZAzCxwS"
    b"h8QtkbjlIjfv8Dw3XEzNT4mKEC1xKBwKH4F4TisMEJ8NvyFwbwSuV+E0e/cBnNve8Df8DX/D39b6"
    b"W3sbnK0HDoAD4Ba3wVkdrkLfRWSnvgFwAFz5RBQAHAAHwAFwABz9b/Ab/O41uIq5J7W8OwX8Br89"
    b"4LfEid/QN/Rtqb7tFDjwPRN8M7e+wW/w2yJ+5/byW8zgBfANfLsBcGF2g96gN+gNek9VN9recDfc"
    b"ba27C6Xu7iU3t8ALqBvqdkDek7wNc8Pclplbr7uLeLSYJ3dxKfaTOyrSUwG6gW6gW+dckyLrK/l1"
    b"MYDuQX4XIDfIbT25J2sb4oa4Ie6+EgbjA9BGbxvMBrNNMLtf2H3MlmhtfmaT1i6AbCB7FsAGsoHs"
    b"OSP76pcHfMOrmSPMsAaugWvg2iVc29HDLkBr0NpWXkvzNFwNV8/O1X2/UQTVSnBtt6YhaogaouYR"
    b"dS3hnq+UqHoqrYviukxVdQ5Tw9TWmVq6pCFqiHquq/0B1aKehqlhapjaXJdaXauaRulu4fV0Dk1D"
    b"01ZoWhmfQWlQ2h9KX350/DpUNKeleTpeLE7FRkAbRHS9pl5T4Gg42mtHCyOaUdIsap7I6RyOhqNV"
    b"ePrqcrHBATvDzu5N7BhEMM8ITDefGzErtrNrYpakZogZYnZXzCxY7mNzRpZJYh4CdE6eoGVoWdmA"
    b"lCFlSJlJzNKILKGvPJXLNCQrkbKLSA7jKyhzaxlKhpLtV/K0pnJfZ1mhk4srHcPIMDKMDCPDyLqN"
    b"rHQERo3cy2OJUBaWsSUzl6cIGTqGjr3UcZbzFsUwho1hY9gYNoaNYeNxH4/RmcHFrMVbF0+xMVwM"
    b"F1vu4n4Ut0wLGUPGkDFkDBlDxo7KmKejrJjFk0Rs2ToXIjKGiqFim1XcT+KOi2lCNuTiHCqWNaKo"
    b"OBW4GC6Gi+FiuFi6i2lC9t3FozgGjAFjz2A8pQDGaBeDxWCxaRbHiwAuhot7bayExU2ZBYtHvQwb"
    b"w8bW2ngExlbqOIeNYWPYGDZGyxg0VkNkS/zrk4nRLgaJ0S6WA+Kc7QQKg8KgMCiMNjEsLGUM+Fab"
    b"f2FgGBgGNreHnWz89gk4Fz1BvVAv1Av1ogEM9EoZAxKNF0TxGbziEyAgXojX7a6vBvPmEC/EC/FC"
    b"vBAvxGuJeIdhq9q+Fq+gxrhnHMAL8DoHXiXWRZPXQvIOLBcB9AK9QC/QO2v0GpGvRVMbhFaDgHlh"
    b"Xpi3B75o8qLJC+/Cu/AuvGvbtIYe1Hra5R10LVY/g3lnsMKDYvVm+TTwwrwwL8wL88K8MK8e8w4X"
    b"r9mLo2GAvWCvefECvUAv0Av0Ar1AL9CrB7uXli8OjAz0eorePFRUQF6QF+QFeUFekNfqJRsgXmbj"
    b"wrvwLrwL78K78C68C+/Cu3561+XJvAqoC+6Cu/Zyl+VIbZYxF9gFdoFdYBfYBXbVr8frn3VlTdRl"
    b"x268iNoF5AV5TZG3YW28iNtFCXpzkBfkBXlBXpAX5MUhKPR6d/qhJSa1d+FdeNe8dzvKpRU7+7vw"
    b"LrwL78K78C68q8G7WobxpRciceNiKgOc67Zz5Yg3h3KhXCgXyoVyoVwoV71y+YUL5UK581Yuurlw"
    b"LpwL58K5cC6ca79zxYwL58K5mLWAbi6UC+X6pNx4EYC5YC6Y6xNzBWbjwrlwrsfO5ZqyEC+SaQXS"
    b"hXQhXYukWyuXoG7rHGAX2AV254HdqyuAdWFdWBfWhXVhXbUjyopTwewFSBfShXTla7f3J8FcMHe2"
    b"zE3AXDAXzMUUXSAXyAVyndwVbfRHIFwId47CTSBcCBfChXAhXAgXwnV0/VwVvCXX2gVwAdzZAjcH"
    b"b8Fb8Ba8BW/BW/BW/XxcHb5F+xa6tVa3bcGmZJHm21zZCbaFbWFbP23b7PnW2gcOvoVv4Vur2rfg"
    b"LXhrd/M2HSw2uha0BW1B21nRViNygVvgFrgFboFbn3GbALfALXAL3NqCWzRuYVvY1rJ5t8AtcDsr"
    b"3GagLWgL2oK2mG4L1UK16NgCtUCtRdMRUi7KZgAtQAvQArQALUAL0OoCLcd6XyAtSAvSKiFtvMiY"
    b"CogL4oK4IC6IC+KCuOjZArgArnzgpuaAy6BcEBfEBXFBXBAXxAVxQVwQF8QVVu6ogbmmJUxs3gK3"
    b"wC1wC9wCt8AtcAvcArfArSrf5hNm3DJrFqAFaAFagBagBWgBWhlzcUFakBak7SXt2bXYjQykBWlB"
    b"WpAWpAVp0aMFaAFazaDNZHG2LpaDNl6AtCAtSAvSgrQgLUgL0oK0XpI2kwVa5bRV15+tsUsrkC1k"
    b"C9lCtpAtZKtatvHhzR+0BW1BW3m0zaTCdrg4MxXBNHIBXAAXwAVwAdzZALfGLYQL4UK48oUroZeL"
    b"ibWgLCgLyoKyoCwoC8qCsqCsacpyshaEBWFBWBAWhAVhQVhMpAVgAVh7ANs5YTmD1hCYigC0Aq1A"
    b"K9AKtAKtQCvQCrQCrfrQerEq0Aq0Aq1AK9AKtAKtQCvQCrS6MDmA3a0wK8wKs8KsMCvMCrPCrDAr"
    b"zGrQrGxwBVqBVqAVaAVagVagFWgFWoFWc3thwawwK8wKs8KsMCvMCrPCrDArVg4AWUFWkBVkBVlB"
    b"VpAVZAVZQVbFc1lhVpgVZoVZYVaYFWaFWWFWmBVtVpAVZAVZQVaQFWQFWUFWkNUWsg4fbhZ8BV/B"
    b"V/AVfAVfwVfwFXwFX+3h67BdAVgAFoAFYAFYABaABWABWADWjf4rpg6ArqAr6Aq6gq6gK+gKuoKu"
    b"sujaoSbmvAKugCvgCrgCroAr4Aq4Aq42wDVepH1ldJs/KAvKgrKgLCgLyoKyoCwoC8pqpuwAX8Vd"
    b"e4VbsBasBWvBWrAWrAVrwVqwFqxVx1oR0wq3bkFb0Ba0BW1BW9AWtAVtQVvQVhFt5fRl0bUFbUFb"
    b"0Ba0BW1BW9AWtAVtzdI2PoBIDl+BW+AWuDWN2/jwIFyVqF1g3GkjPjzWAyURLlAv1Av1Qr1Qryr1"
    b"Hr3bFMgX8oV8nZAvXbasJWIvc3XwmGunlMS5AivDymzjf//3/wNrLiSi"
)
WORLD = (
    b"R0lGODdh+AIsAYIAAEGJfySNljh+qyh1ilJqpTRojRAqQAAAACwAAAAA+AIsAUAI/wANCBxIsKDB"
    b"gwgTKlzIsKHDhxAjSpxIsaLFixgzatzIsaPHjyBDihxJsqTJkyhTqhQZoKXLlzBjuixAs6bNmzhz"
    b"6jQwoKfPn0CDCh1KtKjRo0iT+lwpsgBBAEwNEJhKtarVqCl12sTKtavXr2ANChhLtqyAhmQjwjQg"
    b"M+bAtjO13nwIoK7du3aV6t3Lt69PuAHCTtwquKvVqYUbyq0pMGfix5AjizRLOa2BymYJWqZcEDNZ"
    b"wC0JgtZqgLRKv6hTC5XM2uRhqhsxDxy7cLHt27hxv97Nu3dVjANaWwy80bfx48ipel7OvLnz2Z4v"
    b"c858kPZlzZWluxQdYOfB3IxHqv8ev1q4xsV1awKgiddu8qsJCVREjFC+wN6WoWcX6Lws+P8Avifg"
    b"gFT11d+BB4Km4IKhGdQWQwRGmByCFFZooXMMZhiaaQYBKNdATllEXnAhabhWWB6GV1B7ePk2kIQw"
    b"HnbhjP2laGMBMebIW0/IFUUjgiYG2SBHOhZJwI9IJsmciSF5yJRR5p1041wGsciikTEqqaUANpFV"
    b"gJdTTmnlXViWOdVeFyZ01ltCEgfZay/ap1KBem0pQJt4zpRRmOrhFWVYcFVEZWneITRme2ZGCJSd"
    b"mAHGZ4qHRippiwQAkGhSJWn456YE9VSQahbmKSSAHfKJVwGT3sWpRzIJlGFBj4L/l6iAPjKqZKzg"
    b"paqre75NOqBSZWnk1qrEVhQUT0glKWpcuDpJKE4JpVosSM3iuuu1ZBo3wJG2dnshs7ZhK+642Pql"
    b"32zTpusVsN4uG1O1tg3kp7qPVdvYs+HqWt9vcQq4kLdauvsSuQQXPCmUChVI78JRpRawwOA2y/Bj"
    b"MIH3EGGlQttYn2PyeynCCgFcFsQmGmwytrzNB9vELHOF5o8kO0pqy621tOaHGc9MEE0NqbrvrHQW"
    b"dVCyniUlwACVxezSyUxLa9BuDfVG89SFBYWk0m0tRjWn8N7WnkPzWlRXjiM6vBxgTaet9kRwbu02"
    b"sUtJRxnJ52H8dmRde602uWZ2/2r2jAKLG9PeBN9t+OGd5cffWG1KGSLiWeGkYbWEF35f35/+VJFn"
    b"WLtbuaTy2gX51HWN/lCQDr37+MUam75RAZ2rnrdWlRMENAHlDdcg1guZiNuKpbsu/PAguUt8YrGP"
    b"NntOTMNXEIyekpgp6hjB5SxGXx+v/fYUAcY9SslXvDzzaUcoHGgmtXQj9sAH//378Cukvo1Ma4/1"
    b"+OjxDTTyL7m6XVMqQsjqKgIVhRTQZ/FLoAIZQr9xHQdxdxoWm9zEwPGt52RF2l7rBMIisY1pgSAM"
    b"IetuRLABiRAi1koV5k4IokIlRC6gi5TtVsbCGo5OTBi8HX3gR0IHEsiGKORQh//wxR7RPaV0COyX"
    b"fA4zw/doDiJxA6IUSRKmEuoQOdzLlQ9NOEWL/E4wh0EKRWizpi6a0Yv/+RyljLTAHm7xMEk846qi"
    b"CEXpyfGOgtGbGtmowAaq0YgJgxoeQTImpTBkKEyxziAXeZCq/NFSOQrhI0EXERcxMiO7KpsYL8nJ"
    b"lcwqW/7C4yStBJGUdTJae9NkX07JSo9c0Tit5OAfY2kSwqlSNbTM5UNe2TZdGspkvlxJ00aUpGAa"
    b"s5GzOqYy3xbHkCzFammKit2WCblIUvOa2BQL3lyYzYkhJpTdDGc401LGlWxQnG4zHzrXyc52thKL"
    b"lbyPO+dJz3qeEGqVKqA998n/z376858ADahA6bXDgRr0oAitXncehz/HeOSW5EmoRCf6lf2IJWlD"
    b"OtEEvceWl6SIIVaCqEg12SrzTImfc9EaReW4nO7970G+w9mTRkrTo/DTlIVpaG7eZMnn0bBmQ3IN"
    b"POWZmHJix04QiU5BZNa1h9Z0RMgCyvBu8xWcPuQ5+lmOTsPEy934RWSKTF/jovbNrsoIrGjlXPjO"
    b"qZgwReSpUiWJUbfpIUnpCJlmRZDcLrRVnZi1N38Da/g4SpEBKvGvZ02rYkcmqhEa9l4V1FgANbKX"
    b"9z2qSvpD7IQWW6O+coxXmiXQUQQbvpPQJzkg8arRRDZYj6yvhTbRpxk16hAO/+3UgFYKrXE46x/P"
    b"5iY9qCofllY5kWAx5EGbct6fvgqzwYrvi7CtYnrWE1xKfk9TErHbY4noFF/pFnfg3Q1amdrXUYJy"
    b"uEIT64KwSZ4EOdejvtVj2Jp5XQVx17MGk9BQeKulL42Fcm+M0LVeg5qsrnQizL3asuIbW1IesT5I"
    b"dF8CGdzgvUlFtD4Ja1b5C6TJ4cS8IM4LUS6quAM3hGisJdnyTnlZhfDsvobN36E4AhRBqimtLmEc"
    b"aHTcuRCXz1MCAfJCdmTiOhpISTGLlS9lR1UU1nayBuigT3WY3hsv1rk+nlSV8KpcivCryJQdbXPX"
    b"er1r4q8jsl0IAvUL1zqdTf8mWR6lQ7p8uaGC2SRP3CtGcxzB985vUOH07bVkSbgitRlpHUZbnH18"
    b"56lxZnE8HmtHqARoTnJJLn+e3aLDdmEsGeRYUa1Vc/ycp0U32nQahvSrXmea7d4xJ+7KG3UrPMsp"
    b"l2mTaiG1qCJF6139Ms0IBfb7JN1R2RU2YxuTMiDrq+uFbjVtXMZwlTkisIlk7T/tEzbYJHzqOxI7"
    b"ln0mM4OF28tOwxIs9iVJpnVGEfp2m5USbGuvT1Xd0GVPeMmjcHWtCM5zfyVQ03sxrITY7iNy+t1m"
    b"/i0wiRduUen7JihLlHlo26RpaoTbT7E3VLSNcFriMMBWxWMKdXW7NlLp3iD/1XLH2yndgmWwhrI+"
    b"FB/lSPCBy9jgfuL408q9chu2nN+61WAaI87FXFbag+5btkTk1MSqgIwnQY5qZ3reso+DvKuWBZDL"
    b"7WxPbgvbUpD8CO7o6Lc8S4SMVF/V0P/48gnXVc6lLChAMaWQuKYd5p/d2wp5eJe3Ey6QPUVnqlIz"
    b"kKdPPKh3Ny1V7Mob70oIiKbepdSOmbZD250jJU68Sb8r90vC3SJfprzaLG94zR+O88b8O0VH395i"
    b"mh5xfxXnuBAuLhFJVSg/ev3pdaj73tse0RQCi8V9X5wfdpr4yDeJUrlS8+RfRJ3Oj/7Wmi99IoGz"
    b"+i0zLva3jxJ/c//74A+///jHT/7ym//85I8o+teP8AzFtzGkj3/c+ML++i8TT01diPz3j2vI5E2Z"
    b"FmN/6mJH13FUjyYRFBQYJYUQ19ZkKXco/Md/C6h2LiRTLOdiAigZc7Vh0bF80AFwb7FRyPUW3HQa"
    b"EfhU/4RaKPJwAocV17dyelVcmccdGoU+IkhBILIxR3cSJ6hK8zR50sSCuXEVgWdrdAZ6nUcv/xNC"
    b"zaFnWmJl1CE3DEhe1+NqGdGDhPeDIbc5sgFpTggmQjiEvPdpZFh4QYZ7B6I937WBJNYf0AFpbCgy"
    b"BkhGB9g7zkYabnWFWKgXkKNwfVcTP1UYW/gczRGGcsF5BPYyYKUZ/eMgN/84gUsFiWyDiNzCYdEE"
    b"h6S1USXIXTuDbb9HelmkdYz3eDvnMbyUhpioVYZIiU7HLuPVbP0zKofFilNhiTjWOVAWRPESXbl4"
    b"YjWlUELifx+VbVeyhVLRdH9liw9Hi2MXFL6hWLCIeBASiENWZ11li6+YJw7iUGxVG9AFHLikbjaY"
    b"GK+lcaPIjOKFjZQxbqCFjtpCFNmoNKnFjOqYYti1JwzlgAIkEnyoPUp2EETnjlZRj+soaIgikKol"
    b"Zt1CHI1VEl8GI7NIjRxkhKASjzEzEuy2Mxh3TLgSLStihIhYj4ZIPrnVeGv0VwnWhA0BcDjoKpzC"
    b"ROYmVM2IYnbiXNQSKwf/x0IgeBFOoVIGZI5jQ4s/YY8NGF+n8jmzUlkssV7pYmNh0Yo0qWCkphMt"
    b"GVmPImU1NILZFR4O9YAyh5BEyWTlZV4fU3olwpS0ZHah5mahEo36yIuQUjDHo5X+Q3EHERjjg4gK"
    b"yVt8BoYN9UhXZC7oIix0mU2BhSFTOYzwMmvSspGG04g0mG5wmZcHCUfFmByKSJCVMZb5RSCOtyNH"
    b"lmoV8RJsmE1nghrulZj61onsgUqqonOu05IU9HB7tFmauSV+1JkmWZlXN5OGhImJF5o0ojSeRShY"
    b"+WvW5Y8jmXdqg5lDeZtIVpTMuWkn8xN4MW2imXYpGZ0Cw5lOQ3MUNnvy/9JlGMYQ0KlWHjad1Ml6"
    b"oNZIvReVtkKcDdU+Z9SNNsKagIYb3zmJKtiG58lYSrOe1TligAeTPXeYYwYx43NJDXefLjZAFghj"
    b"+9aOP3OEZUcUEumfNRmNbSGg4hJ6ccd0THd3qKksSdaRufRcu+hYFZSDjeFgEVmWuaOhD8OhS+Oh"
    b"83WSIOplO/p6fFGjJ+okVnhKEROhaNSNQAlsr0SgN4aGP5Jhc9NjOHqcwmaMc9ajxLdaw/lew5hw"
    b"VfmP7FNw1vgrt1QWP/pmJTOl2HKlFjqmVip9+5Wg+XZb2LRVYBGUZLqHjQIXavo5KlNWBmp/i/It"
    b"qomk1IRfMwaQ+/mR7f9jaPu3JB3ap7UmeSOagQkRRej5XncZIoYKgM82pWVyjCOVaGkqqQtnqSDx"
    b"aGZhPJM2fEZHmx7qpjFyoSWKIQ1no4OzaaiqEpuxqt/Gai0IWZYmOcrTNTiKjDP3acEhav2BqwsS"
    b"Z7uKFSUWaQwSOZ2kFaMCYOsJkjFCd0l1q84KGp9HaLA5T1CBKiIEoIQ1GLD1HV0pcrCmoN6perKK"
    b"XjOaa832iIoGXLSTqHSxUu42PL8aiZk2GK2TdzqpawZZP9zare1JbRBzOsX6llEWsNE6LeDakAbb"
    b"i46pdNuTseKmU81Ziopyr6yCJxchE12KSR57sUCVUSh7TCA7p/OaWRL/SYoqcY+EyR0OinTl6rKr"
    b"wiTG5FzhSW6mlDKV6hVouZTl2G7HCbQ0I4m6uHE/uz2FKrImU3TxkaErsa4jMT8255MXAUiOCbVK"
    b"GG8bkzNFRK6+ZrW4WLS9maxecasuWRLBmjPY83VJZ7aIQ2n5wrD4Jp+wSnJjWFSRWZXAerco4a98"
    b"e0Nx2Zumsyzuyo6E62lRUpqEdEEtOxEo95ONSzy5uSv9+WqLGZByq5wn17kQAaOf20c9NKGV+0CD"
    b"hJMDFqospBM5qZFt2zNN1LpT40Y2q7VTpK2Rcro+t4n42a8IVLY7Vx++Oy0/p5uzmrQ8RLuii7Pw"
    b"irwSWkQS9rQhukNv//q8TBG9QPdK8eN3tWt8LPauYDOR9GmxgRSjVsGkl6qW4ruxVveheom6+qm/"
    b"wqtLXTmkQhVtvkmgl4cd98uTwGu6mvU96Bu7XFenuBs8PkPB3FYpScim86uWBxwR5JTA8ha6zWm7"
    b"Wbd2W1eE/uR1zMuDD+vB2QnCkyljtdl257vAaxN3EtV/mSNkMOwVfjjDs+q6D6xGlJrB6xQ23lq/"
    b"z6SEAijDI2y8QifC9NqwbXpNVFtI9KesiLQSMwgR0mipOJJPhWa5EzalGhy+1DR4KBglSwi0jvSZ"
    b"bwzH/7tAkVdJaJxLBSN/H9HFPVyg+WQVkIQcJYm9NlTH03jHjHTFTP/Df1DnEXzcx/KLWJwErd+L"
    b"paxUOXsIySmBiLE0rgGFyXtIgJocEpxMS5N6UKkUypg7yhkRdMvUNCbGnhWJJKw8ErHXTQZzajar"
    b"f8JZIbVsy7x0xN6bdjIkLxsxf07qy9IkvoX7y/b0nMHXFQvVuM3szDcFfMxRL9qLfndlzeI7m65a"
    b"f0Hszd3WhVjRqZYKfeRstuzLty+4zkC7zVCrzvBcz9wcwfacz+uXHAJMVNSrzwBNfLIb0ARd0AZ9"
    b"0Aid0Aq90Azd0A790BD9p5Yc0RRd0RZ90cJBvFgBihjd0YAysQy2MTalxc8UyqLs0Sh9sm2sIPO5"
    b"wyb90jyMfuic0oX/0Th3CC+0CtOZ3Bqr02IyWcUM44k0rXzalzrBeNNldkg6XVM7SVcBuDPddFs7"
    b"ONQIUdTVsWcMOYHeo7JCnaQQuNQjJbU8vaLt7E4ratEeqBkfgbZTqKIB3DMHA9YQVZgmVdYuGlDU"
    b"d9DZnIr5oapVDbL62ohUGM5wHSlyrUpi7U+j2xXsm39gEajcpyTyU4MnElPyzI+HHY70hM/nvJyK"
    b"u8nvUa9ca1AxmDiPTJhtfLhfKhiZLZjthMjja4j6nHv/Ys6Lg1zrWlJI3ZN5jdmtPdKv7ZQWscre"
    b"6Nk4ob5UPNpkxXMIh1U04oR/3YVdzNJJXRK/fSwnHU6w7RAeqEhg/6iDxn3cV0QRe2lRL5vaP70p"
    b"5v2FM1LbZWTbdSmdJ+VMhXfdZGc6j9XPwAyELpzNnRXeizHe9V2rpV3VUYHe87g/RKUR7z1XxM2B"
    b"WzJ1fG3V1rNiYWbf9303TVsszs0cAH4TrJiZi9g9icF5UQjh3TLhtK3iayLdd7nbVriy4EgiS923"
    b"HzZrENceYXwcVbvf5UaIFLKK7tjL0CiZxbZqbF3EtPifj4xVNNqsCbhuMY4xdKqHJu24/dsxEFmh"
    b"RhzJA+LLQR6GAiniABOuSa7kmsXk51nhSJqfGWlklufAQ1yZW35YyJooMVghYi6UrniLZl6tBByS"
    b"am6inQPeW5mHD/8R5ymb2lEOmTllw5cZqDi1hpy1jCFO5GGpa2yh2l9854I+6HIasVOdvFVI2Eqt"
    b"fl9LPcJX3Wyro5Lu6deIjfo25NuyLb6RzO1CaseF4M77IqJ9O6AuldUG3o4BodzY1Z+YhdOztD48"
    b"360+yFLz6dA56wh568ya6/LIn1jKisEe6qr+HS8UEXg404mu7F0rjDIevO7I5Ebp6tVewNCU6XQj"
    b"dkve7YDz7U9m7JwqtnDp2zoMuj6Nc9f77pUoknB7XgQP71CaYkeujUtF79xu74SqsxzB6uLx78ID"
    b"psR4juho7zWL8AhJ5qhogJzO7CRBhN1sY8chAAUv8aO2ahX31Fv/hhL2C/Aa79VpRom3+eHcS+ev"
    b"AfJdxZbRbIfjWGyPobUTfaU+AZXlvZCFHvMyD1sr7HE3v/FAb+LKaNw4ruUYPDYcryO2fpqBZdp1"
    b"6CBnPi32IdwQv8F9viWt9REjN/ULZJcsSup2jVk+/12D2i4Y5dlIicFGksWpntjpsuMrk/SuJPZa"
    b"CqQ2WfFXCb8K1NTivhX8bvWRrlu4zigg/akgZq9JXDyATlBAPSdB0/TeHrL6/UKPv7kiRPhWyZV3"
    b"X7EqpJe23hNlvvlYy3ZJifFrDfObYvj//JRMb/ptebVnHcPky/rcszt0HcI6+Czb9pUCaZHwtbCj"
    b"dDtbrF5Fn1zL/4XMmE6qXFrlxP64tcdsjt7wnf6grWbCmD9aLb+Q1Ko+l/aXZLn7T0dHL4yAkp+W"
    b"MU3gFQKLAFFA4ECCBA0cRFhQ4UKGABw+hBhR4kOEFS1exJhR40aOHT1qDBBSZMiDI02SxMhQ5UqW"
    b"Awm8hBlT5kyaNW3GHJBT584BAnz+BBpU6FCiRY22RJp04ESmTZ3ejMkUKs6cVHle7enzo8eTIrd+"
    b"BRtW7FiyYXNexJqWp1GiXd2+hetWqcGEc1dCLOCUaVm+ff2WPGkxLsqSdg0XnEoTYuKZatWyhRxZ"
    b"MtHDlZfqxRyRMUzMmx1jBfrXgEnRpU2fRr3x8+fJAga/hh3A8v/suZkppsadGyNsA7Rn25a6GeZq"
    b"na2NH2crUIDvlsAnCq8J3CZxrAdDiw6gW/t27hyps44cW3xc5uUVTkQYsfv6v4EzmrfsPDP0mAJy"
    b"IseffzL8vPIfJgbgJvlq+o4nhK5jL0EFFzRrJwOok2w8CU3i77C6BDqooIswY7BDsCr8zT//GNOv"
    b"RBNbM0zEp15SUcXhCjzrQAQ9pLHGBWG8z8QJuwLRrt4W6sg2G4fskbkWnYNqpxOXZBKok+46Mkop"
    b"m7rKodVkFGBILbdcD8esTtzxySKBFAiA/tDbcCOHDFiTSy3HtGvKFT1TMrQm75wMrobk5LNPKx2z"
    b"6Cc3ByW0NC//v1wyTDHhPI/DNguF1CJGWWrxIDQros9AjfDkVMJG/QRVSrUw0irLSE9F1bvvOP1J"
    b"UbkmLTOzVFGt8Eel/LOIvsQ8YrXJAFwbr6BQh/VvgD+v2uilWZdl9sHVeg3KVQphxdBSiJpdttaK"
    b"auNQIwK8hW5TaJmUtitiz6VSrW+TjemgdbGFd0jixgW2XJHgjBdS+GSjK6EMFboIqW7L2mkqcenV"
    b"0d6R0GUYorQ4MjhfiRksEFqFQ2J04kHL42igfwEOeE+91HSIAAA8SksmjrKk9+JyGyZ2uLBgcvel"
    b"ATTG+cZDES3RZYyLzJnLaX30qICUGNp2oeB0fbfmxlKOcSOL/3/1eTyYQaWpLJqD5jrBnXnWz2X+"
    b"ui50pLm+6vdoSi/9lmk6ASUVYaqrHuxqEdPTzCat2yW7b+12Jvdi+Px2c+iWPvS4o8TxlsiiAN1+"
    b"u7qDW/aJbrfslq+iRxGayS+VCQc9NS8DF5y50Lc0nKW/VNLoUgMgh25UqaHNMVq6Mce1I73J4vt0"
    b"302DMVHL+TXsd9R/Vn2rAmRLujdJF2/9WoxgZwxujJ5lay377CvOp54GGD4k3KXMqPOP3jXfePX7"
    b"qjjs8O8tfn0u01bbQr42Bxf9rV9n+mvwglpVURQVkYWN724QSx+7aiI/BvJlXj17H/GI1kAbTeov"
    b"rsuI9PjXP///dfAqkDGXARu2lQQ6bTMURCFYIOS+950thUTKmJZKlikP1rB2rYKLCHHnEWVdZFcv"
    b"BKJfPgjBFiIliB6iloZoNEMO2hBwQ4mLDncIFr2tq2lHxKJY6kTEIgIpix1KIkGaEj0MgoWJkHMi"
    b"jsJzEimOTyz7+2Ic2acTLOUpgvDzohwTFMZYDYxxzmETmv5DPQKk8YEgfEsb3UhCOOrRkQ26mXUE"
    b"eEc9Ie2R6wmjIvNGyEIaEjR2fA0AAqDJc13SlN1xUFt8thuvdEyJp8wNH8+kSU728CAdTNiORCml"
    b"UZLyNrAEJmocZAChKKw0rwymX5Yjy8vQspa2vCUuj+My4CT/spdtTGY2SyMUSeJQUacBWYa0iThm"
    b"ilGRmHrmFZ11qAhRMkxSHGc8RfOlinhzR6mhi9F+JM+NIAWPPfJlrtIJzVtGc52fBKU7rSZCfja0"
    b"L4KqZ+Xuic9q7dOh9RsIbAAaUM4NNCNRQ4j2jKPQhS7SUhdF6VdmREyJioc9FU0pQ4K1UWx29JlX"
    b"GgsOXVMvkkZxin9MaVA/AlEZjQc1yBTqxwriKpo6pI8j9GEtqUOWnr4TM7M8oON+mdTU4E+PTnqN"
    b"aBK3kqDK1F5JvBo6B/qih4WlqiQRT0TWJqQgcXU9GvyiPeOylWmRk37avCMf0WXTtXZScmKJ4EYm"
    b"lJfDMc6u/7Py6gt5Ghuu4JEseQRsYGUZKoEOtK3YcVllB6OUDUX2sYPCaxAnxBGzQW91Tz3ZJUnK"
    b"zD5Nj3qfQY0xv/KW+P0xtqcFrnaqtjx9+rW4SlOPtUxLwclqFq21ta3bZJcaaVF1US7UXFmSG1zu"
    b"ira63e1IVQXLp0aaUFea0s1E+fKqCfplu+CFb3jVO5r4Cqan453S5zpLnwVJyC/u+Sd2ydK4+hYY"
    b"sasFLyXLidUoLZCwwvFQWIVLm/tt1cAX3q1/udvc4ZYTa7vb4E2ENpjtSLC3A34vhlX8EQl317n4"
    b"lRNjQty7QZFYuCZur1gocrLlrtjHrOxKX6r1W0cqFMZSCv/X+YYEF+7AL2lGvB9GevxjKgNmJMYt"
    b"k3KJrMcubja/SY5qCTvE5CYz73lk1a7m1pTiKrfZyq38yKfuZmH5WW7BDB5RYQkaYbd0B6YhQ6qO"
    b"HRdIHm/ZzYdGiGVttTg5RwmIdLvzkfS8ZxoFmTCx/POZ+0JnazkW0Z8GTDgFJqcXdjjSA5q0Om0E"
    b"5ytj2rWnMbSaywhqUMN01HxCoc/ubE4kFTZVpNHOq7lzLQLT2tgYbc6Uslvns+66mdJJ57JarR2n"
    b"Zlk0qc0gto+97fi0SMTqQ3A/M8lraBPyhUiddVjGuG12h6XbIpIxuLPzWgyBCMnPPGI4Ca3trTil"
    b"3f9G27v/8xyxi8IH1XqOI8iK/RV/A9zhrqSNpH/o0Ar1OtqOVAmbJeXbhs/s4W6ujFwPDuGG8sfi"
    b"tQQm65yqEdiSO8VefRSNP45hgbuI5BQ3+XzwnczkvWeuGhxZZ2euYt802G0b5Lm9O2NueVpS3FCS"
    b"3m00XrMHl3foQi36l5luyqbOiWk4xyyyhbXVvcxMvza9esFDFONJJ3ztIwczStEMaOT+suwKbJr5"
    b"CK5CkKZ9fVnXeqpVncKal5u/WHd6v+k8a0q/rupT+WxH6Oh34xkp8IK3OgVTBO+vn1bfm15zof+S"
    b"pOlqZPKUrzzgvY35bxM+TpyPO3A/Pxa794XST7PeYWWE//rQlUfirG89CrkF+8MHV8DsGbxMCjRU"
    b"ovK+b6ofOPCzBsTDED/eBU5KjWgyVbJoxfldi7jNpS9mzW/e+lCptVZ3XOzHZf6Nhu37QR9KzO/n"
    b"DPrkRXi+zW/04LM7tfxGJfQCC0ExlfqTmJBjGI/6ouq7PMUwQNyIJJSJP5UqwAeEl9drmJ2To7fj"
    b"LAs0vRi5mRBUjdPzQIwbPnRBuQ3kwA5kpME7Nu77KBIsQRVMiqvZOrfbP4ZpwcZrM/yBwesRwBnE"
    b"wWRLwBvMosIbLN0hvx9jiu9QFd1bD+8TwlP5uZjhJBpkQKjKHwfrwXRZPiCEwiiswLKYtykMtkbz"
    b"EwVcwP8VZMEw678Vy4ydqQjcWpAxdKtLM8MzFAiTsUINzCLnEBnoQiD0qzLb8CRkmZVpy8P14Ixz"
    b"8cMv4qjzeUMMc45DRMRFdKSosA3F2ETquaSa+opJjK8WscTIw8QsasSl40S9gB1g0iGzAzH4kpNS"
    b"NMVtksJTZBZN9LqZUMWjc0WG2sHpC65C6xNaLD3TaD5cPBVeJKRN8sVkekVJjMXTGhZjpENlpKDC"
    b"GqTYi6dolMYlTCpiscZrxEb5GT8uDKqfCkVhHMZqHEdyLEffOUdwdCiYGb0CE8d3hMd4BJ15PLtw"
    b"1EKAy0d9tB5+7Ed/dL+LCsiHCxWC3EeD7BqETMiUKqX/q2tIhwSKG4JIwpHIUfQT1AOVGlqSjfQb"
    b"hDQwXHM+PxHJEyHJkjxHSiSf+ls95YvAaBod/WhJl2Q9ODwSD6wUvjuk/MjJvpE+JsycElQRB3IQ"
    b"hEKOoSRKNZQ5KpuyRUy3eXKWg7oh42CQTHNK0ci/rtxIpmwNGhE2sBwLwTPLluwerawRCUpL3km1"
    b"t1RLsIGMN0k8uRzEFMRLsySqlbLLsNvL6IKcwCTMRATMwnTDZ0RMvLxF76kRjzGav1pMteLGyQxM"
    b"oiBLDSlDyyyfttGVWONMvgyKzCzL0BTM6zNNwkxGTGKd1MS7zQBN15TNYzrM2aTMvbPN3KTNu9RN"
    b"80LNdd4ETr8oTeDsvOA0zuM0DV1BThq5xeU0y8p0Tvbwy+jMyd+kzuvETiXEzdeMyuz0ztS0zu8U"
    b"T/HczvE0z+8Mz/NUz+t0wfV0z/eEz/iUz/mkz/q0z/vEz/zUz/3kz/70z/8E0AAV0AENRh4k0AO1"
    b"QHpE0MkMCAA7"
)

# flag-icons, MIT license, © Panayiotis Lipiridis
# The MIT License (MIT)
#
# Copyright (c) 2013 Panayiotis Lipiridis
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of
# this software and associated documentation files (the "Software"), to deal in
# the Software without restriction, including without limitation the rights to
# use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
# of the Software, and to permit persons to whom the Software is furnished to do
# so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
FLAGS = {
    "AD": b"R0lGODdhGAASAIYAAP7fIv7fFv7fD/7fDf7fC/7fCf7fBf7fA/7fAPnbP/jaQPPWUu7SRefMe+3QS/zdKvfZH/PWOvzdCOXKcOTJZOfLWebKSuLHY/K+iNS8gNK6gM+6gM+7NM64gMu1f8q0f8Wvf8+5fOKuKuKtKvGxCOaqJvKpCMSvfsOtfsKtfsGtf8StdMCrf8Cofr6of+anJt2fONyfOOCZTeiTW+KLILyhdbGYcLKWcLCVatqHTOiKD+iFD+eFD+eAD894WcpzSUBKfz9JfttHL9tFLdtELAAYqNAQOgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrgCLCBxYJAiCgwgPEjHCsKERggOBNHAhI8cIESwuDHHYEKJAgwkRLuT40CNIBAQIiCRZEqLBAgE0ZHggAcFIjh4LhlxJMmcQAR58/IgB4wOAmw59TgDxggaHEioqbOxpcqdClj6t2sRa1SrSjiYNRHDQYcMCBge+MswJhMIJDDN47EhhQQhXlwpamOhBQgeKBGpbEgwCIcSNGjhsrIAQOOvBAQN44uy6szHlkIEDAgA7",
    "AE": b"R0lGODdhGAASAIIAAP////+/vwBzL0BWJP8AAEAAAQAAAQAAACwAAAAAGAASAEAIYAAJCBwocICAgwgTKiRIMACAhxAjSmQ4sICBixgzaqRYUKHHhBwJWNRIEmNIgx8/hnQosSXElS5jhhxZkuTJlCo5osQJUifPhRxZxpwYdGhLmEYjzqxZcinTjRxpPr0YEAA7",
    "AF": b"R0lGODdhGAASAIUAAOq6f9KgbNufft2eeuCZf9qbds+aYQmZAAWZAAGZAACZAN6Tf9iUfeCMg9+Lhd2Fe9SHYM+BSduAb9aAY9SAYtOAVtGAVtGAVM+AVc6AVc+ASdt3cc13SM12SMx4P9lzbslyLdNhVNNhUNNgUMtZMMVeHsVRH8VPH8dILcdHLcdHIM48PMo9LscnIMMYEMMQEMI3EL8NAL8HAL8GAL8FAAoKAQUFAQEBAb8AAAAAAQAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAImABzCBwoEIfBgwYVKFyokODAGhwIeLBQwcOCDgcYLnQ4ECFCjRs55vB4EGRDkThijNjwQUQMHCYViBxJEqbJmTJQsGjhIkQKGTFnmjAAQcKECwFOBEVZcynHmjZBzoTq1OHBFS9K3uR4gwQDGA8ewGCgIsFWhzYiUCgBYAAIChoQnHU4I0OBBg4EYKBRlSDVuX6bAu4oGGRAADs=",
    "AG": b"R0lGODdhGAASAIUAAP////vw8fzRFu+0u+zEFdy3FM2qE8ypEq6QEJ6DD2OYmEaDsN1cao52DX5pDG9cCzp+ukFUlE9CCE5BCD81B9EgNMQZMMEXMI0wWDAoBSAbBA1svAByxs4RJsEQJI0MG0EGDRAOAw0CBAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIugBBjBhIsKDBgyNAdFi4EAOHhxAjPsTAsKJFhhUCBKhw8aIHEQM1hKAggICAkwIcjMgwUISHjgwHAJhJcwDMDh8MhhihwYEEBw8ojNhZ8INFgSEmHECJksCEnQpvXtggEeKGCzcvMqAJgMHNjwg1DBXK8qDLhQILJtAg4EABARQQEB0YlWHOgQ1MMi1pQOwIoxctQFBAuLBhwgssZI1QNWKErAy3cqXpFTLGAFw3Wr4oE4DNzR0ZVL4ZEAA7",
    "AI": b"R0lGODdhGAASAIUAAP/////y3+Xt8+fq8efq8PDp7+7p7vfb4P/gs//fr+Xo5//Yn+fVp//Mf/+/X+bL1ebL1MfHv63AvqrM3pnM/+yrtv+yQL27qbeylauytJqoqZ2ipZCevZeWlJCWnY+dvY+TnoiTqYCQtOOIl+OHltt6jd5zhd5zhNl6jJeMq5aLq9phdVFnmEpee0tadD5TdEBKTyE2XBErYwEhacgQLgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIoABNGGAxQwQNGiJmsEBRYYbDhxAdVihB0CBChQVOPIQBwMGCABEiihxJcsbBkyhPllxZ8sUEChIisihRgcBBCCcKEGTpkIUBEw8ODqiAYifPow4ZWFjQAATSoylWHPhgUYQKqRx4jti69SDXrTxJiBV7cKxYnh8OrEhRlYNaFRs3dLjgIcTThzESLEDgAMPdhxkEKBDg4u/DFhpkGF78NCAAOw==",
    "AL": b"R0lGODdhGAASAIQAAP8AAO8AAd8AAc8AAb8AAa8AAZ8AAY8AAYAAAX8AAW8AAWgAAV8AAVAAAU8AAUwAAT8AATAAASQAAQ8AAQgAAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgwABCBxIsKDBgwMNGJgwoUIFhgoRSpxIMQGCBhAUKIDQAMEBigYNRJBgAKTJkwILKHDIsoKCAicJCDjg4MEDBwcEEEA5MEAAnkAlCggwoIDPAgMCCDiZgEGFAg6hMvho0oDTlhUYlKx6gCYFCjgPbAVZgMAAAg7NEoAJdIGCoHDjCgwIADs=",
    "AM": b"R0lGODdhGAASAIEAAPKoAAAzoNkAEgAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQESKlzIsKFCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "AO": b"R0lGODdhGAASAIUAAP/sAOvbAf/LAP/DANTFAci6AcW4AbuuAf+kAP+iALiqAbSoAayfAaCVAf9+AP9zAKCUAZeMAZOKAY+FAYh+AYF5AX10AXRsAXBoAW9oAWdhAf9KANhcAf87AP8tAP8eAP8PANNKAcgeAWBaAVBKAcQPAUxHAUpFAUA8ATAtASAeARAPAf8AAMAAAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIggBZCBxIsKDBgS0SKmxRQoSIFiE4LJyY0IXFixgzarx4UOAHEB0LZlRRYEKEAwYWqNiIMaTLlwI9sECQAKZGFQEarHCh4ALLnxtHAIVJtKhRgRsEPJB5NCaADiwGOHipMUWGiyQoANW4c4UFAhIgrNyaEcMJBiZWoKiggazbt3AxBgQAOw==",
    "AQ": b"R0lGODdhGAASAIQAAP////L2++fv+drn9trm9c7f8s3e8sLW78HW77XO7KnG6Z2+5pC245C144au4ISu4IOt4Him3Wye2l+V11ON1EeF0UOCzj6Azjx/zjp9zgAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIggAzCBxIsKDBgxkkAFjIsOHCBAgjPljAQEJEgRgqEAzgEECABxcFMujo0GLIgQgCGIhwMgMGBwAaQCBAEkCBkAlqNgxwoaXACgsamvSZQSPRgjkZBmhA4aKFAhMEUqip4CKFAToX3rwYNKvNkAK8HghZgcGAAQc6DjBK1ADDsUd9BgQAOw==",
    "AR": b"R0lGODdhGAASAIQAAP////z88/z88vv78fjw1/fv1vfv1fbsy/Xsy/Xryfbqx+rUlOXLi+TLjOTLi+TGiePFieTEiuPDiOPAgeO/e3Ss3+WkFN6cE9mWE9iVFAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIWQArCBxIsKDBgQASKlSYYAKGDBAILJx4sKLFixgzatyYceLEAQUSBPBI0uOABREkNBhZkqPLlzBjYiwJIACDBxQcCKBJU8EDCxcmIOBJM8ABAztpylzK1GJAADs=",
    "AS": b"R0lGODdhGAASAIYAAP////vw8frw8fDw8O/v7/fi5Pbh4/LT1vLS1djMrtXNue7EyO7Dx+q1uuq0udLOxNLKx87DpMu/ocS2mLOzs+amrOalq+KXnrmqo7qsjLqlm8KXJ7ewq7auq6Kioq+elqGalqWafbSbWOKWnd6HkNp5gqaSZ66SStl4gtZqddVpdNFbZ46FgZSBV6KIRoiEgJuAQIp0RYB9e3NkW29jRnhcMoBiJIFhGNFaZsk9S8UuPXtSO7stQbceM7YeNGBQQ1A5KVouFUYuHk8qE0AoGEklEkUkED4kEjskET0gEjohETEfDzAeDpoNLpkNLoILN2sJP2oJQFMHSFIHSDwFUTsFUSQDWQwBYgAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI0QCxCBxIsKDBK1OcWInCA4UBABAjSoQoYwaSIz8gGtxokMoTHSUKcBxY5eOIhxI1fADA0QqUHiUORGxxw8YGERFHblzoQwWDnAQROsHhYCLEDkKKDDECgsJAjzkuBDAKIAOMGCdo1JigUafAK1KarKgwVaJXjiV1kDBwFotQHBYETGwZxQcKBEYx7AjCgaXAkjlGyKUKAEgSJkuIsPDgkkdIwhEjhBgAQcmLrgPBim1gNIGJBy4UJMDM0aOOCwUgSpCggADpsy57pFgAtO3BsAEBADs=",
    "AT": b"R0lGODdhGAASAIEAAP///8gQLgAAAAAAACwAAAAAGAASAEAINQADCBxIsKDBgQASKlzIsKHCgxAjSpxIsaJFig4zatzI8eHFjyBDipTYsaTJkygTjlzJMmJAADs=",
    "AU": b"R0lGODdhGAASAIUAAP////Dh6PDg59/f8P/Pz+HR4dfX7NDQ6c/P6enBzb+/4qCg0/+fn/+QkJ+f05CQzP+Pj/+AgP9/f4CAxX9/xf9vb/hpbfhpbP9gYP9fX/9PT/pLTaV1pY9vrJhooJdnoHBwvm9vvWBgtltLpFBQr0BAqEw8nTAwoSAgmRAQkv8AAAAAiwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIvAAxFDixYoIKFRNWlLAAYYXDhxAdMrhgouDBhCUCVFhx4gCKiCBXpHA4MqTJgyhTogQpwmSKBwoUPChpEuSIDQ0MHEyQIUAJkClO0HRYQkCFBAcHQLBQsaYCBENrAiUYscQDAAAW/AwpAkDLhxw0EAhhEGEHsQ+kOozAlu3BtmwjkgAAAqKEu3cP4r0r9SMFAhk8lJ0wAfAHjgOoPiSxVW3IEiRMnlDsGKQDrA5qpkAR9eGJBQs+1vxauXRAADs=",
    "AW": b"R0lGODdhGAASAIQAAP//AGSZvmOZvkSh0EGgz0Cfzj+fzjuczTibzTWZzDSZzDOZzF6Wu16VvGeNsXGHp26Fpm6DpYhthohthJFme5FlfKVba6hKV6dJV78pL8glKL8nLckkJ8wDAwAAAAAAACwAAAAAGAASAEAIWQAXCBxIsKDBgwcEHFzIsCFDAw4oZOhwQQKDBA4HAtjIsaPHjxwJErCAIONCBRA4DDDJkiXIlzAJHgjQ8mAEDStrLijwoMKGDhgmNMCoc2RJnUiTKl3KNGlAADs=",
    "AX": b"R0lGODdhGAASAIMAAP/OAPOeDe/GC9+/Fd++FcCvKb+vKoCRUgBTpdIQNAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIbgARCBxYIECCBAAODFzI8KDDhxAjPmSIoODBhBQzMrSIUKHGjxwxftQY0uNIAyhTCjCIkEDKlzAByJwJgCXNmzcplhxJ0qZJngt3At3oEyjOmheP4pTItGmBp1BXXhwAtapVnUWHBs2qVaDQkQEBADs=",
    "AZ": b"R0lGODdhGAASAIQAAPvX2vvW2frKzvepsD+cNQC55PSHkPSGj/N6hPN5g/Jwe/JvevJsd/Ffa/BXY/BWY+9EUu43Ru0pOQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIYgALCBxIsKDBgRISKkzYIIBCAwEYLFxIoKLFixgzWjzIsaPGjyA7iiw4cWGEAwMWlFy5UkCChA8gsJQAsibGkThz6tx5cGYABAkdyJy5suFDABKJloxgYIACpTajSp1KVWNAADs=",
    "BA": b"R0lGODdhGAASAIQAAP///9/f8v/MALCw36Cg2Z+f2JCQ0oCAzKCAOXBwxmBgv1BQuUBAsj8/sjAwrCAgphAQnwAAmQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIkgAhDEgAAQICAQgTKlyIMILDhxAXBCBgkGFCiBgzOmSgwIGDCAczEgAAAaRFhhozQnjQoICDgwohDhjgEObJhSkNADhg8qaAlBAdFCjwwGZMoBgZfFTQ86dDoUSN+mz48AFLl1JvZlQagWlWlBo5OmDQ1CJSgQQrmkXqcGZNsGwdjnxQNi5GnQZ62s0o0YDBCAEBADs=",
    "BB": b"R0lGODdhGAASAIMAAP/HJu+6JN+uIs+hH6+JG598GI9wFoBkFH9jFF9KD1A/DU8+DT8xCwAmfy8lCB8ZBiwAAAAAGAASAEAIbgAbCBwoEIDBgwYJKlzYAAABAwgQGCAAgKHFhggPXmSYUeNGhQcLFPD4cWDHhCUHCjgAQIECAAcEpDQJ4IFNByhnnqw4E2PHnj4zAj04QADJlAAYCIgogAFPnQESRFyQE6nBiEdL7hx6kutPhgEBADs=",
    "BD": b"R0lGODdhGAASAIMAAPQqQeUuQuQuQtYyQ9UyQ5lCRphCRnpKSFxSSU1WSi5eTB9iTQBqTgAAAAAAAAAAACwAAAAAGAASAEAIXwAZCBxIsKDBgwcAKFzIEMCBgxAjShyIoKFCBBMHJrC4MEHGjxkFcFRIIOPGkQo9flxQIACAAAUWgJyZUYEBkQIMyAR5kqNKiT1H/oSYEKXDjC5HDgBZ0SJGmlCjFgwIADs=",
    "BE": b"R0lGODdhGAASAIEAAP/ZDPMYMAAAAQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "BF": b"R0lGODdhGAASAIQAAP/zAPPuAP3kAOXoAM3eAMDZAPvVAPjFALTUAKfPAIHAAHS6AFuwAE+rAEKmADWhAPCIAOxrAOY9AOY8AOIfAN4AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIegArCBxIsKDBgwIlCADAsCFDAxIMPphIsaLFixQRDowQQaNAjA8YAAigQEEAAAxAelzJsgIFhhQ8gnyAwCGCmSAXXNSJsaVPhBRi/jR44MDQChOSToDAEILSCRIvOijgkGEBBzgvDnA4IOvFBAQaTGxAIIHXs2jTTgwIADs=",
    "BG": b"R0lGODdhGAASAIEAAP///wCWbtYmEgAAACwAAAAAGAASAEAIQwABCBxIsKDBgQESKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "BH": b"R0lGODdhGAASAIQAAP////vw8fXS1vLDyOymruylremXoOmWoOBreOBqd9pNXdpMXNc+T9c9TtQvQdQuQdEgNNEfM84RJgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIaAABCARQ4IGEgwgTKkQ4UGCAAwYXSjzYUOAABhMnNgxQMKPGigEUeFxYcQCCkSQHCjiJUuHAAAggtHTpcMFMmg0HNLgp4aVNnhRBirz5MkEEoD03GnDAs6GABEg3EmDaNCfUqgKnIg0IADs=",
    "BI": b"R0lGODdhGAASAIUAAP////7+/v3+/fz+/Pv++/r9+/n9+fn8+fzz9Pzw8fzv8fnh5Png4/H68/D68u768O7r5dTx2tPx2cbtzcXsze3q5Ofo397azt3azt/MxN3Mw9zMwtjMwNfMwPPCyPPBx6njtKjjtH3Wj33Vjm/Rgm7RglLIaUTDXSe6RBi2N9SzqNOzqcmZjsmYjuqUnuqTneeEkMCBdL6Cd+FmdeFldN5WZ7dPSrhOSdg4S7siKLwfKtIZL88JIQAAAAAAAAAAACwAAAAAGAASAEAI5ABh7OBBsKDBgwd3wEjBsOEJABAjSjzRsCGABTUQajw4YwGAFCIaRFRAQ6ECiAoE0jgJsYGIhihCSEQgESLNiCFQMIz4AcdGhDg+RKx4YoJEAzdsHJA4gWLFpyUCWMghA2IMHRkClHiaQoJEFwML4vBZcIcLiV4ZZPy5kQYDABEkvghLcKzBHS8kRmCIAsRMAANUrBgA4CZEEDq5piARIOIFDBEDkFD89CEEFhsGCNDQogIAp5RNUIBIgMMDiA46FIBIwcTTEQ4iJpihMAHEBAJn2EY9IkVED2TZ1vUQUaDwnwoDAgA7",
    "BJ": b"R0lGODdhGAASAIIAAP/WALvAADGUAKZIC94hEAAAAAAAAAAAACwAAAAAGAASAEAIWgAFCBw4MACAgwgTJiTI0KDChwcZEhxAoKLFixclFoQIUaNAihhDVvQowCHHhR5NnozoEaRIjCRdvrRIUuXKmitRarR5EmdOlhplziQQc2jGlkZpIk1KdGnSgAA7",
    "BL": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "BM": b"R0lGODdhGAASAIYAAPr6+vn5+fj5+fb29vT09O/w8O3t7ejw8O3i6ezh6N/f7NfX5/TS193S3+DIyODE0eDD0eqlsNuoqM3Iwqa6qqW8u5ixmp+ro6KpnaSnnpeqm4ypk+eXpOaWo+OIl+OHltWjo5mTUpCQvHCUpX2UgG+OYlKTSVGQRzqLM96Fj92EjtyEjuB4idlyhdN8htN6hZx/a5p4oYqBdYKBf4hxoYCAs39/sn98dHZ/cnt3S1J7My99J9xqfdxpfMlmZq1nWZhwWo1rmo1qmdlab9RWbMMqOK1UVJtRQHpZQm9vqGNraHFrXG9lWGNYQmpYLFhMj0BAjEk9hjAwg88UK84UK80UK8wUK8sUK8sUKsoUK8oUKskUKsgUK8gUKscUKsYUKsgQLq4AAAAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI0gB5NJAipgYYMDXEQGnRYYrDhxAdRmgRpeDBhFAQsHCo4kIOJSNIGMASsaTJkwdTqkzpMMuWLV+8bOlC5aRNICZ2oChR5KGYJ0Q4LDgIoQcCKGJs+oSSgMWDgwo6UEw6JYUAB2GMFABAUilEKi4wWKhAQcMELV7TPowxhEESgwhptBWR1oNduwfv2k37oW/fg377OlwBgIAPCQEGdLXBoEcQuDVqNBbCMcOMJTdkHOiqdsqLIyGaMIEBgrPaHzqQbMDh5ISVzhCvcMlSBbbt2xADAgA7",
    "BN": b"R0lGODdhGAASAIYAAP////798P774v350/z1tvzw8e/v7/zzqPvxmfrtfPrrbvnpX/jlQ/jjNPfiJvfgF/bV2N/f3/bS1t7d0/TTGOfSFvPGy/PEyfPDyM/Pz/C4vvC1vO+5GtjEFe2qseiSHe2sG7CwsKmaEaCgoJuRPOeIkuaIhq2JFZt6fZqMD4+LcOR5hOFqd+BrINBuHd9kcd5bad1fI9hdINtMXNJOIthDI9c5StY3JNM+I9UvQZlkRXBwcVxUCoxBSsI3ILM1Hq41Hp0vG4k4G1BQUU5KLE1GCDAwMTAuIdMrJMstI74qIckjNnkkFZwNHYgNGnAXFWUWE3YLF3UKFmoKFWMKE2gJFFccI1kVEFoIEk4HD0odIycECB4cBA8OBA8OAxoDBw0CBAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI1QAfCBxIsKDBgWESKnSyxcqODBY0AACAQcKLiRMJKDjI8aAIHhhDThyQoAGHjig/0HBxowaQH1gUJjyiYsLEAAcUOEDJMeGQERFCXmCRwwaMDQIOLOBYIQWPLmGaXIESJkuWMEJ0LDEgEgBPECAEdkhRRGZCpTx5dtXYIO3AEVy7TlxhAgGDjmaNoAjqgcWMGTAkAoCAU6dAEkRkbmlSBUwYLT1CFCgxQ0JXgyeCcPHxZAoVJkrARPnyM+jEgxRaIEESQwaOJFIcmw3jtmBTHl4S1kYZEAA7",
    "BO": b"R0lGODdhGAASAIQAAP/gAPPPBu3HCdLNCvDECNbDSeqmH+qiH9GTFeqOEOqKD+iEEud/EsitXL6YJI6aXYOcaNCTFb6RI4+DP3abTGiVVV+fdEKKS0GGQwB5NIx3SdUrHgAAAAAAAAAAAAAAACwAAAAAGAASAEAIYwA3CBxIsKDBgQASKlR4QMIDCA4MLJyYoaLFixgzWjzIsaPGjyA7iiw4seSAASVTpkwQwUIFBApUAgBJE+PImzhz6jwoE0ADDRMK9JS5gAKGCxQYDFUZQACBAD1rSp1KtarGgAA7",
    "BQ": b"R0lGODdhGAASAIEAAP///yFGi64cKAAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQASKlzIsKHCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "BR": b"R0lGODdhGAASAIUAAPjlCevgDergDevbE97RHdHHJrbL0prBsY3BJ5vGI5rGJMPTGMLTGNDYFM/XFZy+uJq8uMC9U5O8rcS+MLe0OqOrqJ6gTZ+hTKuqQ4u4qIeuq4uttXK4L2W0MoC9K3+9K1iwNkqrOj2nPjCiQSKeRYCRwWyOrISNYIWNX5GXVn2MpGSErWt5c1NrtFNrsVFmh15wfV9wfEZgrkZgrEVdkDlVqCtJowAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIyQBJCBxIsKDBgSMQAFi4MEUNGxBbPMggwwbDhQpGHCQ4QsTGjyQ+CBhwIUYMFAQEfAApMMQCAAVeQLQxowYGAA1CsCQoUgCHnQIVLlRRcSbECQsRGATRgCGFEg9tRLVRgWEDECBFvGS4wCPQgiM0fiUogsFFBl5ZhjBbgIZRGzcZ6DQYwgHDCBskHDCgYQVEFgwdzB2R4CKAFBAfurAhA4IJwwnEBmX4YsYMmjVqzEAKQClIDwEGWIAB4wSBAJ7HdggQwMPY1wMDAgA7",
    "BS": b"R0lGODdhGAASAIQAAP/pAO/aAQjO1t/LAb+uAYB1AX90AQjByAe0uwenrgaaoAaNkwV0eARnbF9XAVBJAQRaXgNAQwI0NwIzNgImKSAeAR8dARAPAQEaHA8OAQENDgAAAQAAAAAAAAAAAAAAACwAAAAAGAASAEAIdwAlIBBAsKDBgwgFbFjIsCHDCgQASJw4cYMGBgkzInS4sMEBjRs5bpgwEGRBhhgWmMwokuGDARRjVmy50EJEmRQdQvi40mBHnj0POhQY9KRIDAqC0lx4oQDOnEsXOgjwFADNDAaqQm2oQWVRhhQSFDUYAejYggEBADs=",
    "BT": b"R0lGODdhGAASAIcAAPHm4+XfzOLi4uLg2eHh4eDg4N7e3tzc3Nra2tnZ2eHUzNjY2NbW1vPmruXWn9zVvtvTteTUkdXSy9fRvN3RpO/Yf+jTievRdfPRSvrVPPvTLvrSLt7LxeHDu9fDudvCusrKysnJydPNtd7Nlt3MjtvKiNvIkd/BjeXQf+nNbe7QY+/PV+rKVvPOPPrKLe7MSvDJLu/HLv/VIP7UIP3TIPzSIPrQIPnPIPfNIPPJIPLIIP/MH+PAtN/Att68o9e1qd2yo9izp9uwnuSum+Otm+KroNatn8irmfTAf+O5iN2ti/PAH/+7HtW+fdu9YNe4f8+7f+enlPCmeOKql9+ik/qjKv+iG+uhiOaZf+CYf+qSf+CVf9Wqm8yjlNKbiNiZituXgNaRf9iMf9WMfMOTguuKeu2EcfSDZOp/a+16Tut6Tup6Tv+BGPx/GPR4TvVvP+9vP+h/ZN6EYel/Qeh4S+F6TtR/f9V/ddV/dMWGf/dkMPZkMPVkMP9oFfJsMfJkMPBkL+xkMOhkMP1ZIf9XE/hZIfNZIf9OEv5OEv1OEvxOEvtOEvpOEvlOEvhOEvVOEvROEvBOEudOEgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wBlCBxIsKBBGTvYHKSRggICCEm+GOAgBsyaMoUOaZTBpI/Gj4j0LPpIsuShgwQ1XHAQIAEIAQqiuBm0USANDC+gHMnTZYsWRYgSRcIC4AojkigL3tDRgsYMGRuqEKp58GkNCwMWKBGUZQyRN4ioElQx4ckcSIDuhKjTCM5RpDJuNEDiR8+hQD+A8CmZyGTSvwI7ngScYcUIEigqLJHyp+/gpDWcHCjwgACVInL2iiVIAwYLFjFOEPjAxY6RIGjCPiaYo4QIEz46CGAwxNAjRLg/Eqwxw0aTEEJ4mFGkJoyXKT3SqK45A0cECR7o4CEjyRHIQmfswnXRZvkeAXFGmgksaWXq+PMmAwIAOw==",
    "BV": b"R0lGODdhGAASAIMAAP////rk5PXJyeuTk4Ccyz9psSBRpBBEnQA4l9coKAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIegATCBwooACCAgIGKlyYgIDDhwQMIDAAsWJFhgAMFgDAsCPDggcTehyZIONBjiQ9gkSYUqVGkSkLyJxZ4ACCAzRz5sSoEWXLhSth/iT4cijQoi0HKF0aQGOApVCjDkBAtarVq1irAtjK1eTGrmC78jxpVKFXn2XP/gwIADs=",
    "BW": b"R0lGODdhGAASAIEAAP///wDL/wAAAQAAACwAAAAAGAASAEAIPAADCBxIsKDBgQISKlzIsKHCgxAjSpxIsaJFigAyatzIsaNGhyBDXhxJsqTJiSFTqlzZ0KPLlydjyowYEAA7",
    "BY": b"R0lGODdhGAASAIUAAPnj5Pni4/PGyPC3uu2prOylqOqanuePk+eLkOaKjuWEieSBheR9ggB8MON5fuJ3feJ0eeBudN9qcN5jad1cYjRmLzRlLtpOVNlKUddDStdAR9U4P9Q0PNEmLtAiKtAeJ84XIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhwAdJEBg4AOIgwgTKkwogYAACh4WSlyI4QGFBxUaaNzIsSNHBREMMDA4sSSIDR0ycLDgsaXHAxEGICBpUuIEAhEiRKwpsQCEBwFo8kyoIcKFBSxdKm1Q8eLOoUSNLhAK9WRKDlSh+nwAIOvQhg+fVgVxM6fYqiBFJl3aEqbMtWw7CiQIN+7GgAA7",
    "BZ": b"R0lGODdhGAASAIcAAP////7+/f39++/37/P08+727fLy8u7y7u327eb25vHx8erx5+ju5OLo4uDn79/m7tno1dPm0NDoy+Xl5eTk5OPj493l7eHl4drg19Lg4M3ly8zjw9Pd08/axs3YxM3Yw9LUx87VxdrKxNXKytDOzsy/tcvjysrhx8vfyMnfxsHdwL7eu7XhsMPcwr/avr7avcHXzr3XusvUv8DUub3SzbvOs7rNt7XPwcTIoLTMrMbAsMW/srHTsLLRsbHQr7LOq67Jpq3IpLDGp6vIq67EpajHoKbEnZzHlaPBmqO/nJLKi4TLf3/Lf3rGd7+7stC6faq9oaC30sWxq7+0o9CuYMGifr60oqKrcruie5+30pi7kIytuJG6iY66hoyrwI2jhI2pbou5hYe1f4G1en+4e4u0hIOqq32zd3+veX+vaHuxdWmuTouWr4WcfX2RfHyebXiWTnKkTHaeUVSkQHSRT6iCdKp/f65/U7l/Q6h/PIKOlX+Qen+Lkn9/f5Z6d35+foB9O31+dnx8Xn9yTGxnVX9dTWCHtEWKXUKKHEGNG0eGXyBXlgA/h38+NHccDs4RJjQ0bzM0bwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/AAfCRxIsKDBgYwSJoRQBAAFKyWkVMEyZQKAHygUJozEsaPHjyA7akxo6AWSJUzWzGnCQoYJQyNjLlLBJUGfPoHc3JTQpcCimEAXbbmRggGMLD+BjjRjZIedO0rS0HlTyM+XD1GUJnygBcGBBjS8sMFxgcAAIQ+0KjQUIAeIGkCg5GgBMyaku3jz6t2LF6ihHh7UHNmAJkSPumoXuQjCYdAeMnAAERqShEdSpRaIiMCTp46TK4IcNdJRxoLaGGEAKKgwgsQTKhQMAJhxQm2UDivAxEl0SBEiOW0inMmq1pAGMTb4/OmjB8MYAYjVMloUJcMCHw6iXB55sLv3gAA7",
    "CA": b"R0lGODdhGAASAIQAAP////zx8Pnk4vfX1PTKxvG8uOqVjuR7c+R6cuJtZN9gV99gVt1TSdxSSNpGO9k7MNc4LNUrHgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIiwAjCBT4AIDBgwgNPhjIcGDBAw0HEgCwMKLDhBgpWryIEMFEhBU3FkRoAGNIiyMzHjwZcWQAAQ0EGhiwciNBgwMgMEQQQKHNCClVarQZVCXLhkV7JjzKMKiCCA4QgPxZEIEDBk8jQHRQYKhIAAV0NmzQkylHAAYSLDCw4KNXlAlLLqUqtCbRuj4ZBgQAOw==",
    "CC": b"R0lGODdhGAASAIUAAP/gAP7fAO/aANDOAM/OAOS6AMDIAOC1AL/IALDCAK/CAKS+AI+2AICwAH+wAHOrAHCqAG+qAGCkAF+jAFCeAE+eAECYAFOTADCSACyQACCMAB6LABqKABqJABCGAA2FAAGAAACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIegBDCBxIsKDBgg0CHEgwEAKBgQ8kEPRwsKLFgg4AEFhwMYQFCx07fgxJEiECBhcmGBjoIUIEigVhXvQwIEKIDh9K6tzJs6dACwIqYFAA4eLIghYACCggoGgIDwSKcsiggaUBDAVBFHQ4cANLCiU9SJAg0ydSkGbTdgwIADs=",
    "CD": b"R0lGODdhGAASAIQAAPfWGOjRJsnGQ8jFROS5Jsi5QrrAUaq7YOO4J+ykG+qYG5q1b4uwfXyri3uqjGylml2gqE6atj6VxS+P0xCE8AB//+JzHdpOH9hCH9MpINMoINAcIc4QIQAAAAAAAAAAACwAAAAAGAASAEAIoAArCBxIsKDBBwgwGKxAYYGCDBwicrhAAIJBDhssGJiwsGNBCgcAiGywUEIBCxIxaqyAEENKDQkYUPBokMIAmgIbPpQoMIIACQFmDmz5MqZQgiZRSsy40SNEiRQt4uwoYarApBErQHCwAIADB1UXEpWoYaBIAzUdPo0YdWBYChwrYF2qMW7HsRFhyvSoc+3EijhPpmRqFydZo1YJtk1sMCAAOw==",
    "CF": b"R0lGODdhGAASAIQAAP//////AP+/v/+/AODgH6qq/1W8AACaAMR1sIqDAICAf39/gEBzADAwzxAQ7/8AAEAAvwAA/wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIogAjRHDgQKBBCA8SPoBgsKFAABAjRhSg8IEAiRgDaNy4cUDFARxDFhhJkiSCighKqjzAsmVLBhUZuJw5kACBggcrMnRoEKNEigov+oQ40yVMhTKLsgzJ0aNCkEw1RmiwYEGDhggV7uQp0IECBTgFZk24ledQiEATCj17Nq1FtkpZHk2YNG7cuQ/qFjXAt2/fBBUT+B0cVaPThFALFz78IDHTgAA7",
    "CG": b"R0lGODdhGAASAIIAAP//AO/7AP/vAC/TAADKAP8wAP8AAAAAACwAAAAAGAASAEAIcgAJCBxIsOCAAAASKgRQUODBhQoFFDBAsSJCiAAkVtzIkWJDgxchajQw8CHGkR09fgSJMWOBlQRMipxYkeVJmh1jhlyIMqVKmCV3RgTqUGhCjUBl8sS5UmlEnD+DtuxZU+pNnyR1ToWa0ulRrj63Yu0YEAA7",
    "CH": b"R0lGODdhGAASAIMAAP/////v7//AwP+/v/+QkP+AgP9/f/9gYP8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXQARCBxIsKDBgwILAFjIsKEAhBAjShQoYOHDiQcrAriIsaNHjRwxHhBAMsDCACQFEPCIgADJlSxjRjxgwMABmRQtsjwwoKdJAAF6DoAZUWHDoyEngsSJYCnTpywDAgA7",
    "CI": b"R0lGODdhGAASAIEAAP////+aAADNAAAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "CK": b"R0lGODdhGAASAIUAAO3i6ezh6N/f7NfX5/TS193S3+DE0eDD0b+/2OqlsLCwz6+vz6CgxueXpOaWo+OIl+OHlpCQvOB4idlyhdxqfdxpfJp4oYhxoY1rmo1qmYCAs39/snBwqW9vqGBgn9lab9RWbF9fn1hMj1BQlsgQLkk9hkBAjDAwgyAgeRAQcAAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIswApFDihQgMJEhpUmJjgQIXDhxAdJphQouDBhCYASHCogUOKhycQRBxJMoUJFCggHlzJciXJlzBVeCAYMYWHjyJANBhw8EAFACZiQjQRQIKBgwIcUCSZUuhIEx5GnmDgFOQIiCFGpLTwgUAHgwgvdI3g9IFZswfPmnUKoW3bg27bOt1AoAIGsBo01M0AksEIBhw4VAV54iPEEzSdzhyZ4mpVFAsMP+yQuKoCDyNGhEg42GlAADs=",
    "CL": b"R0lGODdhGAASAIMAAP///+Dn9L/N6JCp2ICc0kBrvDBetyBSsQA5ptUrHgAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIWQARCBw4EIDBgwgTElyYsCHCBBAjSpxIMaJAAwEABDAg0KHHiiBDEjxA0KPDgQUQpOxoMmHIlzBjUlxYsiVCggJq2jQ4kECAAQV38qTJUqjMo0iTKl3KFGRAADs=",
    "CM": b"R0lGODdhGAASAIMAAPzRFvrLF/nKGPnIGPnHGOh/HQB6Xtk/I9g/I9MpJM4RJgAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIaAANCBwoUIHBgwYBKFyokCBBgwUCCCiQkOFChwMRIrR4EaMBjQc5NvQIsiJHjx9LigSAsqSClS0VJEBwIIFJizFBwiSpUmROjTsxugzq8CDNkD55KhhAAOlJpUCTCu35dKpOqUWpWgwIADs=",
    "CN": b"R0lGODdhGAASAIMAAP//APvVB/rHCvm4DPecEfRyF/NjGvJVHPJUHPFHHvA5Ie8rI+4cJQAAAAAAAAAAACwAAAAAGAASAEAITgAZCBxIsKDBgwQTFEDIsKFDgQkCAAiQYOCChxgzClwoUIECjQIPMBA5kABJkChTajRgACQCBABelmyZcYCAAQQvqmSQ4OPOn0CDCg0aEAA7",
    "CO": b"R0lGODdhGAASAIEAAP/oAAAUjtoAEG0KTywAAAAAGAASAEAIRgABCBxIsKDBgwgTDhTAsKHDhxAbKpw4MIDFixgzarxIsaPHhBtDioxIsuTHkyhTqpwosqXLlxoHyJxJs6bNmSVz6twJMSAAOw==",
    "CP": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "CR": b"R0lGODdhGAASAIIAAP///+I/Pz8/xtkAAAAAtAAAAAAAAAAAACwAAAAAGAASAEAITgAJCBxIsKDBgQMSKlzIsKHCgxAjAphIsaLFixgzaqQooKPHjyBDenRIsqTJkwo3qqQYsWXBlTBjakRJs2bJADhz6tzJM6dMjS6DCg0aEAA7",
    "CU": b"R0lGODdhGAASAIUAAP////vw8Pjh4fLExO62tu61teunp+iZmYCVx3+Ux+WKipN1mpJ0mt5tbdtfX0Bgqz9fq9teXthQUNRBQdEzM9EyMr0tNrwtN1pSj1pRjwAqj84kJM4jI8sVFagoO6goOr8XHb4XHZkbM5gbNH8dQ3MfSnIfS2UgUkwjYk0iYRoogA0phwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIoQBHqNBAsKDBgwg1dOiwgYCAAAMmLJzYwcSKhAo7lLiIsSNBihMbCABAsqTJkyAnclAQ4KRLkhNDoPDYEaQEihQKvES5cAIBBQdAfsgAoajRoyAtLEDAtKnTp0wXnuBIMyHICwwSaN3KtavWlAs3KNjpkqKDoCA9YHjAtq3biRtIOgBLgurBiRI7UJhYwQDZkmAjjPxrciKIFFUTihiYGGNAADs=",
    "CV": b"R0lGODdhGAASAIQAAP/////77//44P/10P/gZf/UJ/bOyvfOsfnOgbKldqOcjYyQroSMud45KaOKMJN/N2VdS2RcS1ZRUlVRUkZGWDc7XycvZhgkbAgYcwAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIfQAxCBxIsKDBgwMvWLAwsAJDhBAxXIAQsaLFgQAyahRAIIDGjAIKCPio8aLJghcwWHhwISVEAzBjHkAQsybNmjERRqAwkMKEk0CDChXoUqgDCBd4HoVIEsCAjiQ5jmzaoKrVq1izWmXAteuCBF3DKggbFiEECRVYSpAw1GRAADs=",
    "CW": b"R0lGODdhGAASAIMAAO/x9/noFMDK36+817q4L6Cwz5+vz5Cjx4CVv32KSjBTlyBGjxA5hwArfwAAAAAAACwAAAAAGAASAEAITwAbCBxIsKDBgwgTKly4cMEChgUDSJxIsaLFiQ0YGDjAAOJCAAI8ihxJsuTCAghMFlQwYMBDlQpeqjRJoKbNmzhz2kzAs6fPn0B7zhxaMCAAOw==",
    "CX": b"R0lGODdhGAASAIUAAP/GOeO+OuK+OtW7O8i3PMa3PLizPKqvPZurPY6oPoCkP4CkPpCe23+Q1oufSIN+aXKgP2OdP2KcP1WZQFSZQEeVQTmRQSuOQhyKQhuESRd3VoB0c1BnxkBZwTBLvCA9txJjagtJhQY1mRAvshAspgIopgAhrQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIpABDZMBAsKDBgwgxmFjIsMMHEyQMJKiA4ILBCAciEGTIsaNHhiI0KOQYMuHBBRAKflxpQiDChSVAmJypcuEHDgxdXrBoMMEAARM2emjIcQOAAg9EmmTJMqZBEyVp0uToUiqGCk87OjVpgcKFADwZjuhA0gEAAAoOVgBAQKOJBhw5PCRRwIAEABe6TphgIStLEiRMbH1pkwHThVFrHv5YdTHTmAEBADs=",
    "CY": b"R0lGODdhGAASAIQAAP////z27/P08fnt3+fp4/blz/Tcv93f19ve1vHUsPHUr9HVy9DTyO/MoOzDj+m7gMTIuri9rem6f+axb+SpX+GhUOGgT6yyn96YQNyQMNyPL9Z/ENZ+D5WdhNR2AAAAACwAAAAAGAASAEAIeQABCBxIsKDBgwA8KFyokIICAwEQSpxIEaEBCxIoCmAAQQDBjQwIVBxZcUCCAgwVDiBpQMIECytJHiRwYAECmThzDgxgwEHEihkqPHiAwYOGAhQHNNiQcmGFkQ5ScpDwcySBCAKrCmTAwCqDDhAQCIgQ4cJNnWh1BgQAOw==",
    "CZ": b"R0lGODdhGAASAIMAAP////Dz9rTE1lx/piBRhhFFftcUGsoXIZkkOk82Xx1CeAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIaQAHBABAsKDBgwgBFFjIsOFCgQkLFlCAwIDFixgzanRYAGLEhBwnVtRI0gBDjx8jhnw4MCXBlQsplsTYUObMkgUICHCZsqFOnghD/gSqEObQnjAXJjhwE+bSmxc5PoVKUylTqhqnYiUZEAA7",
    "DE": b"R0lGODdhGAASAIEAAP/MAP8AAAAAAQAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQESKlzIsKFCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "DG": b"R0lGODdhGAASAIcAAP////7+/v39/e3z7e/v9e3i6ezi6N/j7N/f697e6vTS1+jTxN3d6dfc593V4OfSw8/P4eDG0c3fzb/Vv87O4L7Ow8HI0bfExrbDxb7ApL+/2Jy/nMy1iLi1d423keqlsOeXpK+vzuaWo7ynceGhOeiMEOOIl6yxw5ijsJ+fxJ6ewpCevZCQu5CQuo+PuqGeaOOHluB4idlzhdlyhcxxX8ZwPJqDon+vf36rfnqneoGXnGOYZG+We3WSf2eUbICQtImAo4CAsXCCqlmNYVyPVlmCbFOAZVGAVUWDRjyEOj2BPo14m39/sX1/oXBwp25/kFZ/XFJzdEJ6WEB/TTx5UDh/OTF/Ni58ODp3UDV2R9xqfdxpfNlab9tkVtRWbMlaH+FmAG9vp3VofXhlZm9bbmVlm2Bgnl9fnWdQc2ZQc2VOcllvf0lrc0BtYFlikVtbm0FZj0pViVFRlFBQlE9Pk0dHjkZGjEZGirEnIsgQLlpFbUVFjUNDi0NDiVNCc0JCiUg4bEBAij8/ijhtVjVhXjddZTlKdzFLhThEeiw/bzo6gjAwgC8vgC0tfyUleiQkeiAgdwEhaR8fdhgYcxYWcRAQbQ8PbAEBZAAAYwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wC1ODgU6UeePD8iwZEhggAAF5VYACCwCJIGABA+zIhT8GBCOAVinBFk4QYGMVUqTOhx5wwmRpgWBbJkqZIZSJIwQTLzEhOaNDRtQjpItCjRSosMWSE0SMoUNoUUVUoRKAQAAE7mIJg4J8hVqiTAlPjyxiGBSG68gGhwMMKWAnAiMREEAQADI08GSDghKIxCAzEiHDwgQgZHAgJ4tBmShEiUMgkAILAkKOYiSTADVWJkCdJMQY3IjKkjqVIgSHU1MGLkkImkMJLpWKobQo+a1pIE2eCiQIhBhEB4r4hpic4kR48EMbq0qJKJ588PQn/uEAWiFjg8UClCIQAEGODBH5MMDz7MngsbfCBRsiOHDj5hfijYsuT3D/n0K9mhtObKEShZYJHIH1MFksJVWdUFQSBOOKRCHyE8kEETciAQAAEK0iGIQy4wAhsBZzBSFw141NAFAK7R0dMii1hS2hyQcObZSyN08AIHpZ1G1UVYmbEVAV19FYgGCyzghBlmXaQBZq1ZckZslhwYAiB+EEBAGJYwEhAAOw==",
    "DJ": b"R0lGODdhGAASAIQAAP/+/v/u7vD77/X3/s/e/rDur1DbUBDPEADMAP+urv+enpa4/nCf/maZ//9/f/9vb/9PT/8QEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdAAJMGhAsKDBgwgbAFjoIMKDhRABCExYEIAAAwgyatzIsWPEhRMpJvy48GLHkxkhhhRJkaTKgSwJQgxA0iRKjRFt3jwJYMCCmCwj+gSK0OVQogohJvh4NOjCBBAUkCxwYKfLhVR34vyYVetGiF29cgwrtmNAADs=",
    "DK": b"R0lGODdhGAASAIIAAP///995it94itVMY9VLYsgQLgAAAAAAACwAAAAAGAASAEAIYQALCBxYYAAAAAMIKiR4sKHDhxAdLix4MOHEiwQNIsTIkeLGjhc1WgS5UCTJAShTDghwMIDKlyonmiRZsiLNmh9vDpzZkYDPnwQEHBQAtCjQiEiTyrSpcyfTph5HNuXJMSAAOw==",
    "DM": b"R0lGODdhGAASAIYAAP/////WAIjFgMTDAMPDAMa5AcW5AcivAsevApSxcqCeZBCMAPGHeeOLf/B5aeSBB/F1CdRyVvBqCuJrCqpYCZtwRaVmB5pmB4lvBYBwA55gB5hWB6tUCaxOCLFKCqZICdA9Daw+C6NNEoVSBqVBCaJBCaM+EYw9CX8/DGFnBlRtBVtbCUNaQUJaQHtNnjl5Ax96FBp+Bwx/BuQzD+cpEOUpEOQpEOEyF9MrH94pENIpEMYvOscrH8M7DL41HLc4C78vDbczD9gnD8ckDrsiDaw0WZM6f4w8D5IyCa8sFqkqDa4fDQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIyAAXCBw4cEAAJiwACCDIkInDh0yWgKBhwwgMHTSIKIH4kCFBgwgVehzJsACEEiIYJCDJUgUFGiFC0OCQgiVJkAkXkiTAsycBAzM4gMDBY8gPGgh89gTAtCmABh2E1DgRYwUNEhGcNmWJU6TNkV11fmUYdizDFxaAePjQQ0PNkQHiyg3wIIMQGxVc7KCBYcJcuS0CC27hYwQNGkVkoKCxIclgwQIiSxaQ4IYGGjmOBLkgRMFkySwPSEBiwoECs2QP5kT9UbXXkQEBADs=",
    "DO": b"R0lGODdhGAASAIQAAP////7//vf698DL2PLEyfLDyL/K15C7la2rqKGqtXKvf5+mrZKYoKaOjaGFmISEglaXZkyRX7R3fp2AfZCDiJtkV5BeTgAtYs4RJgAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgQAvCBxI0AAAAAUwKFzI8KDDhwEUPKBw4KFFAAwzYihw0ADBjyA/GkSosWRJjgA8hlxZ8GBCkxhYXhj50iSBmzhzTrBQocGAn0CDwtzYUaZMmkOPukzKEilMA1CjSk2wgAGCAlizar3oUAAECQ4icHU4FKXKlWWLskybUibbsyEDAgA7",
    "DZ": b"R0lGODdhGAASAIQAAP////zw8vbS2O6lsuuWpuiImuiHmQBiM91MZ91LZp4lNNQfQasfNKogNNQeQLgaNLcbNNIQNJ0lNIQvNIMvNGk5NFw+NChTMw5dMwAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhAAPCBxIUCCAgwgTHiwo0EKECgIJLEAgQCFChgwtWsQ48EKFAhU1LsSIQUGEBgUKEAggkiNBkQk5Sogw4QBClhoxXogAQWCAAANguhwI8+JQm0UBHEValCOGmQwMGFjZkuHOBz6BCmXoEOIBAg4ShNyI0SQFpjjJcvRoYGzOo0mVwk0aEAA7",
    "EC": b"R0lGODdhGAASAIYAAPX7+/D69vD5+OT08t7t/9Tq/632k6//e//oAKjY5qzS/6vevbLJkajH76fG8erSDenRDeTHMNbGRb7Mef/nAP7nAP/mAO/fAPjdAPLTANS8ldK9QemyP+S5Laq2z5664Ku/fbrEXd/DGdnCGde1Gb/BAMq1JMm0JO2lAOujANinFNapANKsFdSpAM2mU9GkHMShGM2nF9KLYMOLcdOBN8eUAMSUAMOUAL+DAKifqIyiqJ+LSrCgLJiRN6+bDa6bDZWgC7uKB7WAAKqAAJuHSX+ILn+ECeB+SN1/LbR7ALR6AKp9AKpwAKV/O55/RONmF9ZsAK9YM6RpAKVdAJtcL4p7VZJtNpVmJZVdEJZaCIpYToVVNYVVM5hXAIJmWnVdRm9hb0lXI+g4AJVKJZJRSIs9E4g/Rd8OAMkQHoA1FW0KT11TeWVHe1hHWD9EPTg+dSAufAAUjuEAANoAENkAENgAENcAEL4ADr0ADroADqUAO30AWHEAYkwAf0YAfzkAkywAAAAAGAASAEAI8wARCBxIsKDBgwIhaOGjQQCAAANm8CHzwOCcixjn0MmYcSPHOQc5ULhQAUcSBBcocDgYp6XLODzWsKHCIsYYP2B4vHR5EEMLJVOCwKghZAUGhAVT/PhShkEIEBPShPGBwuDOOHB28HmywMMHHWL47IBz9WMdO3nwROnTJ8qdPHbqfERKty4CG0OYdMmCRcqSGjcy2I1gooeREhI2WABS5EQHuySqtDlSgIACB1DcEBlhdecbL3xcGEhg4AANPl7eXF0t4s8ZGQ1yIJHzR8RqNbhzqzHzwomVLVyuNFFhRnfuj3PqoKGjZ88ePXTQyEVOvfrHgAA7",
    "EE": b"R0lGODdhGAASAIEAAP///xeR/wAAAQAAACwAAAAAGAASAEAIQwADCBxIsKDBgQISKlzIsKFCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "EG": b"R0lGODdhGAASAIUAAP//////+//+/P7++/79+v/++P79+P795/j31Pr3x/f00vTtwfLsxfLqwfDlsu7itvDnm/Dnl+zgnuvenuLQieLPh+HMg97HfN3Ge97GeM6tPsagH84dJs4XJs4RJgYGAQIBAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIcQA9CBxIsKDBgQASKlQ4AEMGCxcGLJwYoqLFixgzWjzIsaNGiyA+fADxsWLHkwUnTiyQ4IAAlTBVGqgQAQIFAzEBlNyJEaXPn0A7cuiAMueABwoQPJCYMyaBDQ0YaCDQNGYABxImLAiQk6fXr2DDagwIADs=",
    "EH": b"R0lGODdhGAASAIUAAP////vw8MDez/TV2PPS1PHMzvHHyfDGyb+/v+25vOy0t+ilqeWWm8GRi8F+gd56f9prcdpqcA1zOyVmNwB6PdJKUtJJUc8+Rs89RcsvOHs4KKAlIscgKscfKcMdJsMcJrgYHcQRG7cQGp8OF0pTMXoLEkoHCyUEBg0CAwAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAInQBLoEhBsKDBgwhThFjIsCGHBQAiKnjAIAPEiABCbJhAoaPHjyBDNgwx4kTCkwRHhvDQQIDLlzBjClgowgTKmwpVhoAQAKPPBAV8ZtQZAgMBoRYMAOiJsaEGCSGjgiRpEifKhgKtIlT5wQGCr2DDikVANMSFoz4rEEDbtGyHiwAmMujAdqjKCEyFHhggdORGqYAXgiABuDCFp4YNBwQAOw==",
    "ER": b"R0lGODdhGAASAIUAAPPilbTX9O/Uju/TjuzFh+m4gbTJ5+aqerauzSOeRuKcc+Kbc9+ObN+NbNyAZdhxXtVjV9JVUbeTs7h5mrlegGdZOSyVRECBQVNtPc5HSss5Q8grPLtDZ781U6YrNI0yMXpGNcQdNbwpTqEeLcEPLr0ONLQKKb4AJwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI0gBHVLCQoKDBgwgTnjgRQcFCBg80LCwQYaFFiyZAXLDIQUKAjyBDigx58UQDCA8eODjxAUNChBYzFGgQIsKGBQI2nChBAcHIjyUzXnhJNMHCEAVWanhQ8YGCEBYFEjy4MIKAmgQgQDixAcDWkh1BljwRQkOHCQZ+jrTYsqjbsQs9DHRr0CJKBQ8gaDjgoKJQogs1FCBBosABBlwBSCzZtmDVASdIyFwZIivcnT0XkjhAgMReBSQIDLYoAq3Ii5IVAHAgMaxaoBd5+nw9snRa2rQDAgA7",
    "ES": b"R0lGODdhGAASAIUAAPG/APC+AO+9AO27AOy6AOi2AOa0AOWzAOSyAOKwANupANSoMtSlGb+gTcmgDNGfAM2bAL2OMMSMMr6MALaIELyAOaeBGJGCLY2KQIWDNYOAHLh/N755Kq96PaZ/D693Kq1xR4Z/aIZ/P5V/I5p/GH9/f39/bn91dX9/NX9/Mn9/L39/HH9wIX9/FH9/CX9/BX9/An56G35wD81qDqlsEX9vBZNVEHFQTG9gKn9NG3VENn9LEaoVGwAAAAAAAAAAACwAAAAAGAASAEAIhwB5CBxIsKDBgQASAtCwYkeOEiYyJFBIseLBixhnaNzIsaPHjRQtkGDQYIEDFQMqqgSAsWXBihRepEAB48DKmwAISIhg4waLDSAM4FTosqjRo0gPqlQwAULKoSoHwGghw0WMGi8eQKUogMMHHDpOhOhQYKvCABdG0BDhoQIGBFs/yp2btC7SgAA7",
    "ET": b"R0lGODdhGAASAIQAAP/GIc+1QMm3G7+vS7CqVLyyJq+pVaOpO6CkX5CeaY+eaoCZc2+TfmCNiCmMCO8hGFCIkk2HjECCnDd/njB8py17qBV8Zx+ENyeKFIZCZXdGbyB2sRBxuwBrxg9nvAAAACwAAAAAGAASAEAIgwAdCBxIsKDBgQASKgQwgAICAgsSJNiwsOKDixgzatyI8aDHjxwvavCwwUOGkBc/qiwooKXLlgcmdJDQIUKBlzgrJgxAYQMCBAkoVNCpEKVRjSuTKl16EMMFCxdWEgVAgQMEAlUhTJ1qoEODBT43dAiwlSiDnhIgbFCw9ajbt3DjcgwIADs=",
    "EU": b"R0lGODdhGAASAIQAAOO7E+O7EuG7EuG6E+G5FN+4Fc+vHsqsIb6kKLmiKqOWOKOWN5WMQZWMQIeFSGFtYFRmZzxXdS5Pfh9GhhA9jwAzmQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIYwArCBxIsKDBgwIdREAYwQHChxAjTihQYcKECgIuRhwIoSLBiw82itxIgQBCABRGqoSYcoGCCilXykR4kUEDjyovxhSYUuNGnwWBPkTwkEKCnwaEVjygFKGEARonBJAws2rVgAA7",
    "FI": b"R0lGODdhGAASAIIAAP///4CXtn+XtUBjkUBjkAAvbAAAAAAAACwAAAAAGAASAEAIYQABCBwooIDBAgIGKlx4sKHDhw8XAih4MKHEiwopGrSIEaNGhB07fuTYMYDJkwMaDjjJsiXElzAljgzpsSFJmgRt4pSpkybMn0CDPhRAtCiBhgSKKl3Ks+LOhTOf5nRKMyAAOw==",
    "FJ": b"R0lGODdhGAASAIYAAO3i6ezi6PTS1+DG0d/j7Nfc593V4MzMzKnE0Gi/5dW0ueqlsLysueeXpOaWo8iwbNGSB5G6y56gk5CfupCevbWanbWWouOOnuOIl6GMicyQB+OHluB/kb9/f7KGXJ5/f5qDopF/f4a+1me942e94ma84Wa632W632W63mW53Xa30mW43GW12ni0znqtyWO12Iikp4OXs4CQtHmmwFuVaomAo4+GfnaEgHONe3CCqm5/eeB4idlzhdlyhdxqfdxpfNppf8hpf9lab9RWbNJMZ8pKZMk9WtQuTsgQLsF4frxxO7ZxNcZ+FLlpdqdmcq9XSr9hHqtLU414m35+mn19fV1+e6ZYTIhPM39MYVlikUFZj0pViTFLhQEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIywB9GODSRQYSJDK6aOHhIIHDhxAdLuixpeDBhFoA7Hg4xQMEJhqgKFkRsaRJkwdTqkx5sqVLFxUUALnwgEGKBF2yDGlQ4OCAHwC0dHHpUGGAHQMOEnDAo+LDEShQrECRwgTRki1w6OgQogqMm1chloiQxIKKhyCECMhhEGENtRSuYpg79yDduVc36NV7cK/eqzIE/JDSVkbgwQ9jPLliJcoSJ1bDOpxhI0OQD1RusJDscEIRIkeMYGkCVjIJBAc4SKAhgnPEFydcXw0IADs=",
    "FK": b"R0lGODdhGAASAIYAAPX19eXl5d/j7O3i6ezi6N3d3dfc59PY293V4MPe8cPe7/TS19DQ0ODG0c7R1czMzMXLycXKw7zJqLbByb6/p6q8vbLEiL68gru5f7a2f+qlsMisdL+pbrmdlLGknqqeoKi0rZO00aKosqakrp6pfaKgaJK0zIigt5CevV6exFWezueXpOaWo+OIl+OHlrKRgrWWXrCZlqOTkaaNdpeToaqLapaIgouaq4Och4iVfZORooWUqYCXkICQtDuJweB4idlzhdlyhdxqfdxpfNlab9RWbJqDoomAo414m3mDonJ9mJRxZHN0jX5hU4pXPnCCqi+EwllikSxppSSAwiR3eytopyJipCJio2RdcUpViUFZjzFLhTBJfi5Bdxx/xhF7yA92sxxzhBtucQttchY0dRUzdRQydBMxcxIxcw4tcQ0scQsqbgkpbgYmbAUlawQkawMjagEhacgQLgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI6QCFINgSp4ccOT3iaAHCIo7DhxAdagiSpeDBhFoG/HBYJgEFDBskKCATsaTJkwdTqkzp0IyJAz6gTPlS5uRJJR12QIgQ4gWWh1GKrDBwsMGQAVogulnKFKIWAj8aHBTAAkhFjl8mMHjggKZNk2sqXMhggQMINl9LcqGR5EMMJjq6ODRCZMETgwiP1EWRNk6Lv38PAv7rUI2UK1YSV0nj0IVjxwcfO27ppQAAAAG8FlwwBAneHj04I8EahsoYMWBq9n14JgUJGCVwqECz+uGbEzxqzMhxo03tOHBkeLAhYkQTJ0vg/F7OPE5AADs=",
    "FM": b"R0lGODdhGAASAIQAAPb4/PX4/Ozy+uzy+ePr9+Lr98bY773R7bPL6qrE6KnE56C+5Ze34o2x4ISq3Xqk23Gd2GeX1gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIVAAjCBxIsKDBgxEUDEiAcEEBBRAQSpxIMcIBAxUzajzogMHGjxIfRJQI4cHGBgECNADJUiIDAAA8tmwpcmJJkggELGhIAMHImSARIAAagYFMohQDAgA7",
    "FO": b"R0lGODdhGAASAIEAAP///9coKAA4lwAAACwAAAAAGAASAEAIWQABCBwIQECAAAIIKiR4sKHDhxAdLix4MOHEiwQNIsTIkeLGjhc1WgS5UCRJAShToqyosqXKiSZJlqwoc+bHmgNjdnS5EiFPlxGDCoVJE2fOokY9jjSqk2NAADs=",
    "FR": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "GA": b"R0lGODdhGAASAIEAAP/nADahAABtvAAAACwAAAAAGAASAEAIQwADCBxIsKDBgQASKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "GB": b"R0lGODdhGAASAIUAAP////vw8fDx9u/x9fTS1+Dk7NDW48/V4vHDyujG0Nu8yM68y86xwb/H2cC8z7C60LCuxuKqtuqlsOGcq+eXpOaWo+OIl+OHluB5itxqfaCsx5+rxqKivY+dvYCQtHGCq2F1odxpfNlbcNlab9VMY1FnmEFZj9VLYjFLhdI9VtI8Vc8uSM4tSMsfO8seO8gQLiE9fBEvcgEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI9wAzBADgQYZBgwBOvHhxAsBBgx0wvLiwsKLFixgtAiCQQgUDFAcTLmx4EIWBjSpSGDSRgMUKAgAaiGQIYEEKFwgAFAD5MMYGAAEyuJjZEABFDBtiHHQw4gUFAANMIFRI02CJCC1ODHwAoKvXr1SLfgV7oqxZsy4WujjL9oQMEAMASGgRgkMMogBiaAA6okUEEDJYpIDZQOnUkQ4NwrCJ06GHCi9EDCyIN0bEiV0/9GT6wkLXsACybjUsg4Tp06hbLGyBujWJjLBjjx0LerZXgygObOyoAO9JBIIX8PwZ1MUEwDLwGgQhAADkDBDm1iWdHHTPvQFCBAQAOw==",
    "GD": b"R0lGODdhGAASAIUAAPzRFvnFF/jEGO/KGvfDGN3GH9zGH83BJMzAJPe9GfW8GfW6GvW3GvKxGvCwG/OvGvCsG+6fHO6bHe2VHOyUHeGGIOCFIOeAHeZ6H7qUKrmTKrKMLK62LZ6wMY6rNo2rNl+bQ7GLLE+VSD+QTDCKUSCFVRB/WgB6Xt1uIeFkIN9cIN9bId1TId1SItpJItk/I9g/I9g+I9Y0I9U0I9MpJNEdJc4RJsV0J2dGQqA3Mg1zWwAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI2gBtCBxYg8VAGjQGqqgxsKENHBwGiDhBUYeLBApc6KDI8QQOhwMvOBgYQcLABhhACsRxwoQHADBjyoTpwYTHhiwpjjAwM6aBERw/DswRoqjRoho0HD2aA2dHlzADBKBpMyhOE0A5ikAB44WFrB2FriSBoKdZAAhIiHVIYcHABxAGMpig8iGJA2d7HlDrVGeBswXArsVBokTHrTNkVABrdSCODjdAcNRhg4AAGxs73nT89EPUqQA+VKU4uKXnvDBFbxaYY4PrDRley4Ytu6lKFysGpsgtsEUMkAEBADs=",
    "GE": b"R0lGODdhGAASAIQAAP/////v7//f3//Pz/+vr/+fn/9/f/9vb/9PT/9AQP8/P/8wMP8vL/8gIP8fH/8QEP8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIlAABCBxIUAEECAoIKgRwsKHDhxAdLix4MOFEhQEKGAgw0CDCgQEMEOC4UMAAih8HDhBwscABlBYFHihwcaHHmBMV6NzJ88HBBzyDxjTAwAGCjhUHInDAwEBNmE8HGljQIObNjg0WOC15EmlKgSsJJhhLtqxPCA/Kqk0Qsa3bp1ejAsi40WvMkCMnuoQ6cKZcgXEvBgQAOw==",
    "GF": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "GG": b"R0lGODdhGAASAIMAAP////ndFvjaF/SqHPOIlu5eJe1NYu1MYes4KegRLQAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIggABCBw4kECCgwkIEFyIMMGAhxAHCBAQ8WGAhgsJEigQIEABhRlDanQ4IKHIkwAMPjSJMqTKkiBdEphJc6YBkgkM1NzZEEHDgyt/FsAo8iXLlgsJIHiIICbSgjidPk0Z9WTPnziFYgVaUSLFihcR7qx5AOeBsTRPGpX6dO3UkWJPBgQAOw==",
    "GH": b"R0lGODdhGAASAIMAAPzRFuzEFdy3FI11DQBrP84RJn5oDG5bCz81Bx8aBBAOAwAAAQAAAAAAAAAAAAAAACwAAAAAGAASAEAIXQALCBxIsKDBgQASKlRoAIECBQgMLJxIoKLFixgzWjzIsaPGjyA7iiw4saQAASVTqhyQIMEAlQlBysQ4sqbNmzgPwkw44OXOnQcWLDjwE6aBAAEkwpzJtKnTpxoDAgA7",
    "GI": b"R0lGODdhGAASAIYAAP////7+/v39/fz8/Pv7+/n5+fj4+PDw8PXo6ObMzeXLzOTKy+HHyNrDxNnBwti/wNe+v9m2uOKvsuGusdmnqdObn9Obns9xd7RxDsZhZrNlarNkaL1ZX81XDstXDspWDsRXDsJWDr5UDtoADLlRVbhQVbRMDr9HDbZDDss9Drw0Os8pM7UrM8UdJsYcJswbDbwbJdYODdIODbMPGcQKFcMKFcIHEtkADNcADNUADNMADNAADM8ADM4ADMwADMsADMkADMgADMMADMIADLkADK5HTqdJT6M/DqoyN543DqAgKJ8gKKIeJ58eJ6UbIqIVHakNF6gNF7AADKsADKcADJEACnpLGX5GHI85PY45PXMhJRwaAxsZA4kACloAB1YABlQABlMABlEABgAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI4QABCBxIsKDBgwIFZNgRZEcUKDwaZhBgcITFixhPYPCAsaPFgwZq2JhQpYoEGzQMHPR4AwcOHT+OJOmhw+UNjwcjGNlAggqVEhqMREBY0AGSJ0tgzJgBQ8kTJA2IDjRQBIwYIVu4DBEDpojKgh47hvgQFqPBAAUIDGAA4QGDAQQKBJA68ICUKRS6dKEwRcoBugIRLMCixYIXLxW0ZFmAALCBCz6IuFixogURHxe+ShXA4UsYIGPGBAHzhQNFugpUsHDC5IqVJk5YqEhQsewIGShMxLDNe0QOEB16834hIkXvgAA7",
    "GL": b"R0lGODdhGAASAIMAAP////zv8vbR2O2ks+2jsuqVpuqUpeR2jOFogOFnf9g6WtMcQNAMMwAAAAAAAAAAACwAAAAAGAASAEAIYwABCBxIsKBBgwwSKlyY8KBAhhAjQiQYQAFEBQEcPlQowKEAiQ01ijxoACQDAho5ivxociGCjgAEIGjJYKTNgwUsMlAw4OZAnRdvAo2oIGVIkTQPiExAk8ECmAQFLGhKtarVgAA7",
    "GM": b"R0lGODdhGAASAIIAAP///wCZAE5OuRQUof8AAAAAmQAAAAAAACwAAAAAGAASAEAIVQAJCBxIsKDBgQUSKlzIsKHCABAjSpxIMeLBixgBaNzIsaPHjRhDFhxAsqTJkyhLOlzJsqLLlyJjyoz5saZNljhz6mwooKfPn0CD+nxJtKjRo0gjBgQAOw==",
    "GN": b"R0lGODdhGAASAIEAAP//AACZAP8AAAAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "GP": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "GQ": b"R0lGODdhGAASAIUAAP////v7+/r6+vj4+Pf39/X19fT09O/2+/Xy8O/v7/Lr4+rq6tjr3+jm2Ofl1+Pj4+fft9/Z0uLbsufdp9vb29jY2NvW08PgzqXVt5/K7InLoLu7u3zHlWCo4F+n4D6aADCN1y+N1wBzzhiCgAx6pwR1wSeLTjOTJzqXDT6ZANQmJLgxO41AXVVViipkrA5uw+MhGOEhGAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAInABNfBhIsKDBgwNFKFyYAYBDAhw0MHBIsSKAFytgaNzIsaNHGAsFIhxZcCFGjzFifOQoggQKkjATLgRxgGKACRIkQBBgseJChR4oGqgQwcKGAj0pKmyxsinHEidixlQ4QirJhVAPpkgx9WcHmw4uYGgQIKnDnwobAhiQQAGCBAPMAvgZoibFBxQWPJA7VyELp05FuFAB2Onfwk4DAgA7",
    "GR": b"R0lGODdhGAASAIEAAP///w1erwAAAAAAACwAAAAAGAASAEAIRwADCAwAAMDAgwgTHiyosKHDhw0LSpxoEKLFiwgZDqTIUeLCigI7ihxJsqRJih8xRgRJ8CRJlRtZukwJs6VLkTUV3hyZM2FAADs=",
    "GS": b"R0lGODdhGAASAIcAAO3i6ezi6N/j7Nfc593V4PTS1+DG0bPFu+qlsLy8y6WlupCevXufJ32eAOeXpOaWo4CQtGiWgGOWe+OIl+OHlpiJjr6NCHyLrHmNpmONk2OLleB4idlzhdlyhZqDop90CdxqfdxpfNlab4mAo4CAhYCAgHx/gH9/f3x8foV6f414m3twbpljHZRiI3CCqlV0dm1wimxvi21vfGSFOF1zTVxwTW1vcWpogHJrY15mflJsSGdjfWRkb1likWZlZV5ha1hbe1RikkFZj9RWbMgQLohXKHdYJnNVL25SO2ZROVtVdVdRd1xRRFRUgExQgEpViU1PT1BRLZI8G2pGNmJES1Q/T1JJdVNJSFA5RWcwGlEkLU8hPUcgM1IaO0RHfz9JZjFLhT9AbD8/hjMxgTExfjAwkTAwfDkwWSgqeSQkfzAkUTsrRyYnKSIioyEhnCAgdyAgdSAhbx8gTQEhaT8cOTYaUCoYUB8fgiMbWRUWohoWYhoWYBYWYBISoRUVYRsNVSQEUxAQbQ0LZQ0LZAUFZAoEXwQEaBAQXRAMXQkJVQkJCQYGCAICaAEBZwAAZgAAZQAAYwAAWAAATAAASwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wBBEAAzBwIRIhDmCOHwwJHDhxAdIujwpODBhEIAbHDohESTGjRywFiUKKLJiI/sPPzz8KDLly4dBjLjiI4WSGTgnNxpyAeTJC8yHKiQ4pCjOT2GOBhw0EAIAELmQKyCRVBEhQE2GDgo4AGHig4b3WmjZEeePnwI7TQZB4WNExEYXJDDZtJak4BafDiyxoiFLo8ceRBRwIVBhCMIL4C4R8+giBMiRz4oOTLEQlm4RKTAmfPBzpwdikmQZomVMQreOIRQIISKwxBYu3aIxkSZGzzcUIni5y5ERkCgyJjRAEMMRZJ8PwxTYgUODRKCePkRSfnDOkjwXNHx5cyWwNYdIQxiUcShGilTwIdfGxAAOw==",
    "GT": b"R0lGODdhGAASAIUAAP////3//fv/+/r6+vH17/Xy8Oru5ejp3OHo2ubi3vPoo9vm2O3go+vcmdbfzs/fyNPZ1MrVwMfWwMbXvNTUyNXRndHKvtfCgdS+grrOsLbNqrzFp6nCnK28jrC5naO0hJ+zj56zjZexgpStgkmX0JaSa4iIWQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIcABJCBwoEIDBgwYJKlxIwgCIAQwUPAgRgKFFEggRXmSY8eDGhR0TfiQYEsBIkgQcUIgAAIHJkwUtlICwwYSHlzBLwiwYcifGnjt17gyg4UCDCgs4VBw6IsEFDBlECPAJoMAHCRM6iMwJlGtHql0VBgQAOw==",
    "GU": b"R0lGODdhGAASAIYAAOHr8Nrnufnpme/koMvg5fHKitXW09TTz8rS2cDb28Hby7bX0bPXzLLU1cDNz8XQvcLMx8TPsavTx6HPvazO0rDKy5bLs8XJy8nEzdi+m8i4w8i4wsPExLbEsr+4jqu+uKPCs5C9noHDn33Bm3e/lWy6i8i2wceaqeKZdcaMnb+yuXqtf2K2gUuqaMBshMBrg7JffZJcfjtao8ZTW8NQW7VHaMJDUrNQZLFDXpRDbMU4Sbg+WrU9XK4zWaY3S6wxWKkuV5crWrEpT68nTqsjTKMpVF5RjFRJjExPk0NVm3hDeY0vYVxEhL4AJwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIuACbCBxIsKBBgjISKmSSAoEGCBgQIHhxRKFCgRYzatyIUWMSIAtKSHBAZKOMjhlzZIjQQYEHFDE4NjEpA0mRIEloorQohMCEFiQsEPghU+MRGAQAMFgxYoSPohuN6BBQYEZOqDSznpy58UgPECaGIDG5U+ESFRNYlBBxQglWhUcJJAgxgQCBGm8TMiSwgcMFDARcVMxYNiGPCgcMfKDQYEfehEloPAgQYIANslw3JsFx46rMg6BBBwQAOw==",
    "GW": b"R0lGODdhGAASAIQAAPzRFvnDFwCeSRCUR84RJsEQJLUPIqkOIJ0OHngLF3MKFnAKFmoJFVgIEUcHDjgFDDUFCxgDBhMCBQEBAgAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIeAAJCBwoMACAgwgTKiSAIAIFChIUEDCosCJCggQHCNjIsaNHjAMpWqwIUqBGjyg5lpw40uLAAgxCtiRJYMGDBg5Mpty58uTOjyVFzjy4UujQokMTDkwAQWZSogQMUJggkYDPnyoJHBBoQCfWjj2/gi159WtYsRsDAgA7",
    "GY": b"R0lGODdhGAASAIYAAP/64PT00/Tzw//yo//yov/uhPP00unuxevuuOfy4drr0e/kp+/imNvpw9Djtf/sdf/sdP/qZf/qZP/mRv/mRf/kN//kNv/gGP/gF//eCMHdssHdsbnXmbXXo+/QCLTWoqnQk6jQkpzJhJzJg9/CCM+3IM+2E8+0B7+mB6+YBo/CdIS8ZYO8ZHa1VWuvRl6oN1KhJ0abGDmUCJ+KBo99BYBvBX9vBWJlS1NYSmBUBE9FBD85DzAsETsqBDopBN4hENEfENAfD8MdD7UbDrQbDqcZDZgXDH0TCm8RCVQNB0YLBjcSBTYSBSoRBB0QAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIzABxsIgho6DBgwgT/ljIcGGQJTMySJyY4UIEAx9cyDiygwEHjQlDImyYpIbECw8OjIAh0mDDH0d0eJhIgYCCFQRD/iDipESBAypYtlT40kiPmRMtCgjxgujLIUxQUJRYM4EIoTIWCmGSIoMFAhpWDD2IhMeCjGNFOoSYYcKADS3SFnx5JAfStgMcsGj5ciGRJiemZqgwoMFAl31/AFFCQ3AGDBAAhM36sogPEhQhA+gA8iBDIElsSIQcAETToT8sm5CA4Kpcgzdwvg4ZEAA7",
    "HK": b"R0lGODdhGAASAIQAAP////3x8v3w8fzj5fzi5PvV2PvU1/rGy/rGyvm4vvacpPWUnfWNl/WNlvWKlPR/ivJ0gPNxffJpdvFib/BfbfBUY/BSYe9GVu9FVO44SO0qO+wbLgAAAAAAAAAAAAAAACwAAAAAGAASAEAIcQA3CBxIsKDBgwMHJABAwUKEBAIKPEBIsaLFgRcMKLh4EAEAABEyBAjAsSTHCgIDIFAwocEFkwIdNCgAAQABmDhz5tSgUyAChTk/MlCogEABkCUvBIiI4YECCTgvDAhAYMEBADxNZqiQQWCFCD3DwgwIADs=",
    "HM": b"R0lGODdhGAASAIUAAP////Dh6PDg59/f8P/Pz+HR4dfX7NDQ6c/P6enBzb+/4qCg0/+fn/+QkJ+f05CQzP+Pj/+AgP9/f4CAxX9/xf9vb/hpbfhpbP9gYP9fX/9PT/pLTaV1pY9vrJhooJdnoHBwvm9vvWBgtltLpFBQr0BAqEw8nTAwoSAgmRAQkv8AAAAAiwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIvAAxFDixYoIKFRNWlLAAYYXDhxAdMrhgouDBhCUCVFhx4gCKiCBXpHA4MqTJgyhTogQpwmSKBwoUPChpEuSIDQ0MHEyQIUAJkClO0HRYQkCFBAcHQLBQsaYCBENrAiUYscQDAAAW/AwpAkDLhxw0EAhhEGEHsQ+kOozAlu3BtmwjkgAAAqKEu3cP4r0r9SMFAhk8lJ0wAfAHjgOoPiSxVW3IEiRMnlDsGKQDrA5qpkAR9eGJBQs+1vxauXRAADs=",
    "HN": b"R0lGODdhGAASAIMAAP////D7/ZTi747g7ovf7ofe7EjO5EfN5RjD3wAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAISgARCBxIsKDBgQASKlwIYEABhhAPSpxIsaLFixgtQgwQAGJCjh4ZHjAQcmTEjChTqlxJEaJJjy9DfuyYkIAAhSBl6tTJsqfPiQEBADs=",
    "HR": b"R0lGODdhGAASAIUAAP/////V1f/AwP+/v/+iov+bm/+Pj3ifxnibwmmTnpCSsWmJgDqLsSyLqP+AgP9/f/9vb/9oaP9fX99TZMNOY8NNYqSInbN5i36FunN5mKBbh3RaKlZ3tFZ2cmGEZTh7s/9AQP8/P+82O9FBWbZJceIfL2cwgjIgdBcXlv8QEP8AAP4QEIsMS30NVAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAInwBVCBxIsKDBgQASKkw4AICKAQNUAGi4UCGKixgzatyI8eCKBhxYMPiw4UKGFAc5XhwBIEQIACNUojg4sIQIESVoCqyosAAIABAgAABRgKdRhQQeOHig9AGBozKjatRJtarABBpaeOhwAsMCqwQVICBBoQKJAxZoHi0QQkAECQJCFD1q1IBElw4N0DUawCFEiX2NRjUxYYIJqYgTK1YZEAA7",
    "HT": b"R0lGODdhGAASAIUAANLP0sDI58HFwqyv0ayv0M2QnsyPnZKSYYODe4SAc39/f39/cH9/aYCAW4GBUYh9SoCATn9/Un93f39yf4B3QJRUU45UU39UU6NGTZ5GTWh8bmR8bEJZoUFYoj9Xtz9XtjBKsQAgnwAgntIQNNEQNNAQNM0QNAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIZwBDCBxIsKDBgwRFEJiQQIGEASIQjphIsaLFixQRajyIsaPHjSBDgvjAoYMHEBo7llhw4AEFBwhMeJxJc2LImzhz6gQZAICGDQICpOxoIAIDCA0K1LRIIoOFCxcqYCCxtKrVq1gtBgQAOw==",
    "HU": b"R0lGODdhGAASAIEAAP///ziNANQ1FgAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQASKlzIsKHCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "IC": b"R0lGODdhGAASAIEAAP/////MAAdoqQAAACwAAAAAGAASAEAIVwABCBwoUIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQoAGNDjRw7etQIIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "ID": b"R0lGODdhGAASAIEAAP///+cAEQAAAAAAACwAAAAAGAASAEAINgADCBxIsKDBgwgTDgTAsKHDhxAbKpy4MKJFixQzakx4saPHjxA3ihxJsuREkChTqlzJsqXFgAA7",
    "IE": b"R0lGODdhGAASAIEAAP///wCaSf95AAAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "IL": b"R0lGODdhGAASAIQAAP////Dz+u/y+t/m9s/Z8cDO7b/N7bPD6bDB6a/A6KC15JCo4ICc23+b23iV2XeV2XCP12CD0lt/0Vp/0Vh90Fd8z1J4zlF3zlB2zjdjxzBexQA4uAAAAAAAAAAAAAAAACwAAAAAGAASAEAIegABCBxIsKDBgwQHaBAgcMEFhAAaSJxIsaLFiRAFDsjIUWCFBBw3iBxJsqTJkQgLFHCwwIJKAh0JSlCAoQACDBAMIDzJs6fKn0CDCgXas2hJjhRAxiw4gaaBBDh1LgWgMIBABhamCjRg4EGEDAcMwNSqsaPRsxvIHgwIADs=",
    "IM": b"R0lGODdhGAASAIYAAPb29u/v7+3t7enp6eLi4uHh4dzR0cnJydrGxtHGxtfBwb+/v8O5uce7f8a9edGxscSxi8m7Z8O1cMuydsKwT9iurtOqqtCnp8aqqsSiiMChfLyrq7CijL2uZrmecsOXic2Pj8yOjsGdnayPjb6CgrqBgbKEd6uAZcN/f7t8fMl1dbB9eLdwcLJwcLlvb7VjY6pdXa1jAMNZWatUVLRKSrlISKdHR7g9Pak8PKhCAKo4ALctLbEtLa0uLqwgIK8fH6wfH6UfH6QfH68eAK0eALoQELcQELMQELAPAKsPALoAALkAALgAALcAALYAALUAALQAALMAALIAALAAAK8AAK4AAK0AAKsAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrwCVCBxIsKDBgwShVADQoUCAAw5oIJyopAlFg1Y8zGBhYEEEBVKUMMkxgoOJJxcFGrEgQgeSlAijLCE48yKVGFSULGkx4EOUJiQuoExJpYEEHEwEOnlSE6bAJieCOJ1K8UgPkUdqTLBhccmQJFOuUBSyocWLHikEyBAIBEMVJ00PwlVSJAMFCCCAMECRNGUTFwQQ3NihIoSGH1N9PEjAg6rBKCVWEHE8EAqMvpSnBgQAOw==",
    "IN": b"R0lGODdhGAASAIMAAP///+Dg8NLS6b+/4bCw2q+v2f+ZM5WVzGdnt2ZmtxKIBwAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXAANCBxIsKDBgQASKlRYQMCBAwIGLJyooKLFixgzWjzIsaPGjyA7iiw4sSQBAiVTqkwgQEAClQlBysQ4sqbNmzgPwgSAoCWCnTALBHgYESjMARJ3zlzKtKlTjQEBADs=",
    "IO": b"R0lGODdhGAASAIcAAP////7+/v39/e3z7e/v9e3i6ezi6N/j7N/f697e6vTS1+jTxN3d6dfc593V4OfSw8/P4eDG0c3fzb/Vv87O4L7Ow8HI0bfExrbDxb7ApL+/2Jy/nMy1iLi1d423keqlsOeXpK+vzuaWo7ynceGhOeiMEOOIl6yxw5ijsJ+fxJ6ewpCevZCQu5CQuo+PuqGeaOOHluB4idlzhdlyhcxxX8ZwPJqDon+vf36rfnqneoGXnGOYZG+We3WSf2eUbICQtImAo4CAsXCCqlmNYVyPVlmCbFOAZVGAVUWDRjyEOj2BPo14m39/sX1/oXBwp25/kFZ/XFJzdEJ6WEB/TTx5UDh/OTF/Ni58ODp3UDV2R9xqfdxpfNlab9tkVtRWbMlaH+FmAG9vp3VofXhlZm9bbmVlm2Bgnl9fnWdQc2ZQc2VOcllvf0lrc0BtYFlikVtbm0FZj0pViVFRlFBQlE9Pk0dHjkZGjEZGirEnIsgQLlpFbUVFjUNDi0NDiVNCc0JCiUg4bEBAij8/ijhtVjVhXjddZTlKdzFLhThEeiw/bzo6gjAwgC8vgC0tfyUleiQkeiAgdwEhaR8fdhgYcxYWcRAQbQ8PbAEBZAAAYwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wC1ODgU6UeePD8iwZEhggAAF5VYACCwCJIGABA+zIhT8GBCOAVinBFk4QYGMVUqTOhx5wwmRpgWBbJkqZIZSJIwQTLzEhOaNDRtQjpItCjRSosMWSE0SMoUNoUUVUoRKAQAAE7mIJg4J8hVqiTAlPjyxiGBSG68gGhwMMKWAnAiMREEAQADI08GSDghKIxCAzEiHDwgQgZHAgJ4tBmShEiUMgkAILAkKOYiSTADVWJkCdJMQY3IjKkjqVIgSHU1MGLkkImkMJLpWKobQo+a1pIE2eCiQIhBhEB4r4hpic4kR48EMbq0qJKJ588PQn/uEAWiFjg8UClCIQAEGODBH5MMDz7MngsbfCBRsiOHDj5hfijYsuT3D/n0K9mhtObKEShZYJHIH1MFksJVWdUFQSBOOKRCHyE8kEETciAQAAEK0iGIQy4wAhsBZzBSFw141NAFAK7R0dMii1hS2hyQcObZSyN08AIHpZ1G1UVYmbEVAV19FYgGCyzghBlmXaQBZq1ZckZslhwYAiB+EEBAGJYwEhAAOw==",
    "IQ": b"R0lGODdhGAASAIMAAP///+/28t/u5s/m2r/dzq/Vwo/Eqoa/o4C9nlCkek+jeUCbbjCTYiCLVs4RJgAAASwAAAAAGAASAEAIagAdCBxIsKDBgQASKlRoIMAAAgAGGIC4MOGDixgzatyI8aDHjxxDivxIsmDFkyhTLgxwgIDLAQMAuBQQ4KTImxpL6tzJs+dBlREBCAAQQMBQoAoRJGCwQIEBAA0WFDiKtGpFnFizat3KMSAAOw==",
    "IR": b"R0lGODdhGAASAIUAAP////zv7/rf3/jPz7HcvK7buKTWr6HUrqHUrfW/v/S1tfCgoPGfn5vSqJLOoI7NnYjKmXvEjHrDinjEinfDiHbDiHLBhG6/gWi8e1+5dF+4dDCkSyOfQPCbm++bm+6UlO6Pj+uIiOqFheuAgOx/f+t8fOp3d+h2duh0dOlwcOpvb+hsbOdjY+dhYehgYOZcXOdbW+VbW+VXV+ZTU+NGRuJFReJERNsPD9oAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjwA5CBxIsKDBgQASKlRIgkSCBCBILJyIo6LFixgzWjzIseOJEjRE3BgRwwWLEDVkoLCRAkaLjy9W3DARo6PNghNzDhCQs2dPAQpmzFAQwCcAjUiT3lzKdOmBBxkIbEAgocKEAhouGMDgwAKFpxEgbGggwegADw87DDBqlIGKhyQYsGX7YcHcpHjz6t3L12JAADs=",
    "IS": b"R0lGODdhGAASAIEAAP///wA4l9coKAAAACwAAAAAGAASAEAIWQADCBwYAIAAAQAIKiR4sKHDhxAdLix4MOHEiwQNIsTIkeLGjhc1WgS5UCRJAChToqyosqXKiSZJlqwoc+bHmgNjdnS5EiFPlxGDCoVJE2fOokY9jjSqk2NAADs=",
    "IT": b"R0lGODdhGAASAIEAAP///wCSRs4rNwAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "JE": b"R0lGODdhGAASAIUAAP//////7v//7P/+/v/9/f/++P/+9vzw8f/86f/85/nh5P/3vP/3u/7kXv7iUP/jT//iT/bS1/PEyvC3vvC1vO2mr+qZo+qYoueKleeJle+nVu+lXOmiDe2REN2OhOqKNeaFkeWCjeR7iOR6h+mIN+aAHud/Huh8FeFte+FseuJuSeV3F+VwGORtGOFoTd9jP95dbdtSR9tPYNtOYNhAU9hAUtUyRtUxRdIjOdIiOM8UKwAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI3gB14KgAoKBBBAIYLBCQwKDBCjh0OJwoIYcOHTkkTHRo4eKIjSANprhowWGGiyIADCDBocOHAQBEXLwQEoCEiDMOODxQQ6DGiRFu6KChwKABDSVMbChgUAENHTcigDwwQ+CEFzEm4NRZ0yGGixlO6sDQ9YAMjBS6UrAog+uFiygmBoDgoMGDABNRzCx4AIbAtAAIqFjBwgWBghQiwuBK0SKNAyBOtPDgFKrUrgXFhggBFvPGmxdx/PQMwCzGnxV1tO36VcdHkCMuknUYwYaOGkUxK+hpQypGgqQdVrAYEAA7",
    "JM": b"R0lGODdhGAASAIQAAP/MAPTKAPDJAPDAAe/JANDCAO+/AdCmAc/CAM+lAZC2AI+1AFCpACCfAACZAJBzAY9yAVBAASAaAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAItwABAEDQwIHBgwgTOmiAQOCEhxAfSjggUOABCREjGhAogIHCjw4YCBBoAGKEAQIJeEzIgIDAAREySkxQUQFCBRUTYIQ4seICkAgXVLwo80FFggwrPpDJNMJGAAECkIzJdAKEigUKfmxQoCKEhygBqATK0iWAAQ+NCiQIMqnApRl7Cvx5UKjFnVUnnBQY9SXVvBEl0MyJF7BVrA24es3rlONKhCKn8hwMwCZZBzgF6hSY9XJCxQACAgA7",
    "JO": b"R0lGODdhGAASAIMAAP////+/v/+wsP+fnwCZAP9AQP8/P0BzAP8gIP8QEMAmAP8AAL8AAUAAAQAAAQAAACwAAAAAGAASAEAIdQAZNHBAsKDBgwgdLFi4IMEABAwjLiwQAIDFiwsVHCDAsaPHjx8lMhSYMKHIiBpBgoxIsqTLkxIpXpyJEaZEAxVpWhSZUqXPhS1dvpQYVGhBmwuKlkQaUaZOABETCIAIE6dOpgusPt15sqdPjyg3fvXpdezXgAA7",
    "JP": b"R0lGODdhGAASAIMAAP////rv8eagseWfsN2Alt1/lsAQOsAPOrwALQAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIYgABCBxIsKDBgwILIFjIsGEBhBAjShxgoKGBARIJDmjYEGPGjxIDVOS40ECAjBtJMvT4McCAAgUGnARJM2MAAQQICJgJMiVJlhF9qgSKUKHKhQ9DHjh6gOfEpQwPEK1JtWpAADs=",
    "KE": b"R0lGODdhGAASAIUAAICzgLCwsN2AgH9/gHeZd3l5ekBwQEBvQBBnEABmAM1kYNRgYM1gYcxAQMw/P8s9PVBQUSdkEBBkEBhZABhYAABjAABiALsAAKU0NKUzM6omHqofH6oeH5gAAHUAAF0AADAwMScQERAQEUYAADoAABgAAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIpQBNCBxIsKDBgRcSKlRIwsODBx5GLJyYoKLFixgzWjxoQkSAEgwYlAgggiOAkyhREtAgQIAGAiljcpx5sIHNmzczXGh5AQPOnxMXfuiwYEGHD0EVakwgAUGCCBESIJCwlKZVqxBAmAgRwgQICBwHiB07tsCGlhwKkF2bNOHQokfbyr3Q8KEHEnId6N27VyfPDHwDL7VgYIICBRQOVFjKuLHjxxkDAgA7",
    "KG": b"R0lGODdhGAASAIMAAP/AAP+/AP+wAP+gAP+fAP+QAP+AAP9wAP9gAP9QAP9AAP8wAP8gAP8QAP8AAAAAACwAAAAAGAASAEAIdwAdCBxIsKDBgwMTDBhwQIGCAwsVNEBIsaJFBwwWKEiwgMHFgg8XDiiAQMHHkxcZIABQQICAAQAOePy4oADEAAFsFliAcuDEiT2DCj0ZkgABkiZPLhjZMIHNATw/KjxgoKpNAQlOqgSAwOVKBDO1auQYdqhZlAEBADs=",
    "KH": b"R0lGODdhGAASAIYAAMjDxMjCwsPDw76+vsq8v8q7v7u7u7y5ubu5ubq6urm5ucu0uMizt7y3uLq1trW1tbOzs9uqs9aqsMyxtsywtdiosNGnq7yqrLqpq7SpqrOoqa6urtSlrtGmq82kqbmhprmgpbSkqbSkqLCgoayanLeLkrSIjqiGh6iFhqZ/hNZ0hLV+hrR3gqxzfKtzfK9ldahSYdE7VdE7VNEwTtAwTrkwSbYwSAMuoeAAJd8AJd4AJd0AJdwAJdsAJdoAJdYAJcUAJcIAJbkQM8EAJcAAJXIXY3EXY3EXYnAXYW8XYAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIqwBvCBxIsKDBgTgSKtzhQkAKEwoSlEghoMUOhQoPatxopKPHjyBDesSIY4eKCgQ4RKAwIQKHAhVU6CC5sWZBkgl10OjxA8UJHzxmzMSJcwcLBCFAOGjwQcSBFRdp2pxKtapVg0Qx2qiRtSuOIReEBCExAogQDES8KtQBA0KGDQMMbNDw4MXQrjlkdAjgQQKDBRI8ALAQIwfJIogTHzmSZDGSxYwXJ058tbLVgAA7",
    "KI": b"R0lGODdhGAASAIYAAP////v39vr19fD1+Pf06+/09/bt7fXt7fXs7O7q1eDq8N/q8PDi4+/i4uvY2evX2N/VrNDg6c/f6MDW4b/V4f7HTP7HS/7HSv3GS/bJi/bDddvQovrBS/nASvjBTPm/UPi+TPi+S/e+S9q3uNWsrfKqjfKljfe5S/atS/e4SfW0SvizSvCnRvemR/WlSvSkSbDL2q/L2qDB05/A0pC3y4CsxH+sxHCivfOelvGSiPOcTPKeSfOgRe+cRPCQQ++NQu6KQOyKQeuIQvCGe+2BQO2AQO99POtyPO1vYuppTetuOedtPudpOeZlOG+hvOZjOulhN+leN2CXtV+XtVCNrk+MrUCDpj+CpjB4nyBumBBkkABZieZYOORTNOZSNeRSNOdQNehKOuVGMudDMeVDMedCMOZCMOZCL+VCMOdBL+ZBL+dAL+c/Luc+LQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wDbCBxIsKDBgwPRCEnBoYKFDip+kDlYQ8sWKREAwLCyRYsMAAMqbqkRQYGMLFuyyEDYxkwUFzyKgGE5RcICGxaxzFgQg+MWKwsWTNmScgaAGFUOqoFyZIcSIy1EEFnD0iAaLkFQsADCxAxCBAAOCBhB4gEABgESbIBAwMABBCTKAnAAoIEWLFV+Usmi5QqWLDekaLGS18reLFNQslyjpg2bNGXOVC24ZkwTHR9W+FjidTLlM12+iKHqmaCXHiA8hDjx4gnLITnCDExSQgOGCxcwZDCBZiASHEjaSCFqZcKEkx1pKIhwg6gU4zQsAh5A40ZGAABkUKEBYEGBAYEVYB7PLuUjBew3nRjFPqPKlPMDbk5ZD4AC0fv48+vHHxAAOw==",
    "KM": b"R0lGODdhGAASAIUAAP//////qv//APL59PH489bt3dXs3Mjn0e33ocjm0LvhxfH4BbrgxazauZ/UrpHOo7rgFoTIl3vEkHbCjGi8gFq2dFu2X2i8MFi1c02waT+qXTGkUjGkQiOeRiWaTCyVRDSFVCuJYzRvhjpenVNtPTtao2JEdmc8eY0yMbQKKb4AJwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIsAAvLBBAsKDBgwgFdDgwoEMGCh0iSoxAAIDFixg7eBBRoqPHjyBDSpRoAUGAkyhTqgwg8YGEDB0+oFBBs6bNmxIFJtxpsMMGAwoqPJhYEaPRix0iANCgAaZEmTejqhi5MaRVkB04QODJleBIrV0TRtzQwAGGDhoSHF1rscODpRogSkzLNuMBAg4njIxIIoXUmhELMBAqse9fnHtBmDjBuLHjxyckhhhxtXLHyZYzlwgIADs=",
    "KN": b"R0lGODdhGAASAIUAAPDw8O/v79/f3+LVAdbSAczXAL/SANDQ0MDAwMvNAdPHAcS5AeGjAb+uAbyjAbPOAKbJAJrFAI3AAHS3AGezAFquAE6qAEGlADWhAKCgoJCQkK+gAeN1AJCEAd9mAHBwcW9vcIB1AXBmAW9mAWBgYVBQUVBJAc4eAEBAQUA7ATAwMTAsASAgISAeAR8dARAQERAPAccAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAItAAxCBxIsKDACxE2tJDBsGCFBCEYSpw4gsGJGBhjTJRR8WLGjyAzGix4wUAHGC9AlGBBcYAJiSUOANDAsGPIjyNHXoCwAcZGGTktFIgo8QOCDCU4WowhkAIBETJURN1oM+TPmktvgsyZ0+nLiVwJTlCQ4ipQrhLIMmQRQMALhi4ccBgZYcGKnyhkxPUg8mCEBguv7g154UFPhhoCSIXrgK9WnxNfkNDbWOvHn4Mtg5SYWXPIgAA7",
    "KP": b"R0lGODdhGAASAIQAAP////vw8Pvv7/jg4Pff38/V5c7U5fDAwPC/v+yvr+mgoOmfn+ifn+WPj+F/f9tgYNpfXz5WmNZPT9RAQNI/P88wMMsgIMsfH8kQEMYAAMQAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhQAjCBxIsKDBgRkSEmigoaEGCgQmJJxIceLBixgratzIMSEGBQEAHJDYkSLGkwUnYhAAAICDlg9KalQAgMEFCBUABMAgM0OBn0CDCh0KFKXRCAaSKl3KtKlSihgWsERAsudEmgASWGgpgKfVDAMAIGgooWXVnhgCJGC5NubXtxuPyp1rMCAAOw==",
    "KR": b"R0lGODdhGAASAIUAAP////vx8vHx8e/z+e/v7/jk5uLi4t/o89/f3/XX2s/c7c/Pz87Ozr+/v+mkqa+vr3+jz+aXneaWnN99hJ+fn5mZmpeXmJGRkY+Pj42NjYmJiX9/gHV1dm9vcE+AvT91t0twrtRPWs0uOsBOX2dnaI42Wl9fYFpaW8EwQLQxR6YzTVdXWFBQUU9PUE1NTk0+ekxMTUVFRkBAQT8/QDs7PBpEkzk5Og1GmS8vMABHoAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIyAABCBxIsKDBgwMhoBDBsMSNGiokICRIYOJABAhlmOiAoyKABBEcJBBIwAaHCzIKItgwY0UDAAM+5JiZw8MAAAxg4NjgkSAGEy8nPuiA4SACDB0EjmDIVMQEgUR7HlRAs2qOAhYRuGixgQJCpC1ICEAolSxCBDNkdEVIoQOLEwYKLugwg8XLACGaPsUZYydGgxUPNG2K1WLCFylQvKB5Q+JEAkgFyrQKAiqGsgBmaMjQUaACCBAUkKRhoUKLg0gfWGyr2rBrggEBADs=",
    "KW": b"R0lGODdhGAASAIMAAP///wDZQQDLPQCVLQBEFfMYMOMXLacRIksIEA8CBAAOBQAAAQAAAAAAAAAAAAAAACwAAAAAGAASAEAIaQAJCAhAsKDBgwgDLFjIkCGAhxAjSlyQ4ECBixgzatzYcKHAhCAVdqRocaPJAgw/hgw50qHElxBbLoRJs2HFkzhRKhiwsmfDnT0TtgQalKDMBTRhHk36cinTiCMRGMjJcaFUqievYsUZEAA7",
    "KY": b"R0lGODdhGAASAIcAAO3i6ezi6PTS19/j7Nfc58zZ6N3V4M3V49LR29DPxNbK19HJfuDG0dvAycrAqsjFhs3HdcbBdcK6gqu/18G+f5ytmry9dMDAc7G2ceqlsOeXpOaWo7udZrOrmq+phLicgaGmuKyjk62ijK2WcZCevYueqoagqoCQtIGcq4GaiXeReHiRU+OIl+OHlriOYuB4idlzhcR5XqmDk6N/fZqDoqaFYYmAo4iBhYeBhJh8gY14m5V8gJJ6fJhzj3eKt3uGqXCCqoOKe3CNg1uBpV2AgVd+l0t5oUh6eVp8PE50VNlyhdxqfdxpfMRuXKhvQaBmPYtqlJRjeHZxhI5wQ5ZnP4tpQdlab9RWbLtUaaxXPalUOLhEWJ1edZ5ZOYJPd509OJQzP8gQLnVwhnNugVlikWBcgEFZjzVlQjlnKjxpKCJaPBVtOhxcOQNZMlVRfUpViUJChUE+fDFLhT4+fgNXMz4pdCsrfCoqfSoqfCgofScnfCcneyMjeCEheBwcdgEhaRoadhoadBQUcQ8PcA0NbwwMbQcHawYGagUFagUFaQEBZwAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/gCXGJDz50SYMCf+mIGxYZHDhxAdZlDypuDBhGYAvHCIBwyVJ1mcYAkUsaTJkwdTqkz58EgSNWeCnDxZZ0aNDgWQrJjwwUUUQX/IXNFA4CADJgDM/IEIKM6YPBAVBnjB4OCADTAqOizUQ0YOHjugJJppcg8RNEWEpEEhiGzEMmIkWHiw4IIHKW4W0bAiAIhBhDb4knC7iIVhwwcPG36oKMQIDiIGPWxBmfLBypQfzlnThg4bQg9PCGCi4+8J0aQd2vlSZUoXLVtIEn54B0GCBgocHPAze5GiQ1xKqKhgIgUIL4hmw4kBgYIPI0N+YIjQhE/vRYb03MDRR9F1wgEBADs=",
    "KZ": b"R0lGODdhGAASAIUAAP/sLe/oN+DkP9DgSb/bU7LYWp7TZp7SZpfRapbRapDPbozOcIvOcYjNcoLMdoHLd4DLd3nKe3PHf3HHgHDHgWrFhGbEhmTEiGTEh2PDiGLDiWDDiljBjlfBj1bAj1C/k0y+lUq9l0i9mEC7nD+7nT26njC3pi62piCzrx+zrxCvuACrwgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIqgBXCBxIsKBBghAMEDQB4YQGABABeEihwIRBBQ4Oajw4AoNGDiFAdNi4osEBFAVVqByhAsUIlAcZLCBJcwWECRYJlhARMYCIExo/MCCogsKHFBM6gOCAguFBBQVqklQQQepGqFY1IjhpEIMFAgRAXNgo1CCKBxEBZIB5UeHADwNOXKggQICECyMEjDB4M6fADyZMUDBBYoOJD2wJdtTocoOCDxsZJMhK2WpAADs=",
    "LA": b"R0lGODdhGAASAIMAAP///9DX48/W4sDK2b/J2YCUtH+TsxA2cgAoaGcdR84RJgAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIagAVCBxIsKDBgQgSKkw4AIDDhwMWLjxIsWKCixgzatyIUeLCAwUGDChwwKPCiigLmkRwQMBDAAJKrjRZ4KXDAitT6tzJs+fBmQcMECBgQOZMjzVt4jwqsaHNiEw/BngZwKhEjliz+tzaMyAAOw==",
    "LB": b"R0lGODdhGAASAIUAAP///+/59PqytvqytN/06c/u3r/p06/jyJDZs4/YsoTTq3/Tp3HOnHHLm2/OnGDIkl/IkWjGlWPDkGLGkWDFjlzEjFnDi1XDi07Ag0u9gEq7gUa/gEW/fz+9e0W6f0G5ezS4cy+4cDO1dDa0dS61bi60byOzaSOyaCCzZuWxrdGwpdGwpL+wnayvljCwcCOvaSCwZRuvYhOuXxOuXhCtWwurWAOpUwKoUgCoUO4WHwAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIkABzCBxIsKDBgQASKkwYwMIIFx9mxHiwcOHBixgHaNzIccCKFB1DVlwYAEIHHAtGWsTIkqBKhQ0qiCiR8qXKAyFoUJBwogaGDQdUthxKtKjRgzYBEDCBAkGApCoDTIigwUMGBU+hLnRwQcYLGCBIcCCgNWEBCA4Y3LCRwIADCCoFyJ07t4VcFi1U0N17tK/RgAA7",
    "LC": b"R0lGODdhGAASAIUAANjz/9zp79Pm78Xt/7zq/9bc397lr9fjr83Ths/Pz6jk/5/h/4zb/4LY/3jV/2/S/2XP///OAL+/v8K9X8euR7KoR+/BAZ+fn6yhQM+nAZ+AAW9vcGlmWl9fYHBbAWBOAUBAQUA0ATAwMTAnASAgISAaARAQERANAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjAAhCBxIsKDBgwUDmECBwoQAhAcRYJhIEUOFCRMQQDzI4MIFBxsPKuCQIYLJCBk4KAh5cMEClggfJGBY4AFMggNIhDA5QsSAmwwonBwagQKDmwNtIj0oAMDSggNEgCDwVKCCDgw3vFzaEYWHDyguNED6QEIJCyYtnJCglGUADUQjaAgA80DcoQaqsgwIADs=",
    "LI": b"R0lGODdhGAASAIUAAL2fMrWcM62RL6aNMI6AOpd9K4l3LId8KXxwNHxyJ3VpOHNpO21pSWhpS3BqKW9mN2FVMj5KS0NJR0VGNC1DWyxBXR8+bxA2bBA1dywsIxAzZgArfwArfgArfQAreQArdAArcgArbSYnHx4eF84RJgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIZgA3CBxIsKDBgwgTDiTBsKHDhxAbDqxA4ICDBAYYKCQYsaNHgh5ARAjxYeNBDhIyjBAxAYNJgR5jypwJsWAHDR1eGryw4AECCAoo6BxoAcCAAgEENBhKkEOHnENpSp1KtarVqx0DAgA7",
    "LK": b"R0lGODdhGAASAIYAAP+3AP62APy1AfuzAPmzAfqyAPaxAfOvAfKvAfStAu+rAeynA+qlA+WlAeKgBOGdBeCdBOGaBtyaBdibAf+JANqZBdmWBteVBsqLCMuKCNCIC9CHC9CHCcZ1EcZrFf9bALqBB7p8C8V6ELeAB7d7CbR+CbR9B8V0EcVrFb5wErBvELRqE79jEb9iEZxnDp5jE5tfEpVeFI1jD79aEZldEJ5aFJddDodaEqVZFKNYFKNXE6FZFaFYFZ9XE55XFYVZD5hWE5RUFY9REqJFH5RBHpI/HI8/HZQzJJQyJJAqJ40gKYY/Hoc8HIsxI4YwI4wgKYsgKYogKYkgKYggKYYgKYUgKYMgKYMgKIQfKIMfJ4EfJ34fJ30dJXwfJ3kfJ3keJwBWQQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI5gABCBwoMEABgggHDhAIpuGMDx8oeFDyBEiNFxMOjOAQ4cEVJUoYNmwBkcKJFFBAqlypJImGhQ3BPIw4EeQTlixFyixZc0oUJheaSAkSIgMWkDpnUkAxRArOlUeQJOUJEocPDAYUgHBBwoYRpABiKq0Zo4QDAAQsVBCQIAtYsVSf4tTJomQHESnlttwA02FcvSqn0gSppQeVLk685CiSN2RYv4OV6NhhogGCGzCE0PjyFrJEJVB+yFiQkEvnnYOfqFhCBAIPKSskMNhyeuxKKVRAUrFSJfBj1EubAo6acGCAhcUJLgwIADs=",
    "LR": b"R0lGODdhGAASAIQAAP///+/v9d/f6+jCx/LAwPK/v7+/2OWAgOV/f9hAQNg/P8R3h4CAs3BwqcZTXmBgn1BQlkBAjM8QEMwAAMkwNhAQcAAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjAAtCBwokMKEgwgTKjTAsCHDAQUiSpxIUYLFixgzarwoMAIAAA8KKhyZ8KPJkyhTnhwIIaRAAypjCqxA0MKCAzhz6txJsqdPBUCDCh1KNChBmgIdFF1qAYIBAQEMhHSQoKrVq1gFNmCw9WVMlTUHGvSpkIDZs2jTqj2LoK3bt3DjuiVLF+HXuyjr1g0IADs=",
    "LS": b"R0lGODdhGAASAIUAAP////7+/vz8/PX19fLy8uzs7Ovr69ra2tfX14DKocPDw7e3t7Ozs6enp37GnnS2kgCVQ3+Pz1yRdIqKioeHh4GBgYCAgG15r2x3rHBwcG5ubmRkZGBgYFBQUEtLS0BAQAAgnxAQEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIeQBBCBxIsKDBgQASKlxIwIOHAQsjAoBAsaLFixgrHtzIMYHHjx8dPJAg4YEDkCg5qiwocaEBCxUKtJy5UEEIESJCMKCZsafPlUCDAo1AtKjRCBguHF1KEwCCCRQONG26AGeDAFMlCtjQgUOGDxoEzPRJtqzZs2grBgQAOw==",
    "LT": b"R0lGODdhGAASAIEAAP25EwBqRMEnLQAAACwAAAAAGAASAEAIQwABCBxIsKDBgQESKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "LU": b"R0lGODdhGAASAIEAAP///wCh3u0pOQAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQASKlzIsKHCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "LV": b"R0lGODdhGAASAIEAAP///+XHzOXGy5geMiwAAAAAGAASAEAIPgAHCBxIsKDBgQASKlzIsKHCgxAjSpxIsaLFixgLBtjIsaPHjxwzihxJsuQAAShTqlzJMqXDlzBNypxJU2BAADs=",
    "LY": b"R0lGODdhGAASAIMAAMDAwL+/v6CgoJ+fnyOeRpCQkGBgYV9fYBJPJDAwMSAgIRAQEecAE3QACgAAAQAAACwAAAAAGAASAEAIZgAZCBxIsKDBgQ4SKlSYoEBCBQEcLlRIoKLFixgzWmzAsaPHjyA7ThxJcuTBkyhLMkygsmVCAQccLFCgUqPNmyhz6txp0KVPlwMMyKT5c2HDhwAkFl3pEoHTp1CjSn16s6rVqxkDAgA7",
    "MA": b"R0lGODdhGAASAIQAAMEnLbcsL7grL7QsLq8uL68tLq0uMKkwL6kvL4w5L4o5MIQ7MIE8MHhAMXc/MGlEMmhEMlNMMlNLMUxNMktNMkdOMkdOMQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIQwABCBxIsKDBgwUNSJhAIQIBhBAjSpxIsaLFiwgRHMBIkEEDBws4ihxJsqTFAAUgPCggQKQCCxUSjBwgkKbJmzghBgQAOw==",
    "MC": b"R0lGODdhGAASAIEAAP////MYMAAAAAAAACwAAAAAGAASAEAINgADCBxIsKDBgwgTDgTAsKHDhxAbKpy4MKJFixQzakx4saPHjxA3ihxJsuREkChTqlzJsqXFgAA7",
    "MD": b"R0lGODdhGAASAIYAAO7uAOvrAP/eAP7dAP3cAPzbAPrZAPnYAPjXAPfWAOjOAOfFCOPCDOG/CN+/DOq+AOm9BNu6D9OyE8+vD8+tFsmqD7azSq2qTsykFMGfGsOeHdSaDMGdHb+bLaCdY56cWbecGLubHq2JKPGHAPJ8AO91AOt+ALiDK7eFJqV/LqN7N6F/OexzAOtrAOFjD9hjAOZfBMxdF7ZoHMpcF6lcH6NcH+1bAO1XAOBZD+dVBOpNAM1WDdJNF6tRIZaReZqLcY5/fZ15OJZ2QI5wgph1O49wL49vhIxpMotpMoppMolnMYdmMYNiMYJiMYNhMH9wi2hwJ2dzJmWFFX9tjnJsvXpqpnNmuYBiMCVuLzFkPTxZTUdRWEVNZgBrOwBYWeZMAM9IG+w9AK9CIqdFI6NEIqFDI55CI0lLXklLXElLWx86egA9iAA9hwAxnAAxmwAxmgAxmQAxmOcoC+YnC+QoC+QnC94hEN0hENwhENshENUnE9QhENIhELspFgAAAAAAACwAAAAAGAASAEAI6gDbCBwoUIDBgwbtKFyokGAbNl20IKGjo0WJL3WO1NjBsKHDgggPdlz4sQ0XIg0enFCRYEEQMXlGfnyzRUoOCCuEbIABYkzMjiXbDBhQYMDBASM9EnSDpskMHDzAuIjBxMxPhh/XYIlSxccFD1SsJJGBR+bMAQgQOJBwwAABPHfMfgwpMmnJOBEMKMBAwSgDPXYdwknjpMIADhoGTLhS5ipJh27OLJEThsQIG3OUkOEjd6AXLEiGAAkA4IeRIzT2dBb4JgsUFFM+WHjSoUgPx0oHvlHD4kUGESlC3DDRB7edoHQTBp6bPKmdgAA7",
    "ME": b"R0lGODdhGAASAIYAANOuO82fN8ycNsuZNcuYNcuXNMqXNcmUNcqRM8iSM8iQM8iQMsiPMseNM8mMMcmLMseLMsqKMcmJMMmDL7iPNrqMN6+NQsaALr2BNa+LPcR8Lbp3NMR2LMJ0LMNxKqCJPZWEQ6CARZ13Q5d5S5CBUo5xTXVxXVdnbsVmJsViJcdhJcVdJMVZIsVXIsZUIcNUIsRQIMVMH8VHHcBGHcVCHMFBHMQ5Ga45JsI2GMMwF8QqFcInGMInFK4pIsMhEsMaEMQVDsMKC8QDCAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIsAABCBxIsKBBgkISKpyQgMAIEydKEGAwQaFCgRYzatyIUSMQITo6eNAh5KPGjhkdoODRQIGPFxhynASwsSZHmhlXINjxwAWLBzsQqJipUUaKBRlAfKiwAEUQojZrzLApBCVVm1Y19uhBNasQGjZ+4LigAccPGzSgWpQgIAIPCBB4RAggQa1CDgMMkBARwsKBATHsJuThQ0cBChQK6NhwQ3DCwC0GDICBFefVygczZw4IADs=",
    "MF": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "MG": b"R0lGODdhGAASAIEAAP///wB+Ovw9MgAAACwAAAAAGAASAEAITQABCBwoUIDBgwgTCiBIUKHDgwwHBphIsaLFABELPnSYEcDFjxQ7buSYcaTCjiBBokx5UaRJhC5fGowpk+bLlSwr4sw5cSdPnzmBsgwIADs=",
    "MH": b"R0lGODdhGAASAIUAAP////T1+PP1+fP1+PL0+ers8efr8+bq8+Lk6tvg7trg7dvc4tjb49jX187W6NXV2cLM4tLLw87JxtHHudO/odm7iM+5mczEu8vAsLbB3LXB3Kq31+OzYuKuV920cdOvdNquZsqyj6iyzNepXM2jYcashrKqpp2t0ZGiy5Ciy8KeZbiZaq2Ub6OOdJaMhYyHio6EfYWYxXmOwIKKpWyDuoR/gm90i2VvkGB5tFRvrltqlVBlmUhkqUZfnjtaowAAACwAAAAAGAASAEAI3AB9CBxIsKBBHz1aCOQhwwGAhwZQ5EjYAYSEhwAMxBjYw4UEBzQOijSYg8aJBAAUQKCRw+CNER06WCgAwOAMEiFoOtg4siCPkjl49PRRI2YHgSg0EMCYMgUOgTtUxJwwAKMAgjhoyGD5osOHBRB5ityxAsMAkEN7Pk3rQweJowJLnoiBIkbLgz1WxOQQQSCOFAcwEtiAQ+hAGDE9NMDoNwZTAidC+rABswICjAZOGPaBI0YGCBtOyNAhlUKAsD150OjBosMF1GxhgHgAAC3bySUY2L7tw4SItbwJBgQAOw==",
    "MK": b"R0lGODdhGAASAIUAAP/mAPzYAPzXAPvSAPnPAPnLAPnKAPnJAPa7APa6APOtAPOsAPOrAPOqAPOpAPGfAPCeAO6QAO6PAOuCAOuBAOdrAOdqAOZnAOZmAOVlAOVkAOReAONdAONXAOJTAOFRAN06AN05ANw5ANs5ANszANsyANsxANoxANosANcdANQPANIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI8gA7BAAgAMWKgwczAACQAeFBFAIABOiwsCKABBA4VLBoYQOEBBYXrkABMoBBhCAWgnCIYmCCkywRJFBxMEKEgyoSIIDp0KEKCQhoevCwQgUCCTR74oxAkKdIhBABREiq9GAHBycuXDDRoEPVFQomZACRwqEIAgsLrESYAkSGCQocdhAQFGGCBAhVGBDgNWZThykBrH0YcWdPgTMRIkCQ98DEr0sTf/hQNMFUpQsoaAhRFuGIAQsJiHCYIoQGCgtCAkDwQCPHDQ8QqP7aoQEJDBhKMOgL+aHOpDZxyuSZV4JEpwBYDkRqNaLJngoZ9mxJsENAADs=",
    "ML": b"R0lGODdhGAASAIEAAP//AACaAP8AAAAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "MM": b"R0lGODdhGAASAIQAAP////7ywP7hcP7RIP7LAPzk59nw2cDnwJ/bn5rYmZnYmZfXloDOf2bFZlrAWkG3QDSyM/OGkPF5hO5RXus2RuooOQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgwAJCBxIsKDBgRASKnRgAIDDhw4NOFCosILFixgzarx4kKAAAR0HbqxAwaGECA4pjAzJsiDFlxAeOHwAsybMBRAX2IQwUoLKixQkrGxJtOWAAUVDBgjQ8uUDBQwaNEDgEIFUBgpo7lSYAKLDBFtrHoB4YGfPAhMsTiggdKTbt3DjZgwIADs=",
    "MN": b"R0lGODdhGAASAIQAAP/ZAPrCB/nCB/atDfWsDfCOFe6IFu2CGO2BGOyBGOx9Gex8Gep2HOhpH+hmIABms+dlIOZgIuVaI+RXJONPJuFDKdwsL9snMdogMgAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIiwAxCBwo8IHBgwYJKlxQoUCBCgswIESosKLCiQctElSgYCDGhBoBRBgQIAIAiR81avz4QCWGCgAAVCiYMqSEAwwknGSpEoAEAwZ0osTosiJPlxVm0iSq8sKCBReWTnQ5AQGCCVIp2oQAQehRiwAaCCDQYGdNsA4SGHBglqlFChYEWqAwdGpRgl8VBgQAOw==",
    "MO": b"R0lGODdhGAASAIQAAP////H39d/u6tDm4cDd15DEuY/DuH+7rnCzpWCrm1+qmn6lOlCikECahj+OTDCJUSCJciCDVRCAaBB+WgB4XgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdAApCBxIsKDBgwQbMEgAAEACBg0QSpxIcWAECgsWUHhQsSCDAyBDMuhIsuIDBxQYFCgQ0QHHjhAINBwwoCEBCCVz6tw5YcJOgS8FoizZkwJDhxSKdmTQUEAAAAIajuwoQYEBBAsRGFAgISeEjwcY4PxJVmdAADs=",
    "MP": b"R0lGODdhGAASAIcAAP////7+/v39/fz8/PLy8u7u7urr7efm5+Xk5dzh5s/Y29rVv9XLu8XLzc7JvNnElNHDlsPW47PN3sLJzrbDy7HD0NC5msq8pMW6sMq4jMa3qMaylcW1i7u9ura+ub66nrW/xbG5ray0u7Ozu7Wzh6qzpJ2ywpWzyJCzztepb8WvnLyvksSfm8udhMyeb7msk7qmj6alprqXt6mhg5Opr5qnmJipl5uolIyovIepwZilz5qkqYehnpSSlH+rx36pxneszoKow4Skr3GcvXeUioOVfWqavWaexGadwmWcwmWZvmmRxF2RwlaTu0uSv6uGrruCb8WLZcOLXMOJSLSCWrp+V613g6p8XapzWLt5ScB2Q6WQdI+Nj46MjoyKjKB7pZ59R4iNhYuJi4mHiYWPi2uCwWl/vIOCg4KAgoF/gWl/ZGaAU4B+gHx6fHV5f2l9XGh5h2R4iWJ7jlKPu0+PvFiKu0uPv0uMuUuLukOLvEKLvEGJuUmGsEKIuWCFrFmCo2B3iEt3lT2CuUN+tDyEtDuEtTp6qDt1nDeBti9/si6Duyh/tyN/uSN/uB98uR53sipyoipyoRN7uBJ4tBF3txB2txB1twFyvAFyuwJytjpxlwJxtQBxvABxuwBxugBxuZ5rP4prVnFpQm5wTTlukixwnCpwoBJwsBBuqRBvpAlurQFwuAJvtABwugBwuQBwtwBwtQBvuABvtwButwButABuswBttQBtsQBsswBrsgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wA5CRxIkBOmgggJdlrCgoYnRxEEBAgwQIKlVTes/OiUsOCnSJAOneqYUM8TLQ/maIoDqJSRD1JGMCLJiZAKB4VQnfHiRc4jJBcw2KHJqZMkHlSgYBF1JYqQRUQFtdiSSqCpCSJUCUw0SkajjnzWNKjFKZcBBAUSzOJkq8ObPhw7trqzYQYbnm04vMBDlKCnTHvqDMqzqa/AS0y+TEkBoQQREi6yrEBEU1YIUDsmuQoUowepTpRqhNIRK+GnMlVs0DoCBAeBA0GAJIFFBgydhJ38hMnxiRMuBQEAVCj9CoUaM3EL3iqiQYknJyC4dKGgyJMPGB5YkfQ0JAMDE2m8iBiBc2KBhSaeDFv6g2aMGDeGKiU3PDA9zYAAOw==",
    "MQ": b"R0lGODdhGAASAIMAAACmUA+dTS2LSFpxP5VONMI0LOAiJjAfHyMfHu8ZI+MaI8kbIqMcInAdIEoeHwAAACwAAAAAGAASAEAIbAAJBABAsKDBgwgBJFjIsKGBAQkPJljgAIHFixgzamyYoICAiCA5JlDQQKPJiwsfglypUGQCgSwLulxI8WTGhgwO2LTZ8WPMiA1h/jQoUuXQli49/py5kOROizNzPkXZsOZUjE1LXtUodavJgAA7",
    "MR": b"R0lGODdhGAASAIQAAP/EAOC4B9CyCs+xCrClEJ+fFJCZF4CTGnCNHWCHIFCBI0B7JzB0KiBuLRBoMABiM80qPpo4PJk4PAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhAAhCBxIsKDBgQ8SKiTQQKHDBw0IPHxwsKLFiQ8VKMDI0aGDAwEAAAhwwAHHCChTqlzJMuXEBQ4DBHAIs6NCAQMY0BwgwKZPmxaDFvxJ9KHJhAZEGlB41GYChQ0cOGiYEMHPBAOaMh3w9KcDAQAGFCgwAIAArUWJSljLtq3bt2yFyoUQEAA7",
    "MS": b"R0lGODdhGAASAIYAAO3i6ezi6N/j7Nfc593V4PTS1+DG0eqlsJCeveeXpOaWo4CQtOOIl+OHllCns0yepGCbfzyQrUSOrC6iui6huS2etSOSlACivQChvAChuwCguwCfugCeuQCduACctuB4idlzhdlyhdxqfZqDoomAo414m312a3d2a3R6fXCCqmF2iV5vhH9tWIdtPXFtWNxpfNlab9RWbK9ZCKJACKI9CH9lHIRhMHxXNnZXLnxWNZVKHqE9CFmAaVB/bTt/djp+oCmFmjB2Z11uhFlikUJtGzlyFwB5jgB/ZQB/SB92Jx9zHRxvNhBxSRBaZUpViUFZjz9WijFLhTBKgjpOUTBLTSE8eREvcgEhaQEhaAEhZwEhZcgQLgEgZgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI1QBFEIhyZcGWLQuuPAGh4IrDhxAdHgjhpODBhE8AfHAYIcOFBz2OYPDAJaLJkycPqlyp0uEPChMmAIFZQQpKlCt0zKjRgoWVh0NiJBhw0MALAE9uRnwS4IOBgwIUgKjIMcMGB0F8cPAARWlEFTls4CCS5IaLLF7TOhwBo0AKgwhJtEWQloFduwfv2nWIpa/fvg4bCBZ8cLDgqkaaUJlygWvBAi9KwF2wAHKJqhc6MIGwtavaKxI0WOCxBMlWLZ+vVNFBQ0YRJTtMpH5YBcUJIbNz674SEAA7",
    "MT": b"R0lGODdhGAASAIUAAP////79/f78/P77+/37+/76+vz4+Pv3+Pb29vX19fT09PHx8e/v7+7r7PXh4/Pc3/LZ3PDW2e/U1vDT1u3S1e7R1O7Q0uzQ0+vP0+7N0erLzevKzunO0enN0efNz+jMz+fIy+bDyMXFxcO4ub63ubW1tcCxsrutsKmpqaenp6GhoZiYmJaWlouLi4mJiX9/f35+fs8UKwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIkAABCBxIUGCMgwgTHiSoIUGCDgQVSoxRsCKAiQoBCLCw4YQLFSNCZBhwESNCiwVNnhw4gQGDCxFVUnTQAEGJFi9YKFgQoaRKggEgQDgQ8yfKgTIpDgzw4IGBoiYJgkCQgANUjABoIkgB4wWKnT2TAiAgwYMJEStIfKBQwGfUgRVcYrg68ShSmXYN4s0rlq/MgAA7",
    "MU": b"R0lGODdhGAASAIIAAP/NAKu/GwCgTe4nN6clSRUfbQAAAAAAACwAAAAAGAASAEAIVgAHCBxIsKDBgQUSKlzIsKFCARAjSpxIMSKBixgzatyIEYDHjyBDivx4sKRJhyhTjlzJsqLLlyZjypxpMKXNmzgbstzJs6fIAECDCh1KNOjLo0iTUgwIADs=",
    "MV": b"R0lGODdhGAASAIQAAMDfzr/eza/WwYzEpn++nH69m3C2kE+mdy2VXS2UXAmDQQmCQQaBPwB+OmlHN50sNtIQNAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIZQAhCBxIsKDBgw4aKFQI4MDChw4OSpwo8YGDixgzZnwgMeHDjxApihTp8SGBAggUMFgYEeFHAwFANmg5sqbNmzg7ypRJs2BJhQYE8NT5sOFQly8HJFiwUmFPghY1Sr3IMadVnAEBADs=",
    "MW": b"R0lGODdhGAASAIQAACGHO/MVCfQUCOMUCZgOBpcOBokMBnoLBWsKBVwIBEwHBEAGAz0GAy4EAyoEAx8DAhcCAhACAhACAQgBAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIggApCBw4MEKCBAoYPCDIUIDDhxAjSnwIoKLFixgzWmTI4EADBgMCiAww4EEDAw0YalzJkiGFBgQOKByY4MCBhQ0n6tzJs6dDlkAxuqQQAUHMBAYOGEAQYahLAwlMFhgwoMCDBzWdDnSwgAKEq2AfSJjwAEJOn2jTql0btK3bt3A1BgQAOw==",
    "MX": b"R0lGODdhGAASAIUAAP///////v///P//+v/9/fn58f/u7uzt1+/sz+fr2e/m2url4+jnzeHlzPDdvurUtd3QydDTu9DRq7nYr8bMscW/tKXIr9mXf5C2hb6RYquTiYyMiqd7Xap7UJp7bYB/f5BpUIxrUABoR4VaT39XPmU/KM4RJgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgwBFCBwoEIDBgwZNKFyokCBBAAoudAgBogIAhgwdDkSIEONCjQU5JvRoAqQIkSM9mkR5keRKAAUecICQEuNKBBMwfLDAoKVKkCxJlgSKUuhLkUaJAiDQ0SVQAw4ykCixwKdNkAMabPAwQoMEAUk1GjwQgUKCAFYzKuUY1mFQp2KLkgwIADs=",
    "MY": b"R0lGODdhGAASAIQAAP////K/v//MAPDABuCzDc+lFMCZGuiQkOV/f7CNIJBzLYBmM39mM9hAQG9ZOtg/P08/R88QEMwAAJsMJkAzTTAnUyAaWRANYAAAZgAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIogAxCBxIUKCEgwgTHiRIoUJBDAojSnhAsaLFixgrYrBAQOAFBgIKUBAIoKTJkyUPqFzJsqXLlQMdKKBwoWCDmzhz3hRIwIJACgkW1MSAoKjRo0UnKF3KVGmEp1CjPg1AtarVq1irPnyY9apABQs8NhyY8SIGCgY8KhAwYCQGqXAjCKxgAMJGDEMxvGy5tSDKvwCQCh4sWKLhwzoTK04MuLHjgAA7",
    "MZ": b"R0lGODdhGAASAIUAAP/cVf/KAP+9AP+wAP+kAPCeMOupP6GhoU65TgCaAOiYP/+LAP+JNc5xKv9ZAP9YAMttALOJco12M4p3TnlsQ2tra1BqAE5OT/9LAKRGM586AI9EABCQACCHADB9AP8zAP8mAP0mAPsmAP4NAP8MAP8KBPYKBO8KAM8dALAjI4sgCoAdAJUJClk2ABQUFf8AAP4AAP0AAPsAAPkAAPAAAe8AAesAAOcAAOQAAMAAAb8AAbUAAJ8AAEAAARAAAQAAASwAAAAAGAASAEAIsQA1cEhAsKDBgwgTvHghosUECgUcLKzR44fFixgtvgBBIIDHjyBDilxIEkWHhCgJkiRZggGAlzBjygSw8ISFlDgVLoQR40OMGSxcCB1KtOhCHCoMKGhw40UOHxmjaiT5QKTVkSg85MS5csPWhCsXmpCAoKzZs2gRkNyxAgIPGy90QJWacaGMDBUORIixkEZFuhdJhhjx4sOLFBcSK17MOCyIAVcjLySxILLlABgEXL4cEAA7",
    "NA": b"R0lGODdhGAASAIUAAO/l6ePc4+zW2czX58zYs//nAPLeC9jT3unHyvG/v+e6s+2vr8DN4bPE3JzQgKe61pqw0KOqSqGpTJylUJeiVJWhVo/KcFGtII2myjihAOaQkOOAgN9wcN9vb3STv5KeWZKfWHWMb2mDeWiJuWWDl1t/s1x7g09zjkJrp0NqmDZiothQUNVAQNEwMM4gIM4fH8oQEMcAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrwBVCBxIsKBAFBAWuIjBsGCJAxsYSpzYgcCFDBgzTIxR8WLGjyAzEjRRoUCBDydUoGCgAcZGiR0ArHgJ02LIjwVFgAAhoiCKBwtcbiyYIoQJEgMi0uRoU+CIAByWMvUIcmnHmyENpjA48OnMiQRTUDBgQAJBDwJYLA07YUKECSowpF36QoEDrhAQtKCrwILIgxASLKRZ1y9IFA2C8jV8U+jLwlg/Pu4bOaREyJVvBgQAOw==",
    "NC": b"R0lGODdhGAASAIUAAPrmAPnlAPHdAPDcAOrXAerXAOnWAc6+Acu6Acu6ANWsCcqTDoumEpiXJZyXGpiWJI2PLpyPAZeLAYqlEoqNLXxyAXtyAUCKJT+KJhCVPQCVQwCSQgCRQgCNQO1BNctsHcxkIMtjIOhANOA+Mt89MmphAWlhAWBZAVNMAU9lXENdZVJMAU1HARA+nEZAASw1BywuBBAOAQA1rQA0qQA0qAAyowAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIwgBlCBxIsKDBgR48kFAAoGEACxUaNlQwIqFFixoyatzIsaNGgi0eCAAg4QSAARRaHByokQMDiRIkSGSwwWPGgzNq1JixsqDFDyMBEFhxokDDASAuKk0oYoFEAy5cGG24QMTShBw5YHgBA8aLCzVt3uxJtieNFBAcOICggmdZgTQawDwgkYLbg0ydNkSAAkUCiVWvWlwoMYCJEhIBUBRsMcSAvSxY/D0ZgvHGDAwGRLARI8KACRnE2tzQoUNY0ahTZwwIADs=",
    "NE": b"R0lGODdhGAASAIMAAP////307/Gzk/Gzkg2wK++pg++oguJdFuFcFeBSBgAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXgATCBxIsKDBgQASKlRogOCAhRAJSJxIsaLFiQczarzIsaPGjwUhQgxQQEAAkShFBkAgEMHJlB1jVgRJs6bNmwdTAghwQOCBlzpRNhz4MGjKAAMGAEUps6nTp1AvBgQAOw==",
    "NF": b"R0lGODdhGAASAIYAAP////7+/v39/fz8/Pr6+vj4+Pb29vX19fPz8+717evy6uXs5OPq4t7r29/m3tjl1cbawrnZscrXx7/Yub/Tu7rTtLjYsLnTs7bWr7TOrqTDnZvBkqC6nJ21mZS2i427g4a4fIKzfH+tfIOsfomqgICpfn+qf2WTVmmOWXiKa2CHUmCDUl+IVFyJS1uJSlWJR1CKPFCHP0+MPUOFLzWDH1GCPxmCAFWBSVx9UVOAQFB7PkV/MEJ7MDZ/IDZ+IDZ2ICh/ECh+ECh9ECh6ECd4Dyh1EAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrQBtCBxoIwKAgwgPRiDIkKHBDD1W/AAiQsDChhgNJkR4EaPDgwM6cCCg0GNDCxtmyBAyhMYJDxhMfjwoQABHmQQNDjCBg4iGAAA64owwgEQNICyA5DggVKZGABNA3MQp8OnGpiY1BkAAYSpVjQ50pGBQkmpBAAVaqLgR40FQs2cluHjBA8aIAFg9RlhQwseOIkFQUMibUUGFCx9CFDBQgHDDpwkaAH1r1mrCvAEBADs=",
    "NG": b"R0lGODdhGAASAIEAAP///wCHUwAAAAAAACwAAAAAGAASAEAIRAADCBwoEIDBgwYJKlwYACFChhAbOkwYceFEihUJXgSQUeHGjhovghz4caTEiSZPOkxZcmRLkC87xsw4s2LNiDch3gwIADs=",
    "NI": b"R0lGODdhGAASAIMAAP////v9+/v8/Pv57/jz3+Hx7fHov9zw7e7js8XTqsXQnqnIZZ/EZaqsg6WbeABnxiwAAAAAGAASAEAIUQAfCBxIsKDBgQASKlRIQICDBgEILJx4sKLFixgzatyYceLEAQM8ihw5AIEBAwhGJuTIsqXLlxhVEhhwoACAkCpVKljAIEHOnDNB5oRJtKjFgAA7",
    "NL": b"R0lGODdhGAASAIEAAP///yFGi64cKAAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQASKlzIsKHCABAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "NO": b"R0lGODdhGAASAIIAAP///7/I2PSHkI+fu/Ffa/Feau0pOQAmZCwAAAAAGAASAEAIdAANCBxIAMCBAwEIDFzI8KDDhxAjPmRooODBhBQzMrSIUKHGjxwxftQY0uPIAihTCjCIUEDKlzADyJwp8+AAmjhpUiw5kiRLkT03/jQZlODQoACSKk16canTpRKjSiVAterKiwKqat2682jRhTy/Gr1IVGNAADs=",
    "NP": b"R0lGODdhGAASAIYAAP////zw8Pvv7/ng4PXPz/LAwPK/v++wsOmQkOaAgONwcONvb+BgYNpAQNcwMNYwMdQgINEQEM4AAM0AAcQABcIABsAAB74ACL0ACLwACbsACboACrkAC7IADqkAEp8AF5YAG5UAHIQAJHgAKncAK3cAKmwAMWoAMGcAMlYAO1EAPlAAPk0AP0sAQEoAQEkAQUgAQkgAQUYAQ0MARUIARDYASjUASzIATDEATi0ATisAUSoAUCgAVAAAbAAAaAAAZwAAZgAAZQAAZAAAYwAAYgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAItABr8ChCsKDBgwiLjJAg4UGGEBAjhkBxI2HBhQwzauSwwuJFjRRK5PCYcEQCACgLSLgQg+TBhRlO2HBpcQQDBAAGKGA4QcQMIDQXRoAQoYIMmi8jHMjZIKOGFkhHgKAhBGnJjB9cELH6EcICCAw9vPBhdQSEAQACMNDYIcUOlxglZMDxI4hdu0N6kBwRwYAAAw4swOCqECdKAhEkYIAaVQKEBg40StjAgqYKEpgzayZhQgfJgAA7",
    "NR": b"R0lGODdhGAASAIMAAP///+/x9t/j7dDW5M/V5LC60qCsyY+dwMCOJr+OJlBnnUBZlDBLiyA9ghAveQAhcCwAAAAAGAASAEAIVQAfCBxIsKDBgQkSKlzIsKHCgxAjSpxocAEBAAAEKKDIsaNHjgtCLvg4sAEDAwUUOCDJsqXLlx8RyJxJs6bNmSUPBAhwgAFLBwIwDlj58wEDojA/BgQAOw==",
    "NU": b"R0lGODdhGAASAIUAAO3i6ezi6N/j7P7dAPTS19fc593V4ODG0d/GDeqlsPfDBueXpJCevc+6FOaWo+aSg4CQtOOIl+OHluN3F+B4iZqDoo14m4mAo3CCqtlzhdlyhbh1jrh0jdxqfdxpfNlab9RWbMsdK8gQLllikUFZj0pViUpQTTtEUjFLhW4mRwEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjAA7GEChAoIIERBUkMjgYIDDhxAdJtBQomCIEAlJAKAQsaPHjyAHiAihIEQKBA1SkAwhIqTLlw9VjACxoMDFAx4AkFDxUmEACgcOCnCQoSLMo0iTOqzwgQAGCBMmQLjQlMHLCFgjbDhxYkPWCC8lSHgggYMJExzGin0JgYAHC1Cltn2rtK7du3jzIg0IADs=",
    "NZ": b"R0lGODdhGAASAIUAAO3i6ezi6N/j7Nfc593V4PTS1+DG0eqlsJCeveeXpOaWo4CQtOOIl+OHlrSIpOB4idlzhdlyhbx4kJqDopaDp4mAo414m5J2nNxqfdxpfNlab9NneNRWbNFEWcFsg3ZnlnCCqmVkmWVjmUhjoWxfkllikVJfmkFZj0pViTFLhS5MlB8/jSo9hwAkfcgQLgEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAImAAxEEjxYoELFwtenICgoIXDhxAdHoiAouDBhCcAPHB4QUTEjyBDfjxIsiTJiCM2qBDJ8iGJiC9KcEgw4KCBDABOvGjZQmGABwYOClAAoWLIFR54Kl0KkcWKiBM0FABhEGEFqQh4Mti69SDXrR9DRGxAluzBsmQjrngKcUGBDBaqLnAL16EEChBXOGDKt6/fFh86mPhLWGlAADs=",
    "OM": b"R0lGODdhGAASAIUAAP////vLyviamfeWlPyVkveUkveSjveHh/p/f/l/f/h/f/d/f/aCf/Z/fwCQJfV9evR3cvJ0cPFkW/BfW/JYUfJXUfBWUPBVUHdfJ/FUUPBTUPBHRPA+N/A6N+8xKe8wKe8vKe8tKQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIewBBeOiggQOIAQASKlzIMGGIhxAjSpxI8SEGBxgzatyI8UODChQWfEDYsKTCiRc5qsyYIUECBAcykDRZsqLNmzhzRky5UmUIBhMiGAgxkybDDgIIKICwoYDRkh4kPLxg4UGAq1izar2qs6vXr2Ah8uy5ESVZnxLHnsUYEAA7",
    "PA": b"R0lGODdhGAASAIQAAP////zv7/rf39/f9PfPz8/P7/XAwMDA6vKvr7+/6q+v5O6QkO2Pj4CA1e1/f+ZfX+RPT09PxeRAQOFAQNwfH9sAANoPD9gAAD8/wC8vuhAQsAAAqwAAAAAAAAAAAAAAACwAAAAAGAASAEAIjwABCBxIUKCEgwgTHmzAsKFDhg4iSpwYcYPFixgtFtxYsECGDRkGDKxAsqRJkhlTbhgowMCEBQYCcBSooODJmxUKJgCwcyROkyozziQYFCNBBhAoyBy68adJggcOaDhQwKfTnAQjYIhA8CpJpgK9Vih6ESwAshoJItiIdqXAAA8uWFg7sC1BAgACLBVoF2xAADs=",
    "PC": b"R0lGODdhGAASAIUAAGDM3DC90SC4zhCzygCux1OYyiCOwQCnxQCZwACSvmCGx1B6wTyHwjB+vjR6vUBuuz1sujxruiSKwCyCvxiIvgCDuidwuQB2tgBvtABuswBqswBosjBiti5htS5gtCBWsAxisQBhrwBgsABdrgBcrwBcrgBarQBWrB9VrxBJqgBPqgBLqQBIqABFpwBEpwBCpwA/pgA9pQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIlABjCBxIsKDBgzE+oIiRQACBhwQSuIjxAKHFixgXWBiYwsNCjAMVHCQhAqRJkB4EDiBwYMPACCY/mKBwwYCEAgwaTHDwEWQKDjAyaMBw4qRRkx46eODAIYXRFAsYJlgx8MMHnzBDAAjwsILAFFcvgjUBsSwCFxUxQnD6wQEIExtMmFDxImYEpwJblBhxdCALFn0DBwQAOw==",
    "PE": b"R0lGODdhGAASAIEAAP///9kQIwAAAAAAACwAAAAAGAASAEAIRAADCBwoEIDBgwYJKlwYACFChhAbOkwYceFEihUJXgSQUeHGjhovghz4caTEiSZPOkxZcmRLkC87xsw4s2LNiDch3gwIADs=",
    "PF": b"R0lGODdhGAASAIUAAP///+/y+ODm8vvewfrWsfnOouPIufe+g/a2dbHC4KK22aG12PS0cvWuZfWtZPSlVfOeRu+aRe6hVO2hU5uu0IOeze6QiKWVrn6QwHyWwu6Ph+yNheqLg+GKbuCKbtuMXNeOZqyNjaaKo32Pv+aJhN2DYt19WM99ZtZ8Vs98Zdd1R3+DjFZ6u+V0bOBza6Nwd6FtdKVoaMhES+07O+k7O+g6Osk6QN4gEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjABvCBxIsKDBgQASKkzYwMSJEDFSlICwcOHBixg1aNzIUcMGDh1DVlwoQAELFgoEjFSIsWXBlQAGRJhAo4WECANgwkyAwYaICzJGJIDpsqjRo0gP6iTAwIUBBwV0wjzwAUWNGSBUIJA68oEHGCtWvOjwgGvFABUoLFiQoUIAmBbiyp0blwTdu0nzIg0IADs=",
    "PG": b"R0lGODdhGAASAIUAAN/f3//MAP/LAP/BAMDAwP+/AP+2AP+0AP+uAP+tAP+pAP+jAP+gAP+fAP+eAP+dAP+UAP+KAP97AP9xAP9mAP9cAP9YAP9VAICAgHBwcWBgYV9fYP9PAP9OAP9JAP9EAP9DAP86AP81AP8xAP8qAP8oAP8aAP8XAP8MAP8LAP8KAP8HAP8GAP8FAP8EAP8BAEBAQTAwMSAgIRAQEf8AAf8AAPYAAdEAAcsAAX4AAXcAATkAATUAAREAARAAAQAAASwAAAAAGAASAEAIvwB10KhBsKBBgy8OEvzBUAZDhjN++MBhsEUJCxdCFHzIsaPHhzts1OjIQyRCDgwCCAjggIXBjzB/CFTIcKJCgycGeGhBk+OGDTIHrlhwoEGAAAokTEi4sGFEhjE4lizo4mBHDBpi1qS4cepNgyJQ3OQ4UyELEAEiUDhhtaPNgiMeFDgaAMEHpiM5ZsDAsOSLFCpcWIBggEQCExsZEoABEcDTsgQ7VMD7Matbrj0fbmAc02tirTBzDMwLOmaPGwEBADs=",
    "PH": b"R0lGODdhGAASAIUAAP////788P754fzx8v720+/y+f7zxf7wtv3tp/ni5N/m9P3rmf3qmf3oiv3le/3ibv3ibfbT18/Z7vLEyb/N6fzWNPzWM/zRFu+1vOymrq/A4+mXoJ+03o+n2H+b0+aIk+BreF+CyNpNXUBqviBRsxBFrQA4qNQvQdEgNM4RJgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrgApkDBBsKDBgwhNAABgAMGFhxAWBFiI4ACHEgkVBtiAIoXHjyBDhlxIcqGGgRkRlgSAQACAAR86ihQpwEKAAiFS6iTZIAACAi0BKMipU+FCBhAsQGDgcuEEETM/Api4MALUqFEBCOiAsWhGrSQljPB6cGXQAh66FiWJAEKFB0xJUhibcuEBhw8dMKBaMYNMkST3/gyaAARWqSsBYDhxOKSACgEGGG48cwJjylgDAgA7",
    "PK": b"R0lGODdhGAASAIQAAP///+Dq4NLg0sPWwsLVwrTLs6TBpJW3lXeidmiXZ2eXZkmDSEiCSDp4OStuKhxkGwxZCwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIfQABCBS4AILBgwgTHhxI0GCBAAgbKFzIsODEiwYZArCIcaJGjg8KDBzg4OLHjiYrGnwQ4MFBAglSDrSYAAABlyhPolSocyfCnj4zqjTYAMFBnB6HIhBwcIEAo0lnGjwAoOROnQ8EAAiggAEDA0h/Dj3oYIFVmQ2DUpSq1mBAADs=",
    "PL": b"R0lGODdhGAASAIEAAP///9wUPAAAAAAAACwAAAAAGAASAEAINgABCBxIsKDBgwgTDgzAsKHDhxAbKpy4MKJFixQzakx4saPHjxA3ihxJsuREkChTqlzJsqXFgAA7",
    "PM": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "PN": b"R0lGODdhGAASAIYAAO3i6ezi6N/j7Nfc59re2PTS193V4ODG0aWsNNDAJM6+I+qlsOeXpOaWo+OIl+OHluB4iZCevYCQtJudZp2YNYGVHX+XVJqDoomAo46NPY14m393dXCCqm2NUXx/Snt+SnGLRGh7RHuSHnKEMXuBOW1/Omp/Jl5/MFh7NVZ3OFV/JEx/IEOFhCh4jB98qkB6IdlzhdlyhdxqfdxpfNlab9RWbHBkXm51W2l1Zmt1UmVva2xvUl1rV1lkcFlikVNgbE5fXVJMVkF2VURyTj1sNjljQzJjPEhhUjZfSEFZj0hbYEpViT5TZD1XXDRQYTJXZzJQYDJMZTJMZBtrex1ngRJjgjFVUwBuwwBtxABtvTFiPC1iOiplMideOCRaPihVTDFLhS9Iai5TWh1RSRpMTy9DfCVFZx88cBdHVRRCWxA9YRA8YRw3fRMxfRAwdwozbAcucgQpdwAkfcgQLgEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI6gBlGABDR8KcORLoJIHRQI7DhxAdLoixpODBhEkAQHB4BIGQDT1OaAkTsaTJkwdTqkwpxw1JOWLKtDlJUw6PJy8qrBiC5iEdHzUYDDh4YAaAJHRqOlQYAMKBgwIawKgoR00XLj9upIiS4IMZpQ/TEKnCgkAHLCEovATrEEicIm/CrL1AowAHgwgx1I0A1oFfvwf/+oUIZ02QiA8SJz6oOLEcD1vksMGhQ46UEmTkSCgwQwNeCZs7yxnjBcoOGyOQnFHAhK2cJhmmXLHgIosVI05cnyFBBcQEEy3GfHH9MAcKESrMKCHOvPnDgAA7",
    "PR": b"R0lGODdhGAASAIUAAP////D0/u/0/t/p/b/T+7DI+q/I+qC++ZCz+ICo93+n93Cd9mCS9V+R9VCH9PaAgPZ/f8d3lbhzmz1c1DBx8iBm8S9Z2h9l8RBb8A9a8ABQ8PFAQPE/P+0AANJBVcNDYZUeWpQeWncoeM8KHt4FDz1MxEo3pWgth2cth3YoeDxMxB1G0jw8tA9L4QAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIoABZjOhAsKDBgwg7aNCA4cAAAAEYLJyo4QSJhAo1pLiIsSNBihMZPARAsqRJkyAnZlBwsmXJiS1AeOwI0gHFCgZcnpxIocACBCBVeOBAtKhRkBMiPFjKtKnTpQtFcJyZEKQFCRCyat3KNWvKhRgSCNC5c6IDoCBLfNjAtq3biRhI2kyJYurBiRXATrxAgOzLlA3G+kW5cEUIqglNDESMMSAAOw==",
    "PS": b"R0lGODdhGAASAIMAAP/////v7wCZAP+AgP9/fxCPAP8QEIBMAP8PD/8AAPAJAO8AAX8AARAAAQAAAQAAACwAAAAAGAASAEAIcAAdCBxIsKDBgQkSKlyYwMCAAAAiSpwooKLFixgzWlS4gEGDgyARLlRwoIDGkwI8hlwpkqFDiBNjTmS4EAEBmDJnkjSJsifLnw4SdPwI1CDDoUUF0lT4MmfMpTVvOo241CbOqVQT7ux5siTXr2B7BgQAOw==",
    "PT": b"R0lGODdhGAASAIYAAMzS3snG2Ki529XDAL7DAO2ursuxAKqmAMCZqrORqqiLg9WYAMmVAKCdAJuv1pqtAISgAH+gAH+bAH+XAH+SAH6gAH2cAHKVAFWQAFyLANx/f8F9TcJ/ENiKANF4AOl3AL99AOBwVeRsANxpANdoAMdoALSGkqx+SKh7OKh/J6F5IKN2IJB/RI9wM1WJAB91AB9yAABmAPFGO9RHOtNJAMNTKZdkJphSAOE9AMI7ALk5L8s3L9ofH1VEAP8AAP4AAP0AAPwAAPsAAPoAAPcAAPYAAOoAAOIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAImQBjCBw4sIePgwgTJiQY44IEGyYEALhRosMQhQsZFsTI0YfGgkU6KvyIocKBER+G/BDp8WMMgywRaoTQQoeKHSsYGGHJ8MUDFikSnEAxgAZPlzBjtvyYNKbLl0oPfnRhoQEJEUGcEoRBoIYGBQVygMBxdGCGCDMQOAjAw8MCISI1TqCwQUYIDgaOrOz4tAcRIEr7Rl2qsSnLgAA7",
    "PW": b"R0lGODdhGAASAIQAAP/eAPTbDfPbDunYGt3UKcfPQ8bOQ7vLUK/IXpnCeI6/hYO8k3e5oXe5oGy2rmGzu1awyEqt1gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXQAjCBxIsKDBgxEAKFzIsAHChxAjQkAgYKGBBxELOgjAEICCjCBDJui4sEDIAyQVDgjJsqXLgRAYMMDokgBJATQz2kwJIOQAngByQnzAkeSClhASHCiQQOjLpy8DAgA7",
    "PY": b"R0lGODdhGAASAIQAAP////39/fz8/PHx8e/v7+3t7ezs7OHq5N/o4tLl2d3d3dPc1tDQ0M3NzbTasq/Wn7jLv6u9sqmyrGy6bWi6eQA4qNUrHgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIZgAtCBxIsKDBgQASKlQ4AMKEBxIGLJxYoaLFixgzWjzIsaPGjyA7iiw4caIAAgMClFxZMoABBAkKqGQJsibGkThz6tx5kCUAAQ0YLFAw0+fKAREoODgg0SjLACiLrrRJtarVqxoDAgA7",
    "QA": b"R0lGODdhGAASAIMAAP////Hj5/Di5s2cqs2bqrFjerBieZQqSY0bPQAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXgABCBwogICBAwgSKly4cCBBgwgZSkzoUGDBgxMnVgRwMWLGhhU7fmS4UeRIhSUhnkQZUuVKBCkxvtwYYEABjydp2sQ5UufNlzAr1vw5U+hOoD55fkyK1CjRlUxfBgQAOw==",
    "RE": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "RO": b"R0lGODdhGAASAIEAAP/eAAAxnN4hEAAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "RS": b"R0lGODdhGAASAIYAAP///////v///f//+///9vfu4enoxPfmzfbi4OLd0vPZv+bWzerapt3Qy/DPtO/Lru7IxOLKwNDIxN/Cvdy+v+C2f+a0puWxoeaxk+CvqOauk+Okk+Ovc+CmheSkMdSup9uqpdGrrNCttM+0sLeqpqyln9qfmOCgf92Yjs6hh9CbicieWMmZNNGXMN2Of9GPedaUVcmVXtePNtSMRdSLSNqJf9qFasuJbdh/edGAbs+FQMiEM817WdR1aMtyY8hxY9BhYc9XOcxPVLqTmriHYMeFeLiAg753c7l3OLd2PrV2OLlmV7VrNcdfXcRVRMJKRsBFOb9EObCWm6h6Xah2ObB0N6hrZrRYQ6xVQqdpZKVWYg9Ddg5Cdg1BdgxAdsY3PMY2PAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIsgDBCBxIsKDBgV4SetnyYcEREy4SkOiisGJFABgzatzIMWNBJ0yU7KiS5MnBghs3zEhh4IUODR03GmyyZIoPIScLWgTy4wYOIj20WBw6NEQJKxdqIBhC1OJGAQ9OdMCgIKbMg0FyagWDJUaUFVBgXNlq8AsVDyxaIPlCtiKXCCBsFOCRYQSXpk0pNMhiIYcEKXibGplQBIUKCCICJ9QYwIGMCgw40DhgtfIAAgIqa968MSAAOw==",
    "RU": b"R0lGODdhGAASAIEAAP///wA5ptUrHgAAACwAAAAAGAASAEAIQwABCBxIsKDBgQESKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "RW": b"R0lGODdhGAASAIQAAPrSAdC7Fb64Jq22N6q4PI2ZH4WzXnGvcGmveVasi1Wri0+qkUiqmTqpqDioqSumtCBgPR2kwg+j0ACh3gAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIZQAnCBxIsKDBgwgTDoTAsKHDhxAbKjzYQEAABBEEAtjIsaPHjxwnHnzgQIJIhBIiLIhgcgLIlzAjypx5suZJCQwOGHhgk6CEBAMIKMjY0ydBmEiTKv1YoKnTp1CjOp1JtapViAEBADs=",
    "SA": b"R0lGODdhGAASAIUAANTh2dPg2MfXzbjNwLfNv6jCsp+8qp+7qpu6p5u5p5m4pZm4pJKznpGznoyvmYuumImsloeslYOnkIGokICnj4Cmj32kjHyki3egh3OehHKdgnGdgnGbgW6af22ZfmeVeGaVd2aUeGWTdmSTdl+Qcl6PcVyNb1qMbVmMbVGGZVCFZE6EY02CYUJ8WEF6VjRxSzNxSiVnPhZdMQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgQBlCBxIsKDBgzJIAFCAgUAHCC1GdDBwQUQHhBgzIlzBIgaKDyQonFgRA0SLGBpltFChooQHli1bpJypEYaCCQsaYHBxIIEJDBIQkKBJtKjRo0gPKixwgoOCCxUUODAxQMOFjDE2PMhwQYGAAAwihMhgQUHSs0lTFHzxwCzatxgDAgA7",
    "SB": b"R0lGODdhGAASAIQAAP////Dw/ODg+v/MAL+/9M22AMa0AKCg75CQ7cKbNMWeMcOzAMCxAMyjLMihLo+P7X9/6nBw6EB7AGBg5QBgAFBQ4kAzoDAw3SAg2xAQ2AAA1gAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIqQA1aMAgsKCGCwYTKkSIsOCFDAQNWlAwYMACCRQoWEhQ0QDGjCBDigRpsEIAAQ0VqlypYWPHjyMzapggYILBAwJYJswQgQCEDAIvQCBgc6WFBhV1CpxY8eJIiRwHeIwZU0PPCEAHPiBQQWlBggQrgM2Q1etADRkQIBAYUedRDRUAdC14AEBZiQ4qMpBgtiVFizApuP3rtGpCl1IDU10adSrVmBULKH48MiAAOw==",
    "SC": b"R0lGODdhGAASAIQAAP///9/u5vzZVfnOUuzPWPXHyKDNtdzFXPW3TL2yYu+VQ5qqk2CshJ2eaI2Ua26BciCLUgB6OeZnNuJZWt9FLdsuJtkiI5p3X153dT9kex9Qgg9GhQA9iAAAAAAAAAAAACwAAAAAGAASAEAIqgA5CBzIIYOAgwgFKLDAsCFDggkQSnBIcUIBABgBYJBgMYABBhAiiBxJsmQEghw2EEg4oALFlwIdCEDgsqHFjDgBeASJkoOGhAcRvHSI8kBCCkMdWhzY4ODClzdzYuTwYABSC1Ex7gxp8mTPpkCfDu0pMyHNpA8JPmB5Fa0FghgSTkQbdaBBp0mzZhT4cybUi1L3qmxpEzDOrSQ5HEAaFXFXkhcWgHxMeWRAADs=",
    "SD": b"R0lGODdhGAASAIQAAP///+/478/sz5/Zn2DAYF+/XzCtMC+sLxCgEA+gDwCaABCQAACRAQB+ATB9AABhAWBgAJ86AAA6Ac8dAO8KAAAdAQAKAf8AAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIfAAhULhAsKDBgwgvKFjIsCGCAQAiSpwYUUGDChgyatzIsWNDBQ4mJBxJ8KMCBhI6qtS4cEEEkjAVmlRAIADFmxJnLjwgAOfNhg8srByKAaTImCQbCkSK0KRLpgV1KjDQ0+dEqQoSQLRacWYBm1xzNrxIVOVClGWHBk1LNCAAOw==",
    "SE": b"R0lGODdhGAASAIMAAP7LAN+8Et68E8+0G860HL+tJb6sJX+PSUBwbgBSkwAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIYwATCBx4AIBBBAMTKkxgsKHDhxAdLix4cKHFiQ0RXtyYgCIAjRwtegQZUuHIkgkKqFwZoOGAlTBjFsBYEaXJjDZv1swp8GRJA0CDCmhIIKjRowYiKl1K8yNPgjifdoz61GfIgAA7",
    "SG": b"R0lGODdhGAASAIMAAP////vg4PnQ0Pe/v/Wvr/OgoO+AgO1wcOtgYOtfX+lQUOlPT+dAQOMgIOEQEN8AACwAAAAAGAASAEAIaAAfCBxIsKDBgwgTDgTAsKHDhxAbPjAA4IECBw8cKFBYMKLHjwIHCHDg4ADHgw4CEND4gMFJgh9jypwJcWACBBhfFkQAgMECBw0auNT54ACABg4SPFBKVKCDAgZyNqVJtarVq1izegwIADs=",
    "SH": b"R0lGODdhGAASAIUAAP////vw8fDx9u/x9fTS1+Dk7NDW48/V4vHDyujG0Nu8yM68y86xwb/H2cC8z7C60LCuxuKqtuqlsOGcq+eXpOaWo+OIl+OHluB5itxqfaCsx5+rxqKivY+dvYCQtHGCq2F1odxpfNlbcNlab9VMY1FnmEFZj9VLYjFLhdI9VtI8Vc8uSM4tSMsfO8seO8gQLiE9fBEvcgEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI9wAzBADgQYZBgwBOvHhxAsBBgx0wvLiwsKLFixgtAiCQQgUDFAcTLmx4EIWBjSpSGDSRgMUKAgAaiGQIYEEKFwgAFAD5MMYGAAEyuJjZEABFDBtiHHQw4gUFAANMIFRI02CJCC1ODHwAoKvXr1SLfgV7oqxZsy4WujjL9oQMEAMASGgRgkMMogBiaAA6okUEEDJYpIDZQOnUkQ4NwrCJ06GHCi9EDCyIN0bEiV0/9GT6wkLXsACybjUsg4Tp06hbLGyBujWJjLBjjx0LerZXgygObOyoAO9JBIIX8PwZ1MUEwDLwGgQhAADkDBDm1iWdHHTPvQFCBAQAOw==",
    "SI": b"R0lGODdhGAASAIQAAP///+zg7OHh9+Dg99/f98/P88DA76+v65+f57eQwMKBpbN3p69fj6BXk2lItIA2iVBQ0140pjAwy28gf1sgklMQiCAcpx8euNUAAE0AeygAmw4AswAAvwAAAAAAAAAAACwAAAAAGAASAEAIbAABCBxIsKDBgRwScthAoYLChxAhYphIsaLFixQHTuBwISGDgyAxihxJMECCBAFAglSYYQABAgY0RJxJs2bNkTgtqtwJ8gEHCxY4LOB5sAGEAwgkKCCKMOEGBwUERLBJtarVqw9zat3KtSvGgAA7",
    "SJ": b"R0lGODdhGAASAIMAAP///7/J2faIifaHiY+gvPNgYvNgYe8rLQAoaAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdAAPCBxYAAACBAEKDFzI8KDDhxAjPmR4oODBhBQzMrSIUKHGjxwxftQY0uNIAyhTDjCIcEDKlzADyJwp8yABmjhpUiw5kiRLkT03/jQZlODQoACSKk16canTpRKjSi1AtaqAnwKqat2682jRhTy/Gr1IVGNAADs=",
    "SK": b"R0lGODdhGAASAIUAAP////zi4/vV1vrHyfrGyPm4u/iqrviprfejpvaVmfaOkvRyd/NiafJUW82lt8KdsraVrtWDkpmNsNd6iORrdZ1ylJxrj4mErUh6uTlvszZtskRQkAtOovFHTvA5Qe8rM+4cJcU8U5gvVIsyXH01Y245bDZNkhpLmhlMmwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjAABCBxIsKDBgRwScsjQYIGCAQoMgHigsGJFEBgzatzIMWPBAwoUIEgQMsBBghwpbOCAosKHjhtPyjxYEUMDEAEEFFAAAoLFnxYjjBBxogSJEBmAXoTJlOPMp1CjHrwJooAHjASe1mzgocGBBjcdKFXKACNPjBLGAtVgouIFtQk7drAwoandu3jzYgwIADs=",
    "SL": b"R0lGODdhGAASAIEAAP///wDNAAAAzQAAACwAAAAAGAASAEAIQwADCBxIsKDBgQASKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "SM": b"R0lGODdhGAASAIYAAP////7//v7+/vz+/Pz8/Pv7+/399PX79fz63vf39u/v7eb15+3q4d/15Nvs2ebh0uXhzujcte3ej+Tj07vmw8TOwL3At8LBcs7Kb73AZLu7OLLe96na+rjS0Y3T/JLVoabN45XG543I7Z3DwZjBo6rBjpHEz5q6bY27i3fDy33LiHTEfXq6vHa7vVq/fVO9fzm6stWtWJyvYpmzupisVpW3fpWwfIa1hYmvZHS52WG0l3y5gF60fYWtYVy4c9qoRdmmQtKiR6WoTpylUHCrdWGrrNubfuCEZ4KfMXCaMtp/UttjPlmz2E+23kS14la0fEO34yi27Ciz6CK34Sa02x+26Ry27By17Bq271Gy2kOs2jaw4Ciw5Uat0Tao0z6VSlOTQ1aQSk6KMzaONzCJSRm27xm27hm17hm07Rmz7Bms1BimvxCSfguCQQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIuAABCBxIsKDBgwIHoBCjYYMIDyYyrKBwsIzFixgzaryIEIACCBIiTEjQUaMULyyKdLBQYUaLFFrSaOxIsyaAAAduBAHyI8aHBgg3riHzRYaNGkJ4uJiyUeMZNBatXKli8elGm1gRCiCAwECBrAUfHFGyxAgDsAAchElygUQJDCdULKiY0QybMUhAhOAwAscTGFiaYjyjpg2YHkNoEPHxgorgi2e45NgCpcsOHVmcNGES5bHnz6CbBgQAOw==",
    "SN": b"R0lGODdhGAASAIMAAP//AO/2A9HkCLLSDIW4E3WvFmamGFeeG0iVHTiMHxt7JBp6JAtyJrwAAAAAAAAAACwAAAAAGAASAEAIegAZCBwoEIDBgwYbKFyokCDBAAYQKFCA4EAAhgwdDkSIEONCjQU5JvTYACQDgwFQpiRZEqTIkR5NHhww4CBLmQAIMFhgACZGnCJvunwpVONLAEUdIkzpM+NQAAV6Nv3oMsABgQlWksR5QIAABFMbPuWYlODRshuJkgwIADs=",
    "SO": b"R0lGODdhGAASAIMAAP///+f0/+fz/9vu/8Tj/6zY/6vY/6DS/5/S/4jH/3zC/3C8/2S3/1ix/0yr/0Cm/ywAAAAAGAASAEAIUQAfCBxIsKDBgwMbIEBgAACAhQgcIJxIsaLFiw8KHHjg4MBGjCAxFkgQkqADhwAElFzJsiXLBi4FCiDAckEAlAAGMCipIOdNmCUlDhQasyjFgAA7",
    "SR": b"R0lGODdhGAASAIQAAP///+zIHZu/n5u+n+i9Hui8Ht6YIdqNItmFltmElteBIzd+P9N1JMI6Kb4uKrsiK7cWLLQKLQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdQAXCBxIsKDBgRESKkwIQYGBAgUMKICwcOHBixgBaNzIsaPHjQlCihxJsqRIjCgLVlzZwMHKlzAZECDAAGZCAThz6tzJM2fKnwsGCB1KtKjRoQiSKl3KtKlSmwkZ1IRqs2GAABOpwjzw4MEBqB/DigVKtqzBgAA7",
    "SS": b"R0lGODdhGAASAIUAAPzdCa7Yu9/KHt7KHsG4MqHMurKuPbGuPQeJMGh/cWd/cVVVVVKFtEtthQpwYAiFOAiBQAl4UFBVXS1amg1ciA1XkAxkeONOVONNU5RMdpNLdi5OiCpIoylIpB5RpBZOsBNIqw9Lpw9Hrw5Tl9oSGs0WJKcgQFs0eFwzd0I6ikE6ig9DpA06jgw1gwsxeAkoYwYbQgQSLQIJFwEFDAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIpgBbyKBBsKDBgwhpiBDhQcEAAAYWSlyIogSJixgvLrTwAIHHjyBDhpwo0cXAhAlJSvzAoECAlzBjwpS4AgbKmwQnNiDJIcOFn0CD/pxIoEGCCRNVmMjIlATJERFESgW58MUMnDhJsoiBFaHKhSA2SFhAtqzZskQbKEAqMcXSphgXekggAMCBrycswtVJsoMGDIADCwb8lQKEqVIlhnCAuHGFw40jBwQAOw==",
    "ST": b"R0lGODdhGAASAIQAAP/OAMTGC8PFC+C1Ad+0ARKtK9GpAc+nAcKdAcKcAXdgAeNYIeJXIXReAcxUJYpLMVlJAVlIAUw+ATgtAdIQNA4MAQ0LAQwKAQwJAQICAQEBAQAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjwAfFBhIsKDBgwMpKFyocAEAABAsZJhgAICBCRoqRHhIQSDCjwcZegT5kSEFBwFSqlzJUqXCkSRLmnT4sGbFmhZxmlTIoOaABggU1FSQoMHNhTBjGuyolCTSpghNOhBAtarVq1V3UqD58IAEnAAkEKiplULPhxg0IKiZIMMFsibPgp2r8ynUgi/vHkyqd2BAADs=",
    "SV": b"R0lGODdhGAASAIUAAP/////77/z57P/44P323fz23fjy2fDt4fzut+zmzfLmtvTmq+fiyt3Yxs7Nx8jHssnDq7K2sr+3g6usm7S7Xqm4bIeXj3mNhYSJcIOFd3x/f3SEY3N/cXN7gGZyg1pigQ9HrwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIWQBBCBxIsKDBgQASKlQo4QOCBR4gLJx4sKLFixgzatyYceLEAQQIBPBI0uMBDh00bDBQEgDHlzBjysTYUoCDBgweFGjZckIGChUwRODZMsEFCwp4zlzK1GJAADs=",
    "SX": b"R0lGODdhGAASAIYAAP/////+/v7+/v39/fv7+/r6+v729/b3+/f39/P0+fv76/n56fv72/n5x/j42PT01ev1nvT0fvT0dur0dPLoruPthNruh9nthvvY2tHY7enzZObwT+bwTPHoe+joX/fkf/bjf/3Bgs/V6rjGzK+tsqurq/OXlbKhqaqqqqqprqG4vqKxtJuxtZmgoHy6yWm7efeSmvCQkLqDjOZ4OuZ4NNl+QtNeYvFaZsZTVu84R5OQm4uUl36QyX6QyKeHhaV9g7BsdTlVrBEynO0pOQAjlQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIpwAx5BhCsKDBgwiHDCAgQ0WJFT8UDAAQAEbCgwAOBCHCsaPHjyABiARQwMCNiygBCFgQwYKEBj1AyuwosiLKm0NExphRg4YJAAJxFhygwUaKESRwXHCgcebHkQAyCHHqFIBJoSlHBsVqcCSDDhRscs0JwMcLFi5OiLwqFIEHIDtQtNBR4YFIHlQ5CoDAAUSIDxsmiJialyPUAQk2FvY4Eu9ikFIfzwwIADs=",
    "SY": b"R0lGODdhGAASAIMAAP////vw8fjh4/XS1uylremWoOaIkwB6PeN5hOBreN1badpNXdc9TtQvQc4RJgAAACwAAAAAGAASAEAIewAPCBxIsKDBgQASEkjQwIAAAAEKLFhQIAAAAQYaJCCQEMCDjyBDihwJ8qDJkyRTqjzJsmDHlzBjyuyooADHhAMQIBjQkUABBS9VChXZsqjRo0gPwrzZcQDPl0xhBmDggKkABw4eKnTAwKLUhF4hgu3oNezQs2jTqiUZEAA7",
    "SZ": b"R0lGODdhGAASAIYAAP////v7++7u7u3t7erZyNXV1dTU1OnTydLS0tHR0dDQ0N/Kwd/Dw+O8vMfHx8+6Lri4uLe3t7W1tbGxsbCwsN2trdysrNicnK+vr56bXZycnNhzBthyBsuTk8mSksOBJcN5R9dzBtdyBtVyBtRyBtVxBtRxBsCBUoaGhqFkK8FgB71fB39paWhoaGNjYz5eub1SILxIGbFIGbxHR7JFCbs9Cbc+CbQ+CbM8CbA7CbIqKrQcHLMcHK8cHLEMDLAMDK8MDJ5OLZlNLqw7CaQ7CYk5F345GY42NpkvL4k1NX83GVtbW1VVVU9PT01NTVJKSns+Jlw/P1VHR0xMTEpKSklJSUhISDs7O0U2Njg1NTMzMzgvLzAwMC8vLy0tLSsrKywqKqcbG6MbG6MaGq4MDK0MDKsMDKoMDKcMDKAPD5AUFIEZGX4ZGSEhISAgIBoaGhISEhAQEBAPDw8ODgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI8ABfCBxIsKDBgT9u0FihIoWcN06sTHGzRMIECAIIfAABA4eNHwdDitxAsqTJECRGhDDJcoOPlzBfkjkSZYuUDjPIxIwpsmdBmD/KCBWDRYsWFAAABLDQQ+iZMjp9kGHjQs1LJFm8fOHSxgECBAUY7PDxY80TNkAeqF3Ltq3btT7jvshAt67du3jr7oRJJkkUFg0u5NwbswyaITmEgOlC5QocDQkUGFggg8gJDzpe/oByRUmNIHPeNKnCxE2LCRQiDDgQo0aRK0Z++ACSRvbLMFjo0ImDQWkFHjCBjDHjg4Px48hFmCghArlzDnKjSzcYEAA7",
    "TC": b"R0lGODdhGAASAIYAAO3i6ezi6PTS1/zRFvvQGPjNFvfMFvHFHO7DGuq/HOTBKvG2Oe+xS++uU+2wNuqlsO2ej+eXpOaWo+aRf+OIl+OHlt/j7Nfc593V4ODG0d/AGt2/G966MNy7MeG1Gc6zPc2yNeGlR8mmL8ikK6mwI9OWONqSSqeaUaaYTpyYUJ2PUJyPTpCevYGhQoCtLYCQtJWOV5GJUm2hM2yZNE6fOS6KQOB4ia1/H6h6GKJ/Hqd8FJqDoomAo414m5J8E4SEY4ODYISCYoGAZ4GAYoF/YoB/Yn9/YtlzhdlyhdxqfdxpfJR2E4d2E4VtFoRqFNlab9RWbJlDH4JcKIBLLnCCqnR5aVdkZVZjZFVjZD+EPDB/QC5/QFlikUFZj0pViUJVa0VXYzxQaDFLhTFJbDVLZSRCbxw7bBM2bBE1ahE0axA0aw0xagwxagguaQQsaAIqaAAoaMgQLgEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI4ACTYBAj50WcOC/kdDkiAY7DhxAdPkDipeDBhF0A2ICTZoWJCQ08NHEy4krEkyjhnIl4sKXLliljxvyiQIOWLS4G/HgDRw4XKBEuHMygBEAXOTIdKgxgI8NBCxKOVITTpoqRIEGMECkihEzSh2xOFFiAI4oPHR3KfIWoJsUMGS3APNzxRAAVgwh51GXxlYJfvwf/+v1aoXDhg4YLf30hQEkPvC8YO+aookQIBAly3BBhZS0cNCgcQGBwgMkSDlg8uwEywICUKRsIfDDjGQ4bGCSy1KABYkzth2uGxAjz+2tAADs=",
    "TD": b"R0lGODdhGAASAIEAAP7LAAAmZMYMMAAAACwAAAAAGAASAEAIVwADCBwoEIDBgwYFKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQYIKRHASRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "TF": b"R0lGODdhGAASAIQAAP////Dy+O/x+ODk8tDW68DI5L/I5LC73qCt15+s15Cf0YCRyn+RypR9r3CEw3CDw/Feapt3pe0pOWB2vWB1vFBotkBarzBNqSA/ohAxnAAjlQAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIiQA1CGQAoCAECRIgCFzIsKHDhwIRGJho4ALEiwsPWHhI0CBChRhDOqxQoICAAQgONOwI4GBCkQxZugQJU6SDChgyFEBgQWfNhQoybFyAYWXBlh9/apCZ9CfTlyIpSH2woGqDCBEaKA2ZE4MFAgkmaLCo9ACCAgsGFN2qIUMAsWzHZihqYW3chgEBADs=",
    "TG": b"R0lGODdhGAASAIQAAP////zv7//jAPrg4Ii0APKwsPCfn+6QkE2dABGGAOt/f+lwcORQUOE4AN8wMMQtALUnAKchAN0gINoQENgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIeQApCBxIMEKCgwgTIiTIkIJBhRAjSpyYYOACAwEUMBDYQIDHjyBDihxJUgDDCQUpLhw4oECBgR1LfmyYUmUCAjhz6tzJMyfNgQ9VMjxA8EFPngMdDABQACWFmDJNCpQggcJGgRAQaN3KdetPgUEpRh1LdqzNs2gnBgQAOw==",
    "TH": b"R0lGODdhGAASAIEAAPT1+C0qSqUZMQAAACwAAAAAGAASAEAIQwAFCBxIsKDBgQESKlzIsKHCgxAjAphIsaLFixgzaqQYsWNBhyBDihypcKNJjh5TnlzJUiPJlzBjykzYUmPKmzgjBgQAOw==",
    "TJ": b"R0lGODdhGAASAIQAAP////777/733/334P300f3zz/3wv/3ut/zsr/vppPzon/vkj/vih/vhf8DZwMnWocjWosvVmc7TjfK/vwBmAMwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIgAArCBxIsKDBgQASKkxYQAAABQoACCiwcCGFixgzatyI8aDHjw5CihT5QEKECBIgjFz5sWXBigsDIChQAEEAmDgXEgiwoEGDBQEI5ORItKjLo0iPTljKtKnTp0xzGhgAIMDNAQZy4uSZ0GpCoFpxHmCQIAGDA1qLql3Ltq1bjAEBADs=",
    "TK": b"R0lGODdhGAASAIQAAP7RAO7GCN67EM6wGL6lIK6bKICSvo+GN56QL46FN396P3BwRlBppkBbnlBaVmBlTkBQXjBNlS5HdjBFZiBAjSA6bRAyhRAvdQAkfQAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIeAAxCBxIsKDBgwYdBADAsOEDhBAjGqQgsQKCAxAlFGjIsSPDARckiiTYgCADgxAENBxZYYBHjhBGDrwAoaZNmxNkyrQQgWVInQIvKGCYs2BPhBc2ciwqMsFLAAQQUjCAQeHThgJ+EqxQgIDXr14RgP1aYAHQs0ADAgA7",
    "TL": b"R0lGODdhGAASAIQAAP////Dw8M/Pz8DAwPjADOi0DNmoC8mcCr+/v6CgoOyQDaqECb91C5t4CNYwD2BgYV9fYFBQUU9PUF1IBlk2Blg2BkBAQTAwMcgtDy8kBC4kBBAQERAMAg8MAssADwAAASwAAAAAGAASAEAIkgApYPBAsKDBgwg9fPgAAQCABwsXclhAoCIBBQ4QftDAIGPCjwYjLsxw4KJHkAVFLuzQoCJGlAQlNngJU+PCCyInFHB5MmHEARcs4NxYkufHnAVo1oyZoeNSnxF1Kl2q8gOHliZrRhQgIcGGkQYsTg1pIUEAAAhEsrSY9WDECEiNglSpoeTYuR9Y3q1ZYeDThAEBADs=",
    "TM": b"R0lGODdhGAASAIYAAMDgz6DRt8GnkregooDBnkCjbriPUTCbYiCTVhCMSQCEPbmATKtwM79nMeNjL8RlP6V8dKZwM6dnNJtwcZduY59raZVrWJVgYKRjNeBZL8xWMb9dMrVfM6tfMrFaM6pWNJpeNJ9ZTKBXNJZWNI9sWJFqTn9rNZNmQo5gNolcTItcNIBcTYxXNoRaNoBaNn1YNmJ0OFF4OHthNmphOG1fOFBfOnhYRWpcN2NWRV1dOktWOd1PL8NIMbtLP7lTMtpFMMZCMbQ9NKFONKJMNJpLNaRGNJ49NMY8MsIyMcsxMbY3M6o4M9QwMNImMLstMpBVUpdPT5hINHhNN3dVNndSN4FHNn9GNoBCNnpCNnJTSXZVNm1POGpPN15ROHZHN2tKOGVIOAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIrQAVCGSBwsKEEwITKly48IuOEFXAMJzIsEiTK04yUNwoEEsLIi66CExQQEGCABwFcvCCg4uGlBSpQEhRQkVCBAcSHIDJAAmQJD4SkkwAUwGIJRKGbCjKcMsCKAIqMF1IYsWFLBRuTh1xJAiPBiYPIBBIAKYUE1Fk3BB6AMDOlC9o2MghZKrCESJqzMBgN+EHGFpiTOkrMIKSBz06EFZgZcATAx4WG3HAZMcPuwEBADs=",
    "TN": b"R0lGODdhGAASAIQAAP////3w8f3v8PrQ0/rP0vnAxPm/xPewtvevtfagp/afpvSQmPFwe/FvevBgbO5QXe1ATuswQOogMegQIucAEwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIcwApCBxIsKDBgwMZFKBQYICECAIAOEBIsaLFgREaNIhw0eCEAwIMGBCwYELHkx0RJJgAQQGCAAhQQmQJ4ACAmxxR6tzJsyeFCS8PHIBp8mSEABMe1AQQAEDOiwoZEnjYdOLJAwRYJkhAkmcEBw6e+hx7MiAAOw==",
    "TO": b"R0lGODdhGAASAIMAAP////ff3/PPz++/v+CAgOB/f9hfX9BAQMEAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIVAABCBw4kACCgwgTKlzIsKHDhwwFFjCAwECBAAAMQtzIEcHAAQgGFOw4MMDFkR1TqlQ5UMABASg3ClQoUqNMgSBFCrQJkYDPnz8PrBxKtKjRoysDAgA7",
    "TR": b"R0lGODdhGAASAIQAAP////3v8Pvg4vnR0/jCxfazt/aytvaxtfSrr/SkqPSjqPKTmfCHjfGFi+92fe91fO1mbu1lbutXYOtWX+pHUelETeg4Q+cwO+YpNOUjL+UgK+QaJuQZJeMXJOMKFwAAACwAAAAAGAASAEAIawA9CBxIsKDBgwIJAJhgUEOABRYQSpxI0YOFDRUPQgAQIAIFCgwwZhxZcQAABSItXCCZAMADgx0ISMBAsqbNmzc3LOBIAEFEkg4AGCiYwWJGhRQMHgAgoKIFjhwIVvAgMqOFBgQKQMDJlWtAADs=",
    "TT": b"R0lGODdhGAASAIQAAO3g4OvR0d3R0fnPz+nCwvWvr/Ofn5+fn2BgYV9fYOUwMOUvL+IQEOEPDzAwMS8vMA8PEOAAAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIfgANHJBA0AGABRESKlzIsGFCBgMSEJTggEADhxgxKgDwYCICAwwNSCxoMaPJhQwIdCT40aHIiQYRnsRYYCTFkjMbplwpAcGAizkZMuDoEaTClwUPBl2IlGIAoEsjNK0INShEm1SjRtgJ86dWriwLaN2qsujYjTxbalUgAELRgAA7",
    "TV": b"R0lGODdhGAASAIUAAO3i6ezi6N/j7MDfPP/0DfDvGd/pJdDkMPTS19fc593V4ODG0eqlsLDZSKDUVJ/UVJDPX4/OYIDJa3DEd2/EeGC/g1++hFC5j0C0mjCvpiCqshCkvgCfyueXpOaWo+OIl+OHluB4iZCevZqDoomAo414m9lzhdlyhdxqfdxpfICQtHCCqtlab9RWbMgQLllikUFZj0pViTFLhQEhaQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIwQBRKJAxQ4ULFypmwDDhgYPDhxAdMjgRo+DBhDAAhHi4YcAFDhoiinw4oALIkQ8PqlypEqWGBxE2oIS44YBJhxMIhHQ440WLDgkOLkgBAMaMmQ8VBgix4KAADyYqisxAQSbSqxw2NHBg9eqFDBsMRBA5ggWCFQYRkjArAuuHt28Pwn070yqIu3cP4r07E8IEDioQpCiRVkXgwRAlYJhQIAPWkV1PPuZgAQNEyxcsP96ZQQPYyCg3ROh84O/Hyag5BAQAOw==",
    "TW": b"R0lGODdhGAASAIQAAP////Dw+O/v+ODg8p6e1o6Oz4yMzoqKznt7yHt7x3h4xmBgvV5evEBArzAwqSAgohAQnP8AAH8ASwAAlQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIXwAnCBxIcKCECAgTKizIUOBBhRAjSpyYcOADAwMAACiwwCDFjyAXElSAgIEDgg8nFlSQwCTKkDBjyhRJsAHDlBIJLiAAQMABCB4p6uQZ4GdQlQVtFsQ5s6nTp1CjygwIADs=",
    "TZ": b"R0lGODdhGAASAIUAAPDyAe/xBPDxAfDwAe/wA+/wAu/vAeDpEODoDt/oAd/nAeDlCt/lAcDCAb/BBMDAAb+/AZDKYZDGWpDCU5C9TI/KAY/FAY/BAY+9AUCyv0Crs0CrAUCyABCf7xCfAACZ/wCZAHBwAW9vASAgAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIpABBCBxIsKBADxgGhCDBsKAHCwIWMpxIYgSEAxk+aPxA0eICDRtDigxp0OGFiBQnjnBQAYDElBYRgBy5sWRJDxcUpiRhEyfKnRYxfjgI8WXHixlH7qwIQSbNkTZtbmDwYATFqAQ3KKi6FKtWrjtFBIhQkkMCsClFEJDQQSNBs2gpqmUrEgRcq2ELTGhLswHetHr5PuWY1sDewSInijBAQTDikAEBADs=",
    "UA": b"R0lGODdhGAASAIEAAP/XAABXuAAAAAAAACwAAAAAGAASAEAINgADCBxIsKDBgwgTDgTAsKHDhxAbKpy4MKJFixQzakx4saPHjxA3ihxJsuREkChTqlzJsqXFgAA7",
    "UG": b"R0lGODdhGAASAIUAAP37/fv5+/r4+vn3+fb09vPx8//nAODe4O/GvMG/wf3lAPvjAPriAO26reC1rN6mjbq5urW2taimqJiXmLSQgJWTlZCQkIqJint8e+F0VOB0VM1mUHtqYVhdWE5OT945CNw5CAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIbwBDCBxIsKDBgR8SKkwIAoGADhEGNACxsKLFixgTGtjIsaPHjyBBLlAQkuPBkygzftBA4UEGlSg9FEgwwYEHlCVzekTJs6DOnz8ZkMyZMQMBDAcCvMSIEgIACxw2SOh50kOFCzdxAiWqsqvXrx8CAgA7",
    "UM": b"R0lGODdhGAASAIUAAP///+7P0O7O0N6eot6eoc1uc81tcmV0klpqi1JjhU9gg05XeU5WeURWe0JUejlMdL09RGdKZkpLbklCZEhBZDZJcUY/Y0Y/YjFFbi9DbC1AaytAaSk+aCc8ZyQ5ZUIzVyI3ZCE2YyE1YiA2Yh40YR8zYR0yYBwxXxsxXhkvXQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIzwBNcEhRIcXAESNQZCD4AYLDhxBJPEiBwISDExs2lFAwAoGFAiBDigxAsqTJkyhLSuzwoAMGEiRApHgw4gEDAThz6iTAs6fPn0B7rmzA0kNMEhk6ZFiQUiXNAyMchNCgIYSCDggaQtwKoKvXr2DDet1KtizZFEgzVODAQYQIDh0qdJAQtKcJDy0beMAAAgSGDkS1mjUhseZeEyb+EpUwoLHjxyg2jjgwE+ZEBSkSiPV6gcKFCRdCixYdwYDp06jNqi7btHVKnbBjy8a5uvbDgAA7",
    "UN": b"R0lGODdhGAASAIUAAOLt+d3q+Njn98fd88bc88Tb877X8bzW8bbS8LLQ77DP76/O7qrL7qXI7aTH7KLH7KLG7KDE6p/E6pzD6prC6prB6pa/6ZK96Y+76Im454i35oO05n+x5Hit5Has422m4Wum4WKg31aZ3UuS2wAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhQBHCBxIsKDBgwI/NOjwYEKEAAI2dGjwAaHFixgFivgQIuPBDQcOaNCg4MAGjygzNrgQ4oOIEBIsXGiAUgGDDhQ8FDDwgYGClECDCh06IgSGEC9DZDDaMWOIBiA+QHCAYAEHEA2aXgyhAASABBUCEECqQOvFDwOyhmjJYEBFoCI0Ep0bNCAAOw==",
    "US": b"R0lGODdhGAASAIUAAP///+7P0O7O0N6eot6eoc1uc81tcmV0klpqi1JjhU9gg05XeU5WeURWe0JUejlMdL09RGdKZkpLbklCZEhBZDZJcUY/Y0Y/YjFFbi9DbC1AaytAaSk+aCc8ZyQ5ZUIzVyI3ZCE2YyE1YiA2Yh40YR8zYR0yYBwxXxsxXhkvXQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIzwBNcEhRIcXAESNQZCD4AYLDhxBJPEiBwISDExs2lFAwAoGFAiBDigxAsqTJkyhLSuzwoAMGEiRApHgw4gEDAThz6iTAs6fPn0B7rmzA0kNMEhk6ZFiQUiXNAyMchNCgIYSCDggaQtwKoKvXr2DDet1KtizZFEgzVODAQYQIDh0qdJAQtKcJDy0beMAAAgSGDkS1mjUhseZeEyb+EpUwoLHjxyg2jjgwE+ZEBSkSiPV6gcKFCRdCixYdwYDp06jNqi7btHVKnbBjy8a5uvbDgAA7",
    "UY": b"R0lGODdhGAASAIUAAP////7+/v39/e3t7e/t4ezs7Ovr6+3r3+vp3eLeyeHdyeHdyOHWrODWreDWrODVrNXJmtXJmdTJmtjJiNTImtbIiNbGh86+ds68cc27cMy7b9G6V9K5U9G3Ss2xONCwJ8muOMisOMytLMysKMirOcyrJs6qFMypFMCeE7+eEwA4qAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIfQABCBxIsKDBggEODBhAIMDBhxAjHjSAQUQKFCAmDJDIsSPBAAooVNDwYIFDFShTqlQJ4ECEDSM8bHBwAMDKmzhz6tzJ86bAhAUKIBDgcSCCBh1ClOAggYDNnioADKhA4oSJDxk2FhWwgMEFCxASnIRaFCJUnmUfnt2Z9mBAADs=",
    "UZ": b"R0lGODdhGAASAIQAAP///7Th6K/f54fO24PL2HvH1nLE1GnD02C/0V68zlO4yx61Oke0yDqvxTCswy2qwSSnvyOmvh+lvRahuhCfuQCZtUqMNTN3kgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdwArCKzgAMLAgwgTAljIsKHDhwwXSJxIsaLFiQMRHKhA4EECBhUUVGiQ8KCFkyhTqlyJcqCAgRMUkAQpsqRAiDhz6twZ8aJPnwMHODhooELRAjYRBhgYoYKEChScJq1woarVq1izWuXJtavXrwt/ih1LtqzZiQEBADs=",
    "VA": b"R0lGODdhGAASAIUAAP////39/fz8/Pn5+fj4+Pf39/b29vX19fT09PLy8vDw8O/v7+vr6+np6eXi2OHh4f/gAOzc3OXfzeLZvdXSyNPRx9HOxdDIr+i7vMy8jMrHvsW+p8S7orm5ubi4uLe3t6+rnK2nmKqnnsOhkMeakbWff62ee6qdf8OWj7yVf6uMUZh/d5KPhpKAf4h/f4t/doZ/f35+fX5+d35+bn5+Y35+VaN2d5twcJR3d319falqa39jY39oRwAAAAAAAAAAACwAAAAAGAASAEAImQAhCBxIUCCAgwgTHizIEALCBxRavKgwAWHDggozArhIMGGDHDEYJOQ4EKEAACRGADi5kKRDjSNdHkTAwcUMGTA2IGhJ8uCBEitw3GDxwQBPjjBj9kx69KLCBQoUunwJIIGHGjQ67Gza8GABESZCgDihggBXhgcDSLjAY4cFBwHOYgQwIEMKGzpQaBggt2NCDBGkymS6cTDTgAA7",
    "VC": b"R0lGODdhGAASAIQAAPTxAObrANjmAMrgAL3bAK/VAKHQAJTKAIbFAHjAAGy7AGu6AF61AF21AFCwAE+vAEKqADSkACafABmaAD1+gABYqgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIlgArCBRIAYDBgwgNIpjAkOFAggYPTHgQIECECQQUNnT4sGDCjws3Pqzg8SPCkA1HlgQQQMKDhCg5DlxpEkDMCSoNFpjAwKADjBpFdjwYYOcEAQEO3sxZU+lGnEObBk0ZVerSqgoEGBywwKnQmQYvHjXaYKpMiAYhDGCAgMBLs1DBHkzA0MDJp0wPGsh49ytaq3irNr0ZEAA7",
    "VE": b"R0lGODdhGAASAIQAALS+1v/MALS91q+51Km00qi00qi00XOHt2p+smF3rWB3rV92rTxYmzpWmx8/jRAyhQAkfc8UKwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIYAADCBxIsKDBgRASKoTQ4MGChQceNFioMILFixgzarx4sKPHjSBDehxZkKLJkygXGkiAUoEBkyFjZiRJs6bNmwdTCkBQgACCASlPAmBgkgHQoAkdOECpFKbMp1CjStUYEAA7",
    "VG": b"R0lGODdhGAASAIYAAObm5u3i6ezi6OTk5N/j7Nfc593V4PTS1+DG0erHcuvFZ+G9YeC8Ycq9iOqlsNGuT9OlJa7Ft6i/sbO2p6uuoaWpnJatmeeXpOaWo8SeN8acL8SZIsChU6mfc6mZfJCevYGQcoCQtH+fhn+Uf2KQbGaPZOOIl+OHluB4iZqDopaHe5WFe46CgYCLcomAo39/fY14m3CCqnmDamZ/R1yHe1yGe1yEe15+fmR+Wl5/LlyAK1uFelqEeVV/VFV/LVV8K1F/NlR/LFJ/LDx/VNlzhdlyhdxqfdxpfNlab9RWbH9zJmdtJ1likUJldFxpNGR0KlNmJ0JrKEpViVRLb1FcI8gQLj5raT1qaDxqaDl1KjdxLUFZjzlnKTRwKy1zNCZvLCVwLTRpKiVuNSZgKB9vOBhnKhlkLhZpKwJhKjFLhTVYIj4+iD4+hz4+hj06ejAwgAEhaSAgeCAgdhAQbQAAZgAAZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI6ACNGEgDJ0SVKiHgbCGCgY7DhxAdOigipeDBhFsCoHB4BY0SCxOi/KgRsaTJkwdTqkzpEAuVMmacqMnC46TJFQw0dChBokGGBR7owGGS5EKBgwiOBNgCx+ZDhQJQIDhIAAORig6taAEzooIYHzSclmzC5YyEATh03BBrss4cOXUgpkByIIZBhC7ofmBrom/fg377OozDZk2bNmvWvHF4onHjg44bc1zyZciLMEJ2OAxx4AiMuyE4e876ZIYICkBy2GAL0QqULhEAjAmimTUdNwlaeOkhgwwIBVNsO2TBAcKGByqEK1/+MCAAOw==",
    "VI": b"R0lGODdhGAASAIcAAP////7+/v39/fz8/Pv7+/r6+vn5+fj4+Pf39/X19fT09Pf06/Pz8/Tx6PHx8fDw8Onx9fLv5vDt5fDt5O7u7vPt3PLs2+7r4+zp4PHp0O/nzfLmxezky+vjyeLq7uPj4+jgxt/n69Pg3+varObXsefWq+PWsd3cx97Wvt/QqeTRm97QqN3Oqd/OodzLn+POmOPLhujJdOPHe9zFitvDf9jElNrCftnBfOPBZ+HAZ9u9b9+8Wuu8Pea8RdHZ3crWzMHX5L/V4r7U4bXU5LzT37rQ3MbHqru+ydO7e9C3erTR4bDO3q/O3rHGtaDE2abEqaTB0Zq+0pq6zZq7n4K10dy0Udu0UNSzX9SxVdKzYdKyX8+zas+uW92ySN6yPN6xPN+yO9ixRNOvTteuN9KsS9StRNSqQtarOtOqONCpPdKoPdGoPdGoOdCoOtKnOs+lPs+lOsunssmksMmkr8avesqvbMuuXMarZ8upTs2mRcmjR8mjPcejS82mOcylOcuiPKyrr8KoU5OmnH6lgn2pvH2igXqqxGepzWaoy2aoymWoysWgecagQ8KeQ8mfOcKdOcWeOJietKicgb6ZhrWbdrqZPsGbPcGSh7eEhmugvnuhgHCVd1qXuYCUX2+TdWiNa1eewzqSwVaAgliAYDaJtRN+t7R4irZwg7ZvhbVvg7Rvg7RvgrFtgKp9YJV8aZF8SYd1THh0cRh9sbVrfrBnZG5sjmpghGlfg2hfgmVYcRYmZxYmZhYlZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAI/wABCBxIsKBBggcOKRKxadCKK5dWqZJzahaXGVFCORAwRMnBjyAHghAzxg+YGCMCJMDBgwOADTJ67EHDpkWAgx8CnWDRx1KjNkh8iEJxMEAGAwIKBpBg4WCBCgsEEhgw4AENSGq6xNq1S9cuXlbcPNIyAUABAgOXOAnQZFShFGsmsZqDKY8NCpmkQAAgRAjIAQAGmLiBIAQpUElDKgZJAMsOGC8aFBDYwU6VAwIHHCihIseZCAQ1ZIHzx0uYI4BewZIUSceXN47KkEgMoAgTIFCmGOFjxhWuW7Vs5Uqjx4UHBACCEBEoIBEiA5o+/UCwyBSqOKloXUjAyRAVAB0HDi1Aq8BTpzp0GLWiVCnJHUGEEo//yODJgRp4yGzBUEoW5sUFJUZAATcBaKBAAQEAOw==",
    "VN": b"R0lGODdhGAASAIQAAP//APzyAvzxAvrjBPjWBvXICPO7CfGuC+6gDeySD+qFEeh3E+VpFONcFuFOGN5BGtwzHNolHQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIWAAjCBxIsKDBgwQZBADAkKEChBAjSizIIMFEhAcYCHxA4KLHjwIHAHgAcuCDhgAWlFzJ8qODlgIRdCzZoIBNhgRsPvz4QEBDjSUXAEig0MBKkgQhwFx6MSAAOw==",
    "VU": b"R0lGODdhGAASAIUAAN61EN20ENCpD8+pD82nD76bDr2aDq6ODa2NDZ+BDI90C450C4BqCX9nCX5nCXxlCXtkCXNiCG9bCG5aCGhWCF9OBwCVQwCMPwCCOwBmLgBUJgBKIdIQNMUPMbgOLZALJHcJHWkIGlBBBkQ5BVwHF0IFEEA0BTctBDAnBC8mBCMdAyIcAyAaAx8ZAxANAjUEDQBBHQAuFQAlEQAJBA0BAwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIuABLdOBAsKDBgwg51FBwIsKKAjVquFBAwIHFixgvSpiRwYLHjyBDiow40UCLFx4SqlQYsYaJARs1iJzp8YBJgStzRnRgYMJEAilQ5iwYUcQBAiJcBmgwA8aGp1CjPnUJkyPNqxYm0PgwVKcJAVq5dj3Y0iVYGiDGElwIYUSCBi4BOKBBIoTdu3jt1mBAQcUDiBIXEGhAuLDhwi0VVHAhGIUMDFg/klxggMXjyCERVI5xAfNMzp6vBgQAOw==",
    "WF": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "WS": b"R0lGODdhGAASAIMAAMDK37C916Cwz4CVv1Bup0BgnzBTlyBGjxA5hwArf84RJgAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIWgATCBSIAMFAgQoSKlyY8GCCAgYcMpxIsaJFBQIPFBh44ODFjyAVOiyYICLCjw4PdPQYsqXLlxgPChAgEWXJAAcDEDh50aHAASx7DkQAIIDBgTCTKl3KtKnLgAA7",
    "XK": b"R0lGODdhGAASAIQAAMnS6KCw19CmUMagVcWgVbubWrqaW7CVYIOZzKWPZY+DcIV+dYR+dXp4enaOx1t3u3BygE1stlpnik9hkEBhsEVblTpWmjJWqi9QoCRKpQAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIdwAzCBxIsKDBgwMxWGBgQIBDAhgQSpw4kQKCCwAyPKBA4UEGABcQUKCYMIHDAgckkFzJMiEBBRNaDjTpsKaABTIzVMCZsyfCCBkCRIgQIANQkhEcEJwQcaCDoysbPGzKcoLNmgYgtLQw4GoCqiwhHIgZ06fZnAEBADs=",
    "XX": b"R0lGODdhGAASAIMAAP////7+/v39/v39/fz8/fz8/Pv7/Pv7+/r6/Pr6+/j4+wAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIhQATDAhAsKDBgwcHGCAAoKFDhwEIEAjwsGJEAQIqatyIMeJDjBsdgoTI8GGAARsDCKBokqFKliFNrgTg0eJMiDdbhhw5UmPNiDBjvmwYAEHPmBoxFig5FCnNmzVxBiWak2jJpBkBHNUZ8uJUrjKDNgWrNetOszRdonQqlaaCgQjjIhxwICAAOw==",
    "YE": b"R0lGODdhGAASAIEAAP////EGAAAAAQAAACwAAAAAGAASAEAIQwADCBxIsKDBgQASKlzIsKFCARAjSpxIMeLBixgratyIsWNBhyBDihz5cKNJiR5TqlzJ8iDJlzBjykx4sqbNmzgrBgQAOw==",
    "YT": b"R0lGODdhGAASAIEAAP///+EADwAAkQAAACwAAAAAGAASAEAIVwAFCBwoEIDBgwYDKFyokCBBhAgZMnQ4EOJBiQspFrQIAGNDjRw7etQoIKTHACRNjgTJ8WTKlispqsT40qJLljZjOpwpsSbEmzJh0sT5U+dDoT2JRvQYEAA7",
    "ZA": b"R0lGODdhGAASAIUAAP////z9/fz8/v75+fj7+fb6+PT59/749/309O318avTw6rSwvbIxPW+u7/D4v+5Ff64Fe+1Gu61GueoE+CjE9+iE7GlJbClJZqfKpmfKk+hgE6hgDmXcEGJPCSLYiSLYRGCVCCBQQR5RwF5RwF4RwB4R+pza+lxaOluZeJHPeJGOuE5LU9XrmZKChEekhENAwAMigAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAItgBLCPyQAAGKFQgTKlyIMIbDhy8oSAghsKLFixcXAHDgAobHjyBDRpTQ4SKHAgNMMFzosAUEDCQybuwY8mNJiycPnFi5EqJEijgDABhKtOjDli9jVgSxoanTpxAsiJDJsWbNiwoANFDBc+WDC1MtZmXAtWvDGC2+jsAKgEGKrkfRPsiwdqmGu3jzxo3xYkIEoBgxQqzw1ySBoogBvCB8syIHAwJYWAXZWODjyJOvCvQAWXJmqwEBADs=",
    "ZM": b"R0lGODdhGAASAIUAABmKAO99AMNxAK5wAKRwAKBvAKNqAJdzAJhsAJdmAISEAIZzAI5yAJZoAI9oAEx7AFR2ADR/ADR+ACeEACeAACd/ABmJABmHABmGABmFABmDABmCABl/ABl+ABl7AH5sAHxVCHpxAHR0AHNzAGx1AHtVCFR1AEtvBGFYByFVAd4gEKwyDRQiAQ1FAQAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIjwABCBxIkKCFggMPIlwIQoWKFS5csAhAcSFDhxAlUgxg0SIGDhA+mOjQ8eLDiBMrlhzIwQEBBgcWhEBgYMTKgSdKlEDRokUKBUBvCmx4UqPKm0QzpuQotEIEDRgycLiwgUIFoQI9iCggYECCBiQmYB14QcIDDmOHYkS5EWtStkdXvjXKFOlaum7vLs1bdGlAADs=",
    "ZW": b"R0lGODdhGAASAIYAAP////zv7/Dw8O/v7/nf3+Hh4OHg3//SANDR0M/Qz8O/v7awsPGxpNu7bd+yAPGvr+6fn8ybAKmnoKmnn4CbAH+bAOyPj72WJNWGAMZ8AOZvb7RwG5CTkKKJEJyEELOPAKeGAI+Sj4CAgHKKAG6GAH9/gH1zcHtyb21wYGxuYHdrMHNnMORfX9VSIuFPT9dVAN5AQN41AN40ANwnANQAALxZML9eFrcrALErAM0pHX4QEGBAQV5AQTBPMCBGIHkQEJ8AAZ4AAZkAAQBkAABJAABGAAAAAQAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACwAAAAAGAASAEAIwQBDFBlCsKDBgwiHAAig4YWDCDUCAJhYwojFixgtAkDgI6FHhBMnEjCw4oDJkyhTmgzJ0sQNGTBjypw5cUAKEhVy6tzJc2fIBjMeTFTwg4bRo0iRTrRg48IGFhMF7AgCpKrVq1VZSuigsmtKAAl6fBxLkOUED17THmAJY+IJHDHiyp1LlyGMFhhywHBBYAAPIVgDAxGZAcQHBixFZFxsZKLQiRAALNCRtPJRlgAKqFDbNSqKERRCix5NejQHImTJBgQAOw==",
}

ORBIT_MAP = (
    b"R0lGODdhIAPYAIEAAEdxiiNTZQ0hOAAAACwAAAAAIAPYAEAI/wABCBRAsKDBgwgTKlzIUKFAAA0j"
    b"Spwo8SHFixgpWszIsePBjR5DZgQpsmTFgSZTNiSpsqVBli5dwoypciZNkzZvisyps6fPn0BpBhha"
    b"cKjRo0iTKl3K1KjOplCjSo0atKrVq1izat3KtavXr2CnCmBqEGpCswSnqk1acq3bt3DjygVLt25K"
    b"uHbl6j1Kt6ndvxT3ClZ6drDfsoYPk0UboLDUtIPvJp6MFrBVykgtj60sFrPnz6BDi1aL+K3Hxpud"
    b"IhzNurXrtQxRQ1a9euJi2i1Naw5rePXr38CDCx9OvDjfy0s1G1+OO6Po3dAds+2YPPV0hcyza9/O"
    b"HTnp6OBjcv8fn7h0ZumEw2eVXZS8+/fw4/ee3Vy9/fsH5cPHz7/9/PyI0Xeef3tJJlZD+iU4nkQH"
    b"9ucgfgq69uCEDBKVlm8FYheYhWcFaB2HEYYYH4LXkUgWhRPxZJeKddmEm3EPsVeWgPUBxSJdN970"
    b"Voz68fjbhWv5GJ+Q8BF5XIsogZcjiihyaN53KjHGpHoiLocecKdV+Rx2Tk7p5ZdgzjcgmA5qSd6V"
    b"umEVl4FORdbWmGTGKeecJpY4oGJ60UmdmXzWyNtxXfbkp4AmBWqdf3omquiiNJ7J6FZ9VvYoR+l9"
    b"KGOdh02q6aZ0Rpohp7YpCKpWJyLYaH6VotpYquWFauiosC7/6ilesUYkX61kdjmoeJjuauuruAbb"
    b"JJ/C9ureQg0WC5iEjcJp36rAKittbsdOW2hxGJVqLVCzZhrdkl6B25W4XJEb0l5GwmaVuVqxu6dc"
    b"QkLnLlbz/oRUuuThe2S4SW7rr0it/SvwwNt++uelBCdsq6XJKuzwwxDP1pWkEVeM4WMWZ6zxxhx3"
    b"7PHHIIcs8sgCV0fyySinrPKoBq+M5p3dZsdlzDTL/GXNOP9XlKY59+zzz0DT6pOMumrrUtBIJ630"
    b"0kw37bS3O7ss9dRUV211yAhX2F1sT1MM3ZZXE0jVoWGXzXCeiKbarLpiu0lqpGY7B3WWlfra9dgA"
    b"m3wz2k/e/w30u4LJHTCbF6v9l82qsuf34oxLVS+Bayd7lI8aJv6bvsQ51G/ebF/80ea7PV4Vi5gh"
    b"CxXm26GunerZsc6c678qVvlKoEsbaOPOni1csdVB2TbuwDcepdFxbxg8syQq3Kfusulc+PE4dzhW"
    b"8ZZBb/jKc2Xr64fTR973cFxbj7zvnEdLPZU/n/89+K6ab7z4PQtOWNbqMwot0a0KxVfuI8OvuGfd"
    b"A9BmmOe/7NVPf/QLFt9mxj+tAWpuJSsg8Qg4GR1V8H3OK9EBN6gmvF1NgpR5lgeHtr80nYso1+Og"
    b"Co8Gvu0pCoQGhJALh7cvwjkwgf8SXVB0aKPaWYZdwXGdWf9wiBMfAgaIwBEi+VrCw5+ITm8MnApI"
    b"EJa1GjWQI030SRZX6J3FTWtEYXPLxExnwhu6j4sF81nCRNW+M26wOUu0HBHRqD4RRcxK8kuh1ZZn"
    b"QTfSEVeIwx7y/ohBNRIyZVhSodAOycJFAg40jESZ8yJJyYy96HCWq+SwyqjJTnrykywbIShHScqd"
    b"GPEvW9RJKm+ySpq0MiavlMkpVzRLJEEkPLFkYi1xtEuw5LKUHdQjMNHnNgFyC4YhHKYZLeQX/M3w"
    b"ZUirFTKnSU0thbKagXweBNcnxvJh85vgtOZVwknOcprznOjcjzLXyc52uvOd8IynPKc2v/f8Dn4u"
    b"m2Onrjj/z40RTY7PFFvkLgVJgMKQQhhbGyMb1k9QddOgAU1cswbKyfWkL5IarN52iAlBfmq0hkOT"
    b"qD7zUs/PGAuKFCxdH+HGO5RCaoLaSyfe9GNRYV7EnBQNDTf9dB1HPjJzgKyWNlO6O6LK9GnQXOZR"
    b"XzNQbWZopCetaCOl6pVi5pQzS82qUGmo1UkWaqcwtRdDFZg/iHb1rJMs6ZrCk1AEdk1QBfWnS2On"
    b"OAoy6KpoLaBY2yrDiH7lf9Yz64/SmBmv0bVNVcxrVkuDKq6KsniKDVwEI0tZoIIUYKAsp0LDN9ag"
    b"VvazrGlsQ2+KVpWZFEgAjCJYw4pX0J6WjKqBKjzDiUjJ/5oImk4KkVJd2zn5jfanuDObT08oTL0x"
    b"57CVjZpT/fi8317Li/Vjam5i2jzeFpWzzuytc59SQj5yUJ2CtS6xYrrd3ahVpY5lLskoG17rlldP"
    b"dmrZXgUJwnuWNaOkPSjkSOlRYVF1uYW8rMZo21r00g1suG0Vft8LsdH8dKcX4p6/yLlcq7o1hnmU"
    b"r2wLx2CPYVhqWrWvTWu6zQuvlbgC7jDWFoxdw84OVmdNKknnyl0quvimEFWxadNzXWl+NjogSrFj"
    b"q1piHdN3QZvSlpDba8iWxre/LYaykT+o2xV3y5K9S+CnJOXXKSsvZwFco3dBdmPyjbjF9vWytYBn"
    b"OzBSjf/F70JU3iqsZCiqV83m9duawcvF5LCFVVKWTt+Geq4B4pmjfxvYrcirzM5K+NBfBLOiExTV"
    b"LlPZwjnmyp0hrekqPWyj+aVxHZHM6QlHyGLHDfCSJRm/C5caPNrJ52DLB9lovnpS2QQxgoeZtFvb"
    b"r8fUw/Rsy7panfr6hcY+tidXPVViv23Tyg71BaNN7Rta6mtFrnalHa3tblOX2UGZn7ffNNxxm7uv"
    b"cD53hrmt7v6Au93w3raURR3vetvbS7fZ8L33ze9++/vfAA+4wAce7kATXLnKgjZvDu5jwJ7Zyw20"
    b"47fFK99us3uvY4sjWSnO8fomueNxvSbIR45Pd9eZ5BX/X9bFi43ylod4ny4nNWxjTvOas5ZNNs+5"
    b"znfO8577/OdAPyrDh070ohv96EhPutKXnnSvMv3plya5UqFO9Tark5r3cXjKxaPxXHW96ugWMJfr"
    b"NmujQo8/ktX3m7cO9man0JmFTqmIHyrvwD6ItWrfm6XrcqCHt51SzsZqd53dxYse8sMk3mqnxXjj"
    b"dZ64kHSW++8YdqqJ1YyQ2a5K0GZu8Cgr3PEzzRON822o0Ba+ynmvWualPSYCz6iN5f6a5h0c4emm"
    b"pjbIDXkAPYhHnIuTU2yfvd+ZPPegPzYwvk3vYq9tULyClfN8dXuueca+X9HtbCwvsPFbrertLxhO"
    b"woa+/+mtzmezG6f43vcUk4FOqLrz/t1RJLw3H98X26JfyetP/znzyHqbt3biiJVuAPhf0td5p+dI"
    b"+peAqZd7LhdnjGVXaIJx0edZwqaAP2Z/uOd7g6N9eiaB3LaAgENY08aBFng8yHJ/w/ds3QSCdKY0"
    b"K3Vi9NZgnVcq2tWCJTgrtpFpAAZfMPN5B3Y3GjiCd3RzvdJU8XeDl+eBjcdWq2d5epVgqSVm95OC"
    b"5jFRsIeEY3ZME7hjL2KCNjhIDTcdS0iCWCg8kEEtMahrX8g0+Ud7YXgkvVWGQjdkdIRyEjVZcvhj"
    b"j8ZgMjVoZ8hyLCgneZhcElN7KhZjGYghZIOHyNSG+v8naGqmhyLzeyhIgGT4c7HBaZolWh3jht6S"
    b"TCi2hebnfQwYiKNEYScjhJ4DgZX4fWf2da3Ycg5oiDo2TaqHeLAlfuoCarXRcQUWiq/mP1EXeyfo"
    b"Kke4hsmmi10lPTr4g8fmhWVDd8hYNC7EP6kGhZK4Pt3ng9sVXNG1geS2amI4iH5kOJZ4a03zRolU"
    b"f+QIf8UmcJL2XVtzhAZ4iemXfEf3QGayQu0oPn+XX6NIf401R1RYW8sXi4T4j8iFkGMIXIuoa8ED"
    b"iJwEcgp5YPZYj8bzerImjBe5TQGYVwhXkdTliHuHWQapXx25QFd4dlWYWahhio9yju/jPayGTRIZ"
    b"hQP/OFjnp08wqY49KYjEeE/AVZKRZpM3GX6UkpI2pXu3h2fciGtrtXKQ6Hzu+HHgNI24+FzBp4zS"
    b"uIdyE2YiqYRbGY2beJTH94Kw2H8qOX9hSWQkWZVWhlNmSZRa2YRfOZcYKVBtiW1duXZLRVQf1ZBB"
    b"2Jc5uZciVJBV+JRW+XKxM2NpSIf/dy2+YZiIJltMCWPipXKIOYtmJZlPYmiUeZix5l/ZeDhd+JNT"
    b"+WInlDx5GZpuyZBISX0gGXbCp5iFkYub6ZqmOY+yGZQBSTMJB34C2H13pZv4Vn4fs3mmdh65aZfG"
    b"OSWn1j/R82VqtTCReZfPyYRsNIk4KFc393heQ5fZ/ymWLPVp6kdm9CaNeNeM45l4yrmc0ZmKHik5"
    b"xDN4QQaHafmZ7QmbwLlnNHVkramIAdqRmLKfv9lkTqZ49IR/C4eV9nk7cFl1jOOfCkqWE7gqCFdF"
    b"8yeTMwOaYQmEFOoop1hDEeoc4vdge8mGk2ZPRgaX4mmg9NifK+pmxghMXzegMBqj58mINFqEC7WV"
    b"zsl1ttdvMSOFi/aFdfhaz9dptEZwWQifvMmVtlmT0wdrJdpunuYwVVppirSdOWpiPUqd2KKWL+qd"
    b"5YlA2emlqDam22ih0/mldcmmVLqOaummCAqn6wZsJzl+I9preJqTZbeRbmijfvqnuyVdYXSZhGp4"
    b"hv/qfskYN/LXTozaqJ73qOeDgf2UlZWqqJT6lmt5QLk5bERIXEp5pZ65dIPaqcPom11kdKmqqnZa"
    b"g0QWqtTmdLAKb48Zb9lTprd6i7SKhr9abR9JmL16eDi6oU0nkMVqcbnqb6y6rM84qgP3qdBaraAn"
    b"q8t6rNZ6qVIpR9v6rT8qiuA6rtfareR6ruiaruq6ruzaru76rvAar+6KmvJarx4WpPaar+uFr0Rq"
    b"rvWnfNuTKTjUevgprvqaYUMnonmamfNaWAYbRqbSXKE4qXi5fQaKkyLITBZbsf0omJ2omuSJny1J"
    b"k5kIqNgKlR2bsruWsZTGYaV6pLGisjJrq4v5iDFTObM4G6hot6lIuJvDqaM5G7RbypeBxn7ctbAe"
    b"e6BCu7SYKitMq4+5+rMc+7RUi7EiV7VYm7VsBqxKOpha+7VgG7ZiO7ZkW7Zme7Zom7Zqu7Y3GBAA"
    b"Ow=="
)

# SGP4 propagation from python-sgp4 2.27 (comments condensed).
# The MIT License (MIT)
# Copyright © 2012–2016 Brandon Rhodes
#
# Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
from math import atan2, cos, fabs, pi, sin, sqrt

deg2rad = pi / 180.0
_nan = float("NaN")
false = (_nan, _nan, _nan)
true = True
twopi = 2.0 * pi


def _dpper(satrec, inclo, init, ep, inclp, nodep, argpp, mp, opsmode):
    e3 = satrec.e3
    ee2 = satrec.ee2
    peo = satrec.peo
    pgho = satrec.pgho
    pho = satrec.pho
    pinco = satrec.pinco
    plo = satrec.plo
    se2 = satrec.se2
    se3 = satrec.se3
    sgh2 = satrec.sgh2
    sgh3 = satrec.sgh3
    sgh4 = satrec.sgh4
    sh2 = satrec.sh2
    sh3 = satrec.sh3
    si2 = satrec.si2
    si3 = satrec.si3
    sl2 = satrec.sl2
    sl3 = satrec.sl3
    sl4 = satrec.sl4
    t = satrec.t
    xgh2 = satrec.xgh2
    xgh3 = satrec.xgh3
    xgh4 = satrec.xgh4
    xh2 = satrec.xh2
    xh3 = satrec.xh3
    xi2 = satrec.xi2
    xi3 = satrec.xi3
    xl2 = satrec.xl2
    xl3 = satrec.xl3
    xl4 = satrec.xl4
    zmol = satrec.zmol
    zmos = satrec.zmos
    zns = 1.19459e-05
    zes = 0.01675
    znl = 0.00015835218
    zel = 0.0549
    zm = zmos + zns * t
    if init == "y":
        zm = zmos
    zf = zm + 2.0 * zes * sin(zm)
    sinzf = sin(zf)
    f2 = 0.5 * sinzf * sinzf - 0.25
    f3 = -0.5 * sinzf * cos(zf)
    ses = se2 * f2 + se3 * f3
    sis = si2 * f2 + si3 * f3
    sls = sl2 * f2 + sl3 * f3 + sl4 * sinzf
    sghs = sgh2 * f2 + sgh3 * f3 + sgh4 * sinzf
    shs = sh2 * f2 + sh3 * f3
    zm = zmol + znl * t
    if init == "y":
        zm = zmol
    zf = zm + 2.0 * zel * sin(zm)
    sinzf = sin(zf)
    f2 = 0.5 * sinzf * sinzf - 0.25
    f3 = -0.5 * sinzf * cos(zf)
    sel = ee2 * f2 + e3 * f3
    sil = xi2 * f2 + xi3 * f3
    sll = xl2 * f2 + xl3 * f3 + xl4 * sinzf
    sghl = xgh2 * f2 + xgh3 * f3 + xgh4 * sinzf
    shll = xh2 * f2 + xh3 * f3
    pe = ses + sel
    pinc = sis + sil
    pl = sls + sll
    pgh = sghs + sghl
    ph = shs + shll
    if init == "n":
        pe = pe - peo
        pinc = pinc - pinco
        pl = pl - plo
        pgh = pgh - pgho
        ph = ph - pho
        inclp = inclp + pinc
        ep = ep + pe
        sinip = sin(inclp)
        cosip = cos(inclp)
        if inclp >= 0.2:
            ph /= sinip
            pgh -= cosip * ph
            argpp += pgh
            nodep += ph
            mp += pl
        else:
            sinop = sin(nodep)
            cosop = cos(nodep)
            alfdp = sinip * sinop
            betdp = sinip * cosop
            dalf = ph * cosop + pinc * cosip * sinop
            dbet = -ph * sinop + pinc * cosip * cosop
            alfdp = alfdp + dalf
            betdp = betdp + dbet
            nodep = nodep % twopi if nodep >= 0.0 else -(-nodep % twopi)
            if nodep < 0.0 and opsmode == "a":
                nodep = nodep + twopi
            xls = mp + argpp + pl + pgh + (cosip - pinc * sinip) * nodep
            xnoh = nodep
            nodep = atan2(alfdp, betdp)
            if nodep < 0.0 and opsmode == "a":
                nodep = nodep + twopi
            if fabs(xnoh - nodep) > pi:
                if nodep < xnoh:
                    nodep = nodep + twopi
                else:
                    nodep = nodep - twopi
            mp += pl
            argpp = xls - mp - cosip * nodep
    return (ep, inclp, nodep, argpp, mp)


def _dscom(
    epoch,
    ep,
    argpp,
    tc,
    inclp,
    nodep,
    np,
    e3,
    ee2,
    peo,
    pgho,
    pho,
    pinco,
    plo,
    se2,
    se3,
    sgh2,
    sgh3,
    sgh4,
    sh2,
    sh3,
    si2,
    si3,
    sl2,
    sl3,
    sl4,
    xgh2,
    xgh3,
    xgh4,
    xh2,
    xh3,
    xi2,
    xi3,
    xl2,
    xl3,
    xl4,
    zmol,
    zmos,
):
    zes = 0.01675
    zel = 0.0549
    c1ss = 2.9864797e-06
    c1l = 4.7968065e-07
    zsinis = 0.39785416
    zcosis = 0.91744867
    zcosgs = 0.1945905
    zsings = -0.98088458
    nm = np
    em = ep
    snodm = sin(nodep)
    cnodm = cos(nodep)
    sinomm = sin(argpp)
    cosomm = cos(argpp)
    sinim = sin(inclp)
    cosim = cos(inclp)
    emsq = em * em
    betasq = 1.0 - emsq
    rtemsq = sqrt(betasq)
    peo = 0.0
    pinco = 0.0
    plo = 0.0
    pgho = 0.0
    pho = 0.0
    day = epoch + 18261.5 + tc / 1440.0
    xnodce = (4.523602 - 0.00092422029 * day) % twopi
    stem = sin(xnodce)
    ctem = cos(xnodce)
    zcosil = 0.91375164 - 0.03568096 * ctem
    zsinil = sqrt(1.0 - zcosil * zcosil)
    zsinhl = 0.089683511 * stem / zsinil
    zcoshl = sqrt(1.0 - zsinhl * zsinhl)
    gam = 5.8351514 + 0.001944368 * day
    zx = 0.39785416 * stem / zsinil
    zy = zcoshl * ctem + 0.91744867 * zsinhl * stem
    zx = atan2(zx, zy)
    zx = gam + zx - xnodce
    zcosgl = cos(zx)
    zsingl = sin(zx)
    zcosg = zcosgs
    zsing = zsings
    zcosi = zcosis
    zsini = zsinis
    zcosh = cnodm
    zsinh = snodm
    cc = c1ss
    xnoi = 1.0 / nm
    for lsflg in (1, 2):
        a1 = zcosg * zcosh + zsing * zcosi * zsinh
        a3 = -zsing * zcosh + zcosg * zcosi * zsinh
        a7 = -zcosg * zsinh + zsing * zcosi * zcosh
        a8 = zsing * zsini
        a9 = zsing * zsinh + zcosg * zcosi * zcosh
        a10 = zcosg * zsini
        a2 = cosim * a7 + sinim * a8
        a4 = cosim * a9 + sinim * a10
        a5 = -sinim * a7 + cosim * a8
        a6 = -sinim * a9 + cosim * a10
        x1 = a1 * cosomm + a2 * sinomm
        x2 = a3 * cosomm + a4 * sinomm
        x3 = -a1 * sinomm + a2 * cosomm
        x4 = -a3 * sinomm + a4 * cosomm
        x5 = a5 * sinomm
        x6 = a6 * sinomm
        x7 = a5 * cosomm
        x8 = a6 * cosomm
        z31 = 12.0 * x1 * x1 - 3.0 * x3 * x3
        z32 = 24.0 * x1 * x2 - 6.0 * x3 * x4
        z33 = 12.0 * x2 * x2 - 3.0 * x4 * x4
        z1 = 3.0 * (a1 * a1 + a2 * a2) + z31 * emsq
        z2 = 6.0 * (a1 * a3 + a2 * a4) + z32 * emsq
        z3 = 3.0 * (a3 * a3 + a4 * a4) + z33 * emsq
        z11 = -6.0 * a1 * a5 + emsq * (-24.0 * x1 * x7 - 6.0 * x3 * x5)
        z12 = -6.0 * (a1 * a6 + a3 * a5) + emsq * (
            -24.0 * (x2 * x7 + x1 * x8) - 6.0 * (x3 * x6 + x4 * x5)
        )
        z13 = -6.0 * a3 * a6 + emsq * (-24.0 * x2 * x8 - 6.0 * x4 * x6)
        z21 = 6.0 * a2 * a5 + emsq * (24.0 * x1 * x5 - 6.0 * x3 * x7)
        z22 = 6.0 * (a4 * a5 + a2 * a6) + emsq * (
            24.0 * (x2 * x5 + x1 * x6) - 6.0 * (x4 * x7 + x3 * x8)
        )
        z23 = 6.0 * a4 * a6 + emsq * (24.0 * x2 * x6 - 6.0 * x4 * x8)
        z1 = z1 + z1 + betasq * z31
        z2 = z2 + z2 + betasq * z32
        z3 = z3 + z3 + betasq * z33
        s3 = cc * xnoi
        s2 = -0.5 * s3 / rtemsq
        s4 = s3 * rtemsq
        s1 = -15.0 * em * s4
        s5 = x1 * x3 + x2 * x4
        s6 = x2 * x3 + x1 * x4
        s7 = x2 * x4 - x1 * x3
        if lsflg == 1:
            ss1 = s1
            ss2 = s2
            ss3 = s3
            ss4 = s4
            ss5 = s5
            ss6 = s6
            ss7 = s7
            sz1 = z1
            sz2 = z2
            sz3 = z3
            sz11 = z11
            sz12 = z12
            sz13 = z13
            sz21 = z21
            sz22 = z22
            sz23 = z23
            sz31 = z31
            sz32 = z32
            sz33 = z33
            zcosg = zcosgl
            zsing = zsingl
            zcosi = zcosil
            zsini = zsinil
            zcosh = zcoshl * cnodm + zsinhl * snodm
            zsinh = snodm * zcoshl - cnodm * zsinhl
            cc = c1l
    zmol = (4.7199672 + 0.2299715 * day - gam) % twopi
    zmos = (6.2565837 + 0.017201977 * day) % twopi
    se2 = 2.0 * ss1 * ss6
    se3 = 2.0 * ss1 * ss7
    si2 = 2.0 * ss2 * sz12
    si3 = 2.0 * ss2 * (sz13 - sz11)
    sl2 = -2.0 * ss3 * sz2
    sl3 = -2.0 * ss3 * (sz3 - sz1)
    sl4 = -2.0 * ss3 * (-21.0 - 9.0 * emsq) * zes
    sgh2 = 2.0 * ss4 * sz32
    sgh3 = 2.0 * ss4 * (sz33 - sz31)
    sgh4 = -18.0 * ss4 * zes
    sh2 = -2.0 * ss2 * sz22
    sh3 = -2.0 * ss2 * (sz23 - sz21)
    ee2 = 2.0 * s1 * s6
    e3 = 2.0 * s1 * s7
    xi2 = 2.0 * s2 * z12
    xi3 = 2.0 * s2 * (z13 - z11)
    xl2 = -2.0 * s3 * z2
    xl3 = -2.0 * s3 * (z3 - z1)
    xl4 = -2.0 * s3 * (-21.0 - 9.0 * emsq) * zel
    xgh2 = 2.0 * s4 * z32
    xgh3 = 2.0 * s4 * (z33 - z31)
    xgh4 = -18.0 * s4 * zel
    xh2 = -2.0 * s2 * z22
    xh3 = -2.0 * s2 * (z23 - z21)
    return (
        snodm,
        cnodm,
        sinim,
        cosim,
        sinomm,
        cosomm,
        day,
        e3,
        ee2,
        em,
        emsq,
        gam,
        peo,
        pgho,
        pho,
        pinco,
        plo,
        rtemsq,
        se2,
        se3,
        sgh2,
        sgh3,
        sgh4,
        sh2,
        sh3,
        si2,
        si3,
        sl2,
        sl3,
        sl4,
        s1,
        s2,
        s3,
        s4,
        s5,
        s6,
        s7,
        ss1,
        ss2,
        ss3,
        ss4,
        ss5,
        ss6,
        ss7,
        sz1,
        sz2,
        sz3,
        sz11,
        sz12,
        sz13,
        sz21,
        sz22,
        sz23,
        sz31,
        sz32,
        sz33,
        xgh2,
        xgh3,
        xgh4,
        xh2,
        xh3,
        xi2,
        xi3,
        xl2,
        xl3,
        xl4,
        nm,
        z1,
        z2,
        z3,
        z11,
        z12,
        z13,
        z21,
        z22,
        z23,
        z31,
        z32,
        z33,
        zmol,
        zmos,
    )


def _dsinit(
    xke,
    cosim,
    emsq,
    argpo,
    s1,
    s2,
    s3,
    s4,
    s5,
    sinim,
    ss1,
    ss2,
    ss3,
    ss4,
    ss5,
    sz1,
    sz3,
    sz11,
    sz13,
    sz21,
    sz23,
    sz31,
    sz33,
    t,
    tc,
    gsto,
    mo,
    mdot,
    no,
    nodeo,
    nodedot,
    xpidot,
    z1,
    z3,
    z11,
    z13,
    z21,
    z23,
    z31,
    z33,
    ecco,
    eccsq,
    em,
    argpm,
    inclm,
    mm,
    nm,
    nodem,
    irez,
    atime,
    d2201,
    d2211,
    d3210,
    d3222,
    d4410,
    d4422,
    d5220,
    d5232,
    d5421,
    d5433,
    dedt,
    didt,
    dmdt,
    dnodt,
    domdt,
    del1,
    del2,
    del3,
    xfact,
    xlamo,
    xli,
    xni,
):
    q22 = 1.7891679e-06
    q31 = 2.1460748e-06
    q33 = 2.2123015e-07
    root22 = 1.7891679e-06
    root44 = 7.3636953e-09
    root54 = 2.1765803e-09
    rptim = 0.0043752690880113
    root32 = 3.7393792e-07
    root52 = 1.1428639e-07
    x2o3 = 2.0 / 3.0
    znl = 0.00015835218
    zns = 1.19459e-05
    irez = 0
    if 0.0034906585 < nm < 0.0052359877:
        irez = 1
    if 0.00826 <= nm <= 0.00924 and em >= 0.5:
        irez = 2
    ses = ss1 * zns * ss5
    sis = ss2 * zns * (sz11 + sz13)
    sls = -zns * ss3 * (sz1 + sz3 - 14.0 - 6.0 * emsq)
    sghs = ss4 * zns * (sz31 + sz33 - 6.0)
    shs = -zns * ss2 * (sz21 + sz23)
    if inclm < 0.052359877 or inclm > pi - 0.052359877:
        shs = 0.0
    if sinim != 0.0:
        shs = shs / sinim
    sgs = sghs - cosim * shs
    dedt = ses + s1 * znl * s5
    didt = sis + s2 * znl * (z11 + z13)
    dmdt = sls - znl * s3 * (z1 + z3 - 14.0 - 6.0 * emsq)
    sghl = s4 * znl * (z31 + z33 - 6.0)
    shll = -znl * s2 * (z21 + z23)
    if inclm < 0.052359877 or inclm > pi - 0.052359877:
        shll = 0.0
    domdt = sgs + sghl
    dnodt = shs
    if sinim != 0.0:
        domdt = domdt - cosim / sinim * shll
        dnodt = dnodt + shll / sinim
    dndt = 0.0
    theta = (gsto + tc * rptim) % twopi
    em = em + dedt * t
    inclm = inclm + didt * t
    argpm = argpm + domdt * t
    nodem = nodem + dnodt * t
    mm = mm + dmdt * t
    if irez != 0:
        aonv = pow(nm / xke, x2o3)
        if irez == 2:
            cosisq = cosim * cosim
            emo = em
            em = ecco
            emsqo = emsq
            emsq = eccsq
            eoc = em * emsq
            g201 = -0.306 - (em - 0.64) * 0.44
            if em <= 0.65:
                g211 = 3.616 - 13.247 * em + 16.29 * emsq
                g310 = -19.302 + 117.39 * em - 228.419 * emsq + 156.591 * eoc
                g322 = -18.9068 + 109.7927 * em - 214.6334 * emsq + 146.5816 * eoc
                g410 = -41.122 + 242.694 * em - 471.094 * emsq + 313.953 * eoc
                g422 = -146.407 + 841.88 * em - 1629.014 * emsq + 1083.435 * eoc
                g520 = -532.114 + 3017.977 * em - 5740.032 * emsq + 3708.276 * eoc
            else:
                g211 = -72.099 + 331.819 * em - 508.738 * emsq + 266.724 * eoc
                g310 = -346.844 + 1582.851 * em - 2415.925 * emsq + 1246.113 * eoc
                g322 = -342.585 + 1554.908 * em - 2366.899 * emsq + 1215.972 * eoc
                g410 = -1052.797 + 4758.686 * em - 7193.992 * emsq + 3651.957 * eoc
                g422 = -3581.69 + 16178.11 * em - 24462.77 * emsq + 12422.52 * eoc
                if em > 0.715:
                    g520 = -5149.66 + 29936.92 * em - 54087.36 * emsq + 31324.56 * eoc
                else:
                    g520 = 1464.74 - 4664.75 * em + 3763.64 * emsq
            if em < 0.7:
                g533 = -919.2277 + 4988.61 * em - 9064.77 * emsq + 5542.21 * eoc
                g521 = -822.71072 + 4568.6173 * em - 8491.4146 * emsq + 5337.524 * eoc
                g532 = -853.666 + 4690.25 * em - 8624.77 * emsq + 5341.4 * eoc
            else:
                g533 = -37995.78 + 161616.52 * em - 229838.2 * emsq + 109377.94 * eoc
                g521 = -51752.104 + 218913.95 * em - 309468.16 * emsq + 146349.42 * eoc
                g532 = -40023.88 + 170470.89 * em - 242699.48 * emsq + 115605.82 * eoc
            sini2 = sinim * sinim
            f220 = 0.75 * (1.0 + 2.0 * cosim + cosisq)
            f221 = 1.5 * sini2
            f321 = 1.875 * sinim * (1.0 - 2.0 * cosim - 3.0 * cosisq)
            f322 = -1.875 * sinim * (1.0 + 2.0 * cosim - 3.0 * cosisq)
            f441 = 35.0 * sini2 * f220
            f442 = 39.375 * sini2 * sini2
            f522 = (
                9.84375
                * sinim
                * (
                    sini2 * (1.0 - 2.0 * cosim - 5.0 * cosisq)
                    + 0.33333333 * (-2.0 + 4.0 * cosim + 6.0 * cosisq)
                )
            )
            f523 = sinim * (
                4.92187512 * sini2 * (-2.0 - 4.0 * cosim + 10.0 * cosisq)
                + 6.56250012 * (1.0 + 2.0 * cosim - 3.0 * cosisq)
            )
            f542 = (
                29.53125
                * sinim
                * (2.0 - 8.0 * cosim + cosisq * (-12.0 + 8.0 * cosim + 10.0 * cosisq))
            )
            f543 = (
                29.53125
                * sinim
                * (-2.0 - 8.0 * cosim + cosisq * (12.0 + 8.0 * cosim - 10.0 * cosisq))
            )
            xno2 = nm * nm
            ainv2 = aonv * aonv
            temp1 = 3.0 * xno2 * ainv2
            temp = temp1 * root22
            d2201 = temp * f220 * g201
            d2211 = temp * f221 * g211
            temp1 = temp1 * aonv
            temp = temp1 * root32
            d3210 = temp * f321 * g310
            d3222 = temp * f322 * g322
            temp1 = temp1 * aonv
            temp = 2.0 * temp1 * root44
            d4410 = temp * f441 * g410
            d4422 = temp * f442 * g422
            temp1 = temp1 * aonv
            temp = temp1 * root52
            d5220 = temp * f522 * g520
            d5232 = temp * f523 * g532
            temp = 2.0 * temp1 * root54
            d5421 = temp * f542 * g521
            d5433 = temp * f543 * g533
            xlamo = (mo + nodeo + nodeo - theta - theta) % twopi
            xfact = mdot + dmdt + 2.0 * (nodedot + dnodt - rptim) - no
            em = emo
            emsq = emsqo
        if irez == 1:
            g200 = 1.0 + emsq * (-2.5 + 0.8125 * emsq)
            g310 = 1.0 + 2.0 * emsq
            g300 = 1.0 + emsq * (-6.0 + 6.60937 * emsq)
            f220 = 0.75 * (1.0 + cosim) * (1.0 + cosim)
            f311 = 0.9375 * sinim * sinim * (1.0 + 3.0 * cosim) - 0.75 * (1.0 + cosim)
            f330 = 1.0 + cosim
            f330 = 1.875 * f330 * f330 * f330
            del1 = 3.0 * nm * nm * aonv * aonv
            del2 = 2.0 * del1 * f220 * g200 * q22
            del3 = 3.0 * del1 * f330 * g300 * q33 * aonv
            del1 = del1 * f311 * g310 * q31 * aonv
            xlamo = (mo + nodeo + argpo - theta) % twopi
            xfact = mdot + xpidot - rptim + dmdt + domdt + dnodt - no
        xli = xlamo
        xni = no
        atime = 0.0
        nm = no + dndt
    return (
        em,
        argpm,
        inclm,
        mm,
        nm,
        nodem,
        irez,
        atime,
        d2201,
        d2211,
        d3210,
        d3222,
        d4410,
        d4422,
        d5220,
        d5232,
        d5421,
        d5433,
        dedt,
        didt,
        dmdt,
        dndt,
        dnodt,
        domdt,
        del1,
        del2,
        del3,
        xfact,
        xlamo,
        xli,
        xni,
    )


def _dspace(
    irez,
    d2201,
    d2211,
    d3210,
    d3222,
    d4410,
    d4422,
    d5220,
    d5232,
    d5421,
    d5433,
    dedt,
    del1,
    del2,
    del3,
    didt,
    dmdt,
    dnodt,
    domdt,
    argpo,
    argpdot,
    t,
    tc,
    gsto,
    xfact,
    xlamo,
    no,
    atime,
    em,
    argpm,
    inclm,
    xli,
    mm,
    xni,
    nodem,
    nm,
):
    fasx2 = 0.13130908
    fasx4 = 2.8843198
    fasx6 = 0.37448087
    g22 = 5.7686396
    g32 = 0.95240898
    g44 = 1.8014998
    g52 = 1.050833
    g54 = 4.4108898
    rptim = 0.0043752690880113
    stepp = 720.0
    stepn = -720.0
    step2 = 259200.0
    dndt = 0.0
    theta = (gsto + tc * rptim) % twopi
    em = em + dedt * t
    inclm = inclm + didt * t
    argpm = argpm + domdt * t
    nodem = nodem + dnodt * t
    mm = mm + dmdt * t
    ft = 0.0
    if irez != 0:
        if atime == 0.0 or t * atime <= 0.0 or fabs(t) < fabs(atime):
            atime = 0.0
            xni = no
            xli = xlamo
        if t > 0.0:
            delt = stepp
        else:
            delt = stepn
        iretn = 381
        while iretn == 381:
            if irez != 2:
                xndt = (
                    del1 * sin(xli - fasx2)
                    + del2 * sin(2.0 * (xli - fasx4))
                    + del3 * sin(3.0 * (xli - fasx6))
                )
                xldot = xni + xfact
                xnddt = (
                    del1 * cos(xli - fasx2)
                    + 2.0 * del2 * cos(2.0 * (xli - fasx4))
                    + 3.0 * del3 * cos(3.0 * (xli - fasx6))
                )
                xnddt = xnddt * xldot
            else:
                xomi = argpo + argpdot * atime
                x2omi = xomi + xomi
                x2li = xli + xli
                xndt = (
                    d2201 * sin(x2omi + xli - g22)
                    + d2211 * sin(xli - g22)
                    + d3210 * sin(xomi + xli - g32)
                    + d3222 * sin(-xomi + xli - g32)
                    + d4410 * sin(x2omi + x2li - g44)
                    + d4422 * sin(x2li - g44)
                    + d5220 * sin(xomi + xli - g52)
                    + d5232 * sin(-xomi + xli - g52)
                    + d5421 * sin(xomi + x2li - g54)
                    + d5433 * sin(-xomi + x2li - g54)
                )
                xldot = xni + xfact
                xnddt = (
                    d2201 * cos(x2omi + xli - g22)
                    + d2211 * cos(xli - g22)
                    + d3210 * cos(xomi + xli - g32)
                    + d3222 * cos(-xomi + xli - g32)
                    + d5220 * cos(xomi + xli - g52)
                    + d5232 * cos(-xomi + xli - g52)
                    + 2.0
                    * (
                        d4410 * cos(x2omi + x2li - g44)
                        + d4422 * cos(x2li - g44)
                        + d5421 * cos(xomi + x2li - g54)
                        + d5433 * cos(-xomi + x2li - g54)
                    )
                )
                xnddt = xnddt * xldot
            if fabs(t - atime) >= stepp:
                iretn = 381
            else:
                ft = t - atime
                iretn = 0
            if iretn == 381:
                xli = xli + xldot * delt + xndt * step2
                xni = xni + xndt * delt + xnddt * step2
                atime = atime + delt
        nm = xni + xndt * ft + xnddt * ft * ft * 0.5
        xl = xli + xldot * ft + xndt * ft * ft * 0.5
        if irez != 1:
            mm = xl - 2.0 * nodem + 2.0 * theta
            dndt = nm - no
        else:
            mm = xl - nodem - argpm + theta
            dndt = nm - no
        nm = no + dndt
    return (atime, em, argpm, inclm, xli, mm, xni, nodem, dndt, nm)


def _initl(xke, j2, ecco, epoch, inclo, no, method, opsmode):
    x2o3 = 2.0 / 3.0
    eccsq = ecco * ecco
    omeosq = 1.0 - eccsq
    rteosq = sqrt(omeosq)
    cosio = cos(inclo)
    cosio2 = cosio * cosio
    ak = pow(xke / no, x2o3)
    d1 = 0.75 * j2 * (3.0 * cosio2 - 1.0) / (rteosq * omeosq)
    del_ = d1 / (ak * ak)
    adel = ak * (1.0 - del_ * del_ - del_ * (1.0 / 3.0 + 134.0 * del_ * del_ / 81.0))
    del_ = d1 / (adel * adel)
    no = no / (1.0 + del_)
    ao = pow(xke / no, x2o3)
    sinio = sin(inclo)
    po = ao * omeosq
    con42 = 1.0 - 5.0 * cosio2
    con41 = -con42 - cosio2 - cosio2
    ainv = 1.0 / ao
    posq = po * po
    rp = ao * (1.0 - ecco)
    method = "n"
    if opsmode == "a":
        ts70 = epoch - 7305.0
        ds70 = (ts70 + 1e-08) // 1.0
        tfrac = ts70 - ds70
        c1 = 0.017202791694070362
        thgr70 = 1.7321343856509375
        fk5r = 5.075514194322695e-15
        c1p2p = c1 + twopi
        gsto = (thgr70 + c1 * ds70 + c1p2p * tfrac + ts70 * ts70 * fk5r) % twopi
        if gsto < 0.0:
            gsto = gsto + twopi
    else:
        gsto = _gstime(epoch + 2433281.5)
    return (
        no,
        method,
        ainv,
        ao,
        con41,
        con42,
        cosio,
        cosio2,
        eccsq,
        omeosq,
        posq,
        rp,
        rteosq,
        sinio,
        gsto,
    )


def sgp4init(
    whichconst,
    opsmode,
    satn,
    epoch,
    xbstar,
    xndot,
    xnddot,
    xecco,
    xargpo,
    xinclo,
    xmo,
    xno_kozai,
    xnodeo,
    satrec,
):
    temp4 = 1.5e-12
    satrec.isimp = 0
    satrec.method = "n"
    satrec.aycof = 0.0
    satrec.con41 = 0.0
    satrec.cc1 = 0.0
    satrec.cc4 = 0.0
    satrec.cc5 = 0.0
    satrec.d2 = 0.0
    satrec.d3 = 0.0
    satrec.d4 = 0.0
    satrec.delmo = 0.0
    satrec.eta = 0.0
    satrec.argpdot = 0.0
    satrec.omgcof = 0.0
    satrec.sinmao = 0.0
    satrec.t = 0.0
    satrec.t2cof = 0.0
    satrec.t3cof = 0.0
    satrec.t4cof = 0.0
    satrec.t5cof = 0.0
    satrec.x1mth2 = 0.0
    satrec.x7thm1 = 0.0
    satrec.mdot = 0.0
    satrec.nodedot = 0.0
    satrec.xlcof = 0.0
    satrec.xmcof = 0.0
    satrec.nodecf = 0.0
    satrec.irez = 0
    satrec.d2201 = 0.0
    satrec.d2211 = 0.0
    satrec.d3210 = 0.0
    satrec.d3222 = 0.0
    satrec.d4410 = 0.0
    satrec.d4422 = 0.0
    satrec.d5220 = 0.0
    satrec.d5232 = 0.0
    satrec.d5421 = 0.0
    satrec.d5433 = 0.0
    satrec.dedt = 0.0
    satrec.del1 = 0.0
    satrec.del2 = 0.0
    satrec.del3 = 0.0
    satrec.didt = 0.0
    satrec.dmdt = 0.0
    satrec.dnodt = 0.0
    satrec.domdt = 0.0
    satrec.e3 = 0.0
    satrec.ee2 = 0.0
    satrec.peo = 0.0
    satrec.pgho = 0.0
    satrec.pho = 0.0
    satrec.pinco = 0.0
    satrec.plo = 0.0
    satrec.se2 = 0.0
    satrec.se3 = 0.0
    satrec.sgh2 = 0.0
    satrec.sgh3 = 0.0
    satrec.sgh4 = 0.0
    satrec.sh2 = 0.0
    satrec.sh3 = 0.0
    satrec.si2 = 0.0
    satrec.si3 = 0.0
    satrec.sl2 = 0.0
    satrec.sl3 = 0.0
    satrec.sl4 = 0.0
    satrec.gsto = 0.0
    satrec.xfact = 0.0
    satrec.xgh2 = 0.0
    satrec.xgh3 = 0.0
    satrec.xgh4 = 0.0
    satrec.xh2 = 0.0
    satrec.xh3 = 0.0
    satrec.xi2 = 0.0
    satrec.xi3 = 0.0
    satrec.xl2 = 0.0
    satrec.xl3 = 0.0
    satrec.xl4 = 0.0
    satrec.xlamo = 0.0
    satrec.zmol = 0.0
    satrec.zmos = 0.0
    satrec.atime = 0.0
    satrec.xli = 0.0
    satrec.xni = 0.0
    (
        satrec.tumin,
        satrec.mu,
        satrec.radiusearthkm,
        satrec.xke,
        satrec.j2,
        satrec.j3,
        satrec.j4,
        satrec.j3oj2,
    ) = whichconst
    if isinstance(satn, int):
        satn = str(satn)
    satrec.error = 0
    satrec.operationmode = opsmode
    satrec.satnum_str = satn
    satrec.classification = "U"
    satrec.bstar = xbstar
    satrec.ndot = xndot
    satrec.nddot = xnddot
    satrec.ecco = xecco
    satrec.argpo = xargpo
    satrec.inclo = xinclo
    satrec.mo = xmo
    satrec.no_kozai = xno_kozai
    satrec.nodeo = xnodeo
    satrec.am = 0.0
    satrec.em = 0.0
    satrec.im = 0.0
    satrec.Om = 0.0
    satrec.mm = 0.0
    satrec.nm = 0.0
    ss = 78.0 / satrec.radiusearthkm + 1.0
    qzms2ttemp = (120.0 - 78.0) / satrec.radiusearthkm
    qzms2t = qzms2ttemp * qzms2ttemp * qzms2ttemp * qzms2ttemp
    x2o3 = 2.0 / 3.0
    satrec.init = "y"
    satrec.t = 0.0
    (
        satrec.no_unkozai,
        method,
        ainv,
        ao,
        satrec.con41,
        con42,
        cosio,
        cosio2,
        eccsq,
        omeosq,
        posq,
        rp,
        rteosq,
        sinio,
        satrec.gsto,
    ) = _initl(
        satrec.xke,
        satrec.j2,
        satrec.ecco,
        epoch,
        satrec.inclo,
        satrec.no_kozai,
        satrec.method,
        satrec.operationmode,
    )
    satrec.a = pow(satrec.no_unkozai * satrec.tumin, -2.0 / 3.0)
    satrec.alta = satrec.a * (1.0 + satrec.ecco) - 1.0
    satrec.altp = satrec.a * (1.0 - satrec.ecco) - 1.0
    if omeosq >= 0.0 or satrec.no_unkozai >= 0.0:
        satrec.isimp = 0
        if rp < 220.0 / satrec.radiusearthkm + 1.0:
            satrec.isimp = 1
        sfour = ss
        qzms24 = qzms2t
        perige = (rp - 1.0) * satrec.radiusearthkm
        if perige < 156.0:
            sfour = perige - 78.0
            if perige < 98.0:
                sfour = 20.0
            qzms24temp = (120.0 - sfour) / satrec.radiusearthkm
            qzms24 = qzms24temp * qzms24temp * qzms24temp * qzms24temp
            sfour = sfour / satrec.radiusearthkm + 1.0
        pinvsq = 1.0 / posq
        tsi = 1.0 / (ao - sfour)
        satrec.eta = ao * satrec.ecco * tsi
        etasq = satrec.eta * satrec.eta
        eeta = satrec.ecco * satrec.eta
        psisq = fabs(1.0 - etasq)
        coef = qzms24 * pow(tsi, 4.0)
        coef1 = coef / pow(psisq, 3.5)
        cc2 = (
            coef1
            * satrec.no_unkozai
            * (
                ao * (1.0 + 1.5 * etasq + eeta * (4.0 + etasq))
                + 0.375
                * satrec.j2
                * tsi
                / psisq
                * satrec.con41
                * (8.0 + 3.0 * etasq * (8.0 + etasq))
            )
        )
        satrec.cc1 = satrec.bstar * cc2
        cc3 = 0.0
        if satrec.ecco > 0.0001:
            cc3 = (
                -2.0
                * coef
                * tsi
                * satrec.j3oj2
                * satrec.no_unkozai
                * sinio
                / satrec.ecco
            )
        satrec.x1mth2 = 1.0 - cosio2
        satrec.cc4 = (
            2.0
            * satrec.no_unkozai
            * coef1
            * ao
            * omeosq
            * (
                satrec.eta * (2.0 + 0.5 * etasq)
                + satrec.ecco * (0.5 + 2.0 * etasq)
                - satrec.j2
                * tsi
                / (ao * psisq)
                * (
                    -3.0
                    * satrec.con41
                    * (1.0 - 2.0 * eeta + etasq * (1.5 - 0.5 * eeta))
                    + 0.75
                    * satrec.x1mth2
                    * (2.0 * etasq - eeta * (1.0 + etasq))
                    * cos(2.0 * satrec.argpo)
                )
            )
        )
        satrec.cc5 = (
            2.0 * coef1 * ao * omeosq * (1.0 + 2.75 * (etasq + eeta) + eeta * etasq)
        )
        cosio4 = cosio2 * cosio2
        temp1 = 1.5 * satrec.j2 * pinvsq * satrec.no_unkozai
        temp2 = 0.5 * temp1 * satrec.j2 * pinvsq
        temp3 = -0.46875 * satrec.j4 * pinvsq * pinvsq * satrec.no_unkozai
        satrec.mdot = (
            satrec.no_unkozai
            + 0.5 * temp1 * rteosq * satrec.con41
            + 0.0625 * temp2 * rteosq * (13.0 - 78.0 * cosio2 + 137.0 * cosio4)
        )
        satrec.argpdot = (
            -0.5 * temp1 * con42
            + 0.0625 * temp2 * (7.0 - 114.0 * cosio2 + 395.0 * cosio4)
            + temp3 * (3.0 - 36.0 * cosio2 + 49.0 * cosio4)
        )
        xhdot1 = -temp1 * cosio
        satrec.nodedot = (
            xhdot1
            + (0.5 * temp2 * (4.0 - 19.0 * cosio2) + 2.0 * temp3 * (3.0 - 7.0 * cosio2))
            * cosio
        )
        xpidot = satrec.argpdot + satrec.nodedot
        satrec.omgcof = satrec.bstar * cc3 * cos(satrec.argpo)
        satrec.xmcof = 0.0
        if satrec.ecco > 0.0001:
            satrec.xmcof = -x2o3 * coef * satrec.bstar / eeta
        satrec.nodecf = 3.5 * omeosq * xhdot1 * satrec.cc1
        satrec.t2cof = 1.5 * satrec.cc1
        if fabs(cosio + 1.0) > 1.5e-12:
            satrec.xlcof = (
                -0.25 * satrec.j3oj2 * sinio * (3.0 + 5.0 * cosio) / (1.0 + cosio)
            )
        else:
            satrec.xlcof = -0.25 * satrec.j3oj2 * sinio * (3.0 + 5.0 * cosio) / temp4
        satrec.aycof = -0.5 * satrec.j3oj2 * sinio
        delmotemp = 1.0 + satrec.eta * cos(satrec.mo)
        satrec.delmo = delmotemp * delmotemp * delmotemp
        satrec.sinmao = sin(satrec.mo)
        satrec.x7thm1 = 7.0 * cosio2 - 1.0
        if 2 * pi / satrec.no_unkozai >= 225.0:
            satrec.method = "d"
            satrec.isimp = 1
            tc = 0.0
            inclm = satrec.inclo
            (
                snodm,
                cnodm,
                sinim,
                cosim,
                sinomm,
                cosomm,
                day,
                satrec.e3,
                satrec.ee2,
                em,
                emsq,
                gam,
                satrec.peo,
                satrec.pgho,
                satrec.pho,
                satrec.pinco,
                satrec.plo,
                rtemsq,
                satrec.se2,
                satrec.se3,
                satrec.sgh2,
                satrec.sgh3,
                satrec.sgh4,
                satrec.sh2,
                satrec.sh3,
                satrec.si2,
                satrec.si3,
                satrec.sl2,
                satrec.sl3,
                satrec.sl4,
                s1,
                s2,
                s3,
                s4,
                s5,
                s6,
                s7,
                ss1,
                ss2,
                ss3,
                ss4,
                ss5,
                ss6,
                ss7,
                sz1,
                sz2,
                sz3,
                sz11,
                sz12,
                sz13,
                sz21,
                sz22,
                sz23,
                sz31,
                sz32,
                sz33,
                satrec.xgh2,
                satrec.xgh3,
                satrec.xgh4,
                satrec.xh2,
                satrec.xh3,
                satrec.xi2,
                satrec.xi3,
                satrec.xl2,
                satrec.xl3,
                satrec.xl4,
                nm,
                z1,
                z2,
                z3,
                z11,
                z12,
                z13,
                z21,
                z22,
                z23,
                z31,
                z32,
                z33,
                satrec.zmol,
                satrec.zmos,
            ) = _dscom(
                epoch,
                satrec.ecco,
                satrec.argpo,
                tc,
                satrec.inclo,
                satrec.nodeo,
                satrec.no_unkozai,
                satrec.e3,
                satrec.ee2,
                satrec.peo,
                satrec.pgho,
                satrec.pho,
                satrec.pinco,
                satrec.plo,
                satrec.se2,
                satrec.se3,
                satrec.sgh2,
                satrec.sgh3,
                satrec.sgh4,
                satrec.sh2,
                satrec.sh3,
                satrec.si2,
                satrec.si3,
                satrec.sl2,
                satrec.sl3,
                satrec.sl4,
                satrec.xgh2,
                satrec.xgh3,
                satrec.xgh4,
                satrec.xh2,
                satrec.xh3,
                satrec.xi2,
                satrec.xi3,
                satrec.xl2,
                satrec.xl3,
                satrec.xl4,
                satrec.zmol,
                satrec.zmos,
            )
            satrec.ecco, satrec.inclo, satrec.nodeo, satrec.argpo, satrec.mo = _dpper(
                satrec,
                inclm,
                satrec.init,
                satrec.ecco,
                satrec.inclo,
                satrec.nodeo,
                satrec.argpo,
                satrec.mo,
                satrec.operationmode,
            )
            argpm = 0.0
            nodem = 0.0
            mm = 0.0
            (
                em,
                argpm,
                inclm,
                mm,
                nm,
                nodem,
                satrec.irez,
                satrec.atime,
                satrec.d2201,
                satrec.d2211,
                satrec.d3210,
                satrec.d3222,
                satrec.d4410,
                satrec.d4422,
                satrec.d5220,
                satrec.d5232,
                satrec.d5421,
                satrec.d5433,
                satrec.dedt,
                satrec.didt,
                satrec.dmdt,
                dndt,
                satrec.dnodt,
                satrec.domdt,
                satrec.del1,
                satrec.del2,
                satrec.del3,
                satrec.xfact,
                satrec.xlamo,
                satrec.xli,
                satrec.xni,
            ) = _dsinit(
                satrec.xke,
                cosim,
                emsq,
                satrec.argpo,
                s1,
                s2,
                s3,
                s4,
                s5,
                sinim,
                ss1,
                ss2,
                ss3,
                ss4,
                ss5,
                sz1,
                sz3,
                sz11,
                sz13,
                sz21,
                sz23,
                sz31,
                sz33,
                satrec.t,
                tc,
                satrec.gsto,
                satrec.mo,
                satrec.mdot,
                satrec.no_unkozai,
                satrec.nodeo,
                satrec.nodedot,
                xpidot,
                z1,
                z3,
                z11,
                z13,
                z21,
                z23,
                z31,
                z33,
                satrec.ecco,
                eccsq,
                em,
                argpm,
                inclm,
                mm,
                nm,
                nodem,
                satrec.irez,
                satrec.atime,
                satrec.d2201,
                satrec.d2211,
                satrec.d3210,
                satrec.d3222,
                satrec.d4410,
                satrec.d4422,
                satrec.d5220,
                satrec.d5232,
                satrec.d5421,
                satrec.d5433,
                satrec.dedt,
                satrec.didt,
                satrec.dmdt,
                satrec.dnodt,
                satrec.domdt,
                satrec.del1,
                satrec.del2,
                satrec.del3,
                satrec.xfact,
                satrec.xlamo,
                satrec.xli,
                satrec.xni,
            )
        if satrec.isimp != 1:
            cc1sq = satrec.cc1 * satrec.cc1
            satrec.d2 = 4.0 * ao * tsi * cc1sq
            temp = satrec.d2 * tsi * satrec.cc1 / 3.0
            satrec.d3 = (17.0 * ao + sfour) * temp
            satrec.d4 = 0.5 * temp * ao * tsi * (221.0 * ao + 31.0 * sfour) * satrec.cc1
            satrec.t3cof = satrec.d2 + 2.0 * cc1sq
            satrec.t4cof = 0.25 * (
                3.0 * satrec.d3 + satrec.cc1 * (12.0 * satrec.d2 + 10.0 * cc1sq)
            )
            satrec.t5cof = 0.2 * (
                3.0 * satrec.d4
                + 12.0 * satrec.cc1 * satrec.d3
                + 6.0 * satrec.d2 * satrec.d2
                + 15.0 * cc1sq * (2.0 * satrec.d2 + cc1sq)
            )
    sgp4(satrec, 0.0, whichconst)
    satrec.init = "n"
    return true


def sgp4(satrec, tsince, whichconst=None):
    mrt = 0.0
    temp4 = 1.5e-12
    twopi = 2.0 * pi
    x2o3 = 2.0 / 3.0
    vkmpersec = satrec.radiusearthkm * satrec.xke / 60.0
    satrec.t = tsince
    satrec.error = 0
    satrec.error_message = None
    xmdf = satrec.mo + satrec.mdot * satrec.t
    argpdf = satrec.argpo + satrec.argpdot * satrec.t
    nodedf = satrec.nodeo + satrec.nodedot * satrec.t
    argpm = argpdf
    mm = xmdf
    t2 = satrec.t * satrec.t
    nodem = nodedf + satrec.nodecf * t2
    tempa = 1.0 - satrec.cc1 * satrec.t
    tempe = satrec.bstar * satrec.cc4 * satrec.t
    templ = satrec.t2cof * t2
    if satrec.isimp != 1:
        delomg = satrec.omgcof * satrec.t
        delmtemp = 1.0 + satrec.eta * cos(xmdf)
        delm = satrec.xmcof * (delmtemp * delmtemp * delmtemp - satrec.delmo)
        temp = delomg + delm
        mm = xmdf + temp
        argpm = argpdf - temp
        t3 = t2 * satrec.t
        t4 = t3 * satrec.t
        tempa = tempa - satrec.d2 * t2 - satrec.d3 * t3 - satrec.d4 * t4
        tempe = tempe + satrec.bstar * satrec.cc5 * (sin(mm) - satrec.sinmao)
        templ = (
            templ + satrec.t3cof * t3 + t4 * (satrec.t4cof + satrec.t * satrec.t5cof)
        )
    nm = satrec.no_unkozai
    em = satrec.ecco
    inclm = satrec.inclo
    if satrec.method == "d":
        tc = satrec.t
        atime, em, argpm, inclm, xli, mm, xni, nodem, dndt, nm = _dspace(
            satrec.irez,
            satrec.d2201,
            satrec.d2211,
            satrec.d3210,
            satrec.d3222,
            satrec.d4410,
            satrec.d4422,
            satrec.d5220,
            satrec.d5232,
            satrec.d5421,
            satrec.d5433,
            satrec.dedt,
            satrec.del1,
            satrec.del2,
            satrec.del3,
            satrec.didt,
            satrec.dmdt,
            satrec.dnodt,
            satrec.domdt,
            satrec.argpo,
            satrec.argpdot,
            satrec.t,
            tc,
            satrec.gsto,
            satrec.xfact,
            satrec.xlamo,
            satrec.no_unkozai,
            satrec.atime,
            em,
            argpm,
            inclm,
            satrec.xli,
            mm,
            satrec.xni,
            nodem,
            nm,
        )
    if nm <= 0.0:
        satrec.error_message = "mean motion {0:f} is less than zero".format(nm)
        satrec.error = 2
        return (false, false)
    am = pow(satrec.xke / nm, x2o3) * tempa * tempa
    nm = satrec.xke / pow(am, 1.5)
    em = em - tempe
    if em >= 1.0 or em < -0.001:
        satrec.error_message = (
            "mean eccentricity {0:f} not within range 0.0 <= e < 1.0".format(em)
        )
        satrec.error = 1
        return (false, false)
    if em < 1e-06:
        em = 1e-06
    mm = mm + satrec.no_unkozai * templ
    xlm = mm + argpm + nodem
    emsq = em * em
    temp = 1.0 - emsq
    nodem = nodem % twopi if nodem >= 0.0 else -(-nodem % twopi)
    argpm = argpm % twopi
    xlm = xlm % twopi
    mm = (xlm - argpm - nodem) % twopi
    satrec.am = am
    satrec.em = em
    satrec.im = inclm
    satrec.Om = nodem
    satrec.om = argpm
    satrec.mm = mm
    satrec.nm = nm
    sinim = sin(inclm)
    cosim = cos(inclm)
    ep = em
    xincp = inclm
    argpp = argpm
    nodep = nodem
    mp = mm
    sinip = sinim
    cosip = cosim
    if satrec.method == "d":
        ep, xincp, nodep, argpp, mp = _dpper(
            satrec, satrec.inclo, "n", ep, xincp, nodep, argpp, mp, satrec.operationmode
        )
        if xincp < 0.0:
            xincp = -xincp
            nodep = nodep + pi
            argpp = argpp - pi
        if ep < 0.0 or ep > 1.0:
            satrec.error_message = (
                "perturbed eccentricity {0:f} not within range 0.0 <= e <= 1.0".format(
                    ep
                )
            )
            satrec.error = 3
            return (false, false)
    if satrec.method == "d":
        sinip = sin(xincp)
        cosip = cos(xincp)
        satrec.aycof = -0.5 * satrec.j3oj2 * sinip
        if fabs(cosip + 1.0) > 1.5e-12:
            satrec.xlcof = (
                -0.25 * satrec.j3oj2 * sinip * (3.0 + 5.0 * cosip) / (1.0 + cosip)
            )
        else:
            satrec.xlcof = -0.25 * satrec.j3oj2 * sinip * (3.0 + 5.0 * cosip) / temp4
    axnl = ep * cos(argpp)
    temp = 1.0 / (am * (1.0 - ep * ep))
    aynl = ep * sin(argpp) + temp * satrec.aycof
    xl = mp + argpp + nodep + temp * satrec.xlcof * axnl
    u = (xl - nodep) % twopi
    eo1 = u
    tem5 = 9999.9
    ktr = 1
    while fabs(tem5) >= 1e-12 and ktr <= 10:
        sineo1 = sin(eo1)
        coseo1 = cos(eo1)
        tem5 = 1.0 - coseo1 * axnl - sineo1 * aynl
        tem5 = (u - aynl * coseo1 + axnl * sineo1 - eo1) / tem5
        if fabs(tem5) >= 0.95:
            tem5 = 0.95 if tem5 > 0.0 else -0.95
        eo1 = eo1 + tem5
        ktr = ktr + 1
    ecose = axnl * coseo1 + aynl * sineo1
    esine = axnl * sineo1 - aynl * coseo1
    el2 = axnl * axnl + aynl * aynl
    pl = am * (1.0 - el2)
    if pl < 0.0:
        satrec.error_message = "semilatus rectum {0:f} is less than zero".format(pl)
        satrec.error = 4
        return (false, false)
    else:
        rl = am * (1.0 - ecose)
        rdotl = sqrt(am) * esine / rl
        rvdotl = sqrt(pl) / rl
        betal = sqrt(1.0 - el2)
        temp = esine / (1.0 + betal)
        sinu = am / rl * (sineo1 - aynl - axnl * temp)
        cosu = am / rl * (coseo1 - axnl + aynl * temp)
        su = atan2(sinu, cosu)
        sin2u = (cosu + cosu) * sinu
        cos2u = 1.0 - 2.0 * sinu * sinu
        temp = 1.0 / pl
        temp1 = 0.5 * satrec.j2 * temp
        temp2 = temp1 * temp
        if satrec.method == "d":
            cosisq = cosip * cosip
            satrec.con41 = 3.0 * cosisq - 1.0
            satrec.x1mth2 = 1.0 - cosisq
            satrec.x7thm1 = 7.0 * cosisq - 1.0
        mrt = (
            rl * (1.0 - 1.5 * temp2 * betal * satrec.con41)
            + 0.5 * temp1 * satrec.x1mth2 * cos2u
        )
        su = su - 0.25 * temp2 * satrec.x7thm1 * sin2u
        xnode = nodep + 1.5 * temp2 * cosip * sin2u
        xinc = xincp + 1.5 * temp2 * cosip * sinip * cos2u
        mvt = rdotl - nm * temp1 * satrec.x1mth2 * sin2u / satrec.xke
        rvdot = (
            rvdotl
            + nm * temp1 * (satrec.x1mth2 * cos2u + 1.5 * satrec.con41) / satrec.xke
        )
        sinsu = sin(su)
        cossu = cos(su)
        snod = sin(xnode)
        cnod = cos(xnode)
        sini = sin(xinc)
        cosi = cos(xinc)
        xmx = -snod * cosi
        xmy = cnod * cosi
        ux = xmx * sinsu + cnod * cossu
        uy = xmy * sinsu + snod * cossu
        uz = sini * sinsu
        vx = xmx * cossu - cnod * sinsu
        vy = xmy * cossu - snod * sinsu
        vz = sini * cossu
        _mr = mrt * satrec.radiusearthkm
        r = (_mr * ux, _mr * uy, _mr * uz)
        v = (
            (mvt * ux + rvdot * vx) * vkmpersec,
            (mvt * uy + rvdot * vy) * vkmpersec,
            (mvt * uz + rvdot * vz) * vkmpersec,
        )
    if mrt < 1.0:
        satrec.error_message = (
            "mrt {0:f} is less than 1.0 indicating the satellite has decayed".format(
                mrt
            )
        )
        satrec.error = 6
    return (r, v)


def gstime(jdut1):
    tut1 = (jdut1 - 2451545.0) / 36525.0
    temp = (
        -6.2e-06 * tut1 * tut1 * tut1
        + 0.093104 * tut1 * tut1
        + (876600.0 * 3600 + 8640184.812866) * tut1
        + 67310.54841
    )
    temp = temp * deg2rad / 240.0 % twopi
    if temp < 0.0:
        temp += twopi
    return temp


_gstime = gstime


def getgravconst(whichconst):
    if whichconst == "wgs72old":
        mu = 398600.79964
        radiusearthkm = 6378.135
        xke = 0.0743669161
        tumin = 1.0 / xke
        j2 = 0.001082616
        j3 = -2.53881e-06
        j4 = -1.65597e-06
        j3oj2 = j3 / j2
    elif whichconst == "wgs72":
        mu = 398600.8
        radiusearthkm = 6378.135
        xke = 60.0 / sqrt(radiusearthkm * radiusearthkm * radiusearthkm / mu)
        tumin = 1.0 / xke
        j2 = 0.001082616
        j3 = -2.53881e-06
        j4 = -1.65597e-06
        j3oj2 = j3 / j2
    elif whichconst == "wgs84":
        mu = 398600.5
        radiusearthkm = 6378.137
        xke = 60.0 / sqrt(radiusearthkm * radiusearthkm * radiusearthkm / mu)
        tumin = 1.0 / xke
        j2 = 0.00108262998905
        j3 = -2.53215306e-06
        j4 = -1.61098761e-06
        j3oj2 = j3 / j2
    return (tumin, mu, radiusearthkm, xke, j2, j3, j4, j3oj2)


if __name__ == "__main__":
    window = tk.Tk()
    clock = Clock(window)
    if sys.argv[1:] == ["--check"]:
        window.withdraw()
        clock.open_slot(0)
        clock.hide_menu()
        window.update_idletasks()
        window.destroy()
    else:
        window.mainloop()

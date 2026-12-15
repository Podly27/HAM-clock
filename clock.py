"""HAM-clock – místní čas podle systémových hodin."""

from datetime import datetime
import ast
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

VERSION = (1, 7, 0)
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


def load_skin(path):
    try:
        key = path.read_text().strip()
        return key if key in SKINS else None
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
            if name != "local":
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
        self.installed = Path(__file__).resolve() == INSTALLED
        self.version = "v" + ".".join(map(str, VERSION))
        self.notice = ""
        self.count, self.slots = load_layout(CONFIG)
        self.callsign = load_callsign(CALL_FILE)
        self.skin = load_skin(SKIN_CONFIG)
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
        self.text(670, 160, city(name), 20, color, 212)
        now = localize(datetime.now().astimezone(), name)
        if analog:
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
        if screen == "callsign":
            self.draft = self.callsign
        if screen == "palette":
            rgb = bytes.fromhex(resolve_color(self.slots[self.index][2])[1:])
            self.hsv = list(colorsys.rgb_to_hsv(*(c / 255 for c in rgb)))
        if screen == "brightness":
            self.light.boost_until = 0
            self.light.apply(datetime.now().hour)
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
        self.skin = key
        self.notice = ""
        self.hide_menu()
        return True

    def browse(self, step):
        keys = list(SKINS)
        if step is None:
            self.preview = random.choice(
                [key for key in keys if key != self.preview] or keys
            )
        else:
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
        self.button(230, 397, 220, 77, "Náhodný", lambda: self.browse(None))
        self.button(
            450,
            397,
            342,
            77,
            "Použít skin",
            lambda: self.select_skin(self.preview),
            "#146761",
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
        self.show("map")

    def tick(self):
        now = datetime.now().astimezone()
        if not self.dragging and sys.argv[1:] != ["--check"]:
            self.light.apply(now.hour)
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
        elif self.screen == "callsign":
            self.callsign_view()
        elif self.screen == "menu":
            actions = [
                ("Vzhled", "appearance"),
                ("Jas displeje", "brightness"),
                ("Aktualizovat", "update"),
                ("Restartovat", "reboot"),
                ("Vypnout", "poweroff"),
                ("Zavřít hodiny", "close"),
                ("Moje značka", "callsign"),
                ("Zpět k hodinám", "home"),
            ]
            for i, (label, action) in enumerate(actions):
                self.button(
                    8 + i % 2 * 392,
                    126 + i // 2 * 87,
                    392,
                    87,
                    label,
                    (
                        self.manual_update
                        if action == "update"
                        else lambda a=action: self.show(a)
                    ),
                    "#87394a" if action == "poweroff" else "#1b4058",
                    subtitle=self.version if action == "update" else None,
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
            self.button(8, 365, 784, 104, "Zpět", lambda: self.show("menu"))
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
            for i, title in enumerate(("Digitální", "Analogové")):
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
                ("Vzhled a barvy", lambda: self.show("style")),
                ("Zpět", self.hide_menu),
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

    def manual_update(self):
        self.hide_menu()
        if not self.installed:
            self.notice = "Aktualizace vyžaduje instalaci"
            return
        self.notice = "Kontroluji aktualizace…"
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
            if self.dialog:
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
        self.notice = result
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

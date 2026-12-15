"""HAM-clock – místní čas podle systémových hodin."""
from datetime import datetime
import ast
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess
import sys
import tempfile
from threading import Thread
import tkinter as tk
from tkinter import messagebox
from urllib.request import urlopen
from tkinter.font import Font

VERSION = (1, 1, 1)
SOURCE = "https://raw.githubusercontent.com/Podly27/HAM-clock/main/clock.py"
INSTALLED = Path.home() / ".local/share/ham-clock/clock.py"


def download_update(target):
    with urlopen(SOURCE, timeout=15) as response:
        data = response.read(1048577)
    if len(data) > 1048576:
        raise ValueError("Příliš velká aktualizace")
    tree = ast.parse(data)
    version = next(ast.literal_eval(node.value) for node in tree.body
                   if isinstance(node, ast.Assign)
                   and isinstance(node.targets[0], ast.Name)
                   and node.targets[0].id == "VERSION")
    if version <= VERSION:
        return None
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".py", delete=False) as f:
        candidate = Path(f.name)
        try:
            f.write(data)
            f.close()
            subprocess.run([sys.executable, str(candidate), "--check"], check=True, timeout=20)
            return candidate
        except Exception:
            candidate.unlink(missing_ok=True)
            raise


DAYS = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")


def readings(now):
    return (now.strftime("%H:%M:%S"),
            f"{DAYS[now.weekday()]}   {now.day}. {now.month}. {now.year}")


class Clock:
    def __init__(self, root):
        self.root = root
        root.title("HAM-clock")
        root.geometry("800x480")
        root.after(500, lambda: root.attributes("-fullscreen", True))
        root.bind("<Escape>", lambda event: root.destroy())
        root.bind("<F11>", self.toggle)
        self.panel = tk.Canvas(root, bg="#07121c", highlightthickness=0, cursor="")
        self.panel.pack(fill="both", expand=True)
        self.rows = []
        for color in ("#51dfbe", "#f4faff", "#abc2d6"):
            font = Font(family="DejaVu Sans Mono", size=-12, weight="bold")
            item = self.panel.create_text(0, 0, fill=color, font=font)
            self.rows.append((item, font))
        self.panel.itemconfigure(self.rows[0][0], text="HAM-clock")
        self.panel.bind("<Configure>", self.resize)
        self.tick()
        self.dialog = False
        self.results = Queue()
        self.controls = tk.Frame(self.panel, bg="#07121c")
        self.controls.place(relx=.5, rely=.92, anchor="center")
        self.ui_font = Font(family="DejaVu Sans", size=-14)
        for label, action, color in (("Restartovat", "reboot", "#173e50"),
                                     ("Vypnout", "poweroff", "#743747")):
            tk.Button(self.controls, text=label, command=lambda a=action: self.power(a),
                      font=self.ui_font, bg=color, fg="white", relief="flat",
                      padx=14, pady=6).pack(side="left", padx=6)
        self.status = tk.Label(self.panel, text="v" + ".".join(map(str, VERSION)),
                               bg="#07121c", fg="#abc2d6", font=self.ui_font)
        self.status.place(relx=.5, rely=.815, anchor="center")
        if Path(__file__).resolve() == INSTALLED and sys.argv[1:] != ["--check"]:
            root.after(3000, self.check_updates)

    def power(self, action):
        verb = {"reboot": "restartovat", "poweroff": "vypnout"}[action]
        self.dialog = True
        try:
            if messagebox.askyesno("HAM-clock", f"Opravdu {verb} Raspberry Pi?",
                                   parent=self.root, default="no"):
                subprocess.run(["systemctl", action], check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            messagebox.showerror("HAM-clock", f"Zařízení nelze {verb}.\n{error}", parent=self.root)
        finally:
            self.dialog = False

    def check_updates(self):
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
        version = ".".join(map(str, VERSION))
        self.status.configure(text=f"v{version}" + (" · Aktualizace nedostupná" if candidate is False else ""))
        self.root.after(3600000, self.check_updates)

    def toggle(self, event):
        full = self.root.tk.getboolean(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not full)


    def resize(self, event):
        w, h = event.width, event.height
        scale = min(w, h * 1.45)
        self.ui_font.configure(size=-max(10, min(24, int(scale * .024))))
        for (item, font), ratio, offset in zip(self.rows, (.031, .181, .042), (-.175, 0, .18)):
            font.configure(size=-max(1, int(scale * ratio)))
            self.panel.coords(item, w / 2, h * .445 + offset * scale)

    def tick(self):
        now = datetime.now()
        for (item, _), value in zip(self.rows[1:], readings(now)):
            self.panel.itemconfigure(item, text=value)
        self.root.after(1000 - now.microsecond // 1000, self.tick)


if __name__ == "__main__":
    window = tk.Tk()
    clock = Clock(window)
    if sys.argv[1:] == ["--check"]:
        window.withdraw()
        window.update_idletasks()
        window.destroy()
    else:
        window.mainloop()

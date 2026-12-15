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
from urllib.request import urlopen
from tkinter.font import Font

VERSION = (1, 2, 0)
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
        self.checking = False
        self.timer = None
        self.installed = Path(__file__).resolve() == INSTALLED
        self.version = "v" + ".".join(map(str, VERSION))
        self.ui_font = Font(family="DejaVu Sans", size=-14)
        self.touch_font = Font(family="DejaVu Sans", size=-22, weight="bold")
        self.status = tk.Label(self.panel, text=self.version, bg="#07121c",
                               fg="#abc2d6", font=self.ui_font)
        self.status.place(relx=.5, rely=.91, anchor="center")
        self.controls = tk.Frame(self.panel, bg="#102637")
        for widget in (self.panel, self.status):
            widget.bind("<ButtonRelease-1>", self.toggle_menu)
        if self.installed and sys.argv[1:] != ["--check"]:
            self.timer = root.after(3000, self.check_updates)

    def toggle_menu(self, event):
        if self.controls.winfo_manager():
            self.hide_menu()
        else:
            self.show_menu()

    def hide_menu(self):
        self.dialog = False
        self.controls.place_forget()

    def show_menu(self, action=None):
        self.dialog = action is not None
        for child in self.controls.winfo_children():
            child.destroy()
        self.controls.place(relx=.5, rely=.5, relwidth=.89, relheight=.76, anchor="center")
        self.controls.lift()
        blue, red = "#24516b", "#87394a"

        def button(text, command, x, y, color=blue, width=.455):
            tk.Button(self.controls, text=text, command=command, font=self.touch_font,
                      bg=color, fg="white", activebackground="#397d85", activeforeground="white",
                      relief="flat", highlightthickness=0).place(
                          relx=x, rely=y, anchor="center", relwidth=width, relheight=.266)

        if action is None:
            button("Aktualizovat", self.manual_update, .26, .19, "#146761")
            button("Zavřít hodiny", lambda: self.show_menu("close"), .74, .19)
            button("Restartovat", lambda: self.show_menu("reboot"), .26, .5)
            button("Vypnout", lambda: self.show_menu("poweroff"), .74, .5, red)
            button("Zpět k hodinám", self.hide_menu, .5, .81, "#193949", .935)
        else:
            verb = {"reboot": "Restartovat", "poweroff": "Vypnout", "close": "Zavřít hodiny"}[action]
            question = verb + ("?" if action == "close" else " Raspberry Pi?")
            tk.Label(self.controls, text=question, font=self.touch_font,
                     fg="white", bg="#102637").place(relx=.5, rely=.28, anchor="center")
            button("Zrušit", self.hide_menu, .26, .73)
            button(verb, lambda: self.confirm(action), .74, .73, red)

    def confirm(self, action):
        self.hide_menu()
        if action == "close":
            self.root.destroy()
            return
        try:
            subprocess.run(["systemctl", action], check=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as error:
            print(error, file=sys.stderr)
            self.status.configure(text="Příkaz se nezdařil")

    def manual_update(self):
        self.hide_menu()
        if not self.installed:
            self.status.configure(text="Aktualizace vyžaduje instalovanou kopii")
            return
        self.status.configure(text="Kontroluji aktualizace…")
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
        self.status.configure(text=f"{self.version} · {result}")
        self.timer = self.root.after(3600000, self.check_updates)

    def toggle(self, event):
        full = self.root.tk.getboolean(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not full)


    def resize(self, event):
        w, h = event.width, event.height
        scale = min(w, h * 1.45)
        self.touch_font.configure(size=-max(11, int(scale * .034)))
        self.ui_font.configure(size=-max(10, min(24, int(scale * .024))))
        for (item, font), ratio, offset in zip(self.rows, (.031, .181, .042), (-.175, 0, .18)):
            font.configure(size=-max(1, int(scale * ratio)))
            self.panel.coords(item, w / 2, h * .48 + offset * scale)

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

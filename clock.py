"""HAM-clock – místní čas podle systémových hodin."""
from datetime import datetime
import tkinter as tk
from tkinter.font import Font

DAYS = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")


def readings(now):
    return (now.strftime("%H:%M:%S"),
            f"{DAYS[now.weekday()]}   {now.day}. {now.month}. {now.year}")


class Clock:
    def __init__(self, root):
        self.root = root
        root.title("HAM-clock")
        root.geometry("800x480")
        root.attributes("-fullscreen", True)
        root.bind("<Escape>", lambda event: root.destroy())
        root.bind("<F11>", self.toggle)
        self.panel = tk.Canvas(root, bg="#07121c", highlightthickness=0, cursor="none")
        self.panel.pack(fill="both", expand=True)
        self.rows = []
        for color in ("#51dfbe", "#f4faff", "#abc2d6"):
            font = Font(family="DejaVu Sans Mono", size=-12, weight="bold")
            item = self.panel.create_text(0, 0, fill=color, font=font)
            self.rows.append((item, font))
        self.panel.itemconfigure(self.rows[0][0], text="HAM-clock")
        self.panel.bind("<Configure>", self.resize)
        self.tick()

    def toggle(self, event):
        full = self.root.tk.getboolean(self.root.attributes("-fullscreen"))
        self.root.attributes("-fullscreen", not full)
        self.panel.configure(cursor="" if full else "none")

    def resize(self, event):
        w, h = event.width, event.height
        scale = min(w, h * 1.85)
        for (item, font), ratio, offset in zip(self.rows, (.031, .181, .042), (-.175, 0, .18)):
            font.configure(size=-max(1, int(scale * ratio)))
            self.panel.coords(item, w / 2, h / 2 + offset * scale)

    def tick(self):
        now = datetime.now()
        for (item, _), value in zip(self.rows[1:], readings(now)):
            self.panel.itemconfigure(item, text=value)
        self.root.after(1000 - now.microsecond // 1000, self.tick)


if __name__ == "__main__":
    window = tk.Tk()
    clock = Clock(window)
    window.mainloop()

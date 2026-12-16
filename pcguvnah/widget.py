"""Small, session-only PCGuvnah window. Uses existing signals, never scans apps."""

import os
import time
import tkinter as tk
from tkinter import font

from .auto import spawn, preference, resume, store
from .signals import home, read, live

BG = "#0e1722"
PANEL = "#192939"
MINT = "#73ecbf"
BLUE = "#85c4ff"
SOFT = "#a6bbcd"
WHITE = "#f2f7fc"
GOLD = "#ffc277"
WIDTH = 352
HEIGHT = 332


def settings():
    value = read("widget.json", {})
    return value if isinstance(value, dict) else {}


def show():
    if os.name == "nt":
        store("widget.json", dict(settings(), enabled=True))
        spawn("pcguvnah.widget")


def start_saved():
    if os.name == "nt" and settings().get("enabled", True) and preference() != "off":
        spawn("pcguvnah.widget")


def description(s):
    if not s:
        return "No live signal"
    if s.get("game") == "playing":
        return "GAME"
    if s.get("game") == "launching":
        return "GAME launching"
    return s.get("activity", "monitoring").capitalize()


def work(s):
    if not s:
        return "Open Dashboard to check Auto"
    reduced = s["adjusted"]
    if reduced:
        workers = ", ".join(
            f"{name.removesuffix('.exe')} ×{count}"
            for name, count in s.get("workers", {}).items()
        )
        return f"Lower priority  ·  {workers or reduced}"
    return f"No workers reduced  ·  {s.get('changes', 0)} changes this session"


def queue(s):
    if not s:
        return "Queue signal inactive"
    if s.get("protect_ram"):
        return "Managed queue  ·  Background starts on hold"
    parts = []
    if s.get("reserve"):
        parts.append(f"{s['reserve']}/{s.get('slots', '?')} slots reserved")
    if s.get("protect_gpu"):
        parts.append("GPU held")
    return "Managed queue  ·  " + ("  +  ".join(parts) or "Open")


class Widget:
    def __init__(self, root):
        self.root = root
        root.withdraw()
        root.title("PCGuvnah Monitor")
        root.overrideredirect(True)
        root.configure(bg=BG)
        self.config = settings()
        self.factor = max(0.92, min(2, root.winfo_fpixels("1i") / 96))
        self.width = self.unit(WIDTH)
        self.height = self.unit(HEIGHT)
        self.more = False
        self.pin = bool(self.config.get("pin", True))
        self.canvas = tk.Canvas(root, bg=BG, bd=0, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self.down)
        self.canvas.bind("<B1-Motion>", self.move)
        self.canvas.bind("<ButtonRelease-1>", self.up)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.buttons = []
        self.drag = None
        self.fonts = {}
        self.next_retry = time.monotonic() + 15
        self.last_frame = None
        self.dashboard = None
        self.place(
            self.config.get("x", root.winfo_screenwidth() - self.width - 24),
            self.config.get("y", 54),
        )

    def unit(self, n):
        return round(n * self.factor)

    def place(self, x, y):
        self.x = max(0, min(int(x), self.root.winfo_screenwidth() - self.width))
        self.y = max(0, min(int(y), self.root.winfo_screenheight() - self.height - 50))
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

    def save(self, enabled=True):
        store("widget.json", dict(enabled=enabled, x=self.x, y=self.y, pin=self.pin))

    def close(self):
        self.save(False)
        self.root.destroy()

    def down(self, event):
        for left, top, right, bottom, fn in self.buttons:
            if left <= event.x <= right and top <= event.y <= bottom:
                fn()
                return
        self.drag = (event.x, event.y)

    def move(self, event):
        if self.drag:
            self.place(event.x_root - self.drag[0], event.y_root - self.drag[1])

    def up(self, event):
        if self.drag:
            self.save()
        self.drag = None

    def toggle(self):
        self.pin = not self.pin
        self.root.attributes("-topmost", self.pin)
        self.save()
        self.draw(live())

    def expand(self):
        self.more = not self.more
        self.height = self.unit(HEIGHT + (156 if self.more else 0))
        self.place(self.x, self.y)
        self.draw(live())

    def open_app(self):
        if self.dashboard is None or self.dashboard.poll() is not None:
            self.dashboard = spawn("pcguvnah")

    def box(self, x, y, w, h, color):
        self.canvas.create_rectangle(
            self.unit(x),
            self.unit(y),
            self.unit(x + w),
            self.unit(y + h),
            fill=color,
            width=0,
        )

    def text(self, x, y, value, size=13, color=WHITE, bold=False, limit=None):
        key = size, bold
        if key not in self.fonts:
            self.fonts[key] = font.Font(
                family="Segoe UI",
                size=-self.unit(size),
                weight="bold" if bold else "normal",
            )
        face = self.fonts[key]
        width = self.unit(limit or WIDTH - x - 12)
        if face.measure(value) > width:
            while value and face.measure(value + "…") > width:
                value = value[:-1]
            value += "…"
        self.canvas.create_text(
            self.unit(x), self.unit(y), text=value, font=face, fill=color, anchor="w"
        )

    def button(self, x, y, w, title, action):
        self.box(x, y, w, 26, PANEL)
        self.text(x + 9, y + 12, title, 12, BLUE, True, w - 12)
        self.buttons.append((*map(self.unit, (x, y, x + w, y + 26)), action))

    def draw(self, s):
        self.canvas.delete("all")
        self.buttons = []
        c = MINT if s else GOLD
        self.box(0, 0, WIDTH, 3, c)
        self.text(16, 24, "PCGuvnah", 16, WHITE, True)
        self.text(115, 25, ("●  LIVE" if s else "●  OFFLINE"), 11, c, True)
        self.button(241, 12, 57, "Unpin" if self.pin else "Pin", self.toggle)
        self.button(305, 12, 30, "✕", self.close)
        self.text(16, 59, description(s), 21, WHITE, True, 196)
        self.text(
            216,
            60,
            s.get("profile", "").upper() + "   /   " + s.get("mode", "").upper()
            if s
            else "",
            11,
            MINT,
            True,
        )
        data = s.get("load", {})
        gpu = data.get("gpu") or {}
        for i, (name, value, ink) in enumerate(
            [
                ("CPU", data.get("cpu"), MINT),
                ("GPU", gpu.get("busy"), BLUE),
                (
                    "RAM",
                    100 * (1 - data["free"] / data["total"]) if data else None,
                    GOLD,
                ),
                ("VRAM", 100 * (1 - gpu["free"] / gpu["total"]) if gpu else None, BLUE),
            ]
        ):
            x = 16 + 82 * i
            self.text(x, 86, name, 11, SOFT, True)
            self.text(
                x, 107, f"{value:.0f}%" if value is not None else "—", 19, WHITE, True
            )
            self.box(x, 125, 72, 3, PANEL)
            if value is not None:
                self.box(x, 125, 72 * value / 100, 3, ink)
        if data:
            info = f"{data['free'] / 1024:.1f} GiB available"
            if gpu:
                info += f"   ·   {gpu['temp']} °C"
            if gpu.get("thermal"):
                info += "   ·   Heat limit"
            self.text(16, 144, info, 13, GOLD if gpu.get("thermal") else SOFT, True)
        self.box(15, 162, 322, 62, PANEL)
        game = s.get("game_report") or read("last-game.json", {}) or {}
        frames = game.get("frames", {})
        if frames:
            prefix = "GAME" if s.get("game") == "playing" else "Last game"
            self.text(
                25,
                180,
                f"{prefix}   ·   {frames['fps']:.1f} avg FPS   ·   {frames['hitches']} over 33 ms",
                13,
                WHITE,
                True,
            )
            self.text(
                25,
                204,
                f"Last window   {frames['recent']:.1f} FPS   /   p99   {frames['p99']} ms",
                12,
                BLUE,
            )
        elif s.get("game") in ("playing", "launching"):
            self.text(25, 180, "Waiting for foreground frame data", 13, WHITE, True)
            self.text(25, 204, "Requires Intel PresentMon API 3.3", 12, SOFT)
        else:
            self.text(25, 179, "CPU    /    Last minute", 12, SOFT, True)
            for i, n in enumerate(s.get("cpu_history", [])):
                h = max(1, 25 * n / 100)
                self.box(26 + 10 * i, 215 - h, 7, h, MINT)
        self.text(16, 245, work(s), 13, WHITE, True)
        self.text(16, 268, queue(s), 12, SOFT)
        self.button(16, 292, 102, "Dashboard", self.open_app)
        self.button(125, 292, 93, "Less  −" if self.more else "Details  +", self.expand)
        self.text(229, 305, "Drag to move", 12, SOFT)
        if self.more:
            self.text(
                16,
                345,
                f"Queue reserve   {s.get('reserve', 0)} slots   /   GPU {'held' if s.get('protect_gpu') else 'open'}",
                12,
                BLUE,
                True,
            )
            if frames:
                self.text(
                    16,
                    367,
                    f"{frames['over']}/{frames['windows']} windows above 120 FPS   ·   worst {frames['worst']} ms",
                    12,
                    WHITE,
                )
            else:
                self.text(
                    16,
                    367,
                    f"{s.get('samples', 0)} samples   ·   {s.get('busy_workers', 0)} busy workers",
                    12,
                    WHITE,
                )
            for i, e in enumerate(s.get("events", [])[:4]):
                self.text(
                    16,
                    392 + i * 22,
                    time.strftime("%H:%M", time.localtime(e["at"])) + "   " + e["text"],
                    12,
                    SOFT,
                )

    def tick(self):
        s = live()
        if not s and time.monotonic() >= self.next_retry:
            self.next_retry = time.monotonic() + 30
            resume()
        if s.get("in_game"):
            if self.root.state() != "withdrawn":
                self.root.withdraw()
        else:
            if self.root.state() == "withdrawn":
                self.root.attributes("-topmost", self.pin)
                self.root.deiconify()
            if self.last_frame != s.get("time") or not s:
                self.draw(s)
                self.last_frame = s.get("time")
        self.root.after(1000, self.tick)


def main():
    import msvcrt

    home().mkdir(parents=True, exist_ok=True)
    with (home() / "widget.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        root = tk.Tk()
        app = Widget(root)
        app.tick()
        root.mainloop()


if __name__ == "__main__":
    main()

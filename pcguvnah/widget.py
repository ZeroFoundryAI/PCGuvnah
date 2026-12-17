"""Session widget. Only enumerate selectable tasks on an explicit user action."""

import os
import time
import tkinter as tk
from tkinter import font

from .auto import spawn, preference, resume, store
from .signals import home, read, live
from .target import candidates, choose, choose_game
from .priority import mark, unmark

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
    if s.get("game_focus", True) and s.get("game") == "playing":
        return "GAME"
    if s.get("target"):
        return s["target"].capitalize()
    return s.get("activity", "monitoring").capitalize()


def work(s):
    if not s:
        return "Open Dashboard to check Auto"
    reduced = s["adjusted"]
    if s.get("raised"):
        return f"Primary CPU priority raised  ·  {reduced} reduced"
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
    holds = [
        label
        for key, label in (("protect_ram", "RAM"), ("protect_disk", "disk"))
        if s.get(key)
    ]
    if holds:
        return "Background starts on hold  ·  " + " + ".join(holds)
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
        self.picker = None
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
        self.height = self.unit(HEIGHT + (208 if self.more else 0))
        self.place(self.x, self.y)
        self.draw(live())

    def open_app(self):
        if self.dashboard is None or self.dashboard.poll() is not None:
            self.dashboard = spawn("pcguvnah")

    def choose_task(self):
        if self.picker and self.picker.winfo_exists():
            self.picker.lift()
            return
        if live().get("pinned"):
            try:
                choose(0)
                return
            except (ValueError, OSError, RuntimeError):
                pass
        win = self.picker = tk.Toplevel(self.root, bg=BG, padx=16, pady=14)
        win.title("PCGuvnah  /  Choose task")
        win.attributes("-topmost", self.pin)
        tk.Label(
            win,
            text="Choose a primary task or game",
            bg=BG,
            fg=WHITE,
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w")
        status = tk.Label(
            win,
            text="Use task keeps priority. Game follows the active window.",
            bg=BG,
            fg=SOFT,
        )
        status.pack(anchor="w", pady=(3, 12))
        pane = tk.Frame(win, bg=PANEL)
        pane.pack(fill="both", expand=True)
        scroll = tk.Scrollbar(pane)
        scroll.pack(side="right", fill="y")
        items = tk.Listbox(
            pane,
            bg=PANEL,
            fg=WHITE,
            selectbackground=MINT,
            selectforeground=BG,
            exportselection=False,
            width=48,
            height=13,
            font=("Segoe UI", 10),
            bd=0,
            highlightthickness=0,
            yscrollcommand=scroll.set,
        )
        items.pack(fill="both", expand=True)
        scroll.configure(command=items.yview)
        rows = []

        def refresh():
            rows.clear()
            items.delete(0, tk.END)
            try:
                rows.extend(candidates())
            except OSError:
                status.configure(text="Task list unavailable. Try refreshing.")
            for worker, name, (pid, _) in rows:
                items.insert(
                    tk.END,
                    f"  {'Worker' if worker else 'Window'}    {name}    ·    {pid}",
                )

        def select(event=None, as_game=False):
            if not items.curselection():
                status.configure(text="Select a window or worker first.")
                return
            try:
                action = choose_game if as_game else choose
                action(*rows[items.curselection()[0]][2])
            except (RuntimeError, ValueError, OSError) as exc:
                status.configure(text=str(exc))
                return
            win.destroy()

        items.bind("<Double-Button-1>", select)
        win.bind("<Return>", select)
        win.bind("<Escape>", lambda event: win.destroy())

        def game_action():
            if live().get("manual_game"):
                try:
                    choose_game(0)
                except (ValueError, RuntimeError, OSError) as exc:
                    status.configure(text=str(exc))
                    return
                win.destroy()
            else:
                select(as_game=True)

        game_label = "Auto games" if live().get("manual_game") else "Use as game"
        for label, action in [
            ("Use task", select),
            (game_label, game_action),
            ("Refresh", refresh),
            ("Cancel", win.destroy),
        ]:
            tk.Button(
                win,
                text=label,
                command=action,
                bg=MINT if label == "Use task" else PANEL,
                fg=BG if label == "Use task" else BLUE,
                bd=0,
                padx=9,
                pady=6,
            ).pack(side="left", padx=(0, 8), pady=(12, 0))
        refresh()
        items.focus_set()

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
        self.text(
            115,
            25,
            (
                "●  SELECTED"
                if s.get("pinned")
                else "●  FOLLOWING"
                if s
                else "●  OFFLINE"
            ),
            11,
            c,
            True,
        )
        self.button(210, 12, 88, "On top  ✓" if self.pin else "On top", self.toggle)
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
        current = (s.get("game_report") or {}).get("frames", {})
        frames = current or (read("last-game.json", {}) or {}).get("frames", {})
        if frames:
            prefix = "GAME" if current and s.get("game") == "playing" else "Last game"
            if (
                current
                and s.get("game") == "playing"
                and time.time() - frames.get("at", 0) > 5
            ):
                prefix = "Paused"
            pacing = (
                f"{frames['recent_spikes']} recent spikes"
                if "recent_spikes" in frames
                else f"{frames['hitches']} over 33 ms"
            )
            self.text(
                25,
                180,
                f"{prefix}  ·  {frames['fps']:.1f} avg FPS  ·  {pacing}",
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
        elif s.get("game") == "playing":
            self.text(25, 180, "Waiting for foreground frame data", 13, WHITE, True)
            self.text(25, 204, "Requires Intel PresentMon API 3.3", 12, SOFT)
        else:
            self.text(25, 179, "Recent CPU", 12, SOFT, True)
            for i, n in enumerate(s.get("cpu_history", [])):
                h = max(1, 25 * n / 100)
                self.box(26 + 10 * i, 215 - h, 7, h, MINT)
        self.text(16, 245, work(s), 13, WHITE, True)
        self.text(16, 268, queue(s), 12, SOFT)
        self.button(16, 292, 102, "Dashboard", self.open_app)
        self.button(125, 292, 93, "Less  −" if self.more else "Details  +", self.expand)
        if s.get("can_select"):
            self.button(
                225,
                292,
                110,
                "Follow active" if s.get("pinned") else "Choose task",
                self.choose_task,
            )
        else:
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
                    f"{frames['over']}/{frames['windows']} >120 FPS  ·  {frames['hitches']} >33.3 ms  ·  max {frames['worst']} ms",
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
            io = s.get("io") or {}
            self.text(
                16,
                389,
                f"Disk {io.get('disk_mib', '—')} MiB/s   ·   Network {io.get('net_mib', '—')} MiB/s",
                12,
                WHITE,
            )
            self.text(
                16,
                411,
                f"{s.get('pressure') or 'No sustained issue'}   ·   Codex {s.get('ai', 'off')}",
                12,
                GOLD if s.get("pressure") else BLUE,
            )
            report = s.get("game_report") or read("last-game.json", {}) or {}
            offset = 0
            if report.get("priority"):
                self.text(
                    16,
                    440,
                    f"GAME {report['priority']}  ·  Peak↓ CPU {report.get('peak_lowered', 0)}  RAM {report.get('peak_memory_hints', 0)}  Eco {report.get('peak_eco', 0)}",
                    12,
                    BLUE,
                )
                offset = 1
            for i, e in enumerate(s.get("events", [])[: 4 - offset]):
                self.text(
                    16,
                    440 + (i + offset) * 22,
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
            if self.picker and self.picker.winfo_exists():
                self.picker.destroy()
            if self.root.state() != "withdrawn":
                self.root.withdraw()
        else:
            if self.root.state() == "withdrawn":
                self.root.attributes("-topmost", self.pin)
                self.root.deiconify()
            if self.last_frame != s.get("time") or not s:
                self.draw(s)
                self.last_frame = s.get("time")
        self.root.after(500, self.tick)


def main():
    import msvcrt

    home().mkdir(parents=True, exist_ok=True)
    with (home() / "widget.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        handle = mark(os.getpid())
        try:
            root = tk.Tk()
            app = Widget(root)
            app.tick()
            root.mainloop()
        finally:
            unmark(handle)


if __name__ == "__main__":
    main()

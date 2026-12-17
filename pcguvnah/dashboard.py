"""Only the local review screen can start a plan. No model actions."""

import json
import os
from collections import deque
from queue import Queue, Empty
from threading import Thread, Event
from time import strftime
import tkinter as tk
from tkinter import filedialog

from .advisor import MODEL, advise
from .auto import configure, preference, resume
from .signals import live, extra_hold
from .widget import show as show_widget, start_saved, description
from .priority import mark, unmark
from .benchmark import compare
from .folders import audit
from .policy import Need, Policy
from .plans import load, local_dir, run_reviewed
from .telemetry import Monitor


BG = "#0e141b"
PANEL = "#17222d"
FG = "#f1f6f9"
SOFT = "#aec0cf"
MINT = "#72edbc"
BLUE = "#7cbcff"
GOLD = "#ffc16b"


def panel(parent, color=PANEL, **kw):
    return tk.Frame(parent, bg=color, **kw)


def label(parent, text, size=10, color=FG, bold=False, **kw):
    return tk.Label(
        parent,
        text=text,
        bg=parent["bg"],
        fg=color,
        anchor="w",
        justify="left",
        font=("Segoe UI", size, "bold" if bold else "normal"),
        **kw,
    )


def action(parent, text, fn, primary=False):
    return tk.Button(
        parent,
        text=text,
        command=fn,
        bg=MINT if primary else "#28394a",
        fg=BG if primary else FG,
        relief="flat",
        activebackground=BLUE,
        activeforeground=BG,
        font=("Segoe UI", 10, "bold"),
        padx=14,
        pady=6,
        bd=0,
        cursor="hand2",
    )


def field(parent, title, value, width):
    label(parent, title, 10, SOFT).pack(side="left", padx=(0, 6))
    box = tk.Entry(
        parent,
        width=width,
        bg=BG,
        fg=FG,
        insertbackground=FG,
        font=("Consolas", 11),
        relief="flat",
    )
    box.insert(0, value)
    box.pack(side="left", ipady=5, padx=(0, 18))
    return box


class Dashboard:
    def __init__(self, root):
        self.root = root
        self.updates = Queue()
        self.stop = Event()
        self.monitor = Monitor()
        self.policy = Policy()
        self.state = None
        self.sort_ram = False
        self.samples = [deque(maxlen=50) for _ in range(4)]
        root.title("PCGuvnah   /   Zero Foundry")
        root.configure(bg=BG, padx=22, pady=14)
        root.minsize(880, 610)
        root.protocol("WM_DELETE_WINDOW", self.close)
        head = panel(root, BG)
        head.pack(fill="x")
        label(head, "PCGuvnah", 22, FG, True).pack(side="left")
        label(head, "   /   ZERO FOUNDRY", 10, SOFT, True).pack(side="left")
        self.status = label(head, "●   SAMPLING", 10, MINT, True)
        self.status.pack(side="right")
        nav = panel(root, BG)
        nav.pack(fill="x", pady=(12, 14))
        self.pages = []
        self.buttons = []
        for i, (title, builder) in enumerate(
            [
                ("Workstation", self.overview),
                ("Job planner", self.planner),
                ("Run queue", self.queue_page),
                ("Compare runs", self.benchmark),
                ("Auto", self.automatic),
            ]
        ):
            b = action(nav, title, lambda index=i: self.show(index))
            b.pack(side="left", padx=(0, 6))
            self.buttons.append(b)
            page = panel(root, BG)
            self.pages.append(page)
            builder(page)
        action(nav, "Widget", show_widget).pack(side="left")
        self.show(0)
        self.poll()
        self.sample()

    def automatic(self, page):
        box = panel(page, padx=20, pady=18)
        box.pack(fill="both", expand=True)
        label(box, "Active resource switching", 16, FG, True).pack(anchor="w")
        label(
            box,
            "Auto follows your active window or a task you select in the widget. It adjusts eligible CPU priorities and can delay managed jobs to keep your work responsive. Auto stays on after this window closes.",
            10,
            SOFT,
            wraplength=760,
        ).pack(anchor="w", pady=8)
        row = panel(box)
        row.pack(fill="x", pady=8)
        for title, mode in (
            ("Auto + Codex", "codex"),
            ("Local only", "local"),
            ("Stop and restore", "off"),
        ):
            action(
                row, title, lambda value=mode: self.set_mode(value), mode == "codex"
            ).pack(side="left", padx=(0, 10))
        label(
            box,
            "Auto + Codex adds AI backup when pressure persists. It sends an activity category, overall load and selection flag to OpenAI to choose a profile. Uses your ChatGPT sign-in for up to 6 automatic requests per 24 hours, at least 15 minutes apart.",
            10,
            SOFT,
            wraplength=765,
        ).pack(anchor="w", pady=8)
        self.auto_info = label(
            box, "Reading controller…", 11, MINT, True, wraplength=760
        )
        self.auto_info.pack(anchor="w", pady=10)
        self.limits = label(box, "", 11, FG, wraplength=760)
        self.limits.pack(anchor="w", pady=4)
        self.auto_refresh()

    def set_mode(self, mode):
        try:
            configure(mode)
            if mode != "off":
                start_saved()
            self.auto_info.config(text="Updating controller…")
        except (OSError, RuntimeError):
            self.auto_info.config(
                text="Unable to change mode. Check local permissions."
            )

    def auto_refresh(self):
        data = live()
        mode = preference()
        if data:
            state = (
                "Stopping…"
                if mode == "off"
                else f"{'Selected' if data.get('pinned') else 'Following'} · {description(data)}   /   {data['profile']}   /   Codex {data['ai']}   /   {data['requests']} of 6 calls"
            )
            self.auto_info.config(text=state)
            priority = "raised" if data.get("raised") else "unchanged"
            if data.get("game_priority") == "access denied":
                priority = "Windows denied the game priority request"
            self.limits.config(
                text=f"Primary CPU priority   {priority}\nBackground processes   CPU {data['adjusted']}   /   RAM {data.get('memory_lowered', 0)}   /   Eco {data.get('eco_lowered', 0)}\nManaged queue slots reserved   {data['reserve']}\nBackground GPU jobs   {'on hold' if data['protect_gpu'] else 'normal'}\nBackground starts   {'on hold for RAM' if data['protect_ram'] else 'on hold for disk' if data.get('protect_disk') else 'normal'}"
            )
        else:
            self.auto_info.config(
                text="Off"
                if mode == "off"
                else "Waiting for controller. Select a mode to retry."
            )
            self.limits.config(text="")
        self.root.after(1500, self.auto_refresh)

    def show(self, index):
        for n, (b, p) in enumerate(zip(self.buttons, self.pages)):
            b.config(bg=MINT if n == index else PANEL, fg=BG if n == index else SOFT)
            p.pack_forget()
        self.pages[index].pack(fill="both", expand=True)

    def overview(self, page):
        cards = panel(page, BG)
        cards.pack(fill="x")
        self.cards = []
        for i, (title, color) in enumerate(
            [
                ("CPU", BLUE),
                ("RAM IN USE", MINT),
                ("GPU", GOLD),
                ("VRAM IN USE", "#b79efe"),
            ]
        ):
            cards.columnconfigure(i, weight=1, uniform="meter")
            box = panel(cards, padx=14, pady=10)
            box.grid(row=0, column=i, sticky="ew", padx=(0, 8 if i < 3 else 0))
            label(box, title, 9, SOFT, True).pack(anchor="w")
            number = label(box, "—", 17, FG, True)
            number.pack(anchor="w")
            spark = tk.Canvas(box, height=39, width=110, bg=PANEL, highlightthickness=0)
            spark.pack(fill="x", pady=5)
            caption = label(box, "Collecting…", 9, color)
            caption.pack(anchor="w")
            self.cards.append((number, spark, caption, color))
        area = panel(page, BG)
        area.pack(fill="both", expand=True, pady=(12, 0))
        area.columnconfigure(0, weight=3, uniform="a")
        area.columnconfigure(1, weight=2, uniform="a")
        area.rowconfigure(0, weight=1)
        left = panel(area, padx=16, pady=12)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        top = panel(left)
        top.pack(fill="x")
        label(top, "Active processes", 13, FG, True).pack(side="left")
        self.sort = action(top, "Sort by RAM", self.toggle)
        self.sort.pack(side="right")
        self.proc = label(left, "", 10, SOFT)
        self.proc.configure(font=("Consolas", 10))
        self.proc.pack(fill="x", pady=(12, 8))
        label(
            left,
            "Names stay in this window. CPU is a share of total capacity.",
            9,
            SOFT,
            wraplength=430,
        ).pack(anchor="w")
        right = panel(area, padx=16, pady=12)
        right.grid(row=0, column=1, sticky="nsew")
        label(right, "Storage", 13, FG, True).pack(anchor="w")
        self.storage = label(right, "", 10, SOFT, wraplength=305)
        self.storage.pack(fill="x", pady=8)
        self.scan = action(right, "Inspect a folder", self.inspect)
        self.scan.pack(anchor="w", pady=(6, 8))
        self.insight = label(
            right,
            "Counts folders containing one JSON file. No files are changed.",
            10,
            SOFT,
            wraplength=275,
        )
        self.insight.pack(anchor="w")

    def planner(self, page):
        box = panel(page, padx=20, pady=14)
        box.pack(fill="x")
        label(box, "Can the next job start?", 15, FG, True).pack(anchor="w")
        label(
            box,
            "Check one request against current capacity. This preview reserves nothing.",
            10,
            SOFT,
        ).pack(anchor="w", pady=(0, 12))
        fields = panel(box)
        fields.pack(fill="x")
        self.inputs = [
            field(fields, title, val, 6)
            for title, val in [
                ("CPU threads", "2"),
                ("RAM · MiB", "1024"),
                ("VRAM · MiB", "0"),
            ]
        ]
        for e in self.inputs:
            e.bind("<KeyRelease>", self.evaluate)
        self.decision = label(box, "Waiting for sample", 14, MINT, True)
        self.decision.pack(anchor="w", pady=(12, 4))
        label(
            box,
            f"{self.policy.slots} CPU slots   /   2 GiB RAM reserve   /   512 MiB VRAM reserve for GPU jobs",
            10,
            SOFT,
        ).pack(anchor="w")
        ai = panel(page, padx=20, pady=14)
        ai.pack(fill="both", expand=True, pady=(10, 0))
        label(ai, f"Codex   /   {MODEL}", 14, FG, True).pack(anchor="w")
        label(
            ai,
            "Ask Codex sends capacity numbers, job estimates and the decision to OpenAI using your ChatGPT sign-in. Each request uses Codex allowance. No process names or commands are included.",
            10,
            SOFT,
            wraplength=760,
        ).pack(anchor="w", pady=5)
        row = panel(ai)
        row.pack(fill="x", pady=8)
        self.ask = action(row, "Ask Codex", self.explain, True)
        self.ask.pack(side="left")
        self.context = label(row, "", 9, SOFT)
        self.context.pack(side="left", padx=12)
        self.advice = label(
            ai, "Model output is advisory only.", 10, SOFT, wraplength=740
        )
        self.advice.pack(fill="x")

    def queue_page(self, page):
        self.reviewed = ()
        box = panel(page, padx=18, pady=14)
        box.pack(fill="both", expand=True)
        label(box, "Review a local plan", 15, FG, True).pack(anchor="w")
        label(
            box,
            "A plan can run any program with your permissions. Only open trusted plans. Review each argument before starting. Stop prevents further launches. Active jobs finish normally.",
            10,
            GOLD,
            wraplength=780,
        ).pack(anchor="w", pady=6)
        row = panel(box)
        row.pack(fill="x", pady=8)
        self.pick = action(row, "Open JSON plan", self.open_queue)
        self.apply = action(row, "Run reviewed jobs", self.run_queue, True)
        self.halt = action(row, "Stop queue", self.stop.set)
        for button in (self.pick, self.apply, self.halt):
            button.pack(side="left", padx=(0, 8))
        self.apply.config(state="disabled")
        self.halt.config(state="disabled")
        self.note = label(box, "Interactive budget   /   No plan loaded", 10, SOFT)
        self.note.pack(fill="x")
        self.review = tk.Text(
            box,
            bg=BG,
            fg=FG,
            relief="flat",
            height=11,
            width=72,
            wrap="char",
            font=("Consolas", 10),
            padx=12,
            pady=10,
            state="disabled",
        )
        self.review.pack(fill="both", expand=True, pady=6)

    def open_queue(self):
        path = filedialog.askopenfilename(filetypes=[("Job plan", "*.json")])
        if not path:
            return
        self.reviewed = ()
        self.apply.config(state="disabled")
        self.review.config(state="normal")
        self.review.delete("1.0", "end")
        try:
            self.reviewed = tuple(load(path, {}))
            for i, j in enumerate(self.reviewed):
                self.review.insert(
                    "end",
                    f"{i}   {j.category}   {j.need}\n{json.dumps(j.argv, ensure_ascii=True)}\n\n",
                )
            self.note.config(
                text=f"{len(self.reviewed)} jobs   /   Scroll to inspect all commands"
            )
            self.apply.config(state="normal")
        except (OSError, ValueError, TypeError):
            self.note.config(text="Invalid or unreadable plan")
        finally:
            self.review.config(state="disabled")

    def run_queue(self):
        if not self.reviewed:
            return
        self.stop.clear()
        jobs = self.reviewed
        self.halt.config(state="normal")
        for button in (self.start, self.pick, self.apply):
            button.config(state="disabled")

        def update(message):
            self.note.config(text=message)

        def done(result):
            self.halt.config(state="disabled")
            for button in (self.start, self.pick, self.apply):
                button.config(state="normal")
            update(
                f"Complete   /   {result['seconds']:.2f}s"
                if isinstance(result, dict)
                else result
            )

        def notify(line):
            self.updates.put((update, line))

        self.run(
            lambda: run_reviewed(
                jobs,
                "interactive",
                local_dir(),
                notify=notify,
                cancelled=self.stop.is_set,
            ),
            done,
        )

    def benchmark(self, page):
        box = panel(page, padx=20, pady=16)
        box.pack(fill="both", expand=True)
        label(box, "Vector search   /   CPU", 16, FG, True).pack(anchor="w")
        label(
            box,
            "Run identical searches with default and managed scheduling. Four timed pairs plus warm-up. Expect high CPU use. Wait until other heavy jobs finish.",
            11,
            SOFT,
            wraplength=760,
        ).pack(anchor="w", pady=8)
        row = panel(box)
        row.pack(fill="x", pady=8)
        self.start = action(row, "Run comparison", self.begin, True)
        self.start.pack(side="left", padx=(0, 8))
        self.cancel = action(row, "Stop after active jobs", self.stop.set)
        self.cancel.pack(side="left")
        self.cancel.config(state="disabled")
        self.outcome = label(box, "Ready", 13, MINT, True, wraplength=780)
        self.outcome.pack(fill="x", pady=(10, 4))
        self.log = label(box, "", 10, SOFT)
        self.log.configure(font=("Consolas", 10))
        self.log.pack(fill="x")
        self.lines = deque(maxlen=9)

    def begin(self):
        self.pick.config(state="disabled")
        self.apply.config(state="disabled")
        self.lines.clear()
        self.stop.clear()
        self.start.config(state="disabled")
        self.cancel.config(state="normal")
        self.outcome.config(text="Checking outputs…")

        def report(text):
            self.updates.put((self.append, text))

        self.run(lambda: compare(4, report, self.stop.is_set), self.finished)

    def append(self, text):
        self.lines.append(text)
        self.log.config(text="\n".join(self.lines))

    def finished(self, result):
        self.pick.config(state="normal")
        if self.reviewed:
            self.apply.config(state="normal")
        self.start.config(state="normal")
        self.cancel.config(state="disabled")
        if isinstance(result, dict):
            a, b, d, _ = result["summary"]["seconds"]
            result = f"Identical results    /    {a:.2f}s → {b:.2f}s median batch    /    {d:+.1f}%"
        self.outcome.config(text=result)

    def toggle(self):
        self.sort_ram = not self.sort_ram
        self.sort.config(text="Sort by CPU" if self.sort_ram else "Sort by RAM")
        self.processes()

    def processes(self):
        if self.state:
            rows = sorted(
                self.state["processes"],
                key=lambda r: r[int(self.sort_ram)],
                reverse=True,
            )
            text = ["PROCESS                     CPU       RAM"]
            text += [
                f"{name[:25]:25} {pct:5.1f}% {ram:5} MiB" for pct, ram, name in rows[:7]
            ]
            self.proc.config(text="\n\n".join(text[:2]) + "\n" + "\n".join(text[2:]))

    def inspect(self):
        path = filedialog.askdirectory()
        if path:
            self.scan.config(state="disabled")

            def done(result):
                self.scan.config(state="normal")
                self.insight.config(
                    text=("%d folders • %d single JSON • %d skipped • %s" % result)
                    if isinstance(result, tuple)
                    else result
                )

            self.run(lambda: audit(path), done)

    def evaluate(self, *_):
        try:
            need = Need(*(int(e.get()) for e in self.inputs))
        except ValueError:
            self.decision.config(text="Check thread and memory values", fg=GOLD)
            return
        if not self.state:
            self.decision.config(text="Waiting for sample", fg=SOFT)
            return
        hold = self.policy.hold(self.state, need) or extra_hold(
            self.policy.slots, need, [], live()
        )
        self.decision.config(
            text="Wait   /   " + hold if hold else "Fits current budget",
            fg=GOLD if hold else MINT,
        )
        return need, hold

    def explain(self):
        spec = self.evaluate()
        if spec:
            self.ask.config(state="disabled")
            self.advice.config(text="Asking Codex about this snapshot…")
            state = self.state
            need, hold = spec
            self.context.config(
                text=f"{self.sample_time}   /   {need.threads} threads   /   {need.ram} MiB RAM   /   {need.vram} MiB VRAM   /   {'HOLD' if hold else 'FITS'}"
            )

            def finish(text):
                self.ask.config(state="normal")
                self.advice.config(text=text)

            self.run(lambda: advise(state, need, hold, self.policy), finish)

    def sample(self):
        signal = live()
        if signal.get("in_game") and signal.get("load"):
            # Avoid competing with the foreground game for process scans.
            self.display(
                dict(signal["load"], processes=[], rate=None, volumes={}, light=True)
            )
        else:
            self.run(self.monitor.read, self.display)

    def display(self, s):
        self.state = s if isinstance(s, dict) else None
        if self.state:
            self.sample_time = strftime("%H:%M:%S")
            self.policy.observe(s)
            signal = live()
            caption = (
                f"●   AUTO   /   {description(signal).upper()}   /   {signal['adjusted']} REDUCED"
                if signal
                else "●   LOCAL   /   LIVE"
            )
            self.status.config(text=caption, fg=MINT)
            g = s["gpu"]
            data = [
                (s["cpu"], f"{self.policy.slots} physical slots"),
                (
                    100 * (1 - s["free"] / s["total"]),
                    f"{s['free'] / 1024:.1f} GiB available",
                ),
                (
                    g["busy"],
                    f"{g['temp']} °C" + ("  •  cooling" if self.policy.hot else ""),
                )
                if g
                else (None, "Sensor offline"),
                (100 * (1 - g["free"] / g["total"]), f"{g['free']} MiB free")
                if g
                else (None, "Sensor offline"),
            ]
            for (num, spark, caption, color), (pct, detail), hist in zip(
                self.cards, data, self.samples
            ):
                num.config(text="—" if pct is None else f"{pct:.0f}%")
                caption.config(text=detail)
                spark.delete("all")
                if pct is None:
                    hist.clear()
                    continue
                hist.append(pct)
                width = max(1, spark.winfo_width()) / 50
                for i, value in enumerate(reversed(hist)):
                    x = (49 - i) * width
                    spark.create_rectangle(
                        x,
                        39 - max(1, value * 0.38),
                        x + width * 0.72,
                        39,
                        fill=color,
                        outline="",
                    )
            self.processes()
            io = s["rate"]
            lines = [f"{k}  {v[0]} / {v[1]} GiB free" for k, v in s["volumes"].items()]
            if io:
                lines.append(f"Read {io[0]}   /   Write {io[1]} MiB/s")
            if s.get("light"):
                self.proc.config(text="Process detail paused while a game is in front")
                lines.append("Drive scans paused")
            self.storage.config(text="\n".join(lines))
        else:
            self.status.config(text="●   DATA STALE", fg=GOLD)
        self.evaluate()
        self.root.after(3000, self.sample)

    def run(self, fn, done):
        def worker():
            try:
                result = fn()
            except (ValueError, RuntimeError) as error:
                result = str(error)[:120]
            except Exception:
                result = "Unavailable. Check local dependencies and service status."
            self.updates.put((done, result))

        Thread(target=worker, daemon=True).start()

    def poll(self):
        try:
            while True:
                done, result = self.updates.get_nowait()
                done(result)
        except Empty:
            self.root.after(100, self.poll)

    def close(self):
        self.stop.set()
        self.root.destroy()


def dashboard():
    handle = mark(os.getpid())
    try:
        resume()
        start_saved()
        root = tk.Tk()
        Dashboard(root)
        root.mainloop()
    finally:
        unmark(handle)

"""Windows desktop control center for Intel Time-Aware GPIO."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tkinter as tk
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from tgpio_windows import MODE, TgpioDevice, TgpioError, format_utc, is_admin, parse_period_ns, relaunch_as_admin


BG = "#0b1220"
PANEL = "#131d2e"
TEXT = "#e7edf7"
MUTED = "#92a4bd"
ACCENT = "#36c5f0"
GREEN = "#45d483"


class TgpioGui(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("ppstool — TGPIO Control Center")
        self.geometry("1080x720")
        self.minsize(900, 620)
        self.configure(bg=BG)
        self._set_icon()
        self.device: TgpioDevice | None = None
        self.block_count = 0
        self.monitoring = False
        self.last_capture_count: int | None = None
        self.block_var = tk.IntVar(value=0)
        self.edge_var = tk.StringVar(value="Rising")
        self.period_var = tk.StringVar(value="1s")
        self.align_var = tk.BooleanVar(value=True)
        self.connection_var = tk.StringVar(value="Connecting…")
        self.info_var = tk.StringVar(value="")
        self.mode_var = tk.StringVar(value="—")
        self.events_var = tk.StringVar(value="—")
        self.level_var = tk.StringVar(value="—")
        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(80, self.connect)

    def _set_icon(self) -> None:
        """Use the repository artwork when Tk supports PNG window icons."""
        icon_path = Path(__file__).resolve().parent / "assets" / "ppstool-icon.png"
        if not icon_path.is_file():
            return
        try:
            self._icon_image = tk.PhotoImage(file=icon_path)
            self.iconphoto(True, self._icon_image)
        except tk.TclError:
            # Older Tk builds may not have PNG support; the app remains usable.
            self._icon_image = None

    def _style(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 24), foreground=TEXT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Card.TLabel", background=PANEL, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Value.TLabel", background=PANEL, foreground=TEXT, font=("Segoe UI Semibold", 18))
        style.configure("TButton", font=("Segoe UI Semibold", 10), padding=(14, 9))
        style.configure("Accent.TButton", background=ACCENT, foreground="#07111d")
        style.map("Accent.TButton", background=[("active", "#68d8f5")])
        style.configure("TCheckbutton", background=PANEL, foreground=TEXT)
        style.configure("TRadiobutton", background=PANEL, foreground=TEXT)
        style.configure("TLabelframe", background=PANEL, foreground=TEXT, padding=14)
        style.configure("TLabelframe.Label", background=PANEL, foreground=TEXT, font=("Segoe UI Semibold", 11))
        style.configure("TEntry", fieldbackground="#0d1727", foreground=TEXT)
        style.configure("TCombobox", fieldbackground="#0d1727", foreground=TEXT)

    def _build(self) -> None:
        shell = ttk.Frame(self, padding=24)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(3, weight=1)

        header = ttk.Frame(shell)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 20))
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text="ppstool", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(header, textvariable=self.connection_var, style="Muted.TLabel").grid(row=0, column=1, sticky="e")
        ttk.Label(header, text="Intel Time-Aware GPIO • Windows Control Center", style="Muted.TLabel").grid(row=1, column=0, sticky="w")

        cards = ttk.Frame(shell)
        cards.grid(row=1, column=0, sticky="ew", pady=(0, 16))
        for i in range(3): cards.columnconfigure(i, weight=1)
        self._card(cards, 0, "BLOCK MODE", self.mode_var)
        self._card(cards, 1, "CAPTURE EVENTS", self.events_var)
        self._card(cards, 2, "OUTPUT LEVEL", self.level_var)

        controls = ttk.Frame(shell, style="Panel.TFrame", padding=18)
        controls.grid(row=2, column=0, sticky="ew", pady=(0, 16))
        for i in range(4): controls.columnconfigure(i, weight=1)
        ttk.Label(controls, text="Hardware block", style="Card.TLabel").grid(row=0, column=0, sticky="w")
        self.block_box = ttk.Combobox(controls, textvariable=self.block_var, values=(0, 1), state="readonly", width=8)
        self.block_box.grid(row=1, column=0, sticky="ew", padx=(0, 12))
        self.block_box.bind("<<ComboboxSelected>>", lambda _e: self.refresh_status())
        ttk.Label(controls, text="Input edge", style="Card.TLabel").grid(row=0, column=1, sticky="w")
        ttk.Combobox(controls, textvariable=self.edge_var, values=("Rising", "Falling", "Both"), state="readonly").grid(row=1, column=1, sticky="ew", padx=(0, 12))
        ttk.Label(controls, text="Output period", style="Card.TLabel").grid(row=0, column=2, sticky="w")
        ttk.Entry(controls, textvariable=self.period_var).grid(row=1, column=2, sticky="ew", padx=(0, 12))
        ttk.Checkbutton(controls, text="Align rising edge to UTC second", variable=self.align_var).grid(row=1, column=3, sticky="w")

        lower = ttk.PanedWindow(shell, orient="horizontal")
        lower.grid(row=3, column=0, sticky="nsew")
        actions = ttk.Labelframe(lower, text="Controls")
        logbox = ttk.Labelframe(lower, text="Activity")
        lower.add(actions, weight=2); lower.add(logbox, weight=3)
        for i in range(2): actions.columnconfigure(i, weight=1)
        ttk.Button(actions, text="Enable input", style="Accent.TButton", command=self.enable_input).grid(row=0, column=0, sticky="ew", padx=(0, 8), pady=(0, 8))
        self.watch_button = ttk.Button(actions, text="Watch captures", command=self.toggle_monitor)
        self.watch_button.grid(row=0, column=1, sticky="ew", pady=(0, 8))
        ttk.Button(actions, text="Start output", style="Accent.TButton", command=self.start_output).grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(0, 8))
        ttk.Button(actions, text="Stop output", command=self.stop_output).grid(row=1, column=1, sticky="ew", pady=(0, 8))
        ttk.Button(actions, text="Invert polarity", command=self.invert_output).grid(row=2, column=0, sticky="ew", padx=(0, 8))
        ttk.Button(actions, text="Refresh", command=self.refresh_all).grid(row=2, column=1, sticky="ew")
        ttk.Label(actions, textvariable=self.info_var, style="Card.TLabel", wraplength=350, justify="left").grid(row=3, column=0, columnspan=2, sticky="ew", pady=(18, 0))
        logbox.rowconfigure(0, weight=1); logbox.columnconfigure(0, weight=1)
        self.log = ScrolledText(logbox, bg="#08101c", fg="#cbd8e9", insertbackground=TEXT,
                                relief="flat", font=("Cascadia Mono", 9), wrap="word", padx=10, pady=10)
        self.log.grid(row=0, column=0, sticky="nsew")
        self.log.configure(state="disabled")

    def _card(self, parent: ttk.Frame, column: int, title: str, variable: tk.StringVar) -> None:
        frame = ttk.Frame(parent, style="Panel.TFrame", padding=16)
        frame.grid(row=0, column=column, sticky="ew", padx=(0 if column == 0 else 6, 0 if column == 2 else 6))
        ttk.Label(frame, text=title, style="Card.TLabel").pack(anchor="w")
        ttk.Label(frame, textvariable=variable, style="Value.TLabel").pack(anchor="w", pady=(4, 0))

    @property
    def block(self) -> int: return int(self.block_var.get())

    def connect(self) -> None:
        try:
            self.device = TgpioDevice()
            info = self.device.info()
            self.block_count = int(info.block_count)
            self.block_box.configure(values=tuple(range(self.block_count)))
            self.connection_var.set("● Driver connected")
            bases = ", ".join(f"0x{info.mmio_base[i]:X}" for i in range(self.block_count))
            self.info_var.set(f"ART {info.art_frequency_hz / 1_000_000:g} MHz  •  TSC/ART {info.tsc_art_numerator}/{info.tsc_art_denominator}\nMMIO {bases}")
            self.write_log("Connected to \\.\\TGPIO")
            self.refresh_all()
        except Exception as exc:
            self.connection_var.set("● Driver unavailable")
            self.show_error(exc)

    def require_device(self) -> TgpioDevice:
        if self.device is None: raise TgpioError("TGPIO driver is not connected")
        return self.device

    def refresh_all(self) -> None:
        self.refresh_status()
        try:
            xt = self.require_device().crosstimestamp()
            self.write_log(f"Cross timestamp: {format_utc(xt.systime_100ns)} • bracket {xt.tsc_after - xt.tsc_before} TSC cycles")
        except Exception as exc: self.show_error(exc)

    def refresh_status(self) -> None:
        try:
            status = self.require_device().status(self.block)
            self.mode_var.set(MODE.get(status.mode, "Unknown"))
            self.events_var.set(f"{status.event_count:,}")
            self.level_var.set("High" if status.flop_high else "Low")
        except Exception as exc: self.show_error(exc)

    def enable_input(self) -> None:
        try:
            self.require_device().set_input(self.block, self.edge_var.get())
            self.write_log(f"Block {self.block}: {self.edge_var.get().lower()}-edge capture enabled")
            self.refresh_status()
        except Exception as exc: self.show_error(exc)

    def start_output(self) -> None:
        try:
            period = parse_period_ns(self.period_var.get())
            cycles, actual = self.require_device().start_output(self.block, period, self.align_var.get())
            self.write_log(f"Block {self.block}: output started • {actual:,} ns actual • {cycles:,} ART cycles")
            self.refresh_status()
        except Exception as exc: self.show_error(exc)

    def stop_output(self) -> None:
        try:
            self.require_device().stop_output(self.block)
            self.write_log(f"Block {self.block}: output stopped")
            self.refresh_status()
        except Exception as exc: self.show_error(exc)

    def invert_output(self) -> None:
        try:
            self.require_device().invert_output(self.block)
            self.write_log(f"Block {self.block}: output polarity inverted")
            self.refresh_status()
        except Exception as exc: self.show_error(exc)

    def toggle_monitor(self) -> None:
        self.monitoring = not self.monitoring
        self.last_capture_count = None
        self.watch_button.configure(text="Stop watching" if self.monitoring else "Watch captures")
        if self.monitoring:
            self.write_log(f"Watching captures on block {self.block}…")
            self.after(10, self.poll_capture)

    def poll_capture(self) -> None:
        if not self.monitoring: return
        try:
            reading = self.require_device().read_capture(self.block)
            if self.last_capture_count is None:
                self.last_capture_count = reading.event_count
            elif reading.event_count != self.last_capture_count:
                delta = reading.event_count - self.last_capture_count
                self.last_capture_count = reading.event_count
                self.events_var.set(f"{reading.event_count:,}")
                self.write_log(f"Event {reading.event_count:,} (+{delta}) • ART {reading.art_cycles:,} • {reading.utc_text}")
        except Exception as exc:
            self.monitoring = False; self.watch_button.configure(text="Watch captures"); self.show_error(exc); return
        self.after(50, self.poll_capture)

    def write_log(self, text: str) -> None:
        self.log.configure(state="normal"); self.log.insert("end", text + "\n"); self.log.see("end"); self.log.configure(state="disabled")

    def show_error(self, exc: Exception) -> None:
        self.write_log(f"ERROR: {exc}")
        messagebox.showerror("ppstool", str(exc), parent=self)

    def close(self) -> None:
        self.monitoring = False
        if self.device: self.device.close()
        self.destroy()


def main() -> int:
    if os.name != "nt":
        print("This GUI is for Windows. Use ppstool-gui.py on Linux.", file=sys.stderr); return 1
    if not is_admin():
        if relaunch_as_admin(): return 0
        messagebox.showerror("ppstool", "Administrator access is required to open the TGPIO driver.")
        return 1
    TgpioGui().mainloop()
    return 0


if __name__ == "__main__": raise SystemExit(main())

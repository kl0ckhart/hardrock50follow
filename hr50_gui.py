#!/usr/bin/env python3
"""
hr50_gui.py - a window for hr50_follow: shows the rig frequency, the HR-50's
band, mode, ATU, temperature, voltage and the last tune / transmission, with
buttons to tune and to change the amp's keying mode and ATU.

It uses hr50_follow.py (which must be in the same folder) for everything it
does, so it behaves exactly like the 'hr50' command. Settings are kept in
hr50_gui_settings.json next to this file.

Needs Python 3 with Tkinter (on a Mac with Homebrew: brew install python-tk)
and pyserial in the same Python (your ~/hr50/venv).
Run:  ~/hr50/venv/bin/python ~/hr50/hr50_gui.py
"""

import json
import logging
import os
import queue
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
    import tkinter as tk
    from tkinter import ttk, messagebox
    import tkinter.font as tkfont
except ImportError:
    sys.exit("Tkinter is missing. On a Mac with Homebrew run: brew install python-tk\n"
             "On Ubuntu run: sudo apt install python3-tk")

import hr50_follow as core  # noqa: E402  (needs HERE on sys.path)

SETTINGS_FILE = os.path.join(HERE, "hr50_gui_settings.json")

# (key, label, kind, extra) - kind: "port", "choice", "float", "int", "text"
# Settings, grouped as they appear in the Settings window.
# (key, label, kind, extra) - kind: "port", "choice", "float", "int", "text"
SECTIONS = [
    ("Radio", [
        ("rig_name", "Radio name (KX2, KX3, IC-705…)", "text", None),
        ("rig_control", "Radio control program", "choice", ["flrig", "rigctld"]),
        ("flrig_host", "Flrig address", "text", None),
        ("flrig_port", "Flrig port", "int", None),
        ("rigctld_host", "rigctld address", "text", None),
        ("rigctld_port", "rigctld port", "int", None),
        ("poll", "Poll interval (s)", "float", None),
        ("settle", "Settle time (s)", "float", None),
        ("flrig_button_start", "Flrig button at Start (0 = none)", "int", None),
        ("flrig_button_stop", "Flrig button at Stop (0 = none)", "int", None),
    ]),
    ("Amplifier", [
        ("port", "HR-50 serial port", "port", None),
        ("baud", "HR-50 baud rate", "choice", ["9600", "19200", "38400", "57600"]),
        ("status_every", "Read status every (s, 0 = off)", "float", None),
        ("amp_mode", "Amp mode at Start (after start button)", "choice",
         ["leave alone", "OFF", "PTT", "COR", "QRP"]),
        ("atu", "Amp ATU at Start", "choice", ["leave alone", "Bypass", "Active"]),
        ("stop_amp_mode", "Amp mode at Stop (before stop button)", "choice",
         ["leave alone", "OFF", "PTT", "COR", "QRP"]),
        ("stop_atu", "Amp ATU at Stop", "choice", ["leave alone", "Bypass", "Active"]),
    ]),
    ("Power", [
        ("max_power", "Radio power limit with amp (W)", "float", None),
        ("tune_power", "Tune power (W)", "float", None),
    ]),
    ("Tuning", [
        ("tune", "Auto-tune on band change", "choice", ["band", "never"]),
        ("tune_in_data", "Auto-tune in data modes", "choice", ["no", "yes"]),
        ("no_tune", "Never auto-tune on (e.g. 30m,60m)", "text", None),
        ("tune_mode", "Tune mode", "choice", ["AM", "CW", "FM", "DATA"]),
        ("tune_seconds", "Tune time (s)", "float", None),
    ]),
    ("Window", [
        ("window_width", "Window width (pixels)", "int", None),
    ]),
]
# Left and right columns of the Settings window.
COLUMNS = [["Radio", "Power"], ["Amplifier", "Tuning", "Window"]]
FIELDS = [f for _, fields in SECTIONS for f in fields]


# Your known-good values; everything else comes from hr50_follow's defaults.
GUI_DEFAULTS = {"baud": 19200, "settle": 0.5, "poll": 0.2,
                "port": "", "show_log": True, "window_width": 425,
                "window_pos": None, "tune_in_data": "no",
                "amp_mode": "COR", "atu": "Active",
                "stop_amp_mode": "OFF", "stop_atu": "Bypass"}


def default_settings():
    args = core.build_parser().parse_args([])
    s = {k: getattr(args, k) for k, _, _, _ in FIELDS if hasattr(args, k)}
    s.update(GUI_DEFAULTS)
    return s


def load_settings():
    s = default_settings()
    try:
        with open(SETTINGS_FILE) as fh:
            saved = json.load(fh)
        s.update({k: v for k, v in saved.items() if k in s})
    except FileNotFoundError:
        pass
    except Exception as e:  # unreadable file: keep defaults, say so
        print("Could not read %s: %s" % (SETTINGS_FILE, e))
    return s


def save_settings(s):
    with open(SETTINGS_FILE, "w") as fh:
        json.dump(s, fh, indent=2)


def settings_to_args(s):
    """Build hr50_follow's options from GUI settings. Returns (args, error)."""
    args = core.build_parser().parse_args([])
    for k, v in s.items():
        setattr(args, k, v)
    args.baud = int(args.baud)
    for k in ("amp_mode", "atu", "stop_amp_mode", "stop_atu"):
        v = str(getattr(args, k) or "").strip().lower()
        setattr(args, k, None if v in ("", "leave alone", "none") else v)
    args.tune_in_data = str(args.tune_in_data).lower() in ("yes", "true", "1")
    args.flrig_port = int(args.flrig_port)
    args.flrig_button_start = int(args.flrig_button_start or 0)
    args.flrig_button_stop = int(args.flrig_button_stop or 0)
    args.rigctld_port = int(args.rigctld_port)
    if not args.port:
        return None, "Choose the HR-50's serial port in Settings."
    err = core.check_args(args)
    return (None, err) if err else (args, None)


def fmt_freq(hz):
    if not hz:
        return "--.---.---"
    mhz, rest = divmod(int(hz), 1_000_000)
    khz, h = divmod(rest, 1000)
    return "%d.%03d.%03d" % (mhz, khz, h)


def fmt_report(r, short=False):
    """'SWR 1.0:1, 29 W pk, 29 W avg' (or 'SWR 1.0:1, 29 W') from a parsed HRMX dict."""
    if not r:
        return "no power/SWR report"
    try:
        swr = int(r["S"]) / 10.0
        if short:
            return "SWR %.1f:1, %s W" % (swr, r["P"])
        return "SWR %.1f:1, %s W pk, %s W avg" % (swr, r["P"], r["A"])
    except (KeyError, ValueError):
        return str(r)


SWR_WARN, SWR_BAD = 2.0, 3.0
COLOR_OK, COLOR_WARN, COLOR_BAD = "#000000", "#d97a00", "#d00000"


def swr_color(r):
    """Text color for a parsed HRMX report: orange above 2.0:1, red above 3:1."""
    try:
        swr = int(r["S"]) / 10.0
    except (KeyError, ValueError, TypeError):
        return COLOR_OK
    if swr > SWR_BAD:
        return COLOR_BAD
    if swr > SWR_WARN:
        return COLOR_WARN
    return COLOR_OK


def short_result(text):
    """Keep the amp's tune result short so the line doesn't wrap."""
    t = (text or "").strip()
    low = t.lower()
    codes = {"a": "Aborted", "e": "SWR >6:1", "f": "No match <2:1",
             "h": "Power too high", "l": "Power too low", "t": "Tuned OK",
             "s": "Tuned OK"}
    if low in codes:  # single-letter result codes
        return codes[low]
    if "not matched" in low:
        return "No match"
    if "not tuned" in low:
        return "NOT tuned"
    for words, short in ((("abort",), "Aborted"), (("6:1",), "SWR >6:1"),
                         (("2:1",), "No match <2:1"), (("too high", "high"), "Power too high"),
                         (("too low", "low"), "Power too low"),
                         (("no result",), "No result")):
        if any(w in low for w in words):
            return short
    return t if len(t) <= 14 else t[:13] + "…"


# --------------------------------------------------------------------------
# Worker thread: the only place that talks to the amp and the radio
# --------------------------------------------------------------------------
class Worker(threading.Thread):
    def __init__(self, args, events):
        super().__init__(daemon=True)
        self.args = args
        self.events = events          # queue of ("status", dict) / ("ended", msg)
        self.cmds = queue.Queue()     # queue of (name, value)
        self.fol = None

    def send(self, name, value=None):
        self.cmds.put((name, value))

    def run(self):
        self.fol = core.Follower(self.args,
                                 on_status=lambda st: self.events.put(("status", st)))
        try:
            self.fol.start()
        except Exception as e:
            self.events.put(("ended", "Could not start: %s" % e))
            self.fol.stop()
            return
        wait = 0.0
        try:
            while True:
                try:
                    name, value = self.cmds.get(timeout=max(wait, 0.01))
                except queue.Empty:
                    name = None
                if name == "stop":
                    break
                try:
                    if name == "tune":
                        self.fol.tune_here()
                    elif name == "mode":
                        self.fol.set_amp_mode(value)
                    elif name == "atu":
                        self.fol.set_atu(value)
                    elif name == "autotune":
                        self.args.tune = value
                        core.log.info("Auto-tune: %s", value)
                    elif name == "refresh":
                        self.fol.read_amp_status()
                except Exception as e:
                    core.log.error("%s failed: %s", name, e)
                wait = self.fol.step()
        except Exception as e:
            core.log.error("Stopped by an error: %s", e)
        finally:
            self.fol.stop()
            self.events.put(("ended", None))


class QueueLogHandler(logging.Handler):
    def __init__(self, q):
        super().__init__()
        self.q = q

    def emit(self, record):
        self.q.put(("log", (record.levelno, self.format(record))))


# --------------------------------------------------------------------------
# Buttons that can be green (active) or gray (not available). Drawn as labels
# because the Mac's native buttons ignore custom colors.
# --------------------------------------------------------------------------
class FlatButton(tk.Label):
    GREEN, GREEN_DIM = "#2e9e3e", "#9fcfa6"
    BG, BG_HOVER, FG, FG_OFF = "#e6e6e6", "#d4d4d4", "#000000", "#a8a8a8"

    def __init__(self, master, text, command=None, width=None):
        super().__init__(master, text=text, relief="raised", bd=1, padx=7, pady=3,
                         width=width or 0, cursor="hand2")
        self.command = command
        self.enabled = True
        self.selected = False
        self.hover = False
        self.bind("<Button-1>", self._click)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self._paint()

    def _click(self, _e):
        if self.enabled and self.command:
            self.command()

    def _hover(self, on):
        self.hover = on
        self._paint()

    def set_enabled(self, on):
        if self.enabled != on:
            self.enabled = on
            self._paint()

    def set_selected(self, on):
        if self.selected != on:
            self.selected = on
            self._paint()

    def _paint(self):
        if self.selected:
            bg = self.GREEN if self.enabled else self.GREEN_DIM
            fg = "#ffffff"
        else:
            bg = self.BG_HOVER if (self.hover and self.enabled) else self.BG
            fg = self.FG if self.enabled else self.FG_OFF
        self.configure(bg=bg, fg=fg, activebackground=bg,
                       cursor="hand2" if self.enabled else "arrow",
                       relief="sunken" if self.selected else "raised")


# --------------------------------------------------------------------------
# Window
# --------------------------------------------------------------------------
class App:
    def __init__(self, root):
        self.root = root
        self.settings = load_settings()
        self.events = queue.Queue()
        self.worker = None
        self.closing = False
        self.running = False
        self.stopping = False
        self.last_status = {}

        handler = QueueLogHandler(self.events)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s", "%H:%M:%S"))
        core.log.addHandler(handler)
        core.log.setLevel(logging.INFO)
        core.log.propagate = False

        self.update_title()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.build()
        self.toggle_log(save=False)
        self.restore_position()
        self._move_job = None
        self.root.bind("<Configure>", self._on_configure)
        self.set_running(False)
        self.root.after(100, self.pump)
        if not self.settings.get("port"):
            self.root.after(300, self.open_settings)

    # ---- layout ------------------------------------------------------------
    def build(self):
        pad = {"padx": 8, "pady": 3}
        big = tkfont.Font(family="Arial", size=24, weight="bold")  # frequency and band
        bold = tkfont.nametofont("TkDefaultFont").copy()
        bold.configure(weight="bold")

        top = ttk.Frame(self.root)
        top.pack(fill="x", **pad)
        # One button that starts and stops.
        self.start_btn = FlatButton(top, "Start", self.start_stop, width=7)
        self.start_btn.pack(side="left")
        self.settings_btn = FlatButton(top, "⚙", self.open_settings)
        self.settings_btn.pack(side="left", padx=4)
        self.showlog_var = tk.BooleanVar(value=bool(self.settings.get("show_log", True)))
        ttk.Checkbutton(top, text="Log", variable=self.showlog_var,
                        command=self.toggle_log).pack(side="left", padx=6)
        # connection indicators, just left of TX/RX
        ttk.Label(top, text="HR-50").pack(side="right", padx=(0, 12))
        self.amp_dot = tk.Label(top, text="●")
        self.amp_dot.pack(side="right")
        self.rigctl_lbl = ttk.Label(top, text=self.control_name())
        self.rigctl_lbl.pack(side="right", padx=(0, 10))
        self.flrig_dot = tk.Label(top, text="●")
        self.flrig_dot.pack(side="right")

        freq = ttk.Frame(self.root)
        freq.pack(fill="x", **pad)
        self.freq_lbl = ttk.Label(freq, text=fmt_freq(None), font=big)
        self.freq_lbl.pack(side="left")

        amp = ttk.LabelFrame(self.root, text="Amplifier")
        amp.pack(fill="x", **pad)
        ttk.Label(amp, text="Mode").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.mode_btns = {}
        for i, (m, label) in enumerate([("off", "OFF"), ("ptt", "PTT"),
                                        ("cor", "COR"), ("qrp", "QRP")]):
            b = FlatButton(amp, label, lambda m=m: self.send("mode", m))
            b.grid(row=0, column=1 + i, padx=2, pady=3, sticky="ew")
            self.mode_btns[m.upper()] = b
        ttk.Label(amp, text="ATU").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        self.atu_btns = {}
        for i, a in enumerate(["bypass", "active"]):
            b = FlatButton(amp, a.capitalize(), lambda a=a: self.send("atu", a))
            b.grid(row=1, column=1 + i, padx=2, pady=3, sticky="ew")
            self.atu_btns[a.upper()] = b
        amp.columnconfigure(5, weight=1)
        self.temp_lbl = ttk.Label(amp, text="Temp: –", anchor="e")
        self.temp_lbl.grid(row=0, column=5, sticky="e", padx=6, pady=4)
        self.volt_lbl = ttk.Label(amp, text="Supply: –", anchor="e")
        self.volt_lbl.grid(row=1, column=5, sticky="e", padx=6, pady=4)

        tn = ttk.LabelFrame(self.root, text="Tuning")
        tn.pack(fill="x", **pad)
        self.tune_btn = FlatButton(tn, "Tune now", lambda: self.send("tune"))
        self.tune_btn.grid(row=0, column=0, padx=6, pady=4, sticky="w")
        self.auto_var = tk.BooleanVar(value=self.settings.get("tune") != "never")
        self.auto_chk = ttk.Checkbutton(tn, text="Auto-tune", variable=self.auto_var,
                                        command=self.toggle_auto)
        self.auto_chk.grid(row=0, column=1, padx=6, sticky="w")
        self.tuning_lbl = tk.Label(tn, text="", font=bold)
        self.tuning_lbl.grid(row=0, column=2, padx=6, sticky="w")
        tn.columnconfigure(3, weight=1)
        self.power_lbl = ttk.Label(tn, text="", anchor="e")
        self.power_lbl.grid(row=0, column=4, padx=6, sticky="e")
        # Own grid so the label column is only as wide as its labels.
        last = ttk.Frame(tn)
        last.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(0, 4))
        ttk.Label(last, text="Last Tune:").grid(row=0, column=0, sticky="nw", padx=6)
        self.lasttune_lbl = ttk.Label(last, text="–", wraplength=320, justify="left")
        self.lasttune_lbl.grid(row=0, column=1, sticky="w")

        lf = ttk.LabelFrame(self.root, text="Log")
        self.log_frame, self.log_pad = lf, pad
        bar = ttk.Frame(lf)
        bar.pack(fill="x")
        self.detail_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Show every command and reply",
                        variable=self.detail_var, command=self.toggle_detail
                        ).pack(side="left", padx=4)
        ttk.Button(bar, text="Clear", command=lambda: self.logbox.delete("1.0", "end")
                   ).pack(side="right", padx=4)
        self.logbox = tk.Text(lf, height=12, width=40, wrap="word")
        sb = ttk.Scrollbar(lf, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("warn", foreground="#b35c00")
        self.logbox.tag_configure("err", foreground="#c00000")
        self.logbox.tag_configure("dbg", foreground="#777777")

        self.set_dot(self.flrig_dot, None)
        self.set_dot(self.amp_dot, None)

    # ---- helpers ---------------------------------------------------------
    def update_title(self):
        name = self.settings.get("rig_name") or "Radio"
        self.root.title("Hardrock-50 Follow %s  –  %s" % (core.__version__, name))

    def set_dot(self, w, ok):
        w.configure(fg={True: "#1a9c1a", False: "#d00000", None: "#999999"}[ok])

    def send(self, name, value=None):
        if self.worker and self.worker.is_alive():
            self.worker.send(name, value)

    def control_name(self):
        return "rigctld" if self.settings.get("rig_control") == "rigctld" else "Flrig"

    def update_controls(self):
        """Gray out whatever can't be used right now."""
        st, run = self.last_status, self.running
        busy = bool(st.get("tuning"))
        self.start_btn.configure(text="Stop" if run else "Start")
        self.start_btn.set_enabled(not self.stopping)
        self.settings_btn.set_enabled(not run)
        self.tune_btn.set_enabled(run and not busy and bool(st.get("rig_ok"))
                                  and bool(st.get("amp_ok")))
        amp_ok = run and not busy and bool(st.get("amp_ok"))
        for name, b in self.mode_btns.items():
            b.set_enabled(amp_ok)
            b.set_selected(run and st.get("amp_mode") == name)
        for name, b in self.atu_btns.items():
            b.set_enabled(amp_ok)
            b.set_selected(run and st.get("atu") == name)

    def set_running(self, running):
        self.running = running
        if running:
            self.last_status = {}
        self.update_controls()
        if not running:
            self.stopping = False
            self.update_controls()
        if not running:
            self.set_dot(self.flrig_dot, None)
            self.set_dot(self.amp_dot, None)
            self.tuning_lbl.configure(text="")

    def log_line(self, level, text):
        tag = ("err" if level >= logging.ERROR else "warn" if level >= logging.WARNING
               else "dbg" if level < logging.INFO else None)
        # Newest line on top. Stay at the top if that's where you are; if you've
        # scrolled down to read something, don't jump.
        at_top = self.logbox.yview()[0] < 0.01
        self.logbox.insert("1.0", text + "\n", tag)
        lines = int(self.logbox.index("end-1c").split(".")[0])
        if lines > 2000:
            self.logbox.delete("2001.0", "end")
        if at_top:
            self.logbox.see("1.0")

    # ---- actions -----------------------------------------------------------
    def start(self):
        s = dict(self.settings)
        s["tune"] = s["tune"] if self.auto_var.get() else "never"
        if self.auto_var.get() and s["tune"] == "never":
            s["tune"] = "band"
        args, err = settings_to_args(s)
        if err:
            messagebox.showerror("Can't start", err)
            return
        self.worker = Worker(args, self.events)
        self.worker.start()
        self.set_running(True)

    def start_stop(self):
        if self.running:
            self.stop()
        else:
            self.start()

    def stop(self):
        if self.worker and self.worker.is_alive():
            self.stopping = True
            self.update_controls()
            self.start_btn.configure(text="Stopping…")
            self.worker.send("stop")

    def toggle_auto(self):
        if self.auto_var.get():
            policy = self.settings.get("tune", "band")
            policy = "band" if policy == "never" else policy
        else:
            policy = "never"
        self.send("autotune", policy)

    def toggle_log(self, save=True):
        """Show or hide the log, shrinking the window when it's hidden."""
        show = self.showlog_var.get()
        if show:
            self.log_frame.pack(fill="both", expand=True, **self.log_pad)
        else:
            self.log_frame.pack_forget()
        self.apply_size()
        if save:
            self.settings["show_log"] = show
            try:
                save_settings(self.settings)
            except OSError:
                pass

    def apply_size(self):
        """Fixed width (Settings: window width); height fits the contents."""
        try:
            width = max(380, int(self.settings.get("window_width") or 425))
        except (TypeError, ValueError):
            width = 425
        self.root.update_idletasks()
        height = self.root.winfo_reqheight()
        self.root.minsize(width, height if not self.showlog_var.get() else 0)
        self.root.geometry("%dx%d" % (width, height))

    # ---- window position --------------------------------------------------
    def _geometry_pos(self):
        """(x, y) from the window's geometry string 'WxH+X+Y' (X/Y may be negative)."""
        m = re.match(r"\d+x\d+([+-]-?\d+)([+-]-?\d+)$", self.root.geometry())
        if not m:
            return None
        return int(m.group(1).replace("+-", "-").lstrip("+")), \
            int(m.group(2).replace("+-", "-").lstrip("+"))

    def restore_position(self):
        pos = self.settings.get("window_pos")
        if not (isinstance(pos, (list, tuple)) and len(pos) == 2):
            return
        x, y = int(pos[0]), int(pos[1])
        # Don't put the window where it can't be seen (e.g. a monitor that has
        # since been unplugged): it must start within the area Tk knows about.
        self.root.update_idletasks()
        vx, vy = self.root.winfo_vrootx(), self.root.winfo_vrooty()
        vw = max(self.root.winfo_vrootwidth(), self.root.winfo_screenwidth())
        vh = max(self.root.winfo_vrootheight(), self.root.winfo_screenheight())
        if not (vx - 50 <= x <= vx + vw - 100 and vy <= y <= vy + vh - 60):
            return
        self.root.geometry("+%d+%d" % (x, y))

    def _on_configure(self, event):
        if event.widget is not self.root:
            return
        if self._move_job:
            self.root.after_cancel(self._move_job)
        self._move_job = self.root.after(800, self.save_position)

    def save_position(self):
        self._move_job = None
        pos = self._geometry_pos()
        if pos and list(pos) != self.settings.get("window_pos"):
            self.settings["window_pos"] = list(pos)
            try:
                save_settings(self.settings)
            except OSError:
                pass

    def toggle_detail(self):
        core.log.setLevel(logging.DEBUG if self.detail_var.get() else logging.INFO)

    def on_close(self):
        self.save_position()
        if self.worker and self.worker.is_alive():
            self.closing = True
            self.stop()
            self.root.after(6000, self.root.destroy)  # give up waiting after 6 s
        else:
            self.root.destroy()

    # ---- events from the worker ------------------------------------------
    def pump(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log":
                    self.log_line(*data)
                elif kind == "status":
                    self.show_status(data)
                elif kind == "ended":
                    if data:
                        self.log_line(logging.ERROR, data)
                    self.set_running(False)
                    if self.closing:
                        self.root.destroy()
                        return
        except queue.Empty:
            pass
        self.root.after(100, self.pump)

    def show_status(self, st):
        self.freq_lbl.configure(text=fmt_freq(st.get("freq")))
        self.last_status = st
        self.set_dot(self.flrig_dot, st.get("rig_ok"))
        self.set_dot(self.amp_dot, st.get("amp_ok"))
        self.update_controls()
        if st.get("temp"):
            self.temp_lbl.configure(text="Temp: %s" % st["temp"])
        if st.get("volts"):
            self.volt_lbl.configure(text="Supply: %s V" % st["volts"])
        if st.get("rig_power") is not None:
            self.power_lbl.configure(text="%s %g W (max %g)"
                                     % (self.settings.get("rig_name") or "Radio",
                                        st["rig_power"], self.settings["max_power"]))
        self.tuning_lbl.configure(text="TUNING…" if st.get("tuning") else "",
                                  fg="#d00000")
        lt = st.get("last_tune")
        if lt:
            band = core.band_for(lt["freq"])[1] if lt.get("freq") else None
            text = "%s, %s  %s%s" % (
                short_result(lt["result"]), fmt_report(lt["report"], short=True),
                band + " " if band else "",
                time.strftime("%H:%M", time.localtime(lt["time"])))
            color = (COLOR_BAD if lt["result"].upper().startswith("NOT")
                     else swr_color(lt["report"]))
            self.lasttune_lbl.configure(text=text, foreground=color)

    # ---- settings dialog ---------------------------------------------------
    def open_settings(self):
        if self.worker and self.worker.is_alive():
            return
        SettingsDialog(self)


class SettingsDialog:
    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("Settings")
        self.win.transient(app.root)
        self.vars = {}
        s = app.settings
        frm = ttk.Frame(self.win, padding=10)
        frm.pack(fill="both", expand=True)
        head = tkfont.nametofont("TkDefaultFont").copy()
        head.configure(weight="bold")
        sections = dict(SECTIONS)
        rows_used = 0
        for col_no, names in enumerate(COLUMNS):
            col = ttk.Frame(frm)
            col.grid(row=0, column=col_no, sticky="nw", padx=(0, 18) if col_no == 0 else 0)
            r = 0
            for name in names:
                ttk.Label(col, text=name, font=head).grid(
                    row=r, column=0, columnspan=3, sticky="w", pady=(8 if r else 0, 2))
                r += 1
                for key, label, kind, extra in sections[name]:
                    self._field(col, r, s, key, label, kind, extra)
                    r += 1
            rows_used = max(rows_used, r)
        note = ("The radio's cable is a serial port too - pick the HR-50's. Not sure "
                "which it is? Unplug the amp's USB cable, press Refresh, and see "
                "which port disappears.")
        ttk.Label(frm, text=note, wraplength=620, foreground="#555"
                  ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(10, 4))
        btns = ttk.Frame(frm)
        btns.grid(row=2, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(btns, text="Defaults", command=self.defaults).pack(side="left", padx=4)
        ttk.Button(btns, text="Cancel", command=self.win.destroy).pack(side="left", padx=4)
        ttk.Button(btns, text="Save", command=self.save).pack(side="left", padx=4)
        self.win.grab_set()

    def _field(self, parent, r, s, key, label, kind, extra):
        ttk.Label(parent, text=label).grid(row=r, column=0, sticky="w", pady=2,
                                           padx=(0, 10))
        val = s.get(key, "")
        if key == "no_tune" and not isinstance(val, str):
            val = ",".join(sorted(val))
        var = tk.StringVar(value=str(val))
        self.vars[key] = var
        if kind == "port":
            box = ttk.Combobox(parent, textvariable=var, width=22, values=self.ports())
            box.grid(row=r, column=1, sticky="ew", pady=2)
            ttk.Button(parent, text="Refresh",
                       command=lambda b=box: b.configure(values=self.ports())
                       ).grid(row=r, column=2, padx=4)
        elif kind == "choice":
            ttk.Combobox(parent, textvariable=var, width=22, values=extra
                         ).grid(row=r, column=1, sticky="ew", pady=2)
        else:
            ttk.Entry(parent, textvariable=var, width=24
                      ).grid(row=r, column=1, sticky="ew", pady=2)

    @staticmethod
    def ports():
        out = []
        for p in core.serial.tools.list_ports.comports():
            if p.device.startswith("/dev/tty.") and sys.platform == "darwin":
                continue  # on a Mac use the /dev/cu. name
            out.append(p.device)
        return out

    def defaults(self):
        d = default_settings()
        d["port"] = self.vars["port"].get()  # keep the chosen port
        for k, var in self.vars.items():
            v = d.get(k, "")
            var.set(",".join(sorted(v)) if isinstance(v, (set, list)) else str(v))

    def save(self):
        new = {}
        for key, label, kind, extra in FIELDS:
            raw = self.vars[key].get().strip()
            try:
                if kind == "float":
                    new[key] = float(raw)
                elif kind == "int" or key == "baud":
                    new[key] = int(raw)
                else:
                    new[key] = raw
            except ValueError:
                messagebox.showerror("Settings", "%s: '%s' isn't a number." % (label, raw),
                                     parent=self.win)
                return
        if new["port"]:
            args, err = settings_to_args(dict(new))
            if err:
                messagebox.showerror("Settings", err, parent=self.win)
                return
        self.app.settings.update(new)
        self.app.auto_var.set(new["tune"] != "never")
        self.app.update_title()
        self.app.apply_size()
        self.app.rigctl_lbl.configure(text=self.app.control_name())
        try:
            save_settings(self.app.settings)
        except OSError as e:
            messagebox.showerror("Settings", "Could not save: %s" % e, parent=self.win)
            return
        self.win.destroy()


def main():
    root = tk.Tk()
    app = App(root)
    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        # However the window went away, unkey and restore the amp's settings.
        w = app.worker
        if w and w.is_alive():
            w.send("stop")
            w.join(timeout=6)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# Copyright (C) 2026 the Stentor author.
# SPDX-License-Identifier: GPL-3.0-or-later
# Stentor is free software under the GNU General Public License, version 3 or
# later, WITHOUT ANY WARRANTY; see LICENSE. Use at your own risk.
"""
stentor_gui.py - the Stentor window: starts rigctld for the radio, shows the
frequency and the HR-50's mode, ATU, temperature, voltage and last tune, with
buttons to tune and to change the amp's keying mode and ATU.

It uses stentor.py (which must be in the same folder) for everything it does,
so it behaves exactly like the command-line version. Settings are kept in
stentor_settings.json next to this file.

Needs Python 3 with Tkinter (on a Mac with Homebrew: brew install python-tk),
pyserial in the same Python (e.g. ~/stentor/venv) and Hamlib (brew install hamlib).
Run:  ~/stentor/venv/bin/python ~/stentor/stentor_gui.py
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

import stentor as core  # noqa: E402  (needs HERE on sys.path)

SETTINGS_FILE = os.path.join(HERE, "stentor_settings.json")
# Settings saved under the program's old name (hr50rig), picked up once.
OLD_SETTINGS = [os.path.join(HERE, "hr50rig_gui_settings.json"),
                os.path.expanduser("~/hr50rig/hr50rig_gui_settings.json")]

# Settings, grouped as they appear in the Settings window.
# (key, label, kind, extra) - kind: "port", "choice", "float", "int", "text"
SECTIONS = [
    ("Radio", [
        ("rig_name", "Radio name (KX2, KX3, IC-705…)", "text", None),
        ("radio_port", "Radio serial port", "port", None),
        ("radio_baud", "Radio baud rate", "choice", ["4800", "9600", "19200", "38400"]),
        ("radio_model", "Hamlib model (2044 = KX2)", "int", None),
        ("radio_start_cmd", "Radio commands at Start", "text", None),
        ("radio_stop_cmd", "Radio commands at Stop", "text", None),
        ("filter_top", "Widest filter offered (Hz)", "int", None),
        ("poll", "Poll interval (s)", "float", None),
        ("settle", "Settle time (s)", "float", None),
    ]),
    ("rigctld", [
        ("rigctld_port", "rigctld port", "int", None),
        ("leave_rigctld", "Leave rigctld running at Stop", "choice", ["no", "yes"]),
        ("rigctld_verbose", "rigctld log detail (0 = normal, 5 = most)", "choice",
         ["0", "1", "2", "3", "4", "5"]),
        ("rigctld_path", "rigctld path (blank = find it)", "text", None),
    ]),
    ("Amplifier", [
        ("port", "HR-50 serial port", "port", None),
        ("baud", "HR-50 baud rate", "choice", ["9600", "19200", "38400", "57600"]),
        ("max_power", "Radio power limit with amp (W)", "float", None),
        ("amp_mode", "Amp mode at Start (after radio cmds)", "choice",
         ["leave alone", "OFF", "PTT", "COR", "QRP"]),
        ("atu", "Amp ATU at Start", "choice", ["leave alone", "Bypass", "Active"]),
        ("stop_amp_mode", "Amp mode at Stop (before radio cmds)", "choice",
         ["leave alone", "OFF", "PTT", "COR", "QRP"]),
        ("stop_atu", "Amp ATU at Stop", "choice", ["leave alone", "Bypass", "Active"]),
        ("tx_reports", "Amp transmit reports (Last TX)", "choice", ["no", "yes"]),
        ("status_every", "Read status every (s, 0 = off)", "float", None),
    ]),
    ("Tuning", [
        ("tune", "Auto-tune on band change", "choice", ["band", "never"]),
        ("tune_in_data", "Auto-tune in data modes", "choice", ["no", "yes"]),
        ("no_tune", "Never auto-tune on (e.g. 30m,60m)", "text", None),
        ("tune_mode", "Tune mode", "choice", ["AM", "FM", "CW"]),
        ("tune_power", "Tune power (W)", "float", None),
        ("tune_seconds", "Tune time (s)", "float", None),
    ]),
    ("Window", [
        ("window_width", "Window width (640-730 pixels)", "int", None),
    ]),
]
# Left and right columns of the Settings window.
COLUMNS = [["Radio", "rigctld"], ["Amplifier", "Tuning", "Window"]]
FIELDS = [f for _, fields in SECTIONS for f in fields]


# Your known-good values; everything else comes from stentor.py's defaults.
GUI_DEFAULTS = {"baud": 19200, "settle": 0.5, "poll": 0.5, "radio_port": "",
                "radio_baud": 38400, "leave_rigctld": "no", "filter_top": 4000,
                "tx_reports": "no",
                # Your own buttons: [label, radio commands]; "" = an empty slot.
                "buttons": [["HR50 On", "MN023;MP001;MN255;PC010;", "on"],
                            ["HR50 Off", "MN023;MP002;MN255;PC050;", "off"],
                            ["DATA", "MD6;", ""], ["CW", "MD3;", ""],
                            ["", "", ""], ["", "", ""], ["", "", ""], ["", "", ""]],
                "radio_start_cmd": "MN023;MP001;MN255;PC010;",
                "radio_stop_cmd": "MN023;MP002;MN255;PC050;",
                "port": "", "show_log": True, "window_width": 730,
                "rigctld_verbose": 0, "show_rigctld": True,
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
    path = SETTINGS_FILE
    if not os.path.exists(path):  # first run under the new name
        path = next((p for p in OLD_SETTINGS if os.path.exists(p)), path)
    try:
        with open(path) as fh:
            saved = json.load(fh)
        s.update({k: v for k, v in saved.items() if k in s})
    except FileNotFoundError:
        return s
    except Exception as e:  # unreadable file: keep defaults, say so
        print("Could not read %s: %s" % (path, e))
        return s
    buttons = normalize_buttons(s["buttons"])
    if buttons != s["buttons"] or path != SETTINGS_FILE:
        s["buttons"] = buttons  # older format or old file: save it once, converted
        try:
            save_settings(s)
        except OSError:
            pass
    return s


def normalize_buttons(saved):
    """8 x [label, commands, amp], amp "", "on" or "off". Buttons saved before
    0.7.0 were [label, commands]: HR50 On / HR50 Off get their amp setting."""
    out = []
    for b in list(saved or [])[:8]:
        b = list(b)
        if len(b) == 2:
            b.append({"hr50 on": "on", "hr50 off": "off"}.get(b[0].strip().lower(), ""))
        b = (b + ["", "", ""])[:3]
        if b[2] not in ("", "on", "off"):
            b[2] = ""
        out.append(b)
    return (out + [["", "", ""]] * 8)[:8]


def save_settings(s):
    with open(SETTINGS_FILE, "w") as fh:
        json.dump(s, fh, indent=2)


def settings_to_args(s):
    """Build Stentor's options from GUI settings. Returns (args, error)."""
    return core.args_from_settings(s)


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


def meter_color(swr):
    """Text color for a radio SWR reading: orange above 2.0:1, red above 3:1."""
    if swr is None:
        return COLOR_OK
    return COLOR_BAD if swr > SWR_BAD else COLOR_WARN if swr > SWR_WARN else COLOR_OK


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


def autowrap(label):
    """Wrap a label at the width its frame gives it (not a fixed number), so a
    long line wraps instead of being cut off at any window width."""
    def fit(event):
        label.configure(wraplength=max(120, event.width - label.winfo_x() - 4))
    label.master.bind("<Configure>", fit, add="+")


def short_result(text):
    """Keep the amp's tune result short so the line doesn't wrap."""
    t = (text or "").strip()
    low = t.lower()
    codes = {"a": "Aborted", "e": "SWR >6:1", "f": "No match <2:1",
             "h": "Power too high", "l": "Power too low", "t": "OK",
             "s": "OK"}
    if low in codes:  # single-letter result codes
        return codes[low]
    if "not matched" in low:
        return "No match"
    if "not tuned" in low:
        return "NOT tuned"
    if low.startswith("tuned ok"):
        return "OK"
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
                    elif name == "radio_tune":
                        self.fol.radio_tune()
                    elif name == "mode":
                        self.fol.set_amp_mode(value)
                    elif name == "atu":
                        self.fol.set_atu(value)
                    elif name == "autotune":
                        self.args.tune = value
                        core.log.info("Auto-tune: %s", value)
                    elif name == "refresh":
                        self.fol.read_amp_status()
                    elif name == "rig_mode":
                        self.fol.set_rig_mode(value)
                    elif name == "rig_bw":
                        self.fol.set_rig_bw(value)
                    elif name == "rig_button":
                        self.fol.rig_button(value)
                    elif name == "cmd_button":
                        self.fol.command_button(*value)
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
        self.q.put(("log", (record.levelno, self.format(record), record.name)))


# --------------------------------------------------------------------------
# Buttons that can be green (active) or gray (not available). Drawn as labels
# because the Mac's native buttons ignore custom colors.
# --------------------------------------------------------------------------
class FlatButton(tk.Label):
    GREEN, GREEN_DIM = "#2e9e3e", "#9fcfa6"
    BG, BG_HOVER, FG, FG_OFF = "#e6e6e6", "#d4d4d4", "#000000", "#a8a8a8"

    def __init__(self, master, text, command=None, width=None, on=None):
        super().__init__(master, text=text, relief="raised", bd=1, padx=7, pady=3,
                         width=width or 0, cursor="hand2")
        if on:  # (color when on, color when on but unavailable)
            self.GREEN, self.GREEN_DIM = on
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
        # rigctld started with the rigctld button (or for "leave running"):
        self.rig_proc = None      # core.RigctldProcess owned by the window
        self.rig_busy = None      # "starting" / "stopping" while that runs
        self.rig_state = "off"    # "off", "on" (ours), "external" (someone else's)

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
        self.root.after(500, self.check_rigctld)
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
        # rigctld on its own (e.g. for Winlink without the amp following).
        self.rigctld_btn = FlatButton(top, "Start rigctld", self.rigctld_start_stop,
                                      width=12)
        self.rigctld_btn.pack(side="left", padx=(10, 0))
        # connection indicators, just left of TX/RX
        ttk.Label(top, text="HR-50").pack(side="right", padx=(0, 12))
        self.amp_dot = tk.Label(top, text="●")
        self.amp_dot.pack(side="right")
        self.rigctl_lbl = ttk.Label(top, text=self.control_name())
        self.rigctl_lbl.pack(side="right", padx=(0, 10))
        self.rig_dot = tk.Label(top, text="●")
        self.rig_dot.pack(side="right")

        freq = ttk.Frame(self.root)
        freq.pack(fill="x", **pad)
        self.freq_lbl = ttk.Label(freq, text=fmt_freq(None), font=big)
        self.freq_lbl.pack(side="left")

        row = ttk.Frame(self.root)
        row.pack(fill="x", **pad)
        row.columnconfigure(0, weight=1, uniform="half")  # Radio | Amplifier+Tuning,
        row.columnconfigure(1, weight=1, uniform="half")  # the same width
        radio = ttk.LabelFrame(row, text="Radio")
        radio.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        rf = ttk.Frame(radio)
        rf.pack(fill="x")
        ttk.Label(rf, text="Mode").grid(row=0, column=0, sticky="w", padx=6, pady=4)
        self.rmode_var = tk.StringVar(value="")
        self.rmode_box = ttk.Combobox(rf, textvariable=self.rmode_var, width=9,
                                      state="disabled", values=[])
        self.rmode_box.grid(row=0, column=1, sticky="w", padx=2, pady=4)
        self.rmode_box.bind("<<ComboboxSelected>>",
                            lambda e: self.send("rig_mode", self.rmode_var.get()))
        ttk.Label(rf, text="Filter").grid(row=1, column=0, sticky="w", padx=6, pady=4)
        ff = ttk.Frame(rf)
        ff.grid(row=1, column=1, sticky="w", padx=2, pady=4)
        self.bw_var = tk.StringVar(value="")
        self.bw_box = ttk.Combobox(ff, textvariable=self.bw_var, width=6,
                                   state="disabled", values=self.filter_values())
        self.bw_box.pack(side="left")
        self.bw_box.bind("<<ComboboxSelected>>", self.pick_bw)
        ttk.Label(ff, text="Hz").pack(side="left", padx=(4, 6))
        ttk.Label(rf, text="Power").grid(row=2, column=0, sticky="w", padx=6, pady=4)
        self.power_lbl = ttk.Label(rf, text="–")
        # Spans the button's column too, so a long power text ("no limit: amp
        # bypassed") doesn't widen the dropdowns' column and squeeze the button.
        self.power_lbl.grid(row=2, column=1, columnspan=2, sticky="w", padx=2, pady=4)
        rf.columnconfigure(2, weight=1)
        # The radio's own ATU tune, and what it and the last transmission showed.
        self.rtune_btn = FlatButton(rf, "Tune %s" % self.rig_short(),
                                    lambda: self.send("radio_tune"))
        self.rtune_btn.grid(row=0, column=2, rowspan=2, sticky="e", padx=6)
        rl = ttk.Frame(radio)
        rl.pack(fill="x")
        ttk.Label(rl, text="Last Tune:").grid(row=0, column=0, sticky="nw", padx=6)
        self.rlasttune_lbl = ttk.Label(rl, text="–")
        self.rlasttune_lbl.grid(row=0, column=1, sticky="w")
        ttk.Label(rl, text="Last TX:").grid(row=1, column=0, sticky="nw", padx=6)
        self.rlasttx_lbl = ttk.Label(rl, text="–")
        self.rlasttx_lbl.grid(row=1, column=1, sticky="w")
        autowrap(self.rlasttune_lbl)
        autowrap(self.rlasttx_lbl)

        # The radio's own buttons: green when on (PTT red).
        rb = ttk.Frame(radio)
        rb.pack(fill="x", padx=4, pady=(4, 2))
        self.rig_btns = {}
        for i, (key, label) in enumerate([("vfoa", "VFO A"), ("vfob", "VFO B"),
                                          ("ab", "A/B"), ("split", "Split"),
                                          ("att", "ATT"), ("pre", "PRE"),
                                          ("nb", "NB"), ("ptt", "PTT")]):
            b = FlatButton(rb, label, lambda k=key: self.send("rig_button", k),
                           on=("#c62828", "#e6a0a0") if key == "ptt" else None)
            b.grid(row=i // 4, column=i % 4, padx=2, pady=2, sticky="ew")
            self.rig_btns[key] = b
        for c in range(4):
            rb.columnconfigure(c, weight=1, uniform="rb")

        # Your own buttons (label and radio commands set with Edit…).
        ttk.Separator(radio).pack(fill="x", padx=6, pady=3)
        cb = ttk.Frame(radio)
        cb.pack(fill="x", padx=4, pady=(0, 2))
        self.cmd_btns = []
        for i in range(8):
            b = FlatButton(cb, "", lambda i=i: self.press_cmd(i))
            b.grid(row=i // 4, column=i % 4, padx=2, pady=2, sticky="ew")
            self.cmd_btns.append(b)
        for c in range(4):
            cb.columnconfigure(c, weight=1, uniform="cb")
        edit = tk.Label(radio, text="Edit buttons…", fg="#2a6ebb", cursor="hand2")
        edit.pack(anchor="e", padx=6, pady=(0, 4))
        edit.bind("<Button-1>", lambda e: ButtonEditor(self))
        self.show_cmd_buttons()

        right = ttk.Frame(row)  # Amplifier, with Tuning under it
        right.grid(row=0, column=1, sticky="nsew")
        amp = ttk.LabelFrame(right, text="Amplifier")
        amp.pack(fill="x")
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
        info = ttk.Frame(amp)  # its own row: the section is half the window wide
        info.grid(row=2, column=0, columnspan=6, sticky="ew", padx=6, pady=(0, 4))
        self.temp_lbl = ttk.Label(info, text="Temp: –")
        self.temp_lbl.pack(side="left")
        self.volt_lbl = ttk.Label(info, text="Supply: –")
        self.volt_lbl.pack(side="right")

        tn = ttk.LabelFrame(right, text="Amp tuning")
        tn.pack(fill="x", pady=(6, 0))
        self.tune_btn = FlatButton(tn, "Tune now", lambda: self.send("tune"))
        self.tune_btn.grid(row=0, column=0, padx=6, pady=4, sticky="w")
        self.auto_var = tk.BooleanVar(value=self.settings.get("tune") != "never")
        self.auto_chk = ttk.Checkbutton(tn, text="Auto-tune", variable=self.auto_var,
                                        command=self.toggle_auto)
        self.auto_chk.grid(row=0, column=2, padx=6, sticky="w")
        self.tuning_lbl = tk.Label(tn, text="", font=bold)
        self.tuning_lbl.grid(row=0, column=3, padx=6, sticky="w")
        tn.columnconfigure(4, weight=1)
        # Own grid so the label column is only as wide as its labels.
        last = ttk.Frame(tn)
        last.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(0, 4))
        ttk.Label(last, text="Last Tune:").grid(row=0, column=0, sticky="nw", padx=6)
        self.lasttune_lbl = ttk.Label(last, text="–", justify="left")
        self.lasttune_lbl.grid(row=0, column=1, sticky="w")
        ttk.Label(last, text="Last TX:").grid(row=1, column=0, sticky="nw", padx=6)
        self.lasttx_lbl = ttk.Label(last, text=self.lasttx_idle(), justify="left")
        self.lasttx_lbl.grid(row=1, column=1, sticky="w")
        autowrap(self.lasttune_lbl)
        autowrap(self.lasttx_lbl)

        lf = ttk.LabelFrame(self.root, text="Log")
        self.log_frame, self.log_pad = lf, pad
        bar = ttk.Frame(lf)
        bar.pack(fill="x")
        self.detail_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Show every command and reply",
                        variable=self.detail_var, command=self.toggle_detail
                        ).pack(side="left", padx=4)
        self.rigout_var = tk.BooleanVar(value=bool(self.settings.get("show_rigctld", True)))
        ttk.Checkbutton(bar, text="Show rigctld output", variable=self.rigout_var,
                        command=self.toggle_rigout).pack(side="left", padx=4)
        ttk.Button(bar, text="Clear", command=lambda: self.logbox.delete("1.0", "end")
                   ).pack(side="right", padx=4)
        ttk.Button(bar, text="Copy all", command=self.copy_log).pack(side="right")
        self.logbox = tk.Text(lf, height=12, width=40, wrap="word")
        self.log_held = False  # mouse button down in the log: hold new lines
        self.log_pending = []
        self.setup_log_keys()
        sb = ttk.Scrollbar(lf, command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.logbox.pack(fill="both", expand=True)
        self.logbox.tag_configure("warn", foreground="#b35c00")
        self.logbox.tag_configure("err", foreground="#c00000")
        self.logbox.tag_configure("dbg", foreground="#777777")
        self.logbox.tag_configure("rig", foreground="#4a90d9")  # light blue

        self.set_dot(self.rig_dot, None)
        self.set_dot(self.amp_dot, None)

    # ---- helpers ---------------------------------------------------------
    def rig_short(self):
        return self.settings.get("rig_name") or "Radio"

    def update_title(self):
        name = self.rig_short()
        self.root.title("Stentor %s  –  %s" % (core.__version__, name))

    def set_dot(self, w, ok):
        w.configure(fg={True: "#1a9c1a", False: "#d00000", None: "#999999"}[ok])

    def send(self, name, value=None):
        if self.worker and self.worker.is_alive():
            self.worker.send(name, value)

    def control_name(self):
        return "rigctld"

    def cmd_buttons(self):
        """8 x [label, commands, amp]; amp is "", "on" or "off"."""
        return normalize_buttons(self.settings.get("buttons"))

    def show_cmd_buttons(self):
        for b, (label, text, amp) in zip(self.cmd_btns, self.cmd_buttons()):
            b.configure(text=label or " ")

    def press_cmd(self, i):
        label, text, amp = self.cmd_buttons()[i]
        if label and (text or amp):
            self.send("cmd_button", (label, text, amp))

    def lasttx_idle(self):
        return "–" if self.settings.get("tx_reports") == "yes" else "– (reports off in Settings)"

    def filter_values(self):
        try:
            top = int(self.settings.get("filter_top") or 4000)
        except (TypeError, ValueError):
            top = 4000
        return [str(w) for w in core.filter_widths(top)]

    def pick_bw(self, _e=None):
        try:
            self.send("rig_bw", int(self.bw_var.get()))
        except ValueError:
            pass

    def update_controls(self):
        """Gray out whatever can't be used right now."""
        st, run = self.last_status, self.running
        busy = bool(st.get("tuning"))
        self.start_btn.configure(text="Stop" if run else "Start")
        self.start_btn.set_enabled(not self.stopping)
        self.settings_btn.set_enabled(not run)
        can_rig = run and not busy and bool(st.get("rig_ok"))
        keyed_now = bool((st.get("controls") or {}).get("ptt"))
        # HR-50 tune: not while the amp or its ATU is bypassed (it can't tune);
        # the radio's own tune: only then (it isn't held to the power limit).
        self.tune_btn.set_enabled(can_rig and bool(st.get("amp_ok"))
                                  and st.get("amp_mode") != "OFF"
                                  and st.get("atu") != "BYPASS")
        self.rtune_btn.set_enabled(can_rig and st.get("amp_mode") == "OFF"
                                   and not keyed_now)
        amp_ok = run and not busy and bool(st.get("amp_ok"))
        for name, b in self.mode_btns.items():
            b.set_enabled(amp_ok)
            b.set_selected(run and st.get("amp_mode") == name)
        for name, b in self.atu_btns.items():
            b.set_enabled(amp_ok)
            b.set_selected(run and st.get("atu") == name)
        rig_ok = run and not busy and bool(st.get("rig_ok"))
        for box in (self.rmode_box, self.bw_box):
            box.configure(state="readonly" if rig_ok else "disabled")
        c = st.get("controls") or {}
        keyed = bool(c.get("ptt"))
        dead = st.get("dead_controls") or ()
        for key, b in self.rig_btns.items():
            b.set_enabled(rig_ok and (key == "ptt" or not keyed) and key not in dead)
            on = c.get("vfo") == ("VFOA" if key == "vfoa" else "VFOB") \
                if key in ("vfoa", "vfob") else bool(c.get(key))
            b.set_selected(run and on)
        for b, (label, text, amp) in zip(self.cmd_btns, self.cmd_buttons()):
            b.set_enabled(rig_ok and not keyed and bool(label and (text or amp)))
        b, rs = self.rigctld_btn, self.rig_state
        if self.rig_busy:
            b.configure(text="Starting…" if self.rig_busy == "starting" else "Stopping…")
        else:
            b.configure(text={"on": "Stop rigctld", "external": "rigctld (other)"}
                        .get(rs, "Start rigctld"))
        b.set_selected(rs == "on" and not self.rig_busy)
        b.set_enabled(not run and not self.stopping and not self.rig_busy
                      and rs in ("on", "off"))
        if not run:
            self.set_dot(self.rig_dot, True if rs in ("on", "external") else None)

    def set_running(self, running):
        self.running = running
        if running:
            self.last_status = {}
        self.update_controls()
        if not running:
            self.stopping = False
            self.update_controls()
        if not running:
            self.set_dot(self.amp_dot, None)
            self.tuning_lbl.configure(text="")
            self.update_controls()  # rigctld dot and button

    def setup_log_keys(self):
        """Read-only log you can still select, scroll and copy from."""
        lb = self.logbox
        mods = ["Command", "Control"] if self.root.tk.call("tk", "windowingsystem") == "aqua" \
            else ["Control"]
        for m in mods:
            for k in ("a", "A"):
                lb.bind("<%s-%s>" % (m, k), self.select_log)
            for k in ("c", "C"):
                lb.bind("<%s-%s>" % (m, k), self.copy_selection)
        for ev in ("<<Paste>>", "<<Cut>>", "<<PasteSelection>>", "<<Clear>>"):
            lb.bind(ev, lambda e: "break")
        nav = {"Up", "Down", "Left", "Right", "Prior", "Next", "Home", "End"}
        lb.bind("<Key>", lambda e: None if e.keysym in nav else "break")
        lb.bind("<ButtonPress-1>", self.hold_log, add="+")
        lb.bind("<ButtonRelease-1>", self.release_log, add="+")

    def select_log(self, event=None):
        self.logbox.tag_add("sel", "1.0", "end-1c")
        return "break"

    def copy_selection(self, event=None):
        try:
            text = self.logbox.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"  # nothing selected
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        return "break"

    def copy_log(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.logbox.get("1.0", "end-1c"))

    def hold_log(self, event=None):
        self.log_held = True

    def release_log(self, event=None):
        self.log_held = False
        pending, self.log_pending = self.log_pending, []
        for line in pending:
            self.add_log(*line)

    def log_line(self, level, text, name=None):
        if name == core.rig_log.name:
            if not self.rigout_var.get():
                return  # "Show rigctld output" is off
            tag = "rig"
        else:
            tag = ("err" if level >= logging.ERROR else "warn" if level >= logging.WARNING
                   else "dbg" if level < logging.INFO else None)
        if self.log_held:  # selecting with the mouse: add them when it's released
            self.log_pending.append((text, tag))
        else:
            self.add_log(text, tag)

    def add_log(self, text, tag):
        # Newest line on top. Stay at the top if that's where you are and nothing
        # is selected; otherwise keep the same lines in view.
        lb = self.logbox
        at_top = lb.yview()[0] < 0.01 and not lb.tag_ranges("sel")
        lb.mark_set("viewtop", "@0,0")
        lb.insert("1.0", text + "\n", tag)
        lines = int(lb.index("end-1c").split(".")[0])
        if lines > 2000:
            lb.delete("2001.0", "end")
        if at_top:
            lb.see("1.0")
        else:
            lb.yview("viewtop")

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
        if self.rig_busy:
            return
        if args.leave_rigctld and self.rig_state == "off":
            # rigctld is to outlive Stop: start it as the window's own (so the
            # rigctld button can stop it later), then start following.
            self.rigctld_start(then=lambda: self._start_worker(args))
            return
        self._start_worker(args)

    def _start_worker(self, args):
        # The window looks after any rigctld it started; the follower uses it as
        # it finds it and starts (and stops) its own only if none is running.
        args.leave_rigctld = False
        self.worker = Worker(args, self.events)
        self.worker.start()
        self.set_running(True)

    # ---- rigctld on its own ----------------------------------------------
    def rigctld_args(self):
        s = dict(self.settings)
        s["port"] = s.get("port") or "(not needed for rigctld)"
        return settings_to_args(s)

    def rigctld_start_stop(self):
        if self.running or self.rig_busy:
            return
        if self.rig_state == "on":
            self.rigctld_stop()
        elif self.rig_state == "off":
            self.rigctld_start()

    def rigctld_start(self, then=None):
        args, err = self.rigctld_args()
        if err:
            messagebox.showerror("Can't start rigctld", err)
            return
        self.rig_busy = "starting"
        self.update_controls()

        def run():
            rp = core.RigctldProcess(args)
            try:
                rp.start()
            except Exception as e:
                self.events.put(("rigerr", str(e)))
                return
            self.events.put(("rigstarted", (rp if rp.owned else None, then)))
        threading.Thread(target=run, daemon=True).start()

    def rigctld_stop(self):
        rp = self.rig_proc
        if not rp:
            return
        self.rig_busy = "stopping"
        self.update_controls()

        def run():
            rp.stop()
            self.events.put(("rigstopped", None))
        threading.Thread(target=run, daemon=True).start()

    def check_rigctld(self):
        """While not following, a background thread asks rigctld for the
        frequency every few seconds over one connection it keeps open, to show
        whether rigctld is running."""
        def run():
            conn, where = None, None
            while not self.closing:
                if self.running or self.rig_busy:
                    if conn:
                        conn._close()
                        conn = None
                else:
                    args, err = self.rigctld_args()
                    if not err:
                        here = (args.rigctld_host, args.rigctld_port)
                        if conn is None or where != here:
                            if conn:
                                conn._close()
                            conn, where = core.Rigctld(*here, timeout=1.0), here
                        try:
                            conn.freq()
                            ok = True
                        except core.RIG_ERRORS:
                            conn._close()  # reconnects on the next try
                            ok = False
                        self.events.put(("rigstate", ok))
                time.sleep(2.5)
            if conn:
                conn._close()
        threading.Thread(target=run, daemon=True).start()

    def _rig_state_from(self, answers):
        if self.rig_proc and not self.rig_proc.running():
            self.log_line(logging.ERROR, "rigctld has stopped: %s"
                          % (" | ".join(self.rig_proc.lines) or "(no output)"))
            self.rig_proc = None
        if self.rig_proc:
            return "on"
        return "external" if answers else "off"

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
            width = min(730, max(640, int(self.settings.get("window_width") or 730)))
        except (TypeError, ValueError):
            width = 730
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

    def toggle_rigout(self):
        self.settings["show_rigctld"] = bool(self.rigout_var.get())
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
            self.root.after(12000, self.root.destroy)  # give up waiting after 12 s
        else:
            self.root.destroy()

    # ---- events from the worker ------------------------------------------
    def pump(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "log":
                    self.log_line(*data)
                elif kind == "rigstate":
                    if not self.rig_busy:
                        self.rig_state = self._rig_state_from(data)
                        self.update_controls()
                elif kind == "rigstarted":
                    rp, then = data
                    self.rig_busy = None
                    self.rig_proc = rp
                    self.rig_state = "on" if rp else "external"
                    self.update_controls()
                    if then:
                        then()
                elif kind == "rigstopped":
                    self.rig_busy = None
                    self.rig_proc = None
                    self.rig_state = "off"
                    self.update_controls()
                elif kind == "rigerr":
                    self.rig_busy = None
                    self.log_line(logging.ERROR, "Could not start rigctld: %s" % data)
                    self.rig_state = "off"
                    self.update_controls()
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
        modes = st.get("rig_modes") or []
        if list(self.rmode_box.cget("values") or ()) != modes:
            self.rmode_box.configure(values=modes)
        if st.get("rig_mode") and self.rmode_var.get() != st["rig_mode"]:
            self.rmode_var.set(st["rig_mode"])
        bw = st.get("rig_bw")
        if bw and self.bw_var.get() != str(bw):
            self.bw_var.set(str(bw))
        self.last_status = st
        self.set_dot(self.rig_dot, st.get("rig_ok"))
        self.set_dot(self.amp_dot, st.get("amp_ok"))
        self.update_controls()
        if st.get("temp"):
            self.temp_lbl.configure(text="Temp: %s" % st["temp"])
        if st.get("volts"):
            self.volt_lbl.configure(text="Supply: %s V" % st["volts"])
        if st.get("rig_power") is not None:
            self.power_lbl.configure(
                text="%g W (no limit: amp bypassed)" % st["rig_power"]
                if st.get("amp_mode") == "OFF" else
                "%g W (max %g)" % (st["rig_power"], self.settings["max_power"]))
        self.tuning_lbl.configure(text="TUNING…" if st.get("tuning") else "",
                                  fg="#d00000")
        for key, lbl in (("radio_last_tune", self.rlasttune_lbl),
                         ("radio_last_tx", self.rlasttx_lbl)):
            r = st.get(key)
            if r:
                band = core.band_for(r["freq"])[1] if r.get("freq") else None
                lbl.configure(text="%s  %s%s" % (
                    core.describe_meters(r), band + " " if band else "",
                    time.strftime("%H:%M:%S", time.localtime(r["time"]))),
                    foreground=meter_color(r.get("swr")))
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
        tx = st.get("last_tx")
        if tx:
            band = core.band_for(tx["freq"])[1] if tx.get("freq") else None
            self.lasttx_lbl.configure(
                text="%s  %s%s" % (fmt_report(tx["report"], short=True),
                                   band + " " if band else "",
                                   time.strftime("%H:%M:%S", time.localtime(tx["time"]))),
                foreground=swr_color(tx["report"]))

    # ---- settings dialog ---------------------------------------------------
    def open_settings(self):
        if self.worker and self.worker.is_alive():
            return
        SettingsDialog(self)


AMP_ACTIONS = {"": "\u2013", "on": "On", "off": "Off"}  # button amp setting -> shown


class ButtonEditor:
    """Label and radio commands for each of your own buttons."""

    def __init__(self, app):
        self.app = app
        self.win = tk.Toplevel(app.root)
        self.win.title("Edit buttons")
        self.win.transient(app.root)
        frm = ttk.Frame(self.win, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Label").grid(row=0, column=1, sticky="w")
        ttk.Label(frm, text="Radio commands (no spaces), e.g. MD3; for CW"
                  ).grid(row=0, column=2, sticky="w")
        ttk.Label(frm, text="Amp").grid(row=0, column=3, sticky="w", padx=(6, 0))
        self.rows = []
        for i, (label, text, amp) in enumerate(app.cmd_buttons()):
            ttk.Label(frm, text="%d" % (i + 1)).grid(row=i + 1, column=0, padx=(0, 6))
            lv, tv = tk.StringVar(value=label), tk.StringVar(value=text)
            ttk.Entry(frm, textvariable=lv, width=12).grid(row=i + 1, column=1, pady=2,
                                                            padx=(0, 6))
            ttk.Entry(frm, textvariable=tv, width=32).grid(row=i + 1, column=2, pady=2)
            av = tk.StringVar(value=AMP_ACTIONS[amp])
            ttk.Combobox(frm, textvariable=av, values=list(AMP_ACTIONS.values()),
                         state="readonly", width=8).grid(row=i + 1, column=3, padx=(6, 0))
            self.rows.append((lv, tv, av))
        ttk.Label(frm, text="Amp: \u2013 sends the commands, then turns the radio "
                  "back down to the limit if they set it higher (unless the amp is "
                  "bypassed). On: commands, radio to the limit, then amp to COR and "
                  "ATU active. Off: amp and ATU to bypass first, then the commands; "
                  "no limit while the amp is bypassed. A button with no label, or "
                  "with neither commands nor an amp setting, is left empty.",
                  wraplength=520, foreground="#555"
                  ).grid(row=10, column=0, columnspan=4, sticky="w", pady=(8, 4))
        b = ttk.Frame(frm)
        b.grid(row=11, column=0, columnspan=4, sticky="e")
        ttk.Button(b, text="Cancel", command=self.win.destroy).pack(side="right")
        ttk.Button(b, text="Save", command=self.save).pack(side="right", padx=6)

    def save(self):
        buttons = []
        names = {v: k for k, v in AMP_ACTIONS.items()}
        for i, (lv, tv, av) in enumerate(self.rows):
            label, text = lv.get().strip(), tv.get().strip()
            if any(c.isspace() for c in text):
                messagebox.showerror("Edit buttons", "Button %d: radio commands "
                                     "can't contain spaces." % (i + 1), parent=self.win)
                return
            if text and not text.endswith(";"):
                text += ";"
            buttons.append([label, text, names.get(av.get(), "")])
        self.app.settings["buttons"] = buttons
        try:
            save_settings(self.app.settings)
        except OSError as e:
            messagebox.showerror("Edit buttons", "Could not save: %s" % e, parent=self.win)
            return
        self.app.show_cmd_buttons()
        self.app.update_controls()
        self.win.destroy()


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
        note = ("The radio and the HR-50 each have their own serial port. Not sure "
                "which is which? Unplug one USB cable, press Refresh, and see which "
                "port disappears. Close Flrig or any other program using the radio's "
                "port first: rigctld needs it.")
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
        d["port"] = self.vars["port"].get()  # keep the chosen ports
        d["radio_port"] = self.vars["radio_port"].get()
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
                elif kind == "int" or key in ("baud", "radio_baud", "rigctld_verbose"):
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
        self.app.rtune_btn.configure(text="Tune %s" % self.app.rig_short())
        self.app.apply_size()
        self.app.rigctl_lbl.configure(text=self.app.control_name())
        self.app.bw_box.configure(values=self.app.filter_values())
        self.app.lasttx_lbl.configure(text=self.app.lasttx_idle(), foreground=COLOR_OK)
        try:
            save_settings(self.app.settings)
        except OSError as e:
            messagebox.showerror("Settings", "Could not save: %s" % e, parent=self.win)
            return
        self.win.destroy()


def main():
    root = tk.Tk(className="Stentor")  # matches the Linux launcher's StartupWMClass
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stentor_icon.png")
    if os.path.exists(icon):
        try:
            root.iconphoto(True, tk.PhotoImage(file=icon))
        except tk.TclError:
            pass  # a Tk without PNG support: no window icon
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
            w.join(timeout=12)
        # Then the rigctld the window started: stopped, unless it's to be left
        # running.
        rp = app.rig_proc
        if rp and rp.owned:
            if str(app.settings.get("leave_rigctld")).lower() == "yes":
                rp.owned = False
                core.log.info("Leaving rigctld running.")
            else:
                rp.stop()


if __name__ == "__main__":
    main()

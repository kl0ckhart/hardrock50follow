#!/usr/bin/env python3
"""
hr50_follow.py - Make a HobbyPCB Hardrock-50 follow the rig that Flrig (or
Hamlib's rigctld, with --rig-control rigctld) controls - an Elecraft KX2 here, or
any radio they support - switch bands automatically, and run an ATU tune cycle.

Runs on macOS and Linux. Needs Python 3.8+ and pyserial.

What it does
  * Polls Flrig's XML-RPC server (default 127.0.0.1:12345, this computer only)
    for the rig's frequency.
  * When the frequency has stayed still for --settle seconds, it sends
    "FA<11 digits>;" to the HR-50 (so the amp and ATU know the exact frequency)
    and, if the band changed, "HRBN<n>;" to select the band.
  * On a band change (unless --tune never, a --no-tune band such as 30m, or the
    radio is in a data mode), it tunes:
      1. saves the rig's mode and power,
      2. sets the tune mode (default AM, a steady carrier) and tune power (1 W),
      3. sends "HRTU1;" so the ATU tunes on the next transmission,
      4. keys the rig for --tune-seconds,
      5. unkeys, restores mode and power, and reads the result ("HRTS;").
  * Shows the amp's keying mode, ATU, temperature and voltage, read at startup,
    after tunes and after changes - never during operation.

  The first frequency it sees at startup only sets the band; it never tunes
  then unless you add --tune-now.

Hardrock-50 band numbers used by HRBN:
  0=6m 1=10m 2=12m 3=15m 4=17m 5=20m 6=30m 7=40m 8=60m 9=80m 10=160m

Safety notes
  * --port is required. The radio's own USB cable is also a serial port, so the
    program never guesses; use --list-ports to tell them apart.
  * DTR and RTS are held low when the port opens, so opening the port can't
    key a radio that uses those lines for PTT.
  * Rig power cap (--max-power, default 1 W): the program never sets the rig
    above it, and if it sees the rig set above it, it turns the rig down.
  * Every Flrig call has a timeout, and unkeying is retried, so a frozen Flrig
    can't leave the rig transmitting because of this program.
"""

__version__ = "0.3.8"

import argparse
import http.client
import logging
import re
import socket
import sys
import time
import xmlrpc.client

try:
    import serial  # pyserial
    import serial.tools.list_ports
except ImportError:
    sys.exit("pyserial is not installed in this Python. If you use a venv, run the "
             "program with the venv's python (e.g. ~/hr50/venv/bin/python).")

log = logging.getLogger("hr50")

# (HRBN number, name, low Hz, high Hz) - US amateur band edges.
# A VFO outside every band is ignored and the amp is left where it was.
BANDS = [
    (10, "160m", 1_800_000, 2_000_000),
    (9, "80m", 3_500_000, 4_000_000),
    (8, "60m", 5_330_500, 5_406_500),
    (7, "40m", 7_000_000, 7_300_000),
    (6, "30m", 10_100_000, 10_150_000),
    (5, "20m", 14_000_000, 14_350_000),
    (4, "17m", 18_068_000, 18_168_000),
    (3, "15m", 21_000_000, 21_450_000),
    (2, "12m", 24_890_000, 24_990_000),
    (1, "10m", 28_000_000, 29_700_000),
    (0, "6m", 50_000_000, 54_000_000),
]


# 60m segment with a 9.15 W ERP limit (US, since Feb 13 2026). The program
# won't tune here unless the amp is bypassed (OFF) or in QRP mode.
LOW_POWER_SEGMENTS = [(5_351_500, 5_366_500, "60m 5351.5-5366.5 kHz segment (9.15 W ERP limit)")]
AMP_NOT_AMPLIFYING = ("OFF", "QRP")


def low_power_segment(freq_hz):
    for lo, hi, name in LOW_POWER_SEGMENTS:
        if freq_hz and lo <= freq_hz <= hi:
            return name
    return None


def band_for(freq_hz):
    for num, name, lo, hi in BANDS:
        if lo <= freq_hz <= hi:
            return num, name
    return None, None


# --------------------------------------------------------------------------
# Hardrock-50
# --------------------------------------------------------------------------
GARBLED = "\x00garbled:"  # prefix on messages that contained unreadable bytes


class HR50:
    def __init__(self, port, baud, startup_wait):
        self.port, self.baud = port, baud
        self.startup_wait = startup_wait
        self.ser = None
        self._rx = b""
        self.pending = []  # messages that arrived while waiting for something else
        self.last_tune = None  # (time, freq, result, HRMX report) of the last tune
        self.in_tune = False
        self.open()

    def open(self):
        s = serial.Serial()
        s.port, s.baudrate, s.timeout = self.port, self.baud, 0.3
        s.dtr = False  # set before open() so the lines never go high
        s.rts = False
        s.open()
        self.ser = s
        time.sleep(self.startup_wait)  # in case opening the port resets the amp
        self.ser.reset_input_buffer()
        self._rx, self.pending = b"", []
        self.send(";")  # clear anything half-received in the amp
        time.sleep(0.1)
        self.ser.reset_input_buffer()

    def reopen(self):
        self.close()
        self.open()

    def close(self):
        try:
            if self.ser:
                self.ser.close()
        except Exception:
            pass

    def send(self, cmd, quiet=False):
        if not cmd.endswith(";"):
            cmd += ";"
        if not quiet:
            log.debug("HR50 <- %s", cmd)
        self.ser.write(cmd.encode("ascii"))
        self.ser.flush()

    def _take(self):
        """Read whatever has arrived; return the complete ';'-ended messages."""
        n = self.ser.in_waiting
        if n:
            self._rx += self.ser.read(n)
        if b";" not in self._rx:
            return []
        *done, self._rx = self._rx.split(b";")
        msgs = []
        for raw in done:
            m = raw.decode("ascii", "replace").strip()
            if not m:
                continue
            if any(not (32 <= ord(c) < 127) for c in m):
                # Noise (e.g. picked up while transmitting): mark it so callers
                # can tell, and keep only the readable characters.
                log.debug("HR50 -> garbled: %r", raw)
                m = GARBLED + "".join(c for c in m if 32 <= ord(c) < 127)
            msgs.append(m)
        quiet = getattr(self, "_quiet", None)
        for m in msgs:
            if not (quiet and m.startswith(quiet)):
                log.debug("HR50 -> %s;", m)
        return msgs

    def clear(self):
        """Send a lone ';' so the amp drops any half-received junk (e.g. noise
        picked up while transmitting), and forget anything half-read here."""
        self.send(";")
        time.sleep(0.15)
        self.pending += self._take()
        self._rx = b""

    def query(self, cmd, wait=1.0, prefix=None, retry_garbled=True, quiet=False):
        """Send a GET command; return the reply (without ';') or None.
        Other messages that arrive meanwhile are kept for read_messages().
        quiet=True keeps this question and its answer out of the detailed log
        (used for the twice-a-second transmit check)."""
        prefix = prefix or cmd.rstrip(";")
        self.pending += self._take()
        self._quiet = prefix if quiet else None
        try:
            return self._query(cmd, wait, prefix, retry_garbled, quiet)
        finally:
            self._quiet = None

    def _query(self, cmd, wait, prefix, retry_garbled, quiet):
        self.send(cmd, quiet=quiet)
        deadline = time.time() + wait
        garbled = False
        while time.time() < deadline:
            for m in self._take():
                if m.startswith(prefix):
                    return m
                if m.startswith(GARBLED):
                    garbled = True  # may have been our reply; drop it
                    continue
                self.pending.append(m)
            time.sleep(0.02)
        if garbled and retry_garbled and not quiet:
            log.debug("HR50: garbled reply to %s; clearing and asking again", cmd)
            self.clear()
            return self._query(cmd, wait, prefix, False, quiet)
        if not quiet:
            log.debug("HR50 -> (no reply to %s)", cmd)
        return None

    def set_freq(self, hz):
        self.send("FA%011d;" % int(hz))

    def set_band(self, n):
        self.send("HRBN%d;" % n)

    def get_band(self, tries=3):
        for _ in range(tries):
            r = self.query("HRBN;")
            if r:
                try:
                    return int(r[4:])
                except ValueError:
                    return None
        return None

    def arm_tune(self):
        self.send("HRTU1;")

    def tune_armed(self):
        """True/False from 'HRTU;', or None if the amp doesn't answer."""
        r = self.query("HRTU;", wait=0.5)
        if r is None or len(r) < 5:
            return None
        return r[4] == "1"

    def amp_mode(self):
        """Keying mode from 'HRRX;' (reply like 'RX,QRP,12M,27C,13.2V'):
        'OFF', 'PTT', 'COR' or 'QRP', or None if it can't be read."""
        r = self.query("HRRX;", wait=0.7, prefix="RX")
        if r:
            parts = [x.strip().upper() for x in r.split(",")]
            if len(parts) > 1 and parts[1] in ("OFF", "PTT", "COR", "QRP"):
                return parts[1]
        r = self.query("HRMD;", wait=0.7)  # fallback: numeric mode
        names = {str(v): k.upper() for k, v in self.MODES.items()}
        return names.get(r[4:].strip()) if r else None

    # Values confirmed on the HR-50 with --ask (Dec 2026 firmware in use).
    MODES = {"off": 0, "ptt": 1, "cor": 2, "qrp": 3}
    ATU = {"bypass": 1, "active": 2}

    def set_and_check(self, cmd, value, name, label):
        """Send e.g. HRMD2; then read HRMD; back. Returns True if it took."""
        self.send("%s%d;" % (cmd, value))
        time.sleep(0.3)
        r = self.query(cmd + ";", wait=1.0)
        ok = r is not None and r[4:].strip() == str(value)
        if ok:
            log.info("Amp %s set to %s.", label, name.upper())
        else:
            log.error("Amp %s did NOT change to %s (amp replied: %s).",
                      label, name.upper(), r or "nothing")
        return ok

    def set_mode(self, name):
        return self.set_and_check("HRMD", self.MODES[name], name, "keying mode")

    def set_atu(self, name):
        return self.set_and_check("HRAT", self.ATU[name], name, "ATU")

    def tune_status(self):
        return self.query("HRTS;", wait=0.5)

    def get_auto_report(self):
        """HRRP setting (True/False), or None if the amp doesn't answer."""
        r = self.query("HRRP;", wait=0.5)
        if r is None or len(r) < 5 or r[4] not in "01":
            return None
        return r[4] == "1"

    def set_auto_report(self, on):
        self.send("HRRP%d;" % (1 if on else 0))

    def read_messages(self):
        """Return all messages received but not yet handled, without waiting."""
        msgs, self.pending = self.pending + self._take(), []
        return [m for m in msgs if not m.startswith(GARBLED)]


def parse_hrmx(msg):
    """Split an HRMX report into fields. The HR-50 sends e.g.
    'HRMX-P29-A29-S10-T  86-KCOR-B40M-V13.7V-' (some firmware uses spaces)."""
    fields = {}
    body = msg[4:]
    parts = body.split("-") if "-" in body else body.split()
    for part in parts:
        part = part.strip()
        if len(part) >= 2:
            fields.setdefault(part[0], part[1:].strip())
    return fields


def hrmx_swr(msg):
    """(peak watts, SWR) from an HRMX report, or (None, None)."""
    f = parse_hrmx(msg)
    try:
        return int(f["P"]), int(f["S"]) / 10.0
    except (KeyError, ValueError):
        return None, None


def describe_hrmx(msg):
    """Turn an HRMX report into words, e.g.
    'output 29 W peak, 29 W average, SWR 1.0:1, 86°, 13.7 V'."""
    f = parse_hrmx(msg)
    try:
        out = ["output %d W peak" % int(f["P"]), "%d W average" % int(f["A"])]
        swr10 = int(f["S"])
        out.append("SWR %.1f:1" % (swr10 / 10.0) if swr10 else "SWR not reported")
    except (KeyError, ValueError):
        return msg  # unexpected format: show it as-is
    if f.get("T", "").strip().isdigit():
        out.append("amp temperature %s" % f["T"].strip())
    if "V" in f:
        out.append("supply %s" % f["V"].rstrip("V") + " V")
    return ", ".join(out)


# --------------------------------------------------------------------------
# Flrig
# --------------------------------------------------------------------------
class _TimeoutTransport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__()
        self._timeout = timeout

    def make_connection(self, host):
        conn = super().make_connection(host)
        conn.timeout = self._timeout
        return conn


class Flrig:
    name = "Flrig"

    def __init__(self, host, port, timeout=6.0):
        self.url = "http://%s:%d/RPC2" % (host, port)
        self.rpc = xmlrpc.client.ServerProxy(
            self.url, transport=_TimeoutTransport(timeout), allow_none=True)

    def freq(self):
        return int(float(self.rpc.rig.get_vfo()))

    def ptt(self):
        return int(self.rpc.rig.get_ptt())

    def set_ptt(self, on):
        self.rpc.rig.set_ptt(1 if on else 0)

    def mode(self):
        return self.rpc.rig.get_mode()

    def set_mode(self, m):
        self.rpc.rig.set_mode(m)

    def modes(self):
        return list(self.rpc.rig.get_modes())

    def power(self):
        return float(self.rpc.rig.get_power())

    def set_power(self, w):
        """Try the exact value first; if Flrig only takes whole watts, round."""
        try:
            self.rpc.rig.set_power(float(w))
        except xmlrpc.client.Fault:
            self.rpc.rig.set_power(int(round(w)))

    def press_button(self, n, timeout=10.0):
        """Run one of Flrig's own command buttons (1-24, shifted 25-48), exactly
        as clicking it would. Gets a longer timeout because the button's
        commands go to the radio before Flrig answers."""
        slow = xmlrpc.client.ServerProxy(self.url, transport=_TimeoutTransport(timeout),
                                         allow_none=True)
        return slow.rig.cmd(int(n))

    def unkey(self, tries=5):
        """Unkey, retrying; returns True once Flrig accepted the command."""
        for i in range(tries):
            try:
                self.set_ptt(False)
                return True
            except Exception as e:
                log.error("Unkey attempt %d failed: %s", i + 1, e)
                time.sleep(0.5)
        log.critical("COULD NOT UNKEY THE RIG THROUGH FLRIG - CHECK THE RADIO NOW.")
        return False


class RigError(OSError):
    """The radio-control program answered with an error."""


# --------------------------------------------------------------------------
# Hamlib rigctld (alternative to Flrig)
# --------------------------------------------------------------------------
class Rigctld:
    """Talks to Hamlib's rigctld over TCP with its Extended Response protocol
    (commands prefixed with '+'; every reply ends with 'RPRT n').
    Same methods as Flrig. Power is converted between Hamlib's 0..1 RFPOWER
    level and watts with \\power2mW / \\mW2power, which rely on the radio's
    Hamlib driver knowing its power range - check the reading against the
    radio's own display."""

    name = "rigctld"

    def __init__(self, host, port, timeout=3.0):
        self.host, self.port, self.timeout = host, port, timeout
        self.url = "rigctld at %s:%d" % (host, port)
        self.sock = None
        self.buf = b""
        self._modes = None

    def _connect(self):
        self.sock = socket.create_connection((self.host, self.port), self.timeout)
        self.sock.settimeout(self.timeout)
        self.buf = b""

    def _close(self):
        try:
            if self.sock:
                self.sock.close()
        except OSError:
            pass
        self.sock = None

    def cmd(self, line):
        """Send one command; return the reply lines between header and RPRT."""
        if self.sock is None:
            self._connect()
        try:
            log.debug("rigctld <- +%s", line)
            self.sock.sendall(("+" + line + "\n").encode("ascii"))
            lines = []
            deadline = time.time() + self.timeout
            while True:
                while b"\n" not in self.buf:
                    if time.time() > deadline:
                        raise socket.timeout("no reply to %r" % line)
                    chunk = self.sock.recv(4096)
                    if not chunk:
                        raise ConnectionError("rigctld closed the connection")
                    self.buf += chunk
                raw, self.buf = self.buf.split(b"\n", 1)
                text = raw.decode("ascii", "replace").strip()
                if text.startswith("RPRT"):
                    code = int(text.split()[1]) if len(text.split()) > 1 else 0
                    if code != 0:
                        raise RigError("rigctld error %d for %r" % (code, line))
                    log.debug("rigctld -> %s", " | ".join(lines[1:]))
                    return lines[1:]  # drop the echoed command header
                lines.append(text)
        except (OSError, ValueError):
            self._close()  # reconnect on the next command
            raise

    @staticmethod
    def _value(lines, key=None):
        """Value for 'key' (case-insensitive prefix), else the last line's value."""
        if key:
            for ln in lines:
                if ln.lower().startswith(key.lower()):
                    return ln.split(":", 1)[1].strip()
        if not lines:
            raise RigError("empty reply from rigctld")
        return lines[-1].rsplit(":", 1)[-1].strip()

    def freq(self):
        return int(float(self._value(self.cmd("f"), "Frequency")))

    def ptt(self):
        return int(self._value(self.cmd("t"), "PTT"))

    def set_ptt(self, on):
        self.cmd("T %d" % (1 if on else 0))

    def mode(self):
        return self._value(self.cmd("m"), "Mode")

    def set_mode(self, m):
        self.cmd("M %s 0" % m)  # passband 0 = the radio's default for that mode

    def modes(self):
        if self._modes is None:
            for ln in self.cmd("\\dump_caps"):
                if ln.lower().startswith("mode list:"):
                    self._modes = ln.split(":", 1)[1].split()
                    break
            else:
                self._modes = []
        return list(self._modes)

    def power(self):
        level = float(self._value(self.cmd("l RFPOWER")))
        mw = float(self._value(self.cmd("\\power2mW %f %d %s"
                                        % (level, self.freq(), self.mode())), "Power mW"))
        return round(mw / 1000.0, 1)

    def set_power(self, w):
        frac = float(self._value(self.cmd("\\mW2power %d %d %s"
                                          % (int(round(w * 1000)), self.freq(),
                                             self.mode())), "Power [0.0..1.0]"))
        frac = max(0.0, min(1.0, frac))
        self.cmd("L RFPOWER %.3f" % frac)

    def press_button(self, n):
        raise RigError("Flrig command buttons can't be used with rigctld")

    def unkey(self, tries=5):
        for i in range(tries):
            try:
                self.set_ptt(False)
                return True
            except Exception as e:
                log.error("Unkey attempt %d failed: %s", i + 1, e)
                time.sleep(0.5)
        log.critical("COULD NOT UNKEY THE RIG THROUGH RIGCTLD - CHECK THE RADIO NOW.")
        return False


def make_rig(args):
    if getattr(args, "rig_control", "flrig") == "rigctld":
        return Rigctld(args.rigctld_host, args.rigctld_port)
    return Flrig(args.flrig_host, args.flrig_port)


FLRIG_ERRORS = (OSError, http.client.HTTPException, xmlrpc.client.Error)


# --------------------------------------------------------------------------
# Tune cycle
# --------------------------------------------------------------------------
def enforce_max_power(rig, args):
    """If the rig is set above --max-power, turn it down. Never raises."""
    try:
        p = rig.power()
        if p > args.max_power + 0.05:
            log.warning("%s power is %g W, above the %g W limit; setting it to %g W.",
                        args.rig_name, p, args.max_power, args.max_power)
            rig.set_power(args.max_power)
    except FLRIG_ERRORS as e:
        log.warning("Could not check %s power: %s", args.rig_name, e)


def tune(hr, rig, args, freq=None):
    try:
        return _tune(hr, rig, args, freq)
    except Exception:
        # E.g. Flrig timed out. The radio is already unkeyed (see _tune); make
        # sure the amp isn't left armed to tune on the next transmission.
        time.sleep(0.3)
        reports_off(hr)
        hr.in_tune = False
        try:
            hr.clear()
            if check_disarmed(hr, args):
                hr.last_tune = (time.time(), freq, "NOT tuned - still armed", None)
        except Exception as e:
            log.error("Could not ask the amp whether it's still armed: %s", e)
        raise


def _tune(hr, rig, args, freq=None):
    if rig.ptt():
        log.warning("%s is already transmitting; skipping tune.", args.rig_name)
        return
    seg = low_power_segment(freq)
    if seg:
        mode = hr.amp_mode()
        if mode not in AMP_NOT_AMPLIFYING:
            log.warning("Not tuning: %s is in the %s and the amp is %s. "
                        "Put the amp in OFF (bypass) or QRP to tune here.",
                        "%.4f MHz" % (freq / 1e6), seg,
                        "in %s mode" % mode if mode else
                        "in an unknown mode (it didn't answer HRRX;)")
            return False  # blocked
        log.info("In the %s; amp is in %s mode, so tuning is allowed.", seg, mode)

    modes = rig.modes()
    if args.tune_mode not in modes:
        log.error("The radio control program doesn't offer mode %r for this rig. "
                  "Available: %s",
                  args.tune_mode, ", ".join(modes))
        return

    old_mode, old_power = rig.mode(), min(rig.power(), args.max_power)
    log.info("Tuning: %s at %g W for at most %g s (was %s, %g W)",
             args.tune_mode, args.tune_power, args.tune_seconds, old_mode, old_power)
    # The amp's automatic reports are on only during the tune (for the SWR and
    # power result). Left on all the time, the HR-50 missed the start of
    # transmissions in COR mode, so they always go off again afterward.
    hr.in_tune = True
    last_mx = None
    finished = False
    ask, amp_answered_keyed = True, 0  # (set again below; here in case of errors)
    try:
        rig.set_mode(args.tune_mode)
        time.sleep(0.3)
        rig.set_power(args.tune_power)
        hr.set_auto_report(True)  # just for this tune; turned off again below
        # Give Flrig time to actually send both to the radio before keying.
        # Keyed while still in DATA, the radio puts out no RF and the amp
        # never sees a carrier.
        time.sleep(1.5)
        hr.read_messages()  # discard anything old
        hr.arm_tune()
        time.sleep(0.2)
        for attempt in (1, 2):
            rig.set_ptt(True)
            t0 = time.time()
            time.sleep(1.0)  # let the ATU start
            ask = True  # stop asking once the amp ignores the question
            amp_answered_keyed = 0
            no_rf = False
            while time.time() - t0 < args.tune_seconds:
                if ask:
                    armed = hr.tune_armed()
                    if armed is not None:
                        amp_answered_keyed += 1  # a transmitting HR-50 doesn't answer
                    if armed is False:  # amp says the tune is done
                        break
                    if armed is None:
                        ask = False
                        log.debug("Amp doesn't answer HRTU; while keyed; staying "
                                  "keyed for the full --tune-seconds.")
                    elif amp_answered_keyed >= 2:
                        no_rf = True  # still armed and answering: no carrier
                        break
                for msg in hr.read_messages():
                    if msg.startswith("HRMX"):
                        last_mx = msg
                time.sleep(0.3)
            if not no_rf or attempt == 2:
                break
            # The radio is keyed but the amp sees no RF (the radio is most
            # likely still in DATA). Unkey, set the mode again, and retry once.
            log.warning("The amp saw no RF from the %s; setting %s again and "
                        "retrying.", args.rig_name, args.tune_mode)
            rig.unkey()
            time.sleep(0.5)
            rig.set_mode(args.tune_mode)
            time.sleep(2.0)
        finished = True
    finally:
        rig.unkey()  # always, even if something above failed
        if not finished:
            reports_off(hr)  # interrupted: turn them off now
            hr.in_tune = False
        time.sleep(0.15)
        for name, step in (("power", lambda: rig.set_power(old_power)),
                           ("mode", lambda: rig.set_mode(old_mode))):
            try:
                step()
            except Exception as e:
                log.error("Could not restore %s: %s", name, e)
            time.sleep(0.15)
        # Keep watching for a while (see Follower._watch_mode): a late
        # "switch to tune mode" can arrive well after the restore.
        if old_mode != args.tune_mode:
            rig.mode_watch = (old_mode, args.tune_mode, time.time() + 20)
        # If the radio-control program was slow, a late "switch to tune mode"
        # can arrive after the restore. Check, and restore again if needed.
        for wait in (0.5, 2.0):
            time.sleep(wait)
            try:
                if rig.mode() == old_mode:
                    break
                log.warning("The %s is still in %s; setting it back to %s.",
                            args.rig_name, rig.mode(), old_mode)
                rig.set_mode(old_mode)
            except Exception as e:
                log.error("Could not check the mode after tuning: %s", e)
        else:
            try:
                if rig.mode() != old_mode:
                    log.error("*** The %s did not go back to %s after tuning - "
                              "check the radio. ***", args.rig_name, old_mode)
            except Exception:
                pass

    time.sleep(0.3)
    hr.clear()  # drop any junk picked up while transmitting
    still_armed = check_disarmed(hr, args)
    status = hr.tune_status()
    time.sleep(0.2)
    hr.last_tune = None
    for msg in hr.read_messages():  # the final report arrives after unkeying
        if msg.startswith("HRMX"):
            last_mx = msg
    reports_off(hr)
    hr.in_tune = False

    result = status[4:].strip() if status else "no result reported"
    # It kept answering while we had the radio keyed: it never transmitted.
    never_keyed = (last_mx is None and amp_answered_keyed >= 2 and ask) or still_armed
    if never_keyed:
        # HRTS; reports the *last* tune's result, which may be an old one.
        result = "NOT tuned - the amp never went into transmit"
    swr = hrmx_swr(last_mx)[1] if last_mx else None
    limit = 2.0
    if swr and swr > limit:
        # The amp may still say "Tuned OK" here; it isn't.
        result = "NOT matched"
    hr.last_tune = (time.time(), freq, result, last_mx)
    if last_mx:
        if result == "NOT matched":
            log.warning("*** Tune finished: NOT matched - SWR %.1f:1 is above "
                        "%.1f:1; %s ***", swr, limit, describe_hrmx(last_mx))
        else:
            log.info("Tune finished: %s; %s", result, describe_hrmx(last_mx))
        return last_mx
    elif never_keyed:
        log.warning("*** Tune finished: NOT tuned - the amp never went into "
                    "transmit. The %s may not have put out RF (check that it "
                    "switched to %s, and its power). ***", args.rig_name,
                    args.tune_mode)
    else:
        log.info("Tune finished: %s; the amp sent no power/SWR report", result)


def reports_off(hr):
    try:
        hr.set_auto_report(False)
    except Exception as e:
        log.error("Could not turn the amp's reports off: %s", e)


def check_disarmed(hr, args):
    """Ask the amp (now in receive, so it answers) whether a tune is still
    armed. An armed HR-50 tunes on the NEXT transmission, whatever sends it -
    e.g. VARA on the antenna. Returns True if it is still armed."""
    armed = hr.tune_armed()
    if armed:
        log.warning("*** The HR-50 is STILL ARMED to tune: it will tune on your "
                    "next transmission. Press Tune now again, or cancel the "
                    "tune on the amp's front panel. ***")
    return bool(armed)


# --------------------------------------------------------------------------
# Commands --ask may send. Each only reads a setting; none changes anything.
# (Some bare commands DO act - e.g. HRFW; resets the amp for a firmware update -
# so only these are allowed.)
READ_ONLY = {
    "HRMD": "keying mode",
    "HRAT": "ATU bypass/active",
    "HRRX": "status: mode, band, temperature, voltage",
    "HRBN": "band",
    "HRRP": "automatic transmit reports",
    "HRTS": "result of the last tune",
    "HRTP": "temperature",
    "HRVT": "supply voltage",
    "HRBR": "ACC port baud rate",
    "HRKX": "ACC port KX3 inverted data",
    # Documented for the Hardrock-500; may not exist on the HR-50 (no reply then).
    "HRST": "complete status (HR-500 command)",
    "HRAP": "is an ATU present? (HR-500 command)",
    "HRTT": "is the ATU tuning? (HR-500 command)",
}


def ask(hr, names):
    for name in names:
        r = hr.query(name + ";", wait=1.0, prefix="RX" if name == "HRRX" else name)
        print("%-5s (%s): %s" % (name, READ_ONLY[name],
                                  (r + ";") if r else "no reply"))


def list_ports():
    ports = list(serial.tools.list_ports.comports())
    if not ports:
        print("No serial ports found. Is the HR-50 on and plugged in?")
        return
    print("Serial ports (the HR-50 must be ON to appear):\n")
    for p in ports:
        print("  %s" % p.device)
        print("      %s" % (p.description or "-"))
        if p.manufacturer or p.serial_number:
            print("      maker: %s   serial no.: %s" % (p.manufacturer or "-",
                                                         p.serial_number or "-"))
    print("\nTip: unplug the amp's USB cable and run --list-ports again; the port "
          "that disappears is the HR-50.")




# --------------------------------------------------------------------------
# Options
# --------------------------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(description="version %s\n" % __version__ + __doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list-ports", action="store_true",
                    help="list serial ports and exit")
    ap.add_argument("--ask", metavar="CMD[,CMD...]",
                    help="read settings from the amp, print the replies and exit; "
                         "changes nothing. Allowed: " + ", ".join(sorted(READ_ONLY)))
    ap.add_argument("--amp-mode", choices=["off", "ptt", "cor", "qrp"],
                    help="set the amp's keying mode at Start, after the Flrig "
                         "start button (off = bypass, ptt, cor, qrp)")
    ap.add_argument("--atu", choices=["bypass", "active"],
                    help="set the amp's ATU to bypass or active at Start")
    ap.add_argument("--stop-amp-mode", choices=["off", "ptt", "cor", "qrp"],
                    help="set the amp's keying mode at Stop, before the Flrig "
                         "stop button (e.g. off, so the barefoot radio's power "
                         "goes straight through)")
    ap.add_argument("--stop-atu", choices=["bypass", "active"],
                    help="set the amp's ATU to bypass or active at Stop")
    ap.add_argument("--set-only", action="store_true",
                    help="with --amp-mode and/or --atu: set them and exit instead "
                         "of running")
    ap.add_argument("--port", help="HR-50 serial port, e.g. /dev/cu.usbserial-XXXX "
                    "(macOS) or /dev/serial/by-id/... (Linux). Required.")
    ap.add_argument("--baud", type=int, default=9600,
                    help="HR-50 USB baud rate (default 9600)")
    ap.add_argument("--startup-wait", type=float, default=2.0,
                    help="seconds to wait after opening the port (default 2)")
    ap.add_argument("--rig-control", choices=["flrig", "rigctld"], default="flrig",
                    help="how to reach the radio: Flrig (default) or Hamlib's rigctld")
    ap.add_argument("--flrig-host", default="127.0.0.1")
    ap.add_argument("--flrig-port", type=int, default=12345)
    ap.add_argument("--rigctld-host", default="localhost")
    ap.add_argument("--rigctld-port", type=int, default=4532)
    ap.add_argument("--poll", type=float, default=0.5,
                    help="seconds between Flrig polls (default 0.5)")
    ap.add_argument("--settle", type=float, default=1.5,
                    help="frequency must be still this long before acting (default 1.5)")
    ap.add_argument("--tune", choices=["band", "never"], default="band",
                    help="tune automatically on a band change (default) or never")
    ap.add_argument("--tune-mode", default="AM",
                    help="mode used to make a carrier for tuning (default AM)")
    ap.add_argument("--max-power", type=float, default=1.0,
                    help="highest rig power allowed with the amp, in watts (default 1). "
                         "The program never sets more and turns the rig down if it "
                         "finds more.")
    ap.add_argument("--tune-power", type=float, default=1.0,
                    help="rig power in watts while tuning (default 1; never more "
                         "than --max-power)")
    ap.add_argument("--tune-seconds", type=float, default=3.0,
                    help="time to stay keyed while tuning (default 3; the HR-50's "
                         "ATU typically tunes in under 1 s)")
    ap.add_argument("--no-tune", default="30m",
                    help="bands to never auto-tune on, comma-separated, e.g. "
                         "30m,60m (default 30m; 'none' tunes on every band). "
                         "The amp still switches band.")
    ap.add_argument("--power-check", type=float, default=2.0,
                    help="seconds between rig power checks (default 2)")
    ap.add_argument("--status-every", type=float, default=0.0,
                    help="also read the amp's mode, ATU, temperature and voltage this "
                         "often, in seconds, e.g. 60 (default 0 = only at Start, after "
                         "tunes and after changes). Each read first asks the radio "
                         "control program whether the radio is transmitting, and "
                         "skips the read if it is")
    ap.add_argument("--flrig-button-start", type=int, default=0,
                    help="Flrig command button to run at startup, before the power "
                         "check (1-24, shifted 25-48; 0 = none). E.g. your 'HR-50 on' "
                         "button: KX2 internal ATU off, 1 W")
    ap.add_argument("--flrig-button-stop", type=int, default=0,
                    help="Flrig command button to run when the program stops, after "
                         "the radio is unkeyed (0 = none). E.g. your 'barefoot' button. "
                         "If it raises the power, use it only with the amp out of line")
    ap.add_argument("--tune-in-data", action="store_true",
                    help="allow automatic tunes while the radio is in a data mode "
                         "(DATA/PKT/DIG). Off by default, so the program never keys "
                         "up in the middle of a Winlink or other data session.")
    ap.add_argument("--rig-name", default="KX2",
                    help="your radio's name, used in messages (default KX2)")
    ap.add_argument("--tune-now", action="store_true",
                    help="also tune at startup")
    ap.add_argument("-v", "--verbose", action="store_true",
                    help="show every command sent and reply received")
    return ap


def check_args(args):
    """Normalize and check option values. Returns an error message or None."""
    names = {b[1] for b in BANDS}
    nt = args.no_tune
    if isinstance(nt, str):
        nt = {x.strip().lower() for x in nt.split(",")
              if x.strip() and x.strip().lower() != "none"}
    nt = {x if x.endswith("m") else x + "m" for x in nt}
    bad = nt - names
    if bad:
        return "--no-tune: unknown band(s) %s. Use e.g. 30m,60m" % ", ".join(sorted(bad))
    args.no_tune = nt
    for opt in ("flrig_button_start", "flrig_button_stop"):
        n = getattr(args, opt, 0) or 0
        if not 0 <= int(n) <= 48:
            return "--%s must be 0 (none) or 1-48" % opt.replace("_", "-")
    if args.max_power <= 0:
        return "--max-power must be more than 0"
    if args.tune_power > args.max_power:
        return ("--tune-power (%g W) can't be more than --max-power (%g W)"
                % (args.tune_power, args.max_power))
    return None


# --------------------------------------------------------------------------
# The follow loop, shared by the command line and the GUI
# --------------------------------------------------------------------------
class Follower:
    """Owns the amp and radio-control (Flrig or rigctld) connections. Call start(), then step() repeatedly
    (it returns how long to wait before the next step), then stop().
    All calls must come from one thread."""

    def __init__(self, args, on_status=None):
        self.args = args
        self.on_status = on_status
        self.hr = None
        self.rig = None
        self.status = {
            "freq": None, "band": None, "rig_ok": None, "amp_ok": None,
            "rig_power": None, "amp_mode": None, "atu": None,
            "temp": None, "volts": None, "last_tune": None, "tuning": False,
        }

    # ---- status ----------------------------------------------------------
    def _set(self, **kw):
        changed = False
        for k, v in kw.items():
            if self.status.get(k) != v:
                self.status[k] = v
                changed = True
        if changed and self.on_status:
            self.on_status(dict(self.status))

    def _note_tune(self):
        lt = self.hr.last_tune
        if lt:
            t, freq, result, mx = lt
            self._set(last_tune={"time": t, "freq": freq, "result": result,
                                 "report": parse_hrmx(mx) if mx else None})
        try:
            self.read_amp_status()  # right after a tune the amp is receiving
        except (FLRIG_ERRORS + (serial.SerialException,)):
            pass

    def read_amp_status(self):
        """Read keying mode, band, temperature, voltage and ATU state."""
        r = self.hr.query("HRRX;", wait=0.7, prefix="RX")
        if r:
            parts = [x.strip() for x in r.split(",")]
            if len(parts) >= 5:
                self._set(amp_mode=parts[1].upper(), temp=parts[3],
                          volts=parts[4].rstrip("Vv"), amp_ok=True)
        a = self.hr.query("HRAT;", wait=0.7)
        if a:
            atu = {v: k for k, v in HR50.ATU.items()}.get(int(a[4:]) if a[4:].isdigit() else -1)
            self._set(atu=atu.upper() if atu else a[4:])

    # ---- life cycle --------------------------------------------------------
    def start(self):
        a = self.args
        log.info("hr50_follow version %s", __version__)
        log.info("Opening HR-50 on %s at %d baud", a.port, a.baud)
        self.hr = HR50(a.port, a.baud, a.startup_wait)  # may raise SerialException
        self.rig = make_rig(a)
        log.info("Radio control: %s", self.rig.url)

        self.cur_band = self.hr.get_band()
        if self.cur_band is None:
            self._set(amp_ok=False)
            log.warning("The HR-50 didn't answer 'HRBN;'. Check the port and baud "
                        "rate. (Band switching may still work; replies are only "
                        "needed for tuning.)")
        else:
            self._set(amp_ok=True)
            log.info("HR-50 is on band number %d", self.cur_band)
        log.info("%s power limit: %g W", a.rig_name, a.max_power)
        log.info("Never auto-tuning on: %s",
                 ", ".join(sorted(a.no_tune)) if a.no_tune else "(no bands)")
        self.press_flrig_button(a.flrig_button_start, "start")
        enforce_max_power(self.rig, a)
        self._amp_at_start()  # after the radio is at its low power
        self.last_power_check = time.time()
        self._reports_off()
        self.sent_freq = None
        self.pending, self.pending_since = None, 0.0
        self.first = True
        self.rig_errors = 0
        self.last_status_read = time.time()
        self.started = True
        self.read_amp_status()  # once at start; again after tunes and changes

    def _amp_at_start(self):
        """--amp-mode / --atu, set only once the radio is at or below the power
        limit, so the amp never amplifies a barefoot radio."""
        a = self.args
        if a.amp_mode in ("ptt", "cor"):
            try:
                p = self.rig.power()
            except FLRIG_ERRORS as e:
                p = None
                log.warning("Could not read %s power: %s", a.rig_name, e)
            if p is None or p > a.max_power + 0.05:
                log.warning("*** Not setting the amp to %s: the %s's power is %s, "
                            "not at or below the %g W limit. ***", a.amp_mode.upper(),
                            a.rig_name, "unknown" if p is None else "%g W" % p,
                            a.max_power)
            else:
                self.hr.set_mode(a.amp_mode)
        elif a.amp_mode:
            self.hr.set_mode(a.amp_mode)
        if a.atu:
            self.hr.set_atu(a.atu)

    def _amp_at_stop(self):
        """--stop-amp-mode / --stop-atu, before the Flrig stop button. Returns
        False if the amp didn't confirm the mode (so the radio stays at low
        power rather than driving an amp that may still be amplifying)."""
        a = self.args
        if not (a.stop_amp_mode or a.stop_atu):
            return True
        if not self.hr:
            log.warning("The HR-50 isn't open; can't set its mode for Stop.")
            return not a.stop_amp_mode
        ok = True
        try:
            if a.stop_amp_mode:
                ok = self.hr.set_mode(a.stop_amp_mode)
            if a.stop_atu:
                self.hr.set_atu(a.stop_atu)
        except Exception as e:
            log.error("Could not set the amp for Stop: %s", e)
            ok = not a.stop_amp_mode
        return ok

    def press_flrig_button(self, n, when):
        """Run Flrig command button n (if set), never while transmitting."""
        if not n:
            return
        try:
            if self.rig.ptt():
                log.warning("%s is transmitting; not running Flrig button %d.",
                            self.args.rig_name, n)
                return
            self.rig.press_button(n)
            log.info("Ran Flrig button %d (%s).", n, when)
            time.sleep(1.5)  # let the radio act on the button's commands
            try:
                log.info("%s power is now %g W.", self.args.rig_name, self.rig.power())
            except FLRIG_ERRORS:
                pass
        except FLRIG_ERRORS as e:
            log.error("Could not run Flrig button %d: %s", n, e)

    def _reports_off(self, why=None):
        """Make sure the amp's automatic transmit reports are off. With them on,
        the HR-50 was seen to miss the start of transmissions in COR mode (VARA,
        CW ID). Tunes turn them on for their few seconds only. Sent without
        asking first, so it works even if the amp doesn't answer the question."""
        self.hr.set_auto_report(False)
        if why:
            log.warning("The amp sent a transmit report (%s), so its automatic "
                        "reports were on; turned them off.", why)

    def stop(self):
        a = self.args
        if self.rig:
            try:
                if self.rig.ptt():
                    self.rig.unkey()
            except Exception:
                pass
        amp_ok = True
        if getattr(self, "started", False):
            amp_ok = self._amp_at_stop()  # before the stop button
        if self.rig:
            if a.flrig_button_stop and getattr(self, "started", False):
                if amp_ok:
                    self.press_flrig_button(a.flrig_button_stop, "stop")
                else:
                    log.warning("*** Not running Flrig button %d: the amp didn't "
                                "confirm %s mode, so the %s stays at low power. ***",
                                a.flrig_button_stop, a.stop_amp_mode.upper(),
                                a.rig_name)
        if self.hr:
            self.hr.close()
            self.hr = None

    # ---- actions (for the GUI) ----------------------------------------------
    def tune_here(self):
        """Tune now at the current frequency (a deliberate request, so it also
        works on --no-tune bands; the 60m segment rule still applies)."""
        f = self.sent_freq or self.pending
        if not f or band_for(f)[0] is None:
            log.warning("No HR-50 band frequency yet; can't tune.")
            return
        self._set(tuning=True)
        try:
            tune(self.hr, self.rig, self.args, f)
            self._note_tune()
            self.hr.read_messages()
        finally:
            self._set(tuning=False)

    def set_amp_mode(self, name):
        if self.rig.ptt():
            log.warning("Not changing the amp's mode while transmitting.")
            return
        self.hr.set_mode(name)
        self.read_amp_status()

    def set_atu(self, name):
        if self.rig.ptt():
            log.warning("Not changing the ATU while transmitting.")
            return
        self.hr.set_atu(name)
        self.read_amp_status()

    # ---- one pass of the loop ----------------------------------------------
    def step(self):
        """Do one pass. Returns seconds to wait before the next pass."""
        a = self.args
        try:
            f = self.rig.freq()  # Flrig answers this from memory: no radio traffic
            # PTT is asked only right before acting (band switch, tune): each
            # PTT question makes Flrig talk to the radio and can collide with
            # Flrig's own polling.
            now = time.time()
            act = (f == self.pending and f != self.sent_freq
                   and now - self.pending_since >= a.settle)
            self._set(rig_ok=True, freq=f)
            if self.rig_errors:
                log.info("%s is answering again.", self.rig.name)
                self.rig_errors = 0
            if f != self.pending:
                self.pending, self.pending_since = f, now
            elif act:
                if self.rig.ptt():  # never switch while transmitting
                    return a.poll
                self._act_on(f)
        except FLRIG_ERRORS as e:
            self._set(rig_ok=False)
            self.rig_errors += 1
            # One line when it starts, then a reminder every ~30 s, not every try.
            if self.rig_errors == 1 or self.rig_errors % 15 == 0:
                log.warning("%s isn't answering (%s); it may be busy with another "
                            "program. Retrying...", self.rig.name, e)
            return 2.0
        except serial.SerialException as e:
            self._set(amp_ok=False)
            log.warning("Serial problem (%s); reopening %s in 3 s...", e, a.port)
            time.sleep(3)
            try:
                self.hr.reopen()
                self.sent_freq = None  # resend frequency/band after reconnecting
                self.cur_band = self.hr.get_band()
                self._set(amp_ok=self.cur_band is not None)
                self._reports_off()
            except serial.SerialException as e2:
                log.warning("Reopen failed: %s", e2)
            return a.poll

        try:
            # Anything the amp sends unasked is discarded - but a transmit report
            # means its automatic reports are on, which they shouldn't be.
            msgs = self.hr.read_messages()
            if (any(m.startswith("HRMX") for m in msgs) and not self.hr.in_tune
                    and time.time() - getattr(self, "last_reports_off", 0) > 10):
                self.last_reports_off = time.time()
                self._reports_off(why="outside a tune")
        except serial.SerialException:
            pass  # handled on the next pass

        now = time.time()
        self._watch_mode(now)
        if now - self.last_power_check >= a.power_check:
            self.last_power_check = now
            try:
                enforce_max_power(self.rig, a)  # Flrig answers from memory
                self._set(rig_power=self.rig.power())
            except FLRIG_ERRORS:
                pass  # the next poll will report Flrig problems
        if a.status_every > 0 and now - self.last_status_read >= a.status_every:
            self.last_status_read = now
            try:
                # The amp doesn't answer while transmitting, and questions sent
                # then can upset it, so only ask when the radio isn't keyed.
                if not self.rig.ptt():
                    self.read_amp_status()
            except (FLRIG_ERRORS + (serial.SerialException,)):
                pass
        return a.poll

    def _act_on(self, f):
        a, hr = self.args, self.hr
        band, name = band_for(f)
        # Mark this frequency as handled *before* doing anything that can fail.
        # Otherwise a radio-control timeout in the middle (e.g. during a tune)
        # makes the next pass handle the same frequency again - and tune again.
        first = self.first
        self.sent_freq = f
        self.first = False
        if band is None:
            log.info("%.6f MHz is outside the HR-50's bands; ignoring.", f / 1e6)
        else:
            hr.set_freq(f)
            band_changed = band != self.cur_band
            if band_changed:
                hr.set_band(band)
                log.info("%.6f MHz -> %s (HRBN%d)", f / 1e6, name, band)
                self.cur_band = band
                time.sleep(0.5)  # let the relays settle
            else:
                log.info("%.6f MHz (%s)", f / 1e6, name)
            self._set(band=name)

            seg = low_power_segment(f)
            if seg:
                m = hr.amp_mode()
                if m not in AMP_NOT_AMPLIFYING:
                    log.warning("*** %.4f MHz is in the %s and the amp is "
                                "%s. Check your ERP before transmitting. ***",
                                f / 1e6, seg, m or "in an unknown mode")
            if first:
                do_tune = a.tune_now
            else:
                do_tune = band_changed and a.tune != "never"
            if do_tune and name in a.no_tune:
                log.info("Not tuning on %s (--no-tune).", name)
                do_tune = False
            if do_tune and not first and self._in_data_mode():
                log.info("The %s is in a data mode, so not tuning "
                         "automatically. Press Tune now if you need to.", a.rig_name)
                do_tune = False
            if do_tune:
                self._set(tuning=True)
                try:
                    tune(hr, self.rig, a, f)
                    self._note_tune()
                finally:
                    self._set(tuning=False)

    def _watch_mode(self, now):
        """For 20 s after a tune: if the radio turns up in the tune mode (e.g. a
        delayed command from a busy Flrig), put it back in the mode it had."""
        w = getattr(self.rig, "mode_watch", None)
        if not w or now - getattr(self, "last_mode_watch", 0) < 2.0:
            return
        self.last_mode_watch = now
        old_mode, tune_mode, until = w
        if now > until:
            self.rig.mode_watch = None
            return
        try:
            if self.rig.mode() == tune_mode:
                log.warning("The %s is in %s after a tune; setting it back to %s.",
                            self.args.rig_name, tune_mode, old_mode)
                self.rig.set_mode(old_mode)
        except FLRIG_ERRORS:
            pass

    def _in_data_mode(self):
        """True if the radio is in a data mode and --tune-in-data is off."""
        if self.args.tune_in_data:
            return False
        try:
            m = (self.rig.mode() or "").upper()
        except FLRIG_ERRORS:
            return True  # can't tell: don't key up on our own
        return any(w in m for w in ("DATA", "PKT", "DIG"))

# --------------------------------------------------------------------------
def main():
    ap = build_parser()
    args = ap.parse_args()

    if args.list_ports:
        list_ports()
        return
    if not args.port:
        ap.error("--port is required (use --list-ports to find the HR-50's port)")
    err = check_args(args)
    if err:
        ap.error(err)

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    if args.set_only and not (args.amp_mode or args.atu):
        ap.error("--set-only needs --amp-mode and/or --atu")
    if args.set_only:
        try:
            hr = HR50(args.port, args.baud, args.startup_wait)
        except serial.SerialException as e:
            sys.exit("Could not open %s: %s" % (args.port, e))
        try:
            ok = True
            if args.amp_mode:
                ok &= hr.set_mode(args.amp_mode)
            if args.atu:
                ok &= hr.set_atu(args.atu)
        finally:
            hr.close()
        sys.exit(0 if ok else 1)

    if args.ask:
        names = [x.strip().upper().rstrip(";") for x in args.ask.split(",") if x.strip()]
        bad = [n for n in names if n not in READ_ONLY]
        if bad or not names:
            ap.error("--ask only allows these read-only commands: %s"
                     % ", ".join(sorted(READ_ONLY)))
        try:
            hr = HR50(args.port, args.baud, args.startup_wait)
        except serial.SerialException as e:
            sys.exit("Could not open %s: %s" % (args.port, e))
        try:
            ask(hr, names)
        finally:
            hr.close()
        return

    fol = Follower(args)
    try:
        fol.start()
    except serial.SerialException as e:
        sys.exit("Could not open %s: %s" % (args.port, e))
    try:
        while True:
            time.sleep(fol.step())
    except KeyboardInterrupt:
        print()
        log.info("Stopping.")
    finally:
        fol.stop()


if __name__ == "__main__":
    main()

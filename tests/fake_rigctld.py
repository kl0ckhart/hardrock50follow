#!/usr/bin/env python3
"""Fake rigctld for the tests: a KX2 as seen through Hamlib 4.7.2.

Radio state lives in $HR50_SIM_DIR/state.json, shared with sim_amp.py and the
tests. It counts the commands it answers ("count"), for traffic checks.
Env: FAKE_FAIL (can't open the radio), FAKE_RAW_ERR (raw commands report an
error), and state "ignore_mode": true (mode changes are ignored).
"""
import argparse
import json
import os
import socketserver
import sys
import threading
import time

ap = argparse.ArgumentParser()
for o in ("-m", "-r", "-s", "-T", "-C"):
    ap.add_argument(o)
ap.add_argument("-t", type=int, default=4532)
ap.add_argument("-v", "-vv", "-vvv", "-vvvv", "-vvvvv", action="count", dest="verbose")
a, _ = ap.parse_known_args()
D = os.environ.get("HR50_SIM_DIR") or os.path.dirname(os.path.abspath(__file__))
SF = os.path.join(D, "state.json")
if os.environ.get("FAKE_FAIL"):
    print("serial_open: Unable to open %s - Resource busy" % a.r, flush=True)
    sys.exit(2)

lock = threading.Lock()
OWN = ("ptt", "mode", "w", "atu", "bw", "count", "menu", "pending", "ATT", "PREAMP", "NB", "vfo", "split", "fb", "conf", "vfo_ops")  # the radio's own state
BW = {"PKTUSB": 2800, "USB": 2700, "CW": 400, "AM": 6000, "LSB": 2700, "FM": 9000,
      "RTTY": 300, "PKTLSB": 2800, "CWR": 400, "RTTYR": 300}


def full_scale(f):
    """Watts at RFPOWER 1.0: seen on a KX2 via Hamlib 4.7.2 as 15 W on 80m/20m
    and 12 W on 15m."""
    return 12.0 if f >= 21000000 else 15.0


def load():
    try:
        with open(SF) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(st):
    with open(SF + ".tmp", "w") as f:
        json.dump(st, f)
    os.replace(SF + ".tmp", SF)


st = {"f": 14096500, "mode": "PKTUSB", "ptt": 0, "w": 5, "atu": "on", "bw": dict(BW),
      "count": {}}
st.update(load())
st.setdefault("bw", dict(BW))
st.setdefault("count", {})
st["conf"] = a.C or ""  # rigctld -C, e.g. dtr_state=OFF,rts_state=OFF
save(st)
print("Opened rig model %s, 'KX2'" % a.m, flush=True)




def raw(text):
    reply = ""
    for c in [x for x in text.split(";") if x]:
        if c == "ID":
            reply += "ID017;"
            continue
        if c == "PC":
            reply += "PC%03d;" % round(st["w"] * 10)
            continue
        if c == "FA":
            reply += "FA%011d;" % st["f"]
            continue
        if c == "NB":  # KX2: NBn; (Hamlib's u NB fails on it, see FAKE_NB_ERR)
            reply += "NB%d;" % st.get("NB", 0)
            continue
        if c in ("NB0", "NB1"):
            st["NB"] = int(c[2])
            continue
        if c == "FB":
            reply += "FB%011d;" % st.get("fb", 14070000)
            continue
        if c.startswith("FA") and c[2:].isdigit():
            st["f"] = int(c[2:])
            continue
        if c.startswith("FB") and c[2:].isdigit():
            st["fb"] = int(c[2:])
            continue
        if c.startswith("PC") and len(c) > 2:
            st["w"] = int(c[2:]) / 10.0  # K22 mode: tenths of a watt
        elif c == "MN023":
            st["menu"] = 23
        elif c.startswith("MP") and st.get("menu") == 23:
            st["atu"] = "off" if c == "MP001" else "on"
        elif c == "MN255":
            st["menu"] = None
    print("RAW %s -> %g W ATU %s" % (text, st["w"], st["atu"]), flush=True)
    return reply


class H(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            line = line.decode().strip()
            if not line.startswith("+"):
                continue
            parts = line[1:].split()
            c, out, code = parts[0], [], 0
            with lock:
                ext = load()  # keep what the tests and the amp sim set
                for k, v in ext.items():
                    if k not in OWN:
                        st[k] = v
                st["count"][c] = st["count"].get(c, 0) + 1
                if c == "f":
                    out = ["Frequency: %d" % st["f"]]
                elif c == "t":
                    out = ["PTT: %d" % st["ptt"]]
                elif c == "T":
                    st["ptt"] = int(parts[1])
                    if st["ptt"]:  # highest power ever transmitted at
                        st["max_tx_w"] = max(st.get("max_tx_w", 0), st["w"])
                elif c == "m":
                    out = ["Mode: %s" % st["mode"], "Passband: %d" % st["bw"][st["mode"]]]
                elif c == "M":
                    pb = int(parts[2]) if len(parts) > 2 else -1
                    if not st.get("ignore_mode"):
                        st["mode"] = parts[1]
                        if pb == 0:
                            st["bw"][st["mode"]] = 2400
                        elif pb > 0:
                            st["bw"][st["mode"]] = max(50, min(4000, pb if pb >= 1000
                                                               else (pb // 50) * 50))
                elif c == "l" and parts[1] == "RFPOWER":
                    # Like Hamlib 4.7.2 with a KX2: get and set use a 15 W
                    # full scale (PC010 reads 0.0666667); \mW2power uses 12 W.
                    out = ["%.7f" % (st["w"] / full_scale(st["f"]))]
                elif c == "L" and parts[1] == "RFPOWER":
                    st["w"] = max(0.1, round(float(parts[2]) * full_scale(st["f"]) * 10) / 10.0)
                elif c == "l" and parts[1] == "RFPOWER_METER_WATTS":
                    out = ["%.1f" % (st["w"] if st["ptt"] else 0.0)]
                elif c == "l" and parts[1] == "SWR":
                    out = ["%.1f" % (st.get("rig_swr", 1.3) if st["ptt"] else 1.0)]
                elif c == "l" and parts[1] in ("ATT", "PREAMP"):
                    out = ["%d" % st.get(parts[1], 0)]
                elif c == "L" and parts[1] in ("ATT", "PREAMP"):
                    v = int(float(parts[2]))
                    if v not in (0, {"ATT": 10, "PREAMP": 1}[parts[1]]):
                        code = -1  # Hamlib: value not in the radio's list
                    else:
                        st[parts[1]] = v
                elif c == "u" and parts[1] == "NB":
                    if os.environ.get("FAKE_NB_ERR"):  # like the KX2 via Hamlib 4.7.2
                        code = -5
                    else:
                        out = ["%d" % st.get("NB", 0)]
                elif c == "U" and parts[1] == "NB":
                    st["NB"] = int(parts[2])
                elif c == "F":
                    st["f"] = int(float(parts[1]))
                elif c == "G":  # VFO op, e.g. TUNE: the radio's own ATU tune
                    st["vfo_ops"] = st.get("vfo_ops", []) + [parts[1]]
                elif c == "v":
                    out = ["VFO: %s" % st.get("vfo", "VFOA")]
                elif c == "V":
                    st["vfo"] = parts[1]
                elif c == "s":
                    out = ["Split: %d" % st.get("split", 0), "TX VFO: VFOB"]
                elif c == "S":
                    st["split"] = int(parts[1])
                elif c == "\\mW2power":
                    out = ["Power [0.0..1.0]: %f" % (float(parts[1]) / 12000)]
                elif c == "\\power2mW":
                    out = ["Power mW: %d" % round(float(parts[1]) * 1000
                                                  * full_scale(int(parts[2])))]
                elif c == "\\dump_caps":
                    mfg, model = os.environ.get("FAKE_MODEL", "Elecraft KX2").split(" ", 1)
                    out = ["Caps dump for model: 2044", "Model name:\t%s" % model,
                           "Mfg name:\t%s" % mfg,
                           "Mode list: AM CW USB LSB RTTY FM CWR RTTYR PKTLSB PKTUSB",
                           "Preamp: 1dB", "Attenuator: 10dB"]
                elif c == "w":
                    # Like the real rigctld: send_cmd waits for an end of line
                    # that the radio never sends, then times out.
                    raw(parts[1])
                    lock.release()
                    time.sleep(6)
                    lock.acquire()
                    code = -5
                elif c == "W":
                    # send_cmd_rx: read the radio's reply up to the terminator.
                    # Anything after it stays in the "serial buffer" and comes
                    # out with the next reply, as it would on the real port.
                    reply = st.get("pending", "") + raw(parts[1])
                    term = parts[2] if len(parts) > 2 else ";"
                    first, sep, rest = reply.partition(term)
                    st["pending"] = rest
                    if not sep:
                        lock.release()
                        time.sleep(6)  # no reply: times out
                        lock.acquire()
                        code = -5
                    elif os.environ.get("FAKE_W_STYLE", "bare") == "bare":
                        # As rigctld 4.7.2 seems to: the radio's reply on its
                        # own, with no RPRT line and no newline.
                        save(st)
                        self.wfile.write((first + sep).encode())
                        continue
                    else:
                        out = ["Reply: " + first + sep]
                        code = -5 if os.environ.get("FAKE_RAW_ERR") else 0
                else:
                    code = -11
                save(st)
            self.wfile.write(("%s:\n" % c).encode() + "".join(o + "\n" for o in out).encode()
                             + ("RPRT %d\n" % code).encode())


class S(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


try:
    S(("127.0.0.1", a.t), H).serve_forever()
except KeyboardInterrupt:
    pass

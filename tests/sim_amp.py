"""Simulated HR-50 for the tests, on a pseudo-terminal.

Writes the pty's name to $HR50_SIM_DIR/port and every command it receives to
stdout ("AMP got X"). Reads the radio's PTT and mode from state.json: keyed in a
data mode means no RF (the amp keeps answering and stays armed). State
"amp_deaf_md": true makes it ignore HRMD set commands. "front_md": [n, mode]
changes the mode as if from the amp's front panel (once per new n).
"""
import json
import os
import pty
import threading
import time

D = os.environ.get("HR50_SIM_DIR") or os.path.dirname(os.path.abspath(__file__))
SF = os.path.join(D, "state.json")
m, s = pty.openpty()
with open(os.path.join(D, "port"), "w") as f:
    f.write(os.ttyname(s))
amp = {"md": 2, "at": 2, "band": 5, "armed": 0, "rp": 0, "swr": 10}
BN = {0: "6M", 1: "10M", 2: "12M", 3: "15M", 4: "17M", 5: "20M", 6: "30M", 7: "40M",
      8: "60M", 9: "80M", 10: "160M"}
MD = ["OFF", "PTT", "COR", "QRP"]


def rs():
    try:
        with open(SF) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def rf(r):
    return r.get("ptt") and r.get("mode") not in ("PKTUSB", "PKTLSB")


def watch():
    was = False
    while True:
        r = rs()
        p = bool(rf(r))
        if was and not p:
            if amp["armed"]:
                amp["armed"] = 0
                amp["swr"] = 11
                print("AMP tuned", flush=True)
            if amp["rp"]:
                pw = b"00" if r.get("amp_no_power") else b"31"  # e.g. no antenna
                os.write(m, b"HRMX-P%s-A30-S%d-T  84-K%s-B%s-V13.7V-;\r\n"
                         % (pw, amp["swr"], MD[amp["md"]].encode(), BN[amp["band"]].encode()))
        was = p
        time.sleep(0.05)


threading.Thread(target=watch, daemon=True).start()
buf = b""
while True:
    c = os.read(m, 1)
    if c != b";":
        buf += c
        continue
    cmd, buf = buf.decode().strip(), b""
    if not cmd:
        continue
    print("AMP got", cmd, flush=True)
    if cmd == "HRTU1":
        amp["armed"] = 1
        continue
    r = rs()
    if r.get("front_md") and r["front_md"][0] != amp.get("front_seq"):
        amp["front_seq"], amp["md"] = r["front_md"]  # [n, mode]: knob turned at the amp
    if rf(r):
        continue  # transmitting: no answers
    if cmd == "HRBN":
        os.write(m, b"HRBN%d;\r\n" % amp["band"])
    elif cmd.startswith("HRBN"):
        amp["band"] = int(cmd[4:])
    elif cmd == "HRTU":
        os.write(m, b"HRTU%d;\r\n" % amp["armed"])
    elif cmd == "HRTS":
        os.write(m, b"HRTS Tuned OK;\r\n")
    elif cmd.startswith("HRRP"):
        if len(cmd) > 4:
            amp["rp"] = int(cmd[4])
    elif cmd == "HRRX":
        os.write(m, b"RX,%s,%s, 84F,13.7V;\r\n" % (MD[amp["md"]].encode(),
                                                   BN[amp["band"]].encode()))
    elif cmd == "HRMD":
        os.write(m, b"HRMD%d;\r\n" % amp["md"])
    elif cmd.startswith("HRMD"):
        if not r.get("amp_deaf_md"):
            amp["md"] = int(cmd[4:])
    elif cmd == "HRAT":
        os.write(m, b"HRAT%d;\r\n" % amp["at"])
    elif cmd.startswith("HRAT"):
        amp["at"] = int(cmd[4:])

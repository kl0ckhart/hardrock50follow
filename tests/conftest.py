"""Test harness: a simulated HR-50 (sim_amp.py) and a fake rigctld
(fake_rigctld.py) sharing one radio state file in a temporary folder.

Run from the stentor folder:  python3 -m pytest -q tests
"""
import json
import logging
import os
import socket
import subprocess
import sys
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import stentor as core  # noqa: E402


class _FastTime:
    """The program's waits are for real hardware (the radio settling after a
    mode change, the ATU starting, relays). The simulators answer at once, so
    in the tests those waits run faster; time.time() and every timeout stay
    real. STENTOR_TEST_SPEED=1 runs them at full length."""
    factor = 1.0 / float(os.environ.get("STENTOR_TEST_SPEED", "4"))

    def __getattr__(self, name):
        return getattr(time, name)

    def sleep(self, seconds):
        time.sleep(seconds * self.factor)


core.time = _FastTime()

def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Sim:
    def __init__(self, tmp, radio):
        self.dir = str(tmp)
        os.environ["HR50_SIM_DIR"] = self.dir
        self.rig_port = free_port()
        self.state = dict({"f": 14096500, "mode": "PKTUSB", "ptt": 0, "w": 1.0,
                           "atu": "off"}, **radio)
        self.write(self.state)
        self.amp_log = open(os.path.join(self.dir, "amp.log"), "w")
        self.amp = subprocess.Popen([sys.executable, os.path.join(HERE, "sim_amp.py")],
                                    stdout=self.amp_log, stderr=subprocess.STDOUT)
        for _ in range(50):
            if os.path.exists(os.path.join(self.dir, "port")):
                break
            time.sleep(0.05)
        with open(os.path.join(self.dir, "port")) as f:
            self.port = f.read().strip()
        self.others = []

    # ---- radio state ----
    def read(self):
        with open(os.path.join(self.dir, "state.json")) as f:
            return json.load(f)

    def write(self, st):
        p = os.path.join(self.dir, "state.json")
        with open(p + ".tmp", "w") as f:
            json.dump(st, f)
        os.replace(p + ".tmp", p)

    def set(self, **kw):
        st = self.read()
        st.update(kw)
        self.write(st)

    def counts(self):
        return dict(self.read().get("count", {}))

    # ---- what the amp received ----
    def amp_cmds(self):
        self.amp_log.flush()
        with open(os.path.join(self.dir, "amp.log")) as f:
            return [ln.split()[2] for ln in f if ln.startswith("AMP got")]

    # ---- another program using rigctld (Winlink, VARA) ----
    def rig_cmd(self, text):
        with socket.create_connection(("127.0.0.1", self.rig_port), timeout=3) as s:
            s.sendall(("+%s\n" % text).encode())
            data = b""
            while b"RPRT" not in data:
                data += s.recv(4096)
        return data.decode()

    def start_rigctld(self, **env):
        p = subprocess.Popen([sys.executable, os.path.join(HERE, "fake_rigctld.py"),
                              "-m", "2044", "-r", "x", "-s", "38400", "-T", "127.0.0.1",
                              "-t", str(self.rig_port)],
                             env=dict(os.environ, **env), stdout=subprocess.DEVNULL,
                             stderr=subprocess.STDOUT)
        self.others.append(p)
        for _ in range(50):
            if core.rigctld_answers("127.0.0.1", self.rig_port, 0.5):
                return p
            time.sleep(0.1)
        raise RuntimeError("fake rigctld didn't start")

    def rigctld_running(self):
        return core.rigctld_answers("127.0.0.1", self.rig_port, 0.5)

    # ---- the program ----
    def argv(self, *extra):
        return ["--port", self.port, "--baud", "19200", "--startup-wait", "0.2",
                "--radio-port", "/dev/fake-kx2",
                "--rigctld-path", os.path.join(HERE, "fake_rigctld.py"),
                "--rigctld-port", str(self.rig_port), "--settle", "0.3",
                "--tune-seconds", "1.5"] + list(extra)

    def args(self, *extra):
        a = core.build_parser().parse_args(self.argv(*extra))
        err = core.check_args(a)
        assert not err, err
        return a

    def follower(self, *extra):
        return core.Follower(self.args(*extra))

    def close(self):
        for p in self.others:
            p.terminate()
        # Tests that leave rigctld running ("left running at Stop") leave a fake
        # one behind: stop it, so it can't hold a port for the next test.
        subprocess.call(["pkill", "-f", "fake_rigctld.py .*-t %d" % self.rig_port],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.amp.terminate()
        self.amp_log.close()


def run_for(fol, seconds):
    """Drive the follower's loop for a while, as main() does."""
    end = time.time() + seconds
    while time.time() < end:
        time.sleep(min(fol.step(), max(0.0, end - time.time())))


@pytest.fixture
def sim(tmp_path, request):
    radio = getattr(request, "param", {}) or {}
    s = Sim(tmp_path, radio)
    yield s
    s.close()


@pytest.fixture
def logs(caplog):
    caplog.set_level(logging.DEBUG, logger="stentor")
    return caplog

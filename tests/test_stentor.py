"""Behavior tests for Stentor against the simulated amp and fake rigctld.

Each test describes what the program must keep doing through any cleanup.
"""
import os
import signal
import subprocess
import sys
import time

import pytest

from conftest import core, run_for, ROOT

START = "MN023;MP001;MN255;PC010;"
STOP = "MN023;MP002;MN255;PC050;"
AMP_START_STOP = ("--amp-mode", "cor", "--atu", "active",
                  "--stop-amp-mode", "off", "--stop-atu", "bypass")


def text(logs):
    return "\n".join(r.getMessage() for r in logs.records)


# ---------------------------------------------------------------- Start/Stop
@pytest.mark.parametrize("sim", [{"w": 5.0, "atu": "on"}], indirect=True)
def test_start_and_stop_order(sim, logs):
    fol = sim.follower("--radio-start-cmd", START, "--radio-stop-cmd", STOP,
                       *AMP_START_STOP)
    fol.start()
    st = sim.read()
    assert st["w"] == 1.0 and st["atu"] == "off"          # start commands
    assert fol.status["amp_mode"] == "COR" and fol.status["atu"] == "ACTIVE"
    run_for(fol, 1.5)
    fol.stop()
    st = sim.read()
    assert st["w"] == 5.0 and st["atu"] == "on"           # stop commands
    amp = sim.amp_cmds()
    # amp to OFF/bypass before the 5 W stop commands; COR only after 1 W
    assert amp.index("HRMD0") > amp.index("HRMD2")
    msgs = text(logs)
    assert msgs.index("Amp keying mode set to OFF") < msgs.index("Sent the stop commands")
    assert msgs.index("Sent the start commands") < msgs.index("Amp keying mode set to COR")
    assert "timed out" not in msgs and not sim.read().get("pending")
    assert not sim.rigctld_running()                      # rigctld stopped


@pytest.mark.parametrize("sim", [{"w": 5.0}], indirect=True)
def test_power_turned_down_before_cor(sim, logs):
    fol = sim.follower(*AMP_START_STOP)                   # no start commands
    fol.start()
    assert sim.read()["w"] == 1                           # set to the limit
    assert fol.status["amp_mode"] == "COR"
    fol.stop()


@pytest.mark.parametrize("sim", [{"w": 5.0}], indirect=True)
def test_raw_command_error_still_checked(sim, logs, monkeypatch):
    monkeypatch.setenv("FAKE_RAW_ERR", "1")
    monkeypatch.setenv("FAKE_W_STYLE", "rprt")            # replies with RPRT -5
    fol = sim.follower("--radio-start-cmd", START, *AMP_START_STOP)
    fol.start()
    assert "rigctld said" in text(logs)
    assert sim.read()["w"] == 1.0
    assert fol.status["amp_mode"] == "COR"
    fol.stop()


def test_stop_commands_skipped_if_amp_not_off(sim, logs):
    fol = sim.follower("--radio-stop-cmd", STOP, *AMP_START_STOP)
    fol.start()
    sim.set(amp_deaf_md=True)                              # amp ignores HRMD0
    fol.stop()
    assert sim.read()["w"] == 1.0                          # still at low power
    assert "Not sending the stop commands" in text(logs)


# ---------------------------------------------------------------- rigctld
def test_uses_running_rigctld_and_leaves_it(sim, logs):
    sim.start_rigctld()
    fol = sim.follower()
    fol.start()
    assert "already running" in text(logs)
    fol.stop()
    assert sim.rigctld_running()


def test_leave_rigctld(sim, logs):
    fol = sim.follower("--leave-rigctld")
    fol.start()
    fol.stop()
    assert sim.rigctld_running()


def test_rigctld_cannot_open_radio(sim, logs, monkeypatch):
    monkeypatch.setenv("FAKE_FAIL", "1")
    fol = sim.follower()
    with pytest.raises(core.RigError) as e:
        fol.start()
    assert "Resource busy" in str(e.value)
    fol.stop()


def test_rigctld_verbose_flag(sim, logs):
    fol = sim.follower("--rigctld-verbose", "3")
    fol.start()
    assert "-vvv" in text(logs)
    fol.stop()


def test_ctrl_c_runs_stop_steps(sim):
    """SIGINT to the whole process group, as Ctrl-C in Terminal: rigctld must
    survive until the Stop steps are done, then be stopped."""
    def pre():
        signal.signal(signal.SIGINT, signal.SIG_DFL)
        os.setsid()
    out = open(os.path.join(sim.dir, "out.txt"), "w")
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "stentor.py")]
                         + sim.argv("--radio-stop-cmd", STOP, *AMP_START_STOP),
                         stdout=out, stderr=subprocess.STDOUT, preexec_fn=pre,
                         env=dict(os.environ, PYTHONUNBUFFERED="1"))
    for _ in range(100):
        time.sleep(0.2)
        with open(os.path.join(sim.dir, "out.txt")) as f:
            if "MHz" in f.read():
                break
    os.killpg(p.pid, signal.SIGINT)
    p.wait(timeout=20)
    out.close()
    log = open(os.path.join(sim.dir, "out.txt")).read()
    assert "Sent the stop commands" in log
    assert sim.read()["w"] == 5.0
    assert not sim.rigctld_running()


# ---------------------------------------------------------------- following
def test_follows_band_change(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.5)
    sim.set(f=7074000, mode="USB")
    run_for(fol, 2.0)
    amp = sim.amp_cmds()
    assert "FA00007074000" in amp and "HRBN7" in amp
    fol.stop()


def test_no_auto_tune_on_30m_or_in_data(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.5)
    sim.set(f=7074000)                                    # PKTUSB: data mode
    run_for(fol, 2.0)
    assert "HRTU1" not in sim.amp_cmds()
    sim.set(f=10136000, mode="USB")                       # 30m
    run_for(fol, 2.0)
    assert "HRTU1" not in sim.amp_cmds()
    fol.stop()


# ---------------------------------------------------------------- tuning
def test_tune_from_data_restores_mode_and_filter(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.0)
    fol.set_rig_bw(500)
    fol.tune_here()
    st = sim.read()
    assert st["mode"] == "PKTUSB" and st["bw"]["PKTUSB"] == 500
    lt = fol.status["last_tune"]
    assert "Tuned OK" in lt["result"] and lt["report"]["S"] == "11"     # SWR 1.1
    assert sim.amp_cmds().count("HRRP0") >= 2              # reports off after
    fol.stop()


def test_no_rf_retries_then_warns_armed(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.0)
    sim.set(ignore_mode=True)                              # stays in PKTUSB
    fol.tune_here()
    msgs = text(logs)
    assert "retrying" in msgs and "STILL ARMED" in msgs
    assert fol.status["last_tune"]["result"].startswith("NOT tuned")
    fol.stop()


def test_60m_segment_blocks_tune_unless_off(sim, logs):
    fol = sim.follower("--amp-mode", "cor")
    fol.start()
    sim.set(f=5357000, mode="USB")
    run_for(fol, 2.0)
    fol.tune_here()
    assert "HRTU1" not in sim.amp_cmds()
    fol.stop()


# ---------------------------------------------------------------- radio
def test_mode_and_filter(sim, logs):
    fol = sim.follower()
    fol.start()
    assert "CW" in fol.status["rig_modes"]
    fol.set_rig_bw(500)
    assert fol.status["rig_bw"] == 500
    fol.set_rig_mode("CW")
    assert (fol.status["rig_mode"], fol.status["rig_bw"]) == ("CW", 400)
    fol.set_rig_bw(30)
    assert fol.status["rig_bw"] == 50 and "asked for 30" in text(logs)
    fol.set_rig_mode("PKTUSB")
    assert fol.status["rig_bw"] == 500                     # kept per mode
    sim.set()                                              # change on the radio:
    sim.rig_cmd("M USB -1")
    run_for(fol, 2.5)                                      # read every 2 s
    assert fol.status["rig_mode"] == "USB"
    fol.stop()


def test_filter_widths():
    w = core.filter_widths(4000)
    assert w[:10] == list(range(10, 101, 10))
    assert w[10:26] == list(range(150, 901, 50))
    assert w[26] == 1000 and w[-1] == 4000 and len(w) == 57


# ---------------------------------------------------------------- reports
def test_tx_reports_on_gives_last_tx(sim, logs):
    fol = sim.follower("--tx-reports")
    fol.start()
    run_for(fol, 1.0)
    sim.rig_cmd("M USB -1")
    sim.rig_cmd("T 1")
    time.sleep(1.0)
    sim.rig_cmd("T 0")
    run_for(fol, 1.5)
    assert fol.status["last_tx"]["report"]["S"] == "10"                 # SWR 1.0
    fol.tune_here()
    fol.stop()
    rp = [c for c in sim.amp_cmds() if c.startswith("HRRP")]
    assert rp[0] == "HRRP1" and rp[-1] == "HRRP0"          # on all session, off at Stop
    assert "HRRP0" not in rp[1:-1]


def test_tx_reports_off_turns_stray_reports_off(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.0)
    sim.rig_cmd("M USB -1")
    # Reports switched on behind the program's back, then a transmission:
    fol.hr.send("HRRP1;")
    sim.rig_cmd("T 1")
    time.sleep(1.0)
    sim.rig_cmd("T 0")
    run_for(fol, 2.0)
    assert fol.status["last_tx"] is None
    amp = sim.amp_cmds()
    assert "HRRP0" in amp[amp.index("HRRP1", 2):]          # turned off again
    fol.stop()


# ---------------------------------------------------------------- traffic
def test_idle_radio_traffic(sim, logs):
    """How many rigctld questions an idle program asks in 10 s. Not a strict
    limit: printed so before/after can be compared."""
    fol = sim.follower()
    fol.start()
    run_for(fol, 2.0)
    before = sim.counts()
    run_for(fol, 10.0)
    after = sim.counts()
    fol.stop()
    diff = {k: after.get(k, 0) - before.get(k, 0) for k in after}
    diff = {k: v for k, v in diff.items() if v}
    total = sum(diff.values())
    print("\nIDLE TRAFFIC per 10 s:", total, diff)
    assert total < 80


# ---------------------------------------------------------------- settings
def test_settings_from_window():
    s = {"port": "/dev/amp", "radio_port": "/dev/kx2", "baud": "19200",
         "amp_mode": "COR", "atu": "leave alone", "stop_amp_mode": "OFF",
         "tx_reports": "yes", "leave_rigctld": "no", "rigctld_verbose": "3",
         "no_tune": "30m,60m", "max_power": "1.0", "radio_baud": "38400",
         "window_width": 730}
    a, err = core.args_from_settings(s)
    assert err is None
    assert (a.amp_mode, a.atu, a.stop_amp_mode) == ("cor", None, "off")
    assert a.tx_reports is True and a.leave_rigctld is False
    assert (a.baud, a.radio_baud, a.rigctld_verbose) == (19200, 38400, 3)
    assert a.no_tune == {"30m", "60m"} and a.max_power == 1.0
    assert a.window_width == 730                         # the window's own
    assert core.args_from_settings(dict(s, radio_port="/dev/amp"))[1]
    assert "max_power" in core.args_from_settings(dict(s, max_power="abc"))[1]


@pytest.mark.parametrize("style", ["bare", "rprt"])
def test_raw_reply_styles(sim, logs, monkeypatch, style):
    """rigctld's W answer with or without its RPRT line: same reply, no wait."""
    monkeypatch.setenv("FAKE_W_STYLE", style)
    fol = sim.follower("--radio-start-cmd", START)
    t = time.time()
    fol.start()
    assert "timed out" not in text(logs) and time.time() - t < 8
    assert fol.rig.raw("PC;") == "PC010;"
    fol.stop()


# ---------------------------------------------------------------- buttons
def test_radio_buttons(sim, logs):
    fol = sim.follower()
    fol.start()
    c = fol.status["controls"]
    assert c == {"vfo": "VFOA", "split": False, "att": False, "pre": False,
                 "nb": False, "ptt": False}
    for b in ("att", "pre", "nb", "split"):
        fol.rig_button(b)
    st = sim.read()
    assert (st["ATT"], st["PREAMP"], st["NB"], st["split"]) == (10, 1, 1, 1)  # caps values
    assert all(fol.status["controls"][k] for k in ("att", "pre", "nb", "split"))
    fol.rig_button("att")                                # and off again
    assert sim.read()["ATT"] == 0 and fol.status["controls"]["att"] is False
    fol.rig_button("vfob")
    assert sim.read()["vfo"] == "VFOB" and fol.status["controls"]["vfo"] == "VFOB"
    fol.stop()


def test_ab_swap(sim, logs):
    sim.set(fb=7074000)
    fol = sim.follower()
    fol.start()
    fol.rig_button("ab")
    st = sim.read()
    assert (st["f"], st["fb"]) == (7074000, 14096500)
    fol.stop()


def test_ptt_button_keys_at_limit_and_unkeys(sim, logs):
    fol = sim.follower(*AMP_START_STOP)              # amp amplifying: limit on
    fol.start()
    sim.rig_cmd("L RFPOWER 0.333")                       # someone turned it up (5 W)
    assert sim.read()["w"] == 5.0
    fol.rig_button("ptt")
    st = sim.read()
    assert st["ptt"] == 1 and st["w"] == 1               # down to 1 W first
    fol.rig_button("att")                                # refused while keyed
    assert sim.read().get("ATT", 0) == 0 and "while it's transmitting" in text(logs)
    fol.rig_button("ptt")
    assert sim.read()["ptt"] == 0
    fol.stop()


def test_command_button_held_to_power_limit(sim, logs):
    fol = sim.follower(*AMP_START_STOP)              # amp amplifying: limit on
    fol.start()
    fol.command_button("HR50 Off", "MN023;MP002;MN255;PC050;")
    st = sim.read()
    assert st["atu"] == "on" and st["w"] == 1             # 5 W turned back to 1 W
    assert "above the 1 W limit" in text(logs)
    fol.stop()


def test_power_read_and_set_on_the_radios_own_scale(sim, logs):
    # Hamlib's KX2 get/set use 15 W full scale; \mW2power's 12 W scale made
    # 1 W read as 0.8 W and a 1 W setting come out at 1.25 W (before 0.6.2).
    fol = sim.follower()
    fol.start()
    assert fol.rig.power() == 1.0                          # PC010 is 1 W
    sim.rig_cmd("L RFPOWER 0.08")                          # just over the limit
    assert sim.read()["w"] == 1.2 and fol.rig.power() == 1.2
    core.enforce_max_power(fol.rig, fol.args)
    assert sim.read()["w"] <= 1.0                          # caught and turned down
    fol.stop()


def test_tune_never_transmits_above_the_limit(sim, logs):
    fol = sim.follower()
    fol.start()
    run_for(fol, 1.0)
    fol.tune_here()
    st = sim.read()
    assert st["ptt"] == 0 and 0.9 <= st["max_tx_w"] <= 1.0
    fol.rig_button("ptt")
    fol.rig_button("ptt")
    assert sim.read()["max_tx_w"] <= 1.0
    fol.stop()


def test_transmission_not_keyed_by_stentor_is_logged(sim, logs):
    fol = sim.follower("--tx-reports")
    fol.start()
    fol.hr.in_tune = False
    fol._note_tx("HRMX-P48-A46-S10-T  78-KCOR-B80M-V13.7V-")
    assert "didn't key" in text(logs) and "never, this run" in text(logs)
    fol.rig_button("ptt")
    logs.clear()
    fol._note_tx("HRMX-P48-A46-S10-T  78-KCOR-B80M-V13.7V-")
    assert "didn't key" not in text(logs)                  # keyed by the button
    fol.rig_button("ptt")
    fol.stop()


def test_started_rigctld_holds_dtr_and_rts_off(sim, logs):
    fol = sim.follower()
    fol.start()
    assert sim.read()["conf"] == "dtr_state=OFF,rts_state=OFF"
    fol.stop()


def test_nb_uses_the_kx2s_own_command(sim, logs, monkeypatch):
    monkeypatch.setenv("FAKE_NB_ERR", "1")                 # Hamlib's u NB fails
    fol = sim.follower()
    fol.start()
    assert fol.status["controls"]["nb"] is False and not fol.status.get("dead_controls")
    fol.rig_button("nb")
    assert sim.read()["NB"] == 1 and fol.status["controls"]["nb"] is True
    fol.rig_button("nb")
    assert sim.read()["NB"] == 0 and fol.status["controls"]["nb"] is False
    assert sim.read()["count"].get("u", 0) == 0            # never asked Hamlib
    fol.stop()


def test_failed_control_read_is_not_repeated(sim, logs, monkeypatch):
    monkeypatch.setenv("FAKE_NB_ERR", "1")
    monkeypatch.setenv("FAKE_MODEL", "Kenwood TS-480")    # NB through Hamlib
    fol = sim.follower("--controls-poll", "0.5")
    fol.start()
    run_for(fol, 3.0)
    assert sim.read()["count"].get("u", 0) == 1            # asked once, then left alone
    assert text(logs).count("didn't answer the NB read") == 1
    assert fol.status["controls"]["nb"] is None and fol.status["controls"]["att"] is not None
    assert fol.status["dead_controls"] == ["nb"]
    fol.rig_button("nb")                                   # refused, not tried
    assert sim.read()["count"].get("u", 0) == 1 and "NB can't be changed" in text(logs)
    fol.stop()


HR50_ON = ("HR50 On", START, "on")
HR50_OFF = ("HR50 Off", STOP, "off")


def amp_state(sim):
    md = [ln for ln in sim.amp_cmds() if ln.startswith("HRMD") and len(ln) > 4]
    at = [ln for ln in sim.amp_cmds() if ln.startswith("HRAT") and len(ln) > 4]
    return (md[-1] if md else None), (at[-1] if at else None)


def test_hr50_off_button_bypasses_amp_then_lifts_the_limit(sim, logs):
    fol = sim.follower(*AMP_START_STOP, "--power-check", "0.2")
    fol.start()
    assert fol.status["amp_mode"] == "COR"
    fol.command_button(*HR50_OFF)
    assert amp_state(sim) == ("HRMD0", "HRAT1")            # amp and ATU bypassed
    assert fol.status["amp_mode"] == "OFF"
    run_for(fol, 1.5)
    assert sim.read()["w"] == 5.0                           # left at 5 W
    fol.rig_button("ptt")                                   # keys at 5 W, barefoot
    assert sim.read()["ptt"] == 1 and sim.read()["w"] == 5.0
    fol.rig_button("ptt")
    fol.stop()


def test_hr50_on_button_powers_down_before_amp_on(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    fol.command_button(*HR50_OFF)
    assert sim.read()["w"] == 5.0
    fol.command_button(*HR50_ON)
    st = sim.read()
    assert st["w"] == 1.0 and amp_state(sim) == ("HRMD2", "HRAT2")   # COR, ATU active
    assert fol.status["amp_mode"] == "COR"
    fol.stop()


def test_hr50_on_with_a_5w_command_still_ends_at_the_limit(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    fol.command_button(*HR50_OFF)
    fol.command_button("Oops", "PC050;", "on")              # sets 5 W, then amp on
    assert sim.read()["w"] == 1.0 and fol.status["amp_mode"] == "COR"
    fol.stop()


def test_amp_mode_button_powers_down_a_bypassed_radio_first(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    fol.command_button(*HR50_OFF)
    fol.set_amp_mode("cor")
    assert sim.read()["w"] == 1.0 and fol.status["amp_mode"] == "COR"
    fol.stop()


def test_amp_turned_on_at_its_front_panel_brings_the_limit_back(sim, logs):
    fol = sim.follower(*AMP_START_STOP, "--power-check", "0.2")
    fol.start()
    fol.command_button(*HR50_OFF)
    assert sim.read()["w"] == 5.0
    sim.set(front_md=[1, 2])                                # COR at the amp itself
    run_for(fol, 7.0)
    assert fol.status["amp_mode"] == "COR" and sim.read()["w"] == 1.0
    fol.stop()


def test_hr50_off_refused_if_amp_stays_on(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    sim.set(amp_deaf_md=True)                               # ignores HRMD0
    fol.command_button(*HR50_OFF)
    assert sim.read()["w"] == 1.0 and "Not sending HR50 Off" in text(logs)
    fol.stop()


def test_hr50_tune_refused_while_bypassed(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    run_for(fol, 1.0)
    fol.command_button(*HR50_OFF)
    before = len(sim.amp_cmds())
    fol.tune_here()
    assert "HRTU1" not in sim.amp_cmds()[before:]           # never armed
    assert sim.read()["ptt"] == 0 and "amp is OFF" in text(logs)
    fol.stop()


def test_hr50_tune_refused_with_atu_bypassed(sim, logs):
    fol = sim.follower("--amp-mode", "cor", "--atu", "bypass")
    fol.start()
    run_for(fol, 1.0)
    fol.tune_here()
    assert "HRTU1" not in sim.amp_cmds() and "ATU is in bypass" in text(logs)
    fol.stop()


def test_radio_tune_only_with_amp_off(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    fol.radio_tune()                                        # amp in COR: refused
    assert not sim.read().get("vfo_ops") and "only allowed with the amp OFF" in text(logs)
    fol.command_button(*HR50_OFF)
    fol.radio_tune()
    assert sim.read()["vfo_ops"] == ["TUNE"]
    fol.stop()


def test_radio_last_tx_and_tune_from_its_meters(sim, logs):
    fol = sim.follower(*AMP_START_STOP, "--radio-tx-poll", "0.2")
    fol.start()
    run_for(fol, 1.0)
    sim.rig_cmd("T 1")                                      # someone transmits
    run_for(fol, 1.0)
    sim.rig_cmd("T 0")
    run_for(fol, 0.8)
    r = fol.status["radio_last_tx"]
    assert r["watts"] == 1.0 and r["swr"] == 1.3 and "radio_last_tune" not in fol.status
    fol.command_button(*HR50_OFF)
    fol.radio_tune()
    sim.set(rig_swr=1.1)
    sim.rig_cmd("T 1")                                      # the radio's tune carrier
    run_for(fol, 1.0)
    sim.rig_cmd("T 0")
    run_for(fol, 0.8)
    t = fol.status["radio_last_tune"]
    assert t["watts"] == 5.0 and t["swr"] == 1.1
    assert "KX2 tune: 5.0 W, SWR 1.1:1" in text(logs)
    fol.stop()


@pytest.mark.parametrize("sim", [{"f": 21105000}], indirect=True)
def test_power_scale_follows_the_band(sim, logs):
    # 12 W full scale on 15m, 15 W on 20m: the 15m scale kept for 20m would
    # read 1.2 W as 0.96 W, under the limit (before 0.7.4: kept per mode only).
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    assert fol.rig.power() == 1.0                          # 15m
    sim.rig_cmd("F 14105000")
    sim.rig_cmd("L RFPOWER 0.08")                          # 1.2 W on 20m
    assert sim.read()["w"] == 1.2 and fol.rig.power() == 1.2
    core.enforce_max_power(fol.rig, fol.args)
    assert sim.read()["w"] <= 1.0
    fol.stop()


def test_tune_with_no_power_at_the_amp_is_not_tuned(sim, logs):
    fol = sim.follower(*AMP_START_STOP)
    fol.start()
    run_for(fol, 1.0)
    sim.set(amp_no_power=True)                              # e.g. no antenna there
    fol.tune_here()
    assert fol.status["last_tune"]["result"].startswith("NOT tuned - no RF")
    assert "Check the KX2 and the antenna" in text(logs)
    fol.stop()


def test_transmission_after_a_radio_tune_is_your_own(sim, logs):
    # Seen on 15m: Tune KX2, then a hand-keyed transmission 6 s later.
    fol = sim.follower(*AMP_START_STOP, "--radio-tx-poll", "0.2")
    fol.start()
    fol.command_button(*HR50_OFF)
    fol.radio_tune()
    for swr in (1.2, 1.3):                                  # the tune, then you
        sim.set(rig_swr=swr)
        sim.rig_cmd("T 1")
        run_for(fol, 0.8)
        sim.rig_cmd("T 0")
        run_for(fol, 0.8)
    assert fol.status["radio_last_tune"]["swr"] == 1.2
    assert fol.status["radio_last_tx"]["swr"] == 1.3
    fol.stop()


def test_quick_radio_tune_is_caught(sim, logs):
    # Seen on the KX2: a tune with a stored match is over in under a second,
    # between the once-a-second PTT reads. Right after Tune KX2 they're faster.
    fol = sim.follower(*AMP_START_STOP)                     # --radio-tx-poll 1
    fol.start()
    fol.command_button(*HR50_OFF)
    fol.radio_tune()
    run_for(fol, 0.3)
    sim.rig_cmd("T 1")                                      # a 0.4 s tune
    run_for(fol, 0.4)
    sim.rig_cmd("T 0")
    run_for(fol, 0.6)
    assert "radio_last_tune" in fol.status
    fol.stop()

# hr50_follow (version 0.2.7, beta)

The version number is printed when the program starts.

Makes a HobbyPCB Hardrock-50 follow the band of the rig Flrig is controlling
(an Elecraft KX2 here). When you change bands, it switches the amp to the new
band and can run an ATU tune cycle.

It only talks to two things: Flrig on this computer (127.0.0.1, port 12345) and
the amp's USB serial port. It doesn't reach the internet, run other programs, or
write files. Its only add-on library is pyserial.

## Before you start

- Flrig is running and connected to the KX2, with its XML-RPC server on
  (default port 12345).
- The Hardrock-50 is ON. Its USB port only works while the amp is powered.
- Two USB cables: one to the KX2 (for Flrig) and one to the Hardrock-50.

## Setup on a Mac with Homebrew

1. `brew --version`: check that Homebrew works.
2. `brew install python python-tk`: install Python (python-tk is for the GUI later).
3. `which python3`: this should show `/opt/homebrew/bin/python3` or `/usr/local/bin/python3`.
4. `mkdir ~/hr50`: make a folder for the program.
5. Put `hr50_follow.py` and this README in `~/hr50`.
6. `python3 -m venv ~/hr50/venv`: create a private Python environment.
7. `~/hr50/venv/bin/pip install pyserial`: install the serial library into it.

## Setup on Ubuntu

1. `sudo apt install python3-venv python3-tk`
2. `sudo usermod -aG dialout $USER`, then log out and back in (this gives
   permission to use serial ports).
3. Steps 4 to 7 from the Mac list.

## Find the amp's port

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --list-ports
```

This lists every serial port with a description. The KX2's cable is a serial port
too, so make sure you pick the amp's. If you aren't sure which one it is, unplug
the amp's USB cable, list the ports again, and see which one disappeared.

- On a Mac, use the `/dev/cu.…` name (not `/dev/tty.…`).
- On Ubuntu, use the `/dev/serial/by-id/…` name. It doesn't change when you
  plug things in in a different order.

`--port` is always required. The program never guesses, so it can't end up
sending commands to the radio by mistake.

## First test: band switching only

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX -v --tune never
```

This never keys the radio or changes its mode or power. `-v` shows every command
sent to the amp (`HR50 <-`) and every reply (`HR50 ->`). Change bands on the KX2
and watch the amp follow. Press **Ctrl+C** to stop.

If it says the amp didn't answer `HRBN;`, try `--baud 19200` or `--baud 38400`.

## Second test: tuning, with you doing the keying

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX -v --tune-method manual
```

When you change bands, it arms the amp's ATU and beeps. You then key a
low-power carrier (TUNE on the KX2), and the ATU tunes.

## Normal use

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX
```

On each band change, it saves the KX2's mode and power, switches to AM at 1 W,
arms the ATU, and keys the KX2 through Flrig. The HR-50 doesn't answer questions
while it's being keyed, so the program stays keyed for `--tune-seconds`
(default 3).

After each tune it prints the result, plus the output power and SWR from the
amp's last report before unkeying, for example:
`Tune finished: Tuned OK; output 29 W peak, 29 W average, SWR 1.0:1, amp temperature 86, supply 13.7 V`.
To get these reports, it briefly turns on the amp's automatic transmit reports
(`HRRP1;`) during the tune and turns them back off afterward if they were off.

The amp can say "Tuned OK" even when the SWR is still high (it has reported 9.9:1
that way). So if the SWR after a tune is above 2.0:1, the program prints a clear
warning that the antenna is not matched. Then it restores your mode and power.

It never changes bands or tunes while you're transmitting.

**Retune within a band:** the ATU keeps tuning settings for different parts of each
band, and the program sends every frequency change to the amp so the ATU can recall
them. Where the ATU has never been tuned, though, the match can be poor (one end of
80m versus the other, for example). So the program also tunes when you move more
than 50 kHz (`--retune-khz`) from every spot it has tuned on that band since it
started. Going back near a spot it already tuned doesn't tune again. At startup it
assumes the amp is already tuned where the KX2 is.

**Garbled replies:** the amp can pick up noise on its serial line while it's
transmitting. After each tune the program sends a lone `;` to clear it before
asking for the result, and if a reply still contains unreadable characters it
clears and asks once more instead of showing them.

**60m low-power segment:** in 5351.5–5366.5 kHz (US limit 9.15 W ERP), the program
only tunes if the amp is in OFF (bypass) or QRP mode, which it reads with `HRRX;`.
If the amp is in PTT or COR, or doesn't answer, it won't tune there, and it warns
you when you land in that segment with the amp active. The four 60m channels
(100 W ERP) are tuned normally.

**SWR retune:** while the program runs, it keeps the amp's transmit reports on.
After each of your transmissions it reads the SWR. If the SWR was above 2.0:1, it
waits until you've been off the air for 3 seconds, then retunes. If the retune
doesn't bring the SWR below 2.0:1, it won't try again until you change frequency,
so it can't keep keying up over and over. It never retunes on `--no-tune` bands,
and it ignores reports from transmissions under 5 W peak. When you stop the
program, it puts the amp's report setting back the way it found it.

**Power limit:** with the HR-50, the KX2 must never be set above 1 W. The program
never sets more than `--max-power` (default 1 W). It also checks the KX2's power
setting through Flrig at startup and every 2 seconds, and turns it down to 1 W if
it's higher. It won't start if `--tune-power` is set above `--max-power`. The first frequency it
sees at startup only sets the band; add `--tune-now` if you want a tune then too.

## Shortcut

Add this line to `~/.zshrc` (Mac) or `~/.bashrc` (Ubuntu), using your port:

```bash
alias hr50='~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX'
```

Open a new Terminal window. Then `hr50`, `hr50 -v`, and so on will work.

## The window (GUI)

`hr50_gui.py` is a window for the same program. It uses `hr50_follow.py`, which
must be in the same folder, so it behaves exactly like the `hr50` command.
Always update the two files together.

**One-time setup:** the GUI needs Tkinter. On a Mac you installed it with
`brew install python-tk` (Ubuntu: `sudo apt install python3-tk`). Check that your
venv can use it:

```bash
~/hr50/venv/bin/python -c "import tkinter; print('Tkinter OK')"
```

**Start it:**

```bash
~/hr50/venv/bin/python ~/hr50/hr50_gui.py
```

For a shortcut, add this line to `~/.zshrc`:

```bash
alias hr50gui='~/hr50/venv/bin/python ~/hr50/hr50_gui.py'
```

The first time, the Settings window (⚙) opens. Pick the HR-50's port and check the
other values, then press **Save**. Settings are kept in `hr50_gui_settings.json`
next to the program, separate from your `hr50` alias. Then press **Start**.

**Radio name:** in Settings, enter the radio you're using (KX2, KX3, IC-705…). It's
used in the title bar, the power line and the log. The program works with any
radio Flrig supports, but check that the power the window shows matches the
radio's own display before relying on the power limit.

**What it shows:** the KX2's frequency and the amp's band; whether Flrig and the
HR-50 are connected (green dots); TX/RX; the KX2's power setting and limit; the
amp's keying mode, ATU state, temperature and supply voltage (read every 5 seconds
while you're receiving); the last tune result with power and SWR; the power and SWR
of your last transmission; and a log of everything it does, newest line at the top.

**Buttons:** the amp's current keying mode and ATU setting are shown in green.
Buttons that can't be used right now are grayed out: everything but Start and
⚙ (Settings) while stopped, and Tune now, Mode and ATU while the radio is
transmitting or tuning (the current mode and ATU then show in pale green).

**Layout:** 425 pixels wide, to match Flrig (change it under "Window width" in
Settings). The top row has one
Start/Stop button, ⚙ (Settings), the Log checkbox, the Flrig/rigctld and HR-50
connection dots, and TX/RX. The amp's temperature and supply voltage are at the
right of the Mode and ATU rows; the radio's power and limit are at the right of the
Tuning row. "Tune:" is the last tune (result, SWR, peak power, band, time) and
"TX:" is your last transmission. The frequency and band are in Arial 24 bold.

**Log:** the checkbox in the top row hides or shows the log; the window
shrinks when it's hidden, and it remembers your choice.

**Controls:** Start / Stop; **Tune now** (tunes at the current frequency; this
works on 30m too because you asked for it, but the 60m-segment rule still
applies); **Auto-tune** on or off; the amp's keying mode (OFF, PTT, COR, QRP) and
ATU (Bypass, Active); and "Show every command and reply" for the detailed log.
Mode and ATU changes are refused while you're transmitting.

Use either the window or the `hr50` command, not both at once: only one program
can use the amp's port. Closing the window stops it properly (unkeys and restores
the amp's report setting).

## Using Hamlib's rigctld instead of Flrig (not yet tested on a real radio)

The program can reach the radio through Hamlib's `rigctld` instead of Flrig. In the
window, choose **rigctld** as "Radio control program" in Settings; on the command
line, add `--rig-control rigctld` (and `--rigctld-host` / `--rigctld-port` if it
isn't on this computer at port 4532).

Start `rigctld` for your radio first, for example
`rigctld -m <model number> -r /dev/cu.usbserial-XXXX -s 38400`
(`rigctl -l` lists model numbers; use the radio's port and speed, not the amp's).
Only one program can use the radio's port, so your other software (logger,
WSJT-X, fldigi) should then connect through `rigctld` too, not Flrig.

**Check the power reading before relying on the 1 W limit.** Hamlib reports power
as a fraction of the radio's maximum, and the program converts it to watts with
Hamlib's own conversion, which depends on the radio's Hamlib driver. Make sure the
watts the program shows match the radio's display. Start with `--tune never`.

This has only been tested against a simulated `rigctld`.

## Setting the amp's keying mode and ATU

```bash
hr50 --amp-mode cor --atu active --set-only
```

sets them, reads them back to confirm, and exits. Without `--set-only`, the
program sets them at startup and then runs normally. Keying modes: `off` (bypass),
`ptt`, `cor`, `qrp`. ATU: `bypass`, `active`. If the amp doesn't take a change,
the program says so.

## Reading the amp's settings

```bash
hr50 --ask HRMD,HRAT,HRRX
```

prints the amp's replies and exits without changing anything. Stop any other
`hr50` that's running first, since only one program should use the port at a time.
Only read-only commands are allowed: HRAT, HRBN, HRBR, HRKX, HRMD, HRRP, HRRX,
HRTP, HRTS, HRVT, and the Hardrock-500 commands HRST, HRAP, HRTT
(which may get no reply on an HR-50). Anything else is refused before it's sent.

## Options

| Option | What it does |
|---|---|
| `--list-ports` | List serial ports and exit |
| `--amp-mode cor` | Set the amp's keying mode at startup: `off`, `ptt`, `cor`, `qrp` |
| `--atu active` | Set the ATU at startup: `bypass` or `active` |
| `--set-only` | With `--amp-mode`/`--atu`: set them and exit |
| `--ask HRMD,HRAT` | Read settings from the amp, print the replies and exit (read-only) |
| `--port …` | The amp's serial port (required) |
| `-v` | Show every command and reply |
| `--tune never` | Switch bands only, never tune |
| `--tune always` | Tune after every frequency change, not just band changes |
| `--tune-method manual` | Arm the ATU and beep; you key the KX2 yourself |
| `--max-power 1` | Highest KX2 power allowed; the program turns the KX2 down if it's higher (default 1 W) |
| `--tune-power 0.5` | KX2 power while tuning (default 1 W, never more than `--max-power`) |
| `--swr-retune 2.0` | Retune when SWR after a transmission is above this (default 2.0; `0` turns it off) |
| `--swr-quiet 3` | Seconds off the air before an SWR retune (default 3) |
| `--swr-min-power 5` | Ignore SWR from transmissions under this many watts peak (default 5) |
| `--rig-name KX3` | Your radio's name, used in messages (default KX2) |
| `--rig-control rigctld` | Reach the radio through Hamlib's rigctld instead of Flrig (default `flrig`) |
| `--rigctld-host`, `--rigctld-port` | Where rigctld is (default 127.0.0.1, port 4532) |
| `--status-every 5` | Read the amp's mode, ATU, temperature and voltage this often (default 0 = off on the command line; the window uses 5) |
| `--power-check 2` | Seconds between power-limit checks (default 2) |
| `--tune-mode CW` | Mode used for the tuning carrier (default AM) |
| `--tune-seconds 3` | Time to stay keyed while tuning (default 3; the ATU typically tunes in under 1 s) |
| `--retune-khz 50` | Also tune after moving this far within a band from anywhere tuned this session (default 50; `0` turns it off) |
| `--no-tune 30m` | Never auto-tune on these bands (comma-separated, e.g. `30m,60m`; default `30m`; `none` tunes on every band); the amp still switches band |
| `--tune-now` | Also tune once at startup |
| `--baud 19200` | Amp's USB speed (default 9600) |
| `--startup-wait 3` | Wait after opening the port, in case the amp resets (default 2 s) |
| `--help` | Show all options |

## Hardrock-50 commands used

| Command | Meaning |
|---|---|
| `FA00007074000;` | The rig's frequency, in Hz |
| `HRBN7;` / `HRBN;` | Set / read band (0 = 6m … 5 = 20m, 7 = 40m … 10 = 160m) |
| `HRTU1;` | Arm the ATU to tune on the next transmission |
| `HRTU;` | Ask whether the ATU is still armed or tuning |
| `HRTS;` | Read the result of the last tune |
| `HRMD0;`–`HRMD3;` / `HRMD;` | Set / read keying mode: 0 = OFF, 1 = PTT, 2 = COR, 3 = QRP |
| `HRAT1;` / `HRAT2;` / `HRAT;` | ATU bypass / active / read |
| `HRRX;` | Read the amp's keying mode (reply like `RX,COR,40M,86F,13.7V`) |
| `HRRP;` / `HRRP1;` / `HRRP0;` | Read / turn on / turn off automatic transmit reports |
| `HRMX-P…-A…-S…-T…-K…-B…-V…-;` | Transmit report from the amp: peak power, average power, SWR×10, temperature, keying mode, band, supply voltage |

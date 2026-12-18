# hr50_follow (version 0.3.8, beta)

Makes a HobbyPCB Hardrock-50 follow the radio that Flrig (or Hamlib's `rigctld`)
controls: an Elecraft KX2 here, or any radio they support. When you change bands,
it switches the amp to the new band and can tune its ATU. A window (`hr50_gui.py`)
shows the frequency and the amp's status, with buttons for the amp's mode,
ATU and tuning.

The program talks only to the radio-control program on this computer (Flrig at
127.0.0.1:12345, or `rigctld` at port 4532) and to the amp's USB serial port. It
doesn't reach the internet, run other programs, or write files other than the
window's settings. Its only add-on library is pyserial. The version number is
printed when it starts.

This is beta software. Watch the radio and amp while you use it.

## Tested with

- Elecraft KX2 (firmware MCU 3.02, DSP 1.52) and a HobbyPCB Hardrock-50 with ATU,
  amp USB at 19200 baud
- macOS with Homebrew Python 3 and python-tk
- Flrig 2.0.12.5, and Hamlib `rigctld` 4.7.2
- Mostly data modes (Winlink with VARA, which keys the radio through Hamlib and Flrig)

Known issue, not caused by this program: Flrig 2.0.12.5's KX2 driver can freeze
for about 5 seconds when a transmit request arrives at the same moment as its own
background poll, leaving the radio in transmit for that time. It has been seen
with this program not running.

## What it does

- **Follows the radio.** When the frequency has been still for the settle time,
  it sends the frequency to the amp (`FA…;`) so the ATU can recall its saved
  setting for that part of the band, and switches band (`HRBN…;`) when the band
  changes.
- **Tunes on a band change** (optional, on by default). It saves the radio's mode
  and power, switches to AM at 1 W, arms the ATU (`HRTU1;`), keys for the tune time
  (default 3 s), then restores your mode and power and reports the result. It
  doesn't tune automatically:
  - on bands listed under "Never auto-tune on" (default 30m),
  - while the radio is in a data mode (DATA, PKT, DIG), so it can't key up in the
    middle of a Winlink or other data session. "Auto-tune in data modes" in
    Settings (`--tune-in-data`) allows it,
  - when you first start the program (add `--tune-now` if you want that),
  - when you move within a band. The ATU recalls its saved settings by itself;
    press **Tune now** for a spot it hasn't been tuned on.
- **Reports tune results honestly.** After a tune it shows the SWR and output
  power. If the SWR is above 2.0:1 it says "NOT matched" (the window shows "No
  match"), even if the amp says "Tuned OK". If the amp never went into transmit
  during the tune (it keeps answering questions, which a transmitting HR-50
  doesn't), it says "NOT tuned" in red, instead of repeating the amp's last, older
  result.
- **Shows the amp's status:** keying mode, ATU, temperature and supply voltage,
  read at Start, after each tune and after you change the mode or ATU. Optionally
  also every so often (Settings → Amplifier → "Read status every", e.g. 60 s;
  `--status-every 60`): before each of those reads it asks the radio-control
  program whether the radio is transmitting, and skips the read if it is. Off by
  default; if the radio keys up in the split second after that check, one question
  can still reach the amp while it transmits, so keep the interval long.
- **Limits the radio's power** to 1 W (`--max-power`). It never sets more, checks
  the power every 2 seconds, and turns the radio down if it finds more.
- **Runs Flrig buttons** at Start and Stop, if you set them (for example, your
  "HR-50 on" and "barefoot" buttons).
- **Sets the amp at Start and Stop.** In the window, by default: COR with the ATU
  active at Start, and OFF with the ATU bypassed at Stop (see below).
- **Respects the 60m low-power segment.** In 5351.5–5366.5 kHz (US limit 9.15 W
  ERP) it only tunes with the amp in OFF (bypass) or QRP, and warns you when you
  land there with the amp active.

## Before you start

- Flrig running and connected to the radio, with its XML-RPC server on (default
  port 12345). In Flrig's Poll settings, leave **power** polling on, or the 1 W
  limit can't see changes made at the radio.
- The Hardrock-50 turned on. Its USB port only works while the amp is powered.
- Two USB cables: one to the radio (for Flrig) and one to the Hardrock-50.

## Setup on a Mac with Homebrew

1. `brew install python python-tk`
2. `mkdir ~/hr50` and put `hr50_follow.py`, `hr50_gui.py` and this README in it.
3. `python3 -m venv ~/hr50/venv`
4. `~/hr50/venv/bin/pip install pyserial`

## Setup on Ubuntu

1. `sudo apt install python3-venv python3-tk`
2. `sudo usermod -aG dialout $USER`, then log out and back in.
3. Steps 2–4 from the Mac list.

## Find the amp's port

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --list-ports
```

The radio's cable is a serial port too, so make sure you pick the amp's: unplug the
amp's USB cable, list the ports again, and see which one disappeared. On a Mac, use
the `/dev/cu.…` name. On Ubuntu, use the `/dev/serial/by-id/…` name.

## The window

```bash
~/hr50/venv/bin/python ~/hr50/hr50_gui.py
```

The first time, Settings (⚙) opens. Pick the amp's port, check the other values,
and press **Save**. Then press **Start**. Settings are kept in
`hr50_gui_settings.json` next to the program.

- **Top row:** Start/Stop, ⚙ Settings, the Log checkbox, and green dots when Flrig
  (or `rigctld`) and the HR-50 are connected.
- **Frequency**, in Arial 24 bold.
- **Amplifier:** Mode (OFF, PTT, COR, QRP) and ATU (Bypass, Active) buttons,
  temperature and supply voltage. The active setting is green.
- **Tuning:** Tune now, the Auto-tune checkbox (off means no automatic tunes at
  all), the radio's power and limit, and the last tune's result, SWR, power, band
  and time.
- **Log** (optional), newest line at the top. "Show every command and reply" adds
  the amp's traffic.

Buttons that can't be used right now are grayed out: everything but Start and
Settings while stopped, and Tune now, Mode and ATU while tuning. The window is 425
pixels wide (Settings → "Window width"), opens where you last left it, and
remembers whether the log is shown.

For a shortcut, add to `~/.zshrc`:

```bash
alias hr50gui='~/hr50/venv/bin/python ~/hr50/hr50_gui.py'
```

**Settings** are grouped: Radio (name, Flrig or rigctld and where it is, poll and
settle times, Flrig buttons), Amplifier (port, baud rate, status reads, the
amp's mode and ATU at Start and Stop), Power (limit,
tune power), Tuning (auto-tune, data modes, bands never auto-tuned, tune mode and
time) and Window (width).

## No SWR interlock

An automatic "shut off transmitting if the SWR stays high" would need the antenna
SWR while the amp is transmitting. The HR-50 gives that only through its automatic
transmit reports (which arrive at the end of each transmission, and made the amp
miss the start of transmissions) or by being asked while transmitting (it doesn't
answer, and frequent questions locked it up). The radio's own SWR reading measures
the connection to the amp's input, not the antenna. So the program doesn't try;
rely on the HR-50's own protection, and watch "Last Tune" (orange above 2.0:1, red
above 3:1).

## The command line

```bash
~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX
```

does the same as the window, without it. Press Ctrl+C to stop. A shortcut with your
settings, in `~/.zshrc`:

```bash
alias hr50='~/hr50/venv/bin/python ~/hr50/hr50_follow.py --port /dev/cu.usbserial-XXXX --baud 19200 --settle 0.5 --poll 0.2 --flrig-button-start 4 --flrig-button-stop 8'
```

Use the window or the command line, not both at once: only one program can use the
amp's port.

## Flrig buttons at Start and Stop

The program can run one of Flrig's own command buttons when it starts (before the
power check) and another when it stops (after making sure the radio is unkeyed),
exactly as if you clicked them. Buttons are numbered 1–24 as they appear in Flrig,
and 25–48 for the shifted ones. For example, with an "HR-50 on" button (KX2:
`MN023;MP001;MN255;PC001;`: internal ATU off, 1 W) as button 4 and a "barefoot"
button (`MN023;MP002;MN255;PC005;`) as button 8, set "Flrig button at Start" to 4
and "Flrig button at Stop" to 8 (command line:
`--flrig-button-start 4 --flrig-button-stop 8`). Both are 0 (none) by default.
Flrig only.

## The amp at Start and Stop

Your Stop button puts the radio back to 5 W, too much for the HR-50 if it's still
amplifying. So the amp's mode and ATU are set in this order:

- **Start:** the Start button (radio to 1 W), then the power check, then the amp
  (default in the window: COR, ATU active). The amp is set to COR or PTT only if
  the radio is at or below the power limit; otherwise you get a warning instead.
- **Stop:** the amp first (default in the window: OFF, ATU bypassed), then the
  Stop button. The program reads the mode back; if the amp didn't confirm OFF, it
  does NOT run the Stop button, and the radio stays at low power.

Each can be set to "leave alone" (Settings → Amplifier). On the command line:
`--amp-mode cor --atu active --stop-amp-mode off --stop-atu bypass` (none by
default). If the program crashes or the computer sleeps, nothing is set at Stop:
the amp stays as it was.

## Setting and reading the amp

```bash
hr50 --amp-mode cor --atu active --set-only
```

sets the keying mode (`off`, `ptt`, `cor`, `qrp`) and/or ATU (`bypass`, `active`),
reads them back to confirm, and exits. Without `--set-only`, they're set at Start
(after the Start button and power check) and the program runs normally.

```bash
hr50 --ask HRMD,HRAT,HRRX
```

prints the amp's replies and exits without changing anything. Only read-only
commands are allowed (HRAP, HRAT, HRBN, HRBR, HRKX, HRMD, HRRP, HRRX, HRST, HRTP,
HRTS, HRTT, HRVT; HRAP, HRST and HRTT are Hardrock-500 commands that an HR-50
doesn't answer). Stop any running `hr50` first.

## Using rigctld instead of Flrig

Tested with a KX2 (Hamlib model 2044) and Hamlib 4.7.2 on macOS.

1. `brew install hamlib`
2. Close Flrig and anything else using the radio's port.
3. `rigctl -l | grep -i kx2` gives the model number.
4. In its own Terminal window: `rigctld -m MODEL -r /dev/cu.usbserial-XXXX -s 38400 -t 4532`
   (the radio's port and speed, not the amp's). Add `-vvvv` to see what it does.
5. Check: `rigctl -m 2 -r localhost:4532 f` should print the frequency.
6. In Settings, set "Radio control program" to **rigctld** (command line:
   `--rig-control rigctld`).

Use `localhost`, not `127.0.0.1`: on macOS, rigctld may listen only on the IPv6
address, and then `127.0.0.1` gets no answer. The program's default is `localhost`.

Check that the power the program shows matches the radio before relying on the 1 W
limit: Hamlib reports power as a fraction of the radio's maximum, and the conversion
to watts depends on the radio's Hamlib driver. Flrig buttons don't work with
`rigctld`; set the radio's ATU and power yourself. Other programs (Winlink, a
logger) then need to connect through `rigctld` too.

## Things learned along the way

- **The amp's automatic transmit reports stay off.** With them on (`HRRP1`), the
  HR-50 missed the start of transmissions in COR mode (VARA transmitted into
  nothing, and the first dit of a CW ID was lost). The program sends "reports off"
  at Start without asking first (so it works even if the amp doesn't answer),
  switches them on only while a tune runs (for its SWR and power), turns them off
  after every tune, even one that failed, and turns them off at once if a report
  ever arrives outside a tune.
- **The program doesn't question the amp during operation.** In a test that asked
  the amp something three times a second, the HR-50 locked up in transmit until it
  was power-cycled.
- **The program asks Flrig about PTT only right before switching bands or tuning.**
  Frequency and power are answered by Flrig from memory, but PTT questions make it
  talk to the radio and can collide with its own polling. With the KX2, Flrig's
  power poll has a race (`OM;` read outside its serial lock) that can stall Flrig
  for 5 seconds and delay another program's unkey.
- **Keyed in DATA, the radio puts out no RF,** so the amp never tunes and stays
  armed; an armed HR-50 then tunes on the next transmission, whatever sends it
  (e.g. VARA on the antenna). So a tune waits 1.5 s after the mode change before
  keying; if the amp still sees no RF, the program unkeys, sets the mode again and
  retries once. After every tune, even one that failed because Flrig timed out,
  it asks the amp whether it's still armed and warns you if it is.
- **If Flrig stalls,** the program waits up to 6 seconds, says once that Flrig isn't
  answering, never repeats an interrupted tune, and for 20 seconds after a tune
  checks that the radio went back to its previous mode.
- **The amp can say "Tuned OK" at 9.9:1, and repeats an old result if a tune
  never happened,** which is why the program checks the SWR and whether the amp
  actually transmitted.

## Options

| Option | What it does |
|---|---|
| `--list-ports` | List serial ports and exit |
| `--port …` | The amp's serial port (required) |
| `--baud 19200` | Amp's USB speed (default 9600) |
| `--rig-control rigctld` | Use Hamlib's rigctld instead of Flrig (default `flrig`) |
| `--flrig-host`, `--flrig-port` | Where Flrig is (default 127.0.0.1, port 12345) |
| `--rigctld-host`, `--rigctld-port` | Where rigctld is (default localhost, port 4532) |
| `--settle 0.5` | Seconds the frequency must be still before acting (default 1.5) |
| `--poll 0.2` | Seconds between frequency checks (default 0.5) |
| `--tune never` | No automatic tunes (default `band`: tune on a band change) |
| `--tune-now` | Also tune once at startup |
| `--no-tune 30m` | Never auto-tune on these bands (comma-separated; default `30m`; `none` for all bands) |
| `--tune-in-data` | Allow automatic tunes in data modes (off by default) |
| `--tune-mode CW` | Mode for the tuning carrier (default AM) |
| `--tune-power 1` | Radio power while tuning (default 1 W, never above `--max-power`) |
| `--tune-seconds 3` | How long to stay keyed while tuning (default 3) |
| `--max-power 1` | Highest radio power allowed; turned down if higher (default 1 W) |
| `--status-every 60` | Also read the amp's status this often, skipping reads while transmitting (default 0 = off) |
| `--power-check 2` | Seconds between power checks (default 2) |
| `--flrig-button-start 4` | Flrig button to run at startup (0 = none) |
| `--flrig-button-stop 8` | Flrig button to run when stopping, after unkeying (0 = none) |
| `--amp-mode cor` | Set the amp's keying mode at Start, after the Start button: `off`, `ptt`, `cor`, `qrp` |
| `--atu active` | Set the ATU at Start: `bypass` or `active` |
| `--stop-amp-mode off` | Set the amp's keying mode at Stop, before the Stop button |
| `--stop-atu bypass` | Set the ATU at Stop |
| `--set-only` | With `--amp-mode`/`--atu`: set them and exit |
| `--ask HRMD,HRAT` | Read settings from the amp, print the replies and exit (read-only) |
| `--rig-name KX3` | Your radio's name, used in messages (default KX2) |
| `--startup-wait 2` | Wait after opening the amp's port, in case it resets (default 2 s) |
| `-v` | Show every command and reply |
| `--help` | Show all options |

## Hardrock-50 commands used

| Command | Meaning |
|---|---|
| `FA00007074000;` | The radio's frequency, in Hz |
| `HRBN7;` / `HRBN;` | Set / read band (0 = 6m … 5 = 20m, 6 = 30m, 7 = 40m, 8 = 60m, 9 = 80m, 10 = 160m) |
| `HRTU1;` | Arm the ATU to tune on the next transmission |
| `HRTS;` | Result of the last tune |
| `HRRP0;` / `HRRP1;` | Turn off / on automatic transmit reports (on only during tunes) |
| `HRMX-P…-A…-S…-T…-K…-B…-V…-;` | Transmit report: peak power, average power, SWR×10, temperature, keying mode, band, voltage |
| `HRRX;` | Status: keying mode, band, temperature, voltage (reply like `RX,COR,40M, 84F,13.7V`) |
| `HRMD0;`–`HRMD3;` / `HRMD;` | Set / read keying mode: 0 = OFF, 1 = PTT, 2 = COR, 3 = QRP |
| `HRAT1;` / `HRAT2;` / `HRAT;` | ATU bypass / active / read |
| `;` | Clears half-received characters in the amp (sent after tunes) |

## Uninstall

Delete the `hr50` folder in your home folder, and remove the `hr50` and `hr50gui`
alias lines from `~/.zshrc` (Mac) or `~/.bashrc` (Ubuntu).

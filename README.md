# Stentor (version 0.8.1, beta)

*Named for Stentor, the herald in Homer's Iliad whose voice was as loud as fifty
men: the radio's voice, made louder by the Hardrock-50.*

> **Vibe-coded.** Stentor was written by an AI assistant (Anthropic's Claude) in
> conversation with its author, who described what he wanted, ran each version
> on his radio and amp, and sent back the logs. He didn't write or review the
> code line by line. It has been tested a lot (see Tested with), but read it
> with that in mind.
>
> **Use at your own risk.** Stentor controls a transmitter and an amplifier. Its
> power limit, its amp-mode checks and every other safeguard are software, and
> software can fail: watch your radio, amp and antenna while you use it. It has
> been tested with one Elecraft KX2 and one HobbyPCB Hardrock-50 only. The author
> accepts no responsibility for any damage, loss, interference, rule violation
> or anything else that happens when using this software. It is provided as is,
> without any warranty; see the GNU General Public License, version 3
> (`LICENSE`), sections 15 and 16.
>
> **A personal tool, shared as is.** Stentor was written for the author's own
> station. Feature requests will be considered, but don't assume any feature
> will be added.

Makes a HobbyPCB Hardrock-50 follow an Elecraft KX2 (or another radio Hamlib
supports) through Hamlib's `rigctld`; no Flrig is needed. The program starts
`rigctld` for the radio, switches the amp to the new band when you change bands,
and can tune the amp's ATU. A window (`stentor_gui.py`) shows the frequency, the
radio's mode and filter (both changeable from dropdowns) and the amp's status,
with buttons for the amp's mode, ATU and tuning.

- **It runs `rigctld` for you,** starting it at Start and stopping it at Stop.
  If a `rigctld` is already running on the port, it uses that one and leaves it
  running.
- **Your own radio commands at Start and Stop.** By default (in the window):
  `MN023;MP001;MN255;PC010;` at Start (KX2 internal ATU off, 1 W) and
  `MN023;MP002;MN255;PC050;` at Stop (ATU on, 5 W).
- **Winlink, VARA and other programs connect to the same `rigctld`** (see below).

The program talks only to `rigctld` on this computer (127.0.0.1) and to the
amp's USB serial port. It doesn't reach the internet or write files other than
the window's settings. Its only add-on library is pyserial.

This is beta software. Watch the radio and amp while you use it. What changed
in each version is in `CHANGELOG.md`.

## Tested with

An Elecraft KX2 and a HobbyPCB Hardrock-50, through Hamlib 4.7.2 on macOS
(Homebrew), 80m to 10m. Tested on the radio: Start and Stop, band following,
HR-50 tunes, the power limit on each band, mode and filter, the radio buttons
(VFO A/B, A/B, Split, ATT, PRE, NB, PTT), your own buttons including HR50 On and
HR50 Off, Tune KX2, and the amp's Last Tune and Last TX. There is also an
automated test suite (see Tests) built from that radio's and amp's replies.

**Not yet tested on the radio:**

- The radio's power and transmit readings (Radio section's Last TX) during a
  long carrier: once, a long key-down showed only 1-2 seconds of transmit and
  0 W.
- Last TX during a VARA or Winlink session.
- The double-click app made by `make_app.sh`, on macOS and on Linux.
- Linux (Ubuntu) in general, and any radio other than the KX2.

**Check on the radio the first time:** after Start, the KX2 should show its
internal ATU off and 1 W; after Stop, ATU on and 5 W. The program sends these
with rigctld's raw-command feature (`W`), and doesn't take its word for it: it
checks the power through
normal Hamlib commands afterwards, and sets the amp to COR only once the power
reads at or below the limit.

## What it does

- **Start, in this order:** starts `rigctld`; sends your Start commands to the
  radio; checks the power and turns it down to the limit if needed; then sets
  the amp to COR with the ATU active (in the window, by default). The amp is set
  to COR or PTT only if the radio is at or below the power limit.
- **Follows the radio.** When the frequency has been still for the settle time,
  it sends the amp the frequency and, on a band change, the band.
- **Tunes on a band change:** AM at 1 W, the amp armed with `HRTU1;`, keyed for
  up to 3 seconds, then the radio's mode and power put back. Not on 30m, not in
  data modes, and not on the first frequency at Start. **Tune now** tunes on
  demand.
- **Reports tune results honestly:** SWR and output power after a tune, "NOT
  matched" above 2.0:1, and "NOT tuned" if the amp never went into transmit. If
  the amp is left armed, it warns you.
- **Radio mode and filter from the window.** The mode list is the radio's own,
  as Hamlib reports it. Filter widths: 10–100 Hz in steps of 10, 150–900 in
  steps of 50, then every 100 Hz up to 4000 (Settings → "Widest filter
  offered"). Changing the mode leaves the filter to the radio, which remembers
  one per mode; if the radio can't do a width, it picks the nearest one it can
  and the window shows that. Changes made on the radio itself show up within a
  second. A tune puts back the mode and filter it found.
- **Transmissions Stentor didn't key:** with Last TX on, a transmit report the
  amp sends when Stentor hasn't keyed the radio is logged as "Amp reported a
  transmission Stentor didn't key", with how long ago Stentor last unkeyed it.
- **Last TX (optional, off by default):** power and SWR after every
  transmission, from the amp's automatic transmit reports (Settings → Amplifier
  → "Amp transmit reports", or `--tx-reports`). In earlier testing the HR-50
  was seen to miss the start of transmissions in COR mode with the reports on,
  but misses also happened with them off, so the reports may not have been the
  cause. If you turn them on, watch for missed transmissions; if any
  come back, turn them off again. With them off, the reports are on only during
  tunes, as before.
- **Radio buttons:** VFO A, VFO B, A/B (swap), Split, ATT, PRE, NB and PTT,
  green when on (PTT red while keyed), read back from the radio every 5 seconds
  so changes made on the radio show too. PTT keys the radio only at or below the
  power limit; while it's keyed, everything else is grayed out. A/B uses the
  radio's own FA/FB commands (Elecraft and Kenwood), since Hamlib has no A/B swap
  for the KX2.
- **Your own buttons:** eight, each with a label, radio commands and an **Amp** setting, set with **Edit buttons…**. They start
  as HR50 On, HR50 Off, DATA and CW, with four empty. None of them work while
  tuning or transmitting.
  - **Amp –** (DATA, CW): sends the commands, then turns the radio back down to
    the limit if they set it higher (unless the amp is bypassed).
  - **Amp On** (HR50 On): sends the commands, brings the radio to the limit, and
    only then sets the amp to COR (PTT if that's your Start mode) and the ATU
    active. If the power can't be confirmed, the amp is left alone.
  - **Amp Off** (HR50 Off): sets the amp to OFF and the ATU to bypass first; only
    if the amp confirms OFF are the commands sent (HR50 Off's sets 5 W), and the
    radio is then left at that power.
- **Keeps the radio at or below 1 W** (`--max-power`), checking every 2 seconds,
  whenever the amp may amplify. Only while the amp is known to be OFF (bypassed)
  is there no limit; then Stentor asks the amp its mode every 5 seconds, and if
  it isn't OFF any more (or doesn't answer), the limit is back at once. The amp's
  PTT and COR buttons turn the radio down to the limit before switching.
- **Tune now (HR-50)** is grayed out, and auto-tune skipped, while the amp is
  OFF or its ATU is in bypass: the HR-50 only tunes when it goes into transmit,
  which it doesn't in OFF (seen on the radio: the tune failed and left the amp
  armed for the next transmission).
- **A tune where no power reached the amp** (its report says 0 W, e.g. on a
  band with no antenna) is shown as NOT tuned with a warning, not as the amp's
  "Timed Out" alone. Add such bands to "Never auto-tune on".
- **Tune KX2** starts the radio's own ATU tune (Hamlib's `G TUNE`). It works only
  while the amp is OFF (e.g. after HR50 Off), since the radio tunes at its own
  tune power, which Stentor doesn't hold to the limit. If the radio's ATU is set
  to bypass, it won't tune. The first transmission within 10 seconds of the
  press is its tune; anything after that is yours (Last TX). For those 10
  seconds Stentor checks 4 times a second, since a KX2 tune with a stored match
  can be over in under a second.
- **60m:** in 5351.5–5366.5 kHz the HR-50 won't tune unless the amp is in QRP.
- **Stop, in this order:** unkeys the radio; sets the amp to OFF with the ATU
  bypassed (in the window, by default); sends your Stop commands (5 W) only if
  the amp confirmed OFF; then stops `rigctld`. Closing the window or pressing
  Ctrl-C in Terminal does the same.

## Before you start

- **Close Flrig, or any other program using the radio's serial port.** Only one
  program can use it at a time, and `rigctld` needs it.
- **Install Hamlib:** `brew install hamlib` (Mac) or
  `sudo apt install libhamlib-utils` (Ubuntu). Check with `rigctld --version`.
- **Python 3.8 or newer with Tkinter and pyserial.** On a Mac with Homebrew:
  `brew install python python-tk`; on Ubuntu: `sudo apt install python3-tk
  python3-venv`. Then make a Python environment for Stentor with pyserial in it:
  ```bash
  python3 -m venv ~/stentor/venv && ~/stentor/venv/bin/pip install pyserial
  ```

## Setup

1. Make a folder and put `stentor.py`, `stentor_gui.py`, `make_app.sh`,
   `stentor_icon.png`, this README and the `tests` folder in it:
   ```bash
   mkdir -p ~/stentor
   ```
2. Start the window:
   ```bash
   ~/stentor/venv/bin/python ~/stentor/stentor_gui.py
   ```
3. The first time, Settings (⚙) opens. Pick the **HR-50 serial port** and the
   **radio serial port** (two different ports), check the radio's baud rate
   (38400 unless your KX2's RS232 menu says otherwise), and press **Save**.
4. Press **Start**.

### Double-click to start

```bash
cd ~/stentor && chmod +x make_app.sh && ./make_app.sh
```

- **macOS:** makes `~/Applications/Stentor.app` with the horn icon. Open it from
  Launchpad, Spotlight or `~/Applications`, and drag it to the Dock to keep it
  there. Its errors go to `~/Library/Logs/Stentor.log`. While it runs, the Dock may
  show a second icon for Python (the window is Python's): that's normal.
- **Linux:** adds Stentor to the applications menu
  (`~/.local/share/applications/stentor.desktop`). The serial ports need your
  user in the `dialout` group (`sudo usermod -aG dialout $USER`, then log out
  and in).

The script uses `venv/bin/python` in the Stentor folder if it's there, else `python3`; for
another, give it: `./make_app.sh /path/to/python`. It bakes in the folder and
Python paths, so run it again if either moves. It changes nothing else.

Or, for a Terminal shortcut, add to `~/.zshrc`:

```bash
alias stentor='~/stentor/venv/bin/python ~/stentor/stentor_gui.py'
```

Settings are kept in `stentor_settings.json` next to the program.

## Finding the ports

```bash
~/stentor/venv/bin/python ~/stentor/stentor.py --list-ports
```

The amp is the one you already use (e.g. `/dev/cu.usbserial-DO019R5Y`); the KX2
is the other (e.g. `/dev/cu.usbserial-833110`). Not sure? Unplug one USB cable,
press Refresh in Settings, and see which port disappears.

## rigctld on its own

The **Start rigctld** button in the window's top row starts `rigctld` without the
amp following, e.g. for Winlink with the amp out of line. It turns green, and
reads **Stop rigctld**, while it runs.

- **Start** (the main button) uses that `rigctld` if it's running, and leaves it
  running at Stop. If none is running, Start starts its own and stops it again
  at Stop.
- The rigctld button is grayed out while the program is running (use Stop
  first), and shows **rigctld (other)** if a `rigctld` that the window didn't
  start is answering, e.g. one you started in Terminal.
- Closing the window stops the `rigctld` it started, unless "Leave rigctld
  running at Stop" is **yes**.

## Winlink, VARA and other programs

While the program is running, `rigctld` listens on 127.0.0.1, port 4532. Set the
other programs to Hamlib's **NET rigctl** (model 2) at `127.0.0.1:4532`.

- **Start this program first**, so `rigctld` is running when they connect.
- **At Stop the program stops the `rigctld` it started,** and the other programs
  lose the radio. To keep it running, either start it with the rigctld button
  first, or set Settings → rigctld → "Leave rigctld running at Stop" to **yes**
  (`--leave-rigctld`). Then the window starts `rigctld` as its own, and the
  rigctld button can stop it later.
- `rigctld` is started with `-T 127.0.0.1`, so both `127.0.0.1` and `localhost`
  work.

## The window

- **Top row:** Start/Stop, ⚙ Settings, the Log checkbox, Start/Stop rigctld, and
  green dots when `rigctld` and the HR-50 are connected.
- **Frequency**, in Arial 24 bold.
- **Radio** on the left and **Amplifier** with **Amp tuning** under it on the right,
  the same width.
  - **Radio:** Mode and Filter (Hz) dropdowns (grayed out while stopped or
    tuning), the radio's power and limit, **Tune KX2**, the radio's **Last Tune**
    and **Last TX** (its own power and SWR meters, read once a second while it
    transmits; orange above 2:1, red above 3:1), the radio buttons, your own
    buttons and **Edit buttons…**. A short transmission (under a second) can be
    missed.
  - **Amplifier:** Mode (OFF, PTT, COR, QRP) and ATU (Bypass, Active) buttons,
    with the amp's temperature and supply voltage under them. The active setting
    is green.
  - **Tuning:** Tune now, the Auto-tune checkbox, the last tune's result, SWR,
    power, band and time, and Last TX (SWR, power, band and time of the last
    transmission, when the reports are on). SWR above 2.0:1 shows orange, above
    3:1 red.
- **Log** (optional), newest line at the top. "Show every command and reply"
  adds the amp's and `rigctld`'s traffic; "Show rigctld output" shows what
  `rigctld` itself prints (in light blue). How much it prints is Settings → rigctld →
  "rigctld log detail" (0 = its normal output, 5 = everything, for a Hamlib bug
  report); it applies to a `rigctld` this program starts.
  The log is read-only. Cmd+A (Ctrl+A on Linux) selects it all and Cmd+C copies;
  **Copy all** copies the whole log in one go. New lines wait while you hold the
  mouse button to select, and the view doesn't jump while something is selected.

The window is 730 pixels wide by default; Settings → Window takes 640–730.

**Settings** are in two columns: Radio (name, port, baud rate,
Hamlib model, commands at Start and Stop, widest filter offered, poll and settle
times) and rigctld (port, leave running at Stop, log detail, path) on the left; Amplifier (port,
baud rate, power limit, mode and ATU at Start and Stop, transmit reports, status
reads), Tuning (auto-tune, data modes, bands never auto-tuned, tune mode, power
and time) and Window (width) on the right.

## The command line

```bash
~/stentor/venv/bin/python ~/stentor/stentor.py \
  --port /dev/cu.usbserial-DO019R5Y --baud 19200 \
  --radio-port /dev/cu.usbserial-833110 \
  --radio-start-cmd 'MN023;MP001;MN255;PC010;' \
  --radio-stop-cmd 'MN023;MP002;MN255;PC050;' \
  --amp-mode cor --atu active --stop-amp-mode off --stop-atu bypass
```

Ctrl-C stops it, running the Stop steps first. `--ask` and `--set-only` set the
amp's mode and ATU and exit (they don't start `rigctld`).

## No SWR interlock

The program doesn't watch SWR during your transmissions: it would have to
question the amp while it transmits, which locked the HR-50 up in testing. Rely
on the HR-50's own protection.

## Notes on the KX2, Hamlib 4.7.2 and the HR-50

Found while testing, and handled by Stentor. They may help anyone else using
these together.

**The KX2 through Hamlib**

- **Power has two scales, and one of them changes with the band.** Hamlib's
  `l`/`L RFPOWER` and `\power2mW` agree: 15 W full scale on 80m, 40m and 20m,
  12 W on 160m, 17m, 15m, 12m and 10m (PC010, 1.0 W, reads as level 0.0667 on
  20m). `\mW2power` uses yet another scale and isn't used. Stentor looks the
  scale up per mode and band, with a fresh frequency, rounds down when setting,
  and reads every setting back; if the radio ends up above what was asked, it
  says so and doesn't key. A scale from the wrong band would read 1.2 W as
  0.96 W, under a 1 W limit.
- **`PC` is in tenths of a watt.** Hamlib puts the KX2 in Elecraft's extended
  mode (`K22;`) when it opens the radio, so `PC010;` is 1.0 W and `PC050;` is
  5.0 W. (In the radio's normal mode `PC001;` is 1 W.)
- **Hamlib's NB read fails** (`u NB` gives RPRT -8; the radio answers `NB00;`,
  two digits). Each failed read flickered the KX2's TX LED, with no RF. Stentor
  uses the radio's own `NB;` / `NB1;` / `NB0;` on Elecraft radios, and any other
  control the radio won't report is read once, logged, grayed out and left
  alone.
- **ATT and PRE take only the values Hamlib lists** (dump_caps "Attenuator:"
  10 dB and "Preamp:" 1 dB on the KX2); anything else is refused (RPRT -1).
- **Hamlib has no A/B swap for the KX2,** so the A/B button uses the radio's own
  `FA`/`FB` commands.
- **Raw commands go through rigctld's `W` (send_cmd_rx), not `w`.** `w` waits for
  an end of line, which Elecraft replies never have, so it always timed out.
  `W … ;` stops at the radio's `;`. rigctld may send that reply without the
  `RPRT` line its other answers end with, so Stentor takes the reply as soon as
  it arrives and drops the connection after each raw command. Commands with no
  reply get `ID;` added, so the radio always answers.
- **The KX2's own ATU tune** is Hamlib's `G TUNE`. It tunes at the radio's tune
  power, not the power setting.
- **Hamlib's "passband" is the filter width.** Stentor sets the mode with
  passband `-1` ("no change"), so the radio keeps its own width for each mode.

**rigctld**

- **DTR and RTS are held off** (`-C dtr_state=OFF,rts_state=OFF`). Opening a
  serial port on macOS or Linux turns them on, and the KX2 can treat them as PTT
  or a CW key (menu PTT-KEY). `--dtr-rts leave` leaves them as the port opens.
- **On macOS, `rigctld` without `-T 127.0.0.1` may listen only on IPv6,** so
  `127.0.0.1` gets no answer. Stentor always starts it with `-T 127.0.0.1`.
- **Ctrl-C in Terminal goes to every program started from it.** `rigctld` is
  started in its own session, so it keeps running until Stentor has unkeyed the
  radio and sent its Stop settings, and only then is stopped.

**The Hardrock-50**

- **It can't tune while it's OFF:** it never goes into transmit, and is left
  armed to tune on the next transmission. Tune now is grayed out while the amp
  or its ATU is bypassed.
- **A tune with no power reaching the amp** (e.g. on a band with no antenna)
  reports "Timed Out" and 0 W; Stentor shows it as NOT tuned.
- **Keyed in DATA, the radio puts out no RF,** so the amp never tunes and stays
  armed. A tune waits after the mode change, retries once if the amp sees no RF,
  and warns you if the amp is left armed.
- **Don't question it while it transmits.** Frequent questions during transmit
  locked the HR-50 up until it was power-cycled, so Stentor doesn't.
- **Its automatic transmit reports are off by default** except during tunes;
  with them on, it was seen in earlier testing to miss the start of
  transmissions in COR mode. Last TX turns them on for the whole session.
- **If something on the amp stops responding** (e.g. the ATU setting is accepted
  but not acted on), power-cycle the amp.

## Options

| Option | What it does |
|---|---|
| `--port` | HR-50 serial port (required) |
| `--baud` | HR-50 baud rate (default 9600; the window uses 19200) |
| `--startup-wait` | Seconds to wait after opening the amp's port (default 2) |
| `--radio-port` | The radio's serial port (needed unless `rigctld` is already running) |
| `--radio-model` | Hamlib model number (default 2044 = KX2; `rigctl -l` lists them) |
| `--radio-baud` | The radio's baud rate (default 38400) |
| `--rigctld-port` | Port `rigctld` listens on (default 4532) |
| `--rigctld-host` | Where `rigctld` is (default 127.0.0.1; only started on this computer) |
| `--dtr-rts` | DTR and RTS on the radio's port for a rigctld Stentor starts: `off` (default) or `leave` |
| `--rigctld-path` | Full path of `rigctld`, if it isn't found automatically |
| `--rigctld-verbose` | How much `rigctld` itself reports, 0–5 (default 0) |
| `--leave-rigctld` | Leave the `rigctld` this program started running at Stop |
| `--radio-start-cmd` | Raw radio commands at Start, before the power check (no spaces) |
| `--radio-stop-cmd` | Raw radio commands at Stop; not sent if the amp didn't confirm `--stop-amp-mode` |
| `--amp-mode` | Amp keying mode at Start: `off`, `ptt`, `cor`, `qrp` |
| `--atu` | Amp ATU at Start: `bypass` or `active` |
| `--stop-amp-mode` | Amp keying mode at Stop, before the Stop commands |
| `--stop-atu` | Amp ATU at Stop |
| `--set-only` | With `--amp-mode`/`--atu`: set them and exit |
| `--ask` | Read amp settings, print them and exit (read-only commands only) |
| `--list-ports` | List serial ports and exit |
| `--poll` | Seconds between frequency polls (default 0.5) |
| `--mode-poll` | Seconds between mode and filter reads, for the window (default 2) |
| `--settle` | Frequency must be still this long before acting (default 1.5; the window uses 0.5) |
| `--tune` | `band` (default): tune on a band change; `never` |
| `--tune-now` | Also tune at Start |
| `--tune-mode` | Mode for the tuning carrier (default AM) |
| `--tune-power` | Radio power while tuning (default 1 W; never more than `--max-power`) |
| `--tune-seconds` | Time to stay keyed while tuning (default 3) |
| `--no-tune` | Bands never auto-tuned (default 30m; `none` for every band) |
| `--tx-reports` | Keep the amp's transmit reports on, for Last TX (off by default) |
| `--tune-in-data` | Allow automatic tunes in data modes |
| `--max-power` | Highest radio power with the amp (default 1 W) |
| `--power-check` | Seconds between power checks (default 2) |
| `--radio-tx-poll` | Seconds between PTT reads for the Radio section's Last TX and Last Tune (default 1; 0 = off) |
| `--controls-poll` | Seconds between reads of VFO, split, ATT, PRE, NB and PTT (default 5) |
| `--status-every` | Also read the amp's status this often (default 0 = off) |
| `--rig-name` | Radio name in messages (default KX2) |
| `-v`, `--verbose` | Show every command and reply, including `rigctld`'s own output |

## Hardrock-50 commands used

| Command | Meaning |
|---|---|
| `FA00007074000;` | The radio's frequency, in Hz |
| `HRBN7;` / `HRBN;` | Set / read band (0 = 6m … 5 = 20m, 6 = 30m, 7 = 40m, 8 = 60m, 9 = 80m, 10 = 160m) |
| `HRTU1;` / `HRTU;` | Arm the ATU to tune on the next transmission / read whether it's armed |
| `HRTS;` | Result of the last tune |
| `HRRP0;` / `HRRP1;` | Turn off / on automatic transmit reports (on only during tunes, unless Last TX is on) |
| `HRMX-P…-A…-S…-T…-K…-B…-V…-;` | Transmit report: peak power, average power, SWR×10, temperature, keying mode, band, voltage |
| `HRRX;` | Status: keying mode, band, temperature, voltage |
| `HRMD0;`–`HRMD3;` / `HRMD;` | Set / read keying mode: 0 = OFF, 1 = PTT, 2 = COR, 3 = QRP |
| `HRAT1;` / `HRAT2;` / `HRAT;` | ATU bypass / active / read |

## Tests

The `tests` folder holds an automated test suite: a simulated HR-50 on a
pseudo-terminal and a fake `rigctld` that answers like a KX2 through Hamlib
4.7.2 (its two power scales, `PC` in tenths of a watt, per-mode filter widths).
They run the program through Start and Stop, band following, tuning from DATA,
the no-RF retry and "still armed" warning, the 60m rule, mode and filter
changes, the radio buttons and your own buttons, the power limit and its scale on
each band, the amp's bypass, the transmit reports and Ctrl-C.

```bash
~/stentor/venv/bin/pip install pytest
cd ~/stentor && ~/stentor/venv/bin/python -m pytest -q tests
```

It takes about two and a half minutes, and needs no radio or amp. The
program's waits for real hardware run 4 times faster in the tests
(`STENTOR_TEST_SPEED=1` for full length).

## Uninstall

Delete the `stentor` folder, remove the `stentor` alias from `~/.zshrc` if you
added one, and delete
`~/Applications/Stentor.app` (macOS) or
`~/.local/share/applications/stentor.desktop` and
`~/.local/share/icons/stentor.png` (Linux).
Hamlib can be removed with `brew uninstall hamlib`.

## License

Copyright (C) 2026 the Stentor author.

Stentor is free software: you can redistribute it and/or modify it under the
terms of the GNU General Public License as published by the Free Software
Foundation, version 3 of the License, or (at your option) any later version.
It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY;
without even the implied warranty of MERCHANTABILITY or FITNESS FOR A
PARTICULAR PURPOSE. See `LICENSE` for the full text.

Hamlib, which Stentor runs as a separate program, is LGPL; pyserial is BSD.

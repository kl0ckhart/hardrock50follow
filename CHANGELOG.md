# Changelog

All versions were tested with an Elecraft KX2, a HobbyPCB Hardrock-50 and
Hamlib 4.7.2 on macOS unless noted.

## 0.8.1

- Tune KX2: a quick tune (under a second, e.g. with a stored match) is no longer
  missed. For 10 seconds after the press the radio is checked 4 times a second,
  and a transmission seen by any of Stentor's PTT reads counts. Seen on 40m and
  30m, where the tune left no Last Tune.

## 0.8.0

- Fewer questions to the radio while idle (about 48 every 10 seconds, down from
  59): one PTT read shared by Last TX and the button states, the frequency read
  once per pass, and the mode and filter read every 2 seconds instead of every
  second (`--mode-poll`). Checks that guard keying, band switches, tunes and the
  power limit still ask the radio fresh.
- Code cleanup: one place decides when the amp may amplify; buttons saved before
  0.7.0 are converted once when the settings load.
- README: the notes on the KX2, Hamlib and the HR-50 are written as current
  facts; history moved here. Flrig and the old program names are mentioned only
  where they help (no Flrig needed; close it before starting).
- GPL-3.0-or-later license, `.gitignore`, and notes that the program is
  vibe-coded and used at your own risk.
- Faster test suite.

## 0.7.x

- **0.7.5** A tune where the amp reports 0 W (e.g. no antenna for the band) shows
  as NOT tuned, with a warning. Tune KX2: only the first transmission within
  10 seconds counts as its tune.
- **0.7.4** The KX2's power scale is looked up per mode *and band* (Hamlib uses
  15 W full scale on 80m-20m and 12 W on 160m and 17m-10m). Before, a scale read
  on 15m could make 1.2 W on 20m read as 0.96 W, under the limit.
- **0.7.3** Layout fixes at narrow window widths; Last Tune / Last TX lines wrap.
- **0.7.2** Tune KX2 moved to the Radio section, with the radio's own Last Tune
  and Last TX (its power and SWR meters). `make_app.sh` makes a double-click app
  (macOS) or menu entry (Linux), with an icon.
- **0.7.1** Tune now is refused while the amp is OFF or its ATU is bypassed (the
  HR-50 can't tune then, and was left armed). New Tune KX2 button, allowed only
  with the amp OFF.
- **0.7.0** Your own buttons get an Amp setting. HR50 Off: amp and ATU to bypass
  first, then the commands, no power limit while bypassed. HR50 On: radio to the
  limit first, then the amp to COR and the ATU active. The amp's PTT and COR
  buttons turn the radio down first. Fixed a transmit report being lost when it
  arrived with the amp's reply to a question.

## 0.6.x

- **0.6.6** NB uses the radio's own `NB;` command on Elecraft radios.
- **0.6.5** ATT and PRE use the values Hamlib lists for the radio (PRE was
  refused before).
- **0.6.4** A control the radio won't report is read once and left alone. The
  failing NB read every 5 seconds was flickering the KX2's TX LED.
- **0.6.3** DTR and RTS held off on the radio's serial port.
- **0.6.2** Power converted on the scale Hamlib really uses for the KX2. Before,
  1 W read as 0.8 W and setting 1 W (tunes, the power limit) gave 1.25 W. Every
  power setting is now read back. A transmission the amp reports that Stentor
  didn't key is logged.
- **0.6.1** The log is read-only; Cmd+A / Copy all; new lines wait while you
  select.
- **0.6.0** Radio buttons (VFO A, VFO B, A/B, Split, ATT, PRE, NB, PTT) and eight
  of your own command buttons; the radio status panel was removed.

## 0.5.x and earlier

- **0.5.4** Raw radio commands through rigctld's `W` read the reply reliably
  (no more timeouts at Start and Stop).
- **0.5.x** Radio section next to the amp's, rigctld Start/Stop button and log,
  settings in one place.
- **0.4.1** Renamed Stentor (was `hr50rig`).
- **0.4.0** Cleanup: automated test suite, fewer radio questions, one settings
  normalizer.
- Earlier versions (`hr50rig`, and before that `hr50_follow`, which worked
  through Flrig) added band following, tuning from DATA with a no-RF retry, the
  1 W limit, Start/Stop commands, modes and filter widths, and Last TX.

# The Pi: hardware and provisioning

## Hardware

- **Raspberry Pi Zero 2 W** (4× Cortex-A53, 512 MB RAM) running Raspberry Pi OS Lite 64-bit (Trixie), 2.5 A power supply.
- **Vention USB external sound card** (black metal, C-Media chip). USB Audio Class, so no driver: Linux's `snd-usb-audio` handles it. It has **two 3-pole jacks: pink = mic, green = headphones**. ALSA calls it `Device`. Connected through a micro-USB OTG adapter.
- **Microphone:** anything with a **3-pole plug** goes straight into the pink jack. A **4-pole phone mic** (lavalier, EarPods) does not: in a 3-pole socket its mic contact touches ground and it records pure silence. It needs a headset splitter (one 4-pole socket → pink + green 3-pole plugs). A plain 4-to-3-pole reducer doesn't work either.
- **Relay:** an opto-isolated relay module that switches on 3.3 V logic, 5 V supply: VCC on physical pin 2, IN on GPIO26 (pin 37), GND on pin 39. For bench testing, an LED with a 330 Ω resistor works in its place.
- **Status LED:** LED + 330 Ω on GPIO14 (physical pin 8, GND on pin 6): a blink every 5 s for the first 30 s after the detector starts, then 1 every 30 s while it runs, and fast blinking while the dog barks. GPIO14 is also UART TX, so keep the serial port off.

## Provisioning

`just provision` builds the dashboard and runs the whole playbook against the host in `inventory.ini` (the `rpi` user, passwordless sudo). `just deploy` ships only the detector (`--tags app`). Extra arguments pass through: `just provision --check`, `just provision --tags audio`.

| Role | Does |
|---|---|
| `base` | apt upgrade, timezone + NTP, journald on disk capped at 50 MB, hardware watchdog, Tailscale installed |
| `audio` | the `bark_mic` ALSA device (48 → 16 kHz, shareable), mic gain, auto gain control off |
| `app` | the detector as the `bark-detector` systemd service: starts on boot once the clock is synced, restarts on failure, database in `/var/lib/bark-detector` |

All settings live in `group_vars/all.yml`: mic gain and the detector's calibration values (`threshold`, `rms_floor`, `min_hits`; the pause between barks is a dashboard setting), and `detector_verbose` for a calibration run: near misses (bark score 0.1+, with the top class) and a per-minute max go to `/var/lib/bark-detector/calibration.log`, kept apart from the journal. Change them there, then `just provision` / `just deploy`.

## Power cuts

The Pi has no power button and may lose power at any time. That's fine:

- The database (SQLite, WAL) survives a cut; at worst the episode still in progress is lost. Writes are rare: no audio is recorded, the journal is small (on disk, capped at 50 MB, so a crash's log survives the reboot), and the database is written only when an episode closes or settings change.
- With no power the relay pin drops low (off); at start-up the detector forces it off.
- The Pi has no clock battery, so the detector waits for NTP before starting: otherwise it would timestamp episodes and pick quiet hours by the stale time saved at shutdown. Without internet at boot it waits until the network is back.
- The hardware watchdog reboots the Pi if the system hangs.
- If the SD card dies anyway, `just provision` rebuilds everything but the database: back it up now and then (below).

## Day to day

The commands below reach the Pi through the SSH alias `bark` (the host in `inventory.ini`).

- **Mic gain:** try levels with `ssh -t bark alsamixer` and a test recording (`ssh bark arecord -D bark_mic -f S16_LE -r 16000 -c 1 -d 10 -t wav - > clip.wav`), then write the value into `mic_capture_volume`.
- **Tailscale** (one-time): `ssh -t bark sudo tailscale up` prints a login URL to approve the Pi. `ssh bark sudo tailscale serve --bg 8080` serves the dashboard at `https://bark-detector.<tailnet>.ts.net`, needed to install it as an app (PWAs need HTTPS).
- **Access codes:** `just codes add <name>`, see the [dashboard README](../dashboard/README.md#access-codes).
- **Logs:** `ssh bark journalctl -u bark-detector -f`
- **Database backup:** `scp bark:/var/lib/bark-detector/barks.db .`

# Next steps

Temporary: the remaining plan, moved out of the README as things get built. Delete sections as they land, then delete the file.

## Build order

1. ~~Ansible base + audio~~ (done). **Open: a working mic.** The Vention card's pink jack is 3-pole; the 4-pole lavalier needs a headset splitter (4-pole socket → pink + green plugs), or use a 3-pole mic. Then set `mic_capture_volume` in `ansible/group_vars/all.yml` from a `just record` test.
2. ~~Model smoke test~~ (done: `just classify`, fixtures in `detector/tests/fixtures/`).
3. ~~Live detector, relay, SQLite, API~~ (done, working on a laptop).
4. **`app` Ansible role + systemd** (below), so `just deploy` puts the detector on the Pi.
5. **On the Pi:** check PortAudio lists `bark_mic` (`python -m sounddevice`), then measure CPU, RAM and inference time (the loop logs a stats line every minute). Put an LED + 330 Ω on GPIO17 (pin 11) and GND (pin 9) in place of the relay and try Test from the dashboard.
6. **Calibrate** `threshold`, `rms_floor`, `calm_s`, `min_hits` against a day of real use. Run with `-v` to see every window's score.
7. **Relay**: wire the opto-isolated relay module (3.3 V logic) to GPIO17 in place of the test LED. Same behaviour: on for the whole episode, 10 min safety limit.

## `app` Ansible role

- Service user in the `gpio` and `audio` groups (`/dev/gpiochip0` is group `gpio`; no `raspi-config` or overlay needed for plain GPIO output).
- Venv in `/opt/bark-detector` created with `--system-site-packages`, so it uses the OS's `python3-gpiozero` and `python3-lgpio` (already installed on Pi OS); `pip install` the detector into it.
- Download YAMNet + class map into `/opt/bark-detector/models` (URLs are in the justfile).
- Copy the locally built `dashboard/dist` (no Node.js on the Pi).
- Render `/etc/bark-detector/config.toml`: `device = 'bark_mic'`, absolute model paths, `db = '/var/lib/bark-detector/barks.db'`, `host = '0.0.0.0'`, `port = 8080`, `static` pointing at the copied dist.
- systemd `bark-detector.service`: `Restart=on-failure`, `StateDirectory=bark-detector`, runs `python -m bark_detector -c /etc/bark-detector/config.toml`. Logs go to journald.
- Tagged `app` so `just deploy` runs only this role.

## Tailscale: open questions

Tailscale ACL tags for the Pi; whether the homelab's Caddy/Traefik should proxy it; whether to keep the plain-HTTP LAN port open at all.

## Requirements still to meet

- **F1** Start listening automatically on boot (systemd).
- **F9** Whole device from one Ansible command (add the `app` role).
- **N1** < 150 MB RSS, average CPU < 50 % of one core on the Zero 2 W. Measure in step 5.
- **N6** LAN + Tailscale only, never public.

## Later (not in the first version)

- **Audio clips per episode** (16 kHz WAV, ~32 KB/s) with playback in the dashboard, for checking false positives. Adds SD card writes; add once calibration needs it.
- **Exclusion classes**: ignore a hit if e.g. `Speech` or `Television` scores higher.
- **Custom classifier** on YAMNet's 1024-number embeddings, trained on clips from this device, if YAMNet alone gives too many false positives.
- **Cooldown after a force-closed episode**, if the relay must rest (today the next hit starts a new episode at once).
- **Dashboard login** (HTTP basic auth) if the home network isn't trusted.
- **Notifications** (ntfy / Telegram) on long episodes.

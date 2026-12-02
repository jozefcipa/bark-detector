# Next steps

Temporary: the remaining plan, moved out of the README as things get built. Delete sections as they land, then delete the file.

## Build order

1. ~~Ansible base + audio~~ (done). **Open: a working mic.** The Vention card's pink jack is 3-pole; the 4-pole lavalier needs a headset splitter (4-pole socket → pink + green plugs), or use a 3-pole mic. Then set `mic_capture_volume` in `ansible/group_vars/all.yml` from a test recording: `ssh bark-detector arecord -D bark_mic -f S16_LE -r 16000 -c 1 -d 10 -t wav - > clip.wav`.
2. ~~Model smoke test~~ (done: `just classify`, fixtures in `detector/tests/fixtures/`).
3. ~~Live detector, relay, SQLite, API~~ (done, working on a laptop).
4. ~~`app` Ansible role + systemd~~ (done, not yet run on the Pi).
5. **On the Pi:** `just deploy`, check PortAudio lists `bark_mic` (`python -m sounddevice`), then measure CPU, RAM and inference time (the loop logs a stats line every minute). Put an LED + 330 Ω on GPIO17 (pin 11) and GND (pin 9) in place of the relay and try Test from the dashboard.
6. **Calibrate** `threshold`, `rms_floor`, `calm_s`, `min_hits` against a day of real use. Set `detector_verbose: true` and `just deploy` to log every window's score; turn it off afterwards.
7. **Relay**: wire the opto-isolated relay module (3.3 V logic) to GPIO17 in place of the test LED. Same behaviour: on for the whole episode, 10 min safety limit.

## Tailscale: open questions

Tailscale ACL tags for the Pi; whether the homelab's Caddy/Traefik should proxy it; whether to keep the plain-HTTP LAN port open at all.

## Requirements still to meet

- **N1** < 150 MB RSS, average CPU < 50 % of one core on the Zero 2 W. Measure in step 5.
- **N6** LAN + Tailscale only, never public.

## Later (not in the first version)

- **Audio clips per episode** (16 kHz WAV, ~32 KB/s) with playback in the dashboard, for checking false positives. Adds SD card writes; add once calibration needs it.
- **Exclusion classes**: ignore a hit if e.g. `Speech` or `Television` scores higher.
- **Custom classifier** on YAMNet's 1024-number embeddings, trained on clips from this device, if YAMNet alone gives too many false positives.
- **Cooldown after a force-closed episode**, if the relay must rest (today the next hit starts a new episode at once).
- **Dashboard login** (HTTP basic auth) if the home network isn't trusted.
- **Notifications** (ntfy / Telegram) on long episodes.

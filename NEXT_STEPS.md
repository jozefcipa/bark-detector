# Next steps

Temporary: the remaining plan, moved out of the README as things get built. Delete sections as they land, then delete the file.

## Build order

1. ~~Ansible base + audio~~ (done). **Open: a working mic.** The Vention card's pink jack is 3-pole; the 4-pole lavalier needs a headset splitter (4-pole socket → pink + green plugs), or use a 3-pole mic. Then set `mic_capture_volume` in `ansible/group_vars/all.yml` from a `just record` test.
2. ~~Model smoke test~~ (done: `just classify`, fixtures in `detector/tests/fixtures/`).
3. **Live detector on the Pi.** Log-only loop is done and runs on a laptop. On the Pi: check PortAudio lists `bark_mic` (`python -m sounddevice`), then measure CPU, RAM and inference time (the loop logs a stats line every minute).
4. **Calibrate** `threshold`, `rms_floor`, `calm_s`, `min_hits` against a day of real use. Turn on `-v` to see every window's score.
5. **LED**: GPIO17 → 330 Ω → LED → GND; the controller rule and quiet schedule below.
6. **SQLite persistence** (schema below).
7. **Python API** matching `dashboard/mock/server.ts`; the `app` Ansible role and systemd unit so `just deploy` works.
8. **Relay**: swap the LED for an opto-isolated relay module that switches on 3.3 V logic. Same behaviour: on for the whole episode, 10 min safety limit.

## LED controller: stop, quiet, test

One rule decides the pin, evaluated on every audio hop (0.5 s) and immediately on every button press:

```
led_on = test_active
      or (episode_active and not quiet and not stopped_this_episode)
```

| Control | Behaviour |
|---|---|
| **Episode** | LED turns on at the first hit and **stays on for the whole episode**, until 3 s of calm (or the 10 min safety limit). |
| **Stop LED** (button) | Turns the LED off right away and keeps it off **for the rest of the current episode**. Detection and recording carry on. The next episode turns it on again. Only enabled while the LED is on. |
| **Quiet mode** (toggle + schedule) | While quiet, the LED never turns on (and turns off immediately if it was on). Detection and recording carry on; episodes are marked `quiet` and shown greyed out on the timeline. |
| **Nightly quiet schedule** | Quiet mode turns on automatically between `quiet_from` and `quiet_to` (e.g. 22:00-07:00, local time, may cross midnight). Hours are editable in the dashboard. |
| **Manual quiet toggle** | Works like a thermostat override: it flips the current state **until the next schedule boundary**. Toggle quiet on at 15:00 and it stays on until 22:00, then the schedule takes over. Toggle it off at 23:00 and the LED works again until 07:00. |
| **Test LED** (button) | LED on for `test_s` (default 3 s), then back to whatever the rule says. Works even in quiet mode. Creates no episode. |

Each episode records whether it happened in quiet mode and whether Stop LED was pressed, so the history answers "why was the LED off at 14:02?". The rule and the schedule maths (especially the overnight wrap-around) are pure functions, tested in `test_logic.py`.

- Module: `detector/bark_detector/led.py`, driving `gpiozero.OutputDevice(pin, active_high=...)` with the `lgpio` backend.
- On the Pi, `gpiozero` and `lgpio` already come with the OS (`python3-gpiozero`, `python3-lgpio`). Create the venv with `--system-site-packages` so it uses them; `/dev/gpiochip0` is group `gpio`, so the service user joins `gpio`. No `raspi-config` or overlay needed for plain GPIO output.
- On start-up the LED is forced off and the controller starts from a known state.

## SQLite

```sql
CREATE TABLE episodes (
  id           INTEGER PRIMARY KEY,
  start_ts     REAL NOT NULL,          -- unix seconds, UTC
  end_ts       REAL NOT NULL,
  duration_s   REAL NOT NULL,
  hits         INTEGER NOT NULL,
  peak_score   REAL NOT NULL,
  quiet        INTEGER NOT NULL,       -- 1 if quiet mode was on at any point
  led_stopped  INTEGER NOT NULL        -- 1 if Stop LED was pressed during it
);
CREATE INDEX episodes_start ON episodes(start_ts);

CREATE TABLE hits (
  ts          REAL NOT NULL,
  score       REAL NOT NULL,
  episode_id  INTEGER REFERENCES episodes(id)
);
CREATE INDEX hits_ts ON hits(ts);

CREATE TABLE settings (                -- values edited in the dashboard
  key    TEXT PRIMARY KEY,             -- quiet_from, quiet_to
  value  TEXT NOT NULL
);
```

WAL mode so dashboard reads run alongside detector writes. Settings in the DB override `config.toml`, so dashboard changes survive restarts and re-running Ansible. For Grafana later, point the [SQLite datasource plugin](https://grafana.com/grafana/plugins/frser-sqlite-datasource/) at a copy (`just db-pull`).

## Python API

Stdlib `ThreadingHTTPServer` in a thread of the detector process (`web.py`); each request opens its own read-only SQLite connection. Serves `dashboard/dist` as static files, falling back to `index.html` for any non-`/api` path so routes like `/history/2026-11-29` work on reload.

| Endpoint | |
|---|---|
| `GET /api/state` | barking?, quiet? (and why: schedule or manual), LED on?, current bark score, quiet hours |
| `GET /api/episodes?from=&to=` | episodes in a range (unix seconds) |
| `GET /api/stats?from=YYYY-MM-DD&to=YYYY-MM-DD` | per-day episode count and total barking seconds (inclusive) |
| `POST /api/led/stop` | Stop LED for the current episode |
| `POST /api/led/test` | LED on for `test_s` |
| `POST /api/quiet` | `{"on": true \| false}` manual override until the next schedule boundary |
| `PUT /api/settings` | `{"quiet_from": "22:00", "quiet_to": "07:00"}` |

Every control returns the new state. Actions are `POST`/`PUT` only, so link previews can't trigger them. No login in v1.

## `app` Ansible role

Service user in `gpio` + `audio` groups; venv (`--system-site-packages`) in `/opt/bark-detector`; copy `detector/`; download YAMNet + class map; copy the locally built `dashboard/dist` (no Node.js on the Pi); render `/etc/bark-detector/config.toml`; systemd `bark-detector.service` (restart on failure). Tagged `app` so `just deploy` runs only this role.

Config sections still to add:

```toml
timezone = 'Europe/Prague'

[led]
pin = 17
active_high = true
test_s = 3.0
quiet_from = '22:00'       # defaults; dashboard edits are stored in the DB
quiet_to = '07:00'

[storage]
db = '/var/lib/bark-detector/barks.db'

[web]
port = 8080
```

## Tailscale: open questions

Tailscale ACL tags for the Pi; whether the homelab's Caddy/Traefik should proxy it; whether to keep the plain-HTTP LAN port open at all.

## Requirements still to meet

- **F1** Start listening automatically on boot (systemd).
- **F3** Episode flags `quiet` and `led_stopped`.
- **F4** GPIO pin HIGH for the whole episode, max on-time limit, pin and polarity configurable.
- **F5** Persist episodes and hits (SQLite).
- **F6/F7** Dashboard on real data: timeline, per-day totals, recent episodes, live status, Stop / Quiet / Test, quiet hours.
- **F8** Nightly quiet schedule with manual override.
- **F9** Whole device from one Ansible command (add the `app` role).
- **N1** < 150 MB RSS, average CPU < 50 % of one core on the Zero 2 W. Measure in step 3.
- **N3** systemd restarts on crash; LED forced off on start.
- **N5** Store UTC; schedule and display in local time.
- **N6** LAN + Tailscale only, never public.

## Later (not in the first version)

- **Audio clips per episode** (16 kHz WAV, ~32 KB/s) with playback in the dashboard, for checking false positives. Adds SD card writes; add once calibration needs it.
- **Exclusion classes**: ignore a hit if e.g. `Speech` or `Television` scores higher.
- **Custom classifier** on YAMNet's 1024-number embeddings, trained on clips from this device, if YAMNet alone gives too many false positives.
- **Dashboard login** (HTTP basic auth) if the home network isn't trusted.
- **Notifications** (ntfy / Telegram) on long episodes.

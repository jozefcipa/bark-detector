# CLAUDE.md

Technical reference for working on this repo. The README covers what the project does and how detection works; `dashboard/README.md` the controls and access codes; `ansible/README.md` the hardware, provisioning and day-to-day commands. Read them first.

## Working here

- Commit directly on `main`.
- `just test` runs dashboard and detector tests; `test_model.py` is skipped until `just detector-setup` has run.
- Never hard-code YAMNet class indices: classes are looked up by name in the class map.
- Model download URLs live only in `detector/models.txt` (read by `just detector-setup` and the `app` role).
- `dashboard/mock/server.ts` is the API contract; keep it and `web.py` in sync.

## Project layout

```
bark-detector/
├── README.md, NEXT_STEPS.md, justfile
├── CLAUDE.md
├── docs/                           # architecture.svg/.png, pipeline.svg, windows.svg, wiring.svg, dashboard.png (README images)
├── ansible/                        # README.md: hardware, provisioning, power cuts
│   ├── ansible.cfg, inventory.ini, site.yml
│   ├── group_vars/all.yml          # timezone, journald cap, sound card, mic gain, detector tuning
│   └── roles/
│       ├── base/                   # upgrade, timezone, NTP (+ wait for sync at boot), watchdog, journald, Tailscale
│       ├── audio/                  # asound.conf (bark_mic), mixer levels
│       └── app/                    # venv, code, model, dashboard, config.toml, systemd unit
├── detector/
│   ├── pyproject.toml              # numpy, sounddevice, ai-edge-litert, flask (gpiozero comes from the Pi OS)
│   ├── config.example.toml
│   ├── models.txt                  # model download URLs (just detector-setup + the app role)
│   ├── models/                     # yamnet.tflite + class map (downloaded, gitignored)
│   ├── bark_detector/
│   │   ├── __main__.py             # CLI: listen (default) or classify
│   │   ├── listen.py               # live loop: capture, window, gate, model, tracker -> relay + store
│   │   ├── classify.py             # WAV file -> per-window scores and top classes
│   │   ├── model.py                # YAMNet wrapper, bark classes by name, bark_score()
│   │   ├── episodes.py             # episode state machine (no I/O)
│   │   ├── alert.py                # when the relay is on: rule, quiet schedule + override, stop, test
│   │   ├── relay.py                # relay GPIO pin only (gpiozero), log-only without it
│   │   ├── led.py                  # status LED: heartbeat, fast while barking (gpiozero), nothing without it
│   │   ├── store.py                # SQLite schema, reads, writes
│   │   └── web.py                  # Flask: HTTP API + built dashboard
│   └── tests/
│       ├── test_logic.py           # episode tracker, quiet schedule, alert rule
│       ├── test_api.py             # HTTP API + SQLite end to end
│       ├── test_model.py           # fixtures end to end
│       └── fixtures/               # dog-barking, speech, chainsaw, plane, birds, traffic (16 kHz WAV)
└── dashboard/                      # README.md: controls, access codes, UI dev
    ├── mock/server.ts              # fake API for UI work without a mic
    └── src/                        # main.tsx, api.ts, i18n.ts, theme.ts, time.ts, Dog.tsx,
                                    # components.tsx, pages/, locales/, styles.css
```

## Alert and relay internals

Two modules split the job:

- **`alert.py`** (`Alert`) decides **when** the relay should be on: the rule below, the quiet schedule and override, Stop and Test, and the flags saved with each episode. It's thread-safe: the audio loop and web requests both call it.
- **`relay.py`** (`Relay`) only drives the GPIO pin: `set(on)`. It knows nothing about barking or quiet hours.

A separate status LED (`led.py`, `Led`) shows the detector is alive: a blink every 5 s for the first 30 s, then 1 every `heartbeat_s` (30 s) from its own thread, and 2.5 blinks a second while an episode is open and has reached `min_hits` (2), so a single stray hit doesn't trigger it (the audio loop sets `led.barking` every hop). It never follows the relay: it blinks for barking in quiet mode too.

`Alert` applies one rule on every 0.5 s hop and immediately on every button press:

```
relay_on = test_active
      or (not quiet and not stopped
          and ((episode_active and barked_s >= relay_delay_s) or now < held_until))
```

`barked_s` is the open episode's duration so far (latest hit + one window − start), so a short outburst (episode active only because of the calm wait) never turns the relay on. Once on, it stays on for the rest of the episode, then for `relay_hold_s` more (`held_until`; an episode starting inside the hold is on at once and, if kept (not dropped for too few hits), starts it over when it ends; Stop clears it). `relay_delay_s` (default 5 s), `bark_gap_s` (the longest silence inside one episode, default 3 s) and `relay_hold_s` (default 0) are dashboard settings; `Alert` keeps them, and the audio loop sets `tracker.calm_s = bark_gap_s + WINDOW_S` every hop.

The controls (Stop, quiet schedule + manual override, Test) are described in `dashboard/README.md`.

`Relay` drives the pin with `gpiozero.OutputDevice` (BCM pin 26, active high by default), forced off at start-up. The status LED is on BCM pin 14 (also UART TX, so the serial port stays off). If the mic can't be opened or drops out, `listen.py` closes any open episode, sets `alert.mic_ok = False` (the Live page says so) and retries every 5 s, re-initialising PortAudio so a re-plugged card is found; the dashboard and buttons keep working. On SIGTERM (systemd stop) the process exits normally so gpiozero releases the pin. Without gpiozero (a laptop), relay changes are only logged: `relay on` / `relay off`. `Alert` takes the clock and the `Relay` as parameters, so the tests run whole nights in microseconds with a fake relay.

## Storage

`store.py` keeps everything in one SQLite file (`data/barks.db` on a laptop, `/var/lib/bark-detector/barks.db` on the Pi), created on first start:

- `episodes`: one row per closed episode: `start_ts`, `end_ts` (unix seconds, UTC), `duration_s`, `hits`, `peak_score`, `quiet`, `relay_stopped`, `relay_delayed` (ended before barking for `relay_delay_s`; added by `ALTER TABLE` on start for older databases).
- `hits`: every hit window of a saved episode (`ts`, `score`, `episode_id`), for intensity inside an episode.
- `settings`: quiet hours, relay delay, bark gap and relay hold, set only in the dashboard (22:00–07:00, 5 s, 3 s and 0 s until first saved). They survive restarts and re-provisioning.
- `access_codes`: one dashboard code per person (`name`, SHA-256 `hash`, `created_at`), managed with `just codes add|list|rm`. Only the hash is stored, so a copied database reveals no working code.

Writes happen only when an episode closes or settings change. Every call opens its own short connection, so the audio thread and the web threads never share one; WAL mode lets reads run while a write is in progress. Per-day stats group episodes by their start in local time. `scp bark:/var/lib/bark-detector/barks.db .` copies the Pi's database for backup or a look with `sqlite3`.

## API

`web.py` is a small Flask app, served by Werkzeug's threaded server on a thread of the detector process, so the buttons reach `Alert` directly in memory. It serves the built dashboard (`dashboard/dist`) and falls back to `index.html` for any other path, so client-side routes like `/history/2026-11-29` survive a reload (paths outside `dist` get the app shell too). The contract matches `dashboard/mock/server.ts`.

| Endpoint | |
|---|---|
| `POST /api/login` | `{"code": "..."}`: `204` and sets the code as the `code` cookie, `401` for an unknown code |
| `GET /api/info` | deployed commit (from `[build]` in the config, which the `app` role writes; null on a laptop), detector start time for the uptime |
| `GET /api/state` | mic ok?, barking?, open episode's start, current bark score, relay on?, held after the episode until?, stopped?, test running?, quiet? (why: `schedule` / `manual`, until when), quiet hours, timing |
| `GET /api/episodes?from=&to=` | episodes overlapping a range (unix seconds; default last 24 h) |
| `GET /api/stats?from=YYYY-MM-DD&to=YYYY-MM-DD` | per local day: episode count and barking seconds (inclusive, default last 30 days, max 366) |
| `POST /api/relay/stop` | Stop relay for the current episode |
| `POST /api/relay/test` | Relay on for 3 s |
| `POST /api/quiet` | `{"on": true \| false}`: manual override until the next schedule boundary |
| `PUT /api/settings` | `{"quiet_from": "22:00", "quiet_to": "07:00"}` (`HH:MM`; equal times turn the schedule off) and/or `{"relay_delay_s": 5, "bark_gap_s": 3, "relay_hold_s": 0}` (any; 0 to 30, 1 to 10 and 0 to 60 s) |

Every control answers with the new state. Bad input gets a `400` with `{"error": ...}`. Actions are `POST`/`PUT` only, so link previews can't trigger them.

**Access codes** (light protection, not a security boundary: it keeps strangers off the buttons). Every `/api` route except login answers `401` without a valid `code` cookie, on the LAN too; the app shell and static files stay public. No sessions: each request hashes the cookie and looks it up, so `codes rm` takes effect at once. The cookie is `HttpOnly; SameSite=Strict`, `Secure` only when `X-Forwarded-Proto` says HTTPS (plain-HTTP LAN logins would lose it otherwise), and every authenticated response renews its 60-day `Max-Age`. On a `401` the dashboard shows the code screen instead of the page. The mock accepts the code `dev`.

## Tests

`just test` runs the dashboard tests, then:

- `detector/tests/test_logic.py`: the episode tracker on made-up hit sequences (pauses, calm timeout, dropped single hits, max length); the quiet schedule (overnight, exact boundaries, schedule off); `Alert` with a fake clock and a fake relay (stop, quiet, test expiry, manual override handing over to the schedule).
- `detector/tests/test_api.py`: the real HTTP server on a free port with a temporary database: every endpoint, access codes (401 without one, login cookie flags, sliding renewal, revocation, stored hashed), validation, per-local-day stats, the app-shell fallback and path traversal.
- `detector/tests/test_model.py`: real recordings in `detector/tests/fixtures/` through the model and tracker, exactly like the live loop. The barking clip must give **one episode**; speech, chainsaw, plane, birds and traffic must give **zero hits**. Skipped until `just detector-setup` has run.

| Clip | Strongest YAMNet class | Bark score |
|---|---|---|
| dog-barking (12.6 s) | Animal 0.99 | **0.92**, 22 of 24 windows hit |
| speech | Speech 1.00 | 0.00 |
| chainsaw | Engine 0.67, Chainsaw 0.59 | 0.00 |
| plane | Vehicle 0.85 | 0.00 |
| birds | Bird 0.97, Animal 0.96 | 0.00 |
| traffic | Traffic noise 0.89 | 0.00 |

## Dashboard internals

- **Libraries:** React Router, TanStack Query (polls `/api/state` every 2 s, episodes every 10 s), i18next (English and Slovak, with Slovak plurals), vite-plugin-pwa (installable, app shell works offline, never caches `/api`). No chart or UI library: the timeline, bars and the dog are plain HTML/SVG + CSS.
- **The dog** (`src/Dog.tsx`) is a black wolfdog, one SVG with three CSS-driven moods (charcoal in dark mode so it stays visible). The top-bar head and the app icons (`public/icon.svg`, PNGs rendered from it) reuse its head. With reduced motion on, the poses stay and the animations stop.
- **Footer:** deployed commit (a link to it on GitHub) and the uptime, with the start time on hover, from `/api/info` (fetched once).
- **Themes:** every colour is a CSS `light-dark()` pair. It follows the OS unless forced in Settings. Amber means barking and the relay; indigo means quiet hours.

## The `app` role

`just deploy` builds the dashboard and runs only this role (`--tags app`):

- a `bark-detector` system user in the `gpio` group (`/dev/gpiochip0`) and the `audio` group;
- a venv in `/opt/bark-detector/venv` with `--system-site-packages`, so it uses the OS's `python3-gpiozero` and `python3-lgpio`;
- `detector/` (`pyproject.toml` + `bark_detector/`) rsynced to `/opt/bark-detector/src` and installed editable, so a code change needs only a restart (`pip install` re-runs whenever the code changes, to pick up new dependencies);
- YAMNet + class map downloaded once into `/opt/bark-detector/models`;
- the locally built `dashboard/dist` rsynced to `/opt/bark-detector/dashboard` (no Node.js on the Pi);
- `/etc/bark-detector/config.toml` rendered from `group_vars/all.yml`;
- `bark-detector.service`: starts on boot once NTP has synced (`time-sync.target`: no RTC, so after a power cut the clock is stale until then), `Restart=on-failure`, logs to journald, database in `/var/lib/bark-detector` (`StateDirectory`, also the working directory, where lgpio writes its pipe files), rest of the filesystem read-only (`ProtectSystem=strict`).

Code, model, config or unit changes restart the service; a dashboard-only change doesn't need one. Logs: `ssh bark journalctl -u bark-detector -f`.

## Configuration

`detector/config.example.toml` is the local dev config (relative paths, default mic, API on `127.0.0.1:8090`, the mock's port, so `npx vite` in `dashboard/` proxies to the real detector). On the Pi, the `app` role renders `/etc/bark-detector/config.toml` with `device = 'bark_mic'`, absolute paths and `host = '0.0.0.0'`, `port = 8080`. The calibration values (`threshold`, `rms_floor`, `min_hits`, `max_episode_s`) and the relay pin come from `ansible/group_vars/all.yml`: change them there and `just deploy`.

## Design decisions

- **Pretrained YAMNet instead of training a model.** It already knows `Bark`, `Bow-wow` and `Yip` from millions of clips; the TFLite file is 4 MB and needs only the small LiteRT runtime. No training data to collect. If false positives become a problem, train a tiny classifier on its 1024-number embeddings using clips from this device.
- **Our own small implementation, borrowing ideas.** From three existing projects: overlapping windows, classes looked up by name and the episode model from [barkdog](https://gitlab.com/lbstephane/barkdog); the loudness gate from [pdlje82/bark_detector](https://github.com/pdlje82/bark_detector). [woofalytics](https://github.com/mdoulaty/woofalytics) needs PyTorch, which is too heavy for 512 MB. None of them has GPIO, a database or this dashboard.
- **Python.** LiteRT, numpy, sounddevice and gpiozero are all first-class there; there's no good LiteRT runtime for Node.js on ARM.
- **SQLite, not InfluxDB.** A busy day is ~50 episodes, InfluxDB idles at 100–200 MB RAM, and the main query ("episodes between A and B") is plain SQL. SQLite is in Python's standard library and costs nothing when idle.
- **API in the same process as the detector.** The buttons drive the relay and the live view needs the current score; inside one process both are plain memory reads behind a lock, with no IPC. **Flask** over FastAPI: the detector is synchronous and runs the server on a thread, which is Flask's model; FastAPI would add uvicorn, an async event loop beside the blocking audio loop, and pydantic, for 7 small endpoints.
- **SD-card friendly.** No continuous audio recording, logs to a size-capped journald (on disk: Raspberry Pi OS keeps it in RAM by default, which lost a crash's traceback), database writes only when an episode closes or settings change.

# Bark Detector

> **Status: plan + dashboard.** The dashboard (`dashboard/`) is built and runs against a mock API. The detector, Ansible and Tailscale setup are still plans. This document describes the design, the requirements and the decisions behind them.

A Raspberry Pi Zero 2 W listens to a microphone around the clock. When it hears a dog barking it turns on a GPIO pin (an LED for now, a relay later) for as long as the barking lasts, records each barking episode in a database, and serves a dashboard that shows when the dog barked and for how long. The dashboard also lets you stop the LED, enable quiet mode (also automatic every night) and test the LED.

![End-to-end flow](docs/architecture.png)

(Source: [`docs/architecture.svg`](docs/architecture.svg))

---

## 1. Reference projects reviewed

| | [pdlje82/bark_detector](https://github.com/pdlje82/bark_detector) | [mdoulaty/woofalytics](https://github.com/mdoulaty/woofalytics) | [lbstephane/barkdog](https://gitlab.com/lbstephane/barkdog) |
|---|---|---|---|
| Model | YAMNet (TFLite), pretrained | Custom 2-layer MLP (PyTorch TorchScript), trained in a notebook | YAMNet (TFLite / LiteRT), pretrained |
| Input | 0.96 s @ 16 kHz, mono | 80-dim log-mel fbank, ~80 ms batches @ 44.1 kHz stereo, resampled | 0.975 s @ 16 kHz mono, **0.5 s hop** (overlapping) |
| Bark decision | max of 4 hard-coded class indices ≥ 0.82 | sigmoid ≥ 0.88, 3 of last 5 frames | max of bark classes (looked up **by name**) ≥ threshold, minus "ignore" classes |
| Grouping | 1.5 s cooldown (skips inference) | 1 event/s, max 4 events/min | **Episodes**: start, calm timeout, min hits, max length |
| CPU saving | RMS loudness gate before the model | none | none |
| Output | InfluxDB Cloud + CSV + WAV snippets | IFTTT webhook + 30 s WAV clips | WAV per episode + CSV log + stdlib web page |
| GPIO | no | no | no |
| Target HW | Pi Zero 2 W | Pi 4 | Pi Zero 2 W / 3 / 4 / 5 |
| Heavy deps | conda, scipy | torch + torchaudio (too heavy for 512 MB) | scipy (optional) |
| Activity | last commit May 2026, 0 stars | dormant since Oct 2023 | v1.1.0 Oct 2026, very new |

### Notes per project

- **woofalytics** is out. PyTorch + torchaudio alone eat a large chunk of the Zero 2 W's 512 MB, versions are pinned to a 2023 OS, a new thread is spawned every 80 ms, and the custom model was trained on one person's small dataset. The two-stage debouncing idea is good; the rest does not fit.
- **pdlje82/bark_detector** has the right shape (YAMNet TFLite on a Zero 2 W) and one idea worth stealing: a cheap **RMS loudness gate** so the model only runs when something is audible. But its hard-coded class indices look wrong against the published YAMNet class map (to be confirmed against `yamnet_class_map.csv`), it also counts the broad "Animal" class, and its cooldown throws away audio after a detection.
- **barkdog** has the best detection flow: overlapping windows (no bark falls between two windows), classes looked up by **name** (no index bugs), exclusion classes, and an **episode** model with a start, an end and a duration. That episode model is exactly what the dashboard and the "LED on for the whole barking" behaviour need.

### Decision

**Use pretrained YAMNet via LiteRT, with barkdog's windowing and episode logic, plus pdlje82's loudness gate.** Write our own small, clean implementation rather than forking any of them: the combined detection core is about 200 lines of Python, and none of the three has GPIO, a proper database, LED controls or the dashboard we want.

Why YAMNet rather than training our own model:
- It is trained by Google on AudioSet (2M+ YouTube clips, 521 sound classes) and already has `Bark`, `Bow-wow` and `Yip` classes.
- The TFLite file is ~4 MB, runs in roughly 80-120 ms per window on a Zero 2 W (pdlje82's measurement; we will verify), and needs no TensorFlow, only the small LiteRT runtime.
- Zero training data to collect. If false positives become a problem later, the upgrade path is to train a tiny classifier head on YAMNet's 1024-dim embeddings using clips this device records (see [Later](#11-later-not-in-the-first-version)).

**Language: Python.** All three projects use it, LiteRT/numpy/sounddevice/gpiozero are first-class there, and there is no Node.js LiteRT runtime that works well on ARM.

---

## 2. How detection works

The numbers in brackets match the boxes in the diagram.

1. **ALSA input [1].** The USB sound card shows up as an ALSA device. USB cards typically only do 44.1/48 kHz, so an ALSA `plug` device converts to **16 kHz mono**, which is what YAMNet expects.
2. **Capture [2].** `sounddevice` reads the stream in **0.5 s blocks** (8000 samples) as float32 in [-1, 1].
3. **Sliding window [3].** We keep the last **0.975 s** (15 600 samples, YAMNet's native window) in a ring buffer. Every 0.5 s a new window is formed, so windows **overlap by ~50%**. A short bark that lands on a window edge is still fully inside the next one.
4. **Loudness gate [4].** Compute the window's RMS. If it is below `rms_floor`, skip the model and count it as "no hit". Most of a night is silence, so this saves most of the CPU and heat.
5. **YAMNet [5].** Feed the raw waveform to the model. Internally it computes a log-mel spectrogram and runs a MobileNet CNN, outputting a score in [0, 1] for each of 521 classes.
6. **Bark score [6].** `bark_score = max(score[c] for c in bark_classes)`, where `bark_classes` is `Bark`, `Bow-wow`, `Yip`, resolved **by name** from `yamnet_class_map.csv` at startup. A window is a **hit** when `bark_score >= threshold` (default `0.5`, to be calibrated). The parent class `Dog` is left out on purpose because it also fires on whining and howling; add it back only if real barks score too low without it.
7. **Episode tracker [7].** A two-state machine turns noisy per-window hits into clean episodes:
   - `IDLE` + hit → `BARKING`: record `start`.
   - `BARKING` + hit → extend: update `last_hit`, count hits, track peak score.
   - `BARKING` + no hit for `calm_s` (default 3 s) → close: `end = last_hit + 0.975 s`. If the episode had fewer than `min_hits` (default 2) it is dropped as a probable false positive, otherwise it is saved.
   - Safety: an episode is force-closed after `max_episode_s` (default 10 min) so the relay can never stay on forever.
8. **SQLite [8].** Each closed episode becomes one row; each hit window is also stored so the dashboard can show intensity inside an episode.
9. **Dashboard [9].** Runs as a thread in the same process (see [section 7](#7-dashboard)).
10. **LED controller [10].** Decides whether the pin is on (see [section 3](#3-led-controller-stop-quiet-test)) and drives it with `gpiozero.OutputDevice(17)`.

Latency from bark to LED: up to one 0.5 s hop + ~0.1 s inference, so typically **under 1 s**.

---

## 3. LED controller: stop, quiet, test

One rule decides the pin, evaluated on every audio hop (0.5 s) and immediately on every button press:

```
led_on = test_active
      or (episode_active and not quiet and not stopped_this_episode)
```

| Control | Behaviour |
|---|---|
| **Episode** | LED turns on at the first hit and **stays on for the whole episode**, until 3 s of calm (or the 10 min safety limit). |
| **Stop LED** (button) | Turns the LED off right away and keeps it off **for the rest of the current episode**. Detection and recording carry on. The next episode turns it on again as usual. Only enabled while the LED is on. |
| **Quiet mode** (toggle + schedule) | While quiet, the LED never turns on (and turns off immediately if it was on). Detection and recording carry on; episodes are marked `quiet` and shown greyed out on the timeline. |
| **Nightly quiet schedule** | Quiet mode turns on automatically between `quiet_from` and `quiet_to` (e.g. 22:00-07:00, local time, may cross midnight). Hours are editable in the dashboard. |
| **Manual quiet toggle** | Works like a thermostat override: it flips the current state **until the next schedule boundary**. Toggle quiet on at 15:00 and it stays on until 22:00, then the schedule takes over. Toggle it off at 23:00 and the LED works again until 07:00. |
| **Test LED** (button) | LED on for `test_s` (default 3 s), then back to whatever the rule says. Works even in quiet mode (you pressed it on purpose). Creates no episode. |

Each episode records whether it happened in quiet mode and whether Stop LED was pressed during it, so the history still answers "why was the LED off at 14:02?".

The rule and the schedule maths (especially the overnight wrap-around) are pure functions with no I/O, covered by the one test file.

---

## 4. Requirements

### Functional
- **F1** Listen continuously to the microphone, starting automatically on boot.
- **F2** Detect dog **barks** with a pretrained model; threshold and class list configurable without code changes.
- **F3** Group detections into episodes with start time, end time, duration, number of hits, peak score and flags (quiet, LED stopped).
- **F4** Keep a GPIO pin HIGH for the whole duration of an episode (LED now, relay later), with a maximum on-time safety limit. Pin number and active-high/low configurable.
- **F5** Persist every episode, and hit window to a local database that survives reboots and network outages.
- **F6** Dashboard on the LAN showing:
  - a **timeline** of episodes (bars from start to end) for a chosen range (last 24 h by default, zoomable), bar width = how long it lasted, hover shows the duration, quiet episodes greyed out,
  - per-day totals: number of episodes and total barking minutes,
  - a table of recent episodes (start, duration, peak score, flags),
  - a live status: barking / quiet, LED on/off, current bark probability.
- **F7** Dashboard controls: **Stop LED**, **Quiet mode** toggle, **Test LED** (~3 s), and editing of the nightly quiet hours.
- **F7a** Dashboard is an installable PWA (home-screen icon, opens full screen, app shell works offline) and is available in **English and Slovak**.
- **F8** Quiet mode turns on and off automatically on a daily schedule; a manual toggle overrides it until the next schedule boundary.
- **F9** The whole device is configured from scratch by one Ansible command against a fresh Raspberry Pi OS Lite image.

### Non-functional
- **N1** Runs on a Raspberry Pi Zero 2 W (4x Cortex-A53, 512 MB RAM): process < 150 MB RSS, average CPU < 50% of one core.
- **N2** Works fully offline. No cloud services.
- **N3** Survives crashes: systemd restarts the service; on start-up the LED is forced off and the controller starts from a known state.
- **N4** SD card friendly: no continuous audio recording, logs to journald (size-capped), database writes only on hits, episode close and settings changes.
- **N5** Correct timestamps: NTP enabled (the Pi has no RTC); store UTC, schedule and display in the configured local timezone.
- **N6** Dashboard reachable on the LAN and over Tailscale only, never exposed to the public internet. Actions are `POST` only (so link previews or prefetching can't trigger them). No login in v1: anyone on the home network can press the buttons.

---

## 5. Audio hardware and drivers

**Hardware: Vention USB external sound card (metal, black).** It is a standard USB Audio Class device, so **no driver is needed**: the `snd-usb-audio` kernel module ships with Raspberry Pi OS and loads automatically. What we do need:

- `alsa-utils` (`arecord -l` to find the card, `amixer`/`alsamixer` for mic gain) and `libportaudio2` (used by `sounddevice`).
- An `/etc/asound.conf` defining a `bark_mic` PCM: `plug` → `dsnoop` → `hw:CARD=<name>`. `plug` converts to 16 kHz mono whatever the card natively supports; `dsnoop` lets several programs read the mic at once, so `just record` works while the detector is running. The card is referenced **by name**, not by number, so it doesn't break if card numbering changes after a reboot.
- Mic **capture gain** set and persisted with `alsactl store` (Ansible does both). Gain matters: too low and barks score poorly, too high and everything clips. The first build step checks this with a test recording.
- A micro-USB OTG adapter (the Zero 2 W's data port is micro-USB) and a **2.5 A** power supply.
- The mic must suit the card's 3.5 mm input. Cheap USB cards usually provide "plug-in power" for electret mics (most clip-on/desk mics). Check whether the card has separate mic/headphone jacks or one combined 4-pole (TRRS) jack, and whether your mic plug matches.

---

## 6. Data storage: SQLite instead of InfluxDB

InfluxDB was the first idea, but it is a poor fit here:
- The data is tiny: a busy day is maybe 50 episodes and a few hundred hit windows. That is not time-series scale.
- InfluxDB 2.x idles at 100-200+ MB RAM, a third of the Zero 2 W's memory, next to a detector that needs its own headroom. InfluxDB 3 is heavier still.
- The core query is "list episodes between A and B with their durations", which is a plain relational query.

**SQLite** costs zero RAM when idle, is a single file, needs no server, and is in Python's stdlib. WAL mode lets dashboard reads run alongside detector writes.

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

Settings in the DB override the defaults from `config.toml`, so changes made in the dashboard survive restarts and re-running Ansible.

If you later want Grafana, run it on another machine and point the [SQLite datasource plugin](https://grafana.com/grafana/plugins/frser-sqlite-datasource/) at a copy of this DB. Nothing in the detector changes.

---

## 7. Dashboard

**Same process as the detector, in its own thread.** The buttons have to drive the LED directly and the live view needs the current bark score; inside one process both are plain in-memory reads behind a lock, with no IPC, sockets or polling files. Python's stdlib `ThreadingHTTPServer` is enough; each request opens its own read-only SQLite connection.

| Endpoint | |
|---|---|
| `GET /` | the dashboard (built React app) |
| `GET /api/state` | barking?, quiet? (and why: schedule or manual), LED on?, current bark score, quiet hours |
| `GET /api/episodes?from=&to=` | episodes in a range (unix seconds) |
| `GET /api/stats?from=YYYY-MM-DD&to=YYYY-MM-DD` | per-day episode count and total barking seconds (inclusive range, for the calendar) |
| `POST /api/led/stop` | Stop LED for the current episode |
| `POST /api/led/test` | LED on for `test_s` |
| `POST /api/quiet` | `{"on": true \| false}` manual override until the next schedule boundary |
| `PUT /api/settings` | `{"quiet_from": "22:00", "quiet_to": "07:00"}` |

The detector also serves the built dashboard (`dashboard/dist`) as static files, falling back to `index.html` for any non-`/api` path so client-side routes like `/history/2026-11-29` work on reload.

### Front end (`dashboard/`, built)

React + TypeScript + Vite, **React Router** for pages, **TanStack Query** for polling and mutations, **i18next / react-i18next** for English and Slovak, **vite-plugin-pwa** for the manifest and service worker. No chart or UI library: the timeline, daily bars and the dog are plain HTML/SVG + CSS, and nothing is loaded from the internet.

| Route | Shows |
|---|---|
| `/` Live | an animated dog (barking / awake / asleep), status sentence, LED on/off chip, bark probability meter (the model's bark score as a %), **Stop LED**, **Test LED**, **Quiet mode** switch, last-24 h timeline, recent episodes |
| `/history`, `/history/:date` | the selected day (today by default) as a timeline on top; below it a month calendar where each day is shaded by its number of episodes (click a day to select it, page through months), next to that day's episode table |
| `/settings` | quiet hours (two time inputs), appearance (system / light / dark), language |

- `/api/state` is polled every 2 s, the 24 h episode list every 10 s. Every control returns the new state, so buttons respond instantly.
- **The dog** is one SVG rig (`src/Dog.tsx`) with three moods driven by CSS: **barking** (head up and bobbing, jaw snapping, sound waves) while an episode is active, **asleep** (head on paws, eyes shut, floating Zzz) in quiet mode, **awake** otherwise (tail wag, blinking, breathing). With reduced motion turned on, the poses stay and the animations stop.
- **Languages**: `src/locales/en.json` and `sk.json`, including Slovak plural forms (1 epizóda, 2 epizódy, 5 epizód). The browser language is used on first visit; the choice in Settings is remembered per device; `?lng=sk` in a URL forces one. Dates and times follow the language, always 24-hour.
- **PWA**: manifest, icons and an auto-updating service worker that caches the app shell (never `/api`). Browsers only install PWAs from a secure origin, so install it from the HTTPS Tailscale URL (section 8), not from `http://bark-detector.local`.
- Light and dark themes: every colour token is a CSS `light-dark()` pair, so the OS setting is followed by default and Settings can force light or dark per device (stored in localStorage, applied before first paint). Amber is reserved for barking and the LED, indigo for quiet hours. The header shows the dog's head, glowing while the LED is on.
- `mock/server.ts` is an in-memory stand-in for the Python API (fake 30-day history, a fake dog that barks 20 s out of every 90 s, working buttons). It doubles as the reference for the API contract.

```bash
just install                    # npm ci
just dev                        # mock API on :8090 + UI on :5173
just dev-pi                     # UI against the real detector
just test                       # time/quiet-hours helpers
just build                      # -> dashboard/dist, copied to the Pi by `just deploy`
```

---

## 8. Remote access: Tailscale

> Details to be settled later; this is the intended shape.

Same approach as the homelab Pi:
- The `base` Ansible role adds Tailscale's apt repo (signed-by keyring), installs `tailscale` and enables `tailscaled`. **Joining the tailnet stays manual**: `just tailscale-connect` runs `sudo tailscale up` and prints a login URL to approve the device.
- With MagicDNS the Pi is reachable as `bark-detector` from any of your devices, so the justfile's SSH recipes and `just dev-pi` work from anywhere.
- `just tailscale-serve` runs `tailscale serve --bg 8080`, which publishes the dashboard at `https://bark-detector.<tailnet>.ts.net` with a real certificate. That HTTPS URL is what makes the PWA installable on your phone.
- To decide later: Tailscale ACL tags for the Pi, whether the homelab's Caddy/Traefik should proxy it, and whether to keep the plain-HTTP LAN port open at all.

---

## 9. Project structure

```
bark-detector/
├── README.md
├── justfile                      # every command: dev, test, build, provision, deploy, logs, record, tailscale
├── docs/
│   ├── architecture.svg          # diagram source
│   └── architecture.png
├── ansible/
│   ├── inventory.ini             # the Pi's hostname / IP
│   ├── site.yml                  # runs the three roles below
│   ├── group_vars/all.yml        # GPIO pin, thresholds, quiet hours, timezone
│   └── roles/
│       ├── base/                 # apt upgrade, packages, timezone, NTP, journald size cap, Tailscale (not joined)
│       ├── audio/                # asound.conf (bark_mic: plug + dsnoop, card by name), mic gain + alsactl store
│       └── app/                  # user + gpio/audio groups, venv, copy code, download YAMNet + class map,
│                                 # build dashboard locally + copy dist/, config.toml, systemd unit
├── dashboard/                    # React PWA (built)
│   ├── mock/server.ts            # dev-only fake API
│   ├── public/                   # app icons (icon.svg + PNGs for the manifest)
│   └── src/
│       ├── main.tsx              # router + query client
│       ├── api.ts                # API types + TanStack Query hooks
│       ├── i18n.ts               # i18next setup, language detection
│       ├── theme.ts              # system / light / dark preference
│       ├── locales/              # en.json, sk.json
│       ├── time.ts               # formatting, quiet-hours windows (+ time.test.ts)
│       ├── Dog.tsx               # animated dog (barking / idle / sleeping)
│       ├── components.tsx        # Layout, LedChip, Timeline, EpisodeTable
│       ├── pages/                # Live, History (timeline + calendar), Settings
│       └── styles.css
└── detector/
    ├── pyproject.toml            # numpy, sounddevice, ai-edge-litert, gpiozero, lgpio
    ├── config.example.toml
    ├── bark_detector/
    │   ├── __main__.py           # wiring: capture loop -> gate -> model -> tracker -> led/db; starts web thread
    │   ├── model.py              # YAMNet wrapper, class lookup by name, bark_score()
    │   ├── episodes.py           # pure episode state machine (no I/O)
    │   ├── led.py                # led_on rule, quiet schedule + override, gpiozero output
    │   ├── store.py              # SQLite schema + reads/writes
    │   └── web.py                # ThreadingHTTPServer, JSON API, serves dashboard/dist
    └── tests/
        └── test_logic.py         # episodes from fake (ts, score) sequences; led_on rule; overnight schedule
```

### Runtime stack on the Pi

| Piece | Choice | Why |
|---|---|---|
| OS | Raspberry Pi OS Lite **64-bit** (Bookworm or Trixie) | LiteRT wheels exist for aarch64 only |
| Python | system Python in a venv | no conda (too heavy for 512 MB) |
| Inference | `ai-edge-litert` (successor of `tflite-runtime`) | ~4 MB model, no TensorFlow |
| Audio | `sounddevice` + `libportaudio2` | simple blocking reads, used by barkdog |
| GPIO | `gpiozero` with `lgpio` backend | default on current Pi OS; `RPi.GPIO` is legacy |
| DB | `sqlite3` (stdlib) | see section 6 |
| Web | `http.server` (stdlib), threaded | static files + a few JSON endpoints |
| Service | systemd `bark-detector.service` | auto-start, restart on failure |
| Dashboard | React build, made on your laptop | no Node.js on the Pi |

### Configuration (`/etc/bark-detector/config.toml`, rendered by Ansible)

```toml
timezone = "Europe/Prague"

[audio]
device = "bark_mic"        # ALSA PCM from asound.conf
rms_floor = 0.01           # loudness gate; 0 disables it

[model]
path = "/opt/bark-detector/models/yamnet.tflite"
class_map = "/opt/bark-detector/models/yamnet_class_map.csv"
bark_classes = ["Bark", "Bow-wow", "Yip"]
threshold = 0.5
threads = 2

[episodes]
calm_s = 3.0
min_hits = 2
max_episode_s = 600

[led]
pin = 17
active_high = true
test_s = 3.0
quiet_from = "22:00"       # defaults; dashboard edits are stored in the DB
quiet_to = "07:00"

[storage]
db = "/var/lib/bark-detector/barks.db"

[web]
port = 8080
```

---

## 10. Build order

1. **Ansible base + audio**: flash Pi OS Lite 64-bit with SSH enabled, `just provision`, then `just tailscale-connect`. Confirm `just record 10` gives clean audio from the Vention card (tune gain with `just mixer`, then `just mixer-save`).
2. **Model smoke test**: script that classifies a WAV file and prints the top 5 classes. Try real bark recordings and household noise (TV, doors, dishes).
3. **Live detector, log only**: capture loop + gate + model + episode tracker, printing episodes. Measure CPU, RAM and inference time on the device.
4. **Calibrate** `threshold`, `rms_floor`, `calm_s`, `min_hits` against a day of real use.
5. **LED**: GPIO17 → 330 Ω resistor → LED → GND; controller rule + quiet schedule.
6. **SQLite persistence**.
7. **Python API** matching `dashboard/mock/server.ts`, then point the built dashboard at it. (The React dashboard itself is done.)
8. **Relay**: swap the LED for an opto-isolated relay module that switches on 3.3 V logic. Behaviour is unchanged: on for the whole episode, 10 min safety limit.

## 11. Later (not in the first version)

- **Save audio clips per episode** (16 kHz mono WAV, ~32 KB/s) with playback in the dashboard. Very useful for checking false positives, but adds SD card writes; add once calibration needs it.
- **Exclusion classes** (barkdog-style): ignore a hit if e.g. `Speech` or `Television` scores higher.
- **Custom classifier head** on YAMNet embeddings, trained on clips from this device, if YAMNet alone gives too many false positives in your environment.
- **Dashboard login** (HTTP basic auth) if the home network isn't trusted.
- Notifications (ntfy / Telegram) on long episodes.

## 12. Decisions made

| Question | Answer |
|---|---|
| Board | Raspberry Pi Zero 2 W |
| Sound card | Vention USB external sound card (USB Audio Class, no driver) |
| What triggers | Barks only (`Bark`, `Bow-wow`, `Yip`) |
| Relay behaviour | On for the whole episode |
| Dashboard controls | Stop LED (current episode), Quiet mode (manual + nightly schedule), Test LED (3 s) |

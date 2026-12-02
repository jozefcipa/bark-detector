# Bark Detector

A Raspberry Pi Zero 2 W listens to a microphone around the clock and recognises dog barks with Google's pretrained YAMNet sound classifier. Each bout of barking becomes an **episode** with a start, an end and a duration. While an episode lasts, a GPIO pin drives a relay. Episodes are stored in SQLite, and a dashboard shows when the dog barked and for how long, with controls to stop the relay, enable quiet mode (automatic every night) and test it.

> **Status.** Working on a laptop: the whole detector (mic → YAMNet → episodes → relay + SQLite + dashboard API), tested against real recordings. Working on the Pi: provisioning (Ansible), the audio device and the `app` role that deploys the detector as a systemd service (not yet run on the Pi). Still to do: a working mic on the Pi, calibration and wiring the relay. See [NEXT_STEPS.md](NEXT_STEPS.md).

![End-to-end flow](docs/architecture.png)

(Source: [`docs/architecture.svg`](docs/architecture.svg). It shows the full design, including the parts in NEXT_STEPS.)

---

## Quick start

Everything runs from your laptop through [`just`](https://github.com/casey/just). `just` with no arguments lists all recipes.

```bash
just detector-setup             # detector/.venv + download YAMNet into detector/models
just build && just detect       # listen on this machine's default mic; dashboard + API at http://localhost:8090 (-v: every window's score)
just classify tests/fixtures/dog-barking.wav   # score a 16 kHz mono WAV (path relative to detector/)
just test                       # dashboard + detector tests

just install && just dev        # dashboard + mock API at http://localhost:5173

just provision                  # configure the Pi with Ansible
just record 10                  # record 10 s from the Pi's mic into ./recordings
```

Pi recipes reach the Pi over SSH as `bark-detector` (its Tailscale name). Until it has joined the tailnet, use an SSH alias: `BARK_PI=bark just record`.

---

## How detection works

The whole path from sound to episode, with the file that does each step:

```
mic ──► ALSA bark_mic ──► sounddevice ──► 0.975 s window ──► loudness gate ──► YAMNet ──► bark score ──► episode tracker
        (48 kHz → 16 kHz)  (0.5 s blocks)   (slides by 0.5 s)   (skip silence)    (521 scores)  (max of 3)     (start/extend/close)
        asound.conf        listen.py        listen.py           listen.py         model.py      model.py       episodes.py
```

### 1. Getting 16 kHz mono audio

YAMNet expects **16 000 samples per second, one channel, as floats in [-1, 1]**. Where they come from depends on the input:

**From the microphone (live).** The USB sound card only records at 44.1 or 48 kHz. ALSA, the Linux sound layer, converts it on the way in. `/etc/asound.conf` (from the Ansible `audio` role) defines a virtual input called `bark_mic` made of two stages:

- `dsnoop` opens the real card (`hw:CARD=Device`, 48 kHz, 16-bit, mono) and shares it, so the detector and `just record` can listen at the same time.
- `plug` converts whatever a program asks for. The detector asks for 16 kHz float32, so `plug` resamples 48 → 16 kHz with the `speexrate` resampler (which low-pass filters properly instead of just dropping samples) and converts the integers to floats.

The detector opens that device with `sounddevice` (a Python wrapper around the PortAudio C library) and calls `stream.read(8000)` in a loop. Each call **blocks until the next 8000 samples (0.5 s) have arrived** and returns them as a float32 array. PortAudio keeps buffering in the background while the model runs, so no audio is lost unless processing falls behind for long enough to overflow that buffer. When that happens a warning is logged.

On a laptop, `device = ''` in the config means the system default mic. macOS does the resampling instead of ALSA.

**From a WAV file (`classify`, tests).** The whole file is read into memory with Python's `wave` module. It must already be 16 kHz mono 16-bit (`ffmpeg -i in.mp3 -ar 16000 -ac 1 out.wav` converts anything). The 16-bit integers are divided by 32768 to get floats in [-1, 1]: the same format the mic path produces.

### 2. The sliding window

YAMNet classifies one **0.975 s** chunk at a time: exactly **15 600 samples**. The detector advances by a **hop of 0.5 s (8000 samples)**, so consecutive windows overlap by 7600 samples (~49 %):

```
time  0.0      0.5      1.0      1.5      2.0 s
      [window 1 ......]
               [window 2 ......]
                        [window 3 ......]
```

Overlap matters because a bark lasts 0.1–0.3 s. With windows end to end, a bark straddling a boundary would be half in each and might score low in both. With 50 % overlap, every bark lands fully inside at least one window.

- **Live**, the detector keeps a 15 600-sample array `buf`. After each 0.5 s read it drops the oldest 8000 samples and appends the new 8000 (`np.concatenate((buf[HOP:], block))`), so `buf` always holds **the last 0.975 s** of audio. It starts as zeros, so the first window is mostly silence. That's harmless.
- **From a file**, the windows are simply slices at offsets 0, 8000, 16 000, … samples. Leftover audio shorter than a full window at the end is ignored; a file shorter than one window is padded with silence.

Each window gets a timestamp, `ts`: the time its first sample was recorded (live: now − 0.975 s; file: offset ÷ 16 000).

### 3. Loudness gate (live only)

Before the model runs, the detector computes the window's **RMS** (root mean square: the square root of the average squared sample, a measure of loudness). If it's below `rms_floor` (default 0.01, about −40 dBFS), the window counts as "no bark" without running the model. A quiet room on the MacBook mic measures 0.0005–0.001, so most of a night costs almost no CPU. `classify` and the tests skip the gate: they always run the model.

### 4. YAMNet

[YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) is a sound classifier Google trained on [AudioSet](https://research.google.com/audioset/): about 2 million 10-second YouTube clips, each labelled with the sounds in it, from a list of **521 classes** ("Speech", "Dog", "Bark", "Chainsaw", "Traffic noise", …). We use its TensorFlow Lite build (4 MB), run by Google's LiteRT runtime (`ai-edge-litert`), with no TensorFlow installed. `model.py` loads it once at start-up.

Inside the model, one window goes through:

1. **Spectrogram.** The 0.975 s waveform is cut into short overlapping frames: 25 ms long, every 10 ms, so 96 frames. A Fourier transform (`RFFT2D` in the model) turns each frame into how much energy it has at each frequency.
2. **Mel scale + log.** Those frequencies are grouped into 64 bands between 125 and 7500 Hz, spaced like human hearing (narrow at low pitch, wide at high). Taking the logarithm compresses loud and quiet into a similar range. The result is a 96 × 64 "image" of the sound: time across, pitch up, brightness = loudness. A bark shows up as short, bright vertical blobs with harmonic stripes.
3. **MobileNet.** A convolutional neural network, the kind used for image recognition, built to be cheap: 28 layers mostly of depthwise-separable convolutions. Early layers detect small patterns (an onset, a harmonic); later layers combine them into larger ones (a bark-shaped burst).
4. **Embedding.** The final feature maps are averaged into **1024 numbers** that summarise the window. (A future custom classifier would be trained on these. See NEXT_STEPS.)
5. **Classifier.** One dense layer maps the 1024 numbers to 521 values, and a **sigmoid** squashes each into 0–1.

The sigmoid (rather than a softmax) means **each class is scored independently**. The scores don't add up to 1, and several can be high at once. For the demo bark recording, one window scores `Animal 0.99`, `Domestic animals, pets 0.98`, `Dog 0.98` and `Bark 0.92` together, because AudioSet labels a bark with all of its parent classes too.

Why 15 600 samples: 96 frames 10 ms apart, plus one extra 15 ms so the last 25 ms frame fits: 0.96 + 0.015 = 0.975 s.

### 5. Bark score and hit

`model.py` turns 521 scores into one number:

```python
bark_score = max(scores[c] for c in ['Bark', 'Bow-wow', 'Yip'])
hit = bark_score >= threshold   # default 0.5
```

The classes are looked up **by name** in `yamnet_class_map.csv` at start-up, never by hard-coded index (one of the reference projects got its indices wrong). The parent classes `Dog` and `Animal` are deliberately left out. They fire on whining, howling and other animals: the birds test clip scores 0.96 for `Animal` and 0.00 for bark.

### 6. Episode tracker

Hits are noisy: a dog barks, pauses, barks again, and one window in a run of barking may score low. `episodes.py` is a small state machine (pure logic, no I/O) that turns the stream of hits into episodes:

- **Idle + hit** → an episode starts at this window's `ts`.
- **Barking + hit** → extend it: remember the time of this hit, keep its score.
- **Barking, no hit for `calm_s`** (3 s) → close it. It ends at the last hit + 0.975 s (the end of that window).
- **Fewer than `min_hits`** (2) when it closes → dropped as a probable false positive.
- **Longer than `max_episode_s`** (10 min) → force-closed, so a relay driven by it can't stay on forever.

Each kept episode has a start, end, duration, list of hits (`ts`, score) and peak score. When it closes, `listen.py` saves it to SQLite together with two flags from `Alert` (was it quiet, was Stop relay pressed). After every window, `Alert` gets the latest score and whether an episode is open.

Latency from bark to "episode start" and relay on is at most one hop plus inference: **under a second**.

---

## Relay and alert

Two modules split the job:

- **`alert.py`** (`Alert`) decides **when** the relay should be on: the rule below, the quiet schedule and override, Stop and Test, and the flags saved with each episode. It's thread-safe: the audio loop and web requests both call it.
- **`relay.py`** (`Relay`) only drives the GPIO pin: `set(on)`. It knows nothing about barking or quiet hours.

`Alert` applies one rule on every 0.5 s hop and immediately on every button press:

```
relay_on = test_active
      or (episode_active and not quiet and not stopped_this_episode)
```

| Control | Behaviour |
|---|---|
| **Episode** | Relay turns on at the first hit and **stays on for the whole episode**, until 3 s of calm (or the 10 min limit). |
| **Stop relay** | Turns the relay off right away and keeps it off **for the rest of the current episode**. Detection and recording carry on; the next episode turns it on again. Ignored while the relay is off or a test is running. |
| **Quiet mode** | While quiet, the relay never turns on. Detection and recording carry on; episodes are saved with `quiet = 1` and shown greyed out. |
| **Nightly schedule** | Quiet between `quiet_from` and `quiet_to` (default 22:00–07:00, may cross midnight), in the Pi's local time. Set in the dashboard (Settings). |
| **Manual quiet toggle** | Flips the current state **until the next schedule boundary**, like a thermostat override. Quiet on at 15:00 lasts until 22:00, where the schedule takes over (and stays quiet until 07:00). Quiet off at 23:00 lasts until 07:00. Toggling back to what the schedule says simply clears the override. |
| **Test relay** | On for 3 s, then back to the rule. Works in quiet mode. Creates no episode. |

Each saved episode records whether quiet mode was on at any point and whether Stop relay was pressed, so the history answers "why was the relay off at 14:02?".

`Relay` drives the pin with `gpiozero.OutputDevice` (BCM pin 17, active high by default), forced off at start-up. On SIGTERM (systemd stop) the process exits normally so gpiozero releases the pin. Without gpiozero (a laptop), relay changes are only logged: `relay on` / `relay off`. `Alert` takes the clock and the `Relay` as parameters, so the tests run whole nights in microseconds with a fake relay.

---

## Storage

`store.py` keeps everything in one SQLite file (`data/barks.db` on a laptop, `/var/lib/bark-detector/barks.db` on the Pi), created on first start:

- `episodes`: one row per closed episode: `start_ts`, `end_ts` (unix seconds, UTC), `duration_s`, `hits`, `peak_score`, `quiet`, `relay_stopped`.
- `hits`: every hit window of a saved episode (`ts`, `score`, `episode_id`), for intensity inside an episode.
- `settings`: quiet hours, set only in the dashboard (22:00–07:00 until first saved). They survive restarts and re-provisioning.

Writes happen only when an episode closes or settings change. Every call opens its own short connection, so the audio thread and the web threads never share one; WAL mode lets reads run while a write is in progress. Per-day stats group episodes by their start in local time. `just db-pull` copies the Pi's database to `./data/` for backup or a look with `sqlite3`.

---

## API

`web.py` is a small Flask app, served by Werkzeug's threaded server on a thread of the detector process, so the buttons reach `Alert` directly in memory. It serves the built dashboard (`dashboard/dist`) and falls back to `index.html` for any other path, so client-side routes like `/history/2026-11-29` survive a reload (paths outside `dist` get the app shell too). The contract matches `dashboard/mock/server.ts`.

| Endpoint | |
|---|---|
| `GET /api/state` | barking?, open episode's start, current bark score, relay on?, stopped?, test running?, quiet? (why: `schedule` / `manual`, until when), quiet hours |
| `GET /api/episodes?from=&to=` | episodes overlapping a range (unix seconds; default last 24 h) |
| `GET /api/stats?from=YYYY-MM-DD&to=YYYY-MM-DD` | per local day: episode count and barking seconds (inclusive, default last 30 days, max 366) |
| `POST /api/relay/stop` | Stop relay for the current episode |
| `POST /api/relay/test` | Relay on for 3 s |
| `POST /api/quiet` | `{"on": true \| false}`: manual override until the next schedule boundary |
| `PUT /api/settings` | `{"quiet_from": "22:00", "quiet_to": "07:00"}` (`HH:MM`; equal times turn the schedule off) |

Every control answers with the new state. Bad input gets a `400` with `{"error": ...}`. Actions are `POST`/`PUT` only, so link previews can't trigger them. There's no login: anyone who can reach the port can press the buttons, which is why the Pi will listen only on the LAN and Tailscale.

---

## Tests

`just test` runs the dashboard tests, then:

- `detector/tests/test_logic.py`: the episode tracker on made-up hit sequences (pauses, calm timeout, dropped single hits, max length); the quiet schedule (overnight, exact boundaries, schedule off); `Alert` with a fake clock and a fake relay (stop, quiet, test expiry, manual override handing over to the schedule).
- `detector/tests/test_api.py`: the real HTTP server on a free port with a temporary database: every endpoint, validation, per-local-day stats, the app-shell fallback and path traversal.
- `detector/tests/test_model.py`: real recordings in `detector/tests/fixtures/` through the model and tracker, exactly like the live loop. The barking clip must give **one episode**; speech, chainsaw, plane, birds and traffic must give **zero hits**. Skipped until `just detector-setup` has run.

| Clip | Strongest YAMNet class | Bark score |
|---|---|---|
| dog-barking (12.6 s) | Animal 0.99 | **0.92**, 22 of 24 windows hit |
| speech | Speech 1.00 | 0.00 |
| chainsaw | Engine 0.67, Chainsaw 0.59 | 0.00 |
| plane | Vehicle 0.85 | 0.00 |
| birds | Bird 0.97, Animal 0.96 | 0.00 |
| traffic | Traffic noise 0.89 | 0.00 |

---

## Hardware

- **Raspberry Pi Zero 2 W** (4× Cortex-A53, 512 MB RAM) running Raspberry Pi OS Lite 64-bit (Trixie), 2.5 A power supply.
- **Vention USB external sound card** (black metal, C-Media chip). USB Audio Class, so no driver: Linux's `snd-usb-audio` handles it. It has **two 3-pole jacks: pink = mic, green = headphones**. ALSA calls it `Device`. Connected through a micro-USB OTG adapter.
- **Microphone:** anything with a **3-pole plug** goes straight into the pink jack. A **4-pole phone mic** (lavalier, EarPods) does not: in a 3-pole socket its mic contact touches ground and it records pure silence. It needs a headset splitter (one 4-pole socket → pink + green 3-pole plugs). A plain 4-to-3-pole reducer doesn't work either.
- **Relay:** an opto-isolated relay module that switches on 3.3 V logic, IN on GPIO17 (physical pin 11). For bench testing, an LED with a 330 Ω resistor works in its place.

---

## The Pi: provisioning

`just provision` runs `ansible/site.yml` against the host in `ansible/inventory.ini`, as the `rpi` user with passwordless sudo. Extra arguments pass through (`just provision --check`, `just provision --tags audio`).

| Role | Does |
|---|---|
| `base` | apt upgrade; timezone (`Europe/Prague`) and NTP (the Pi has no clock battery); caps journald at 50 MB; installs Tailscale from its apt repo (joining stays manual) |
| `audio` | installs `alsa-utils`, `libportaudio2`, `libasound2-plugins`; writes `/etc/asound.conf` with `bark_mic`; sets mic capture gain and turns the card's auto gain control off; saves mixer levels with `alsactl store` (restored on boot) |
| `app` | the detector as the `bark-detector` systemd service (below) |

Settings live in `ansible/group_vars/all.yml`. **Mic gain** (`mic_capture_volume`, 0–35) is set there: try levels with `just mixer` and `just record`, then write the value into the file so the next provision keeps it. Auto gain control is off because it boosts the noise floor in silence and squashes loud barks, which makes scores unsteady.

**Tailscale** (one-time): `just tailscale-connect` prints a login URL to approve the Pi. `just tailscale-serve` publishes port 8080 at `https://bark-detector.<tailnet>.ts.net`, which the dashboard needs to be installable as an app (browsers only install PWAs over HTTPS).

Other Pi recipes: `just ssh`, `just record [seconds]`, `just mixer`, `just mixer-save`.

### The detector service (`app` role)

`just deploy` builds the dashboard and runs only this role (`--tags app`):

- a `bark-detector` system user in the `gpio` group (`/dev/gpiochip0`) and the `audio` group;
- a venv in `/opt/bark-detector/venv` with `--system-site-packages`, so it uses the OS's `python3-gpiozero` and `python3-lgpio`;
- `detector/` (`pyproject.toml` + `bark_detector/`) rsynced to `/opt/bark-detector/src` and installed editable, so a code change needs only a restart (`pip install` re-runs whenever the code changes, to pick up new dependencies);
- YAMNet + class map downloaded once into `/opt/bark-detector/models`;
- the locally built `dashboard/dist` rsynced to `/opt/bark-detector/dashboard` (no Node.js on the Pi);
- `/etc/bark-detector/config.toml` rendered from `group_vars/all.yml`;
- `bark-detector.service`: starts on boot, `Restart=on-failure`, logs to journald, database in `/var/lib/bark-detector` (`StateDirectory`, also the working directory, where lgpio writes its pipe files), rest of the filesystem read-only (`ProtectSystem=strict`).

Code, model, config or unit changes restart the service; a dashboard-only change doesn't need one. `just status`, `just logs`, `just restart` and `just db-pull` work on the running service.

---

## Configuration

`detector/config.example.toml` is the local dev config (relative paths, default mic, API on `127.0.0.1:8090`, the mock's port, so `npx vite` in `dashboard/` proxies to the real detector). On the Pi, the `app` role renders `/etc/bark-detector/config.toml` with `device = 'bark_mic'`, absolute paths and `host = '0.0.0.0'`, `port = 8080`. The calibration values (`threshold`, `rms_floor`, `calm_s`, `min_hits`, `max_episode_s`) and the relay pin come from `ansible/group_vars/all.yml`: change them there and `just deploy`.

```toml
[audio]
device = ''                # '' = system default input; on the Pi: 'bark_mic'
rms_floor = 0.01           # loudness gate; 0 disables it

[model]
path = 'models/yamnet.tflite'
class_map = 'models/yamnet_class_map.csv'
bark_classes = ['Bark', 'Bow-wow', 'Yip']
threshold = 0.5
threads = 2

[episodes]
calm_s = 3.0
min_hits = 2
max_episode_s = 600

[relay]
pin = 17                   # BCM numbering; without gpiozero (laptop) relay changes are only logged
active_high = true

[storage]
db = 'data/barks.db'

[web]
host = '127.0.0.1'         # on the Pi: '0.0.0.0'
port = 8090
static = '../dashboard/dist'
```

---

## Dashboard

React + TypeScript + Vite in `dashboard/`. The detector serves the built version. For UI work without a mic, `dashboard/mock/server.ts` is an in-memory fake of the API: 90 days of fake history, a fake dog that barks 20 s out of every 90 s, working buttons.

| Route | Shows |
|---|---|
| `/` Live | animated dog (barking / awake / asleep), status, relay on/off, bark probability meter, **Stop relay**, **Test relay**, **Quiet mode**, last-24 h timeline, recent episodes |
| `/history`, `/history/:date` | the day's timeline; a month calendar shaded by number of episodes; that day's episode table |
| `/settings` | quiet hours, appearance (system / light / dark), language |

- **Libraries:** React Router, TanStack Query (polls `/api/state` every 2 s, episodes every 10 s), i18next (English and Slovak, with Slovak plurals), vite-plugin-pwa (installable, app shell works offline, never caches `/api`). No chart or UI library: the timeline, bars and the dog are plain HTML/SVG + CSS.
- **The dog** (`src/Dog.tsx`) is one SVG with three CSS-driven moods. With reduced motion on, the poses stay and the animations stop.
- **Themes:** every colour is a CSS `light-dark()` pair. It follows the OS unless forced in Settings. Amber means barking and the relay; indigo means quiet hours.

`just dev` (mock + UI), `just dev-pi` (UI against the real Pi), `just build` (→ `dashboard/dist`). To develop the UI against the real detector on your laptop: `just detect` in one terminal, `cd dashboard && npx vite` in another.

---

## Project layout

```
bark-detector/
├── README.md, NEXT_STEPS.md, justfile
├── docs/architecture.svg/.png
├── ansible/
│   ├── ansible.cfg, inventory.ini, site.yml
│   ├── group_vars/all.yml          # timezone, journald cap, sound card, mic gain, detector tuning
│   └── roles/
│       ├── base/                   # upgrade, timezone, NTP, journald, Tailscale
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
│   │   ├── store.py                # SQLite schema, reads, writes
│   │   └── web.py                  # Flask: HTTP API + built dashboard
│   └── tests/
│       ├── test_logic.py           # episode tracker, quiet schedule, alert rule
│       ├── test_api.py             # HTTP API + SQLite end to end
│       ├── test_model.py           # fixtures end to end
│       └── fixtures/               # dog-barking, speech, chainsaw, plane, birds, traffic (16 kHz WAV)
└── dashboard/
    ├── mock/server.ts              # fake API for UI work without a mic
    └── src/                        # main.tsx, api.ts, i18n.ts, theme.ts, time.ts, Dog.tsx,
                                    # components.tsx, pages/, locales/, styles.css
```

---

## Design decisions

- **Pretrained YAMNet instead of training a model.** It already knows `Bark`, `Bow-wow` and `Yip` from millions of clips; the TFLite file is 4 MB and needs only the small LiteRT runtime. No training data to collect. If false positives become a problem, train a tiny classifier on its 1024-number embeddings using clips from this device.
- **Our own small implementation, borrowing ideas.** From three existing projects: overlapping windows, classes looked up by name and the episode model from [barkdog](https://gitlab.com/lbstephane/barkdog); the loudness gate from [pdlje82/bark_detector](https://github.com/pdlje82/bark_detector). [woofalytics](https://github.com/mdoulaty/woofalytics) needs PyTorch, which is too heavy for 512 MB. None of them has GPIO, a database or this dashboard.
- **Python.** LiteRT, numpy, sounddevice and gpiozero are all first-class there; there's no good LiteRT runtime for Node.js on ARM.
- **SQLite, not InfluxDB.** A busy day is ~50 episodes, InfluxDB idles at 100–200 MB RAM, and the main query ("episodes between A and B") is plain SQL. SQLite is in Python's standard library and costs nothing when idle.
- **API in the same process as the detector.** The buttons drive the relay and the live view needs the current score; inside one process both are plain memory reads behind a lock, with no IPC. **Flask** over FastAPI: the detector is synchronous and runs the server on a thread, which is Flask's model; FastAPI would add uvicorn, an async event loop beside the blocking audio loop, and pydantic, for 7 small endpoints.
- **SD-card friendly.** No continuous audio recording, logs to a size-capped journald, database writes only when an episode closes or settings change.

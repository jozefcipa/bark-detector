# Bark Detector

A Raspberry Pi Zero 2 W listens to a microphone around the clock and recognises dog barks with Google's pretrained YAMNet sound classifier. Each bout of barking becomes an **episode** with a start, an end and a duration. A dashboard shows when the dog barked and for how long.

> **Status.** Working today: Pi provisioning (Ansible), the detection pipeline (mic or WAV → YAMNet → episodes, logged to the console, tested against real recordings) and the dashboard (against a mock API). Still to build: the GPIO LED/relay, SQLite storage, the Python API behind the dashboard and the systemd service. See [NEXT_STEPS.md](NEXT_STEPS.md).

![End-to-end flow](docs/architecture.png)

(Source: [`docs/architecture.svg`](docs/architecture.svg). It shows the full design, including the parts in NEXT_STEPS.)

---

## Quick start

Everything runs from your laptop through [`just`](https://github.com/casey/just). `just` with no arguments lists all recipes.

```bash
just detector-setup             # detector/.venv + download YAMNet into detector/models
just detect                     # listen on this machine's default mic, log hits and episodes (-v: every window)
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

Each kept episode has a start, end, duration, list of hits (`ts`, score) and peak score. The live loop currently logs them. Next they'll drive the LED and be stored in SQLite.

Latency from bark to "episode start" is at most one hop plus inference: **under a second**.

### Tests

`just test` runs:

- `detector/tests/test_logic.py`: the episode tracker on made-up hit sequences (pauses, calm timeout, dropped single hits, max length).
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
- **Later:** LED on GPIO17 (330 Ω to GND), then an opto-isolated relay module.

---

## The Pi: provisioning

`just provision` runs `ansible/site.yml` against the host in `ansible/inventory.ini`, as the `rpi` user with passwordless sudo. Extra arguments pass through (`just provision --check`, `just provision --tags audio`).

| Role | Does |
|---|---|
| `base` | apt upgrade; timezone (`Europe/Prague`) and NTP (the Pi has no clock battery); caps journald at 50 MB; installs Tailscale from its apt repo (joining stays manual) |
| `audio` | installs `alsa-utils`, `libportaudio2`, `libasound2-plugins`; writes `/etc/asound.conf` with `bark_mic`; sets mic capture gain and turns the card's auto gain control off; saves mixer levels with `alsactl store` (restored on boot) |

Settings live in `ansible/group_vars/all.yml`. **Mic gain** (`mic_capture_volume`, 0–35) is set there: try levels with `just mixer` and `just record`, then write the value into the file so the next provision keeps it. Auto gain control is off because it boosts the noise floor in silence and squashes loud barks, which makes scores unsteady.

**Tailscale** (one-time): `just tailscale-connect` prints a login URL to approve the Pi. `just tailscale-serve` publishes port 8080 at `https://bark-detector.<tailnet>.ts.net`, which the dashboard needs to be installable as an app (browsers only install PWAs over HTTPS).

Other Pi recipes: `just ssh`, `just record [seconds]`, `just mixer`, `just mixer-save`. `just status`, `just logs`, `just restart`, `just deploy` and `just db-pull` are for the detector service, which isn't deployed yet.

---

## Configuration

`detector/config.example.toml` is the local dev config (relative paths, default mic). On the Pi, Ansible will render `/etc/bark-detector/config.toml` with `device = 'bark_mic'` and absolute paths.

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
```

---

## Dashboard

React + TypeScript + Vite in `dashboard/`. It runs against `dashboard/mock/server.ts`, an in-memory fake of the detector's API: 30 days of fake history, a fake dog that barks 20 s out of every 90 s, working buttons. The mock is also the reference for the API the detector will serve.

| Route | Shows |
|---|---|
| `/` Live | animated dog (barking / awake / asleep), status, LED on/off, bark probability meter, **Stop LED**, **Test LED**, **Quiet mode**, last-24 h timeline, recent episodes |
| `/history`, `/history/:date` | the day's timeline; a month calendar shaded by number of episodes; that day's episode table |
| `/settings` | quiet hours, appearance (system / light / dark), language |

- **Libraries:** React Router, TanStack Query (polls `/api/state` every 2 s, episodes every 10 s), i18next (English and Slovak, with Slovak plurals), vite-plugin-pwa (installable, app shell works offline, never caches `/api`). No chart or UI library: the timeline, bars and the dog are plain HTML/SVG + CSS.
- **The dog** (`src/Dog.tsx`) is one SVG with three CSS-driven moods. With reduced motion on, the poses stay and the animations stop.
- **Themes:** every colour is a CSS `light-dark()` pair. It follows the OS unless forced in Settings. Amber means barking and the LED; indigo means quiet hours.

`just dev` (mock + UI), `just dev-pi` (UI against the real Pi), `just build` (→ `dashboard/dist`).

---

## Project layout

```
bark-detector/
├── README.md, NEXT_STEPS.md, justfile
├── docs/architecture.svg/.png
├── ansible/
│   ├── ansible.cfg, inventory.ini, site.yml
│   ├── group_vars/all.yml          # timezone, journald cap, sound card name, mic gain
│   └── roles/
│       ├── base/                   # upgrade, timezone, NTP, journald, Tailscale
│       └── audio/                  # asound.conf (bark_mic), mixer levels
├── detector/
│   ├── pyproject.toml              # numpy, sounddevice, ai-edge-litert
│   ├── config.example.toml
│   ├── models/                     # yamnet.tflite + class map (downloaded, gitignored)
│   ├── bark_detector/
│   │   ├── __main__.py             # CLI: listen (default) or classify
│   │   ├── listen.py               # live loop: capture, window, gate, model, tracker, stats
│   │   ├── classify.py             # WAV file -> per-window scores and top classes
│   │   ├── model.py                # YAMNet wrapper, bark classes by name, bark_score()
│   │   └── episodes.py             # episode state machine (no I/O)
│   └── tests/
│       ├── test_logic.py           # episode tracker
│       ├── test_model.py           # fixtures end to end
│       └── fixtures/               # dog-barking, speech, chainsaw, plane, birds, traffic (16 kHz WAV)
└── dashboard/
    ├── mock/server.ts              # fake API, also the API reference
    └── src/                        # main.tsx, api.ts, i18n.ts, theme.ts, time.ts, Dog.tsx,
                                    # components.tsx, pages/, locales/, styles.css
```

---

## Design decisions

- **Pretrained YAMNet instead of training a model.** It already knows `Bark`, `Bow-wow` and `Yip` from millions of clips; the TFLite file is 4 MB and needs only the small LiteRT runtime. No training data to collect. If false positives become a problem, train a tiny classifier on its 1024-number embeddings using clips from this device.
- **Our own small implementation, borrowing ideas.** From three existing projects: overlapping windows, classes looked up by name and the episode model from [barkdog](https://gitlab.com/lbstephane/barkdog); the loudness gate from [pdlje82/bark_detector](https://github.com/pdlje82/bark_detector). [woofalytics](https://github.com/mdoulaty/woofalytics) needs PyTorch, which is too heavy for 512 MB. None of them has GPIO, a database or this dashboard.
- **Python.** LiteRT, numpy, sounddevice and gpiozero are all first-class there; there's no good LiteRT runtime for Node.js on ARM.
- **SQLite, not InfluxDB** (planned). A busy day is ~50 episodes, InfluxDB idles at 100–200 MB RAM, and the main query ("episodes between A and B") is plain SQL.
- **Dashboard in the same process as the detector** (planned). The buttons drive the LED and the live view needs the current score; inside one process both are plain memory reads, with no IPC.
- **SD-card friendly.** No continuous audio recording, logs to a size-capped journald, database writes only on hits, episode close and settings changes.

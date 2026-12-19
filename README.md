# Bark Detector

A Raspberry Pi Zero 2 W listens to a microphone around the clock and recognises dog barks with Google's pretrained YAMNet sound classifier. Each bout of barking becomes an **episode** with a start, an end and a duration. Once an episode has gone on for a few seconds (5 s by default), a GPIO pin drives a relay until it ends. Episodes are stored in SQLite, and a dashboard shows when the dog barked and for how long, with controls to stop the relay, enable quiet mode (automatic every night) and test it.

![End-to-end flow](docs/architecture.png)

---

## Quick start

Everything runs from your laptop through [`just`](https://github.com/casey/just). `just` with no arguments lists all recipes.

```bash
just detector-setup             # detector/.venv + download YAMNet into detector/models
just build && just detect       # listen on this machine's default mic; dashboard + API at http://localhost:8090 (-v: near misses, bark 0.1+)
just classify tests/fixtures/dog-barking.wav   # score a 16 kHz mono WAV (path relative to detector/)
just test                       # dashboard + detector tests

just install && just dev        # dashboard + mock API at http://localhost:5173

just provision                  # configure the Pi with Ansible
just deploy                     # ship the detector to the Pi
just codes add <name>           # dashboard access code for one person (also: codes list, codes rm <name>)
```

The dashboard asks for an access code; the fake API's is `dev`, and `just detect codes add me` makes one for the real detector on your laptop.

## Wiring

![Wiring: status LED on pins 8 and 6, relay on pins 37 and 39 with VCC on pin 2, microphone through a USB sound card on the data USB port](docs/wiring.svg)

## How detection works

![Pipeline: microphone, ALSA bark_mic, sounddevice, sliding window, loudness gate, YAMNet, bark score, episode tracker](docs/pipeline.svg)

### 1. 16 kHz mono audio

YAMNet expects **16 000 samples per second, one channel, floats in [-1, 1]**.

- **Live.** The USB sound card only records at 44.1 or 48 kHz, so `/etc/asound.conf` (Ansible `audio` role) defines a virtual input `bark_mic`: `dsnoop` shares the real card (so `arecord` can listen alongside the detector) and `plug` resamples 48 → 16 kHz with `speexrate` and converts to float32. The detector reads it with `sounddevice` (PortAudio), `stream.read(8000)` in a loop: each call blocks until the next 0.5 s has arrived. PortAudio buffers while the model runs; an overflow is logged. On a laptop, `device = ''` means the default mic.
- **WAV file** (`classify`, tests). Must already be 16 kHz mono 16-bit (`ffmpeg -i in.mp3 -ar 16000 -ac 1 out.wav`); samples are divided by 32768.

### 2. Sliding window

YAMNet classifies one **0.975 s** chunk (**15 600 samples**) at a time. The detector advances by a **0.5 s hop (8000 samples)**, so windows overlap by ~49 %:

![Three 0.975 s windows starting 0.5 s apart; a bark that straddles the end of window 1 sits fully inside window 2](docs/windows.svg)

A bark lasts 0.1–0.3 s, so with this overlap every bark lands fully inside at least one window. Live, a buffer always holds the last 0.975 s (starting as silence); from a file, windows are slices every 8000 samples (a trailing partial window is ignored, a too-short file is padded). Each window's `ts` is the time of its first sample.

### 3. Loudness gate (live only)

If the window's **RMS** is below `rms_floor` (default 0.01, about −40 dBFS), it counts as "no bark" without running the model, so a quiet night costs almost no CPU. `classify` and the tests skip the gate.

### 4. YAMNet

[YAMNet](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) is Google's sound classifier trained on [AudioSet](https://research.google.com/audioset/) (~2 million labelled YouTube clips, **521 classes**). We run its 4 MB TFLite build with LiteRT (`ai-edge-litert`), no TensorFlow. Per window it computes a 96 × 64 log-mel spectrogram (25 ms frames every 10 ms, 64 bands from 125 to 7500 Hz), runs it through MobileNet into a **1024-number embedding**, and a dense layer with a **sigmoid** scores each class.

The sigmoid scores **each class independently**: several can be high at once. A bark window scores `Animal 0.99`, `Dog 0.98` and `Bark 0.92` together, because AudioSet labels a bark with its parent classes too.

### 5. Bark score and hit

```python
bark_score = max(scores[c] for c in ['Bark', 'Bow-wow', 'Yip'])
hit = bark_score >= threshold   # default 0.5
```

Classes are looked up **by name** in `yamnet_class_map.csv`, never by hard-coded index. `Dog` and `Animal` are left out on purpose: they fire on whining, howling and other animals (the birds clip scores 0.96 `Animal`, 0.00 bark).

### 6. Episode tracker

`episodes.py` is a small state machine (no I/O) that turns noisy hits into episodes:

- **Idle + hit** → an episode starts at this window's `ts`.
- **Barking + hit** → extend it.
- **No hit for the bark gap** (3 s by default, set in the dashboard) → close it, ending at the last hit + 0.975 s.
- **Fewer than `min_hits`** (2) → dropped as a probable false positive.
- **Longer than `max_episode_s`** (10 min) → force-closed, so the relay can't stay on forever.

A closed episode (start, end, duration, hits, peak score) is saved to SQLite with three flags from `Alert`: quiet, relay stopped, ended before the relay delay. A bark becomes an episode start in **under a second**; the relay then waits for the relay delay.

---

## More

- [dashboard/README.md](dashboard/README.md): the dashboard, the relay and quiet mode controls, access codes, UI development.
- [ansible/README.md](ansible/README.md): the hardware, provisioning the Pi, power cuts, day-to-day commands.

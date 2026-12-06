# Bark Detector

A Raspberry Pi Zero 2 W listens to a microphone around the clock and recognises dog barks with Google's pretrained YAMNet sound classifier. Each bout of barking becomes an **episode** with a start, an end and a duration. Once an episode has gone on for a few seconds (5 s by default), a GPIO pin drives a relay until it ends. Episodes are stored in SQLite, and a dashboard shows when the dog barked and for how long, with controls to stop the relay, enable quiet mode (automatic every night) and test it.

> **Status.** Working on a laptop: the whole detector (mic → YAMNet → episodes → relay + SQLite + dashboard API), tested against real recordings. Working on the Pi: provisioning (Ansible), the audio device and the `app` role that deploys the detector as a systemd service (not yet run on the Pi). Still to do: a working mic on the Pi, calibration and wiring the relay. See [NEXT_STEPS.md](NEXT_STEPS.md).

![End-to-end flow](docs/architecture.png)

(Source: [`docs/architecture.svg`](docs/architecture.svg).)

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

---

## How detection works

The whole path from sound to episode, with the file that does each step:

![Pipeline: microphone, ALSA bark_mic, sounddevice, sliding window, loudness gate, YAMNet, bark score, episode tracker](docs/pipeline.svg)

### 1. Getting 16 kHz mono audio

YAMNet expects **16 000 samples per second, one channel, as floats in [-1, 1]**. Where they come from depends on the input:

**From the microphone (live).** The USB sound card only records at 44.1 or 48 kHz. ALSA, the Linux sound layer, converts it on the way in. `/etc/asound.conf` (from the Ansible `audio` role) defines a virtual input called `bark_mic` made of two stages:

- `dsnoop` opens the real card (`hw:CARD=Device`, 48 kHz, 16-bit, mono) and shares it, so the detector and `arecord` can listen at the same time.
- `plug` converts whatever a program asks for. The detector asks for 16 kHz float32, so `plug` resamples 48 → 16 kHz with the `speexrate` resampler (which low-pass filters properly instead of just dropping samples) and converts the integers to floats.

The detector opens that device with `sounddevice` (a Python wrapper around the PortAudio C library) and calls `stream.read(8000)` in a loop. Each call **blocks until the next 8000 samples (0.5 s) have arrived** and returns them as a float32 array. PortAudio keeps buffering in the background while the model runs, so no audio is lost unless processing falls behind for long enough to overflow that buffer. When that happens a warning is logged.

On a laptop, `device = ''` in the config means the system default mic. macOS does the resampling instead of ALSA.

**From a WAV file (`classify`, tests).** The whole file is read into memory with Python's `wave` module. It must already be 16 kHz mono 16-bit (`ffmpeg -i in.mp3 -ar 16000 -ac 1 out.wav` converts anything). The 16-bit integers are divided by 32768 to get floats in [-1, 1]: the same format the mic path produces.

### 2. The sliding window

YAMNet classifies one **0.975 s** chunk at a time: exactly **15 600 samples**. The detector advances by a **hop of 0.5 s (8000 samples)**, so consecutive windows overlap by 7600 samples (~49 %):

![Three 0.975 s windows starting 0.5 s apart; a bark that straddles the end of window 1 sits fully inside window 2](docs/windows.svg)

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
- **Barking, no hit for the bark gap** (3 s of silence by default, set in the dashboard; internally `calm_s` = gap + one window, since hits are window starts) → close it. It ends at the last hit + 0.975 s (the end of that window).
- **Fewer than `min_hits`** (2) when it closes → dropped as a probable false positive.
- **Longer than `max_episode_s`** (10 min) → force-closed, so a relay driven by it can't stay on forever.

Each kept episode has a start, end, duration, list of hits (`ts`, score) and peak score. When it closes, `listen.py` saves it to SQLite together with three flags from `Alert` (was it quiet, was Stop relay pressed, did it end before the relay delay). After every window, `Alert` gets the latest score, whether an episode is open and how long it has barked.

Latency from bark to "episode start" is at most one hop plus inference: **under a second**. The relay then waits for the relay delay.

---

## More

- [dashboard/README.md](dashboard/README.md): the dashboard, the relay and quiet mode controls, access codes, UI development.
- [ansible/README.md](ansible/README.md): the hardware, provisioning the Pi, power cuts, day-to-day commands.
- [CLAUDE.md](CLAUDE.md): implementation details (API, storage, tests, the `app` role, design decisions).

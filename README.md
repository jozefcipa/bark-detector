# Bark Detector

A Raspberry Pi Zero 2 W listens to a microphone around the clock and recognises dog barks with Google's pretrained YAMNet sound classifier. Each bout of barking becomes an **episode** with a start, an end and a duration. While an episode lasts, a GPIO pin drives a relay. Episodes are stored in SQLite, and a dashboard shows when the dog barked and for how long, with controls to stop the relay, enable quiet mode (automatic every night) and test it.

> **Status.** Working on a laptop: the whole detector (mic → YAMNet → episodes → relay + SQLite + dashboard API), tested against real recordings. Working on the Pi: provisioning (Ansible), the audio device and the `app` role that deploys the detector as a systemd service (not yet run on the Pi). Still to do: a working mic on the Pi, calibration and wiring the relay. See [NEXT_STEPS.md](NEXT_STEPS.md).

![End-to-end flow](docs/architecture.png)

(Source: [`docs/architecture.svg`](docs/architecture.svg). It shows the full design, including the parts in NEXT_STEPS.) Implementation details (API, storage, tests, the `app` role, design decisions) are in [CLAUDE.md](CLAUDE.md).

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
- **Barking, no hit for `calm_s`** (3 s) → close it. It ends at the last hit + 0.975 s (the end of that window).
- **Fewer than `min_hits`** (2) when it closes → dropped as a probable false positive.
- **Longer than `max_episode_s`** (10 min) → force-closed, so a relay driven by it can't stay on forever.

Each kept episode has a start, end, duration, list of hits (`ts`, score) and peak score. When it closes, `listen.py` saves it to SQLite together with two flags from `Alert` (was it quiet, was Stop relay pressed). After every window, `Alert` gets the latest score and whether an episode is open.

Latency from bark to "episode start" and relay on is at most one hop plus inference: **under a second**.

---

## Relay and quiet mode

The relay is on while an episode lasts, unless quiet mode is on or Stop relay was pressed during it. Test turns it on regardless.

| Control | Behaviour |
|---|---|
| **Episode** | Relay turns on at the first hit and **stays on for the whole episode**, until 3 s of calm (or the 10 min limit). |
| **Stop relay** | Turns the relay off right away and keeps it off **for the rest of the current episode**. Detection and recording carry on; the next episode turns it on again. Ignored while the relay is off or a test is running. |
| **Quiet mode** | While quiet, the relay never turns on. Detection and recording carry on; episodes are saved with `quiet = 1` and shown greyed out. |
| **Nightly schedule** | Quiet between `quiet_from` and `quiet_to` (default 22:00–07:00, may cross midnight), in the Pi's local time. Set in the dashboard (Settings). |
| **Manual quiet toggle** | Flips the current state **until the next schedule boundary**, like a thermostat override. Quiet on at 15:00 lasts until 22:00, where the schedule takes over (and stays quiet until 07:00). Quiet off at 23:00 lasts until 07:00. Toggling back to what the schedule says simply clears the override. |
| **Test relay** | On for 3 s, then back to the rule. Works in quiet mode. Creates no episode. |

Each saved episode records whether quiet mode was on and whether Stop relay was pressed, so the history answers "why was the relay off at 14:02?".

---

## Hardware

- **Raspberry Pi Zero 2 W** (4× Cortex-A53, 512 MB RAM) running Raspberry Pi OS Lite 64-bit (Trixie), 2.5 A power supply.
- **Vention USB external sound card** (black metal, C-Media chip). USB Audio Class, so no driver: Linux's `snd-usb-audio` handles it. It has **two 3-pole jacks: pink = mic, green = headphones**. ALSA calls it `Device`. Connected through a micro-USB OTG adapter.
- **Microphone:** anything with a **3-pole plug** goes straight into the pink jack. A **4-pole phone mic** (lavalier, EarPods) does not: in a 3-pole socket its mic contact touches ground and it records pure silence. It needs a headset splitter (one 4-pole socket → pink + green 3-pole plugs). A plain 4-to-3-pole reducer doesn't work either.
- **Relay:** an opto-isolated relay module that switches on 3.3 V logic, IN on GPIO26 (physical pin 37, GND on pin 39). For bench testing, an LED with a 330 Ω resistor works in its place.
- **Status LED:** LED + 330 Ω on GPIO14 (physical pin 8, GND on pin 6): 3 blinks when the detector starts, then 1 every 30 s while it runs. GPIO14 is also UART TX, so keep the serial port off.

---

## The Pi

`just provision` builds the dashboard and runs the whole Ansible playbook against the host in `ansible/inventory.ini` (the `rpi` user, passwordless sudo). `just deploy` ships only the detector. Extra arguments pass through: `just provision --check`, `just provision --tags audio`.

| Role | Does |
|---|---|
| `base` | apt upgrade, timezone + NTP, journald capped at 50 MB, Tailscale installed |
| `audio` | the `bark_mic` ALSA device (48 → 16 kHz, shareable), mic gain, auto gain control off |
| `app` | the detector as the `bark-detector` systemd service: starts on boot, restarts on failure, database in `/var/lib/bark-detector` |

All settings live in `ansible/group_vars/all.yml`: mic gain and the detector's calibration values (`threshold`, `rms_floor`, `calm_s`, `min_hits`), and `detector_verbose` for a calibration run: near misses (bark score 0.1+, with the top class) and a per-minute max go to `/var/lib/bark-detector/calibration.log`, since the Pi's journal lives in RAM. Change them there, then `just provision` / `just deploy`.

The commands below reach the Pi by its Tailscale name, `bark-detector`; until it has joined the tailnet, use your SSH alias instead.

- **Mic gain:** try levels with `ssh -t bark-detector alsamixer` and a test recording (`ssh bark-detector arecord -D bark_mic -f S16_LE -r 16000 -c 1 -d 10 -t wav - > clip.wav`), then write the value into `mic_capture_volume`.
- **Tailscale** (one-time): `ssh -t bark-detector sudo tailscale up` prints a login URL to approve the Pi. `ssh bark-detector sudo tailscale serve --bg 8080` serves the dashboard at `https://bark-detector.<tailnet>.ts.net`, needed to install it as an app (PWAs need HTTPS).
- **Logs:** `ssh bark-detector journalctl -u bark-detector -f`
- **Database backup:** `scp bark-detector:/var/lib/bark-detector/barks.db .`

---

## Dashboard

React + TypeScript + Vite in `dashboard/`, served by the detector at `http://<pi>:8080` (`http://localhost:8090` on a laptop).

| Route | Shows |
|---|---|
| `/` Live | animated dog, status, relay on/off, bark probability, **Stop relay**, **Test relay**, **Quiet mode**, last-24 h timeline, recent episodes |
| `/history` | a day's timeline, a month calendar shaded by number of episodes, that day's episodes |
| `/settings` | quiet hours, appearance (system / light / dark), language (English, Slovak) |

`just dev` runs the UI against a fake API (fake history, a fake dog that barks 20 s out of every 90 s); its access code is `dev`. The real detector asks everyone for a code from `just codes add <name>`, on your laptop too (`just detect codes add me`). Against the real detector on your laptop: `just detect` in one terminal, `cd dashboard && npx vite` in another. Against the Pi: `cd dashboard && API_URL=http://bark-detector:8080 npx vite`.

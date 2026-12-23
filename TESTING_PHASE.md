# Testing phase

A few days of real use on the Pi to calibrate `threshold`, `rms_floor` and `min_hits` (the longest pause between barks is a dashboard setting) (step 6 in `NEXT_STEPS.md`). Delete this file once calibration is done.

## Setup at the start

- Pi Zero 2 W, reached as `ssh bark`.
- Mic: the Mozos LAVMIC1 lavalier (4-pole) through a headset splitter into the Vention card's pink jack. Gain `mic_capture_volume: 35` (the maximum).
- Status LED + resistor on GPIO14 (physical pin 8, GND on pin 6): a blink every 5 s for the first 30 s after the service starts, then 1 every 30 s, so a glance shows it's alive (`led_heartbeat_s`); fast blinking while an episode is open (from its 2nd hit).
- Relay: GPIO26 (physical pin 37, GND on pin 39), nothing wired yet; `pinctrl get 26` shows its state.
- `ansible/group_vars/all.yml`: `detector_threshold: 0.5`, `detector_rms_floor: 0.001`, `detector_min_hits: 2`, `detector_verbose: true`.

### What the bench tests showed

| Clip | Level | Bark score |
|---|---|---|
| Snaps next to the mic, gain 20 | -40 to -46 dBFS | 0.00 (Hands, Finger snapping 1.00) |
| Phone barking in the next room, gain 20 | ~-64 dBFS, silence ~-75 | 0.02 max |
| Phone at full volume, 50 cm, gain 20 | ~-66 dBFS | 0.04 max |
| Same, gain 35 | -52 to -56 dBFS | **0.41** max (Dog 0.67) |
| Same, boosted +12 / +20 / +26 dB in software | | no window reaches 0.5 |

The lavalier is made for a voice at ~20 cm and is quiet across a room; digital gain raises the noise as much as the bark. A phone speaker is a weak stand-in for a real dog (less bass, quieter), so this run is the real test. If real barks also stay under 0.5, move the mic closer to where the dog barks or get an omnidirectional USB mic.

## Start

```
just provision   # whole playbook: mic gain (audio role) + app, systemd unit enabled and started with -v --log-file
```

Later config or code changes only need `just deploy` (the `app` role; restarts the service when something changed).

Then open `http://bark:8080` and press Test to check the relay LED.

## What gets logged

The Pi's journal lives in RAM (`Storage=volatile`), so a reboot would lose it. With `detector_verbose: true`, the service also appends its log to `/var/lib/bark-detector/calibration.log` on the SD card (well under 1 MB a day):

```
2026-12-06 14:20:01,123 INFO stats: 120 windows, 85% gated, inference avg 95 ms, max rms 0.0123, max bark 0.41
2026-12-06 14:20:13,456 DEBUG rms 0.0081 bark 0.33 top Dog 0.67
2026-12-06 14:20:14,002 INFO episode start, hit bark 0.62
2026-12-06 14:20:14,502 INFO hit bark 0.71
2026-12-06 14:20:19,010 INFO episode: 5.5 s, 4 hits, peak 0.71
2026-12-06 14:21:02,000 INFO episode dropped: fewer than 2 hits
```

- `stats` every minute: windows, % skipped by the loudness gate, inference time, and the minute's loudest window and highest bark score. A full timeline even when nothing happens.
- `DEBUG` near misses: every window with a bark score of 0.1+, with its loudness and YAMNet's top class. Shows real barks scoring under the threshold and what causes false hits.
- Hits, episodes and dropped episodes.

## While it runs

Write down rough times when you **know** the dog barked (or that something loud happened: doorbell, TV, vacuum), e.g. `Sat ~14:20 doorbell, dog barked ~10 s`. Without that, a quiet log can't tell missed barks from silence.

## Collect

```
scp bark:/var/lib/bark-detector/calibration.log .
```

Hand over the log and the notes. The analysis looks at:

- real barks: their scores, and whether they cleared `threshold` and the `rms_floor` gate;
- false hits: their top classes (candidates for exclusion classes later);
- episodes split by pauses or dropped by `min_hits` (tune the longest pause in Settings, `min_hits`);
- inference time against N1 (< 50 % of one core): at 2 windows a second, 100 ms average is ~20 % of a core when nothing is gated. RAM and CPU time: `ssh bark systemctl status bark-detector`.

## End

Set `detector_verbose: false` in `ansible/group_vars/all.yml`, put in the calibrated values, then `just deploy`. Delete `calibration.log` on the Pi (`ssh bark sudo rm /var/lib/bark-detector/calibration.log`) and this file.

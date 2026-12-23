"""Live loop: mic -> sliding window -> RMS gate -> YAMNet -> episode tracker -> relay + SQLite.
The web API runs on its own thread and talks to the same Alert and Store."""
import logging
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

import numpy as np

from .episodes import Episode, EpisodeTracker
from .alert import Alert
from .led import Led
from .relay import Relay
from .model import HOP, SAMPLE_RATE, WINDOW, WINDOW_S, Yamnet, load_model
from .store import Store
from .web import serve

log = logging.getLogger('bark_detector')
STATS_EVERY_S = 60
MIC_RETRY_S = 5  # between attempts to open the mic
NEAR_MISS = 0.1  # verbose logs every window scoring at least this, with its top class


@dataclass
class Stats:
    """Periodic counters: how much the RMS gate skips and how long inference takes."""
    windows: int = 0
    gated: int = 0
    infer_s: float = 0.0
    max_rms: float = 0.0
    max_bark: float = 0.0
    report_at: float = field(default_factory=lambda: time.monotonic() + STATS_EVERY_S)

    def maybe_report(self) -> None:
        if time.monotonic() < self.report_at:
            return
        ran = self.windows - self.gated
        log.info('stats: %d windows, %d%% gated, inference avg %.0f ms, max rms %.4f, max bark %.2f',
                 self.windows, 100 * self.gated // self.windows, 1000 * self.infer_s / ran if ran else 0,
                 self.max_rms, self.max_bark)
        self.windows = self.gated = 0
        self.infer_s = self.max_rms = self.max_bark = 0.0
        self.report_at += STATS_EVERY_S


def sliding_windows(stream) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (window start ts, WINDOW samples) every HOP samples read from the stream."""
    buf = np.zeros(WINDOW, dtype=np.float32)
    while True:
        block, overflowed = stream.read(HOP)
        if overflowed:
            log.warning('audio overflow: inference is falling behind')
        buf = np.concatenate((buf[HOP:], block[:, 0]))
        yield time.time() - WINDOW_S, buf


def score_window(model: Yamnet, window: np.ndarray, rms_floor: float, stats: Stats) -> float:
    """Bark score for one window; quiet windows below rms_floor skip inference and score 0."""
    stats.windows += 1
    rms = float(np.sqrt(np.mean(window ** 2)))
    stats.max_rms = max(stats.max_rms, rms)
    if rms < rms_floor:
        stats.gated += 1
        return 0.0
    t0 = time.perf_counter()
    scores = model.scores(window)
    score = model.bark_score(scores)
    stats.infer_s += time.perf_counter() - t0
    stats.max_bark = max(stats.max_bark, score)
    if score >= NEAR_MISS:
        top = int(scores.argmax())
        log.debug('rms %.4f bark %.2f top %s %.2f', rms, score, model.names[top], scores[top])
    return score


def track(tracker: EpisodeTracker, ts: float, score: float, threshold: float) -> Episode | None:
    """Feed one window to the tracker and log hits, kept episodes and dropped ones."""
    hit = score >= threshold
    was_barking = tracker.current is not None
    ep = tracker.update(ts, score, hit)
    if hit:
        log.info('%s bark %.2f', 'hit' if was_barking else 'episode start, hit', score)
    if ep:
        log.info('episode: %.1f s, %d hits, peak %.2f', ep.duration, len(ep.hits), ep.peak)
    elif was_barking and tracker.current is None:
        log.info('episode dropped: fewer than %d hits', tracker.min_hits)
    return ep


def listen(cfg: dict) -> None:
    import sounddevice as sd  # needs PortAudio, so only import when listening

    model = load_model(cfg)
    threshold = cfg['model']['threshold']
    rms_floor = cfg['audio']['rms_floor']
    stats = Stats()

    store = Store(cfg['storage']['db'])
    rc = cfg['relay']
    s = store.settings()  # quiet hours and relay timing are set in the dashboard
    alert = Alert(Relay(rc['pin'], rc['active_high']), s['quiet_from'], s['quiet_to'],
                  float(s['relay_delay_s']), float(s['bark_gap_s']), float(s['relay_hold_s']))
    tracker = EpisodeTracker(window_s=WINDOW_S, **cfg['episodes'] | {'calm_s': 0})
    lc = cfg['led']
    led = Led(lc['pin'], lc['active_high'], lc['heartbeat_s'])
    wc = cfg['web']
    serve(wc['host'], wc['port'], wc['static'], alert, store, cfg.get('build', {}))

    def step(ts: float, score: float) -> None:
        """One hop: tracker -> save a closed episode -> relay rule -> LED."""
        # hits are window starts: a pause of bark_gap_s silence means that much after the last hit window
        tracker.calm_s = alert.bark_gap_s + WINDOW_S
        ep = track(tracker, ts, score, threshold)
        if ep:
            # flags still describe the closed episode: alert.update() below resets them on the next start.
            # Saved off the audio thread: an SD-card fsync can stall for most of a second and overflow
            # the mic buffer. Not a daemon, so a SIGTERM exit still finishes the write.
            threading.Thread(target=store.save_episode, args=(ep, *alert.episode_flags()),
                             name='save-episode').start()
        cur = tracker.current
        alert.update(score, cur.start if cur else None, cur.last_hit + WINDOW_S - cur.start if cur else 0.0,
                     kept=ep is not None)
        # from min_hits on, like a kept episode: a single stray hit doesn't set it blinking
        led.barking = cur is not None and len(cur.hits) >= tracker.min_hits

    def mic_lost(e: Exception) -> None:
        """Close any open episode as if barking stopped, report it, wait, and rescan the sound cards."""
        if tracker.current:
            step(tracker.current.last_hit + tracker.calm_s, 0.0)
        if alert.mic_ok:
            log.error('microphone unavailable, retrying every %g s: %s', MIC_RETRY_S, e)
            alert.set_mic(False)
        time.sleep(MIC_RETRY_S)
        alert.update(0.0, None)  # keeps the relay rule running, so a hold or test still ends
        sd._terminate()  # PortAudio lists devices once at start: re-init to see a card plugged in since
        sd._initialize()

    # The dashboard keeps running without a mic (it shows that), so a USB hiccup isn't a crash loop.
    device = cfg['audio']['device'] or None
    while True:
        try:
            stream = sd.InputStream(device=device, samplerate=SAMPLE_RATE, channels=1, dtype='float32',
                                    blocksize=HOP)
        except (sd.PortAudioError, ValueError) as e:  # ValueError: no device by that name
            mic_lost(e)
            continue
        try:  # around the with too: closing a stream whose card is gone can raise as well
            with stream:
                log.info('listening on %s, threshold %.2f, rms floor %.3f', device or 'default input',
                         threshold, rms_floor)
                alert.set_mic(True)
                for ts, window in sliding_windows(stream):
                    step(ts, score_window(model, window, rms_floor, stats))
                    stats.maybe_report()
        except sd.PortAudioError as e:
            mic_lost(e)

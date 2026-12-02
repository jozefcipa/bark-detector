"""LED controller: one rule decides the pin.

    led_on = test_active or (episode_active and not quiet and not stopped_this_episode)

quiet comes from the nightly schedule, or from a manual override that lasts until the next
schedule boundary. Times are local (the Pi's system timezone); timestamps are unix seconds.
"""
import logging
import math
import threading
import time
from datetime import datetime, timedelta

log = logging.getLogger('bark_detector')
DAY = timedelta(days=1)
TEST_S = 3.0  # Test LED duration


def parse_hm(hm: str) -> tuple[int, int]:
    h, m = hm.split(':')
    return int(h), int(m)


def quiet_windows(start: float, end: float, quiet_from: str, quiet_to: str) -> list[tuple[float, float]]:
    """Quiet-hours windows clipped to [start, end]. They may cross midnight; equal from/to = schedule off."""
    if quiet_from == quiet_to:
        return []
    fh, fm = parse_hm(quiet_from)
    th, tm = parse_hm(quiet_to)
    overnight = (th, tm) <= (fh, fm)
    windows = []
    # start a day early so a window that began yesterday evening is included
    day = datetime.fromtimestamp(start).date() - DAY
    while datetime(day.year, day.month, day.day).timestamp() < end:
        end_day = day + DAY if overnight else day
        # naive local datetimes, so DST changes are handled by .timestamp()
        a = max(datetime(day.year, day.month, day.day, fh, fm).timestamp(), start)
        b = min(datetime(end_day.year, end_day.month, end_day.day, th, tm).timestamp(), end)
        if a < b:
            windows.append((a, b))
        day += DAY
    return windows


def in_schedule(t: float, quiet_from: str, quiet_to: str) -> bool:
    return any(a <= t < b for a, b in quiet_windows(t - 1, t + 1, quiet_from, quiet_to))


def boundaries(t: float, quiet_from: str, quiet_to: str) -> list[float]:
    """Schedule start/end times after t, within the next 3 days."""
    return sorted(x for w in quiet_windows(t, t + 3 * 86400, quiet_from, quiet_to) for x in w if x > t)


def make_output(pin: int, active_high: bool):
    """gpiozero output, forced off. None when gpiozero isn't installed (dev laptop): LED is only logged."""
    try:
        from gpiozero import OutputDevice
    except ImportError:
        log.warning('gpiozero not installed: LED changes are only logged')
        return None
    return OutputDevice(pin, active_high=active_high, initial_value=False)


class Led:
    """Thread-safe: the audio loop calls update() every hop, web requests call the controls."""

    def __init__(self, quiet_from: str, quiet_to: str, output=None, clock=time.time):
        self.lock = threading.Lock()
        self.quiet_from, self.quiet_to = quiet_from, quiet_to
        self.output = output
        self.clock = clock
        self.override: bool | None = None  # manual quiet state, until override_until
        self.override_until = 0.0
        self.episode_start: float | None = None
        self.stopped = False  # Stop LED pressed during the current episode
        self.ep_quiet = False  # quiet at any point during the current episode
        self.test_until = 0.0
        self.score = 0.0
        self.on = False

    def _quiet(self, t: float) -> tuple[bool, str | None, float | None]:
        if self.override is not None and t >= self.override_until:
            self.override = None
        scheduled = in_schedule(t, self.quiet_from, self.quiet_to)
        manual = self.override is not None
        # an override lasts until the next boundary, after which the schedule keeps the same state
        # until the boundary after that, so the visible state flips at b[1]
        b = boundaries(t, self.quiet_from, self.quiet_to)
        i = 1 if manual else 0
        quiet = self.override if manual else scheduled
        reason = 'manual' if manual else 'schedule' if scheduled else None
        return quiet, reason, b[i] if len(b) > i else None

    def _apply(self, t: float) -> None:
        quiet = self._quiet(t)[0]
        active = self.episode_start is not None
        if active and quiet:
            self.ep_quiet = True
        on = t < self.test_until or (active and not quiet and not self.stopped)
        if on != self.on:
            self.on = on
            log.info('LED %s', 'on' if on else 'off')
            if self.output is not None:
                self.output.value = on

    def _state(self, t: float) -> dict:
        self._apply(t)
        quiet, reason, until = self._quiet(t)
        active = self.episode_start is not None
        return {
            'barking': active,
            'episode_start': self.episode_start,
            'score': self.score,
            'led_on': self.on,
            'led_stopped': active and self.stopped,
            'test_active': t < self.test_until,
            'quiet': quiet,
            'quiet_reason': reason,
            'quiet_until': until,
            'quiet_from': self.quiet_from,
            'quiet_to': self.quiet_to,
        }

    def update(self, score: float, episode_start: float | None) -> None:
        """Called every audio hop with the latest score and the open episode's start (None when idle)."""
        with self.lock:
            self.score = score
            if episode_start is not None and episode_start != self.episode_start:
                self.stopped = self.ep_quiet = False
            self.episode_start = episode_start
            self._apply(self.clock())

    def episode_flags(self) -> tuple[bool, bool]:
        """(quiet, led_stopped) for the episode that is open or just closed. Read before the next update()."""
        with self.lock:
            return self.ep_quiet, self.stopped

    def state(self) -> dict:
        with self.lock:
            return self._state(self.clock())

    def stop(self) -> dict:
        with self.lock:
            t = self.clock()
            if self.on and t >= self.test_until:
                self.stopped = True
            return self._state(t)

    def test(self) -> dict:
        with self.lock:
            t = self.clock()
            self.test_until = t + TEST_S
            return self._state(t)

    def set_quiet(self, on: bool) -> dict:
        with self.lock:
            t = self.clock()
            self.override = None if on == in_schedule(t, self.quiet_from, self.quiet_to) else on
            b = boundaries(t, self.quiet_from, self.quiet_to)
            self.override_until = b[0] if b else math.inf
            return self._state(t)

    def set_schedule(self, quiet_from: str, quiet_to: str) -> dict:
        with self.lock:
            self.quiet_from, self.quiet_to = quiet_from, quiet_to
            self.override = None
            return self._state(self.clock())

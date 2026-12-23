"""Decides when the relay should be on. One rule:

    relay_on = test_active
          or (not quiet and not stopped
              and ((episode_active and barked_s >= relay_delay_s) or now < held_until))

barked_s is how long the open episode has been barking so far (its duration if it closed now),
so short outbursts never turn the relay on. When an episode that had the relay on ends, the relay
stays on for relay_hold_s more (held_until); an episode starting inside that time keeps it on
without waiting for relay_delay_s, and its end starts the hold over if it was kept (not dropped as
a stray hit). Stop ends the hold too. bark_gap_s (the longest pause that still counts as one
episode) is only kept here with the other dashboard settings; the audio loop hands it to the tracker.

quiet comes from the nightly schedule, or from a manual override that lasts until the next
schedule boundary. Times are local (the Pi's system timezone); timestamps are unix seconds.
Driving the pin is relay.py's job.
"""
import math
import threading
import time
from datetime import datetime, timedelta

from .relay import Relay

DAY = timedelta(days=1)
TEST_S = 3.0  # Test duration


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


class Alert:
    """Thread-safe: the audio loop calls update() every hop, web requests call the controls."""

    def __init__(self, relay: Relay, quiet_from: str, quiet_to: str, relay_delay_s: float = 0,
                 bark_gap_s: float = 3, relay_hold_s: float = 0, clock=time.time):
        self.lock = threading.Lock()
        self.relay = relay
        self.quiet_from, self.quiet_to = quiet_from, quiet_to
        self.relay_delay_s = relay_delay_s
        self.bark_gap_s = bark_gap_s
        self.relay_hold_s = relay_hold_s
        self.held_until = 0.0  # relay kept on after an episode ended, until then
        self.clock = clock
        self.override: bool | None = None  # manual quiet state, until override_until
        self.override_until = 0.0
        self.episode_start: float | None = None
        self.barked_s = 0.0  # the open episode's duration so far
        self.ep_delayed = True  # the open episode hasn't barked for relay_delay_s yet
        self.stopped = False  # Stop pressed during the current episode
        self.ep_quiet = False  # quiet at any point during the current episode
        self.test_until = 0.0
        self.score = 0.0
        self.mic_ok = True  # the audio loop has the mic open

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
        if active and self.barked_s >= self.relay_delay_s:
            self.ep_delayed = False
        self.relay.set(t < self.test_until or (not quiet and not self.stopped and (
            (active and not self.ep_delayed) or t < self.held_until)))

    def _state(self, t: float) -> dict:
        self._apply(t)
        quiet, reason, until = self._quiet(t)
        active = self.episode_start is not None
        return {
            'mic_ok': self.mic_ok,
            'barking': active,
            'episode_start': self.episode_start,
            'score': self.score,
            'relay_on': self.relay.on,
            'relay_stopped': active and self.stopped,
            'relay_delayed': active and self.ep_delayed,
            'relay_held_until': self.held_until if not active and self.relay.on and t < self.held_until else None,
            'test_active': t < self.test_until,
            'quiet': quiet,
            'quiet_reason': reason,
            'quiet_until': until,
            'quiet_from': self.quiet_from,
            'quiet_to': self.quiet_to,
            'relay_delay_s': self.relay_delay_s,
            'bark_gap_s': self.bark_gap_s,
            'relay_hold_s': self.relay_hold_s,
        }

    def update(self, score: float, episode_start: float | None, barked_s: float = 0.0, kept: bool = False) -> None:
        """Called every audio hop with the latest score, the open episode's start (None when idle),
        how long it has barked so far, and whether an episode was kept (saved) on this hop."""
        with self.lock:
            t = self.clock()
            self.score = score
            if episode_start is None and self.episode_start is not None:  # the episode ended
                if kept and not self.ep_delayed and not self.stopped and not self._quiet(t)[0]:
                    self.held_until = t + self.relay_hold_s
            if episode_start is not None and episode_start != self.episode_start:
                self.stopped = self.ep_quiet = False
                self.ep_delayed = t >= self.held_until  # inside the hold: on at once
            self.episode_start = episode_start
            self.barked_s = barked_s
            self._apply(t)

    def set_mic(self, ok: bool) -> None:
        with self.lock:
            self.mic_ok = ok

    def episode_flags(self) -> tuple[bool, bool, bool]:
        """(quiet, relay_stopped, relay_delayed) for the episode that is open or just closed. Read before the next update()."""
        with self.lock:
            return self.ep_quiet, self.stopped, self.ep_delayed

    def state(self) -> dict:
        with self.lock:
            return self._state(self.clock())

    def stop(self) -> dict:
        with self.lock:
            t = self.clock()
            if self.relay.on and t >= self.test_until:
                self.stopped = self.episode_start is not None
                self.held_until = 0.0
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

    def set_timing(self, relay_delay_s: float | None = None, bark_gap_s: float | None = None,
                   relay_hold_s: float | None = None) -> dict:
        with self.lock:
            if relay_hold_s is not None:
                self.relay_hold_s = relay_hold_s
            if relay_delay_s is not None:
                self.relay_delay_s = relay_delay_s
            if bark_gap_s is not None:
                self.bark_gap_s = bark_gap_s
            return self._state(self.clock())

"""Turns noisy per-window hits into barking episodes. Pure logic, no I/O."""
from dataclasses import dataclass, field


@dataclass
class Episode:
    start: float
    last_hit: float
    hits: list[tuple[float, float]] = field(default_factory=list)  # (window start ts, score)
    end: float = 0.0

    @property
    def peak(self) -> float:
        return max(score for _, score in self.hits)

    @property
    def duration(self) -> float:
        return self.end - self.start


class EpisodeTracker:
    def __init__(self, calm_s: float, min_hits: int, max_episode_s: float, window_s: float):
        self.calm_s = calm_s
        self.min_hits = min_hits
        self.max_episode_s = max_episode_s
        self.window_s = window_s
        self.current: Episode | None = None

    def update(self, ts: float, score: float, hit: bool) -> Episode | None:
        """Feed one window (ts = its start). Returns an episode when one closes and is kept."""
        ep = self.current
        if ep is None:
            if hit:
                self.current = Episode(start=ts, last_hit=ts, hits=[(ts, score)])
            return None

        # ponytail: a force-closed episode restarts on the next hit; add a cooldown if the relay must rest
        too_long = ts + self.window_s - ep.start > self.max_episode_s
        if hit and not too_long:
            ep.last_hit = ts
            ep.hits.append((ts, score))
        calm = ts - ep.last_hit >= self.calm_s
        if not (calm or too_long):
            return None

        self.current = None
        ep.end = ep.last_hit + self.window_s
        return ep if len(ep.hits) >= self.min_hits else None

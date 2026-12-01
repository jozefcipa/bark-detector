import unittest

from bark_detector.episodes import EpisodeTracker

W = 0.975


def run(hits: list[bool], hop: float = 0.5, **kw) -> list:
    """Feed one window per hop; True = hit (score 0.9), False = no hit (0.1). Returns kept episodes."""
    cfg = dict(calm_s=3.0, min_hits=2, max_episode_s=600, window_s=W) | kw
    t = EpisodeTracker(**cfg)
    out = []
    for i, h in enumerate(hits):
        ep = t.update(i * hop, 0.9 if h else 0.1, h)
        if ep:
            out.append(ep)
    return out


class TestEpisodes(unittest.TestCase):
    def test_single_episode(self):
        [ep] = run([False, True, True, False, True] + [False] * 7)
        self.assertEqual(ep.start, 0.5)
        self.assertEqual(ep.end, 2.0 + W)
        self.assertEqual(len(ep.hits), 3)
        self.assertEqual(ep.peak, 0.9)

    def test_stays_open_during_short_pauses(self):
        # 2.5 s gap < calm_s, so one episode
        eps = run([True] + [False] * 4 + [True] + [False] * 6)
        self.assertEqual(len(eps), 1)
        self.assertEqual(len(eps[0].hits), 2)

    def test_closes_after_calm_then_new_episode(self):
        eps = run([True, True] + [False] * 6 + [True, True] + [False] * 6)
        self.assertEqual([e.start for e in eps], [0.0, 4.0])

    def test_single_hit_dropped(self):
        self.assertEqual(run([True] + [False] * 10), [])

    def test_open_episode_not_returned(self):
        self.assertEqual(run([True] * 5), [])

    def test_force_close_at_max_length(self):
        eps = run([True] * 30, max_episode_s=5)
        self.assertGreaterEqual(len(eps), 2)
        for ep in eps:
            self.assertLessEqual(ep.duration, 5)


if __name__ == '__main__':
    unittest.main()

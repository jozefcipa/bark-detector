"""End-to-end: fixture clips through YAMNet and the episode tracker. Needs `just detector-setup`."""
import tomllib
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / 'fixtures'  # 16 kHz mono 16-bit WAVs
NOT_BARKING = ['speech', 'chainsaw', 'plane', 'birds', 'traffic']

try:
    import numpy as np
    from bark_detector.episodes import EpisodeTracker
    from bark_detector.model import HOP, SAMPLE_RATE, WINDOW, WINDOW_S, Yamnet
    from bark_detector.store import DEFAULT_SETTINGS
    ready = (ROOT / 'models' / 'yamnet.tflite').exists()
except ImportError:
    ready = False


@unittest.skipUnless(ready, 'run `just detector-setup` first')
class TestFixtures(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(ROOT / 'config.example.toml', 'rb') as f:
            cls.cfg = tomllib.load(f)
        m = cls.cfg['model']
        cls.model = Yamnet(str(ROOT / m['path']), str(ROOT / m['class_map']), m['bark_classes'], m['threads'])

    def detect(self, name: str) -> tuple[list, int]:
        """Run a fixture through the detector like the live loop does. Returns (episodes, hit windows)."""
        with wave.open(str(FIXTURES / f'{name}.wav')) as w:
            audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
        threshold = self.cfg['model']['threshold']
        gap = float(DEFAULT_SETTINGS['bark_gap_s'])  # the dashboard default
        tracker = EpisodeTracker(window_s=WINDOW_S, calm_s=gap + WINDOW_S, **self.cfg['episodes'])
        episodes, hits = [], 0
        t = 0.0
        for start in range(0, len(audio) - WINDOW + 1, HOP):
            t = start / SAMPLE_RATE
            score = self.model.bark_score(self.model.scores(audio[start:start + WINDOW]))
            hits += score >= threshold
            if ep := tracker.update(t, score, score >= threshold):
                episodes.append(ep)
        while tracker.current:  # silence after the clip lets an open episode close
            t += HOP / SAMPLE_RATE
            if ep := tracker.update(t, 0.0, False):
                episodes.append(ep)
        return episodes, hits

    def test_barking_is_one_episode(self):
        episodes, _ = self.detect('dog-barking')  # 12.6 s, barking throughout with a ~1 s pause
        self.assertEqual(len(episodes), 1)
        ep = episodes[0]
        self.assertLess(ep.start, 1.0)
        self.assertGreater(ep.duration, 11.0)
        self.assertGreaterEqual(len(ep.hits), 18)
        self.assertGreater(ep.peak, 0.8)

    def test_other_sounds_never_hit(self):
        for name in NOT_BARKING:
            with self.subTest(name):
                episodes, hits = self.detect(name)
                self.assertEqual(hits, 0)
                self.assertEqual(episodes, [])


if __name__ == '__main__':
    unittest.main()

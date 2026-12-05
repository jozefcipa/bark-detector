"""The web API end to end: real server on a free port, temporary SQLite and dashboard build."""
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from bark_detector.alert import Alert
from bark_detector.episodes import Episode
from bark_detector.store import Store

try:
    from bark_detector.web import serve
    ready = True
except ImportError:  # Flask lives in detector/.venv
    ready = False


class FakeRelay:
    on = False

    def set(self, on: bool) -> None:
        self.on = on


@unittest.skipUnless(ready, 'run `just detector-setup` first')
class TestApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        (root / 'dist').mkdir()
        (root / 'dist' / 'index.html').write_text('<!doctype html><title>app</title>')
        cls.store = Store(str(root / 'barks.db'))
        cls.alert = Alert(FakeRelay(), '22:00', '07:00')
        cls.server = serve('127.0.0.1', 0, str(root / 'dist'), cls.alert, cls.store,
                           {'commit': 'abc1234', 'date': '2026-12-05T17:03:00+01:00'})
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'

        # two episodes on 1 June (local), one on 3 June
        def ep(day, hm, duration, quiet=False, stopped=False):
            start = datetime(2026, 6, day, *map(int, hm.split(':'))).timestamp()
            e = Episode(start=start, last_hit=start + duration - 0.975, hits=[(start, 0.7), (start + 1, 0.9)])
            e.end = start + duration
            return cls.store.save_episode(e, quiet, stopped)
        ep(1, '10:00', 10)
        ep(1, '23:30', 5, quiet=True)
        ep(3, '08:00', 20, stopped=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def call(self, path: str, method: str = 'GET', body=None) -> tuple[int, dict | str]:
        data = None if body is None else json.dumps(body).encode()
        req = Request(self.base + path, data=data, method=method, headers={'Content-Type': 'application/json'})
        try:
            with urlopen(req) as res:
                status, raw, ctype = res.status, res.read().decode(), res.headers['Content-Type']
        except HTTPError as e:
            status, raw, ctype = e.code, e.read().decode(), e.headers['Content-Type']
        return status, json.loads(raw) if ctype == 'application/json' else raw

    def test_state(self):
        status, s = self.call('/api/state')
        self.assertEqual(status, 200)
        self.assertEqual(set(s), {'barking', 'episode_start', 'score', 'relay_on', 'relay_stopped', 'test_active',
                                  'quiet', 'quiet_reason', 'quiet_until', 'quiet_from', 'quiet_to'})

    def test_info(self):
        status, info = self.call('/api/info')
        self.assertEqual(status, 200)
        self.assertEqual((info['commit'], info['commit_date']), ('abc1234', '2026-12-05T17:03:00+01:00'))
        self.assertLessEqual(info['started_at'], time.time())

    def test_episodes_in_range(self):
        start = datetime(2026, 6, 1).timestamp()
        status, body = self.call(f'/api/episodes?from={start}&to={start + 86400}')
        self.assertEqual(status, 200)
        self.assertEqual([e['duration_s'] for e in body['episodes']], [10, 5])
        e = body['episodes'][1]
        self.assertEqual((e['hits'], e['peak_score'], e['quiet'], e['relay_stopped']), (2, 0.9, True, False))

    def test_stats_per_local_day(self):
        status, body = self.call('/api/stats?from=2026-06-01&to=2026-06-03')
        self.assertEqual(status, 200)
        self.assertEqual(body['days'], [
            {'date': '2026-06-01', 'episodes': 2, 'barking_s': 15},
            {'date': '2026-06-02', 'episodes': 0, 'barking_s': 0},
            {'date': '2026-06-03', 'episodes': 1, 'barking_s': 20},
        ])

    def test_stats_rejects_bad_ranges(self):
        for q in ['from=2026-06-03&to=2026-06-01', 'from=2024-01-01&to=2026-06-01', 'from=yesterday']:
            with self.subTest(q):
                self.assertEqual(self.call(f'/api/stats?{q}')[0], 400)

    def test_controls_return_state(self):
        status, s = self.call('/api/relay/test', 'POST')
        self.assertEqual((status, s['test_active'], s['relay_on']), (200, True, True))
        status, s = self.call('/api/relay/stop', 'POST')  # ignored during a test
        self.assertEqual((status, s['relay_stopped']), (200, False))

    def test_quiet_validates_body(self):
        self.assertEqual(self.call('/api/quiet', 'POST', {'on': 'yes'})[0], 400)
        status, s = self.call('/api/quiet', 'POST', {'on': not self.alert.state()['quiet']})
        self.assertEqual((status, s['quiet_reason']), (200, 'manual'))
        self.call('/api/quiet', 'POST', {'on': not s['quiet']})  # back to the schedule

    def test_settings_saved_and_validated(self):
        self.assertEqual(self.call('/api/settings', 'PUT', {'quiet_from': '25:00', 'quiet_to': '07:00'})[0], 400)
        status, s = self.call('/api/settings', 'PUT', {'quiet_from': '21:30', 'quiet_to': '06:45'})
        self.assertEqual((status, s['quiet_from'], s['quiet_to']), (200, '21:30', '06:45'))
        self.assertEqual(self.store.settings(), {'quiet_from': '21:30', 'quiet_to': '06:45'})

    def test_bad_json_and_unknown_routes(self):
        req = Request(self.base + '/api/quiet', data=b'{nope', method='POST')
        with self.assertRaises(HTTPError) as e:
            urlopen(req)
        self.assertEqual(e.exception.code, 400)
        self.assertEqual(self.call('/api/nope')[0], 404)
        self.assertEqual(self.call('/api/state', 'POST')[0], 405)

    def test_client_routes_get_the_app_shell(self):
        for path in ['/', '/history/2026-06-01', '/settings']:
            with self.subTest(path):
                status, body = self.call(path)
                self.assertEqual(status, 200)
                self.assertIn('<title>app</title>', body)

    def test_no_path_traversal(self):
        # barks.db sits next to dist/ in the temp dir, so a leak would return it
        for path in ['/../barks.db', '/%2e%2e/barks.db', '/..%2fbarks.db']:
            with self.subTest(path):
                _, body = self.call(path)
                self.assertIn('<title>app</title>', body)


if __name__ == '__main__':
    unittest.main()

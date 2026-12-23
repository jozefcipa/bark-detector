import threading
import time
import unittest
from datetime import datetime
from types import SimpleNamespace

from bark_detector.episodes import EpisodeTracker
from bark_detector import led
from bark_detector.alert import Alert, boundaries, in_schedule

W = 0.975


def at(hm: str, day: int = 10) -> float:
    """Local time on a June day (no DST change nearby) as a unix timestamp."""
    h, m = map(int, hm.split(':'))
    return datetime(2026, 6, day, h, m).timestamp()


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

    def test_bark_gap_of_silence_keeps_one_episode(self):
        # 1 s bark, 3 s silence, 2 s bark with bark_gap_s = 3 (calm_s = gap + window, as listen.py sets it):
        # one episode that lasts long enough for a 5 s relay delay
        [ep] = run([True] * 2 + [False] * 6 + [True] * 3 + [False] * 10, calm_s=3 + W)
        self.assertGreaterEqual(ep.duration, 5)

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


class TestSchedule(unittest.TestCase):
    def test_overnight_window(self):
        for hm, quiet in [('21:59', False), ('22:00', True), ('23:30', True), ('00:00', True),
                          ('06:59', True), ('07:00', False), ('12:00', False)]:
            with self.subTest(hm):
                self.assertEqual(in_schedule(at(hm), '22:00', '07:00'), quiet)

    def test_daytime_window(self):
        self.assertTrue(in_schedule(at('12:00'), '09:00', '17:00'))
        self.assertFalse(in_schedule(at('18:00'), '09:00', '17:00'))

    def test_equal_times_mean_off(self):
        self.assertFalse(in_schedule(at('12:00'), '22:00', '22:00'))
        self.assertEqual(boundaries(at('12:00'), '22:00', '22:00'), [])

    def test_boundaries(self):
        self.assertEqual(boundaries(at('12:00'), '22:00', '07:00')[:2], [at('22:00'), at('07:00', 11)])
        self.assertEqual(boundaries(at('23:00'), '22:00', '07:00')[0], at('07:00', 11))


class FakeRelay:
    on = False

    def set(self, on: bool) -> None:
        self.on = on


class TestAlert(unittest.TestCase):
    def setUp(self):
        self.clock = SimpleNamespace(t=at('12:00'))
        self.relay = FakeRelay()
        self.alert = Alert(self.relay, '22:00', '07:00', clock=lambda: self.clock.t)

    def tick(self, seconds: float, episode_start: float | None, kept: bool = True) -> None:
        self.clock.t += seconds
        self.alert.update(0.9 if episode_start else 0.0, episode_start, kept=kept)

    def test_on_for_the_whole_episode(self):
        self.assertFalse(self.relay.on)
        self.tick(0, self.clock.t)
        self.assertTrue(self.relay.on)
        self.tick(0.5, self.alert.episode_start)
        self.assertTrue(self.relay.on)
        self.tick(0.5, None)
        self.assertFalse(self.relay.on)

    def test_stop_lasts_for_the_rest_of_the_episode(self):
        start = self.clock.t
        self.tick(0, start)
        s = self.alert.stop()
        self.assertFalse(s['relay_on'])
        self.assertTrue(s['relay_stopped'])
        self.tick(0.5, start)
        self.assertFalse(self.relay.on)
        self.assertEqual(self.alert.episode_flags(), (False, True, False))
        self.tick(5, None)
        self.tick(0.5, self.clock.t)  # next episode turns it on again
        self.assertTrue(self.relay.on)
        self.assertEqual(self.alert.episode_flags(), (False, False, False))

    def test_hold_keeps_the_relay_on_after_the_episode(self):
        self.alert.set_timing(relay_delay_s=5, relay_hold_s=30)
        start = self.clock.t
        self.alert.update(0.9, start, 6)
        self.assertTrue(self.relay.on)
        self.tick(1, None)  # episode ends: held for 30 s
        self.assertTrue(self.relay.on)
        self.assertEqual(self.alert.state()['relay_held_until'], self.clock.t + 30)
        self.tick(20, None)
        self.assertTrue(self.relay.on)
        second = self.clock.t
        self.alert.update(0.9, second, 0.5)  # a new episode inside the hold: on at once, no delay
        self.assertTrue(self.relay.on)
        self.assertEqual(self.alert.episode_flags(), (False, False, False))
        self.tick(15, second)
        self.tick(0, None)  # its end starts the hold over
        self.tick(29, None)
        self.assertTrue(self.relay.on)
        self.tick(1, None)
        self.assertFalse(self.relay.on)
        self.assertIsNone(self.alert.state()['relay_held_until'])

    def test_stray_hit_inside_the_hold_does_not_restart_it(self):
        self.alert.set_timing(relay_hold_s=30)
        self.tick(0, self.clock.t)
        self.tick(1, None)  # held until now + 30
        self.tick(10, self.clock.t)  # a single stray hit opens an episode...
        self.assertTrue(self.relay.on)
        self.tick(4, None, kept=False)  # ...that is dropped
        self.tick(15, None)
        self.assertTrue(self.relay.on)
        self.tick(1, None)  # the original hold is over
        self.assertFalse(self.relay.on)

    def test_no_hold_after_a_short_or_stopped_episode(self):
        self.alert.set_timing(relay_delay_s=5, relay_hold_s=30)
        self.alert.update(0.9, self.clock.t, 2)  # too short to turn the relay on
        self.tick(1, None)
        self.assertFalse(self.relay.on)
        self.alert.update(0.9, self.clock.t, 6)
        self.alert.stop()
        self.tick(1, None)
        self.assertFalse(self.relay.on)

    def test_stop_ends_the_hold(self):
        self.alert.set_timing(relay_hold_s=30)
        self.tick(0, self.clock.t)
        self.tick(1, None)
        self.assertTrue(self.relay.on)
        s = self.alert.stop()
        self.assertFalse(s['relay_on'])
        self.tick(1, self.clock.t)  # the next episode isn't stopped
        self.assertTrue(self.relay.on)

    def test_relay_waits_for_the_delay(self):
        self.alert.set_timing(relay_delay_s=5)
        start = self.clock.t
        self.alert.update(0.9, start, 4.5)  # barked for 4.5 s: not yet
        self.assertFalse(self.relay.on)
        self.assertTrue(self.alert.state()['relay_delayed'])
        self.clock.t += 2
        self.alert.update(0.0, start, 4.5)  # a pause: time without barking doesn't count
        self.assertFalse(self.relay.on)
        self.alert.update(0.9, start, 5)
        self.assertTrue(self.relay.on)
        self.alert.update(0.0, start, 5)  # stays on for the rest of the episode
        self.assertTrue(self.relay.on)
        self.assertEqual(self.alert.episode_flags(), (False, False, False))
        self.alert.update(0.9, start + 20, 1)  # a short one after it
        self.alert.update(0.0, None)
        self.assertFalse(self.relay.on)
        self.assertEqual(self.alert.episode_flags(), (False, False, True))

    def test_stop_ignored_when_off(self):
        self.assertFalse(self.alert.stop()['relay_stopped'])

    def test_quiet_schedule_blocks_relay_and_flags_episode(self):
        self.clock.t = at('23:00')
        self.tick(0, self.clock.t)
        s = self.alert.state()
        self.assertEqual((s['barking'], s['relay_on'], s['quiet'], s['quiet_reason']), (True, False, True, 'schedule'))
        self.assertEqual(s['quiet_until'], at('07:00', 11))
        self.assertEqual(self.alert.episode_flags(), (True, False, False))

    def test_test_works_in_quiet_mode_then_expires(self):
        self.clock.t = at('23:00')
        self.assertTrue(self.alert.test()['relay_on'])
        self.tick(2.9, None)
        self.assertTrue(self.relay.on)
        self.tick(0.2, None)
        self.assertFalse(self.relay.on)

    def test_manual_quiet_lasts_until_next_boundary(self):
        s = self.alert.set_quiet(True)  # 12:00, schedule says not quiet
        self.assertEqual((s['quiet'], s['quiet_reason']), (True, 'manual'))
        self.assertEqual(s['quiet_until'], at('07:00', 11))  # 22:00 hands over to the schedule, which stays quiet
        self.tick(0, self.clock.t)
        self.assertFalse(self.relay.on)
        self.clock.t = at('22:00')
        s = self.alert.state()
        self.assertEqual((s['quiet'], s['quiet_reason']), (True, 'schedule'))

    def test_manual_unquiet_at_night(self):
        self.clock.t = at('23:00')
        s = self.alert.set_quiet(False)
        self.assertEqual((s['quiet'], s['quiet_reason']), (False, 'manual'))
        self.tick(0, self.clock.t)
        self.assertTrue(self.relay.on)
        self.clock.t = at('07:00', 11)  # schedule ends: override over, not quiet anyway
        self.assertEqual(self.alert.state()['quiet_reason'], None)

    def test_toggling_to_schedule_state_clears_override(self):
        self.alert.set_quiet(True)
        self.assertEqual(self.alert.set_quiet(False)['quiet_reason'], None)

    def test_new_schedule_clears_override(self):
        self.alert.set_quiet(True)
        s = self.alert.set_schedule('11:00', '13:00')
        self.assertEqual((s['quiet'], s['quiet_reason'], s['quiet_from']), (True, 'schedule', '11:00'))


class TestLed(unittest.TestCase):
    def test_fast_blinks_only_while_barking(self):
        old, led.BLINK_S = led.BLINK_S, 0.005
        self.addCleanup(setattr, led, 'BLINK_S', old)
        old_startup, led.STARTUP_S = led.STARTUP_S, 0  # skip the start-up minute
        self.addCleanup(setattr, led, 'STARTUP_S', old_startup)
        blinks = []
        lamp = led.Led.__new__(led.Led)  # skip gpiozero
        lamp.barking = False
        lamp.device = SimpleNamespace(on=lambda: blinks.append(1), off=lambda: None)
        threading.Thread(target=lamp._run, args=(1000,), daemon=True).start()
        time.sleep(0.1)
        self.assertEqual(len(blinks), 1)  # one at start, then nothing until the heartbeat
        lamp.barking = True
        time.sleep(0.2)
        self.assertGreater(len(blinks), 8)
        lamp.barking = False
        time.sleep(0.05)
        after = len(blinks)
        time.sleep(0.1)
        self.assertEqual(len(blinks), after)

    def test_startup_minute_blinks_often(self):
        olds = led.BLINK_S, led.STARTUP_S, led.STARTUP_HEARTBEAT_S
        led.BLINK_S, led.STARTUP_S, led.STARTUP_HEARTBEAT_S = 0.005, 0.2, 0.05
        self.addCleanup(lambda: (setattr(led, 'BLINK_S', olds[0]), setattr(led, 'STARTUP_S', olds[1]),
                                 setattr(led, 'STARTUP_HEARTBEAT_S', olds[2])))
        blinks = []
        lamp = led.Led.__new__(led.Led)
        lamp.barking = False
        lamp.device = SimpleNamespace(on=lambda: blinks.append(1), off=lambda: None)
        threading.Thread(target=lamp._run, args=(1000,), daemon=True).start()
        time.sleep(0.25)
        self.assertGreaterEqual(len(blinks), 3)  # a few fast heartbeats
        after = len(blinks)
        time.sleep(0.15)
        self.assertEqual(len(blinks), after)  # past the start-up minute: the slow heartbeat


if __name__ == '__main__':
    unittest.main()


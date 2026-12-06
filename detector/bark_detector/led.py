"""Status LED: a heartbeat so a glance shows the detector is alive, fast blinking while barking.
Separate from the relay: it blinks for every episode, quiet mode or not."""
import logging
import threading
import time

log = logging.getLogger('bark_detector')
BLINK_S = 0.2


class Led:
    def __init__(self, pin: int, active_high: bool = True, heartbeat_s: float = 30):
        self.barking = False  # set by the audio loop on every hop: an episode has min_hits hits
        try:
            from gpiozero import OutputDevice
        except ImportError:
            log.warning('gpiozero not installed: no status LED')
            self.device = None
            return
        self.device = OutputDevice(pin, active_high=active_high, initial_value=False)
        log.info('status LED: 3 blinks, then 1 every %g s, fast while barking', heartbeat_s)
        threading.Thread(target=self._run, args=(heartbeat_s,), daemon=True, name='led').start()

    def blink(self, n: int) -> None:
        for i in range(n):
            if i:
                time.sleep(BLINK_S)
            self.device.on()
            time.sleep(BLINK_S)
            self.device.off()

    def _run(self, heartbeat_s: float) -> None:
        """3 blinks at start; then 2.5 blinks a second while barking, else 1 every heartbeat_s (0: none)."""
        self.blink(3)
        last = time.monotonic()
        while True:
            if self.barking or (heartbeat_s and time.monotonic() - last >= heartbeat_s):
                self.blink(1)
                last = time.monotonic()
            time.sleep(BLINK_S)

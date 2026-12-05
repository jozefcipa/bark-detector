"""Status LED: a heartbeat so a glance shows the detector is alive. Separate from the relay."""
import logging
import threading
import time

log = logging.getLogger('bark_detector')
BLINK_S = 0.2


class Led:
    def __init__(self, pin: int, active_high: bool = True, heartbeat_s: float = 30):
        try:
            from gpiozero import OutputDevice
        except ImportError:
            log.warning('gpiozero not installed: no status LED')
            self.device = None
            return
        self.device = OutputDevice(pin, active_high=active_high, initial_value=False)
        if heartbeat_s:
            log.info('status LED: 3 blinks, then 1 every %g s', heartbeat_s)
            threading.Thread(target=self._heartbeat, args=(heartbeat_s,), daemon=True, name='led').start()

    def blink(self, n: int) -> None:
        for i in range(n):
            if i:
                time.sleep(BLINK_S)
            self.device.on()
            time.sleep(BLINK_S)
            self.device.off()

    def _heartbeat(self, every_s: float) -> None:
        self.blink(3)
        while True:
            time.sleep(every_s)
            self.blink(1)

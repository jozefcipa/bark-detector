"""The GPIO pin that drives the relay. Knows nothing about barking or quiet hours."""
import logging
import threading
import time

log = logging.getLogger('bark_detector')
BLINK_S = 0.2


class Relay:
    def __init__(self, pin: int, active_high: bool = True, heartbeat_s: float = 0):
        self.on = False
        self.lock = threading.Lock()  # Alert's threads and the heartbeat share the pin
        try:
            from gpiozero import OutputDevice
        except ImportError:
            log.warning('gpiozero not installed: relay changes are only logged')
            self.device = None
        else:
            self.device = OutputDevice(pin, active_high=active_high, initial_value=False)  # off at start-up
        if heartbeat_s and self.device is not None:
            log.info('heartbeat: 3 blinks, then 1 every %g s', heartbeat_s)
            threading.Thread(target=self._heartbeat, args=(heartbeat_s,), daemon=True).start()

    def set(self, on: bool) -> None:
        with self.lock:
            if on == self.on:
                return
            self.on = on
            log.info('relay %s', 'on' if on else 'off')
            if self.device is not None:
                self.device.value = on

    def blink(self, n: int) -> None:
        """n short pulses, skipped while the relay is on so it never cuts a real alert short."""
        with self.lock:
            if self.on:
                return
            for i in range(n):
                if i:
                    time.sleep(BLINK_S)
                self.device.on()
                time.sleep(BLINK_S)
                self.device.off()

    def _heartbeat(self, every_s: float) -> None:
        # ponytail: blinks the relay pin itself; meant for the test LED, a real relay would click
        self.blink(3)
        while True:
            time.sleep(every_s)
            self.blink(1)

"""The GPIO pin behind the LED (later a relay). Knows nothing about barking or quiet hours."""
import logging

log = logging.getLogger('bark_detector')


class Led:
    def __init__(self, pin: int, active_high: bool = True):
        self.on = False
        try:
            from gpiozero import OutputDevice
        except ImportError:
            log.warning('gpiozero not installed: LED changes are only logged')
            self.device = None
        else:
            self.device = OutputDevice(pin, active_high=active_high, initial_value=False)  # off at start-up

    def set(self, on: bool) -> None:
        if on == self.on:
            return
        self.on = on
        log.info('LED %s', 'on' if on else 'off')
        if self.device is not None:
            self.device.value = on
